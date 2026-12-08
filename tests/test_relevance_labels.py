"""Relevance labelling (labelling_kit.py, experiments/labeling/README.md): samples and metrics on made-up data."""
import pandas as pd
import pytest

from agents import confidence
from experiments import labelling_kit as lk


def _held(n=1000, n_kw=200):
    rows = []
    for i in range(n):
        url = f"https://n.com/ship-cargo-delay-{i}" if i < n_kw else f"https://n.com/election-result-{i}"
        rows.append({"event_id": str(10_000 + i), "source_url": url, "nearest_port_name": "Port of X"})
    return pd.DataFrame(rows)


def test_samples_are_blind_disjoint_and_skip_labelled_events():
    held = _held()
    excluded = {"10000", "10001", "10500"}
    sheet, key, info = lk.make_samples(held, excluded)
    assert list(sheet.columns) == lk.SHEET_COLUMNS and len(sheet) == 200
    assert (sheet["label"] == "").all() and (sheet["basis"] == "").all()
    assert sheet["event_id"].is_unique and not set(sheet["event_id"]) & excluded
    assert key["sample"].value_counts().to_dict() == {"random": 100, "keyword": 100}
    assert key.loc[key["sample"] == "keyword", "keyword_pass"].all()
    assert "sample" not in sheet.columns and "keyword_pass" not in sheet.columns          # blind
    assert info["held_out_events"] == 1000 and info["held_out_keyword_events"] == 200
    again, _, _ = lk.make_samples(held, excluded)
    assert again.equals(sheet)                                                          # seed 42: reproducible
    assert key["sample"].iloc[:10].nunique() == 2                                       # shuffled together


def test_labels_must_be_yes_or_no_and_basis_article_or_url_only():
    key = pd.DataFrame({"event_id": ["1", "2"], "sample": ["random", "keyword"], "adjudicated": ["", ""]})
    good = pd.DataFrame({"event_id": ["1", "2"], "url": ["u", "v"], "port": ["p", "p"], "label": ["Yes", "no"],
                         "basis": ["article", "url_only"]})
    m = lk.merged_relevance_labels({"tanisha": good, "mirza": good}, key)
    assert m["annotator_1"].tolist() == ["1", "0"]
    with pytest.raises(ValueError):
        lk.merged_relevance_labels({"tanisha": good.assign(label=["maybe", "no"]), "mirza": good}, key)
    with pytest.raises(ValueError):
        lk.merged_relevance_labels({"tanisha": good.assign(basis=["headline", ""]), "mirza": good}, key)


def test_wilson_interval_known_values():
    lo, hi = lk.wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    assert lk.wilson(0, 10)[0] == 0.0 and lk.wilson(0, 10)[1] == pytest.approx(0.2775, abs=1e-4)
    assert lk.wilson(0, 0) is None


def _scored_case():
    """Random sample: 20 keyword events (10 relevant) + 80 others (4 relevant); keyword sample: 100 (60 relevant).
    Population: 1,000 held-out events, 200 keyword-matched."""
    rows = []
    def add(i, sample, kw, y, score, proceed):
        rows.append({"event_id": str(i), "sample": sample, "keyword_pass": kw, "y": y, "score": score,
                     "gate_action": confidence.PROCEED if proceed else confidence.REJECT})
    i = 0
    for j in range(20):                       # random, keyword
        add(i, "random", True, j < 10, 0.9 if j < 8 or j >= 18 else 0.2, True); i += 1
    for j in range(80):                       # random, no keyword
        add(i, "random", False, j < 4, None, j < 2 or j >= 70); i += 1
    for j in range(100):                      # keyword sample
        add(i, "keyword", True, j < 60, 0.9 if j < 50 or j >= 90 else 0.2, True); i += 1
    ev = pd.DataFrame(rows)
    code = ev["y"].map({True: "yes", False: "no"})
    labels = pd.DataFrame({"event_id": ev["event_id"], "annotator_1": code.map(lk._yes_no),
                           "annotator_2": code.map(lk._yes_no), "sample": ev["sample"], "adjudicated": None})
    events = ev[["event_id", "keyword_pass", "score", "gate_action"]]
    info = {"held_out_events": 1000, "held_out_keyword_events": 200}
    return labels, events, info


def test_metrics_follow_the_readme():
    labels, events, info = _scored_case()
    r = lk.score_relevance(labels, events, info, draws=200)
    assert r["reliability"]["cohens_kappa"] == pytest.approx(1.0) and r["agreed_labels"] == 200
    rg = r["detectors"]["relevance_0.5_and_gate"]
    # keyword stratum = 120 events; positives: random 10 (8 rel) + keyword 60 (50 rel) -> 58 / 70
    assert rg["precision"] == pytest.approx(58 / 70) and rg["precision_ci_method"].startswith("Wilson")
    # recall from the random sample only: 14 relevant, detected 8 -> 8/14
    assert rg["recall_random_sample"] == pytest.approx(8 / 14)
    assert rg["recall_counts"] == {"detected": 8, "relevant_in_random_sample": 14}
    ra = r["detectors"]["relevance_0.5_alone"]
    # relevance alone: keyword stratum positives = score >= 0.5 -> random 10 (8 rel) + keyword 60 (50 rel); random
    # sample recall: 8 of 14 relevant (the 4 relevant non-keyword events are missed)
    assert ra["precision"] == pytest.approx(58 / 70) and ra["recall_random_sample"] == pytest.approx(8 / 14)
    assert set(r["detectors"]) >= {"gate_alone", "relevance_0.5_alone", "relevance_0.5_and_gate",
                                   "relevance_0.3_alone", "relevance_0.7_and_gate"}
    g = r["detectors"]["gate_alone"]
    # weights: K 200/120, U 800/80; positives K 120 (10 + 60 = 70 relevant), U 12 (2 relevant)
    wk, wu = 200 / 120, 800 / 80
    assert g["precision"] == pytest.approx((wk * 70 + wu * 2) / (wk * 120 + wu * 12))
    assert g["precision_ci_method"].startswith("stratified bootstrap")
    assert g["recall_random_sample"] == pytest.approx(12 / 14)
    cond = r["recall_within_keyword_matched_events_CONDITIONAL_on_keyword_filter"]["0.5"]
    assert cond["kept"] == 50 and cond["relevant_in_keyword_sample"] == 60
    assert r["prevalence_random_sample"]["relevant"] == 14 and r["prevalence_random_sample"]["n"] == 100


def test_recall_not_estimable_without_relevant_random_events():
    labels, events, info = _scored_case()
    rnd = labels["sample"] == "random"
    labels.loc[rnd, ["annotator_1", "annotator_2"]] = "0"
    r = lk.score_relevance(labels, events, info, draws=50)
    assert str(r["detectors"]["gate_alone"]["recall_random_sample"]).startswith("not estimable")
