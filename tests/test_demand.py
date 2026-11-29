"""Diverted ships from PortWatch mean daily calls x closure share (agents/demand.py)."""
import pytest

from agents import demand, port_capacity
from agents.reference_data import ports


def test_mean_leaves_out_zero_call_days():
    snap = port_capacity.load_snapshot()
    calls = port_capacity.daily_calls(snap, "Port Said")
    nonzero = [c for c in calls.values() if c > 0]
    d = demand.diverted_demand("Port Said", 24)
    assert d["zero_call_days"] == len(calls) - len(nonzero) > 0
    assert d["mean_daily_calls"] == pytest.approx(sum(nonzero) / len(nonzero), abs=0.005)


def test_closure_share_scales_demand_and_duration_spreads_it():
    full = demand.diverted_demand("Port of Shanghai", 144)
    half = demand.diverted_demand("Port of Shanghai", 144, closure_share=0.5)
    assert half["ships_per_day"] == pytest.approx(full["ships_per_day"] / 2)
    assert full["vessels"] == round(full["ships_per_day"] * 6)
    assert demand.diverted_demand("Port of Shanghai", 6)["vessels"] == round(full["ships_per_day"])   # min 1 day


def test_bad_closure_share_is_an_error():
    for bad in (0, -0.1, 1.5):
        with pytest.raises(ValueError):
            demand.diverted_demand("Port of Shanghai", 24, closure_share=bad)


def test_unmapped_canal_uses_fallback_and_says_so():
    d = demand.diverted_demand("Suez Canal (Northern Entry)", 144, fallback_vessels=500)
    assert d["vessels"] == 500 and d["source"] == demand.FALLBACK
    with pytest.raises(ValueError):
        demand.diverted_demand("Suez Canal (Northern Entry)", 144)


def test_every_cargo_port_has_a_demand():
    cargo = [p["name"] for p in ports() if p["port_type"] not in ("chokepoint", "alternate_route")]
    assert all(demand.diverted_demand(n, 24)["source"] == demand.PORTWATCH for n in cargo)
