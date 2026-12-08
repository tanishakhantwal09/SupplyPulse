"""Detection accuracy against two human reviewers (BUILD_PLAN section 2, evaluation rules).

Input: experiments/labeling/label_sheet.csv, 100 HELD-OUT events (seed 42), with columns
annotator_1 (Tanisha) and annotator_2 (Mirza). Label codes:
    1 = real maritime / supply-chain disruption
    0 = not a disruption
    X = cannot be judged (dead link, no article): excluded and counted
Optional column 'adjudicated' (0/1) settles disagreements after discussion.

Steps:
  1. Label reliability: Cohen's kappa between the two reviewers (Cohen 1960) on rows both judged.
  2. Agreed labels: rows where both agree, plus adjudicated rows.
  3. Gate accuracy (pre-registered before any label is seen):
       PRIMARY   positive = gate action PROCEED (score >= 0.60)
       SECONDARY positive = MONITOR_AND_HOLD or PROCEED (score >= 0.35)
     precision, recall and F1 against the agreed labels.
  4. Severity check: crosstab of the rule-based severity against the agreed labels, and
     "severity is critical or high" scored as a baseline detector. The severity used is the ORIGINAL
     assign_severity label, read back from duration_hours exactly as make_dataset_v2.py does for the
     development file (Tanisha, 8 Dec 2026, B18). The held-out file itself is never changed.

The held-out set is loaded with purpose='final_evaluation'. This is evaluation only:
nothing here may be used to change the gate or the severity rules.

Run:  python3 -m experiments.labelling_kit [--allow-partial]                 (old 100-event label_sheet.csv)

RELEVANCE LABELS (8 Dec 2026, OPEN_ITEMS B2/B19/E6; replaces label_sheet.csv for E6). The method is fixed in
experiments/labeling/README.md, committed before any sample was drawn:
      python3 -m experiments.labelling_kit --make-samples       100 random + 100 keyword-matched held-out events,
                                                               one blind shuffled sheet per reviewer + sample key
      python3 -m experiments.labelling_kit --score-relevance    kappa, then precision / recall / F1 of three arms:
                                                               gate alone, relevance alone, relevance + gate
                                                               (needs both sheets filled)
"""
import argparse
import json
import math

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score, f1_score, precision_score, recall_score

from agents import confidence, relevance
from agents.enrichment_rules import DURATION_MAP
from agents.reference_data import ROOT
from experiments import common

LABEL_SHEET = ROOT / "experiments" / "labeling" / "label_sheet.csv"
VALID = {"0", "1"}
UNJUDGEABLE = "X"
# duration_hours is read only to recover the original severity label (Tanisha approved, 8 Dec 2026).
HELD_OUT_COLUMNS = ["event_id", "severity", "num_mentions", "goldstein_scale", "avg_tone", "duration_hours"]
SEVERITY_LABEL = "original (assign_severity, read back from duration_hours)"


class LabelsIncompleteError(RuntimeError):
    """Not every row has both reviewers' labels."""


