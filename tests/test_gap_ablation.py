"""Gap ablation maths and strategies (no dataset needed)."""
import math

import pandas as pd
import pytest

from agents import route_optimization_agent as route
from experiments import gap_ablation as ga


def test_mg1_equals_mm1_when_scv_is_one():
    # M/M/1: Wq = rho / (mu - lambda). lambda = 0.5/day, mu = 1/day -> 1.0 day.
    assert ga.mg1_wait_days(0.5, 1.0, scv=1.0) == pytest.approx(1.0)


def test_mg1_deterministic_service_halves_the_wait():
    # M/D/1 (scv = 0) waits half as long as M/M/1.
    assert ga.mg1_wait_days(0.5, 1.0, scv=0.0) == pytest.approx(0.5)


def test_mg1_unstable_queue_is_infinite():
    assert math.isinf(ga.mg1_wait_days(1.0, 1.0))
    assert math.isinf(ga.mg1_wait_days(2.0, 1.0))
    assert math.isinf(ga.mg1_wait_days(1.0, 0))


def test_mg1_scv_is_labelled_assumption():
    assert ga.SERVICE_TIME_SCV == 1.0


def test_shanghai_case_strategies():
    out = ga.evaluate_case("P001", "critical", 350, 144, 2026)
    assert set(out) == set(ga.STRATEGIES)
    assert out["nearest"]["ports"] == {"Port of Ningbo-Zhoushan": 350}   # nearest by distance (82 nm)
    assert out["nearest"]["planned_overload_share"] == 1.0                # Ningbo above C_i at allocation
    for s in ga.STRATEGIES:
        assert sum(out[s]["ports_all_ships"].values()) == 350               # every ship placed or waiting
        assert out[s]["ets_cost_usd"] == 0                                   # no EU port involved
    for s in ("capped_user_equilibrium", "capped_system_optimal"):
        assert out[s]["max_utilisation"] <= 0.95 + 1e-6
        assert out[s]["unstable_queue_share"] == 0                           # M/G/1 stays stable
    so = out["system_optimal"]["system_total_time"]
    full = [s for s in ga.STRATEGIES if out[s]["waiting_ships"] == 0]
    assert all(so <= out[s]["system_total_time"] + 1e-9 for s in full)


def _port(cap=10.0, util=0.6, sail=2.0, p=1.0, congested=True):
    return {"name": "X", "congested": congested, "port_capacity": cap, "port_utilization": util,
            "sailing_time_days": sail, "free_flow_days": p if congested else 0.0}


def test_fair_port_no_queue_below_capacity():
    f = ga.fair_port(_port(), 3.0, 6.0)                      # room 4/day, 3 arrive
    assert f["E"] == 0 and f["EW"] == 0 and f["placeable"]
    v = (6.0 + 3.0) / 10.0
    assert f["port_days"] == pytest.approx(18.0 * 1.0 * (1 + 0.15 * v ** 4))


def test_fair_port_overload_goes_to_the_queue_not_to_bpr():
    f = ga.fair_port(_port(), 8.0, 6.0)                      # room 4/day, 8 arrive for 6 days
    assert f["E"] == pytest.approx((8.0 - 4.0) * 6.0)        # Newell: E = (x - mu) D
    assert f["EW"] == pytest.approx(24.0 * 8.0 * 6.0 / (2 * 4.0))   # W = x D / (2 mu)
    assert f["port_days"] == pytest.approx(48.0 * 1.15)      # v capped at 1
    assert f["offered_vc"] == pytest.approx(1.4)


def test_fair_port_full_port_is_unplaceable_and_bypass_has_no_queue():
    assert not ga.fair_port(_port(util=1.0), 2.0, 6.0)["placeable"]
    f = ga.fair_port(_port(congested=False), 50.0, 6.0)
    assert f["E"] == 0 and f["port_days"] == 0 and f["sail_port_days"] == pytest.approx(300 * 2.0)


def test_waiting_ships_of_a_capped_plan_are_judged_at_the_ports_that_serve_them():
    out = ga.evaluate_case("P001", "critical", 350, 144, 2026, radius_nm=500)
    m = out["capped_user_equilibrium"]
    assert m["excess_ships"] > 0                                         # its own plan leaves ships waiting
    assert sum(m["ports_all_ships"].values()) == 350                     # ... and they still count
    for s in ga.STRATEGIES:
        r = out[s]
        assert r["travel_time_days"] >= r["travel_time_no_queue_days"] - 1e-12
        if r["waiting_ships"] > 0:
            assert r["total_waiting_ship_days"] == pytest.approx(r["waiting_ships"] * r["avg_wait_of_waiting_days"])


