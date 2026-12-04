"""Value of the cargo on the diverted ships (decision 1 Dec 2026), for the delay cost and the inventory exposure.

  tonnes per day   = mean daily PortWatch trade volume of the disrupted port (import + export, metric tons; canals:
                     transit volume), 21 Nov 2025 - 20 Nov 2026, zero-call days left out as missing data.
                     Source: IMF PortWatch, Daily_Ports_Data / Daily_Chokepoints_Data, accessed 4 Dec 2026
                     (method: Arslanalp, Koepke & Verschuur 2021, IMF WP 2021/225). Snapshot: TRADE_SNAPSHOT_FILE.
  value per tonne  = port throughput value / port throughput weight (2015, USD per tonne), summed over the port's
                     PortWatch ids, from Verschuur, Koks & Hall (2022), "Ports' criticality in international trade
                     and global supply-chains", Nature Communications 13; dataset "Global port supply-chains",
                     Mendeley Data, doi:10.17632/vzzy3b9gg4.1, CC BY 4.0, downloaded 1 Dec 2026 to data/verschuur2022/.
                     Suez and Panama: value / weight of the flows through the canal (same dataset, Maritime_transport).
                     FALLBACK (labelled): the world average of the same paper, p. 3: USD 7.6 trillion for 9.4 billion
                     tonnes of maritime trade in 2015 = USD 808.5 per tonne.
  cargo value      = tonnes per day x value per tonne x closure share x max(duration_days, 1)

ASSUMPTION: 2015 USD values are not adjusted for inflation. ASSUMPTION: import + export counts all cargo handled,
including transhipment (Verschuur throughput includes transhipment, so the value per tonne is on the same basis).
"""
import csv
from functools import lru_cache

from agents import port_capacity
from agents.reference_data import ROOT, ports

TRADE_SNAPSHOT_FILE = ROOT / "data" / "portwatch" / "daily_trade_2025-11-21_2026-11-20.json.gz"
TRADE_SOURCE = "IMF PortWatch trade volume estimates (metric tons), accessed 4 Dec 2026"
VERSCHUUR_DIR = ROOT / "data" / "verschuur2022"
VERSCHUUR_SOURCE = ("Verschuur, Koks & Hall (2022), Nature Communications 13; Mendeley Data doi:10.17632/vzzy3b9gg4.1 "
                    "(CC BY 4.0), 2015 values")
# Verschuur, Koks & Hall (2022), p. 3: "9.4 billion tonnes of trade, equivalent to around 7.6 USD trillion" (2015).
WORLD_USD_PER_TONNE = 7.6e12 / 9.4e9
WORLD_SOURCE = "FALLBACK: world average, Verschuur et al. (2022) p. 3 (USD 7.6 trillion / 9.4 billion t, 2015)"
CANAL_FILES = {"Suez Canal (Northern Entry)": "nodes_suez_port.csv", "Panama Canal": "nodes_panama_port.csv"}


def _read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=None)
def _verschuur_ports():
    """{portid: (throughput USD, throughput tonnes)}."""
    value = {r["id"]: float(r["throughput"]) for r in _read_csv(VERSCHUUR_DIR / "Port_statistics" / "port_locations_value.csv")}
    weight = {r["id"]: float(r["throughput"]) for r in _read_csv(VERSCHUUR_DIR / "Port_statistics" / "port_locations_weight.csv")}
    return {pid: (value[pid], weight[pid]) for pid in value if pid in weight}


