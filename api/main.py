"""SupplyPulse API (Stage 4, FastAPI).

Endpoints
  POST /simulate          {port_id, severity, closure_share}: a user-simulated event (manual scenario, dataset rules)
  POST /runs              {event_id}: a DEVELOPMENT-set event (the held-out set is never served)
  WS   /runs/{id}/stream  one message per step (gate, each agent as it finishes), then a final message
  GET  /runs/{id}         the run: status, event, plan and attribution record when finished
  GET  /runs              recent runs
  GET  /results           the result files in experiments/results/ (config, LEGACY flag)
  GET  /results/{name}    one result file (per-case rows left out unless ?cases=true)
  GET  /reference         ports, routes and the drawn sea-lane paths of the bypass routes
  GET  /live              the strongest live GDELT supply-chain event of the last 2 hours (800 nm port rule), or none
  POST /live              the same, then run it (live event: the signal gate is ENFORCED)
  GET  /replays           saved real runs (data/replays/), replayable without internet, Groq or PortWatch
  POST /replays/{name}    replay one: same stream and run record, labelled as a replay with its recording date
  GET  /health

Rules (BUILD_PLAN 4a): every number comes from the pipeline or a result file; a failed run is reported as failed,
never with an invented result. Runs execute one at a time (agents/llm_utils keeps global token counters), in a
background thread; the stream sends what has happened so far, so a late or reconnecting client misses nothing.
CORS is open only to the dashboard's local origins.
"""
import asyncio
import gzip
import json
import os
import time
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from agents import sea_paths, simulation
from agents.reference_data import ROOT, port_by_id, ports, routes
from agents.strict_json import to_strict_json

RESULTS_DIR = ROOT / "experiments" / "results"
REPLAY_DIR = ROOT / "data" / "replays"
REPLAY_MAX_STEP_SECONDS = 5.0   # a replayed step waits its recorded time, capped (display only)
REPLAY_ONLY_ENV = "SUPPLYPULSE_REPLAY_ONLY"   # demo.sh --replay: live runs are switched off
# Result files written by the old code (docs/RETIRED.md): listed, but flagged and never shown as results.
LEGACY_RESULTS = {"brintrup_baseline.json", "formal_evaluation.json", "live_proof.json", "paper_comparison.json",
                  "parametric_evaluation.json"}
# Results kept only as the record of the state before calibration (docs/EXPERIMENTS.md): never shown as current.
HISTORICAL_PREFIX = "before_calibration/"
# The dashboard's local origins only (Vite dev server 5173, Vite preview 4173).
CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173", "http://127.0.0.1:4173"]
FINAL_STATUSES = {"completed", "gated", "failed"}
STREAM_POLL_SECONDS = 0.1   # how often the stream looks for new messages (display only)
MAX_RUNS_KEPT = 200         # in memory until PostgreSQL (BUILD_PLAN 2): oldest runs are dropped after this

app = FastAPI(title="SupplyPulse API", version="0.4.0")
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["GET", "POST"], allow_headers=["*"])

RUNS = {}
RUNS_LOCK = threading.Lock()
EXECUTOR = ThreadPoolExecutor(max_workers=1)   # one pipeline run at a time


def strict(obj, status_code=200):
    return JSONResponse(to_strict_json(obj), status_code=status_code)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── Runs ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _pipeline(event, progress):
    from agents.langgraph_orchestrator import run_supplypulse   # imported late: heavy, and tests patch it
    return run_supplypulse(event, progress=progress)


def _new_run(kind, event, **extra):
    run_id = uuid.uuid4().hex[:12]
    run = {"id": run_id, "kind": kind, "status": "queued", "created_utc": _now(), "finished_utc": None,
           "event": event, "gate_applicable": event.get("data_source") != simulation.USER_SIMULATION,
           "messages": [], "result": None, "error": None, **extra}
    with RUNS_LOCK:
        RUNS[run_id] = run
        while len(RUNS) > MAX_RUNS_KEPT:
            RUNS.pop(next(iter(RUNS)))
    return run


def _execute(run):
    run["status"] = "running"
    try:
        result = _pipeline(run["event"], run["messages"].append)
        run["result"] = result
        run["status"] = "gated" if result.get("status") == "gated" else "completed"
    except Exception as e:  # noqa: BLE001 - reported as a failed run, never hidden
        run["status"] = "failed"
        run["error"] = f"{type(e).__name__}: {e}"
        run["traceback"] = traceback.format_exc(limit=5)
    run["finished_utc"] = _now()
    run["messages"].append({"type": "final", "status": run["status"], "run_id": run["id"], "error": run["error"]})


def _start(run):
    EXECUTOR.submit(_execute, run)
    return strict({"run_id": run["id"], "status": run["status"], "stream": f"/runs/{run['id']}/stream",
                   "run": f"/runs/{run['id']}", "event": run["event"], "gate_applicable": run["gate_applicable"]},
                  status_code=202)


