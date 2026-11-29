"""Shanghai and Suez strategy tables (no LLM, static utilisation).

Both scenarios use the dataset rules for a critical event (enrich_gdelt.py): Shanghai (P001,
mega hub) 350 ships over 144 h; Suez Canal (P045, chokepoint) 500 ships over 144 h; event year 2026.
Every strategy is scored by the same evaluator as the gap ablation (experiments/gap_ablation.py).

Run:  python3 -m experiments.scenario_tables [--out-dir DIR] [--name NAME]
"""
import argparse
import os

from experiments import common

SCENARIOS = {
    "shanghai": {"port_id": "P001", "severity": "critical", "vessels": 350, "duration_hours": 144, "year": 2026},
    "suez": {"port_id": "P045", "severity": "critical", "vessels": 500, "duration_hours": 144, "year": 2026},
}
KEYS = ["ports_all_ships", "max_utilisation", "waiting_ships", "avg_wait_of_waiting_days", "unplaceable_ships",
        "travel_time_days", "port_time_days", "planned_overload_share", "queued_share", "unstable_queue_share",
        "mg1_wait_days_stable_ports", "co2_tonnes", "ets_cost_usd"]


def build(demand_source="portwatch", closure_share=None):
    """demand_source 'portwatch': vessels = PortWatch mean daily calls x closure share x days (agents/demand.py;
    canals fall back to the severity-rule count). 'severity_rule': the dataset rule counts in SCENARIOS."""
    from agents import demand
    from agents.reference_data import port_by_id
    from experiments import gap_ablation as ga
    out = {}
    for name, s in SCENARIOS.items():
        if demand_source == "portwatch":
            d = demand.diverted_demand(port_by_id(s["port_id"])["name"], s["duration_hours"], closure_share,
                                       fallback_vessels=s["vessels"])
        else:
            d = {"vessels": s["vessels"], "source": "severity_rule"}
        res = ga.evaluate_case(s["port_id"], s["severity"], d["vessels"], s["duration_hours"], s["year"])
        out[name] = {"scenario": {**s, "vessels": d["vessels"], "severity_rule_vessels": s["vessels"]}, "demand": d,
                     "strategies": {k: {m: v.get(m) for m in KEYS} for k, v in res.items()}}
    return out


def _fmt(x, d=3):
    return "n/a" if x is None else (f"{x:,.{d}f}" if isinstance(x, float) else str(x))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--name", default="scenario_tables")
    p.add_argument("--demand", choices=["portwatch", "severity_rule"], default="portwatch")
    p.add_argument("--closure-share", type=float, default=None)
    args = p.parse_args(argv)
    common.capture_git_state()   # git state at the START of the run
    os.environ["SUPPLYPULSE_STATIC_UTIL"] = "1"
    os.environ["SUPPLYPULSE_QUIET"] = "1"
    result = build(args.demand, args.closure_share)
    for name, r in result.items():
        print(f"\n{name}: {r['scenario']}\n  demand: {r['demand']}")
        for k, m in r["strategies"].items():
            ports = ", ".join(f"{p.replace('Port of ', '')} {n}" for p, n in m["ports_all_ships"].items())
            print(f"  {k:<24} {ports}\n      max util {_fmt(m['max_utilisation'])}  waiting {_fmt(m['waiting_ships'], 1)}"
                  f"  travel(all) {_fmt(m['travel_time_days'])} d  port {_fmt(m['port_time_days'])} d"
                  f"  planned overload {_fmt(m['planned_overload_share'], 2)}  queued {_fmt(m['queued_share'], 2)}  CO2 {_fmt(m['co2_tonnes'], 0)} t"
                  f"  ETS ${_fmt(m['ets_cost_usd'], 0)}")
    path = common.write_result(args.name, result, {"enforce_gate": False, "gate_role": "not used: two manual scenarios",
                                                   "demand_source": args.demand, "closure_share": args.closure_share,
                                                   "dataset_split": "none", "utilisation": "static (ports.json)"},
                               out_dir=args.out_dir)
    print(f"written: {path}")


if __name__ == "__main__":
    main()
