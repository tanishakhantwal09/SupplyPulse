"""Wait-or-bypass at canals (OPEN_ITEMS B24, 9 Dec 2026).

Written before the change. Port events must not change at all; canal events get one extra option, "wait at the
canal", with cost D/2 + x*D/(2*mu) (expected closure D days, mu = C - L, Newell fluid queue), next to the bypass,
whose cost is the EXTRA time relative to transiting the canal.
"""
import gzip
import json
import math
import os

import pytest

from agents import evaluation, wardrop
from agents import route_optimization_agent as route
from agents.reference_data import ROOT, port_by_id
from experiments import gap_ablation, scenario_sweep

SUEZ, PANAMA, MALACCA = "P045", "P049", "P047"
CAPE, HORN, LOMBOK = "P046", "P050", "P048"
STRATEGIES = ["nearest", "free_capacity_split", "user_equilibrium", "capped_user_equilibrium", "system_optimal",
              "capped_system_optimal"]


@pytest.fixture(autouse=True)
def _static(monkeypatch):
    monkeypatch.setenv("SUPPLYPULSE_STATIC_UTIL", "1")
    monkeypatch.setenv("SUPPLYPULSE_QUIET", "1")


def wait_link(D, C=50.0, L=40.0, s=0.0):
    return wardrop.Link("wait", s, capacity=C, current_load=L, congested=False, wait_closure_days=D)


def bypass(s):
    return wardrop.Link("bypass", s, congested=False)


# ── the wait cost itself ─────────────────────────────────────────────────────
def test_wait_cost_formula():
    link = wait_link(6.0, C=50.0, L=40.0)            # mu = 10
    assert wardrop.travel_time(link, 0.0) == pytest.approx(3.0)
    assert wardrop.travel_time(link, 20.0) == pytest.approx(3.0 + 20.0 * 6.0 / (2 * 10.0))
    assert wardrop.marginal_time(link, 20.0) == pytest.approx(3.0 + 20.0 * 6.0 / 10.0)
    assert wardrop.port_time(link, 20.0) == 0.0 and wardrop.volume_ratio(link, 20.0) is None


def test_wait_link_never_capped_and_unusable_without_room():
    assert wait_link(6.0).cap_flow == math.inf
    assert not wait_link(6.0, C=40.0, L=40.0).usable          # mu = 0: no room after reopening
    assert wait_link(6.0, C=50.0, L=40.0).usable


# ── synthetic equilibria ─────────────────────────────────────────────────────
def test_very_short_closure_mostly_waits():
    r = wardrop.solve([wait_link(0.1), bypass(9.0)], 20.0, wardrop.UE)
    assert r["flows"][0] / 20.0 > 0.9


def test_very_long_closure_all_bypass():
    r = wardrop.solve([wait_link(60.0), bypass(9.0)], 20.0, wardrop.UE)
    assert r["flows"][0] == 0.0 and r["flows"][1] == pytest.approx(20.0)


def test_break_even_costs_equal():
    links = [wait_link(6.0), bypass(9.0)]
    r = wardrop.solve(links, 40.0, wardrop.UE)
    x = r["flows"][0]
    assert 0 < x < 40.0
    assert wardrop.travel_time(links[0], x) == pytest.approx(9.0, abs=1e-6)      # UE: equal costs
    assert x == pytest.approx(2 * 10.0 * (9.0 - 3.0) / 6.0, rel=1e-6)            # closed form


def test_break_even_all_wait_boundary():
    # Everyone waits exactly when D/2 + lam*D/(2 mu) <= bypass time.
    lam, D, mu = 10.0, 6.0, 10.0
    s = D / 2 + lam * D / (2 * mu)                                                # = 6.0
    r = wardrop.solve([wait_link(D), bypass(s + 1e-6)], lam, wardrop.UE)
    assert r["flows"][0] == pytest.approx(lam, rel=1e-6)


def test_so_waits_less_than_ue():
    links = [wait_link(6.0), bypass(9.0)]
    ue = wardrop.solve(links, 40.0, wardrop.UE)["flows"][0]
    so = wardrop.solve(links, 40.0, wardrop.SO)["flows"][0]
    assert so == pytest.approx(ue / 2, rel=1e-6)
    assert wardrop.marginal_time(links[0], so) == pytest.approx(9.0, abs=1e-6)


