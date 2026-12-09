"""Financial Auditor Agent.

Prices the capacity split per receiving port: fuel, vessel time and EU ETS carbon are costed with sources
(agents/costs.py); the trade-delay cost is cargo value x extra delay days x r, reported over a grid of r (no single
total) until r has a source (cost model of 1 Dec 2026).
The LLM only explains the computed figures.
"""
from datetime import datetime

from langchain_core.messages import HumanMessage, SystemMessage
from rich import box
from rich.panel import Panel
from rich.table import Table

from agents import costs, trade_value, wardrop
from agents.carbon import calculate_carbon
from agents.llm_utils import console, invoke_with_retry
from agents.reference_data import port_by_id
from agents.route_optimization_agent import (CANAL_FREE_FLOW_DAYS, PORT_FREE_FLOW_DAYS, RHO_MAX, link_times,
                                             ships_per_day)

# A single-port option that pushes the port above the utilisation ceiling RHO_MAX is not a safe plan.
SAFETY_LABEL_OVER = "what-if, exceeds safe capacity"
SAFETY_LABEL_OK = "what-if"

# ── Cost model (decided 1 Dec 2026; sources in agents/costs.py and agents/trade_value.py) ──────────────────
# Parts with a source: fuel (rerouting), vessel time (day rate x delay days), EU ETS carbon.
# Trade delay = cargo value x extra delay days x r, with r not yet sourced: reported as a formula with a table over r,
# and NO single total. Dropped (no source): inventory at risk (exposure is kept as information) and freight % increase.
ALERT_THRESHOLD_USD = {  # ASSUMPTION: alert thresholds by severity; chosen by hand, not tuned.
    "critical": 100_000_000, "high": 50_000_000, "medium": 10_000_000, "low": 1_000_000,
}
FINANCIAL_MAX_TOKENS = 400  # BUILD_PLAN section 2.


def event_year(state):
    """Year of the event, for the EU ETS phase-in.

    ASSUMPTION: if the event has no date, the current year is used (and flagged).
    """
    raw = state.get("event_date")
    try:
        return int(str(raw)[:4]), False
    except (TypeError, ValueError):
        return datetime.now().year, True


def _origin_country(state):
    port = port_by_id(state.get("nearest_port_id"))
    return port.get("country_code") if port else None


def price_split(state, alternates, year):
    """Cost and carbon for each port in the split plan, counting ships placed immediately AND
    ships that wait at anchorage and are served by that port later (A3)."""
    origin_cc = _origin_country(state)
    rows = []
    for a in alternates:
        placed = a.get("vessels_diverted_here", 0)
        waiting = a.get("vessels_waiting_for_here", 0)
        n = placed + waiting
        if n <= 0:
            continue
        carbon = calculate_carbon(a["distance_nm"], n, origin_cc, a.get("country_code"), year)
        rows.append({
            "port": a["name"], "country": a["country"], "vessels": n,
            "vessels_placed": placed, "vessels_waiting": waiting,
            "rerouting_cost_usd": a["estimated_cost_usd"] * n,      # fuel cost (agents/costs.py)
            "travel_time_days": a["travel_time_days"],   # sailing + BPR port time
            "port_time_days": a["port_time_days"],
            "co2_tonnes": carbon["total_co2_tonnes"],
            "ets_coverage_share": carbon["ets_coverage_share"],
            "carbon_cost_usd": carbon["carbon_cost_usd"],
        })
    return rows


def normal_port_time_days(port_id):
    """Port time a ship would have spent at the disrupted port anyway: p_i x (1 + 0.15 u^4) at its static utilisation.

    Cargo ports use PORT_FREE_FLOW_DAYS (ASSUMPTION, C10); open-ocean bypass routes have no port time (0). Closed
    canals and straits: 0, because since 9 Dec 2026 (OPEN_ITEMS B24) their plan's times are already EXTRA times
    relative to the normal canal voyage (waiting ships: the wait; bypass: extra sailing minus the skipped canal
    transit), so subtracting the normal canal transit again would count it twice."""
    port = port_by_id(port_id)
    if not port or port.get("port_type") in ("alternate_route", "chokepoint"):
        return 0.0
    p_i = CANAL_FREE_FLOW_DAYS if port.get("port_type") == "chokepoint" else PORT_FREE_FLOW_DAYS
    u = port.get("current_utilization", 0.0)
    return p_i * (1 + wardrop.BPR_ALPHA * u ** wardrop.BPR_BETA)


