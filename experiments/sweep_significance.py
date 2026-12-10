"""Paired comparison of SupplyPulse with each baseline over the 528-scenario sweep (descriptive, fixed scenario grid).

Reads ONLY the promoted experiments/results/scenario_sweep.json.gz (no scenario is rerun) and writes
experiments/runs/sweep_significance.json; promote with experiments/promote_results.py from a clean commit.

For each baseline b and each metric m (mean travel time, planned overload share), per scenario s:
    d_s = m(SupplyPulse, s) - m(b, s)          (positive = SupplyPulse higher: slower / more overload)
Reported for all 528 scenarios (44 ports) and for the 408 without fallback ports (34 ports):
  - mean, median and number of ties of d_s; a tie is |d_s| <= TIE_TOL (floating point; same rule as
    scenario_sweep.py's paired comparison);
  - 95% CLUSTER bootstrap CI of the mean: ports are resampled with replacement and every resampled port brings all
    its scenarios (scenarios of one port are not independent); 10,000 resamples, seed 42, percentile interval;
    one set of resamples per subset, shared by every comparison;
  - Wilcoxon signed-rank test on the PORT-LEVEL mean differences (one value per port: 44, or 34), not on single
    scenarios. Zero handling: Wilcoxon's original method (zero_method "wilcox"): port-level differences with
    |x| <= TIE_TOL are dropped before ranking, and their number is reported. Exact null distribution when no two
    remaining |x| tie (to 1e-12) and n <= 50, otherwise the normal approximation with tie correction. Two-sided.
    Not computed when fewer than 1 non-zero port remains.
The 528 scenarios are a fixed grid (ports x closure shares x durations), not a random sample of disruptions: the
CIs and p-values describe how consistent the difference is across ports of this grid, not a population estimate.
No correction for multiple comparisons (7 baselines x 2 metrics x 2 subsets).

Run:  python3 -m experiments.sweep_significance
"""
import argparse
import hashlib
import statistics

import numpy as np
from scipy import stats

from experiments import common

SOURCE = "scenario_sweep.json.gz"
SUPPLYPULSE = "capped_user_equilibrium"
BASELINES = ["capped_system_optimal", "system_optimal", "user_equilibrium", "free_capacity_split", "bpr_no_split",
             "score_no_bpr", "nearest"]
METRICS = {"travel_time_days": "mean travel time (days)", "planned_overload_share": "planned overload share"}
RESAMPLES = 10_000
SEED = 42
TIE_TOL = 1e-9


