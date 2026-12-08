"""Whole pipeline, offline (no LLM): deterministic numbers, honest failures."""
import pytest

from agents.confidence import MANUAL_LABEL
from agents.langgraph_orchestrator import run_supplypulse
from agents.route_optimization_agent import UnknownPortError
from tests.sample_events import (LIVE_STRONG, LIVE_WEAK, ROTTERDAM_HIGH, SHANGHAI_CRITICAL, SUEZ_CRITICAL,
                                 UNKNOWN_PORT, USER_SIMULATED, WEAK_SIGNAL)

COMPONENTS = ("rerouting_cost", "operational_cost", "carbon_penalty")   # cost model of 1 Dec 2026


def test_shanghai_completes_with_a_code_selected_port():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert r["status"] == "completed"
    assert r["recommended_alternate_port"] == "Port of Ningbo-Zhoushan"    # most ships (1,500 nm candidates)
    assert r["decision"] == "REROUTE"
    assert "confidence" not in r                       # no fixed 91/82/71%
    assert r["signal_gate"]["action"] == "PROCEED"
    d = r["demand"]                                     # PortWatch mean calls x closure share 1.0 x 6 days
    assert d["source"] == "portwatch_mean_calls" and d["closure_share"] == 1.0
    assert d["vessels"] == round(d["mean_daily_calls"] * 6) and r["dataset_vessels_affected"] == 350
    assert sum(a["vessels"] + a["vessels_waiting"] for a in r["ship_allocation"]) == d["vessels"]
    assert r["excess_ships"] == r["waiting_ships"] and r["rho_max"] == 0.95


def test_no_single_total_while_r_has_no_source():
    from agents import costs
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert r["total_financial_impact_usd"] is None
    assert r["costs_excluding_delay_usd"] == pytest.approx(sum(r["cost_breakdown_usd"][k] for k in COMPONENTS))
    assert set(r["cost_breakdown_usd"]) == set(COMPONENTS)        # no inventory at risk, no freight increase
    dc = r["delay_cost"]
    assert dc["formula"] == "cargo value x extra delay days x r" and "Hummels" in dc["r_source"]
    assert [row["r_per_day"] for row in dc["table"]] == list(costs.TIME_COST_RATE_GRID)
    for row in dc["table"]:
        assert row["delay_cost_usd"] == pytest.approx(dc["cargo_value_usd"] * dc["delay_days"] * row["r_per_day"], rel=1e-2)


def test_cost_parts_use_the_sourced_constants():
    from agents import costs
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert costs.fuel_cost_usd_per_nm() == pytest.approx(1027 / 3.114 * 0.5)                  # about 164.9 USD/nm
    assert costs.day_rate_usd() == pytest.approx((0.5977 + 1.093) * 18875 + 4835.7 + 1249.3)   # about 37,997 USD/day
    ships = r["demand"]["vessels"]
    extra = r["delay_cost"]["delay_days"]
    assert r["cost_breakdown_usd"]["operational_cost"] == pytest.approx(ships * costs.day_rate_usd() * extra, rel=1e-2)
    assert len(r["cost_notes"]["operational_cost_sensitivity"]) == 2 and "container-ship" in r["cost_notes"]["day_rate_limitation"]


def test_exposure_counts_each_tonne_once():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    inv = r["inventory_analysis"]
    assert sum(a["cargo_share"] for a in inv) == pytest.approx(1.0, abs=2e-3)   # shares are rounded to 3 decimals
    assert sum(a["exposure_value"] for a in inv) == pytest.approx(r["inventory_exposure_usd"])
    assert r["inventory_exposure_usd"] == pytest.approx(r["delay_cost"]["cargo_value_usd"])     # the same cargo, once


def test_shanghai_travel_time_is_plausible_and_under_the_ceiling():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert r["allocation_method"] == "capped_user_equilibrium"
    assert r["travel_time_days"] < 7                 # was 74 days with alpha=1.5 and no spreading
    assert all(a["utilisation"] is None or a["utilisation"] <= 0.95 + 1e-3 for a in r["ship_allocation"])


def test_small_event_fits_and_ports_below_the_ceiling_share_one_time():
    small = {**SHANGHAI_CRITICAL, "severity": "low", "duration_hours": 12, "closure_share": 0.25}
    r = run_supplypulse(small)
    assert r["excess_ships"] == 0
    below = [a for a in r["ship_allocation"] if a["vessels"] > 0 and a["utilisation"] < 0.95 - 1e-3]
    assert below
    assert max(a["travel_time_days"] for a in below) - min(a["travel_time_days"] for a in below) < 1e-2