def calculate_financial_impact(state, route_output, inventory_output=None):
    """Costs of the split plan (cost model of 1 Dec 2026, see the constants above)."""
    vessels = int(state["vessels_affected"])
    duration_hours = float(state["duration_hours"])
    year, year_assumed = event_year(state)

    alternates = route_output["alternate_ports_analyzed"]
    per_port = price_split(state, alternates, year)
    shipped = sum(r["vessels"] for r in per_port)

    rerouting_cost = sum(r["rerouting_cost_usd"] for r in per_port)          # fuel: ships x nm x USD/nm
    # Delay = the plan's average travel time of ALL ships (sailing + port + any wait at anchorage).
    weighted_delay = (sum(r["travel_time_days"] * r["vessels"] for r in per_port) / shipped) if shipped else 0.0
    all_ships = route_output.get("all_ships_avg_travel_time_days")
    if all_ships is not None and route_output.get("waiting_ships", 0) > 0:
        weighted_delay = all_ships
    # Extra delay (decided 4 Dec 2026, option C): the plan's travel time minus the NORMAL port time the ship would have
    # spent at the disrupted port anyway, p_i x (1 + 0.15 u^4) at that port's own static utilisation u (same BPR rule
    # as at the receiving ports). LIMITATION (OPEN_ITEMS D2): the onward leg to the cargo's destination is not modelled.
    normal = normal_port_time_days(state.get("nearest_port_id"))
    extra_delay = max(weighted_delay - normal, 0.0)
    day_rate = costs.day_rate_usd()
    operational = vessels * day_rate * extra_delay                              # vessel time for the extra days
    carbon_cost = sum(r["carbon_cost_usd"] for r in per_port)
    total_co2 = sum(r["co2_tonnes"] for r in per_port)
    known = rerouting_cost + operational + carbon_cost

    demand = state.get("demand") or {}
    cargo = trade_value.cargo_value(state["nearest_port_name"], duration_hours, demand.get("closure_share"))
    per_unit_r = cargo["cargo_value_usd"] * extra_delay if cargo["available"] else None
    delay_table = ([{"r_per_day": r, "delay_cost_usd": per_unit_r * r, "total_with_delay_usd": known + per_unit_r * r}
                    for r in costs.TIME_COST_RATE_GRID] if per_unit_r is not None else [])

    parts = {"rerouting_cost": rerouting_cost, "operational_cost": operational, "carbon_penalty": carbon_cost}
    shares = {k: (round(100 * v / known, 1) if known else 0.0) for k, v in parts.items()}   # of the costs WITHOUT delay
    return {
        **parts,
        "costs_excluding_delay": known,
        "cost_shares_excluding_delay_pct": shares,
        "delay_cost": {
            "formula": "cargo value x extra delay days x r",
            "cargo_value_usd": cargo["cargo_value_usd"], "cargo": cargo,
            "delay_days": round(extra_delay, 2),
            "usd_per_unit_r": per_unit_r,
            "r_source": costs.TIME_COST_RATE_SOURCE,
            "r_grid_note": "ASSUMPTION: sensitivity grid only, not a value for r",
            "table": delay_table,
        },
        "total_impact": None,
        "total_note": "No single total: the trade-delay cost depends on r, which has no source yet.",
        "day_rate_usd": round(day_rate),
        "day_rate_source": "Sun R. et al. (2026), p. 11, Eqs. 5-6, at 18,875 TEU (Table 9)",
        "day_rate_limitation": costs.DAY_RATE_LIMITATION,
        "operational_cost_sensitivity": {name: vessels * rate * extra_delay
                                         for name, rate in costs.DAY_RATE_SENSITIVITY.items()},
        "fuel_cost_usd_per_nm": round(costs.fuel_cost_usd_per_nm(), 2),
        "delay_days": round(weighted_delay, 2),
        "delay_basis": "average travel time of all ships (sailing + port + any wait), the plan's own model",
        "normal_port_time_days": round(normal, 3),
        "extra_delay_days": round(extra_delay, 2),
        "extra_delay_basis": ("travel time minus the normal port time at the disrupted port, p_i x (1 + 0.15 u^4) at its "
                              "static utilisation; onward leg to the destination not modelled (D2)"),
        "vessels_affected": vessels,
        "duration_hours": duration_hours,
        "per_port": per_port,
        "excess_ships_waiting": route_output.get("excess_ships", 0),
        "avg_wait_of_waiting_days": route_output.get("avg_wait_of_waiting_days", 0.0),
        # The split plan scored by the ONE evaluator at full capacity: used ONLY to compare with the
        # single-port options (same model); costs above use the plan's own travel time.
        "split_plan_evaluator": route_output["evaluator_full_capacity"],
        "carbon_details": {
            "total_co2_tonnes": round(total_co2, 2),
            "carbon_cost_usd": round(carbon_cost, 2),
            "ets_year": year,
            "ets_year_assumed": year_assumed,
            "per_port_coverage": {r["port"]: r["ets_coverage_share"] for r in per_port},
            "berth_emissions_modelled": False,
            "regulation": "EU ETS, Directive (EU) 2023/959",
        },
    }


