"""LangGraph orchestration of the four SupplyPulse agents.

Flow: relevance -> signal gate -> Supervisor -> Route -> Inventory -> Financial -> final decision.
Relevance (agents/relevance.py, 8 Dec 2026, B2/B19) is applied to live GDELT events only, like the gate: a live
event that is not about ports, shipping or supply chains stops there; if the classifier cannot run, the run fails
and says so (no fallback). If the gate does not say PROCEED, no agent runs and the result says why.

Gap 3 (Turpin et al., NeurIPS 2023): every number in the result is computed by
code and recorded in the attribution file; LLM text is explanation only.
"""
import json
import time
from datetime import datetime, timezone
from typing import Optional, TypedDict

from langgraph.graph import END, StateGraph
from rich import box
from rich.panel import Panel
from rich.table import Table

from agents import demand, llm_utils, relevance
from agents.confidence import PROCEED, gate_event, is_live, outcome_reason
from agents.financial_auditor_agent import financial_auditor_agent
from agents.inventory_agent import inventory_agent
from agents.llm_utils import console
from agents.reference_data import ROOT
from agents.route_optimization_agent import BPR_ALPHA, BPR_BETA, route_optimization_agent
from agents.supervisor_agent import supervisor_agent

RESULT_FILE = ROOT / "agents" / "pipeline_result.json"
ATTRIBUTION_FILE = ROOT / "agents" / "pipeline_attribution.json"
RESPONSE_TARGET_SECONDS = 30  # BUILD_PLAN section 1: plan within 30 seconds.


class SupplyPulseState(TypedDict):
    event: dict
    enforce_gate: Optional[bool]
    enforce_relevance: Optional[bool]
    relevance: Optional[dict]
    gate: Optional[dict]
    supervisor_assessment: Optional[str]
    route_output: Optional[dict]
    inventory_output: Optional[dict]
    financial_output: Optional[dict]
    final_decision: Optional[dict]
    start_time: float
    agents_activated: list
    timings: dict
    progress: Optional[object]   # Stage 4: optional callback(message) when each step finishes; display only


def _summary(name, state):
    """Small summary of a finished step for the progress stream (the full result is in the final decision)."""
    if name == "supervisor":
        return {"text": state.get("supervisor_assessment")}
    if name == "route_optimization":
        r = state.get("route_output") or {}
        return {"recommended_port": (r.get("recommended_port") or {}).get("name"),
                "ports_receiving_ships": sum(1 for a in r.get("alternate_ports_analyzed", [])
                                             if a.get("vessels_diverted_here", 0) > 0),
                "ships_held_at_anchorage": r.get("excess_ships"), "text": r.get("llm_reasoning")}
    if name == "inventory":
        r = state.get("inventory_output") or {}
        top = (r.get("inventory_analysis") or [{}])[0]
        return {"top_priority_commodity": top.get("commodity"), "text": r.get("llm_reasoning")}
    if name == "financial_auditor":
        fin = (state.get("financial_output") or {}).get("financial_breakdown") or {}
        return {"costs_excluding_delay_usd": fin.get("costs_excluding_delay"),
                "text": (state.get("financial_output") or {}).get("llm_reasoning")}
    return {}


def _report(state, message):
    callback = state.get("progress")
    if callback is None:
        return
    try:
        callback(message)
    except Exception:  # noqa: BLE001 - a display callback must never break a run
        pass


def _timed(name, fn):
    def node(state):
        t0 = time.time()
        out = fn(state)
        state["timings"][name] = round(time.time() - t0, 3)
        if name != "final_decision":
            _report(state, {"type": "agent", "agent": name, "seconds": state["timings"][name],
                            "summary": _summary(name, state)})
        return out
    return node


def relevance_node(state):
    """Relevance stage: live GDELT events only (manual scenarios and dataset events are not filtered), unless the
    caller overrides it. relevance.RelevanceUnavailable is raised, so the run fails and reports it."""
    event = state["event"]
    applied = is_live(event) if state["enforce_relevance"] is None else bool(state["enforce_relevance"])
    if applied:
        rel = {**relevance.assess(event.get("source_url")), "applied": True}
        rel["reason"] = ("relevant: keyword hit and classifier score at or above the threshold" if rel["relevant"]
                         else "not relevant: no keyword in the URL slug" if not rel["keyword_pass"]
                         else "not relevant: classifier score below the threshold")
    else:
        rel = {"applied": False, "relevant": None,
               "reason": "relevance stage applies to live GDELT events only; this event is not filtered"}
    state["relevance"] = rel
    _report(state, {"type": "relevance", "applied": rel["applied"], "relevant": rel["relevant"],
                    "score": rel.get("score"), "reason": rel["reason"]})
    console.print(f"  Relevance: {rel['reason']}")
    return state