def test_whole_ships_and_exact_ships_agree():
    """vessels = largest-remainder rounding of vessels_exact; vessels_per_day is the unrounded flow."""
    r = run_supplypulse(SHANGHAI_CRITICAL)
    placed = sum(a["vessels"] for a in r["ship_allocation"])
    assert sum(a["vessels_exact"] for a in r["ship_allocation"]) == pytest.approx(placed, abs=0.05)
    assert all(abs(a["vessels"] - a["vessels_exact"]) < 1 for a in r["ship_allocation"])
    assert "largest remainder" in r["ship_rounding_note"]


def test_a_full_port_is_marked_at_cap_and_is_not_slower_than_T():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    full = [a for a in r["ship_allocation"] if a["at_cap"]]
    assert full                                                  # Shanghai fills at least one port to 95%
    for a in full:
        assert a["utilisation"] == pytest.approx(0.95, abs=1e-3)
        assert a["travel_time_days"] <= r["equilibrium_time_days"] + 1e-3
    assert all(not a["at_cap"] for a in r["ship_allocation"] if a["utilisation"] is None)
    rec = next(a for a in r["ship_allocation"] if a["port"] == r["recommended_alternate_port"])
    assert r["recommended_port_at_cap"] == rec["at_cap"]


def test_bypass_route_takes_the_overflow_so_nothing_waits():
    r = run_supplypulse(SUEZ_CRITICAL)
    assert r["excess_ships"] == 0
    assert any(a["link_type"] == "open_ocean_bypass" and a["vessels"] > 0 for a in r["ship_allocation"])


def test_no_eu_ets_cost_for_asia_only_voyages():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert r["cost_breakdown_usd"]["carbon_penalty"] == 0


def test_rotterdam_pays_ets_with_2025_phase_in():
    r = run_supplypulse(ROTTERDAM_HIGH)
    assert r["status"] == "completed"
    assert r["carbon_details"]["ets_year"] == 2025
    assert r["cost_breakdown_usd"]["carbon_penalty"] > 0
    coverage = r["carbon_details"]["per_port_coverage"]
    assert coverage.get("Port of Felixstowe", 0.5) == 0.5   # UK is outside the EU ETS
    assert all(v in (0.5, 1.0) for v in coverage.values())


def test_runs_are_deterministic():
    a, b = run_supplypulse(SUEZ_CRITICAL), run_supplypulse(SUEZ_CRITICAL)
    assert a["costs_excluding_delay_usd"] == b["costs_excluding_delay_usd"]
    assert a["delay_cost"]["table"] == b["delay_cost"]["table"]
    assert a["ship_allocation"] == b["ship_allocation"]


def test_live_weak_signal_is_gated_and_no_agent_runs(fake_relevance):
    fake_relevance(0.9)
    r = run_supplypulse(LIVE_WEAK)
    assert r["status"] == "gated" and r["stopped_by"] == "signal_gate" and r["relevance"]["relevant"] is True
    assert r["signal_gate"]["enforced"] is True
    assert r["agents_activated"] == []
    assert "recommended_alternate_port" not in r


def test_live_strong_signal_runs(fake_relevance):
    fake_relevance(0.9)
    r = run_supplypulse(LIVE_STRONG)
    assert r["status"] == "completed" and r["relevance"]["applied"] is True
    assert r["signal_gate"]["action"] == "PROCEED" and r["signal_gate"]["enforced"] is True


@pytest.mark.parametrize("event", [WEAK_SIGNAL, USER_SIMULATED], ids=["dataset-event", "user-simulation"])
def test_manual_scenario_always_runs_but_shows_the_gate(event):
    r = run_supplypulse(event)
    assert r["status"] == "completed"                     # weak signal, but the user confirmed it
    g = r["signal_gate"]
    assert g["enforced"] is False
    assert g["label"] == MANUAL_LABEL
    assert g["action"] == "REJECTED" and g["score"] == pytest.approx(0.1215, abs=1e-3)


def test_live_event_not_relevant_stops_before_the_gate(fake_relevance):
    """Order for live events: relevance -> gate -> agents (8 Dec 2026, B2/B19)."""
    fake_relevance(0.2)
    r = run_supplypulse(LIVE_STRONG)                       # strong signal, but not about shipping
    assert r["status"] == "gated" and r["stopped_by"] == "relevance" and r["decision"] == "NOT_RELEVANT"
    assert r["agents_activated"] == [] and r["signal_gate"]["reached"] is False
    r = run_supplypulse({**LIVE_STRONG, "source_url": "https://n.com/doctor-arrested-in-multan"})
    assert r["stopped_by"] == "relevance" and r["relevance"]["keyword_pass"] is False and r["relevance"]["score"] is None


