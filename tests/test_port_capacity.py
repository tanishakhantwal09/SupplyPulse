"""Port capacities from the saved IMF PortWatch snapshot (agents/port_capacity.py)."""
import pytest

from agents import port_capacity as pc
from agents.reference_data import ports

NON_CARGO = ("chokepoint", "alternate_route")


@pytest.fixture(scope="module")
def snapshot():
    return pc.load_snapshot()


def test_snapshot_has_every_id_for_the_whole_window(snapshot):
    assert snapshot["window"] == list(pc.WINDOW) and snapshot["field"] == "portcalls"
    assert snapshot["fetched_at_utc"].startswith("2026-11-29")
    for pid in pc.all_ids():
        days = [d for d, _ in snapshot["ports"][pid]["daily"]]
        assert len(days) == 365 and days[0] == pc.WINDOW[0] and days[-1] == pc.WINDOW[1]


def test_ports_json_capacities_are_reproduced_from_the_snapshot(snapshot):
    table = pc.capacity_table(snapshot, ports(), pc.CAPACITY_PERCENTILE)
    cargo = [p for p in ports() if p["port_type"] not in NON_CARGO]
    assert len(cargo) == 44 and {p["name"] for p in cargo} == set(pc.PORTWATCH_IDS)
    for p in cargo:
        assert p["vessel_capacity"] == table[p["name"]]["vessel_capacity"]
        assert p["current_utilization"] == table[p["name"]]["current_utilization"]


def test_old_teu_rule_and_floor_are_gone():
    cargo = [p for p in ports() if p["port_type"] not in NON_CARGO]
    assert min(p["vessel_capacity"] for p in cargo) < 20                     # no floor of 20
    assert sum(p["vessel_capacity"] == max(20, round(p["annual_teu_millions"] * 2.5)) for p in cargo) < 5


def test_mapping_fixes():
    ids = pc.PORTWATCH_IDS
    assert ids["Port of Sydney (Botany)"] == ["port161"]
    assert set(ids["Port of Shenzhen"]) == {"port1189", "port1414", "port242"}
    assert set(ids["Port of Guangzhou"]) == {"port425", "port2401"}
    assert set(ids["Port of Ho Chi Minh"]) == {"port1291", "port903"}
    assert set(ids["Port of Ningbo-Zhoushan"]) == {"port824", "port1429"}


def test_los_angeles_and_long_beach_split_one_id_by_teu(snapshot):
    table = pc.capacity_table(snapshot, ports())
    calls = [c for _, c in snapshot["ports"]["port664"]["daily"]]
    la, lb = table["Port of Los Angeles"], table["Port of Long Beach"]
    assert la["vessel_capacity"] + lb["vessel_capacity"] == pytest.approx(pc.percentile(calls, 95), abs=0.02)
    assert la["share_of_ids"] + lb["share_of_ids"] == pytest.approx(1.0)
    assert la["current_utilization"] == lb["current_utilization"]           # same calls, same share


def test_percentile_is_linear_interpolation():
    assert pc.percentile([0, 10], 95) == pytest.approx(9.5)
    assert pc.percentile([5, 1, 3], 50) == 3


def test_higher_percentile_gives_higher_or_equal_capacity(snapshot):
    t90, t95, t99 = (pc.capacity_table(snapshot, ports(), q) for q in (90, 95, 99))
    for n in t95:
        assert t90[n]["vessel_capacity"] <= t95[n]["vessel_capacity"] <= t99[n]["vessel_capacity"]


def test_apply_percentile_changes_memory_only_and_can_be_undone():
    before = {p["name"]: p["vessel_capacity"] for p in ports()}
    try:
        pc.apply_percentile(99)
        assert any(p["vessel_capacity"] != before[p["name"]] for p in ports())
    finally:
        pc.apply_percentile(pc.CAPACITY_PERCENTILE)
    assert {p["name"]: p["vessel_capacity"] for p in ports()} == before


def test_chokepoint_snapshot_reproduces_canal_capacities():
    snap = pc.load_chokepoint_snapshot()
    assert snap["window"] == list(pc.WINDOW) and snap["field"] == "n_total"
    assert snap["fetched_at_utc"].startswith("2026-11-29")
    for pid in pc.CHOKEPOINT_IDS.values():
        days = [d for d, _ in snap["chokepoints"][pid]["daily"]]
        assert len(days) == 365 and days[0] == pc.WINDOW[0] and days[-1] == pc.WINDOW[1]
    table = pc.chokepoint_table(snap)
    by_name = {p["name"]: p for p in ports()}
    for name, row in table.items():
        assert by_name[name]["port_type"] == "chokepoint"
        assert by_name[name]["vessel_capacity"] == row["vessel_capacity"]
        assert by_name[name]["current_utilization"] == row["current_utilization"]


def test_bypass_routes_are_not_mapped():
    for p in ports():
        if p["port_type"] == "alternate_route":
            assert p["name"] not in pc.CHOKEPOINT_IDS and p["name"] not in pc.PORTWATCH_IDS
