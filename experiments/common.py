"""Shared code for the Stage 2-3 experiments.

Rules enforced here (BUILD_PLAN sections 2 and 6):
- The development set is the default. The held-out set (186,810 events) can only be
  loaded with purpose="final_evaluation"; it is never used for tuning or choosing.
- Every result file records its configuration: git commit, seed, dataset split,
  the gate setting (which must be given explicitly), model and key constants.
"""
import gzip
import hashlib
import json
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from agents import carbon, confidence, llm_utils
from agents import route_optimization_agent as route
from agents import reference_data
from agents.reference_data import DATA_DIR, ROOT

SEED = 42  # Fixed seed for every sample (BUILD_PLAN 6, item 7). Same seed as the 70/30 split.
HELD_OUT_FILE = DATA_DIR / "validation_set_REAL_ONLY.parquet"
# Development file: agents/reference_data.DEV_FILE (training_set_v2_original.parquet since 8 Dec 2026, B18;
# SUPPLYPULSE_DEV_FILE may name another DEVELOPMENT file). Every result records which file was used (dev_file,
# dev_file_sha256). It can never name the held-out file (load_dev checks).
DEV_FILE = reference_data.DEV_FILE
RESULTS_DIR = ROOT / "experiments" / "results"   # tracked: only experiments/promote_results.py writes here
RUNS_DIR = ROOT / "experiments" / "runs"         # git-ignored: every run writes here, so a run never
                                                 # changes a tracked file (that made git_dirty true before)
FINAL_EVALUATION = "final_evaluation"


class HeldOutAccessError(PermissionError):
    """The held-out set was requested without purpose='final_evaluation'."""


class GateSettingError(ValueError):
    """An experiment did not state the gate setting explicitly."""


def _check_dev_file(path):
    path = Path(path)
    if path.resolve() == HELD_OUT_FILE.resolve() or "validation" in path.name.lower():
        raise HeldOutAccessError(f"{path.name} looks like the held-out file; it cannot be used as the development set")
    return reference_data.dev_file(path)   # clear error if the file is missing


def load_dev(columns=None):
    return pd.read_parquet(_check_dev_file(DEV_FILE), columns=columns)


_DEV_SHA = {}


def dev_file_info():
    """{dev_file, dev_file_sha256} of the development file in use (hash computed once per file)."""
    path = _check_dev_file(DEV_FILE)
    if path not in _DEV_SHA:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _DEV_SHA[path] = h.hexdigest()
    return {"dev_file": path.name, "dev_file_sha256": _DEV_SHA[path]}


def load_held_out(columns=None, *, purpose=None):
    if purpose != FINAL_EVALUATION:
        raise HeldOutAccessError(
            "The held-out set is only for the final evaluation. "
            f"Call load_held_out(..., purpose='{FINAL_EVALUATION}') and say so in the result file.")
    return pd.read_parquet(HELD_OUT_FILE, columns=columns)


def sample(df, n, seed=SEED):
    """Seeded random sample of n rows (all rows if n is None or >= len(df))."""
    if n is None or n >= len(df):
        return df
    return df.sample(n=n, random_state=seed)


def require_gate_setting(enforce_gate):
    if not isinstance(enforce_gate, bool):  # 1 == True in Python, so check the type
        raise GateSettingError("Every experiment must set enforce_gate=True or False explicitly.")
    return enforce_gate


def apply_gate(df, enforce_gate):
    """Gate scores for every row; if enforce_gate, keep only rows the gate says PROCEED to."""
    require_gate_setting(enforce_gate)
    scores = df.apply(lambda r: confidence.score_signal(r["num_mentions"], r["goldstein_scale"], r["avg_tone"]),
                      axis=1)
    out = df.assign(gate_score=[g["score"] for g in scores], gate_action=[g["action"] for g in scores])
    if enforce_gate:
        out = out[out["gate_action"] == confidence.PROCEED]
    return out


def split_by_timing(results):
    """Response times grouped by run condition. Every response-time experiment must report
    cold and warm runs separately (BUILD_PLAN 5): a cold run fetches PortWatch live and/or
    creates the Groq client, which a warm run does not.

    results: run-result dicts from run_supplypulse(). Returns {condition: summary}.
    """
    groups = {}
    for r in results:
        tc = r.get("timing_condition") or {}
        key = f"portwatch={tc.get('portwatch', 'unknown')}, llm_client={tc.get('llm_client', 'unknown')}"
        groups.setdefault(key, []).append(float(r["total_response_time_seconds"]))
    out = {}
    for key, times in sorted(groups.items()):
        times = sorted(times)
        n = len(times)
        mid = n // 2
        median = times[mid] if n % 2 else (times[mid - 1] + times[mid]) / 2
        out[key] = {"runs": n, "mean_seconds": sum(times) / n, "median_seconds": median,
                    "min_seconds": times[0], "max_seconds": times[-1]}
    return out


def _git(*args):
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return None


_GIT_STATE = {}


def capture_git_state():
    """Record the commit and whether the working tree is clean, once, at the START of a run.

    git_dirty counts modified tracked files AND untracked files that are not git-ignored, so a new,
    uncommitted script also marks a run as dirty. Runs write only to the ignored RUNS_DIR, so a run
    (or another run in parallel) cannot make itself dirty.
    """
    if not _GIT_STATE:
        status = _git("status", "--porcelain")
        _GIT_STATE.update(commit=_git("rev-parse", "HEAD"),
                          dirty=None if status is None else bool(status),
                          dirty_files=(status or "").splitlines()[:20])
    return dict(_GIT_STATE)


def run_metadata(config):
    """Configuration block saved in every result file."""
    require_gate_setting(config.get("enforce_gate"))
    if config.get("dataset_split") not in ("development", "held_out_final_evaluation", "none"):
        raise ValueError("config['dataset_split'] must be 'development', 'held_out_final_evaluation' or 'none'")
    git = capture_git_state()
    dev = dev_file_info() if config.get("dataset_split") == "development" and Path(DEV_FILE).exists() else {}
    return {
        **config,
        **dev,
        "seed": config.get("seed", SEED),
        "git_commit": git["commit"],
        "git_dirty": git["dirty"],
        "git_dirty_files": git["dirty_files"],
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "llm_model": llm_utils.MODEL_NAME,
        "llm_enabled": not llm_utils.no_llm(),
        "constants": {
            "bpr_alpha": route.BPR_ALPHA, "bpr_beta": route.BPR_BETA,
            "gate_weights": confidence.WEIGHTS,
            "gate_thresholds": [confidence.REJECT_BELOW, confidence.PROCEED_FROM],
            "eua_price_eur": carbon.EUA_PRICE_EUR,
            "co2_kg_per_nm": carbon.CO2_KG_PER_NM,
            "sailing_speed_nm_per_day": route.SAILING_SPEED_NM_PER_DAY,
        },
    }


def write_result(name, results, config, out_dir=None, compress=False):
    """Write <out_dir>/<name>.json (or .json.gz) with results and full configuration.

    Default out_dir is the git-ignored RUNS_DIR; experiments/promote_results.py copies clean
    results into the tracked RESULTS_DIR.
    """
    out_dir = Path(out_dir) if out_dir else RUNS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"experiment": name, "config": run_metadata(config), "results": results}
    if compress:
        path = out_dir / f"{name}.json.gz"
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(payload, f, default=str)
    else:
        path = out_dir / f"{name}.json"
        with open(path, "w") as f:
            json.dump(payload, f, indent=2, default=str)
    return path


def read_result_file(path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)