def route_after_relevance(state):
    rel = state["relevance"]
    return "not_relevant" if rel["applied"] and not rel["relevant"] else "gate"


def gate_node(state):
    g = gate_event(state["event"])
    # Policy: enforced for live GDELT events only, unless the caller overrides it.
    if state["enforce_gate"] is not None:
        g["enforced"] = bool(state["enforce_gate"])
        g["policy_override"] = True
        g["reason"] = outcome_reason(g)
    state["gate"] = g
    _report(state, {"type": "gate", "action": g["action"], "score": g["score"], "enforced": g["enforced"],
                    "label": g["label"], "reason": g["reason"]})
    console.print(f"  Signal gate: {g['action']} (score {g['score']}), "
                  f"{'enforced' if g['enforced'] else 'not enforced'}: {g['label']}")
    return state


def route_after_gate(state):
    g = state["gate"]
    if not g["enforced"] or g["action"] == PROCEED:
        return "supervisor"
    return "gated"


def supervisor_node(state):
    state["supervisor_assessment"] = supervisor_agent(state["event"])
    state["agents_activated"].append("supervisor")
    return state


def route_node(state):
    state["route_output"] = route_optimization_agent(state["event"])
    state["agents_activated"].append("route_optimization")
    return state


def inventory_node(state):
    state["inventory_output"] = inventory_agent(state["event"], state["route_output"])
    state["agents_activated"].append("inventory")
    return state


def financial_node(state):
    state["financial_output"] = financial_auditor_agent(state["event"], state["route_output"],
                                                        state["inventory_output"])
    state["agents_activated"].append("financial_auditor")
    return state


def timing_condition(route_output):
    """Cold / warm conditions of this run, so response times are never mixed (BUILD_PLAN 5).

    portwatch: 'cold'   = at least one utilisation fetched live from IMF PortWatch in this run
               'warm'   = all PortWatch values came from the local cache
               'static' = PortWatch not used (SUPPLYPULSE_STATIC_UTIL or no PortWatch entry)
    llm_client: 'new' (Groq client created in this run), 'reused', or 'disabled'.
    """
    sources = {}
    for a in (route_output or {}).get("alternate_ports_analyzed", []):
        sources[a.get("utilization_source", "unknown")] = sources.get(a.get("utilization_source", "unknown"), 0) + 1
    if sources.get("portwatch_live"):
        pw = "cold"
    elif sources.get("portwatch_cache"):
        pw = "warm"
    else:
        pw = "static"
    return {"portwatch": pw, "portwatch_sources": sources, "llm_client": llm_utils.llm_client_condition()}


def _base_result(state, status):
    event = state["event"]
    return {
        "status": status,
        "event_id": str(event.get("event_id", "N/A")),
        "data_source": event.get("data_source", "N/A"),
        "disrupted_port": event["nearest_port_name"],
        "event_date": str(event.get("event_date", "N/A")),
        "analysis_date": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "severity": event["severity"].upper(),
        "relevance": state.get("relevance"),
        "signal_gate": state["gate"],
        "agents_activated": list(state["agents_activated"]),
        "agent_timings_seconds": dict(state["timings"]),
        "llm_usage": llm_utils.usage_totals(),
        "llm_model": llm_utils.MODEL_NAME,
        "llm_enabled": not llm_utils.no_llm(),
        "timing_condition": timing_condition(state.get("route_output")),
        "demand": event.get("demand"),
        "dataset_vessels_affected": event.get("dataset_vessels_affected"),
    }


def gated_node(state):
    result = _base_result(state, "gated")
    result["stopped_by"] = "signal_gate"
    result["decision"] = state["gate"]["action"]
    result["decision_basis"] = "Live event: the signal gate did not reach PROCEED, so no agent was run."
    result["total_response_time_seconds"] = round(time.time() - state["start_time"], 2)
    state["final_decision"] = result
    _save(result, {"metadata": result, "note": "Gated event: no plan was computed."})
    return state