class SimulateRequest(BaseModel):
    port_id: str = Field(..., examples=["P001"])
    severity: str = Field(..., examples=["critical"])
    closure_share: float = Field(1.0, description="share of the port's traffic diverted, in (0, 1]")


class DatasetRunRequest(BaseModel):
    event_id: str


def _replay_only():
    return os.environ.get(REPLAY_ONLY_ENV, "") == "1"


def _require_live():
    if _replay_only():
        raise HTTPException(status_code=503, detail="replay-only mode: live runs are off; use GET /replays")


@app.post("/simulate")
def simulate(req: SimulateRequest):
    _require_live()
    try:
        event = simulation.build_event(req.port_id, req.severity, req.closure_share)
    except simulation.SimulationError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return _start(_new_run("simulation", event))


def load_dev_event(event_id):
    """One DEVELOPMENT-set event by id, or None. The held-out set is never read here (BUILD_PLAN 2)."""
    import pandas as pd

    from experiments.common import load_dev
    df = load_dev()   # FileNotFoundError (with how to build the file) if it is missing
    rows = df[df["event_id"].astype(str) == str(event_id)]
    return None if rows.empty else to_strict_json(rows.iloc[0].to_dict())


@app.post("/runs")
def run_dataset_event(req: DatasetRunRequest):
    _require_live()
    try:
        event = load_dev_event(req.event_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from None
    if event is None:
        raise HTTPException(status_code=404, detail=f"event {req.event_id!r} is not in the development set")
    return _start(_new_run("dataset", event))


def _public(run, full=True):
    keys = ("id", "kind", "status", "created_utc", "finished_utc", "gate_applicable", "error", "replay")
    out = {k: run.get(k) for k in keys}
    out["port"] = run["event"].get("nearest_port_name")
    out["severity"] = run["event"].get("severity")
    if full:
        out.update(event=run["event"], messages=list(run["messages"]), result=run["result"])
    return out


@app.get("/runs")
def list_runs():
    with RUNS_LOCK:
        runs = list(RUNS.values())
    return strict({"runs": [_public(r, full=False) for r in reversed(runs)]})


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    run = RUNS.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"unknown run {run_id!r}")
    return strict(_public(run))


@app.websocket("/runs/{run_id}/stream")
async def stream_run(ws: WebSocket, run_id: str):
    await ws.accept()
    run = RUNS.get(run_id)
    if run is None:
        await ws.send_json({"type": "error", "error": f"unknown run {run_id!r}"})
        await ws.close(code=4404)
        return
    sent = 0
    try:
        while True:
            messages = run["messages"]
            while sent < len(messages):
                await ws.send_text(json.dumps(to_strict_json(messages[sent]), allow_nan=False))
                sent += 1
            if run["status"] in FINAL_STATUSES and sent >= len(run["messages"]):
                break
            await asyncio.sleep(STREAM_POLL_SECONDS)
        await ws.close()
    except WebSocketDisconnect:
        return


# ── Results and reference data ───────────────────────────────────────────────────────────────────────────────
def _result_files():
    files = sorted(p for p in RESULTS_DIR.rglob("*") if p.name.endswith((".json", ".json.gz")))
    return {str(p.relative_to(RESULTS_DIR)): p for p in files}


def _read_result(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)


@app.get("/results")
def list_results():
    out = []
    for name, path in _result_files().items():
        try:
            data = _read_result(path)
            cfg = {**(data.get("config") or {}), "_experiment": data.get("experiment")}
        except (OSError, ValueError, AttributeError):
            cfg = {}
        status = ("legacy" if name in LEGACY_RESULTS else
                  "historical (before calibration)" if name.startswith(HISTORICAL_PREFIX) else "current")
        out.append({"name": name, "legacy": name in LEGACY_RESULTS, "status": status, "experiment": cfg.get("_experiment"),
                    "created_utc": cfg.get("created_utc"), "git_commit": cfg.get("git_commit"),
                    "git_dirty": cfg.get("git_dirty"), "dataset_split": cfg.get("dataset_split"),
                    "enforce_gate": cfg.get("enforce_gate")})
    return strict({"label": "development-set results", "results_dir": "experiments/results", "files": out})


@app.get("/results/{name:path}")
def get_result(name: str, cases: bool = False):
    path = _result_files().get(name)
    if path is None:
        raise HTTPException(status_code=404, detail=f"no result file {name!r}")
    data = _read_result(path)
    if not cases and isinstance(data.get("results"), dict):
        data["results"] = {k: v for k, v in data["results"].items() if k != "cases"}
    return strict({"name": name, "legacy": name in LEGACY_RESULTS, **data})


