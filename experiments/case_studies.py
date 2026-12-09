"""Case studies: the model against what IMF PortWatch observed during real disruptions.

Follows docs/EXPERIMENTS.md "Case studies: protocol" (fixed 9 Dec 2026) and its addendum (implementation details,
fixed 9 Dec 2026 before any event data was downloaded). No LLM, no GDELT data (development or held-out), seed 42.

Data: data/portwatch/history/ (experiments/fetch_portwatch_history.py), checked against its SHA-256 manifest before
every run. Source: International Monetary Fund, PortWatch, Daily_Ports_Data and Daily_Chokepoints_Data,
https://portwatch.imf.org.

Run:  python3 -m experiments.case_studies E1 [E2 ...]
"""
import argparse
import csv
import hashlib
import json
import os
from contextlib import contextmanager, nullcontext
from datetime import date, timedelta

from agents import evaluation, port_capacity
from agents import route_optimization_agent as route
from agents.reference_data import ROOT, port_by_id, ports
from experiments import common
from experiments import gap_ablation as ga

HISTORY_DIR = ROOT / "data" / "portwatch" / "history"
MANIFEST_FILE = HISTORY_DIR / "MANIFEST.json"
SOURCE = ("Source: International Monetary Fund, PortWatch, Daily_Ports_Data (portcalls) and Daily_Chokepoints_Data "
          "(n_total), https://portwatch.imf.org")

MAIN_HOURS = 144.0            # the severity rule's critical duration (expected duration at decision time; protocol)
CAPE_SHIFT_DAYS = 10          # ASSUMPTION (protocol): great-circle Suez -> Cape marker 4,016 nm / 388.8 nm/day
POST_WINDOW_DAYS = 32         # addendum: Suez and the Cape downloaded to 32 days after the window (E1 clearance)
BASELINE_DAYS = 28
CHOKEPOINTS = {"suez": "chokepoint1", "panama": "chokepoint2", "bab_el_mandeb": "chokepoint4",
               "malacca": "chokepoint5", "cape": "chokepoint7"}
COMPARED = ["capped_user_equilibrium", "capped_system_optimal", "system_optimal", "user_equilibrium",
            "free_capacity_split", "nearest"]
LABELS = {"capped_user_equilibrium": "SupplyPulse (capped UE)", "capped_system_optimal": "capped SO",
          "system_optimal": "uncapped SO", "user_equilibrium": "uncapped UE",
          "free_capacity_split": "free-capacity split", "nearest": "nearest"}

# Events, windows (inclusive), nodes and the baseline flags, as fixed in the protocol (EXPERIMENTS tables).
# flags: is the 28-day baseline / the one-year-earlier window flagged (protocol "Baselines" table)?
EVENTS = {
    "E1": {"name": "Ever Given, Suez (full closure)", "kind": "canal", "port_id": "P045", "node": "chokepoint1",
           "start": "2021-03-23", "end": "2021-03-29", "actual_hours": 151.0, "full_closure": True,
           "bypass_node": "chokepoint7", "info_nodes": [], "flags": {"28day": False, "year_earlier": True},
           "backlog": True},
    "E2": {"name": "Yantian COVID shutdown (partial)", "kind": "port", "port_id": "P004", "node": "port1414",
           "start": "2021-05-21", "end": "2021-06-23", "actual_hours": 34 * 24.0, "full_closure": False,
           "bypass_node": None, "info_nodes": ["port1189", "port242", "port474", "port2029"],
           "flags": {"28day": False, "year_earlier": True}},
    "E5": {"name": "Red Sea / Houthi (partial; Suez to Cape)", "kind": "canal", "port_id": "P045",
           "node": "chokepoint1", "start": "2023-12-15", "end": "2024-03-13", "actual_hours": 90 * 24.0,
           "full_closure": False, "bypass_node": "chokepoint7", "info_nodes": ["chokepoint4"],
           "flags": {"28day": True, "year_earlier": False}, "backlog": False},
    "E3": {"name": "Shanghai lockdown (partial; demand also fell)", "kind": "port", "port_id": "P001",
           "node": "port1188", "start": "2022-04-01", "end": "2022-05-31", "actual_hours": 61 * 24.0,
           "full_closure": False, "bypass_node": None, "info_nodes": [],
           "flags": {"28day": True, "year_earlier": True}},
    "E4": {"name": "Panama drought (secondary, descriptive)", "kind": "canal", "port_id": "P049",
           "node": "chokepoint2", "start": "2023-11-03", "end": "2023-12-14", "actual_hours": 42 * 24.0,
           "full_closure": False, "bypass_node": None, "info_nodes": ["chokepoint1"],
           "flags": {"28day": True, "year_earlier": False}, "backlog": False},
}


