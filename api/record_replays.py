"""Record the cached replays (Stage 4d): three REAL runs saved to data/replays/ for offline demos.

Each scenario is built by agents/simulation.py (dataset rules) and run once through the real pipeline with the
Groq LLM and static utilisation; the stream messages, the full result, the date, the git commit and the token use
are saved. Replaying (POST /replays/{name}) needs no internet, Groq or PortWatch.
About 13K Groq tokens in all (three runs of about 4.4K).

Run:  python3 -m api.record_replays [NAME ...]     (no NAME: all three)
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

from agents import simulation
from agents.reference_data import ROOT
from agents.strict_json import to_strict_json

REPLAY_DIR = ROOT / "data" / "replays"
SCENARIOS = {  # name: (port_id, severity, closure share, label)
    "shanghai_critical": ("P001", "critical", 1.0, "Port of Shanghai, critical, full closure"),
    "suez_critical": ("P045", "critical", 1.0, "Suez Canal, critical, full closure"),
    "rotterdam_high": ("P021", "high", 1.0, "Port of Rotterdam, high, full closure"),
}


def main(names=None):
    names = names or list(SCENARIOS)
    unknown = set(names) - set(SCENARIOS)
    if unknown:
        raise SystemExit(f"unknown replay(s): {sorted(unknown)}; choose from {sorted(SCENARIOS)}")
    os.environ.pop("SUPPLYPULSE_NO_LLM", None)        # a replay must be a REAL run with LLM text
    os.environ["SUPPLYPULSE_STATIC_UTIL"] = "1"       # reproducible utilisation
    os.environ["SUPPLYPULSE_NO_SAVE"] = "1"
    os.environ["SUPPLYPULSE_QUIET"] = "1"
    from agents.langgraph_orchestrator import run_supplypulse
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip())
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    for name in names:
        port_id, severity, share, label = SCENARIOS[name]
        event = simulation.build_event(port_id, severity, share)
        messages = []
        result = run_supplypulse(event, progress=messages.append)
        if not result.get("llm_enabled"):
            raise SystemExit("LLM was disabled: a replay must record a real run")
        record = {"name": name, "label": label, "recorded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "git_commit": commit, "git_dirty": dirty, "status": "gated" if result.get("status") == "gated" else "completed",
                  "event": event, "messages": messages, "result": result, "llm_usage": result.get("llm_usage")}
        with open(REPLAY_DIR / f"{name}.json", "w", encoding="utf-8") as f:
            json.dump(to_strict_json(record), f, indent=1, allow_nan=False)
        u = result["llm_usage"]
        print(f"{name}: {result['status']}, {u['input_tokens']} in / {u['output_tokens']} out tokens, "
              f"{result['total_response_time_seconds']} s")


if __name__ == "__main__":
    main(sys.argv[1:])
