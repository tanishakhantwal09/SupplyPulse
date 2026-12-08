"""Scenario sweep (experiments/scenario_sweep.py): POST /simulate events, one fair evaluator, paired comparison."""
import pytest

from agents import demand, simulation
from experiments import scenario_sweep as ss
from experiments.gap_ablation import STRATEGIES


def test_grid_is_every_cargo_port_by_share_by_duration():
    cargo = ss.cargo_ports()
    assert len(cargo) == 44 and all(p["port_type"] in ("mega_hub", "major_hub", "regional_hub") for p in cargo)
    assert len(cargo) * len(ss.CLOSURE_SHARES) * len(ss.SEVERITIES) == 528
    assert ss.CLOSURE_SHARES == (1.0, 0.5, 0.25) and [ss.DURATION_MAP[s] for s in ss.SEVERITIES] == [144, 72, 36, 12]
    assert set(ss.CANALS) == {"P045", "P049", "P047"}


def test_scenario_is_built_like_post_simulate_and_scored_for_every_strategy():
    r = ss.scenario_row("P001", "high", 0.5)
    ev = demand.apply_to_event(simulation.build_event("P001", "high", 0.5))
    assert r["vessels"] == ev["vessels_affected"] and r["duration_hours"] == 72 and r["demand_source"] == ev["demand"]["source"]
    assert set(STRATEGIES) <= set(r)
    assert ss.scenario_row("P001", "high", 0.5)[ss.SUPPLYPULSE_STRATEGY] == r[ss.SUPPLYPULSE_STRATEGY]   # reproducible


def test_fallback_ports_are_flagged():
    assert ss.uses_fallback("P001") is False                       # Shanghai: many ports within 1,500 nm
    assert ss.uses_fallback(next(p["port_id"] for p in ss.cargo_ports() if p["name"] == "Port of Durban"))


def _row(sp, cso, so, so_overload=0.4):
    def m(t, o=0.0):
        return {"travel_time_days": t, "planned_overload_share": o}
    return {ss.SUPPLYPULSE_STRATEGY: m(sp), "capped_system_optimal": m(cso), "system_optimal": m(so, so_overload),
            "port": "X", "severity": "high", "closure_share": 1.0}


def test_paired_comparison_reports_losses_plainly():
    rows = [_row(3.0, 3.0, 2.5), _row(4.0, 4.1, 4.5), _row(5.0, 4.9, 4.0, 0.8)]
    so = ss.paired(rows, "system_optimal")
    assert so["median_days"] == pytest.approx(0.5) and so["worst_case_max_days"] == pytest.approx(1.0)
    assert so["other_faster_count"] == 2 and so["other_faster_share"] == pytest.approx(2 / 3)
    assert so["other_planned_overload_mean_when_faster"] == pytest.approx(0.6)
    cso = ss.paired(rows, "capped_system_optimal")
    assert cso["tie_count"] == 1 and cso["other_faster_count"] == 1 and cso["supplypulse_faster_count"] == 1


def test_small_run_has_every_report_part():
    r = ss.run(port_ids=["P001", ss.cargo_ports()[-1]["port_id"]], shares=(1.0,), severities=("critical",),
               canal_ids=("P045",))
    assert r["scenarios"] == 2 and set(r["summary"]) == {"equal_weights", "traffic_weighted"}
    assert set(r["paired_supplypulse_minus"]) == {"capped_system_optimal", "system_optimal"}
    assert r["canals_and_straits"]["scenarios"] == 1 and "summary_without_fallback_ports" in r