# ── units ─────────────────────────────────────────────────────────────────────────────────────────────────────
class UnitError(TypeError):
    """Two quantities with different units were compared."""


class Ships(float):
    unit = "ships"


class ShipsPerDay(float):
    unit = "ships/day"


def ratio(predicted, observed):
    """predicted / observed, only for the same unit (Ships with Ships, ShipsPerDay with ShipsPerDay).
    None when the observed value is not above 0 (addendum)."""
    for v in (predicted, observed):
        if not isinstance(v, (Ships, ShipsPerDay)):
            raise UnitError(f"{v!r} has no unit (use Ships or ShipsPerDay)")
    if type(predicted) is not type(observed):
        raise UnitError(f"cannot compare {predicted.unit} with {observed.unit}")
    return float(predicted) / float(observed) if observed > 0 else None


# ── dates ─────────────────────────────────────────────────────────────────────────────────────────────────────
def d(s):
    return date.fromisoformat(s)


def days_between(start, end):
    """Every date from start to end, both included."""
    start, end = d(start) if isinstance(start, str) else start, d(end) if isinstance(end, str) else end
    if end < start:
        raise ValueError(f"window ends ({end}) before it starts ({start})")
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def one_year_before(day):
    try:
        return day.replace(year=day.year - 1)
    except ValueError:              # 29 Feb
        return day.replace(year=day.year - 1, day=28)


def baseline_28(start):
    """The 28 days ending the day before the window."""
    s = d(start)
    return s - timedelta(days=BASELINE_DAYS), s - timedelta(days=1)


def year_earlier(start, end):
    """The window's start one year earlier, same number of days."""
    n = len(days_between(start, end))
    s = one_year_before(d(start))
    return s, s + timedelta(days=n - 1)


def capacity_period(start):
    """The window's start one year earlier to the day before the window (never overlaps the window)."""
    s = d(start)
    return one_year_before(s), s - timedelta(days=1)


def shift(start, end, days):
    return d(start) + timedelta(days=days), d(end) + timedelta(days=days)


def primary_baseline(flags):
    """Protocol rule: 28-day unless flagged; else one year earlier if not flagged; else both (no primary)."""
    if not flags["28day"]:
        return "28day"
    if not flags["year_earlier"]:
        return "year_earlier"
    return None


