"""User-simulated events use the dataset rules; drawn bypass paths stay off the closed canal."""
import pytest

from agents import enrichment_rules as rules
from agents import sea_paths, simulation


def test_simulated_event_uses_the_dataset_rules():
    ev = simulation.build_event("P001", "high", 0.5)
    assert ev["duration_hours"] == rules.DURATION_MAP["high"] == 72
    assert ev["freight_impact_pct"] == rules.FREIGHT_IMPACT["high"]["mean"]          # no news mentions
    assert ev["affected_routes"] == rules.find_affected_routes("P001")
    assert ev["affected_commodities"] == sorted(ev["affected_commodities"])           # reproducible order
    assert ev["closure_share"] == 0.5 and ev["data_source"] == "USER_SIMULATION"


@pytest.mark.parametrize("args", [("P999", "high", 1), ("P001", "severe", 1), ("P001", "high", 0), ("P001", "high", "x")])
def test_bad_input_is_a_simulation_error(args):
    with pytest.raises(simulation.SimulationError):
        simulation.build_event(*args)


def test_800_nm_rule_is_shared():
    port, dist = rules.find_nearest_port(31.2, 121.5)                                  # next to Shanghai
    assert port["name"] == "Port of Shanghai"
    assert rules.find_nearest_port(-60.0, -140.0) == (None, None)                      # far from every port


def test_bypass_paths_do_not_cross_the_closed_canal():
    paths = {(b["from"], b["to"]): b for b in sea_paths.bypass_paths()}
    suez = paths[("P045", "P046")]["points"]
    assert max(lat for lat, _ in suez) < 30.0          # starts at the Red Sea end, never inside the canal (30-31.3 N)
    panama = paths[("P049", "P050")]["points"]
    assert max(lat for lat, _ in panama) < 9.0         # Pacific end (the canal runs 8.9-9.4 N)
    assert paths[("P049", "P050")]["gap_to_marker_deg"] > 3   # network goes through the Strait of Magellan (labelled)


def test_route_paths_follow_the_network_between_listed_ports():
    paths = sea_paths.route_paths()
    assert len(paths) == 10
    for r in paths:
        assert r["segments"] and all(len(seg) >= 2 for seg in r["segments"])
