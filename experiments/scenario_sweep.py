"""Scenario sweep: the main rerouting result (BUILD_PLAN 0, step 4; Tanisha, 8 Dec 2026).

Every cargo port (44: mega, major and regional hubs) x closure share (1.0, 0.5, 0.25) x severity duration
(critical 144 h, high 72 h, medium 36 h, low 12 h) = 528 scenarios. Each scenario is built exactly as POST /simulate
builds it (agents/simulation.build_event, then agents/demand.apply_to_event: PortWatch mean daily calls x closure
share x days) and scored with the gap ablation's eight strategies and its one fair evaluator
(experiments/gap_ablation.evaluate_case). No LLM, no gate (user scenarios), static utilisation, year 2026 for the EU
ETS phase-in (ASSUMPTION, the same for every scenario), seed 42 recorded (nothing here is random).

Reported (as decided by Tanisha, 8 Dec 2026):
  - main summary: every scenario weighted equally; one extra line weighted by the disrupted port's PortWatch traffic
    (mean daily calls);
  - the same summary by closure share and by duration;
  - paired comparison per scenario: SupplyPulse's average travel time minus capped SO, and minus uncapped SO
    (positive = SupplyPulse slower): median, worst case (max), and the share of scenarios where each is faster;
  - scenarios whose candidates use the 3-port fallback (fewer than MIN_CANDIDATES cargo ports within 1,500 nm),
    listed by port, and the summary with and without them;
  - per-port table: SupplyPulse vs the best other strategy (lowest mean travel time over the port's 12 scenarios);
  - a separate 36-scenario table for the canals and straits (Suez, Panama, Malacca), outside the main summary.
    Since 9 Dec 2026 (OPEN_ITEMS B24) every strategy may also WAIT at the closed canal ("nearest" picks waiting, so it
    is labelled "nearest/wait" there); the table is given at p95 capacity (main) and at the canals' stated capacity
    (sensitivity), with the canal room mu = C - L under both and the share of ships that wait.

Run:  python3 -m experiments.scenario_sweep [--out-dir DIR]
"""
import argparse
import os
import statistics

from agents import demand, port_capacity, simulation
from agents import route_optimization_agent as route
from agents.enrichment_rules import DURATION_MAP
from agents.reference_data import port_by_id, ports
from experiments import common
from experiments.gap_ablation import (STRATEGIES, SUPPLYPULSE_STRATEGY, canal_decomposition, evaluate_case,
                                      price_of_anarchy, self_enforcement, summarise)

CLOSURE_SHARES = (1.0, 0.5, 0.25)
SEVERITIES = tuple(DURATION_MAP)            # critical, high, medium, low -> 144, 72, 36, 12 h
YEAR = 2026                                 # ASSUMPTION: EU ETS phase-in year for every scenario
CANALS = ("P045", "P049", "P047")           # Suez, Panama, Malacca (have PortWatch chokepoint demand)
COMPARED = ("capped_system_optimal", "system_optimal")
TIE_DAYS = 1e-9                             # differences smaller than this count as ties (floating-point noise)
NOW = None                                  # build_event's clock only names the event; it changes no number


def cargo_ports():
    return [p for p in ports() if p.get("port_type") not in route.NON_CARGO_PORT_TYPES]


def uses_fallback(port_id, radius_nm=None):
    """True if the port's candidates include a nearest-port fallback (fewer than MIN_CANDIDATES within the radius)."""
    return any(basis.startswith("nearest cargo port") for _, basis in route.candidate_ports(port_by_id(port_id), radius_nm))


def scenario_row(port_id, severity, share):
    """Build the POST /simulate event, apply the PortWatch demand, score every strategy."""
    event = demand.apply_to_event(simulation.build_event(port_id, severity, share, now=NOW))
    metrics = evaluate_case(port_id, severity, event["vessels_affected"], event["duration_hours"], YEAR)
    d = event["demand"]
    return {"port_id": port_id, "port": event["nearest_port_name"], "severity": severity,
            "duration_hours": float(event["duration_hours"]), "closure_share": share,
            "vessels": int(event["vessels_affected"]), "demand_source": d["source"],
            "mean_daily_calls": d.get("mean_daily_calls"), "fallback_candidates": uses_fallback(port_id),
            "events": 1, **metrics}