# ── data ──────────────────────────────────────────────────────────────────────────────────────────────────────
class ChecksumError(RuntimeError):
    """A history file does not match the manifest (changed, missing or not listed)."""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_manifest(history_dir=HISTORY_DIR):
    manifest_path = history_dir / "MANIFEST.json"
    if not manifest_path.exists():
        raise ChecksumError(f"no manifest in {history_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, meta in manifest["files"].items():
        path = history_dir / name
        if not path.exists():
            raise ChecksumError(f"{name}: listed in the manifest but missing")
        if sha256(path) != meta["sha256"]:
            raise ChecksumError(f"{name}: SHA-256 does not match the manifest (file changed)")
    unlisted = {p.name for p in history_dir.glob("*.csv")} - set(manifest["files"])
    if unlisted:
        raise ChecksumError(f"files not in the manifest: {sorted(unlisted)}")
    return manifest


def load_series(event_id, history_dir=HISTORY_DIR):
    """{PortWatch id: {date: daily count}} for one event (ports: portcalls; chokepoints: n_total)."""
    out = {}
    for kind in ("ports", "chokepoints"):
        path = history_dir / f"{event_id}_{kind}.csv"
        if not path.exists():
            continue
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                v = row["value"]
                out.setdefault(row["id"], {})[d(row["date"])] = None if v == "" else float(v)
    return out


def window_mean(series, start, end):
    """(mean over the dates present, including zero days; number of dates with no row). Addendum."""
    days = days_between(start, end)
    vals = [series[x] for x in days if series.get(x) is not None]
    missing = len(days) - len(vals)
    if not vals:
        raise ValueError(f"no data from {start} to {end}")
    return ShipsPerDay(sum(vals) / len(vals)), missing


def summed(series_by_id, ids, share=1.0):
    """{date: total} over several PortWatch ids (a SupplyPulse port made of several), times its share.
    Same rule as agents/port_capacity.daily_calls (a missing id counts as 0 on that date)."""
    out = {}
    for pid in ids:
        for day, v in series_by_id.get(pid, {}).items():
            out[day] = out.get(day, 0.0) + (v or 0.0)
    return {k: v * share for k, v in out.items()}


# ── measured quantities ───────────────────────────────────────────────────────────────────────────────────────
def closure_share(window, baseline):
    """1 - window mean / baseline mean, clipped to [0, 1] (window above baseline gives 0)."""
    if not (isinstance(window, ShipsPerDay) and isinstance(baseline, ShipsPerDay)):
        raise UnitError("closure share compares two daily means (ShipsPerDay)")
    if baseline <= 0:
        raise ValueError("baseline mean must be above 0")
    return min(1.0, max(0.0, 1.0 - window / baseline))


def backlog(baseline_mean, daily):
    """Sum over the closure days of (baseline mean - actual transits): ships missing during the closure."""
    if not isinstance(baseline_mean, ShipsPerDay):
        raise UnitError("baseline mean must be ShipsPerDay")
    return Ships(sum(baseline_mean - x for x in daily))


def clearance_days(backlog_ships, baseline_mean, daily_after):
    """Days from reopening until the cumulative surge (actual - baseline mean) reaches the backlog; None if never."""
    total = 0.0
    for i, x in enumerate(daily_after, start=1):
        total += x - baseline_mean
        if total >= backlog_ships:
            return i
    return None


# ── rank metrics (port events) ────────────────────────────────────────────────────────────────────────────────
SPEARMAN_MIN_N = 5


def average_ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x, y):
    """Spearman rank correlation with average ranks for ties; None when n < 5 (protocol) or a side is constant."""
    if len(x) != len(y):
        raise ValueError("x and y differ in length")
    if len(x) < SPEARMAN_MIN_N:
        return None
    rx, ry = average_ranks(x), average_ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx, syy = sum((a - mx) ** 2 for a in rx), sum((b - my) ** 2 for b in ry)
    return sxy / (sxx * syy) ** 0.5 if sxx > 0 and syy > 0 else None


def top_k(values, k):
    """The k names with the highest values (ties broken by name, so the result is deterministic)."""
    return {n for n, _ in sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))[:k]}


def top_k_overlap(predicted, observed):
    """Share of the top-k candidates in common, k = min(3, n - 1)."""
    if set(predicted) != set(observed):
        raise ValueError("predicted and observed must cover the same candidates")
    k = min(3, len(predicted) - 1)
    if k < 1:
        return {"k": k, "overlap": None}
    return {"k": k, "overlap": len(top_k(predicted, k) & top_k(observed, k)) / k,
            "predicted_top": sorted(top_k(predicted, k)), "observed_top": sorted(top_k(observed, k))}


# ── capacity of the nodes involved (12-month period) ─────────────────────────────────────────────────────────
def node_capacity(daily_counts, q=port_capacity.CAPACITY_PERCENTILE):
    """The current method (agents/port_capacity.py): zero days left out, C = p95 rounded to 0.01,
    utilisation = mean / p95 rounded to 0.001."""
    observed = [c for c in daily_counts if c and c > 0]
    cap = port_capacity.percentile(observed, q)
    mean = sum(observed) / len(observed)
    return {"vessel_capacity": round(cap, 2), "current_utilization": round(mean / cap, 3),
            "mean_daily": round(mean, 2), "days_used": len(observed), "zero_days": len(daily_counts) - len(observed)}