def not_relevant_node(state):
    """A live event the relevance stage rejected: the gate is not applied and no agent runs. The gate score is still
    computed and shown (marked as not reached), so the result has the same fields as a gated one."""
    g = gate_event(state["event"])
    g["reached"] = False
    g["reason"] = "Not reached: the relevance stage stopped the event first."
    state["gate"] = g
    result = _base_result(state, "gated")
    result["stopped_by"] = "relevance"
    result["decision"] = "NOT_RELEVANT"
    result["decision_basis"] = ("Live event: the relevance stage found it is not about ports, shipping or supply "
                                f"chains ({state['relevance']['reason']}), so no agent was run.")
    result["total_response_time_seconds"] = round(time.time() - state["start_time"], 2)
    state["final_decision"] = result
    _save(result, {"metadata": result, "note": "Not-relevant event: no plan was computed."})
    return state


def final_decision_node(state):
    event = state["event"]
    route, inv, fin_out = state["route_output"], state["inventory_output"], state["financial_output"]
    fin = fin_out["financial_breakdown"]
    rec = route["recommended_port"]
    top = inv["inventory_analysis"][0] if inv["inventory_analysis"] else {}
    elapsed = round(time.time() - state["start_time"], 2)

    # ASSUMPTION: severity-based rule (critical/high -> REROUTE). It is the same rule
    # that produced the dataset's decision_reroute column, so it must NOT be scored
    # against that column (BUILD_PLAN section 2: old F1 0.974 is retired).
    decision = "REROUTE" if event["severity"] in ("critical", "high") else "MONITOR"

    result = _base_result(state, "completed")
    result.update({
        "decision": decision,
        "decision_basis": "Severity rule: REROUTE if critical or high, else MONITOR (ASSUMPTION)",
        "recommended_alternate_port": rec["name"],
        "alternate_port_country": rec["country"],
        "distance_nm": rec["distance_nm"],
        "travel_time_days": rec["travel_time_days"],   # total travel time (sailing + port) at the recommended port
        "allocation_method": route["allocation_method"],
        "equilibrium_time_days": route["equilibrium_time_days"],
        "rho_max": route["rho_max"],
        "excess_ships": route["excess_ships"],
        "excess_demand_ships_per_day": route["excess_demand_ships_per_day"],
        "waiting_ships": route["waiting_ships"],
        "avg_wait_of_waiting_days": route["avg_wait_of_waiting_days"],
        "total_waiting_ship_days": route["total_waiting_ship_days"],
        "all_ships_avg_travel_time_days": route["all_ships_avg_travel_time_days"],
        # B6: the plan's own figures above are the main ones; this is the same split plan scored by the ONE
        # evaluator at full capacity C_i (agents/evaluation.py), the model the single-port options are scored by.
        "evaluator_full_capacity": route["evaluator_full_capacity"],
        "candidate_radius_nm": route["candidate_radius_nm"],
        "plan_weighted_delay_days": fin["delay_days"],
        "recommended_port_at_cap": bool(rec.get("at_cap")),
        "ship_rounding_note": ("vessels = whole ships over the event (vessels_exact rounded by largest "
                               "remainder so the total is exact); vessels_per_day = equilibrium flow per day, "
                               "not rounded to whole ships, so a port can show 0 vessels with a small flow per day"),
        "ship_allocation": [{"port": a["name"], "vessels": a["vessels_diverted_here"],
                             "vessels_exact": a["vessels_exact"],
                             "vessels_per_day": a["vessels_per_day_here"], "at_cap": a["at_cap"],
                             "volume_ratio": a["volume_ratio"],
                             "sailing_time_days": a["sailing_time_days"],
                             "port_time_days": a["port_time_days"],
                             "travel_time_days": a["travel_time_days"],
                             "utilisation": a["utilisation"],
                             "vessels_waiting": a["vessels_waiting_for_here"],
                             "candidate_basis": a["candidate_basis"],
                             "link_type": a["link_type"]} for a in route["alternate_ports_analyzed"]],
        "rerouting_cost_usd": fin["rerouting_cost"],
        # Cost model of 1 Dec 2026: three costed parts; the trade delay is a formula over r (no single total).
        "cost_breakdown_usd": {k: fin[k] for k in ("rerouting_cost", "operational_cost", "carbon_penalty")},
        "costs_excluding_delay_usd": fin["costs_excluding_delay"],
        "delay_cost": fin["delay_cost"],
        "cost_notes": {"total": fin["total_note"], "day_rate_usd": fin["day_rate_usd"],
                       "day_rate_source": fin["day_rate_source"], "day_rate_limitation": fin["day_rate_limitation"],
                       "operational_cost_sensitivity": fin["operational_cost_sensitivity"],
                       "fuel_cost_usd_per_nm": fin["fuel_cost_usd_per_nm"]},
        "cost_per_port": fin["per_port"],
        "carbon_details": fin_out["carbon_details"],
        "single_port_options": fin_out["pareto_options"],
        "inventory_analysis": inv["inventory_analysis"],
        "unmatched_commodities": inv["unmatched_commodities"],
        "total_financial_impact_usd": fin["total_impact"],   # None: no single total until r has a source
        "financial_alert": fin_out["financial_alert_triggered"],
        "alert_threshold_usd": fin_out["alert_threshold_usd"],
        "top_priority_commodity": top.get("commodity", "N/A"),
        "inventory_exposure_usd": inv["total_exposure_value_usd"],   # information for ranking, not a cost
        "total_response_time_seconds": elapsed,
        "response_target_met": elapsed < RESPONSE_TARGET_SECONDS,
        "agent_timings_seconds": dict(state["timings"]),
        "llm_usage": llm_utils.usage_totals(),
        "agent_assessments": {
            "supervisor": state["supervisor_assessment"],
            "route": route["llm_reasoning"],
            "inventory": inv["llm_reasoning"],
            "financial": fin_out["llm_reasoning"],
        },
    })
    result["agents_activated"] = list(state["agents_activated"]) + ["supervisor_final"]
    state["final_decision"] = result

    attribution = {
        "metadata": {
            "generated_at": result["analysis_date"], "event_id": result["event_id"],
            "event_date": result["event_date"], "disrupted_port": result["disrupted_port"],
            "severity": result["severity"],
            "note": ("All numbers below are computed by code and are reproducible. LLM text is "
                     "explanation only. Reference: Turpin et al. (NeurIPS 2023)."),
        },
        "signal_gate": state["gate"],
        "route_decision": {
            "allocation": ("Capacity-constrained Wardrop (1952) user equilibrium: t_i = s_i + p_i*(1 + 0.15*((L_i + x_i)/C_i)^4) "
                           "equal at every port below the ceiling L_i + x_i <= rho_max*C_i; ports at the ceiling may be faster; "
                           "ships that do not fit are excess demand (waiting)"),
            "rho_max": route["rho_max"],
            "excess_ships": route["excess_ships"],
            "scoring_formula": "0.40*risk + 0.35*time/max + 0.25*cost/max: comparison only, not used for allocation",
            "bpr_formula": (f"port time = p_i * (1 + {BPR_ALPHA} * (V/C)^{BPR_BETA}); "
                            "U.S. Bureau of Public Roads (1964), Traffic Assignment Manual"),
            "equilibrium_time_days": route["equilibrium_time_days"],
            "ships_per_day": route["ships_per_day"],
            "ports_evaluated": route["alternate_ports_analyzed"],
            "winning_port": rec["name"],
        },
        "inventory_decision": {
            "commodities_assessed": inv["inventory_analysis"],
            "unmatched_commodities": inv["unmatched_commodities"],
            "total_exposure_usd": inv["total_exposure_value_usd"],
        },
        "financial_decision": {
            "formula": "C_fuel + C_vessel_time + C_carbon(EU ETS); C_delay = cargo value x delay days x r (r not sourced)",
            "components": {k: fin[k] for k in ("rerouting_cost", "operational_cost", "carbon_penalty")},
            "costs_excluding_delay_usd": fin["costs_excluding_delay"],
            "delay_cost": fin["delay_cost"],
            "total_usd": fin["total_impact"],
            "per_port": fin["per_port"],
            "alert_triggered": fin_out["financial_alert_triggered"],
            "alert_threshold_usd": fin_out["alert_threshold_usd"],
            "note": "Sources in agents/costs.py and agents/trade_value.py; r and the alert thresholds have none yet.",
        },
        "eu_ets_carbon_data": {"carbon_details": fin_out["carbon_details"],
                               "pareto_options": fin_out["pareto_options"]},
        "decision_summary": {"final_decision": decision, "decision_basis": result["decision_basis"],
                             "response_time_seconds": elapsed},
        "llm_usage": result["llm_usage"],
        "llm_prompts": dict(llm_utils.PROMPTS),  # what each LLM was given (Gap 3 lineage)
    }
    _print(result)
    _save(result, attribution)
    return state