def paired(rows, other):
    """SupplyPulse travel time minus `other`'s, per scenario (days; positive = SupplyPulse slower)."""
    diffs = [r[SUPPLYPULSE_STRATEGY]["travel_time_days"] - r[other]["travel_time_days"] for r in rows]
    if not diffs:
        return None
    faster = [r for r, d in zip(rows, diffs) if d > TIE_DAYS]
    return {
        "n": len(diffs),
        "median_days": statistics.median(diffs), "worst_case_max_days": max(diffs), "best_case_min_days": min(diffs),
        "other_faster_share": len(faster) / len(diffs), "other_faster_count": len(faster),
        "tie_count": sum(abs(d) <= TIE_DAYS for d in diffs),
        "supplypulse_faster_count": sum(d < -TIE_DAYS for d in diffs),
        "other_planned_overload_mean_when_faster": (statistics.mean(r[other]["planned_overload_share"] for r in faster)
                                                    if faster else None),
        "worst_case_scenario": {k: rows[diffs.index(max(diffs))][k] for k in ("port", "severity", "closure_share")},
    }


def wait_share(row, strategy):
    """Share of the scenario's ships that wait at the closed canal (0 for port scenarios)."""
    ships = row[strategy]["ports_all_ships"]
    return sum(n for name, n in ships.items() if name.startswith("Wait at ")) / row["vessels"] if row["vessels"] else 0.0


def canal_table(rows):
    """Summary, wait share and per-canal breakdown for canal/strait scenarios."""
    by_canal = {}
    for name in sorted({r["port"] for r in rows}):
        rs = [r for r in rows if r["port"] == name]
        by_canal[name] = {"summary": summarise(rs),
                          "wait_share": {s: statistics.mean(wait_share(r, s) for r in rs) for s in STRATEGIES},
                          "wait_share_by_duration_hours": {
                              str(h): {s: statistics.mean(wait_share(r, s) for r in rs if r["duration_hours"] == h)
                                       for s in STRATEGIES}
                              for h in sorted({r["duration_hours"] for r in rs}, reverse=True)}}
    return {"summary_equal_weights": summarise(rows),
            "wait_share": {s: statistics.mean(wait_share(r, s) for r in rows) for s in STRATEGIES},
            "self_enforcement": self_enforcement(rows),
            "by_canal": by_canal}


def _weighted(rows, key):
    return [{**r, "events": r[key] or 0.0} for r in rows]


def summaries(rows):
    return {"equal_weights": summarise(rows), "traffic_weighted": summarise(_weighted(rows, "mean_daily_calls"))}


