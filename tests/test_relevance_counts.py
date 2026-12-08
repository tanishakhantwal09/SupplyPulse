"""experiments/relevance_counts.py and the relevance filter of the gap ablation, on synthetic frames (no model)."""
import pandas as pd
import pytest

from experiments import common
from experiments import gap_ablation as ga
from experiments import relevance_counts as rc

ROWS = [  # event_id, url, severity, mentions, goldstein, tone  (gate PROCEED needs a strong signal)
    (1, "https://n.com/typhoon-shuts-port", "high", 60, -8.0, -9.0),
    (2, "https://n.com/cargo-ship-seized", "critical", 60, -8.0, -9.0),
    (3, "https://n.com/doctor-arrested-in-multan", "high", 60, -8.0, -9.0),
    (4, "https://n.com/port-harcourt-crime", "medium", 3, -1.0, -2.0),
]


def _df():
    return pd.DataFrame(ROWS, columns=["event_id", "source_url", "severity", "num_mentions", "goldstein_scale", "avg_tone"])


def test_counts_follow_keywords_then_classifier_then_gate():
    scores = {"typhoon shuts port": 0.9, "cargo ship seized": 0.4, "port harcourt crime": 0.6}
    called = []

    def fake(slugs):
        called.extend(slugs)
        return [scores[s] for s in slugs]
    r = rc.run(_df(), scorer=fake)
    c = r["counts"]
    assert called == ["typhoon shuts port", "cargo ship seized", "port harcourt crime"]   # never the Multan row
    assert c["all"] == 4 and c["after_keywords"] == 3
    assert c["by_threshold"]["0.5"]["after_classifier"] == 2 and c["by_threshold"]["0.5"]["after_gate"] == 1
    assert c["by_threshold"]["0.3"]["after_classifier"] == 3 and c["by_threshold"]["0.3"]["after_gate"] == 2
    assert c["by_threshold"]["0.7"]["after_classifier"] == 1
    assert c["gate_alone_proceed"] == 3
    assert r["keyword_events"]["event_id"] == ["1", "2", "4"] and r["keyword_events"]["score"] == [0.9, 0.4, 0.6]


def _saved(tmp_path, sha, sample=None, scores=(0.9, 0.4, 0.6)):
    path = tmp_path / "relevance_counts.json.gz"
    import gzip
    import json
    from agents import relevance
    with gzip.open(path, "wt") as f:
        json.dump({"config": {"sample_size": sample, "dev_file_sha256": sha, "git_commit": "abc",
                              "relevance_model_revision": relevance.MODEL_REVISION},
                   "results": {"keyword_events": {"event_id": ["1", "2", "4"], "keyword_hits": ["", "", ""],
                                                   "score": list(scores)}}}, f)
    return path


def test_gap_ablation_relevance_filter_uses_the_saved_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "dev_file_info", lambda: {"dev_file": "x", "dev_file_sha256": "S"})
    out, cfg = ga.relevance_filter(_df(), _saved(tmp_path, "S"))
    assert out["event_id"].tolist() == [1, 4] and cfg["events_after_relevance_filter"] == 2
    out, _ = ga.relevance_filter(_df(), _saved(tmp_path, "S"), threshold=0.7)
    assert out["event_id"].tolist() == [1]
    with pytest.raises(ValueError):
        ga.relevance_filter(_df(), _saved(tmp_path, "OTHER"))          # another development file
    with pytest.raises(ValueError):
        ga.relevance_filter(_df(), _saved(tmp_path, "S", sample=100))  # a sample, not the full set
