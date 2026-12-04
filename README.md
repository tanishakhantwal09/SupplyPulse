# SupplyPulse

An autonomous multi-agent LLM framework for supply chain disruption monitoring and emergency rerouting.
Four agents (Supervisor, Route Optimization, Inventory, Financial Auditor) are coordinated with LangGraph.
Deterministic code calculates every number; the LLM (openai/gpt-oss-20b on Groq) only writes the explanation.

The full plan and all decisions are in [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md). The audit of the old code is in [docs/AUDIT.md](docs/AUDIT.md).

## How to run

Requirements: macOS or Linux, Python 3.14, Node.js 20 or newer.

### 1. Python setup

```bash
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt
```

Create a `.env` file in the project root with your Groq key (never commit it):

```
GROQ_API_KEY=your-key-here
```

### 2. Data

The GDELT Parquet files (`dataset/final/*.parquet`) are not in the repo. Copy them into `dataset/final/`.
The reference data (50 ports, 10 routes, 8 commodities) is in `dataset/reference/`.

### 3. Run the tests (no Groq key or dataset needed)

```bash
./venv/bin/python -m pytest
```

### 4. Run the pipeline on one event

```bash
python3 -m agents.langgraph_orchestrator
```

### 5. Dashboard

```bash
python3 dev_dashboard/server.py
```

In a second terminal:

```bash
cd dev_dashboard
npm ci
npm run dev
```

### 6. Stage 4 demo: API, live map and results (one command)

```bash
./demo.sh
```

Then open http://localhost:5173/simulate (pick a port, severity and closure share; the four agents run on the API and
the plan is drawn on an OpenStreetMap map) or http://localhost:5173/results (development-set results).

| Command | What runs |
|---|---|
| `./demo.sh` | Live: real Groq agent texts (needs `GROQ_API_KEY` in `.env`) and live IMF PortWatch utilisation. |
| `./demo.sh --offline` | No LLM text (every number is still computed by code), static utilisation; no key needed. |
| `./demo.sh --replay` | Offline demo: live runs are off; only the three saved real runs in `data/replays/` (Shanghai, Suez, Rotterdam) play, labelled with their recording date. No internet, Groq or PortWatch call (map tiles need internet; without it the map shows a plain background). |

What is live and what is a replay: a run started with "Run simulation" or `POST /live` is computed now; a run
started from a "Cached replays" button is a saved real run, and the page says so with its date and commit.

The API (FastAPI, `api/main.py`, port 8000): `POST /simulate`, `POST /runs` (development-set event),
`WS /runs/{id}/stream`, `GET /runs/{id}`, `GET /results`, `GET /reference`, `GET /live`, `POST /live`,
`GET /replays`, `POST /replays/{name}`. The old dev server (`dev_dashboard/server.py`, port 5001) still serves
the other dashboard pages until the new API replaces it; `demo.sh` starts both.

## Switches (environment variables)

| Variable | Effect |
|---|---|
| `SUPPLYPULSE_NO_LLM=1` | Skip every LLM call; the explanation text says "LLM disabled". Numbers are unchanged. |
| `SUPPLYPULSE_QUIET=1` | Hide console tables. |
| `SUPPLYPULSE_STATIC_UTIL=1` | Use the static port utilisation in `ports.json` instead of IMF PortWatch. |
| `SUPPLYPULSE_NO_SAVE=1` | Do not write `agents/pipeline_result.json` or `agents/pipeline_attribution.json`. |
| `SUPPLYPULSE_REPLAY_ONLY=1` | API: switch live runs off (`POST /simulate`, `/runs`, `/live` return 503); only saved replays play. |
| `SUPPLYPULSE_FAKE_LLM_SECONDS=<n>` | With `SUPPLYPULSE_NO_LLM`, wait n seconds per call to imitate LLM latency (for timing tests only). |

## Team

Team ARGO, Amity University Noida: Tanisha Khantwal and Mirza Farman. Guide: Dr. Dolly Sharma.