def capacity_table(series_by_id, names, start, end):
    """{SupplyPulse name: capacity row} for the canals/ports involved, from the capacity period."""
    sh = port_capacity.shares(ports())
    days = days_between(start, end)
    table = {}
    for name in names:
        if name in port_capacity.CHOKEPOINT_IDS:
            s = series_by_id.get(port_capacity.CHOKEPOINT_IDS[name], {})
        elif name in port_capacity.PORTWATCH_IDS:
            s = summed(series_by_id, port_capacity.PORTWATCH_IDS[name], sh[name])
        else:
            continue                                   # open-ocean bypass: uncongested, no capacity
        table[name] = node_capacity([s[x] for x in days if x in s])
    return table


@contextmanager
def involved_capacity(table):
    """Set capacity and utilisation of the involved nodes in the loaded reference data (in memory; restored)."""
    saved = {}
    for p in ports():
        if p["name"] in table:
            saved[p["name"]] = (p["vessel_capacity"], p["current_utilization"])
            p["vessel_capacity"] = table[p["name"]]["vessel_capacity"]
            p["current_utilization"] = table[p["name"]]["current_utilization"]
    try:
        yield
    finally:
        for p in ports():
            if p["name"] in saved:
                p["vessel_capacity"], p["current_utilization"] = saved[p["name"]]


# ── model runs ────────────────────────────────────────────────────────────────────────────────────────────────
def candidates(port_id):
    """The model's candidate alternatives for a disrupted node (names), the same list every strategy uses."""
    return [a["name"] for a in route.get_alternate_ports(port_id, "critical", 100, MAIN_HOURS)]


def model_run(port_id, rate_per_day, hours, year):
    """One pre-registered run: diverted ships per day x D days (whole ships), every compared strategy."""
    days = evaluation.event_days(hours)
    vessels = max(1, round(rate_per_day * days))
    alts = route.get_alternate_ports(port_id, "critical", vessels, hours)
    origin_cc = (port_by_id(port_id) or {}).get("country_code")
    per_day = route.ships_per_day(vessels, hours)
    out = {"vessels": vessels, "duration_hours": hours, "ships_per_day": per_day, "strategies": {}}
    for s, flows in ga.allocations(alts, vessels, hours).items():
        if s not in COMPARED:
            continue
        m = ga.evaluate_allocation(alts, flows, vessels, origin_cc, year, per_day, hours)
        by = {a["name"]: {"link_type": a.get("link_type"), "ships_per_day": f, "ships": f * days}
              for a, f in zip(alts, flows)}
        wait = sum(v["ships"] for v in by.values() if v["link_type"] == route.WAIT_LINK_TYPE)
        bypass = sum(v["ships_per_day"] for v in by.values() if v["link_type"] == "open_ocean_bypass")
        out["strategies"][s] = {
            "options": by,
            "predicted_waiting_ships": wait,
            "predicted_bypass_ships_per_day": bypass,
            "travel_time_days": m["travel_time_days"], "queued_share": m["queued_share"],
            "queued_at_ports_share": m["queued_at_ports_share"],
            "waiting_at_canal_share": m["waiting_at_canal_share"],
            "planned_overload_share": m["planned_overload_share"]}
    return out


def pre_registered_runs(ev):
    """Canal events: main, perfect foresight, stated capacity, both. Port events: main, perfect foresight."""
    runs = [("main", MAIN_HOURS, False), ("perfect_foresight", ev["actual_hours"], False)]
    if ev["kind"] == "canal":
        runs += [("stated_capacity", MAIN_HOURS, True), ("perfect_foresight_stated_capacity", ev["actual_hours"], True)]
    return runs


def _baselines(series, ev):
    b28, by = baseline_28(ev["start"]), year_earlier(ev["start"], ev["end"])
    m28, miss28 = window_mean(series, *b28)
    my, missy = window_mean(series, *by)
    return {"28day": {"dates": [str(b28[0]), str(b28[1])], "mean": m28, "missing_days": miss28,
                      "flagged": ev["flags"]["28day"]},
            "year_earlier": {"dates": [str(by[0]), str(by[1])], "mean": my, "missing_days": missy,
                             "flagged": ev["flags"]["year_earlier"]}}


