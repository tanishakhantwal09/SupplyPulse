"""Voyage-level validation against Sun et al. (2026) (experiments/validation_sun2026.py)."""
import pytest

from experiments import validation_sun2026 as v


@pytest.fixture(scope="module")
def res():
    return v.build()


def test_published_ratios_come_from_the_tables(res):
    pub = res["published"]
    assert pub["sun_round_trip_time_ratio"] == pytest.approx(114.02 / 91.28)       # Table 10, p. 13
    assert pub["sun_ghg_ratio"] == pytest.approx(42886 / 28038)
    assert pub["vaca_singapore_algeciras_ratio"] == pytest.approx(10694.69 / 6889.98)  # Table 4, p. 10


def test_waypoints_are_fetched_with_wikidata_ids(res):
    pts = res["waypoints_source"]["points"]
    assert pts["Bab-el-Mandeb"]["qid"] == "Q83318" and pts["Strait of Gibraltar"]["qid"] == "Q36124"
    assert all(p["url"].startswith("https://www.wikidata.org/wiki/Q") for p in pts.values())


def test_suez_leg_matches_vaca_sea_distance_within_two_percent(res):
    for var in ("A1", "A2"):
        assert res["variants"][var]["singapore_gibraltar_vs_vaca"]["suez"] == pytest.approx(1.0, abs=0.02)


def test_co2_rows(res):
    for var in res["variants"].values():
        assert var["co2_ratio_supplypulse"] == pytest.approx(var["distance_ratio"])   # CO2 per nm has no speed term
        assert var["co2_ratio_speed_corrected"] == pytest.approx(var["distance_ratio"] * (16.20 / 15.28) ** 2)


def test_a2_is_the_main_variant_and_time_note_is_recorded(res):
    assert res["main_variant"] == "A2" and "sailing time only" in res["time_ratio_note"]
