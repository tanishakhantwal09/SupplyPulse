"""OPEN_ITEMS B3: the live feed uses the dataset's 800 nm port rule (no Kuwait story mapped to Genoa)."""
import pandas as pd

from experiments.live_demo import near_a_port


def _row(lat, lon):
    return pd.Series({56: lat, 57: lon})


def test_event_near_a_port_counts():
    assert near_a_port(_row(44.4, 8.9))          # next to Genoa


def test_event_far_from_every_port_is_dropped():
    assert not near_a_port(_row(-60.0, -140.0))   # Southern Ocean: no port within 800 nm
    assert not near_a_port(_row(0, 0))            # no coordinates
    assert not near_a_port(_row(float("nan"), 10.0))


def test_genoa_is_not_the_nearest_port_for_kuwait():
    from agents.enrichment_rules import find_nearest_port
    port, dist = find_nearest_port(29.37, 47.98)  # Kuwait City
    assert port is None or (port["name"] != "Port of Genoa" and dist <= 800)