def load_source(results_dir=common.RESULTS_DIR):
    path = results_dir / SOURCE
    data = common.read_result_file(path)
    if data["config"].get("git_dirty") is not False:
        raise SystemExit(f"{SOURCE} is not from a clean commit")
    return data, {"file": SOURCE, "commit": data["config"]["git_commit"],
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def by_port(rows):
    """Port ids in first-seen order and, per port, the indices of its scenarios."""
    ports = {}
    for i, r in enumerate(rows):
        ports.setdefault(r["port_id"], []).append(i)
    return list(ports), [np.array(ix) for ix in ports.values()]


def cluster_resamples(n_ports, resamples=RESAMPLES, seed=SEED):
    """Port indices drawn with replacement: one row per resample."""
    return np.random.default_rng(seed).integers(0, n_ports, size=(resamples, n_ports))


def cluster_bootstrap_ci(diffs, groups, draws):
    """Percentile 95% CI of the scenario mean when whole ports are resampled."""
    sums = np.array([diffs[g].sum() for g in groups])
    counts = np.array([len(g) for g in groups])
    means = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return [float(lo), float(hi)]


def wilcoxon_ports(port_means):
    """Wilcoxon signed-rank on port-level mean differences, zeros dropped first (Wilcoxon's original method)."""
    x = np.asarray(port_means, dtype=float)
    nonzero = x[np.abs(x) > TIE_TOL]
    out = {"n_ports": int(len(x)), "zero_ports": int(len(x) - len(nonzero)), "n_nonzero": int(len(nonzero)),
           "zero_method": "wilcox (zero port-level differences dropped before ranking)",
           "positive_ports": int((nonzero > 0).sum()), "negative_ports": int((nonzero < 0).sum())}
    if len(nonzero) == 0:
        return {**out, "statistic": None, "p_value": None, "method": "not computed: every port-level difference is 0"}
    tied = len(np.unique(np.round(np.abs(nonzero), 12))) < len(nonzero)
    method = "exact" if (not tied and len(nonzero) <= 50) else "asymptotic"
    res = stats.wilcoxon(nonzero, zero_method="wilcox", alternative="two-sided", method=method,
                         correction=False)
    return {**out, "statistic": float(res.statistic), "p_value": float(res.pvalue),
            "method": "exact null distribution" if method == "exact"
            else "normal approximation with tie correction (tied |differences|)"}


def compare(rows, baseline, metric, groups, draws):
    d = np.array([r[SUPPLYPULSE][metric] - r[baseline][metric] for r in rows], dtype=float)
    port_means = [float(d[g].mean()) for g in groups]
    return {
        "n_scenarios": int(len(d)),
        "mean": float(d.mean()),
        "median": float(statistics.median(d.tolist())),
        "ties": int((np.abs(d) <= TIE_TOL).sum()),
        "supplypulse_lower": int((d < -TIE_TOL).sum()),
        "supplypulse_higher": int((d > TIE_TOL).sum()),
        "ci95_cluster_bootstrap": cluster_bootstrap_ci(d, groups, draws),
        "port_level_median": float(statistics.median(port_means)),
        "wilcoxon_port_level": wilcoxon_ports(port_means),
    }


def analyse(rows):
    ports, groups = by_port(rows)
    draws = cluster_resamples(len(ports))
    return {"n_scenarios": len(rows), "n_ports": len(ports),
            "comparisons": {b: {m: compare(rows, b, m, groups, draws) for m in METRICS} for b in BASELINES}}


def run(sweep):
    rows = sweep["results"]["cases"]
    return {
        "subsets": {"all": analyse(rows),
                    "without_fallback_ports": analyse([r for r in rows if not r["fallback_candidates"]])},
        "difference": "SupplyPulse minus baseline, per scenario (positive = SupplyPulse higher)",
        "metrics": METRICS,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", default="sweep_significance")
    p.add_argument("--out-dir", default=None)
    args = p.parse_args(argv)
    common.capture_git_state()
    sweep, source = load_source()
    results = run(sweep)
    path = common.write_result(args.name, results, {
        "enforce_gate": False, "gate_role": "not applicable: fixed scenario grid, no news signal",
        "dataset_split": "none", "source": source, "supplypulse_strategy": SUPPLYPULSE, "baselines": BASELINES,
        "bootstrap": {"type": "cluster (ports)", "resamples": RESAMPLES, "seed": SEED, "interval": "percentile 95%"},
        "wilcoxon": "two-sided, on port-level mean differences, zero_method wilcox, exact unless tied |x|",
        "tie_tolerance": TIE_TOL, "seed": SEED,
        "interpretation": "descriptive over a fixed scenario grid; no multiple-comparison correction",
    }, out_dir=args.out_dir)
    for subset, res in results["subsets"].items():
        print(f"{subset}: {res['n_scenarios']} scenarios, {res['n_ports']} ports")
        for b, ms in res["comparisons"].items():
            for m, c in ms.items():
                w = c["wilcoxon_port_level"]
                pv = "--" if w["p_value"] is None else f"{w['p_value']:.2g}"
                print(f"  {b:<22} {m:<22} mean {c['mean']:+.4f} [{c['ci95_cluster_bootstrap'][0]:+.4f}, "
                      f"{c['ci95_cluster_bootstrap'][1]:+.4f}] median {c['median']:+.4f} ties {c['ties']} "
                      f"zero ports {w['zero_ports']} p {pv}")
    print(f"written: {path}")
    return results


if __name__ == "__main__":
    main()