@lru_cache(maxsize=None)
def value_per_tonne(port_name):
    """(USD per tonne, source text, PortWatch ids found in the Verschuur data)."""
    if port_name in CANAL_FILES:
        rows = _read_csv(VERSCHUUR_DIR / "Maritime_transport" / CANAL_FILES[port_name])
        v, q = sum(float(r["v_total"]) for r in rows), sum(float(r["q_total"]) for r in rows)
        return v / q, f"{VERSCHUUR_SOURCE}, flows through the {port_name.split(' (')[0]}", []
    ids = port_capacity.PORTWATCH_IDS.get(port_name, [])
    data = _verschuur_ports()
    found = [pid for pid in ids if pid in data and data[pid][1] > 0]
    if not found:
        return WORLD_USD_PER_TONNE, WORLD_SOURCE, []
    v = sum(data[pid][0] for pid in found)
    q = sum(data[pid][1] for pid in found)
    return v / q, f"{VERSCHUUR_SOURCE}, port throughput", found


@lru_cache(maxsize=None)
def _trade_snapshot():
    import gzip
    import json
    with gzip.open(TRADE_SNAPSHOT_FILE, "rt", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=None)
def tonnes_per_day(port_name):
    """(mean daily trade volume in metric tons, days used, zero-call days) or None if the port is not mapped."""
    snap = _trade_snapshot()
    if port_name in port_capacity.CHOKEPOINT_IDS:
        rows = snap["chokepoints"].get(port_capacity.CHOKEPOINT_IDS[port_name], {}).get("daily") or []
        used = [r for r in rows if (r[1] or 0) > 0]           # [date, n_total, capacity]
        if not used:
            return None
        return sum(r[2] or 0 for r in used) / len(used), len(used), len(rows) - len(used)
    ids = port_capacity.PORTWATCH_IDS.get(port_name)
    if not ids:
        return None
    share = port_capacity.shares(ports())[port_name]            # LA / Long Beach split by TEU (ASSUMPTION)
    present = [pid for pid in ids if snap["ports"].get(pid, {}).get("daily")]
    if not present:                                             # no PortWatch trade rows (e.g. Colon): missing data
        return None
    calls, tonnes = {}, {}
    for pid in present:
        for date, n, imp, exp in snap["ports"][pid]["daily"]:
            calls[date] = calls.get(date, 0) + (n or 0)
            tonnes[date] = tonnes.get(date, 0) + (imp or 0) + (exp or 0)
    used = [d for d in calls if calls[d] > 0]                   # zero-call days are missing data
    return share * sum(tonnes[d] for d in used) / len(used), len(used), len(calls) - len(used)


def missing_trade_ids(port_name=None):
    """PortWatch ids with no trade rows in the snapshot (all, or those of one port)."""
    missing = _trade_snapshot().get("missing", {})
    if port_name is None:
        return dict(missing)
    ids = port_capacity.PORTWATCH_IDS.get(port_name, []) + [port_capacity.CHOKEPOINT_IDS.get(port_name)]
    return {pid: missing[pid] for pid in ids if pid in missing}


def cargo_value(port_name, duration_hours, closure_share):
    """Value of the cargo on the diverted ships over the event, with its sources. None if not available."""
    t = tonnes_per_day(port_name)
    if closure_share is None:
        return {"available": False, "cargo_value_usd": None,
                "note": "no PortWatch trade volume for this location (open-ocean bypass route, FALLBACK demand)"}
    if t is None:
        return {"available": False, "cargo_value_usd": None, "missing_ids": missing_trade_ids(port_name),
                "note": "MISSING DATA: PortWatch returned no trade-volume rows for this port"}
    per_day, days_used, zero_days = t
    usd_t, source, ids_found = value_per_tonne(port_name)
    days = max(float(duration_hours or 0) / 24.0, 1.0)
    tonnes = per_day * closure_share * days
    return {"available": True, "missing_ids": missing_trade_ids(port_name), "tonnes_per_day": round(per_day), "days_used": days_used, "zero_call_days": zero_days,
            "usd_per_tonne": round(usd_t, 2), "usd_per_tonne_source": source, "verschuur_ids": ids_found,
            "closure_share": closure_share, "event_days": days, "cargo_tonnes": round(tonnes),
            "cargo_value_usd": tonnes * usd_t, "tonnes_source": TRADE_SOURCE}
