"""Value per tonne (Verschuur et al. 2022 dataset) and PortWatch trade tonnes (agents/trade_value.py)."""
import csv

import pytest

from agents import trade_value as tv

ROOT = tv.VERSCHUUR_DIR / "Port_statistics"


def _row(name, pid):
    with open(ROOT / name, newline="") as f:
        return next(r for r in csv.DictReader(f) if r["id"] == pid)


def test_shanghai_value_per_tonne_is_throughput_value_over_weight():
    v = float(_row("port_locations_value.csv", "port1188")["throughput"])
    q = float(_row("port_locations_weight.csv", "port1188")["throughput"])
    usd_t, source, ids = tv.value_per_tonne("Port of Shanghai")
    assert usd_t == pytest.approx(v / q) and ids == ["port1188"] and "10.17632/vzzy3b9gg4.1" in source


def test_world_average_fallback_is_labelled():
    assert tv.WORLD_USD_PER_TONNE == pytest.approx(808.51, abs=0.01)          # 7.6 trillion / 9.4 billion t (p. 3)
    usd_t, source, _ = tv.value_per_tonne("Strait of Malacca")
    assert usd_t == tv.WORLD_USD_PER_TONNE and source.startswith("FALLBACK")


def test_suez_and_panama_use_the_canal_flows():
    for name in ("Suez Canal (Northern Entry)", "Panama Canal"):
        usd_t, source, _ = tv.value_per_tonne(name)
        assert usd_t > 0 and "flows through the" in source


def test_trade_snapshot_window_and_unit():
    snap = tv._trade_snapshot()
    assert snap["window"] == ["2025-11-21", "2026-11-20"] and snap["unit"] == "metric tons"
    for rows in list(snap["ports"].values()) + list(snap["chokepoints"].values()):
        assert len(rows["daily"]) == 365


def test_cargo_value_is_tonnes_times_value_times_share_times_days():
    c = tv.cargo_value("Port of Shanghai", 144, 0.5)
    assert c["cargo_value_usd"] == pytest.approx(c["tonnes_per_day"] * 0.5 * 6 * c["usd_per_tonne"], rel=1e-3)
    assert not tv.cargo_value("Cape Horn Route", 144, None)["available"]