def _print(r):
    t = Table(box=box.DOUBLE_EDGE, border_style="green", show_header=False)
    t.add_column("Field", style="bold cyan", min_width=28)
    t.add_column("Value", min_width=40)
    for k, v in [("Decision", r["decision"]), ("Disrupted port", r["disrupted_port"]),
                 ("Severity", r["severity"]),
                 ("Signal gate", f"{r['signal_gate']['action']} (score {r['signal_gate']['score']})"),
                 ("Recommended port", r["recommended_alternate_port"]),
                 ("Travel time at that port", f"{r['travel_time_days']} days (sailing + port)"),
                 ("Costs without trade delay", f"${r['costs_excluding_delay_usd']:,.0f} (+ trade delay = cargo value x delay x r)"),
                 ("Response time", f"{r['total_response_time_seconds']} s"),
                 ("LLM tokens (in / out)", f"{r['llm_usage']['input_tokens']} / {r['llm_usage']['output_tokens']}")]:
        t.add_row(k, str(v))
    console.print(Panel(t, title="SUPPLYPULSE: FINAL DECISION", border_style="green"))


def _save(result, attribution):
    if llm_utils.no_save():
        return
    with open(RESULT_FILE, "w") as f:
        json.dump(result, f, indent=2, default=str)
    with open(ATTRIBUTION_FILE, "w") as f:
        json.dump(attribution, f, indent=2, default=str)


