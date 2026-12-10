"""sweep_significance: ports resampled as clusters, Wilcoxon on port-level means with zeros dropped, matches the sweep."""
import json

import numpy as np
import pytest

from experiments import sweep_significance as ss


def _rows(port_diffs):
    """One row per scenario: SupplyPulse travel time = diff, baseline 0; overload 0 for both."""
    rows = []
    for port, diffs in port_diffs.items():
        for d in diffs:
            rows.append({"port_id": port, "fallback_candidates": False,
                         ss.SUPPLYPULSE: {"travel_time_days": d, "planned_overload_share": 0.0},
                         **{b: {"travel_time_days": 0.0, "planned_overload_share": 0.0} for b in ss.BASELINES}})
    return rows


def test_cluster_bootstrap_keeps_the_scenarios_of_a_port_together():
    rows = _rows({"A": [1.0, 1.0, 1.0], "B": [0.0, 0.0, 0.0]})
    ports, groups = ss.by_port(rows)
    assert ports == ["A", "B"] and [len(g) for g in groups] == [3, 3]
    d = np.array([r[ss.SUPPLYPULSE]["travel_time_days"] for r in rows])
    draws = ss.cluster_resamples(2, resamples=2000)
    sums = np.array([d[g].sum() for g in groups])
    means = sums[draws].sum(axis=1) / 6
    assert set(np.round(means, 9)) <= {0.0, 0.5, 1.0}          # never a mix inside a port
    lo, hi = ss.cluster_bootstrap_ci(d, groups, draws)
    assert lo == 0.0 and hi == 1.0


def test_bootstrap_is_reproducible_with_seed_42():
    a, b = ss.cluster_resamples(44), ss.cluster_resamples(44)
    assert a.shape == (ss.RESAMPLES, 44) and (a == b).all()


def test_wilcoxon_drops_zero_ports_and_reports_them():
    w = ss.wilcoxon_ports([0.0, 1e-12, -0.5, -1.0, -2.0, -3.0, 0.25])
    assert w["n_ports"] == 7 and w["zero_ports"] == 2 and w["n_nonzero"] == 5
    assert w["negative_ports"] == 4 and w["positive_ports"] == 1
    assert w["method"] == "exact null distribution" and w["zero_method"].startswith("wilcox")
    assert w["statistic"] == 1.0                                 # rank of 0.25 among |x|
    tied = ss.wilcoxon_ports([-1.0, -1.0, -2.0, 0.5])
    assert tied["method"].startswith("normal approximation")
    none = ss.wilcoxon_ports([0.0, 0.0])
    assert none["p_value"] is None and none["zero_ports"] == 2


def test_compare_counts_ties_and_signs():
    rows = _rows({"A": [0.0, -1.0, 2.0], "B": [0.0, 0.0, -3.0]})
    ports, groups = ss.by_port(rows)
    c = ss.compare(rows, "nearest", "travel_time_days", groups, ss.cluster_resamples(2))
    assert c["ties"] == 3 and c["supplypulse_lower"] == 2 and c["supplypulse_higher"] == 1
    assert c["mean"] == pytest.approx(-2 / 6) and c["median"] == 0.0
    assert c["wilcoxon_port_level"]["n_ports"] == 2


@pytest.fixture(scope="module")
def real():
    sweep, source = ss.load_source()
    return sweep, ss.run(sweep)


def test_real_sweep_matches_the_promoted_summary(real):
    sweep, res = real
    r = sweep["results"]
    for subset, n_s, n_p, key in (("all", 528, 44, "summary"),
                                  ("without_fallback_ports", 408, 34, "summary_without_fallback_ports")):
        sub = res["subsets"][subset]
        assert sub["n_scenarios"] == n_s and sub["n_ports"] == n_p
        s = r[key]["equal_weights"]
        for b in ss.BASELINES:
            for m in ss.METRICS:
                c = sub["comparisons"][b][m]
                assert c["mean"] == pytest.approx(s[ss.SUPPLYPULSE][m] - s[b][m], abs=1e-12)
                assert c["wilcoxon_port_level"]["n_ports"] == n_p
        for b in ("capped_system_optimal", "system_optimal"):
            paired = r["paired_supplypulse_minus"][b][subset]
            assert sub["comparisons"][b]["travel_time_days"]["ties"] == paired["tie_count"]
            assert sub["comparisons"][b]["travel_time_days"]["median"] == pytest.approx(paired["median_days"])
        overload = sub["comparisons"]["capped_system_optimal"]["planned_overload_share"]
        assert overload["ties"] == n_s and overload["wilcoxon_port_level"]["p_value"] is None


def test_dirty_source_is_refused(tmp_path):
    (tmp_path / ss.SOURCE).write_bytes(b"")
    import gzip
    with gzip.open(tmp_path / ss.SOURCE, "wt") as f:
        json.dump({"config": {"git_dirty": True}, "results": {}}, f)
    with pytest.raises(SystemExit, match="not from a clean commit"):
        ss.load_source(tmp_path)