def test_classifier_failure_stops_a_live_run_and_says_so():
    from agents.relevance import RelevanceUnavailable
    with pytest.raises(RelevanceUnavailable):
        run_supplypulse(LIVE_STRONG)                       # conftest: the classifier is unavailable offline


@pytest.mark.parametrize("event", [WEAK_SIGNAL, USER_SIMULATED], ids=["dataset-event", "user-simulation"])
def test_relevance_is_not_applied_to_manual_or_dataset_events(event):
    r = run_supplypulse(event)                             # the classifier would raise if it were called
    assert r["relevance"]["applied"] is False and r["status"] == "completed"


def test_gate_can_be_forced_for_experiments(fake_relevance):
    fake_relevance(0.9)
    assert run_supplypulse(WEAK_SIGNAL, enforce_gate=True)["status"] == "gated"
    assert run_supplypulse(LIVE_WEAK, enforce_gate=False)["status"] == "completed"


def test_unknown_port_fails_loudly():
    with pytest.raises(UnknownPortError):
        run_supplypulse(UNKNOWN_PORT)


def test_usage_and_timings_are_recorded():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert set(r["agent_timings_seconds"]) >= {"supervisor", "route_optimization", "inventory", "financial_auditor"}
    assert r["llm_usage"]["calls"] == 4
    assert r["llm_model"] == "openai/gpt-oss-20b"


def test_manual_run_reason_says_agents_ran():
    r = run_supplypulse(WEAK_SIGNAL)
    assert r["status"] == "completed" and "agents ran anyway" in r["signal_gate"]["reason"]
    forced = run_supplypulse(WEAK_SIGNAL, enforce_gate=True)
    assert forced["status"] == "gated" and "agents not activated" in forced["signal_gate"]["reason"]


@pytest.mark.parametrize("event", [SHANGHAI_CRITICAL, SUEZ_CRITICAL, ROTTERDAM_HIGH], ids=["shanghai", "suez", "rotterdam"])
def test_single_port_options_list_each_port_once(event):
    opts = run_supplypulse(event)["single_port_options"]
    ports = [o["port"] for o in opts]
    assert len(ports) == len(set(ports))                                   # no port listed twice
    assert sorted(t for o in opts for t in o["tags"]) == ["Min Carbon", "Min Cost", "Min Time"]
    for o in opts:
        assert o["option"] == " + ".join(o["tags"]) and o["kind"] == "single-port option"


def test_timing_condition_is_recorded():
    r = run_supplypulse(SHANGHAI_CRITICAL)            # tests run with static utilisation and no LLM
    assert r["timing_condition"]["portwatch"] == "static"
    assert r["timing_condition"]["llm_client"] == "disabled"


def test_timing_condition_cold_and_warm():
    from agents.langgraph_orchestrator import timing_condition
    live = {"alternate_ports_analyzed": [{"utilization_source": "portwatch_live"},
                                         {"utilization_source": "portwatch_cache"}]}
    cached = {"alternate_ports_analyzed": [{"utilization_source": "portwatch_cache"},
                                           {"utilization_source": "static"}]}
    assert timing_condition(live)["portwatch"] == "cold"
    assert timing_condition(cached)["portwatch"] == "warm"
    assert timing_condition(None)["portwatch"] == "static"


def test_sample_event_routes_follow_the_dataset_rule():
    from agents.reference_data import routes_calling_at
    assert SHANGHAI_CRITICAL["affected_routes"] == ["R001", "R002", "R003", "R004", "R005", "R006", "R010"]
    assert routes_calling_at("P001") == SHANGHAI_CRITICAL["affected_routes"]


def test_single_port_options_carry_a_safety_label():
    r = run_supplypulse(SHANGHAI_CRITICAL)
    assert r["single_port_options"]
    for o in r["single_port_options"]:
        assert o["safety_label"] in ("what-if", "what-if, exceeds safe capacity")
        assert o["exceeds_safe_capacity"] == (o["volume_ratio"] is not None and o["volume_ratio"] > 0.95 + 1e-9)


