"""OPEN_ITEMS B17: the live feed builds its event with the dataset's rules, through the same helper as the simulator."""
import json
import math

import pandas as pd
import pytest

from agents import enrichment_rules as rules
from agents import simulation
from agents.reference_data import DEV_FILE, port_by_id
from experiments import live_demo

PORT = "P001"   # Shanghai; the rules depend only on the port record


def _live(goldstein, tone, mentions, port_id=PORT):
    return live_demo.build_live_event(event_id="1", event_date="20261208", location="x", lat=0.0, lon=0.0,
                                      goldstein=goldstein, tone=tone, mentions=mentions, source_url="u",
                                      port=port_by_id(port_id), distance_nm=12.34)


def test_fake_gdelt_row_gets_exactly_the_rule_values():
    ev = _live(-10.0, -5.0, 10)           # Goldstein <= -7 (+3), tone <= -4 (+1), mentions < 15 (+0): score 4
    port = port_by_id(PORT)
    assert ev["severity"] == rules.assign_severity(-10.0, -5.0, 10) == "high"   # the old live rule said critical
    assert ev["duration_hours"] == rules.DURATION_MAP["high"] == 72
    assert ev["freight_impact_pct"] == rules.estimate_freight_impact("high", 10)
    assert ev["vessels_affected"] == rules.estimate_vessels(port, "high")
    assert ev["affected_routes"] == rules.find_affected_routes(PORT)
    assert ev["affected_commodities"] == sorted(ev["affected_commodities"])
    for k, v in rules.decision_fields(port, "high", ev["affected_routes"], ev["freight_impact_pct"]).items():
        assert ev[k] == v, k
    assert ev["distance_to_port_nm"] == 12.3 and ev["data_source"] == "GDELT_LIVE_API"


def test_missing_news_values_count_as_zero_for_the_rules():
    ev = _live(float("nan"), -9.0, float("nan"))   # tone only: +2 -> medium
    assert ev["severity"] == "medium"
    assert ev["freight_impact_pct"] == rules.estimate_freight_impact("medium", 0)
    assert math.isnan(ev["num_mentions"])          # the event keeps the missing value; the gate rejects it


def test_simulator_and_live_feed_use_one_helper(monkeypatch):
    assert live_demo.event_rule_fields is rules.event_rule_fields
    calls = []

    def spy(port, severity, num_mentions=0):
        calls.append((port["port_id"], severity, num_mentions))
        return {"severity": severity}
    monkeypatch.setattr(rules, "event_rule_fields", spy)
    monkeypatch.setattr(live_demo, "event_rule_fields", spy)
    simulation.build_event("P001", "critical", 1.0)
    _live(-10.0, -9.0, 60, port_id="P045")
    assert calls == [("P001", "critical", 0), ("P045", "critical", 60)]


def test_live_and_simulated_event_match_for_the_same_port_and_severity():
    sim = simulation.build_event("P045", "critical", 1.0)
    live = _live(-10.0, -9.0, 0, port_id="P045")    # Goldstein +3, tone +2: score 5 -> high
    assert live["severity"] == "high"
    live = _live(-10.0, -9.0, 50, port_id="P045")   # +2 for mentions >= 50 -> 7 -> critical
    for k in ("severity", "duration_hours", "vessels_affected", "affected_routes", "affected_commodities",
              "decision_reroute", "decision_alternate_port", "decision_alternate_route"):
        assert sim[k] == live[k], k


def test_800_nm_rule_unchanged():
    assert rules.MAX_EVENT_PORT_NM == 800
    assert live_demo.MAX_EVENT_PORT_NM == 800


@pytest.mark.skipif(not DEV_FILE.exists(), reason="development Parquet file not present")
def test_helper_reproduces_development_rows():
    """With the row's own severity and mentions, the helper gives the row's stored rule-based fields."""
    cols = ["nearest_port_id", "severity", "num_mentions", "affected_routes", "duration_hours", "freight_impact_pct",
            "vessels_affected", "decision_reroute", "decision_alternate_port", "decision_alternate_route",
            "decision_transit_days_added", "decision_inventory_realloc", "decision_financial_alert",
            "decision_delay_recommended"]
    df = pd.read_parquet(DEV_FILE, columns=cols).sample(300, random_state=42)
    for _, row in df.iterrows():
        f = rules.event_rule_fields(port_by_id(row["nearest_port_id"]), row["severity"], row["num_mentions"])
        assert f["affected_routes"] == json.loads(row["affected_routes"])
        for k in cols[4:]:
            a, b = f[k], row[k]
            assert a == b or (a is None and pd.isna(b)), (k, a, b)