@app.get("/reference")
def reference():
    keep = ("port_id", "name", "country", "lat", "lon", "port_type", "strategic_importance", "vessel_capacity",
            "current_utilization", "alternate_ports")
    return strict({
        "ports": [{k: p.get(k) for k in keep} for p in ports()],
        "routes": [{k: r.get(k) for k in ("route_id", "name", "key_ports", "chokepoints")} for r in routes()],
        "bypass_paths": sea_paths.bypass_paths(),
        "route_paths": sea_paths.route_paths(),
        "severities": list(simulation.SEVERITIES),
        "closure_share": {"min_exclusive": 0, "max": 1, "default": 1.0},
    })


# ── Live feed (OPEN_ITEMS B3: same 800 nm port rule as the dataset, experiments/live_demo.py) ───────────────────
LIVE_HOURS_BACK = 2  # ASSUMPTION: scan the last 2 hours (8 GDELT files) so a request stays short (as the dev server)


def fetch_live_event():
    """(event, GDELT file timestamp) or (None, None). Only events within 800 nm of one of the 50 ports count."""
    from experiments.live_demo import fetch_live_gdelt_event
    return fetch_live_gdelt_event(hours_back=LIVE_HOURS_BACK, require_proceed=False)


def _live():
    try:
        event, ts = fetch_live_event()
    except Exception as e:  # noqa: BLE001 - reported, never replaced by an invented event
        raise HTTPException(status_code=502, detail=f"live feed failed: {type(e).__name__}: {e}") from None
    return event, ts


@app.get("/live")
def live_peek():
    _require_live()
    event, ts = _live()
    if event is None:
        return strict({"live": False, "message": "no live data (no supply-chain event within 800 nm of a port)",
                       "hours_scanned": LIVE_HOURS_BACK})
    return strict({"live": True, "source": "GDELT 2.0 export files", "gdelt_file_timestamp": ts, "event": event})


@app.post("/live")
def live_run():
    _require_live()
    event, ts = _live()
    if event is None:
        raise HTTPException(status_code=404, detail="no live data (no supply-chain event within 800 nm of a port)")
    return _start(_new_run("live", event, gdelt_file_timestamp=ts))


# ── Cached replay mode ───────────────────────────────────────────────────────────────────────────────────────
def _replays():
    out = {}
    for path in sorted(REPLAY_DIR.glob("*.json")):
        with open(path, encoding="utf-8") as f:
            out[path.stem] = json.load(f)
    return out


CANAL_WAIT_DATE = "2026-12-09"   # OPEN_ITEMS B24: the "wait at the canal" option was added on this date


def replay_model_note(saved):
    """Label for a canal replay recorded before the wait-at-canal option existed (its plan has no waiting ships)."""
    port = port_by_id((saved.get("event") or {}).get("nearest_port_id"))
    if port and port.get("port_type") == "chokepoint" and saved["recorded_utc"][:10] < CANAL_WAIT_DATE:
        return "; recorded before canal-wait (9 Dec): this plan has no 'wait at the canal' option"
    return ""


def _execute_replay(run, saved):
    """Send the saved messages again with their recorded timing. No pipeline, Groq or PortWatch call."""
    run["status"] = "running"
    for msg in saved["messages"]:
        if msg.get("type") == "final":
            continue
        time.sleep(min(float(msg.get("seconds") or 0), REPLAY_MAX_STEP_SECONDS))
        run["messages"].append(msg)
    run["result"] = saved["result"]
    run["status"] = saved.get("status", "completed")
    run["finished_utc"] = _now()
    run["messages"].append({"type": "final", "status": run["status"], "run_id": run["id"], "error": None,
                            "replay": run["replay"]})


@app.get("/replays")
def list_replays():
    return strict({"replays": [{"name": n, "label": r["label"], "recorded_utc": r["recorded_utc"],
                                "git_commit": r["git_commit"], "llm_usage": r.get("llm_usage")}
                               for n, r in _replays().items()]})


@app.post("/replays/{name}")
def start_replay(name: str):
    saved = _replays().get(name)
    if saved is None:
        raise HTTPException(status_code=404, detail=f"no replay {name!r}")
    replay = {"name": name, "recorded_utc": saved["recorded_utc"], "git_commit": saved["git_commit"],
              "label": f"Replay of a run recorded on {saved['recorded_utc'][:10]} (commit {saved['git_commit'][:7]}); "
                       "no live Groq, PortWatch or internet call" + replay_model_note(saved)}
    run = _new_run("replay", saved["event"], replay=replay)
    EXECUTOR.submit(_execute_replay, run, saved)
    return strict({"run_id": run["id"], "status": run["status"], "stream": f"/runs/{run['id']}/stream",
                   "run": f"/runs/{run['id']}", "event": run["event"], "gate_applicable": run["gate_applicable"],
                   "replay": replay}, status_code=202)


@app.get("/health")
def health():
    return {"status": "ok", "time_utc": _now(), "runs_in_memory": len(RUNS), "replay_only": _replay_only()}
