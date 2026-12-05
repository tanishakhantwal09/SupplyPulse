#!/usr/bin/env bash
# SupplyPulse demo: starts the Stage 4 API (port 8000), the old dev server (port 5001, still used by the other
# dashboard pages until the new API replaces it) and the dashboard (port 5173). Ctrl+C stops all three.
#
#   ./demo.sh            live: real Groq agent texts (GROQ_API_KEY in .env) and live IMF PortWatch utilisation
#   ./demo.sh --offline  no LLM text (numbers are still computed by code), static utilisation; needs no key
#   ./demo.sh --replay   offline demo: live runs are switched off; only the saved real runs in data/replays/ play
#                        (no internet, Groq or PortWatch; map tiles need internet, otherwise a plain background)
#
# Then open http://localhost:5173/simulate (live map) or http://localhost:5173/results (development-set results).
set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-live}"
case "$MODE" in
  live|--live) MODE=live ;;
  --offline) export SUPPLYPULSE_NO_LLM=1 SUPPLYPULSE_STATIC_UTIL=1 ;;
  --replay) export SUPPLYPULSE_REPLAY_ONLY=1 SUPPLYPULSE_NO_LLM=1 SUPPLYPULSE_STATIC_UTIL=1 ;;
  -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
  *) echo "unknown option: $MODE (use --offline, --replay or nothing)"; exit 2 ;;
esac

PY=venv/bin/python
[ -x "$PY" ] || { echo "Python venv not found: run 'python3 -m venv venv && venv/bin/pip install -r requirements.txt'"; exit 1; }
[ -d dev_dashboard/node_modules ] || { echo "Dashboard packages missing: run 'npm ci --prefix dev_dashboard'"; exit 1; }
if [ "$MODE" = live ] && [ ! -f .env ]; then
  echo "Note: no .env file, so no GROQ_API_KEY: agent texts will fail. Use ./demo.sh --offline or --replay."
fi

PIDS=()
cleanup() { for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM

"$PY" -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --log-level warning & PIDS+=($!)
"$PY" dev_dashboard/server.py > /dev/null 2>&1 & PIDS+=($!)

for _ in $(seq 1 60); do                      # wait up to 30 s for the API
  curl -fs http://127.0.0.1:8000/health > /dev/null 2>&1 && break
  sleep 0.5
done
curl -fs http://127.0.0.1:8000/health > /dev/null 2>&1 || { echo "API did not start on port 8000"; exit 1; }

echo "SupplyPulse API:  http://localhost:8000   (mode: $MODE)"
echo "Dashboard:        http://localhost:5173/simulate  and  /results"
npm --prefix dev_dashboard run dev -- --port 5173 --strictPort