def run_event(event_id, series=None, history_dir=HISTORY_DIR):
    ev = EVENTS[event_id]
    series = series if series is not None else load_series(event_id, history_dir)
    node = series[ev["node"]]
    primary = primary_baseline(ev["flags"])
    model_baseline = primary or "28day"            # addendum: E3 (no primary) runs the model on the 28-day one
    bases = _baselines(node, ev)
    win, win_missing = window_mean(node, ev["start"], ev["end"])
    shares = {k: closure_share(win, b["mean"]) for k, b in bases.items()}
    model_share = 1.0 if ev["full_closure"] else shares[model_baseline]
    rate = ShipsPerDay(bases[model_baseline]["mean"] * model_share)
    year = d(ev["start"]).year

    disrupted = port_by_id(ev["port_id"])
    involved = [disrupted["name"]] + candidates(ev["port_id"])
    cap_start, cap_end = capacity_period(ev["start"])
    table = capacity_table(series, involved, cap_start, cap_end)

    runs = {}
    for label, hours, stated in pre_registered_runs(ev):
        with involved_capacity(table), (port_capacity.stated_canal_capacity() if stated else nullcontext()):
            room = port_capacity.canal_room().get(disrupted["name"])
            runs[label] = {"canal_room": room, **model_run(ev["port_id"], rate, hours, year)}

    out = {"event": event_id, "name": ev["name"], "kind": ev["kind"], "window": [ev["start"], ev["end"]],
           "window_mean": win, "window_missing_days": win_missing, "baselines": bases,
           "primary_baseline": primary, "model_baseline": model_baseline, "measured_closure_share": shares,
           "model_closure_share": model_share, "diverted_ships_per_day": rate,
           "capacity_period": [str(cap_start), str(cap_end)], "capacity": table, "runs": runs}
    if ev["kind"] == "canal":
        out["observed"] = canal_observed(ev, series, bases[model_baseline], table.get(disrupted["name"]),
                                         disrupted["name"])
        out["comparison"] = canal_comparison(out)
    else:
        out["observed"] = port_observed(ev, series, involved[1:])
        out["comparison"] = port_comparison(out)
    return out


def canal_observed(ev, series, base, cap_row, canal_name):
    """base = the baseline the model runs on (its dates are also the bypass node's baseline, not shifted)."""
    node = series[ev["node"]]
    base_mean = base["mean"]
    window_days = days_between(ev["start"], ev["end"])
    daily = [node[x] for x in window_days if node.get(x) is not None]
    out = {("backlog_ships" if ev.get("backlog") else "missing_transits_ships"): backlog(base_mean, daily)}
    if ev.get("backlog"):
        after = days_between(d(ev["end"]) + timedelta(days=1), d(ev["end"]) + timedelta(days=POST_WINDOW_DAYS))
        after_vals = [node[x] for x in after if node.get(x) is not None]
        out["clearance_days"] = clearance_days(out["backlog_ships"], base_mean, after_vals)
        out["clearance_searched_days"] = POST_WINDOW_DAYS
        stated = port_capacity.CANAL_STATED_CAPACITY.get(canal_name)
        out["surge"] = {"max_daily_transits_after": max(after_vals),
                        "max_day": str(after[after_vals.index(max(after_vals))]),
                        "capacity_p95": cap_row["vessel_capacity"], "capacity_stated": stated,
                        "days_above_p95": sum(v > cap_row["vessel_capacity"] for v in after_vals),
                        "days_above_stated": sum(v > stated for v in after_vals) if stated else None,
                        "baseline_mean": base_mean}
    if ev["bypass_node"]:
        bp = series[ev["bypass_node"]]
        b28 = tuple(d(x) for x in base["dates"])
        bmean, bmiss = window_mean(bp, *b28)
        shifted = shift(ev["start"], ev["end"], CAPE_SHIFT_DAYS)
        sm, smiss = window_mean(bp, *shifted)
        um, umiss = window_mean(bp, ev["start"], ev["end"])
        out["bypass"] = {"node": ev["bypass_node"], "baseline_dates": [str(b28[0]), str(b28[1])],
                         "baseline_mean": bmean, "shifted_window": [str(shifted[0]), str(shifted[1])],
                         "shifted_window_mean": sm, "extra_per_day_shifted": ShipsPerDay(sm - bmean),
                         "extra_per_day_unshifted": ShipsPerDay(um - bmean),
                         "missing_days": {"baseline": bmiss, "shifted": smiss, "unshifted": umiss}}
    out["info_nodes"] = {}
    for nid in ev["info_nodes"]:
        s = series.get(nid, {})
        w, _ = window_mean(s, ev["start"], ev["end"])
        b, _ = window_mean(s, *baseline_28(ev["start"]))
        y, _ = window_mean(s, *year_earlier(ev["start"], ev["end"]))
        out["info_nodes"][nid] = {"window_mean": w, "baseline_28day_mean": b, "year_earlier_mean": y}
    return out