def test_wait_flow_within_demand():
    for D in (0.01, 1.0, 6.0, 20.0, 100.0):
        r = wardrop.solve([wait_link(D), bypass(9.0)], 30.0, wardrop.UE)
        assert -1e-12 <= r["flows"][0] <= 30.0 + 1e-9


# ── canal events in the model ────────────────────────────────────────────────
def canal_alts(pid=SUEZ, hours=144.0, vessels=300):
    return route.get_alternate_ports(pid, "critical", vessels, hours)


@pytest.mark.parametrize("pid", [SUEZ, PANAMA, MALACCA])
def test_canal_event_has_one_wait_option(pid):
    alts = canal_alts(pid)
    waits = [a for a in alts if a.get("wait")]
    assert len(waits) == 1
    w = waits[0]
    canal = port_by_id(pid)
    assert w["link_type"] == "wait_at_canal" and w["distance_nm"] == 0.0 and w["sailing_time_days"] == 0.0
    assert w["closure_days"] == pytest.approx(evaluation.event_days(144.0))
    assert w["port_capacity"] == canal["vessel_capacity"]


def test_port_event_has_no_wait_option():
    assert not any(a.get("wait") for a in route.get_alternate_ports("P001", "critical", 300, 144.0))


def test_same_choice_set_for_every_strategy():
    """Every strategy is offered exactly the same options (wait included); none has one the others lack."""
    alts = canal_alts()
    flows = gap_ablation.allocations(alts, 300, 144.0)
    for name in gap_ablation.STRATEGIES:
        assert len(flows[name]) == len(alts), name
    capped = [route.to_link(a, capped=True) for a in alts]
    uncapped = [route.to_link(a) for a in alts]
    assert [l.name for l in capped] == [l.name for l in uncapped] == [a["name"] for a in alts]
    assert [l.usable for l in capped] == [l.usable for l in uncapped]
    assert [l.is_wait for l in capped] == [l.is_wait for l in uncapped] == [bool(a.get("wait")) for a in alts]


def test_nearest_picks_wait():
    alts = canal_alts()
    flows = gap_ablation.allocations(alts, 300, 144.0)["nearest"]
    i = next(i for i, a in enumerate(alts) if a.get("wait"))
    assert flows[i] > 0 and sum(f for j, f in enumerate(flows) if j != i) == 0


def test_bypass_and_wait_measured_to_the_same_endpoint():
    """Bypass cost = EXTRA time via the bypass relative to transiting the canal; a waiting ship has no extra
    sailing (after the wait it makes its normal canal voyage)."""
    alts = {a["port_id"] if not a.get("wait") else "wait": a for a in canal_alts(SUEZ)}
    extra = route.BYPASS_EXTRA_NM[(SUEZ, CAPE)]
    assert extra == pytest.approx(10694.69 - 6889.98)          # Vaca-Cabrero et al. 2024, Table 4, p. 10
    assert alts[CAPE]["distance_nm"] == pytest.approx(extra)
    assert alts[CAPE]["sailing_time_days"] == pytest.approx(
        extra / route.SAILING_SPEED_NM_PER_DAY - route.CANAL_FREE_FLOW_DAYS, abs=1e-3)
    w = alts["wait"]
    assert w["sailing_time_days"] == 0.0 and w["distance_nm"] == 0.0 and w["free_flow_days"] == 0.0
    # With no closure left and no queue the wait option costs nothing extra: the normal canal voyage.
    assert wardrop.travel_time(route.to_link({**w, "closure_days": 1e-12}), 0.0) == pytest.approx(0.0, abs=1e-9)
    # Panama uses its listed extra distance; Malacca keeps the great-circle distance (ASSUMPTION).
    horn = next(a for a in canal_alts(PANAMA) if a["port_id"] == HORN)
    assert horn["distance_nm"] == pytest.approx(route.BYPASS_EXTRA_NM[(PANAMA, HORN)])
    lombok = next(a for a in canal_alts(MALACCA) if a["port_id"] == LOMBOK)
    m, l = port_by_id(MALACCA), port_by_id(LOMBOK)
    assert lombok["distance_nm"] == route.haversine_nm(m["lat"], m["lon"], l["lat"], l["lon"])


