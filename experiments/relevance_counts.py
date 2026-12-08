"""Relevance stage on the development set: how many events survive each step (OPEN_ITEMS B2, B19; 8 Dec 2026).

Counts: all events -> keyword prefilter -> zero-shot classifier (thresholds 0.5 main, 0.3 / 0.7 sensitivity) ->
signal gate PROCEED. The gate alone is shown next to it (it does not use relevance). Development set only; the
classifier runs on CPU, only on events that pass the keyword filter, in file order (reproducible batches).

The result also keeps, for every keyword-matched event, its event_id, keyword hits and classifier score, so that the
relevance-filtered gap ablation (experiments/gap_ablation.py --relevance-file) reads the scores from the promoted file
instead of running the model again.

Run:  python3 -m experiments.relevance_counts [--sample N] [--out-dir DIR]
"""
import argparse
import time

import pandas as pd

from agents import relevance
from agents.confidence import PROCEED, score_signal
from experiments import common

COLUMNS = ["event_id", "source_url", "severity", "num_mentions", "goldstein_scale", "avg_tone"]
THRESHOLDS = (relevance.THRESHOLD, *relevance.SENSITIVITY_THRESHOLDS)


def run(df, scorer=None):
    """Counts and per-event scores for a development frame. scorer replaces relevance.classifier_scores (tests)."""
    slugs = df["source_url"].map(relevance.slug_text)
    hits = slugs.map(relevance.keyword_hits)
    kw = hits.map(bool)
    t0 = time.time()
    scores = pd.Series(float("nan"), index=df.index)
    kw_slugs = slugs[kw].tolist()
    scores[kw] = (scorer or relevance.classifier_scores)(kw_slugs)
    seconds = time.time() - t0
    gate = [score_signal(m, g, t)["action"] for m, g, t in zip(df["num_mentions"], df["goldstein_scale"], df["avg_tone"])]
    proceed = pd.Series([a == PROCEED for a in gate], index=df.index)

    def n(mask):
        return int(mask.sum())
    by_threshold = {}
    for t in THRESHOLDS:
        rel = kw & (scores >= t)
        by_threshold[str(t)] = {
            "after_classifier": n(rel), "after_classifier_share": n(rel) / len(df),
            "after_gate": n(rel & proceed), "after_gate_share": n(rel & proceed) / len(df),
            "after_classifier_by_severity": df.loc[rel, "severity"].value_counts().to_dict(),
            "after_gate_by_severity": df.loc[rel & proceed, "severity"].value_counts().to_dict(),
        }
    counts = {
        "all": len(df),
        "after_keywords": n(kw), "after_keywords_share": n(kw) / len(df),
        "after_keywords_by_severity": df.loc[kw, "severity"].value_counts().to_dict(),
        "by_threshold": by_threshold,
        "gate_alone_proceed": n(proceed), "gate_alone_proceed_share": n(proceed) / len(df),
        "keyword_and_gate_proceed": n(kw & proceed),
    }
    keyword_events = pd.DataFrame({"event_id": df.loc[kw, "event_id"].astype(str),
                                   "keyword_hits": hits[kw].map(",".join), "score": scores[kw].round(6)})
    hit_counts = pd.Series([h for hs in hits[kw] for h in hs]).value_counts().to_dict() if kw.any() else {}
    return {"counts": counts, "keyword_hit_counts": hit_counts, "classifier_seconds": round(seconds, 1),
            "keyword_events": keyword_events.to_dict(orient="list")}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sample", type=int, default=None, help="seeded sample size (default: whole development set)")
    p.add_argument("--out-dir", default=None)
    p.add_argument("--name", default="relevance_counts")
    args = p.parse_args(argv)
    common.capture_git_state()   # git state at the START of the run
    import torch
    import transformers
    df = common.sample(common.load_dev(COLUMNS), args.sample)
    results = run(df)
    path = common.write_result(args.name, results, {
        "enforce_gate": True, "gate_role": "counted after the relevance stage (and alone for comparison)",
        "dataset_split": "development", "sample_size": args.sample,
        "relevance_model": relevance.MODEL_ID, "relevance_model_revision": relevance.MODEL_REVISION,
        "relevance_hypothesis": relevance.HYPOTHESIS, "relevance_score": "P(entailment) vs contradiction",
        "relevance_threshold_main": relevance.THRESHOLD, "relevance_thresholds_sensitivity":
            list(relevance.SENSITIVITY_THRESHOLDS),
        "relevance_keywords": list(relevance.KEYWORDS), "relevance_status": "ASSUMPTION (keywords, threshold)",
        "torch": torch.__version__, "transformers": transformers.__version__, "device": "cpu",
    }, out_dir=args.out_dir, compress=True)
    c = results["counts"]
    print(f"all {c['all']:,} | after keywords {c['after_keywords']:,} ({c['after_keywords_share']:.2%})")
    for t, v in c["by_threshold"].items():
        print(f"  threshold {t}: after classifier {v['after_classifier']:,} ({v['after_classifier_share']:.2%}) | "
              f"after gate {v['after_gate']:,} ({v['after_gate_share']:.3%})")
    print(f"gate alone PROCEED {c['gate_alone_proceed']:,}; classifier {results['classifier_seconds']} s")
    print(f"written: {path}")
    return results


if __name__ == "__main__":
    main()