def calculate_pareto_options(state, alternates, year, single_port_evaluator):
    """Single-port options (all ships to one port), for the cost / carbon / time trade-off.

    Delay and waiting come from the ONE evaluator at full capacity C_i (agents/evaluation.py), the same
    one that scores the split plan in the comparison (route_output['evaluator_full_capacity']), so the
    numbers compared side by side come from the same model.
    """
    vessels = int(state["vessels_affected"])
    per_day = ships_per_day(vessels, state["duration_hours"])
    origin_cc = _origin_country(state)
    options = []
    for a in alternates:
        ev = single_port_evaluator[a["name"]]
        if ev["travel_time_days"] is None:      # no room at all at this port: not a usable option
            continue
        vc = link_times(a, per_day)["volume_ratio"]
        carbon = calculate_carbon(a["distance_nm"], vessels, origin_cc, a.get("country_code"), year)
        cost = a["estimated_cost_usd"] * vessels
        over = vc is not None and vc > RHO_MAX + 1e-9
        options.append({
            "port": a["name"], "country": a["country"], "cost_usd": cost,
            "exceeds_safe_capacity": over,
            "safety_label": SAFETY_LABEL_OVER if over else SAFETY_LABEL_OK,
            "delay_days": ev["travel_time_days"], "delay_basis": ev["basis"],
            "queued_share": ev["queued_share"], "waiting_ships": ev["waiting_ships"],
            "avg_wait_of_waiting_days": ev["avg_wait_of_waiting_days"],
            "volume_ratio": vc, "sailing_time_days": a["sailing_time_days"],
            "distance_nm": a["distance_nm"], "carbon_usd": carbon["carbon_cost_usd"],
            "co2_tonnes": carbon["total_co2_tonnes"], "risk": a["risk_level"],
            "total_cost_usd": cost + carbon["carbon_cost_usd"],
        })
    if not options:
        return []
    winners = [
        ("Min Cost", "Cost-priority operators", min(options, key=lambda x: (x["cost_usd"], x["co2_tonnes"], x["delay_days"]))),
        ("Min Carbon", "Lowest CO2", min(options, key=lambda x: (x["co2_tonnes"], x["cost_usd"], x["delay_days"]))),
        ("Min Time", "Time-priority (travel time, all ships to one port)",
         min(options, key=lambda x: (x["delay_days"], x["cost_usd"], x["co2_tonnes"]))),
    ]
    # Each port appears ONCE, with every tag it wins (e.g. "Min Cost + Min Carbon").
    grouped = {}
    for tag, best_for, o in winners:
        g = grouped.setdefault(o["port"], {**o, "tags": [], "best_for": [], "kind": "single-port option"})
        g["tags"].append(tag)
        g["best_for"].append(best_for)
    for g in grouped.values():
        g["option"] = " + ".join(g["tags"])
    return list(grouped.values())


SYSTEM_PROMPT = """You are the Financial Auditor Agent in SupplyPulse.
All figures were calculated by deterministic code. Explain them in plain language.
Use only the numbers given. Do not invent numbers, savings, probabilities or insurance decisions.
Keep the split plan (the recommendation) and the single-port what-if options clearly apart."""


# Section headings used in the prompt. The number-and-wording check
# (experiments/llm_number_check.py) uses them to know what each number is.
SPLIT_HEADING = "SPLIT PLAN"
SINGLE_HEADING = "SINGLE-PORT OPTIONS"


PART_NAMES = {"rerouting_cost": "fuel for rerouting", "operational_cost": "vessel time", "carbon_penalty": "EU ETS carbon"}