def test_financial_prompt_gives_shares_and_forbids_new_numbers():
    from agents import financial_auditor_agent as fa
    from agents.route_optimization_agent import route_optimization_agent
    from agents import demand
    event = demand.apply_to_event(SHANGHAI_CRITICAL)
    route = route_optimization_agent(event)
    fin = fa.calculate_financial_impact(event, route)
    assert sum(fin["cost_shares_excluding_delay_pct"].values()) == pytest.approx(100, abs=0.5)
    opts = fa.calculate_pareto_options(event, route["alternate_ports_analyzed"], 2026, route["single_port_evaluator"])
    prompt = fa.build_user_prompt(event, fin, True, 1e8, opts)
    assert "Use only numbers given above" in prompt and "no single value: r has no source yet" in prompt
    assert "Never add the trade-delay cost" in prompt and "inventory at risk" not in prompt.lower()
    assert "exceeds safe capacity" in prompt                    # all-to-one-port options overload the port
    ev = route["evaluator_full_capacity"]
    assert f"the split plan {ev['travel_time_days']} d at full capacity" in prompt   # compared on the same basis
    assert "held at anchorage so that no port exceeds 95% of capacity" in prompt


def test_single_port_options_and_split_plan_come_from_the_same_evaluator():
    """Every number compared side by side comes from the ONE evaluator the gap ablation uses."""
    from experiments import gap_ablation as ga
    r = run_supplypulse(SHANGHAI_CRITICAL)
    vessels = r["demand"]["vessels"]
    ab = ga.evaluate_case("P001", "critical", vessels, 144, 2026)
    ev = r["evaluator_full_capacity"]
    assert ev["travel_time_days"] == round(ab["capped_user_equilibrium"]["travel_time_days"], 3)
    assert ev["queued_share"] == round(ab["capped_user_equilibrium"]["queued_share"], 3)
    ningbo = next(o for o in r["single_port_options"] if o["port"] == "Port of Ningbo-Zhoushan")
    assert ningbo["delay_days"] == round(ab["nearest"]["travel_time_days"], 3)           # all ships to Ningbo
    assert ningbo["queued_share"] == round(ab["nearest"]["queued_share"], 3)
    assert ningbo["delay_days"] > ev["travel_time_days"]          # overloading one port is NOT faster
    assert "evaluator" in ningbo["delay_basis"]


def test_suez_demand_comes_from_portwatch_transits():
    r = run_supplypulse(SUEZ_CRITICAL)
    assert r["demand"]["source"] == "portwatch_mean_calls" and r["demand"]["vessels"] == round(41.18 * 6)
    assert r["dataset_vessels_affected"] == 500


def test_supervisor_prompt_wording_rules():
    from agents import demand
    from agents.supervisor_agent import SYSTEM_PROMPT, build_user_prompt
    prompt = build_user_prompt(demand.apply_to_event(SHANGHAI_CRITICAL))
    assert "nearest" not in prompt.lower()                        # nothing invites "divert to the nearest port"
    assert "nearest" in SYSTEM_PROMPT and "freight-rate increase" in SYSTEM_PROMPT
    assert "Freight-rate increase estimate (event information only, not costed): 48.0%" in prompt
    assert "does NOT cost the\n   freight-rate change" in SYSTEM_PROMPT       # it was dropped from the cost model
    assert "mean daily PortWatch calls" in prompt


def test_route_prompt_says_filled_up_to_the_ceiling():
    from agents.route_optimization_agent import build_user_prompt, plan_routes
    plan = plan_routes("P001", "critical", 592, 144)
    prompt = build_user_prompt("Port of Shanghai", "critical", [], plan["alternates"], plan)
    assert "ports are filled up to 95% of capacity" in prompt
    assert "held at anchorage so that no port exceeds 95% of capacity" in prompt


def test_extra_delay_subtracts_the_normal_port_time_at_the_disrupted_port():
    """Option C (4 Dec 2026): extra delay = travel time - p_i (1 + 0.15 u^4) at the disrupted port's static utilisation."""
    from agents import financial_auditor_agent as fa
    from agents.reference_data import port_by_id
    u = port_by_id("P001")["current_utilization"]
    assert fa.normal_port_time_days("P001") == pytest.approx(1.0 * (1 + 0.15 * u ** 4))
    assert fa.normal_port_time_days("P046") == 0.0                         # open-ocean bypass: no port time
    r = run_supplypulse(SHANGHAI_CRITICAL)
    expected = r["all_ships_avg_travel_time_days"] - fa.normal_port_time_days("P001")
    assert r["delay_cost"]["delay_days"] == pytest.approx(expected, abs=0.01)
    assert r["delay_cost"]["formula"] == "cargo value x extra delay days x r"
