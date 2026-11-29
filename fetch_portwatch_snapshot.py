"""Fetch the 12-month IMF PortWatch snapshot used for port capacities (agents/port_capacity.py).

Source: IMF PortWatch, Daily_Ports_Data (ArcGIS FeatureServer), field `portcalls`
(daily port calls, all vessel types PortWatch counts: cargo + tanker).

Writes data/portwatch/daily_ports_<start>_<end>.json.gz with the fetch date, the query URL, the window
and, for every PortWatch id in agents.port_capacity.PORTWATCH_IDS, its name, country and daily calls.
Run once; build_reference_databases.py then reads the saved file, so results are reproducible
without re-fetching.

Run:  python3 fetch_portwatch_snapshot.py
"""
import gzip
import json
import time
from datetime import datetime, timezone

import requests

from agents.port_capacity import SNAPSHOT_FILE, WINDOW, all_ids
from agents.portwatch_client import PORTWATCH_BASE_URL

PAGE = 1000  # maxRecordCount of the service


def _iso_date(value):
    """The service returns dates as 'YYYY-MM-DD' text (epoch milliseconds are handled too)."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).date().isoformat()
    return str(value)[:10]


def fetch_id(pid, start, end):
    params = {"where": f"portid='{pid}' AND date >= DATE '{start}' AND date <= DATE '{end}'",
              "outFields": "date,portname,ISO3,portcalls", "orderByFields": "date ASC",
              "resultRecordCount": PAGE, "f": "json"}
    r = requests.get(PORTWATCH_BASE_URL, params=params, timeout=60)
    r.raise_for_status()
    feats = r.json().get("features", [])
    if not feats:
        raise RuntimeError(f"{pid}: no rows returned")
    a0 = feats[0]["attributes"]
    daily = [[_iso_date(f["attributes"]["date"]), f["attributes"]["portcalls"]] for f in feats]
    if len({d for d, _ in daily}) != len(daily):
        raise RuntimeError(f"{pid}: duplicate dates")
    return {"portname": a0["portname"], "ISO3": a0["ISO3"], "daily": daily}


def main():
    start, end = WINDOW
    out = {"dataset": "IMF PortWatch, Daily_Ports_Data", "field": "portcalls",
           "field_meaning": "daily port calls, all vessel types counted by PortWatch (cargo + tanker); not TEU",
           "query_url": PORTWATCH_BASE_URL, "window": [start, end],
           "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ports": {}}
    for pid in all_ids():
        out["ports"][pid] = fetch_id(pid, start, end)
        print(f"{pid:9s} {out['ports'][pid]['portname']:<40s} {len(out['ports'][pid]['daily'])} days")
        time.sleep(0.2)
    SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(SNAPSHOT_FILE, "wt", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"written: {SNAPSHOT_FILE} ({SNAPSHOT_FILE.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