def build_graph():
    g = StateGraph(SupplyPulseState)
    g.add_node("relevance", relevance_node)
    g.add_node("not_relevant", not_relevant_node)
    g.add_node("gate", gate_node)
    g.add_node("supervisor", _timed("supervisor", supervisor_node))
    g.add_node("route_optimization", _timed("route_optimization", route_node))
    g.add_node("inventory", _timed("inventory", inventory_node))
    g.add_node("financial_auditor", _timed("financial_auditor", financial_node))
    g.add_node("final_decision", _timed("final_decision", final_decision_node))
    g.add_node("gated", gated_node)
    g.set_entry_point("relevance")
    g.add_conditional_edges("relevance", route_after_relevance, {"gate": "gate", "not_relevant": "not_relevant"})
    g.add_conditional_edges("gate", route_after_gate, {"supervisor": "supervisor", "gated": "gated"})
    g.add_edge("supervisor", "route_optimization")
    g.add_edge("route_optimization", "inventory")
    g.add_edge("inventory", "financial_auditor")
    g.add_edge("financial_auditor", "final_decision")
    g.add_edge("final_decision", END)
    g.add_edge("gated", END)
    g.add_edge("not_relevant", END)
    return g.compile()


def run_supplypulse(event, enforce_gate=None, progress=None, enforce_relevance=None):
    """Run the pipeline on one event and return the final result dict.

    enforce_gate=None follows the gate policy (enforced for live GDELT events only;
    manual scenarios always run). True/False overrides it (experiments only).
    enforce_relevance: the same for the relevance stage (None = live GDELT events only).
    progress: optional callback, called with one message as each agent finishes (Stage 4 stream).
    Errors (unknown port, no alternates, LLM failure) are raised, never hidden.
    """
    llm_utils.reset_usage()
    # Diverted ships = PortWatch mean daily calls x closure share (agents/demand.py); the dataset's own
    # count is kept as dataset_vessels_affected. Canals/straits fall back to the dataset count.
    event = demand.apply_to_event(event)
    state = SupplyPulseState(event=event, enforce_gate=enforce_gate, enforce_relevance=enforce_relevance,
                             relevance=None, gate=None,
                             supervisor_assessment=None, route_output=None, inventory_output=None,
                             financial_output=None, final_decision=None, start_time=time.time(),
                             agents_activated=[], timings={}, progress=progress)
    return build_graph().invoke(state)["final_decision"]


if __name__ == "__main__":
    # Uses the DEVELOPMENT set. The held-out set is only for final evaluation.
    import pandas as pd

    from agents.reference_data import dev_file
    df = pd.read_parquet(dev_file())
    event = df[df["severity"] == "critical"].iloc[0].to_dict()
    result = run_supplypulse(event)
    console.print(f"Status: {result['status']}; response time {result['total_response_time_seconds']} s")
