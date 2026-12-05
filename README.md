# SupplyPulse

An autonomous multi-agent LLM framework for supply chain disruption monitoring and emergency rerouting.
Four agents (Supervisor, Route Optimization, Inventory, Financial Auditor) are coordinated with LangGraph.
Deterministic code calculates every number; the LLM (openai/gpt-oss-20b on Groq) only writes the explanation.

## Quick start: the demo

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
npm ci --prefix dev_dashboard
./demo.sh --replay        # offline: three saved real runs, no key or dataset needed
```

Open http://localhost:5173/simulate. With a Groq key in `.env`, `./demo.sh` runs new simulations live: pick a port,
a severity and a closure share, watch the four agents finish one by one, and see the plan on the map (receiving ports,
ships per port, ships held at anchorage, the Cape of Good Hope bypass for Suez). http://localhost:5173/results shows the
experiment results. More options are in section 6 below.

## How it works

- **Ship allocation:** diverted ships are shared across nearby ports by a capacity-constrained Wardrop (1952) user
  equilibrium with BPR port congestion (U.S. Bureau of Public Roads 1964); no port is filled above 95% of capacity and
  the rest wait at anchorage (Newell 1982 queue).
- **Data:** port capacity and demand come from observed daily port calls and trade volumes (IMF PortWatch); news events
  from GDELT 2.0; value per tonne of cargo from Verschuur, Koks & Hall (2022).
- **Costs:** fuel, vessel time and EU ETS carbon (Directive (EU) 2023/959) are costed with sources. The trade-delay
  cost is shown as cargo value × extra delay × r over a range of r, because r has no source yet, so there is no single
  total (docs/OPEN_ITEMS.md).
- **Honesty rules:** every number is computed by code or read from a cited source; constants without a source are
  labelled ASSUMPTION; results use the development set only (the held-out set is kept for the final evaluation).

## Status

Stage 1 (honesty fixes), Stage 2a (no-LLM experiments, calibrated and run in full) and Stage 4 (API, live map, results
page, cached replays) are done; release tag `v0.9-demo`. Planned: Stage 2b (LLM architecture and LLM-vs-code
experiments), the 100-event labelling, the paper figures and the deployment. Results so far are development-set results,
not final.

- Plan and decisions: [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md)
- Every open item, assumption and limitation: [docs/OPEN_ITEMS.md](docs/OPEN_ITEMS.md)
- Experiments and results: [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)
- Audit of the old code and retired figures: [docs/AUDIT.md](docs/AUDIT.md), [docs/RETIRED.md](docs/RETIRED.md)

## Data sources and licences

- IMF PortWatch, Daily_Ports_Data and Daily_Chokepoints_Data (snapshots in `data/portwatch/`): "Sources: UN Global
  Platform; IMF PortWatch (portwatch.imf.org)".
- Verschuur, Koks & Hall (2022), Global port supply-chains, Mendeley Data, doi:10.17632/vzzy3b9gg4.1, CC BY 4.0
  (selected files in `data/verschuur2022/`).
- Map tiles © OpenStreetMap contributors.
- GDELT 2.0 event data (the Parquet files are not in the repo).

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