def _clean(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip().upper()
    if s in ("1", "1.0"):
        return "1"
    if s in ("0", "0.0"):
        return "0"
    return s or None


def label_status(sheet):
    a1, a2 = sheet["annotator_1"].map(_clean), sheet["annotator_2"].map(_clean)
    return {"rows": int(len(sheet)), "annotator_1_filled": int(a1.notna().sum()),
            "annotator_2_filled": int(a2.notna().sum()),
            "both_filled": int((a1.notna() & a2.notna()).sum())}


def reliability(sheet):
    a1, a2 = sheet["annotator_1"].map(_clean), sheet["annotator_2"].map(_clean)
    both = a1.isin(VALID) & a2.isin(VALID)
    unjudgeable = int(((a1 == UNJUDGEABLE) | (a2 == UNJUDGEABLE)).sum())
    invalid = sorted((set(a1.dropna()) | set(a2.dropna())) - VALID - {UNJUDGEABLE})
    if invalid:
        raise ValueError(f"Unknown label codes: {invalid} (use 1, 0 or X)")
    x, y = a1[both].astype(int), a2[both].astype(int)
    kappa = float(cohen_kappa_score(x, y)) if len(x) and (x.nunique() > 1 or y.nunique() > 1) else None
    return {"rows_both_judged": int(both.sum()), "rows_unjudgeable": unjudgeable,
            "raw_agreement": float((x == y).mean()) if len(x) else None,
            "cohens_kappa": kappa, "disagreements": sheet.loc[both & (a1 != a2), "event_id"].astype(str).tolist()}


def agreed_labels(sheet):
    a1, a2 = sheet["annotator_1"].map(_clean), sheet["annotator_2"].map(_clean)
    label = pd.Series(pd.NA, index=sheet.index, dtype="object")
    agree = a1.isin(VALID) & (a1 == a2)
    label[agree] = a1[agree]
    if "adjudicated" in sheet.columns:
        adj = sheet["adjudicated"].map(_clean)
        use = adj.isin(VALID) & ~agree
        label[use] = adj[use]
    return sheet.assign(label=label)[["event_id", "label"]].dropna()


def _prf(y_true, y_pred):
    return {"precision": float(precision_score(y_true, y_pred, zero_division=0)),
            "recall": float(recall_score(y_true, y_pred, zero_division=0)),
            "f1": float(f1_score(y_true, y_pred, zero_division=0)),
            "positives_true": int(sum(y_true)), "positives_predicted": int(sum(y_pred)), "n": int(len(y_true))}


def with_original_severity(events):
    """events with `severity` replaced by the original assign_severity label, read back from duration_hours
    (one value per severity in DURATION_MAP, so it is exact). The stored fix_severity label is dropped."""
    inverse = {hours: sev for sev, hours in DURATION_MAP.items()}
    label = events["duration_hours"].map(inverse)
    if label.isna().any():
        raise ValueError(f"{int(label.isna().sum())} held-out rows have a duration_hours not in DURATION_MAP")
    return events.assign(severity=label)


def score(sheet, events):
    """events: held-out rows (event_id, severity, num_mentions, goldstein_scale, avg_tone)."""
    agreed = agreed_labels(sheet)
    merged = agreed.merge(events.assign(event_id=events["event_id"].astype(str)),
                          on="event_id", how="left", validate="one_to_one")
    if merged["severity"].isna().any():
        raise ValueError("Some labelled events are not in the held-out set")
    gates = merged.apply(lambda r: confidence.score_signal(r["num_mentions"], r["goldstein_scale"],
                                                           r["avg_tone"]), axis=1)
    action = pd.Series([g["action"] for g in gates], index=merged.index)
    y = merged["label"].astype(int).tolist()
    return {
        "n_agreed_labels": int(len(merged)),
        "gate_primary_PROCEED": _prf(y, (action == confidence.PROCEED).astype(int).tolist()),
        "gate_secondary_MONITOR_or_PROCEED": _prf(y, action.isin([confidence.PROCEED, confidence.MONITOR])
                                                   .astype(int).tolist()),
        "severity_baseline_critical_or_high": _prf(y, merged["severity"].isin(["critical", "high"])
                                                   .astype(int).tolist()),
        "severity_by_label": pd.crosstab(merged["severity"], merged["label"]).to_dict(orient="index"),
    }


# ── Relevance labels (8 Dec 2026): samples and scoring, as fixed in experiments/labeling/README.md ─────────────────
LABEL_DIR = ROOT / "experiments" / "labeling"
REVIEWERS = ("tanisha", "mirza")
SHEET_FILES = {r: LABEL_DIR / f"relevance_sheet_{r}.csv" for r in REVIEWERS}
KEY_FILE = LABEL_DIR / "relevance_sample_key.csv"
INFO_FILE = LABEL_DIR / "relevance_sample_info.json"
SAMPLE_SIZE = 100
SHEET_COLUMNS = ["event_id", "url", "port", "label", "basis"]
YES_NO = {"yes": "1", "no": "0"}
BASES = {"article", "url_only"}
BOOTSTRAP_DRAWS = 10_000
Z95 = 1.959963984540054


def already_labelled_ids(label_dir=LABEL_DIR, skip=()):
    """event_ids in every older label file in the folder (they are never sampled again)."""
    ids = set()
    for f in sorted(label_dir.glob("*.csv")):
        if f in skip:
            continue
        d = pd.read_csv(f, dtype=str)
        if "event_id" in d.columns:
            ids |= set(d["event_id"].dropna().str.strip())
    return ids


def make_samples(held, excluded, seed=common.SEED, n=SAMPLE_SIZE):
    """(sheet, key, info) from held-out rows (event_id, source_url, nearest_port_name). Pure function: no files."""
    held = held.assign(event_id=held["event_id"].astype(str))
    held = held.assign(keyword_pass=held["source_url"].map(lambda u: bool(relevance.keyword_hits(relevance.slug_text(u)))))
    pool = held[~held["event_id"].isin(excluded)]
    rand = pool.sample(n, random_state=seed)
    kw_pool = pool[pool["keyword_pass"] & ~pool["event_id"].isin(rand["event_id"])]
    kw = kw_pool.sample(n, random_state=seed)
    both = pd.concat([rand.assign(sample="random"), kw.assign(sample="keyword")])
    both = both.sample(frac=1, random_state=seed).reset_index(drop=True)          # blind order
    sheet = pd.DataFrame({"event_id": both["event_id"], "url": both["source_url"], "port": both["nearest_port_name"],
                          "label": "", "basis": ""})
    key = pd.DataFrame({"event_id": both["event_id"], "sample": both["sample"], "keyword_pass": both["keyword_pass"],
                        "adjudicated": ""})
    info = {"held_out_events": int(len(held)), "held_out_keyword_events": int(held["keyword_pass"].sum()),
            "excluded_already_labelled": int(held["event_id"].isin(excluded).sum()), "seed": seed,
            "random_sample": n, "keyword_sample": n, "random_sample_keyword_events": int(rand["keyword_pass"].sum()),
            "keywords": list(relevance.KEYWORDS)}
    return sheet, key, info


def write_samples(seed=common.SEED):
    """Draw the two samples from the held-out set (purpose='final_evaluation') and write the files. Refuses to
    overwrite existing sheets, so labels are never lost."""
    out = list(SHEET_FILES.values()) + [KEY_FILE, INFO_FILE]
    if any(f.exists() for f in out):
        raise FileExistsError("relevance sheets already exist; delete them by hand only if you really mean to redraw")
    held = common.load_held_out(["event_id", "source_url", "nearest_port_name"], purpose=common.FINAL_EVALUATION)
    sheet, key, info = make_samples(held, already_labelled_ids(), seed)
    git = common.capture_git_state()
    info.update(git_commit=git["commit"], git_dirty=git["dirty"], held_out_file=common.HELD_OUT_FILE.name)
    for f in SHEET_FILES.values():
        sheet.to_csv(f, index=False)
    key.to_csv(KEY_FILE, index=False)
    INFO_FILE.write_text(json.dumps(info, indent=2) + "\n")
    return info


def _yes_no(v):
    if v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() == "":
        return None
    s = str(v).strip().lower()
    if s not in YES_NO:
        raise ValueError(f"label must be yes or no, got {v!r}")
    return YES_NO[s]


def merged_relevance_labels(sheets, key):
    """One frame per event: annotator_1 (Tanisha), annotator_2 (Mirza), adjudicated, as '1'/'0' codes."""
    a, b = (sheets[r].assign(event_id=sheets[r]["event_id"].astype(str)) for r in REVIEWERS)
    for r, d in zip(REVIEWERS, (a, b)):
        bad = set(d["basis"].dropna().astype(str).str.strip().str.lower()) - BASES - {""}
        if bad:
            raise ValueError(f"{r}: basis must be article or url_only, got {sorted(bad)}")
    m = a[["event_id", "label"]].rename(columns={"label": "annotator_1"}).merge(
        b[["event_id", "label"]].rename(columns={"label": "annotator_2"}), on="event_id", validate="one_to_one")
    k = key.assign(event_id=key["event_id"].astype(str))
    m = m.merge(k[["event_id", "sample", "adjudicated"]], on="event_id", validate="one_to_one")
    for c in ("annotator_1", "annotator_2", "adjudicated"):
        m[c] = m[c].map(_yes_no)
    return m


def wilson(k, n):
    """95% Wilson score interval for k successes in n (Wilson 1927)."""
    if n == 0:
        return None
    p = k / n
    d = 1 + Z95 ** 2 / n
    c = (p + Z95 ** 2 / (2 * n)) / d
    h = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


def _strata(ev, n_k_pop, n_u_pop):
    """Keyword-stratum sample = keyword sample + random-sample keyword events; U-stratum = random-sample rest."""
    k = ev[(ev["sample"] == "keyword") | ((ev["sample"] == "random") & ev["keyword_pass"])]
    u = ev[(ev["sample"] == "random") & ~ev["keyword_pass"]]
    return k, u, (n_k_pop / len(k) if len(k) else 0.0), (n_u_pop / len(u) if len(u) else 0.0)


def _precision(ev, pred, n_k_pop, n_u_pop):
    k, u, wk, wu = _strata(ev, n_k_pop, n_u_pop)
    pp = wk * pred[k.index].sum() + wu * pred[u.index].sum()
    tp = wk * (pred[k.index] & k["y"]).sum() + wu * (pred[u.index] & u["y"]).sum()
    return (tp / pp) if pp else None


def _recall_random(ev, pred):
    r = ev[ev["sample"] == "random"]
    rel = r["y"]
    return (int((pred[r.index] & rel).sum()), int(rel.sum()))


def score_relevance(labels, events, info, seed=common.SEED, draws=BOOTSTRAP_DRAWS):
    """Metrics of experiments/labeling/README.md section 3. labels: merged_relevance_labels(); events: the 200
    held-out events with event_id, keyword_pass, score (classifier, None if no keyword), gate_action."""
    out = {"reliability": reliability(labels.rename(columns={})), "label_rows": int(len(labels))}
    agreed = agreed_labels(labels)
    ev = agreed.merge(labels[["event_id", "sample"]], on="event_id").merge(
        events.assign(event_id=events["event_id"].astype(str)), on="event_id", validate="one_to_one")
    ev = ev.assign(y=ev["label"].astype(int).astype(bool)).reset_index(drop=True)
    n_k_pop = info["held_out_keyword_events"]
    n_u_pop = info["held_out_events"] - n_k_pop
    proceed = ev["gate_action"] == confidence.PROCEED
    score = ev["score"].astype(float)
    detectors = {"gate_alone": proceed}
    for t in (relevance.THRESHOLD, *relevance.SENSITIVITY_THRESHOLDS):
        detectors[f"relevance_{t}_alone"] = ev["keyword_pass"] & (score >= t)
        detectors[f"relevance_{t}_and_gate"] = ev["keyword_pass"] & (score >= t) & proceed
    rng = np.random.default_rng(seed)
    groups = {s: ev.index[ev["sample"] == s].to_numpy() for s in ("random", "keyword")}
    boot_idx = [np.concatenate([rng.choice(g, len(g), replace=True) for g in groups.values() if len(g)])
                for _ in range(draws)]
    res = {}
    for name, pred in detectors.items():
        pred = pred.fillna(False).astype(bool)
        prec = _precision(ev, pred, n_k_pop, n_u_pop)
        k, u, _, _ = _strata(ev, n_k_pop, n_u_pop)
        only_k = int(pred[u.index].sum()) == 0
        tp_r, rel_r = _recall_random(ev, pred)
        rec = tp_r / rel_r if rel_r else None
        f1 = (2 * prec * rec / (prec + rec)) if prec is not None and rec is not None and prec + rec > 0 else \
            (0.0 if prec is not None and rec is not None else None)
        bp, bf = [], []
        for idx in boot_idx:
            b = ev.loc[idx].reset_index(drop=True)
            bpred = pred.loc[idx].reset_index(drop=True)
            p_ = _precision(b, bpred, n_k_pop, n_u_pop)
            t_, r_ = _recall_random(b, bpred)
            rr = t_ / r_ if r_ else None
            if p_ is not None:
                bp.append(p_)
            if p_ and rr:
                bf.append(2 * p_ * rr / (p_ + rr))
        pp_k, tp_k = int(pred[k.index].sum()), int((pred[k.index] & k["y"]).sum())
        res[name] = {
            "precision": prec,
            "precision_ci95": (wilson(tp_k, pp_k) if only_k else
                               (list(np.percentile(bp, [2.5, 97.5])) if bp else None)),
            "precision_ci_method": "Wilson (positives only in the keyword stratum)" if only_k else
                                   "stratified bootstrap, 10,000 draws, seed 42, percentile",
            "recall_random_sample": rec if rel_r else "not estimable (0 relevant events in the random sample)",
            "recall_ci95": wilson(tp_r, rel_r), "recall_counts": {"detected": tp_r, "relevant_in_random_sample": rel_r},
            "f1": f1, "f1_ci95": list(np.percentile(bf, [2.5, 97.5])) if bf else None,
        }
    kw_rel = ev[(ev["sample"] == "keyword") & ev["y"]]
    cond = {}
    for t in (relevance.THRESHOLD, *relevance.SENSITIVITY_THRESHOLDS):
        kept = int((kw_rel["score"].astype(float) >= t).sum())
        cond[str(t)] = {"kept": kept, "relevant_in_keyword_sample": int(len(kw_rel)),
                        "share": kept / len(kw_rel) if len(kw_rel) else None, "ci95": wilson(kept, len(kw_rel))}
    r = ev[ev["sample"] == "random"]
    out.update({
        "agreed_labels": int(len(ev)),
        "detectors": res,
        "recall_within_keyword_matched_events_CONDITIONAL_on_keyword_filter": cond,
        "prevalence_random_sample": {"relevant": int(r["y"].sum()), "n": int(len(r)),
                                     "share": float(r["y"].mean()) if len(r) else None,
                                     "ci95": wilson(int(r["y"].sum()), int(len(r)))},
        "strata": {"held_out_keyword_events": n_k_pop, "held_out_other_events": n_u_pop},
    })
    return out


def run(sheet, events, allow_partial=False):
    status = label_status(sheet)
    if status["both_filled"] < status["rows"] and not allow_partial:
        raise LabelsIncompleteError(f"Labels incomplete: {status}. Fill both columns, or pass allow_partial.")
    return {"label_status": status, "reliability": reliability(sheet), "detection": score(sheet, events)}


def score_relevance_files(allow_partial=False, out_dir=None):
    """--score-relevance: read the two sheets and the key, load the 200 held-out events (final evaluation only),
    run the relevance stage and the gate on them, and write the metrics."""
    sheets = {r: pd.read_csv(f, dtype=str, keep_default_na=False) for r, f in SHEET_FILES.items()}
    key = pd.read_csv(KEY_FILE, dtype={"event_id": str, "adjudicated": str}, keep_default_na=False)
    key["keyword_pass"] = key["keyword_pass"].astype(str).str.lower() == "true"
    labels = merged_relevance_labels(sheets, key)
    filled = int((labels["annotator_1"].notna() & labels["annotator_2"].notna()).sum())
    print(f"Relevance labels: {filled} of {len(labels)} rows have both reviewers' labels")
    if filled < len(labels) and not allow_partial:
        print("Labels are not complete; nothing scored. (No held-out data was loaded.)")
        return None
    info = json.loads(INFO_FILE.read_text())
    held = common.load_held_out(["event_id", "source_url", "num_mentions", "goldstein_scale", "avg_tone"],
                                purpose=common.FINAL_EVALUATION)
    held = held[held["event_id"].astype(str).isin(labels["event_id"])].assign(event_id=lambda d: d["event_id"].astype(str))
    slugs = held["source_url"].map(relevance.slug_text)
    kw = slugs.map(lambda s: bool(relevance.keyword_hits(s)))
    scores = pd.Series(float("nan"), index=held.index)
    scores[kw] = relevance.classifier_scores(slugs[kw].tolist())
    gate = [confidence.score_signal(m, g, t)["action"]
            for m, g, t in zip(held["num_mentions"], held["goldstein_scale"], held["avg_tone"])]
    events = pd.DataFrame({"event_id": held["event_id"], "keyword_pass": kw, "score": scores, "gate_action": gate})
    labels = labels.merge(key[["event_id", "keyword_pass"]], on="event_id")
    results = score_relevance(labels.drop(columns=["keyword_pass"]), events, info)
    path = common.write_result("relevance_labels", results, {
        "enforce_gate": True, "gate_role": "the gate (alone and after the relevance stage) is the detector scored",
        "dataset_split": "held_out_final_evaluation", "method": "experiments/labeling/README.md section 3",
        "relevance_model_revision": relevance.MODEL_REVISION, "relevance_threshold_main": relevance.THRESHOLD,
        "sample_info": info,
    }, out_dir=out_dir)
    print(f"written: {path}")
    return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--out-dir", default=None)
    p.add_argument("--make-samples", action="store_true", help="draw the relevance samples (held-out, seed 42)")
    p.add_argument("--score-relevance", action="store_true", help="score the filled relevance sheets")
    args = p.parse_args(argv)
    if args.make_samples:
        common.capture_git_state()
        info = write_samples()
        print(json.dumps(info, indent=1))
        return info
    if args.score_relevance:
        common.capture_git_state()
        return score_relevance_files(args.allow_partial, args.out_dir)
    common.capture_git_state()   # git state at the START of the run
    sheet = pd.read_csv(LABEL_SHEET, dtype={"event_id": str})
    status = label_status(sheet)
    print("Label status:", status)
    if status["both_filled"] < status["rows"] and not args.allow_partial:
        print("Labels are not complete; nothing scored. (No held-out data was loaded.)")
        return None
    events = common.load_held_out(HELD_OUT_COLUMNS, purpose=common.FINAL_EVALUATION)
    events = with_original_severity(events[events["event_id"].astype(str).isin(sheet["event_id"])])
    results = run(sheet, events, allow_partial=args.allow_partial)
    path = common.write_result("labelling_kit", results, {
        "enforce_gate": True, "gate_role": "the gate is the detector being scored",
        "dataset_split": "held_out_final_evaluation", "label_sheet": str(LABEL_SHEET.relative_to(ROOT)),
        "positive_rule_primary": "PROCEED", "positive_rule_secondary": "MONITOR_AND_HOLD or PROCEED",
        "severity_label": SEVERITY_LABEL,
    }, out_dir=args.out_dir)
    print(f"written: {path}")
    return results


if __name__ == "__main__":
    main()
