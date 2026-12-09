"""Download the IMF PortWatch daily rows the case studies need, with a SHA-256 manifest.

For each event (experiments/case_studies.py EVENTS): the disrupted node, its bypass node, its info nodes and the
PortWatch ids of the model's candidate ports, from the window's start one year earlier (capacity period and the
one-year-earlier baseline) to the window's end (+32 days for canal events: E1 clearance and the shifted Cape window).
Only these ids and dates are fetched (a targeted query, not a bulk download).

Writes data/portwatch/history/<event>_ports.csv and <event>_chokepoints.csv (columns: date, id, name, value) and
MANIFEST.json (SHA-256, rows, query, fetch time). Existing files are never overwritten unless --force is given.

Source: International Monetary Fund, PortWatch, Daily_Ports_Data (field portcalls) and Daily_Chokepoints_Data
(field n_total), https://portwatch.imf.org. IMF data terms (imf.org/en/about/copyright-and-terms, "The Use of IMF
Data"): reuse and redistribution allowed with attribution to the IMF; the data are not altered here.

Run:  python3 -m experiments.fetch_portwatch_history [E1 E2 ...] [--force]
"""
import argparse
import csv
import json
import os
import time
from datetime import datetime, timedelta, timezone

os.environ.setdefault("SUPPLYPULSE_STATIC_UTIL", "1")
os.environ.setdefault("SUPPLYPULSE_QUIET", "1")

from agents.port_capacity import PORTWATCH_IDS, CHOKEPOINT_FIELD  # noqa: E402
from agents.portwatch_client import PORTWATCH_BASE_URL  # noqa: E402
from agents.reference_data import port_by_id  # noqa: E402
from experiments import case_studies as cs  # noqa: E402
from fetch_portwatch_snapshot import CHOKEPOINT_URL, MissingData, fetch_rows  # noqa: E402


def ids_for(event_id):
    """(port ids, chokepoint ids) the event needs."""
    ev = cs.EVENTS[event_id]
    nodes = [ev["node"]] + ([ev["bypass_node"]] if ev["bypass_node"] else []) + ev["info_nodes"]
    disrupted = port_by_id(ev["port_id"])["name"]
    for name in [disrupted] + cs.candidates(ev["port_id"]):
        nodes += PORTWATCH_IDS.get(name, [])
    nodes = list(dict.fromkeys(nodes))
    return [n for n in nodes if n.startswith("port")], [n for n in nodes if n.startswith("chokepoint")]


def date_range(event_id):
    ev = cs.EVENTS[event_id]
    start = cs.capacity_period(ev["start"])[0]
    end = cs.d(ev["end"]) + timedelta(days=cs.POST_WINDOW_DAYS if ev["kind"] == "canal" else 0)
    return start, end


def fetch_event(event_id, history_dir=cs.HISTORY_DIR):
    port_ids, choke_ids = ids_for(event_id)
    start, end = date_range(event_id)
    written = {}
    for kind, ids, url, field in (("ports", port_ids, PORTWATCH_BASE_URL, "portcalls"),
                                  ("chokepoints", choke_ids, CHOKEPOINT_URL, CHOKEPOINT_FIELD)):
        if not ids:
            continue
        rows, missing = [], {}
        for pid in ids:
            try:
                got = fetch_rows(pid, start.isoformat(), end.isoformat(), url, (field,))
            except MissingData as e:
                missing[pid] = str(e)
                print(f"  {pid}: MISSING ({e})")
                continue
            rows += [[day, pid, got["portname"], "" if v is None else v] for day, v in got["daily"]]
            print(f"  {pid:12s} {got['portname']:<32s} {len(got['daily'])} days")
            time.sleep(0.2)
        path = history_dir / f"{event_id}_{kind}.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["date", "id", "name", "value"])
            w.writerows(rows)
        written[path.name] = {"sha256": cs.sha256(path), "rows": len(rows), "ids": ids, "missing": missing,
                              "field": field, "query_url": url, "dates": [start.isoformat(), end.isoformat()]}
    return written


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("events", nargs="*", default=list(cs.EVENTS))
    p.add_argument("--force", action="store_true")
    args = p.parse_args(argv)
    cs.HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    manifest = (json.loads(cs.MANIFEST_FILE.read_text(encoding="utf-8")) if cs.MANIFEST_FILE.exists()
                else {"source": cs.SOURCE, "files": {}})
    for e in args.events:
        if any(n.startswith(f"{e}_") for n in manifest["files"]) and not args.force:
            print(f"{e}: kept existing files (use --force to re-fetch)")
            continue
        print(e)
        manifest["files"].update(fetch_event(e))
    manifest["fetched_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    manifest["files"] = dict(sorted(manifest["files"].items()))
    cs.MANIFEST_FILE.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    cs.verify_manifest()
    print(f"manifest: {cs.MANIFEST_FILE}")


if __name__ == "__main__":
    main()
