"""Stage 4 API (api/main.py): every endpoint, offline (no LLM, static utilisation)."""
import time

import pytest
from fastapi.testclient import TestClient

from api import main as api
from tests.sample_events import SHANGHAI_CRITICAL

client = TestClient(api.app)


def _wait(run_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        run = client.get(f"/runs/{run_id}").json()
        if run["status"] in api.FINAL_STATUSES:
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_simulate_runs_the_pipeline_with_dataset_rules():
    r = client.post("/simulate", json={"port_id": "P001", "severity": "critical", "closure_share": 1.0})
    assert r.status_code == 202
    body = r.json()
    ev = body["event"]
    assert ev["data_source"] == "USER_SIMULATION" and ev["duration_hours"] == 144 and body["gate_applicable"] is False
    run = _wait(body["run_id"])
    assert run["status"] == "completed"
    res = run["result"]
    assert res["demand"]["vessels"] == round(res["demand"]["mean_daily_calls"] * 6)       # PortWatch demand
    assert res["signal_gate"]["enforced"] is False                                        # manual scenario
    assert res["total_financial_impact_usd"] is None and res["costs_excluding_delay_usd"] > 0


@pytest.mark.parametrize("payload", [
    {"port_id": "P999", "severity": "critical"},
    {"port_id": "P001", "severity": "extreme"},
    {"port_id": "P001", "severity": "high", "closure_share": 0},
    {"port_id": "P001", "severity": "high", "closure_share": 1.5},
])
def test_bad_simulation_input_is_422(payload):
    assert client.post("/simulate", json=payload).status_code == 422


def test_stream_sends_one_message_per_step_then_final():
    run_id = client.post("/simulate", json={"port_id": "P021", "severity": "high"}).json()["run_id"]
    msgs = []
    with client.websocket_connect(f"/runs/{run_id}/stream") as ws:
        while True:
            m = ws.receive_json()
            msgs.append(m)
            if m["type"] == "final":
                break
    assert [m.get("agent") for m in msgs if m["type"] == "agent"] == [
        "supervisor", "route_optimization", "inventory", "financial_auditor"]
    # relevance first (not applied to a user simulation), then the gate (8 Dec 2026, B2/B19)
    assert [m["type"] for m in msgs[:2]] == ["relevance", "gate"] and msgs[0]["applied"] is False
    assert msgs[-1]["status"] == "completed"
    # a late client gets the whole history again
    with client.websocket_connect(f"/runs/{run_id}/stream") as ws:
        assert ws.receive_json()["type"] == "relevance"


def test_unknown_run_is_404_and_stream_says_so():
    assert client.get("/runs/nope").status_code == 404
    with client.websocket_connect("/runs/nope/stream") as ws:
        assert ws.receive_json()["type"] == "error"


def test_a_failed_run_is_reported_as_failed(monkeypatch):
    def boom(event, progress):
        raise RuntimeError("Groq unavailable")
    monkeypatch.setattr(api, "_pipeline", boom)
    run = _wait(client.post("/simulate", json={"port_id": "P001", "severity": "low"}).json()["run_id"])
    assert run["status"] == "failed" and "Groq unavailable" in run["error"] and run["result"] is None
    assert run["messages"][-1] == {"type": "final", "status": "failed", "run_id": run["id"], "error": run["error"]}


def test_dataset_run(monkeypatch):
    monkeypatch.setattr(api, "load_dev_event", lambda event_id: dict(SHANGHAI_CRITICAL, event_id=event_id))
    r = client.post("/runs", json={"event_id": "TEST_SHANGHAI"})
    assert r.status_code == 202 and _wait(r.json()["run_id"])["status"] == "completed"
    monkeypatch.setattr(api, "load_dev_event", lambda event_id: None)
    assert client.post("/runs", json={"event_id": "missing"}).status_code == 404


def test_runs_list():
    client.post("/simulate", json={"port_id": "P002", "severity": "medium"})
    runs = client.get("/runs").json()["runs"]
    assert runs and {"id", "status", "port", "severity"} <= set(runs[0])


def test_results_listing_and_file():
    listing = client.get("/results").json()
    assert listing["label"] == "development-set results"
    names = {f["name"]: f for f in listing["files"]}
    assert names["gap_ablation.json.gz"]["legacy"] is False and names["formal_evaluation.json"]["legacy"] is True
    assert names["gap_ablation.json.gz"]["status"] == "current" and names["formal_evaluation.json"]["status"] == "legacy"
    assert names["before_calibration/scenario_tables_stage0.json"]["status"] == "historical (before calibration)"
    data = client.get("/results/gap_ablation.json.gz").json()
    assert "summary_event_weighted" in data["results"] and "cases" not in data["results"]
    assert client.get("/results/../agents/carbon.py").status_code == 404     # only files in experiments/results


def test_reference_has_ports_routes_and_sea_paths():
    ref = client.get("/reference").json()
    assert len(ref["ports"]) == 50 and len(ref["routes"]) == 10
    assert {(b["from"], b["to"]) for b in ref["bypass_paths"]} == {("P045", "P046"), ("P047", "P048"), ("P049", "P050")}


def test_cors_only_for_the_dashboard_origins():
    ok = client.options("/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options("/health", headers={"Origin": "https://example.org", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_replay_needs_no_pipeline_groq_or_portwatch(monkeypatch, tmp_path):
    import json
    saved = {"name": "demo", "label": "Demo", "recorded_utc": "2026-12-04T10:00:00+00:00", "git_commit": "abcdef1234",
             "status": "completed", "event": {"nearest_port_name": "Port of Shanghai", "severity": "critical",
                                              "data_source": "USER_SIMULATION"},
             "messages": [{"type": "gate", "action": "REJECTED", "score": 0.0, "enforced": False},
                          {"type": "agent", "agent": "supervisor", "seconds": 0.01, "summary": {}}],
             "result": {"status": "completed", "disrupted_port": "Port of Shanghai"}}
    (tmp_path / "demo.json").write_text(json.dumps(saved))
    monkeypatch.setattr(api, "REPLAY_DIR", tmp_path)

    def no_pipeline(event, progress):
        raise AssertionError("a replay must not run the pipeline")
    monkeypatch.setattr(api, "_pipeline", no_pipeline)
    assert [r["name"] for r in client.get("/replays").json()["replays"]] == ["demo"]
    r = client.post("/replays/demo").json()
    assert "Replay of a run recorded on 2026-12-04" in r["replay"]["label"]
    run = _wait(r["run_id"])
    assert run["status"] == "completed" and run["result"]["disrupted_port"] == "Port of Shanghai"
    assert run["messages"][-1]["type"] == "final" and run["replay"]["recorded_utc"].startswith("2026-12-04")
    assert client.post("/replays/nope").status_code == 404


def test_replay_only_mode_switches_live_runs_off(monkeypatch):
    monkeypatch.setenv("SUPPLYPULSE_REPLAY_ONLY", "1")
    assert client.post("/simulate", json={"port_id": "P001", "severity": "low"}).status_code == 503
    assert client.post("/runs", json={"event_id": "x"}).status_code == 503
    assert client.get("/health").json()["replay_only"] is True


def test_live_endpoints_use_the_live_feed_and_report_no_data(monkeypatch, fake_relevance):
    fake_relevance(0.9)
    monkeypatch.setattr(api, "fetch_live_event", lambda: (None, None))
    assert client.get("/live").json()["live"] is False
    assert client.post("/live").status_code == 404
    live = dict(SHANGHAI_CRITICAL, data_source="GDELT_LIVE_API", num_mentions=3, goldstein_scale=-1.0, avg_tone=-2.5,
                source_url="https://news.example.com/port-of-shanghai-closed-by-typhoon")
    monkeypatch.setattr(api, "fetch_live_event", lambda: (live, "20261204100000"))
    assert client.get("/live").json()["event"]["data_source"] == "GDELT_LIVE_API"
    run = _wait(client.post("/live").json()["run_id"])
    assert run["status"] == "gated"                      # weak live signal: the gate is enforced for live events


def test_live_event_not_about_shipping_stops_at_relevance(monkeypatch, fake_relevance):
    fake_relevance(0.1)
    live = dict(SHANGHAI_CRITICAL, data_source="GDELT_LIVE_API", source_url="https://news.example.com/port-harcourt-crime")
    monkeypatch.setattr(api, "fetch_live_event", lambda: (live, "20261208100000"))
    run = _wait(client.post("/live").json()["run_id"])
    assert run["status"] == "gated" and run["result"]["stopped_by"] == "relevance"
    assert [m["type"] for m in run["messages"]][:1] == ["relevance"] and "gate" not in [m["type"] for m in run["messages"]]


def test_live_run_fails_and_says_so_when_the_classifier_is_unavailable(monkeypatch):
    live = dict(SHANGHAI_CRITICAL, data_source="GDELT_LIVE_API", source_url="https://news.example.com/port-strike")
    monkeypatch.setattr(api, "fetch_live_event", lambda: (live, "20261208100000"))
    run = _wait(client.post("/live").json()["run_id"])
    assert run["status"] == "failed" and "RelevanceUnavailable" in run["error"]