def run(port_ids=None, shares=CLOSURE_SHARES, severities=SEVERITIES, canal_ids=CANALS):
    port_ids = port_ids or [p["port_id"] for p in cargo_ports()]
    rows = [scenario_row(pid, sev, sh) for pid in port_ids for sh in shares for sev in severities]
    no_fb = [r for r in rows if not r["fallback_candidates"]]
    fb_ports = sorted({r["port"] for r in rows if r["fallback_candidates"]})
    sp = SUPPLYPULSE_STRATEGY
    best_travel = [min(r[s]["travel_time_days"] for s in STRATEGIES) for r in rows]
    per_port = []
    for pid in port_ids:
        pr = [r for r in rows if r["port_id"] == pid]
        means = {s: statistics.mean(r[s]["travel_time_days"] for r in pr) for s in STRATEGIES}
        best_other = min((s for s in STRATEGIES if s != sp), key=means.get)
        per_port.append({"port": pr[0]["port"], "fallback_candidates": pr[0]["fallback_candidates"],
                         "supplypulse_travel_days": means[sp], "best_other": best_other,
                         "best_other_travel_days": means[best_other],
                         "best_other_planned_overload": statistics.mean(r[best_other]["planned_overload_share"]
                                                                        for r in pr),
                         "supplypulse_minus_best_other_days": means[sp] - means[best_other]})
    canal_rows = [scenario_row(pid, sev, sh) for pid in canal_ids for sh in shares for sev in severities]
    room_p95 = port_capacity.canal_room()
    with port_capacity.stated_canal_capacity():
        stated_rows = [scenario_row(pid, sev, sh) for pid in canal_ids for sh in shares for sev in severities]
        room_stated = port_capacity.canal_room()
    return {
        "scenarios": len(rows), "ports": len(port_ids), "closure_shares": list(shares),
        "durations_hours": [DURATION_MAP[s] for s in severities],
        "summary": summaries(rows),
        "price_of_anarchy": price_of_anarchy(rows + canal_rows),
        "summary_without_fallback_ports": summaries(no_fb),
        "by_closure_share": {str(sh): summarise([r for r in rows if r["closure_share"] == sh]) for sh in shares},
        "by_duration_hours": {str(DURATION_MAP[s]): summarise([r for r in rows if r["severity"] == s])
                              for s in severities},
        "paired_supplypulse_minus": {o: {"all": paired(rows, o), "without_fallback_ports": paired(no_fb, o)}
                                     for o in COMPARED},
        "fallback": {"scenarios": len(rows) - len(no_fb), "ports": fb_ports,
                     "rule": f"fewer than {route.MIN_CANDIDATES} cargo ports within {route.CANDIDATE_RADIUS_NM:,} nm: "
                             "the nearest cargo ports are added (ASSUMPTION)"},
        "wins": {"supplypulse_lowest_travel_share": sum(r[sp]["travel_time_days"] <= b + TIE_DAYS
                                                        for r, b in zip(rows, best_travel)) / len(rows),
                 "supplypulse_zero_planned_overload_share": sum(r[sp]["planned_overload_share"] == 0
                                                                for r in rows) / len(rows)},
        "per_port": per_port,
        "demand_sources": {s: sum(r["demand_source"] == s for r in rows) for s in {r["demand_source"] for r in rows}},
        "canals_and_straits": {"note": "separate table, NOT in the main summary", "scenarios": len(canal_rows),
                               "strategy_labels": {"nearest": "nearest/wait"},
                               "capacity": "p95 of daily transits (main)", "canal_room": room_p95,
                               **canal_table(canal_rows),
                               "decomposition": canal_decomposition(
                                   canal_rows, lambda r: scenario_row(r["port_id"], r["severity"], r["closure_share"])),
                               "cases": canal_rows,
                               "stated_capacity": {"capacity": "stated canal capacity (sensitivity)",
                                                   "stated": dict(port_capacity.CANAL_STATED_CAPACITY),
                                                   "canal_room": room_stated, **canal_table(stated_rows),
                                                   "cases": stated_rows}},
        "cases": rows,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--name", default="scenario_sweep")
    args = p.parse_args(argv)
    common.capture_git_state()   # git state at the START of the run
    os.environ["SUPPLYPULSE_STATIC_UTIL"] = "1"  # reproducible: no live PortWatch values
    os.environ["SUPPLYPULSE_QUIET"] = "1"
    results = run()
    path = common.write_result(args.name, results, {
        "enforce_gate": False, "gate_role": "not applicable: user scenarios (POST /simulate) have no news signal",
        "dataset_split": "none", "scenario_builder": "agents/simulation.build_event + agents/demand.apply_to_event",
        "evaluator": "experiments/gap_ablation.evaluate_case (one fair evaluator)",
        "year": YEAR, "year_status": "ASSUMPTION (EU ETS phase-in year, same for every scenario)",
        "utilisation": "static (ports.json)", "candidate_radius_nm": route.CANDIDATE_RADIUS_NM,
        "min_candidates": route.MIN_CANDIDATES, "rho_max": route.RHO_MAX, "closure_shares": list(CLOSURE_SHARES),
        "durations": dict(DURATION_MAP), "duration_status": "ASSUMPTION (severity rule, enrich_gdelt.py)",
        "weights": "main: each scenario equal; extra line: disrupted port's PortWatch mean daily calls",
        "strategies": STRATEGIES, "supplypulse_strategy": SUPPLYPULSE_STRATEGY,
    }, out_dir=args.out_dir, compress=True)
    s = results["summary"]["equal_weights"]
    print(f"{results['scenarios']} scenarios ({results['ports']} ports); fallback scenarios {results['fallback']['scenarios']}")
    for k, m in s.items():
        print(f"  {k:<24} planned overload {m['planned_overload_share']:.3f}  queued {m['queued_share']:.4f}  "
              f"travel {m['travel_time_days']:.3f} d  wait of waiting {m['avg_wait_of_waiting_days']:.3f} d")
    for o, v in results["paired_supplypulse_minus"].items():
        a = v["all"]
        print(f"  SupplyPulse - {o}: median {a['median_days']:+.4f} d, worst {a['worst_case_max_days']:+.4f} d, "
              f"{o} faster in {a['other_faster_count']} of {a['n']} ({a['other_faster_share']:.1%})")
    print(f"written: {path}")
    return results


if __name__ == "__main__":
    main()
