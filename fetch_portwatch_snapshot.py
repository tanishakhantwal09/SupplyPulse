"""Fetch the 12-month IMF PortWatch snapshot used for port capacities (agents/port_capacity.py).

Source: IMF PortWatch, Daily_Ports_Data (ArcGIS FeatureServer), field `portcalls`
(daily port calls, all vessel types PortWatch counts: cargo + tanker).

Writes data/portwatch/daily_ports_<start>_<end>.json.gz with the fetch date, the query URL, the window
and, for every PortWatch id in agents.port_capacity.PORTWATCH_IDS, its name, country and daily calls.
Run once; build_reference_databases.py then reads the saved file, so results are reproducible
without re-fetching.

Also fetches PortWatch Daily_Chokepoints_Data (field n_total, daily transits) for the canals and straits in
agents.port_capacity.CHOKEPOINT_IDS, saved as data/portwatch/daily_chokepoints_<start>_<end>.json.gz.
An existing snapshot is never overwritten unless --force is given.

Run:  python3 fetch_portwatch_snapshot.py [ports|chokepoints|all] [--force]
"""
import gzip
import json
import time
from datetime import datetime, timezone

import requests

import argparse

from agents.port_capacity import CHOKEPOINT_FIELD, CHOKEPOINT_IDS, CHOKEPOINT_SNAPSHOT_FILE, SNAPSHOT_FILE, WINDOW, all_ids
from agents.portwatch_client import PORTWATCH_BASE_URL

CHOKEPOINT_URL = PORTWATCH_BASE_URL.replace("Daily_Ports_Data", "Daily_Chokepoints_Data")

PAGE = 1000  # maxRecordCount of the service


def _iso_date(value):
    """The service returns dates as 'YYYY-MM-DD' text (epoch milliseconds are handled too)."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).date().isoformat()
    return str(value)[:10]


def fetch_id(pid, start, end, url=PORTWATCH_BASE_URL, field="portcalls", extra="ISO3"):
    params = {"where": f"portid='{pid}' AND date >= DATE '{start}' AND date <= DATE '{end}'",
              "outFields": ",".join(x for x in ("date", "portname", extra, field) if x), "orderByFields": "date ASC",
              "resultRecordCount": PAGE, "f": "json"}
    r = requests.get(url, params=params, timeout=60)
    r.raise_for_status()
    feats = r.json().get("features", [])
    if not feats:
        raise RuntimeError(f"{pid}: no rows returned")
    a0 = feats[0]["attributes"]
    daily = [[_iso_date(f["attributes"]["date"]), f["attributes"][field]] for f in feats]
    if len({d for d, _ in daily}) != len(daily):
        raise RuntimeError(f"{pid}: duplicate dates")
    return {"portname": a0["portname"], **({extra: a0[extra]} if extra else {}), "daily": daily}


def fetch_ports(start, end):
    out = {"dataset": "IMF PortWatch, Daily_Ports_Data", "field": "portcalls",
           "field_meaning": "daily port calls, all vessel types counted by PortWatch (cargo + tanker); not TEU",
           "query_url": PORTWATCH_BASE_URL, "window": [start, end],
           "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ports": {}}
    for pid in all_ids():
        out["ports"][pid] = fetch_id(pid, start, end)
        print(f"{pid:9s} {out['ports'][pid]['portname']:<40s} {len(out['ports'][pid]['daily'])} days")
        time.sleep(0.2)
    return out


def fetch_chokepoints(start, end):
    out = {"dataset": "IMF PortWatch, Daily_Chokepoints_Data", "field": CHOKEPOINT_FIELD,
           "field_meaning": "daily transits, all vessel types counted by PortWatch",
           "query_url": CHOKEPOINT_URL, "window": [start, end],
           "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "chokepoints": {}}
    for name, pid in CHOKEPOINT_IDS.items():
        out["chokepoints"][pid] = fetch_id(pid, start, end, url=CHOKEPOINT_URL, field=CHOKEPOINT_FIELD, extra=None)
        print(f"{pid:12s} {out['chokepoints'][pid]['portname']:<30s} {len(out['chokepoints'][pid]['daily'])} days")
        time.sleep(0.2)
    return out


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"written: {path} ({path.stat().st_size:,} bytes)")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["ports", "chokepoints", "all"], nargs="?", default="all")
    p.add_argument("--force", action="store_true", help="overwrite an existing snapshot (changes every result)")
    args = p.parse_args(argv)
    start, end = WINDOW
    for kind, path, fetch in (("ports", SNAPSHOT_FILE, fetch_ports), ("chokepoints", CHOKEPOINT_SNAPSHOT_FILE, fetch_chokepoints)):
        if args.what not in (kind, "all"):
            continue
        if path.exists() and not args.force:
            print(f"kept existing {path.name} (use --force to re-fetch)")
            continue
        _write(path, fetch(start, end))


if __name__ == "__main__":
    main()
