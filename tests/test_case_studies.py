"""Case studies (EXPERIMENTS "Case studies: protocol" + addendum): the tests Tanisha listed on 9 Dec 2026."""
import builtins
import json
from datetime import date, timedelta

import pytest
from scipy import stats

from agents import port_capacity
from agents.reference_data import ports
from experiments import case_studies as cs
from experiments import common

D = date.fromisoformat


# ── closure share ─────────────────────────────────────────────────────────────────────────────────────────────
def test_closure_share_known_value():
    assert cs.closure_share(cs.ShipsPerDay(30), cs.ShipsPerDay(40)) == pytest.approx(0.25)
    assert cs.closure_share(cs.ShipsPerDay(0), cs.ShipsPerDay(40)) == 1.0


def test_closure_share_clipped_and_window_above_baseline_gives_zero():
    assert cs.closure_share(cs.ShipsPerDay(55), cs.ShipsPerDay(40)) == 0.0
    assert 0.0 <= cs.closure_share(cs.ShipsPerDay(1e-9), cs.ShipsPerDay(40)) <= 1.0
    with pytest.raises(ValueError):
        cs.closure_share(cs.ShipsPerDay(5), cs.ShipsPerDay(0))


# ── window boundaries ─────────────────────────────────────────────────────────────────────────────────────────
def test_windows_are_inclusive():
    assert len(cs.days_between("2021-03-23", "2021-03-29")) == 7            # E1: 7 days
    assert len(cs.days_between("2021-05-21", "2021-06-23")) == 34           # E2
    assert len(cs.days_between("2023-12-15", "2024-03-13")) == 90           # E5
    assert len(cs.days_between("2022-04-01", "2022-05-31")) == 61           # E3
    assert len(cs.days_between("2023-11-03", "2023-12-14")) == 42           # E4
    with pytest.raises(ValueError):
        cs.days_between("2021-03-29", "2021-03-23")


def test_baseline_is_exactly_the_28_days_before():
    for ev in cs.EVENTS.values():
        s, e = cs.baseline_28(ev["start"])
        assert len(cs.days_between(s, e)) == 28
        assert e == D(ev["start"]) - timedelta(days=1)
    assert cs.baseline_28("2021-03-23") == (D("2021-02-23"), D("2021-03-22"))      # protocol table, E1
    assert cs.baseline_28("2023-12-15") == (D("2023-11-17"), D("2023-12-14"))      # E5


def test_year_earlier_matches_the_protocol_table():
    expected = {"E1": ("2020-03-23", "2020-03-29"), "E2": ("2020-05-21", "2020-06-23"),
                "E5": ("2022-12-15", "2023-03-14"), "E3": ("2021-04-01", "2021-05-31"),
                "E4": ("2022-11-03", "2022-12-14")}
    for e, (s, t) in expected.items():
        ev = cs.EVENTS[e]
        assert cs.year_earlier(ev["start"], ev["end"]) == (D(s), D(t))


# ── capacity period ───────────────────────────────────────────────────────────────────────────────────────────
def test_capacity_period_is_the_12_months_before_with_no_overlap():
    expected = {"E1": ("2020-03-23", "2021-03-22"), "E2": ("2020-05-21", "2021-05-20"),
                "E5": ("2022-12-15", "2023-12-14"), "E3": ("2021-04-01", "2022-03-31"),
                "E4": ("2022-11-03", "2023-11-02")}
    for e, (s, t) in expected.items():
        ev = cs.EVENTS[e]
        start, end = cs.capacity_period(ev["start"])
        assert (start, end) == (D(s), D(t))
        assert end < D(ev["start"])                                                   # no overlap
        assert set(cs.days_between(start, end)).isdisjoint(cs.days_between(ev["start"], ev["end"]))


def test_capacity_uses_the_current_method():
    """node_capacity on the 2025-26 snapshot gives the capacity and utilisation in ports.json."""
    snap = port_capacity.load_chokepoint_snapshot()
    suez = [c or 0 for _, c in snap["chokepoints"]["chokepoint1"]["daily"]]
    row = cs.node_capacity(suez)
    ref = port_capacity.chokepoint_table(snap)["Suez Canal (Northern Entry)"]
    assert (row["vessel_capacity"], row["current_utilization"]) == (ref["vessel_capacity"],
                                                                    ref["current_utilization"])


def test_primary_baseline_rule_matches_the_protocol_table():
    got = {e: cs.primary_baseline(ev["flags"]) for e, ev in cs.EVENTS.items()}
    assert got == {"E1": "28day", "E2": "28day", "E5": "year_earlier", "E3": None, "E4": "year_earlier"}