def test_overloading_one_port_shows_up_as_queue_wait():
    # Since 9 Dec 2026 "nearest" waits at the canal (OPEN_ITEMS B24), so all 500 ships are sent to Durban directly.
    alts = route.get_alternate_ports("P045", "critical", 500, 144)
    per_day = 500 / 6
    flows = [per_day if a["name"] == "Port of Durban" else 0.0 for a in alts]
    near = ga.evaluate_allocation(alts, flows, 500, "EG", 2026, per_day, 144)
    assert near["waiting_ships"] > 0 and near["planned_overload_share"] == 1.0
    assert near["queued_share"] == pytest.approx(near["waiting_ships"] / 500, rel=1e-6)
    assert near["port_time_days"] <= 1.15 + 1e-9                         # BPR v capped at 1: p_i * 1.15
    out = ga.evaluate_case("P045", "critical", 500, 144, 2026)
    # SupplyPulse's waiting ships are only those that choose to wait at the canal (the Cape bypass has no queue).
    cue = out["capped_user_equilibrium"]
    assert cue["waiting_ships"] > 0      # exact count vs whole ships below
    assert cue["waiting_ships"] == pytest.approx(cue["ports_all_ships"]["Wait at Suez Canal (Northern Entry)"], abs=1)


def test_service_time_spread_changes_only_queue_waits():
    a = ga.evaluate_case("P001", "critical", 350, 144, 2026, scv=1.0)
    b = ga.evaluate_case("P001", "critical", 350, 144, 2026, scv=0.04)     # Rauca et al. Cs = 0.2
    for s in ga.STRATEGIES:
        for k in ("planned_overload_share", "queued_share", "unstable_queue_share", "travel_time_days", "waiting_ships", "co2_tonnes"):
            assert a[s][k] == b[s][k]
        if a[s]["mg1_wait_days_stable_ports"]:
            assert b[s]["mg1_wait_days_stable_ports"] < a[s]["mg1_wait_days_stable_ports"]


def test_allocations_always_place_every_ship():
    alts = route.get_alternate_ports("P021", "high", 90, 72)
    per_day = route.ships_per_day(90, 72)
    for name, flows in ga.allocations(alts, 90, 72).items():
        if name.startswith("capped_"):
            assert sum(flows) <= per_day + 1e-9          # the rest is excess demand (Rotterdam: 7 ships wait)
        else:
            assert sum(flows) == pytest.approx(per_day)


def _events():
    return pd.DataFrame({
        "event_id": [1, 2, 3],
        "event_date": ["2026-03-01", "2026-03-02", "2025-01-01"],
        "severity": ["critical", "critical", "high"],
        "nearest_port_id": ["P001", "P001", "P021"],
        "vessels_affected": [350, 350, 90],
        "duration_hours": [144, 144, 72],
        "num_mentions": [60, 60, 3],
        "goldstein_scale": [-8.0, -8.0, -1.0],
        "avg_tone": [-9.0, -9.0, -2.5],
    })


def test_run_groups_identical_cases_and_weights_them():
    r = ga.run(_events(), enforce_gate=False)
    assert r["events_in"] == 3 and r["events_evaluated"] == 3 and r["distinct_cases"] == 2
    shanghai = next(c for c in r["cases"] if c["port_id"] == "P001")
    assert shanghai["events"] == 2


def test_run_with_gate_enforced_drops_weak_signals():
    r = ga.run(_events(), enforce_gate=True)
    assert r["events_evaluated"] == 2                                # the weak Rotterdam event is dropped
    assert r["gate_split_by_severity"]["high"]["REJECTED"] == 1


def test_run_requires_explicit_gate_setting():
    from experiments.common import GateSettingError
    with pytest.raises(GateSettingError):
        ga.run(_events(), enforce_gate=None)


def test_cli_requires_gate_flag():
    with pytest.raises(SystemExit):
        ga.main([])


def test_floating_point_noise_is_not_counted_as_waiting():
    out = ga.evaluate_case("P021", "high", 90, 72, 2025)
    within = [s for s in ga.STRATEGIES if out[s]["max_utilisation"] is None or out[s]["max_utilisation"] <= 1]
    assert "free_capacity_split" in within and "capped_user_equilibrium" in within
    for s in within:                         # no link offered more than C_i -> exactly no queue
        assert out[s]["waiting_ships"] == 0 and out[s]["avg_wait_of_waiting_days"] == 0
    for s in set(ga.STRATEGIES) - set(within):
        assert out[s]["waiting_ships"] > 0


def test_capped_plans_never_overload_at_allocation_but_can_queue():
    out = ga.evaluate_case("P001", "critical", 350, 144, 2026, radius_nm=500)
    for s in ("capped_user_equilibrium", "capped_system_optimal"):
        assert out[s]["planned_overload_share"] == 0                  # placed flow stays under 0.95 C_i
    m = out["capped_user_equilibrium"]
    assert 0 <= m["queued_share"] <= 1