def test_evaluator_scores_waiting_ships():
    alts = canal_alts()
    i = next(i for i, a in enumerate(alts) if a.get("wait"))
    lam, days = 300 / 6.0, 6.0
    flows = [lam if j == i else 0.0 for j in range(len(alts))]
    ev = evaluation.evaluate(alts, flows, lam, days)
    w = alts[i]
    mu = w["port_capacity"] * (1 - w["port_utilization"])
    wait = days / 2 + lam * days / (2 * mu)
    assert ev["travel_time_days"] == pytest.approx(wait)
    assert ev["waiting_ships"] == pytest.approx(lam * days)
    assert ev["queued_share"] == pytest.approx(1.0)
    assert ev["planned_overload_share"] == 0.0
    assert ev["travel_time_no_queue_days"] == pytest.approx(0.0)


def test_waiting_ships_emit_no_extra_co2():
    alts = canal_alts()
    i = next(i for i, a in enumerate(alts) if a.get("wait"))
    flows = [50.0 if j == i else 0.0 for j in range(len(alts))]
    m = gap_ablation.evaluate_allocation(alts, flows, 300, "EG", 2026, 50.0, 144.0)
    assert m["co2_tonnes"] == 0.0 and m["ets_cost_usd"] == 0.0


# ── port events: bit-for-bit identical to the promoted sweep ─────────────────
def _promoted_sweep():
    with gzip.open(ROOT / "experiments" / "results" / "scenario_sweep.json.gz", "rt") as f:
        return json.load(f)["results"]


def test_port_scenarios_bit_for_bit_unchanged():
    """All 528 port scenarios of the promoted sweep (951c0b7) give exactly the same metrics."""
    old = _promoted_sweep()["cases"]
    assert len(old) == 528
    for r in old:
        new = scenario_sweep.scenario_row(r["port_id"], r["severity"], r["closure_share"])
        for s in gap_ablation.STRATEGIES:
            for k, v in r[s].items():
                assert new[s][k] == v, (r["port_id"], r["severity"], r["closure_share"], s, k)


# ── agents, number check, replay label ───────────────────────────────────────
def _route_prompt(pid):
    plan = route.plan_routes(pid, "critical", 300, 144.0)
    return route.build_user_prompt(port_by_id(pid)["name"], "critical", [], plan["alternates"], plan), plan


def test_route_prompt_wait_section_only_for_canals():
    prompt, plan = _route_prompt(SUEZ)
    wait = next(a for a in plan["alternates"] if a.get("wait"))
    assert route.WAIT_HEADING in prompt and f"Ships that wait: {wait['vessels_diverted_here']}" in prompt
    assert '"name": "Wait at' not in prompt                  # the wait numbers appear only in their own section
    port_prompt, _ = _route_prompt("P001")
    assert route.WAIT_HEADING not in port_prompt and "Alternates (computed by code):" in port_prompt


def test_number_check_covers_wait_rows():
    from experiments.llm_number_check import check_text
    prompt, plan = _route_prompt(SUEZ)
    wait = next(a for a in plan["alternates"] if a.get("wait"))
    n, t = wait["vessels_diverted_here"], wait["travel_time_days"]
    good = f"{n} ships wait for the canal to reopen, on average {t} days."
    assert check_text(prompt, good)["ok"]
    invented = check_text(prompt, f"{n + 37} ships wait for the canal to reopen.")
    assert [x["number"] for x in invented["not_from_code"]] == [str(n + 37)]
    # The average wait equals the bypass time in equilibrium (it also appears outside the wait section), so the
    # wording rule is checked on a number that appears only there: the canal's room after reopening.
    mu = round(wait["port_capacity"] - wait["port_capacity"] * wait["port_utilization"], 2)
    assert check_text(prompt, f"After reopening the canal can clear {mu} waiting ships per day.")["ok"]
    wrong_word = check_text(prompt, f"The Cape route handles {mu} ships per day.")
    assert [x["is"] for x in wrong_word["mislabelled"]] == ["wait at the canal"]


def test_financial_normal_time_zero_for_closed_canal():
    from agents import financial_auditor_agent as fa
    assert fa.normal_port_time_days(SUEZ) == 0.0 and fa.normal_port_time_days(PANAMA) == 0.0
    assert fa.normal_port_time_days("P001") > 0.0           # cargo ports unchanged


