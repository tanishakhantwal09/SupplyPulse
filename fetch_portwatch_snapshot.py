"""Fetch the 12-month IMF PortWatch snapshot used for port capacities (agents/port_capacity.py).

Source: IMF PortWatch, Daily_Ports_Data (ArcGIS FeatureServer), field `portcalls`
(daily port calls, all vessel types PortWatch counts: cargo + tanker).

Writes data/portwatch/daily_ports_<start>_<end>.json.gz with the fetch date, the query URL, the window
and, for every PortWatch id in agents.port_capacity.PORTWATCH_IDS, its name, country and daily calls.
Run once; build_reference_databases.py then reads the saved file, so results are reproducible
without re-fetching.

Also fetches PortWatch Daily_Chokepoints_Data (field n_total, daily transits) for the canals and straits in
agents.port_capacity.CHOKEPOINT_IDS, saved as data/portwatch/daily_chokepoints_<start>_<end>.json.gz.
Also fetches daily TRADE VOLUME (metric tons) for the cost model (agents/trade_value.py): ports import + export
(Daily_Ports_Data) and chokepoint transit volume `capacity` (Daily_Chokepoints_Data), saved as
data/portwatch/daily_trade_<start>_<end>.json.gz.
An existing snapshot is never overwritten unless --force is given.

Run:  python3 fetch_portwatch_snapshot.py [ports|chokepoints|trade|all] [--force]
"""
import gzip
import json
import time
from datetime import datetime, timezone

import argparse

import requests

from agents.port_capacity import CHOKEPOINT_FIELD, CHOKEPOINT_IDS, CHOKEPOINT_SNAPSHOT_FILE, SNAPSHOT_FILE, WINDOW, all_ids
from agents.portwatch_client import PORTWATCH_BASE_URL
from agents.trade_value import TRADE_SNAPSHOT_FILE

CHOKEPOINT_URL = PORTWATCH_BASE_URL.replace("Daily_Ports_Data", "Daily_Chokepoints_Data")

PAGE = 1000  # maxRecordCount of the service
RETRIES = 4              # ASSUMPTION: the service sometimes answers 504; a few retries are enough
RETRY_WAIT_SECONDS = 10  # ASSUMPTION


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


def fetch_rows(pid, start, end, url, fields):
    """[[date, field1, field2, ...]] for one id (fields in the given order)."""
    params = {"where": f"portid='{pid}' AND date >= DATE '{start}' AND date <= DATE '{end}'",
              "outFields": ",".join(("date", "portname") + tuple(fields)), "orderByFields": "date ASC",
              "resultRecordCount": PAGE, "f": "json"}
    for attempt in range(RETRIES):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            break
        except requests.RequestException:
            if attempt == RETRIES - 1:
                raise
            time.sleep(RETRY_WAIT_SECONDS)
    feats = r.json().get("features", [])
    if not feats:
        raise RuntimeError(f"{pid}: no rows returned")
    rows = [[_iso_date(f["attributes"]["date"])] + [f["attributes"][k] for k in fields] for f in feats]
    if len({row[0] for row in rows}) != len(rows):
        raise RuntimeError(f"{pid}: duplicate dates")
    return {"portname": feats[0]["attributes"]["portname"], "fields": ["date", *fields], "daily": rows}


def fetch_trade(start, end):
    out = {"dataset": "IMF PortWatch, Daily_Ports_Data and Daily_Chokepoints_Data (trade volume estimates)",
           "unit": "metric tons",
           "field_meaning": {"ports": "import and export: total import / export volume (metric tons) of all ships "
                                      "entering the port at this date",
                             "chokepoints": "capacity: total trade volume (metric tons) of all ships transiting "
                                            "the chokepoint at this date"},
           "method": "Arslanalp, Koepke & Verschuur (2021), Tracking Trade from Space, IMF Working Paper 2021/225",
           "query_url": {"ports": PORTWATCH_BASE_URL, "chokepoints": CHOKEPOINT_URL}, "window": [start, end],
           "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ports": {}, "chokepoints": {}}
    for pid in all_ids():
        out["ports"][pid] = fetch_rows(pid, start, end, PORTWATCH_BASE_URL, ("portcalls", "import", "export"))
        print(f"{pid:12s} {out['ports'][pid]['portname']:<40s} {len(out['ports'][pid]['daily'])} days")
        time.sleep(0.2)
    for pid in CHOKEPOINT_IDS.values():
        out["chokepoints"][pid] = fetch_rows(pid, start, end, CHOKEPOINT_URL, ("n_total", "capacity"))
        print(f"{pid:12s} {out['chokepoints'][pid]['portname']:<40s} {len(out['chokepoints'][pid]['daily'])} days")
        time.sleep(0.2)
    return out


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"written: {path} ({path.stat().st_size:,} bytes)")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["ports", "chokepoints", "trade", "all"], nargs="?", default="all")
    p.add_argument("--force", action="store_true", help="overwrite an existing snapshot (changes every result)")
    args = p.parse_args(argv)
    start, end = WINDOW
    for kind, path, fetch in (("ports", SNAPSHOT_FILE, fetch_ports), ("chokepoints", CHOKEPOINT_SNAPSHOT_FILE, fetch_chokepoints),
                              ("trade", TRADE_SNAPSHOT_FILE, fetch_trade)):
        if args.what not in (kind, "all"):
            continue
        if path.exists() and not args.force:
            print(f"kept existing {path.name} (use --force to re-fetch)")
            continue
        _write(path, fetch(start, end))


if __name__ == "__main__":
    main()
