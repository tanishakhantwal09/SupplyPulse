"""make_dataset_v2.py and the development-file switch (Phase 1b, B18). Synthetic frames only: no Parquet needed."""
import json
import os

import pandas as pd
import pytest

import make_dataset_v2 as v2
from agents.enrichment_rules import (DURATION_MAP, decision_fields, estimate_freight_impact, estimate_vessels,
                                     find_affected_routes)
from agents.reference_data import ports
from experiments import common

# (port_id, original label, stored label, num_mentions)
CASES = [("P001", "high", "critical", 10), ("P032", "low", "medium", 4), ("P045", "medium", "critical", 120),
         ("P001", "low", "low", 3), ("P034", "critical", "critical", 60)]


def _frame():
    """A small development-like frame whose derived fields follow the ORIGINAL label, like the real dataset."""
    by_id = {p["port_id"]: p for p in ports()}
    rows = []
    for i, (pid, orig, stored, mentions) in enumerate(CASES):
        port = by_id[pid]
        routes = find_affected_routes(pid)
        freight = estimate_freight_impact(orig, mentions)
        rows.append({"event_id": 1000 + i, "event_lat": 1.0 + i, "num_mentions": mentions, "severity": stored,
                     "nearest_port_id": pid, "affected_routes": json.dumps(routes),
                     "duration_hours": DURATION_MAP[orig], "freight_impact_pct": freight,
                     "vessels_affected": estimate_vessels(port, orig),
                     **decision_fields(port, orig, routes, freight),
                     "decision_estimated_cost_usd": 12345, "decision_confidence": v2.RETIRED_CONFIDENCE[orig]})
    return pd.DataFrame(rows)


def test_original_label_keeps_every_derived_field():
    df = _frame()
    out, summary = v2.build(df, "original")
    assert list(out["severity"]) == [c[1] for c in CASES]
    for c in v2.DERIVED:
        assert out[c].tolist() == df[c].tolist(), c
    assert summary["rows_changed_vs_source"]["duration_hours"] == 0


def test_stored_label_recomputes_derived_fields_from_it():
    df = _frame()
    out, summary = v2.build(df, "stored")
    by_id = {p["port_id"]: p for p in ports()}
    for (pid, _, stored, mentions), (_, row) in zip(CASES, out.iterrows()):
        assert row["severity"] == stored
        assert row["duration_hours"] == DURATION_MAP[stored]
        assert row["freight_impact_pct"] == estimate_freight_impact(stored, mentions)
        assert row["vessels_affected"] == estimate_vessels(by_id[pid], stored)
        assert row["decision_reroute"] == (stored in ("critical", "high"))
        assert row["decision_delay_recommended"] == (stored == "medium")
    assert summary["rows_where_original_and_stored_labels_differ"] == 3


@pytest.mark.parametrize("label", ["original", "stored"])
def test_rows_order_and_untouched_columns_kept_cost_dropped(label):
    df = _frame()
    out, _ = v2.build(df, label)
    assert out["event_id"].tolist() == df["event_id"].tolist()
    assert out["event_lat"].tolist() == df["event_lat"].tolist()
    assert "decision_estimated_cost_usd" not in out.columns
    assert set(out["severity_rule"]) == {v2.LABEL_RULES[label]}
    assert "decision_estimated_cost_usd" in df.columns   # the input frame is not changed


def test_check_fails_if_stored_fields_do_not_follow_the_rules():
    df = _frame()
    df.loc[0, "freight_impact_pct"] = 99.0
    with pytest.raises(v2.CheckFailed):
        v2.build(df, "original")
    with pytest.raises(v2.CheckFailed):
        v2.build(df, "stored")        # the stored-label build runs the same reproduction check


def test_unknown_duration_is_refused():
    df = _frame()
    df.loc[0, "duration_hours"] = 50
    with pytest.raises(v2.CheckFailed):
        v2.build(df, "original")


def test_dev_file_switch_refuses_held_out_and_is_recorded(tmp_path, monkeypatch):
    f = tmp_path / "training_set_v2_original.parquet"
    pd.DataFrame({"event_id": [1, 2]}).to_parquet(f)
    monkeypatch.setattr(common, "DEV_FILE", f)
    assert len(common.load_dev()) == 2
    info = common.dev_file_info()
    assert info["dev_file"] == f.name and len(info["dev_file_sha256"]) == 64
    meta = common.run_metadata({"enforce_gate": True, "dataset_split": "development"})
    assert meta["dev_file"] == f.name
    bad = tmp_path / "validation_set_REAL_ONLY_v2.parquet"
    pd.DataFrame({"event_id": [1]}).to_parquet(bad)
    monkeypatch.setattr(common, "DEV_FILE", bad)
    with pytest.raises(common.HeldOutAccessError):
        common.load_dev()


def test_default_dev_file_is_v2_original_and_missing_file_says_how_to_build(tmp_path, monkeypatch):
    from agents import reference_data as rd
    if not os.environ.get("SUPPLYPULSE_DEV_FILE"):
        assert rd.DEV_FILE.name == "training_set_v2_original.parquet"
    assert common.DEV_FILE == rd.DEV_FILE
    missing = tmp_path / "training_set_v2_original.parquet"
    with pytest.raises(FileNotFoundError, match="make_dataset_v2.py --label original"):
        rd.dev_file(missing)
    monkeypatch.setattr(common, "DEV_FILE", missing)
    with pytest.raises(FileNotFoundError, match="make_dataset_v2.py"):
        common.load_dev()
    with pytest.raises(PermissionError):
        rd.dev_file(tmp_path / "validation_set_REAL_ONLY.parquet")


def test_every_loader_uses_the_shared_dev_file():
    """No code that serves or runs the pipeline reads the old training_set.parquet directly (B18)."""
    from pathlib import Path

    from agents import reference_data as rd
    root = Path(rd.ROOT)
    for folder in ("agents", "api", "dev_dashboard", "experiments"):
        for f in (root / folder).rglob("*.py"):
            assert '"training_set.parquet"' not in f.read_text(encoding="utf-8"), f
    import dev_dashboard.server as server
    assert server.DEV_SET == rd.DEV_FILE


def test_labelling_kit_uses_the_original_label_from_duration_hours():
    from experiments import labelling_kit as lk
    assert "duration_hours" in lk.HELD_OUT_COLUMNS
    ev = pd.DataFrame({"event_id": ["1", "2", "3"], "severity": ["critical", "critical", "low"],
                       "duration_hours": [72, 144, 36]})
    assert lk.with_original_severity(ev)["severity"].tolist() == ["high", "critical", "medium"]
    with pytest.raises(ValueError):
        lk.with_original_severity(ev.assign(duration_hours=[72, 50, 36]))
