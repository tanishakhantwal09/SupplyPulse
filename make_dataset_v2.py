"""Versioned development file with ONE severity label (Phase 1b, docs/OPEN_ITEMS.md B18).

Why: fix_severity.py replaced the `severity` label after enrichment, but duration_hours, freight_impact_pct,
vessels_affected and every decision_* column still follow the ORIGINAL label (docs/DATA_PIPELINE.md 6.1). This script
writes a NEW file in which all of them follow one chosen label. The existing Parquet files are only read, never
changed, and the held-out file is never read.

Labels (both are hand-set rules with no source: ASSUMPTION):
  original : enrich_gdelt.assign_severity, the label every derived field was built from. It is read back exactly from
             duration_hours (one value per severity: 144 / 72 / 36 / 12 h), so no rounding of the saved inputs
             can change it.
  stored   : the fix_severity.py label now stored in the `severity` column.

For the chosen label, the derived fields are recomputed with agents/enrichment_rules.py:
  duration_hours      DURATION_MAP[severity]
  freight_impact_pct  estimate_freight_impact(severity, num_mentions)
  vessels_affected    estimate_vessels(port, severity)
  decision_*          decision_fields(port, severity, affected_routes, freight_impact_pct)
  decision_confidence the retired fixed table by severity (docs/RETIRED.md), kept only so the column stays consistent
decision_estimated_cost_usd (unseeded random, retired) is dropped (Tanisha, 8 Dec 2026). A column `severity_rule` says
which rule the label comes from. All other columns are copied unchanged.

Checks (the script stops if one fails): same rows in the same order; unchanged columns identical; with the original
label every recomputed field equals the stored one (this proves the shared rules are the dataset's rules).

Run:  python3 make_dataset_v2.py --label original|stored [--out PATH]
      (default out: dataset/final/training_set_v2_<label>.parquet, plus <out>.manifest.json)
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from agents.enrichment_rules import DURATION_MAP, decision_fields, estimate_freight_impact, estimate_vessels
from agents.reference_data import DATA_DIR, ports

SOURCE_FILE = DATA_DIR / "training_set.parquet"   # development set only (never the held-out file)
LABEL_RULES = {"original": "assign_severity (agents/enrichment_rules.py)", "stored": "fix_severity.py"}
DERIVED = ["duration_hours", "freight_impact_pct", "vessels_affected", "decision_reroute", "decision_alternate_port",
           "decision_alternate_route", "decision_transit_days_added", "decision_inventory_realloc",
           "decision_financial_alert", "decision_delay_recommended", "decision_confidence"]
DROPPED = ["decision_estimated_cost_usd"]
# RETIRED (docs/RETIRED.md): confidence fixed by severity in enrich_gdelt.py, not calculated. Kept only for consistency.
RETIRED_CONFIDENCE = {'critical': 0.91, 'high': 0.82, 'medium': 0.71, 'low': 0.58}
SEVERITIES = ("critical", "high", "medium", "low")


class CheckFailed(RuntimeError):
    pass


def original_label(df):
    """The original (assign_severity) label, read back from duration_hours."""
    inverse = {hours: sev for sev, hours in DURATION_MAP.items()}
    lab = df["duration_hours"].map(inverse)
    if lab.isna().any():
        raise CheckFailed(f"{int(lab.isna().sum())} rows have a duration_hours that is not in DURATION_MAP")
    return lab


def _same(a, b):
    """Element-wise equality that treats two missing values as equal."""
    return (a == b) | (a.isna() & b.isna())


def build(df, label):
    """(v2 frame, check summary) for one label. df is the development frame (not changed)."""
    if label not in LABEL_RULES:
        raise ValueError(f"label must be one of {sorted(LABEL_RULES)}")
    orig = original_label(df)
    sev = orig if label == "original" else df["severity"]
    if not sev.isin(SEVERITIES).all():
        raise CheckFailed("unknown severity value")
    by_id = {p["port_id"]: p for p in ports()}
    rows = []
    for s, pid, mentions, routes_json in zip(sev, df["nearest_port_id"], df["num_mentions"], df["affected_routes"]):
        port = by_id[pid]
        freight = estimate_freight_impact(s, mentions)
        rows.append({"duration_hours": DURATION_MAP[s], "freight_impact_pct": freight,
                     "vessels_affected": estimate_vessels(port, s),
                     **decision_fields(port, s, json.loads(routes_json), freight),
                     "decision_confidence": RETIRED_CONFIDENCE[s]})
    derived = pd.DataFrame(rows, index=df.index)
    out = df.drop(columns=DROPPED).copy()
    out["severity"] = sev.values
    for c in DERIVED:
        out[c] = derived[c].astype(df[c].dtype) if derived[c].notna().all() else derived[c]
    out["severity_rule"] = LABEL_RULES[label]

    # checks
    if len(out) != len(df) or not out["event_id"].equals(df["event_id"]):
        raise CheckFailed("rows or their order changed")
    untouched = [c for c in df.columns if c not in DERIVED + DROPPED + ["severity"]]
    for c in untouched:
        if not _same(out[c], df[c]).all():
            raise CheckFailed(f"column {c} changed")
    # The original label must reproduce every stored derived value (decision_confidence is checked too).
    if label == "original":
        bad = {c: int((~_same(out[c], df[c])).sum()) for c in DERIVED}
        if any(bad.values()):
            raise CheckFailed(f"the shared rules do not reproduce the stored fields: {bad}")
    else:
        build(df, "original")   # runs the same reproduction check; raises CheckFailed if the rules differ
    changed = {c: int((~_same(out[c], df[c])).sum()) for c in DERIVED + ["severity"]}
    summary = {
        "label": label, "severity_rule": LABEL_RULES[label], "rows": len(out),
        "severity_counts": {s: int((out["severity"] == s).sum()) for s in SEVERITIES},
        "rows_changed_vs_source": changed,
        "rows_where_original_and_stored_labels_differ": int((orig != df["severity"]).sum()),
        "dropped_columns": DROPPED,
        "original_label_reproduces_stored_fields": True,
    }
    return out, summary


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", choices=sorted(LABEL_RULES), required=True)
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    out_path = Path(args.out) if args.out else DATA_DIR / f"training_set_v2_{args.label}.parquet"
    if out_path.resolve() == SOURCE_FILE.resolve() or "validation" in out_path.name:
        raise SystemExit("refusing to overwrite the source file or write a held-out-like file name")
    df = pd.read_parquet(SOURCE_FILE)
    v2, summary = build(df, args.label)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    v2.to_parquet(out_path, index=False)
    import subprocess
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() or None
    manifest = {**summary, "source_file": SOURCE_FILE.name, "source_sha256": sha256(SOURCE_FILE),
                "output_file": out_path.name, "output_sha256": sha256(out_path),
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_commit": commit}
    man_path = out_path.with_name(out_path.name + ".manifest.json")
    man_path.write_text(json.dumps(manifest, indent=2))
    print(json.dumps({k: manifest[k] for k in ("label", "rows", "severity_counts", "rows_changed_vs_source")}, indent=1))
    print(f"written: {out_path}\n         {man_path}")


if __name__ == "__main__":
    main()