# ── backlog ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_backlog_known_series():
    b = cs.backlog(cs.ShipsPerDay(50), [50, 10, 0, 2, 50])
    assert isinstance(b, cs.Ships) and b == pytest.approx(0 + 40 + 50 + 48 + 0)


def test_clearance_days():
    assert cs.clearance_days(cs.Ships(30), 50, [60, 60, 60, 60]) == 3      # surge 10/day
    assert cs.clearance_days(cs.Ships(30), 50, [55, 50]) is None


# ── checksum ──────────────────────────────────────────────────────────────────────────────────────────────────
def _history(tmp_path):
    f = tmp_path / "E1_chokepoints.csv"
    f.write_text("date,id,name,value\n2021-03-23,chokepoint1,Suez Canal,12\n", encoding="utf-8")
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"files": {f.name: {"sha256": cs.sha256(f)}}}),
                                            encoding="utf-8")
    return f


def test_checksum_passes_then_fails_when_a_file_changes(tmp_path):
    f = _history(tmp_path)
    cs.verify_manifest(tmp_path)
    f.write_text("date,id,name,value\n2021-03-23,chokepoint1,Suez Canal,13\n", encoding="utf-8")
    with pytest.raises(cs.ChecksumError, match="does not match"):
        cs.verify_manifest(tmp_path)


def test_checksum_fails_for_missing_or_unlisted_files(tmp_path):
    f = _history(tmp_path)
    (tmp_path / "E9_ports.csv").write_text("date,id,name,value\n", encoding="utf-8")
    with pytest.raises(cs.ChecksumError, match="not in the manifest"):
        cs.verify_manifest(tmp_path)
    (tmp_path / "E9_ports.csv").unlink()
    f.unlink()
    with pytest.raises(cs.ChecksumError, match="missing"):
        cs.verify_manifest(tmp_path)


def test_committed_history_matches_its_manifest():
    if not cs.MANIFEST_FILE.exists():
        pytest.skip("history not downloaded yet")
    cs.verify_manifest()


# ── metrics ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("x,y", [
    ([1, 2, 2, 3, 5, 5, 5, 8], [2, 1, 4, 4, 3, 9, 9, 7]),
    ([0.0, 0.0, 1.5, 2.0, 2.0, 7.0], [3.0, -1.0, 2.0, 2.0, 0.0, 5.0]),
    ([10, 9, 8, 7, 6], [1, 2, 3, 4, 5]),
])
def test_spearman_with_ties_matches_scipy(x, y):
    assert cs.spearman(x, y) == pytest.approx(stats.spearmanr(x, y).statistic, abs=1e-12)


def test_spearman_skipped_when_n_below_5():
    assert cs.spearman([1, 2, 3, 4], [4, 3, 2, 1]) is None


def test_top_k_uses_n_minus_1_when_n_below_4():
    three = cs.top_k_overlap({"a": 3, "b": 2, "c": 1}, {"a": 1, "b": 2, "c": 3})
    assert three["k"] == 2 and three["overlap"] == pytest.approx(0.5)          # {a,b} vs {c,b}
    ten = cs.top_k_overlap({str(i): i for i in range(10)}, {str(i): i for i in range(10)})
    assert ten["k"] == 3 and ten["overlap"] == 1.0


# ── units ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_total_cannot_be_compared_with_a_daily_mean():
    with pytest.raises(cs.UnitError):
        cs.ratio(cs.Ships(120), cs.ShipsPerDay(40))
    with pytest.raises(cs.UnitError):
        cs.ratio(cs.ShipsPerDay(20), cs.Ships(40))
    with pytest.raises(cs.UnitError):
        cs.ratio(120.0, cs.Ships(40))                                  # no unit at all
    with pytest.raises(cs.UnitError):
        cs.closure_share(cs.Ships(30), cs.ShipsPerDay(40))
    assert cs.ratio(cs.Ships(120), cs.Ships(40)) == pytest.approx(3.0)
    assert cs.ratio(cs.ShipsPerDay(20), cs.ShipsPerDay(40)) == pytest.approx(0.5)
    assert cs.ratio(cs.Ships(5), cs.Ships(0)) is None                  # observed not above 0


# ── end to end on synthetic data (no download) ────────────────────────────────────────────────────────────────
def _synthetic_e1():
    days = cs.days_between("2020-03-01", "2021-05-15")
    closure = set(cs.days_between("2021-03-23", "2021-03-29"))
    suez = {x: (2.0 if x in closure else 50.0 + (x.toordinal() % 7)) for x in days}
    after = set(cs.days_between("2021-03-30", "2021-04-12"))
    suez.update({x: 85.0 for x in after})
    cape = {x: 10.0 + (8.0 if D("2021-04-02") <= x <= D("2021-04-08") else 0.0) for x in days}
    port = {x: 20.0 + (x.toordinal() % 5) for x in days}
    return {"chokepoint1": suez, "chokepoint7": cape, "port311": port, "port215": dict(port)}