def build_user_prompt(state, fin, alert, threshold, pareto):
    vessels = int(state["vessels_affected"])
    sh = fin["cost_shares_excluding_delay_pct"]
    dc = fin["delay_cost"]
    largest = max(PART_NAMES, key=lambda k: fin[k])
    if dc["usd_per_unit_r"] is not None:
        c = dc["cargo"]
        delay_lines = (f"- Cargo on the diverted ships: {c['cargo_tonnes']:,} t worth ${dc['cargo_value_usd']:,.0f} "
                       f"(PortWatch trade volume x {c['usd_per_tonne']:,} USD per tonne)\n"
                       f"- Trade-delay cost = cargo value x {dc['delay_days']} extra days x r, where r is the daily time cost "
                       f"as a share of the cargo value\n"
                       + "\n".join(f"- If r = {round(row['r_per_day'] * 100, 2)}% per day: ${row['delay_cost_usd']:,.0f}"
                                    for row in dc["table"]))
    else:
        delay_lines = "- Cargo value not available for this location, so no trade-delay cost is computed"
    split = "\n".join(f"- {r['port']}: {r['vessels']} ships, travel time {r['travel_time_days']} d, "
                      f"rerouting ${r['rerouting_cost_usd']:,.0f}" for r in fin["per_port"])
    # Compare like with like: single-port REROUTING cost vs split-plan REROUTING cost.
    # "lower"/"higher" is decided by code, so the LLM does not have to compare numbers.
    def cmp(a, b):
        return "lower than" if a < b else "higher than" if a > b else "equal to"
    split_co2 = fin["carbon_details"]["total_co2_tonnes"]
    ev = fin["split_plan_evaluator"]
    pct = lambda share: round(100 * share)
    opts = "\n".join(
        f"- {o['option']}: {o['port']} [{o['safety_label']}; port at {round(o['volume_ratio'] * 100) if o['volume_ratio'] is not None else 'n/a'}% "
        f"of capacity, safe limit {round(RHO_MAX * 100)}%]: rerouting cost ${o['cost_usd']:,.0f} "
        f"({cmp(o['cost_usd'], fin['rerouting_cost'])} the split plan rerouting cost ${fin['rerouting_cost']:,.0f}); "
        f"average travel time {o['delay_days']} d ({cmp(o['delay_days'], ev['travel_time_days'])} the split plan "
        f"{ev['travel_time_days']} d at full capacity), {pct(o['queued_share'])}% of ships wait "
        f"(split plan at full capacity {pct(ev['queued_share'])}%); "
        f"CO2 {o['co2_tonnes']:,.0f} t ({cmp(o['co2_tonnes'], split_co2)} the split plan {split_co2:,.0f} t)"
        for o in pareto)
    return f"""Port disruption: {state['nearest_port_name']} (severity {state['severity'].upper()}), {vessels} ships affected

{SPLIT_HEADING} (this is the recommendation: ships shared across ports by a capacity-constrained Wardrop user equilibrium):
{split}
- Average travel time of ALL ships (sailing + port + any waiting) of the split plan: {fin['delay_days']} days
- Ships held at anchorage so that no port exceeds {round(RHO_MAX * 100)}% of capacity: {fin['excess_ships_waiting']}; average wait of a held ship {round(fin['avg_wait_of_waiting_days'], 3)} days (included in the travel time above)

{SPLIT_HEADING} COSTS WITHOUT THE TRADE-DELAY PART (USD; shares computed by code):
- Fuel for rerouting (ships x distance x {fin['fuel_cost_usd_per_nm']} USD per nm): {fin['rerouting_cost']:,.0f} ({sh['rerouting_cost']}%)
- Extra delay: travel time {fin['delay_days']} days minus the normal port time at the disrupted port {fin['normal_port_time_days']} days = {fin['extra_delay_days']} days
- Vessel time ({vessels} ships x {fin['day_rate_usd']:,} USD per day x {fin['extra_delay_days']} extra days): {fin['operational_cost']:,.0f} ({sh['operational_cost']}%)
- EU ETS carbon: {fin['carbon_penalty']:,.0f} ({fin['carbon_details']['total_co2_tonnes']:,.0f} t CO2) ({sh['carbon_penalty']}%)
- Costs without the trade-delay part: {fin['costs_excluding_delay']:,.0f}; the largest of these is {PART_NAMES[largest]}
Alert on the costs without the trade-delay part: {'TRIGGERED' if alert else 'not triggered'} (threshold {threshold:,.0f})

{SPLIT_HEADING} TRADE-DELAY COST (no single value: r has no source yet):
{delay_lines}

{SPLIT_HEADING} AT FULL CAPACITY (the same evaluator scores every option below: each port at 100% of its capacity, ships queue when it is full):
- Average travel time of all ships {ev['travel_time_days']} d; {pct(ev['queued_share'])}% of ships wait

{SINGLE_HEADING} (what-if only, NOT the plan: ALL {vessels} ships sent to ONE port; travel time and waiting from the same evaluator at full capacity):
{opts}

Rules: every time you give a number, say whether it belongs to the "split plan" or to a
"single-port option". Never describe a single-port option figure as the plan. If an option is
marked "exceeds safe capacity", say so. Use only numbers given above. Do not calculate new numbers (no sums, differences or percentages).

Write:
1. COST ASSESSMENT: which costed part of the split plan is largest, and that the trade-delay cost depends on r,
   which has no source yet, so there is no single total (2 sentences). Never add the trade-delay cost to other costs.
2. TRADE-OFF: what the single-port options show about rerouting cost, travel time, waiting and CO2 compared with
   the split plan, using the "lower than / higher than" words given above (2 sentences). Compare rerouting cost with
   rerouting cost; compare travel time with the split plan AT FULL CAPACITY.
3. CAVEAT: one sentence: the vessel day rate is for container ships, while the ships counted include all vessel types."""