def canal_comparison(res):
    obs = res["observed"]
    observed_wait = obs.get("backlog_ships")
    out = {}
    for label, run in res["runs"].items():
        out[label] = {}
        for s, m in run["strategies"].items():
            row = {"predicted_waiting_ships": Ships(m["predicted_waiting_ships"]),
                   "predicted_bypass_ships_per_day": ShipsPerDay(m["predicted_bypass_ships_per_day"])}
            if observed_wait is not None:
                row["waiting_vs_backlog"] = ratio(row["predicted_waiting_ships"], observed_wait)
            if "bypass" in obs:
                row["bypass_vs_observed_shifted"] = ratio(row["predicted_bypass_ships_per_day"],
                                                          obs["bypass"]["extra_per_day_shifted"])
                row["bypass_vs_observed_unshifted"] = ratio(row["predicted_bypass_ships_per_day"],
                                                            obs["bypass"]["extra_per_day_unshifted"])
            out[label][s] = row
    return out


def port_observed(ev, series, candidate_names):
    sh = port_capacity.shares(ports())
    out = {}
    for name in candidate_names:
        s = summed(series, port_capacity.PORTWATCH_IDS[name], sh[name])
        w, _ = window_mean(s, ev["start"], ev["end"])
        b28, _ = window_mean(s, *baseline_28(ev["start"]))
        by, _ = window_mean(s, *year_earlier(ev["start"], ev["end"]))
        out[name] = {"window_mean": w, "extra_vs_28day": ShipsPerDay(w - b28), "extra_vs_year_earlier":
                     ShipsPerDay(w - by)}
    info = {}
    for nid in ev["info_nodes"]:
        s = series.get(nid, {})
        w, _ = window_mean(s, ev["start"], ev["end"])
        b28, _ = window_mean(s, *baseline_28(ev["start"]))
        info[nid] = {"window_mean": w, "extra_vs_28day": ShipsPerDay(w - b28)}
    return {"candidates": out, "info_nodes": info}


def port_comparison(res):
    out = {}
    cands = res["observed"]["candidates"]
    keys = ["extra_vs_28day", "extra_vs_year_earlier"]
    for label, run in res["runs"].items():
        out[label] = {}
        for s, m in run["strategies"].items():
            pred = {n: m["options"][n]["ships_per_day"] for n in cands}
            row = {"predicted_extra_per_day": pred}
            for k in keys:
                obs = {n: cands[n][k] for n in cands}
                names = sorted(cands)
                row[k] = {"spearman": spearman([pred[n] for n in names], [obs[n] for n in names]),
                          "top_k": top_k_overlap(pred, obs),
                          "direction_agrees": {n: (pred[n] > 0) == (obs[n] > 0) for n in names}}
            out[label][s] = row
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("events", nargs="+", choices=list(EVENTS))
    p.add_argument("--out-dir", default=None)
    args = p.parse_args(argv)
    common.capture_git_state()
    os.environ["SUPPLYPULSE_STATIC_UTIL"] = "1"
    os.environ["SUPPLYPULSE_QUIET"] = "1"
    os.environ["SUPPLYPULSE_NO_LLM"] = "1"
    manifest = verify_manifest()
    for e in args.events:
        res = run_event(e)
        path = common.write_result(f"case_study_{e}", res, {
            "enforce_gate": False, "gate_role": "not used: real events, not GDELT", "dataset_split": "none",
            "llm_enabled": False, "data": SOURCE, "manifest_sha256": sha256(MANIFEST_FILE),
            "manifest_fetched_at_utc": manifest.get("fetched_at_utc"), "main_hours": MAIN_HOURS,
            "cape_shift_days": CAPE_SHIFT_DAYS, "utilisation": "static, from the 12-month capacity period"},
            out_dir=args.out_dir)
        print(f"written: {path}")


if __name__ == "__main__":
    main()