def test_e1_end_to_end_on_synthetic_data_and_no_held_out_read(monkeypatch):
    import pandas as pd

    def refuse(*a, **k):
        raise AssertionError("case studies must not read GDELT data (development or held-out)")
    monkeypatch.setattr(common, "load_held_out", refuse)
    monkeypatch.setattr(common, "load_dev", refuse)
    monkeypatch.setattr(pd, "read_parquet", refuse)
    real_open = builtins.open

    def guarded_open(file, *a, **k):
        name = str(file).lower()
        if name.endswith(".parquet") or "validation" in name or name == str(common.HELD_OUT_FILE).lower():
            raise AssertionError(f"opened {file}")
        return real_open(file, *a, **k)
    monkeypatch.setattr(builtins, "open", guarded_open)

    before = {p["name"]: (p["vessel_capacity"], p["current_utilization"]) for p in ports()}
    res = cs.run_event("E1", series=_synthetic_e1())
    after = {p["name"]: (p["vessel_capacity"], p["current_utilization"]) for p in ports()}
    assert before == after                                                   # in-memory capacity restored

    assert set(res["runs"]) == {"main", "perfect_foresight", "stated_capacity", "perfect_foresight_stated_capacity"}
    assert res["model_closure_share"] == 1.0 and res["primary_baseline"] == "28day"
    assert res["measured_closure_share"]["28day"] > 0.9
    assert res["runs"]["main"]["duration_hours"] == 144.0 and res["runs"]["perfect_foresight"]["duration_hours"] == 151
    room = res["runs"]["main"]["canal_room"]
    assert room["mu"] == pytest.approx(room["C"] - room["L"], abs=1e-3)
    stated = res["runs"]["stated_capacity"]["canal_room"]
    assert stated["C"] == pytest.approx(97.0) and stated["L"] == pytest.approx(room["L"], abs=1e-3)
    obs = res["observed"]
    assert isinstance(obs["backlog_ships"], cs.Ships) and obs["backlog_ships"] > 0
    assert obs["clearance_days"] is not None
    assert obs["bypass"]["shifted_window"] == ["2021-04-02", "2021-04-08"]
    assert obs["bypass"]["extra_per_day_shifted"] == pytest.approx(8.0)
    assert obs["bypass"]["baseline_dates"] == ["2021-02-23", "2021-03-22"]      # NOT shifted (addendum)
    for label, rows in res["comparison"].items():
        for s, row in rows.items():
            assert row["waiting_vs_backlog"] is None or row["waiting_vs_backlog"] >= 0
            sp = res["runs"][label]["strategies"][s]
            assert sum(o["ships_per_day"] for o in sp["options"].values()) == pytest.approx(
                res["runs"][label]["ships_per_day"])


def test_e2_port_event_end_to_end_on_synthetic_data():
    """Port path: measured share at Yantian, model on Shenzhen's candidates, Spearman over n = 10 and top-3."""
    from experiments.fetch_portwatch_history import ids_for
    port_ids, choke_ids = ids_for("E2")
    days = cs.days_between("2020-05-21", "2021-06-23")
    window = set(cs.days_between("2021-05-21", "2021-06-23"))
    series = {pid: {x: 20.0 + (i % 4) + (x.toordinal() % 3) for x in days} for i, pid in enumerate(port_ids)}
    series["port1414"] = {x: (5.0 if x in window else 40.0) for x in days}           # Yantian falls by 75%
    series["port1201"] = {x: v + (6.0 if x in window else 0.0) for x, v in series["port1201"].items()}  # Singapore up
    res = cs.run_event("E2", series=series)
    assert set(res["runs"]) == {"main", "perfect_foresight"}
    assert res["measured_closure_share"]["28day"] == pytest.approx(0.875)
    assert res["diverted_ships_per_day"] == pytest.approx(40 * 0.875)
    cands = res["observed"]["candidates"]
    assert len(cands) == 10 and cands["Port of Singapore"]["extra_vs_28day"] == pytest.approx(6.0, abs=1.5)
    row = res["comparison"]["main"]["capped_user_equilibrium"]["extra_vs_28day"]
    assert row["top_k"]["k"] == 3
    assert row["spearman"] is None or -1 <= row["spearman"] <= 1
    assert set(res["observed"]["info_nodes"]) == {"port1189", "port242", "port474", "port2029"}
