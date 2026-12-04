// Stage 4 FastAPI backend (api/main.py). The old dev server (API_BASE in format.js, port 5001) stays until
// the new API fully replaces it. Every number shown on the Stage 4 pages comes from these endpoints.
export const NEW_API_BASE = import.meta.env.VITE_SUPPLYPULSE_API || 'http://localhost:8000';
export const wsUrl = (path) => NEW_API_BASE.replace(/^http/, 'ws') + path;

async function asJson(res) {
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body);
    throw new Error(`${res.status}: ${detail}`);
  }
  return body;
}

export const getJSON = (path) => fetch(NEW_API_BASE + path).then(asJson);
export const postJSON = (path, data) =>
  fetch(NEW_API_BASE + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) })
    .then(asJson);