def _print(fin, alert, threshold, pareto):
    t = Table(title="Financial Impact (no single total: trade delay depends on r)", box=box.ROUNDED,
              border_style="yellow", header_style="bold yellow")
    t.add_column("Component", min_width=30)
    t.add_column("USD", justify="right", min_width=18)
    for label, key in [("Fuel for rerouting", "rerouting_cost"), ("Vessel time", "operational_cost"),
                       ("EU ETS carbon", "carbon_penalty"), ("Without trade delay", "costs_excluding_delay")]:
        t.add_row(label, f"${fin[key]:,.0f}")
    for row in fin["delay_cost"]["table"]:
        t.add_row(f"Trade delay if r = {row['r_per_day'] * 100:g}%/day", f"${row['delay_cost_usd']:,.0f}")
    console.print(t)
    console.print(f"  Alert (without trade delay): {'TRIGGERED' if alert else 'within threshold'} (threshold ${threshold:,.0f})")
    if pareto:
        p = Table(title="Single-port options (what-if: ALL ships to one port; not the plan)",
                  box=box.ROUNDED, border_style="cyan")
        for c in ["Option", "Port", "Cost", "Travel time (evaluator)", "Ships waiting", "CO2 (t)", "Carbon cost"]:
            p.add_column(c)
        for o in pareto:
            p.add_row(o["option"], o["port"], f"${o['cost_usd']:,.0f}", f"{o['delay_days']} d",
                      f"{round(100 * o['queued_share'])}%",
                      f"{o['co2_tonnes']:,.0f}", f"${o['carbon_usd']:,.0f}")
        console.print(p)


def financial_auditor_agent(state, route_output, inventory_output=None):
    console.print(Panel("[bold yellow]FINANCIAL AUDITOR AGENT[/bold yellow]\n"
                        "Pricing each receiving port, including EU ETS carbon...", border_style="yellow"))
    severity = state["severity"]
    fin = calculate_financial_impact(state, route_output, inventory_output)
    pareto = calculate_pareto_options(state, route_output["alternate_ports_analyzed"],
                                      fin["carbon_details"]["ets_year"], route_output["single_port_evaluator"])
    threshold = ALERT_THRESHOLD_USD[severity]
    alert = fin["costs_excluding_delay"] > threshold    # ASSUMPTION thresholds; delay part excluded (r unsourced)
    _print(fin, alert, threshold, pareto)

    messages = [SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=build_user_prompt(state, fin, alert, threshold, pareto))]
    explanation = invoke_with_retry(messages, FINANCIAL_MAX_TOKENS, agent="financial_auditor")
    console.print(Panel(explanation, border_style="green", title="Financial Auditor Agent: explanation"))

    return {
        "financial_breakdown": fin,
        "financial_alert_triggered": alert,
        "alert_threshold_usd": threshold,
        "carbon_details": fin["carbon_details"],
        "pareto_options": pareto,
        "llm_reasoning": explanation,
        "agent": "financial_auditor",
    }