def test_suez_replay_recorded_with_the_wait_option():
    """Re-recorded 9 Dec 2026 (replaces the 4 Dec run, which had no wait option and needed a label)."""
    from api.main import _replays
    saved = _replays()["suez_critical"]
    assert saved["recorded_utc"][:10] >= "2026-12-09" and saved["git_dirty"] is False
    rows = {r["port"]: r for r in saved["result"]["ship_allocation"]}
    assert rows["Wait at Suez Canal (Northern Entry)"]["link_type"] == route.WAIT_LINK_TYPE
    assert rows["Wait at Suez Canal (Northern Entry)"]["vessels"] > 0


# ── stated canal capacity sensitivity and the sweep's canal table ────────────
def test_stated_capacity_keeps_load_and_restores():
    from agents import port_capacity as pc
    before = pc.canal_room()
    with pc.stated_canal_capacity():
        during = pc.canal_room()
        for name, stated in pc.CANAL_STATED_CAPACITY.items():
            assert during[name]["C"] == pytest.approx(stated, abs=1e-3)
            assert during[name]["L"] == pytest.approx(before[name]["L"], abs=1e-3)     # usual traffic unchanged
    assert pc.canal_room() == before


def test_sweep_canal_table_has_both_capacities_and_wait_share():
    r = scenario_sweep.run(port_ids=["P001"], shares=(1.0,), severities=("critical",), canal_ids=(SUEZ,))
    c = r["canals_and_straits"]
    assert c["strategy_labels"]["nearest"] == "nearest/wait"
    assert c["canal_room"]["Suez Canal (Northern Entry)"]["mu"] > 0
    assert c["stated_capacity"]["canal_room"]["Suez Canal (Northern Entry)"]["C"] == 97.0
    for table in (c, c["stated_capacity"]):
        assert all(0.0 <= v <= 1.0 + 1e-9 for v in table["wait_share"].values())
        assert table["wait_share"]["nearest"] == pytest.approx(1.0)


# ── queued split, self-enforcement, price of anarchy, decomposition (9 Dec 2026) ──
def test_queued_split_adds_up():
    for pid in (SUEZ, "P001"):
        out = gap_ablation.evaluate_case(pid, "critical", 300, 144, 2026)
        for s in gap_ablation.STRATEGIES:
            m = out[s]
            assert m["queued_at_ports_share"] + m["waiting_at_canal_share"] == pytest.approx(m["queued_share"])
            if pid == "P001":
                assert m["waiting_at_canal_share"] == 0.0


def test_self_enforcement_ue_zero_so_positive():
    out = gap_ablation.evaluate_case(SUEZ, "critical", 300, 144, 2026)
    assert out["capped_user_equilibrium"]["bypass_gain_by_waiting_share"] == 0.0     # UE: no one gains by waiting
    so = out["capped_system_optimal"]
    assert so["bypass_gain_by_waiting_share"] == pytest.approx(1.0)                   # SO: every bypass ship would
    assert so["bypass_mean_gain_by_waiting_days"] > 0                                 # gain by waiting instead
    port = gap_ablation.evaluate_case("P001", "critical", 300, 144, 2026)["capped_system_optimal"]
    assert port["bypass_gain_by_waiting_share"] is None


def test_price_of_anarchy_split():
    def row(pid, ue, so, h=144.0, ev=1):
        return {"port_id": pid, "duration_hours": h, "events": ev,
                "capped_user_equilibrium": {"travel_time_days": ue}, "capped_system_optimal": {"travel_time_days": so}}
    rows = [row("P001", 2.0, 2.0), row(SUEZ, 6.0, 5.0, 144.0), row(SUEZ, 3.0, 3.0, 12.0, ev=3)]
    p = gap_ablation.price_of_anarchy(rows)
    assert p["port_events"]["ratio"] == pytest.approx(1.0)
    assert p["canal_events"]["ratio"] == pytest.approx((6 + 9) / 4 / ((5 + 9) / 4))
    assert p["canal_by_duration_hours"]["144.0"]["ratio"] == pytest.approx(1.2)


def test_decomposition_reproduces_the_model_before_9_dec():
    """A (no wait option, great-circle bypass) gives the promoted pre-9-Dec Suez table value (10.331 d, 0a2625f)."""
    with route.canal_model(wait=False, extra_time_bypass=False):
        a = gap_ablation.evaluate_case(SUEZ, "critical", 247, 144, 2026)
    assert a["capped_user_equilibrium"]["travel_time_days"] == pytest.approx(10.331, abs=5e-4)
    assert route._CANAL_MODEL == {"wait": True, "extra_time_bypass": True}           # restored afterwards
