import React, { useEffect, useMemo, useRef, useState } from 'react';
import { MapContainer, TileLayer, CircleMarker, Polyline, Tooltip } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import PageShell from '../components/layout/PageShell';
import { CredCard } from '../components/ui/primitives';
import { NA, fmtUsd } from '../lib/format';
import { getJSON, postJSON, wsUrl } from '../lib/api';
import { Markdown } from '../lib/miniMarkdown';

// Every number on this page comes from the Stage 4 API (GET /reference, POST /simulate, WS stream, GET /runs/{id}).
const OSM_URL = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
const OSM_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const AGENT_LABEL = { supervisor: 'Supervisor', route_optimization: 'Route Optimization', inventory: 'Inventory',
                      financial_auditor: 'Financial Auditor' };
const FINAL = new Set(['completed', 'gated', 'failed']);
const POLL_MS = 1000;   // fallback polling of GET /runs/{id} when the WebSocket fails (display only)

const fmtNum = (x, d = 2) => (x === null || x === undefined ? NA : (+x).toLocaleString(undefined, { maximumFractionDigits: d }));

function useRun() {
  const [run, setRun] = useState(null);         // { id, status, messages, result, error }
  const [stream, setStream] = useState('idle');  // idle | live | fallback | done
  const ws = useRef(null);
  const poll = useRef(null);

  const stop = () => {
    if (ws.current) { ws.current.onclose = null; ws.current.close(); ws.current = null; }
    if (poll.current) { clearInterval(poll.current); poll.current = null; }
  };
  useEffect(() => stop, []);

  const loadFinished = async (id) => {
    const full = await getJSON(`/runs/${id}`);
    setRun((r) => ({ id, status: full.status, messages: full.messages, result: full.result, error: full.error,
                     gateApplicable: full.gate_applicable ?? r?.gateApplicable, replay: full.replay ?? r?.replay }));
    return full;
  };

  // The WebSocket is the fast path; if it fails or drops before the final message, GET /runs/{id} is polled
  // until the run is finished, so the page never freezes.
  const fallback = (id) => {
    if (poll.current) return;
    setStream('fallback');
    poll.current = setInterval(async () => {
      try {
        const full = await loadFinished(id);
        if (FINAL.has(full.status)) { clearInterval(poll.current); poll.current = null; setStream('fallback-done'); }
      } catch { /* keep polling: the API may be restarting */ }
    }, POLL_MS);
  };

  const follow = (id, gateApplicable = true, replay = null) => {
    stop();
    setRun({ id, status: 'queued', messages: [], result: null, error: null, gateApplicable, replay });
    let finished = false;
    try {
      const sock = new WebSocket(wsUrl(`/runs/${id}/stream`));
      ws.current = sock;
      setStream('live');
      sock.onmessage = (e) => {
        const msg = JSON.parse(e.data);
        setRun((r) => ({ ...r, status: msg.type === 'final' ? msg.status : 'running', messages: [...(r?.messages || []), msg] }));
        if (msg.type === 'final') {
          finished = true;
          setStream('done');
          loadFinished(id).catch(() => fallback(id));
        }
      };
      sock.onerror = () => { if (!finished) fallback(id); };
      sock.onclose = () => { if (!finished) fallback(id); };
    } catch {
      fallback(id);
    }
  };
  return { run, stream, follow, setRun };
}

function PlanMap({ reference, result, tilesFailed, onTileError }) {
  const byName = useMemo(() => Object.fromEntries((reference?.ports || []).map((p) => [p.name, p])), [reference]);
  const byId = useMemo(() => Object.fromEntries((reference?.ports || []).map((p) => [p.port_id, p])), [reference]);
  const disrupted = result ? byName[result.disrupted_port] : null;
  const alloc = result?.ship_allocation || [];
  const maxShips = Math.max(1, ...alloc.map((a) => a.vessels + (a.vessels_waiting || 0)));
  const bypassFor = (to) => (reference?.bypass_paths || []).find((b) => b.from === disrupted?.port_id && b.to === to?.port_id);

  return (
    <div className={`relative h-[520px] w-full border border-[rgba(225,29,72,0.25)] ${tilesFailed ? 'bg-[#0d1b2a]' : ''}`}>
      <MapContainer center={[15, 40]} zoom={2} minZoom={2} worldCopyJump className="h-full w-full"
                    style={{ background: '#0d1b2a' }}>
        {!tilesFailed && <TileLayer url={OSM_URL} attribution={OSM_ATTRIBUTION} eventHandlers={{ tileerror: onTileError }} />}
        {(reference?.routes || []).map((r) => {
          const pts = r.key_ports.map((id) => byId[id]).filter(Boolean).map((p) => [p.lat, p.lon]);
          return <Polyline key={r.route_id} positions={pts} pathOptions={{ color: '#64748b', weight: 1, opacity: 0.45 }}>
            <Tooltip sticky>{r.name}</Tooltip></Polyline>;
        })}
        {(reference?.ports || []).map((p) => (
          <CircleMarker key={p.port_id} center={[p.lat, p.lon]} radius={3}
                        pathOptions={{ color: p.port_type === 'alternate_route' ? '#38bdf8' : p.port_type === 'chokepoint' ? '#f59e0b' : '#cbd5e1', weight: 1, fillOpacity: 0.8 }}>
            <Tooltip>{p.name} ({p.port_type})</Tooltip>
          </CircleMarker>
        ))}
        {disrupted && alloc.filter((a) => a.vessels + (a.vessels_waiting || 0) > 0).map((a) => {
          const to = byName[a.port];
          if (!to) return null;
          const ships = a.vessels + (a.vessels_waiting || 0);
          const weight = 2 + (10 * ships) / maxShips;
          const bypass = a.link_type === 'open_ocean_bypass' ? bypassFor(to) : null;
          if (bypass) {
            const pts = bypass.points;
            return <React.Fragment key={a.port}>
              <Polyline positions={[[disrupted.lat, disrupted.lon], pts[0]]} pathOptions={{ color: '#38bdf8', weight: 1, dashArray: '4 6' }} />
              <Polyline positions={pts} pathOptions={{ color: '#38bdf8', weight, opacity: 0.85 }}>
                <Tooltip sticky>{`${a.port}: ${ships} ships via the sea lane (Verschuur et al. 2022 network)${bypass.gap_to_marker_deg > 1 ? `; the network ends ${bypass.gap_to_marker_deg}° from the marker` : ''}`}</Tooltip>
              </Polyline>
            </React.Fragment>;
          }
          return <Polyline key={a.port} positions={[[disrupted.lat, disrupted.lon], [to.lat, to.lon]]}
                           pathOptions={{ color: '#E11D48', weight, opacity: 0.8 }}>
            <Tooltip sticky>{`${a.port}: ${a.vessels} ships placed + ${a.vessels_waiting || 0} held, then served here`}</Tooltip>
          </Polyline>;
        })}
        {disrupted && alloc.filter((a) => a.vessels + (a.vessels_waiting || 0) > 0).map((a) => {
          const to = byName[a.port];
          return to ? <CircleMarker key={`rx-${a.port}`} center={[to.lat, to.lon]} radius={6} pathOptions={{ color: '#fbbf24', weight: 2, fillOpacity: 0.9 }}>
            <Tooltip permanent direction="right" className="!text-[10px]">{`${a.vessels + (a.vessels_waiting || 0)} ships`}</Tooltip>
          </CircleMarker> : null;
        })}
        {disrupted && <CircleMarker center={[disrupted.lat, disrupted.lon]} radius={10} pathOptions={{ color: '#E11D48', weight: 3, fillOpacity: 0.35 }}>
          <Tooltip permanent direction="left">{`${result.disrupted_port}${result.excess_ships ? ` · ${result.excess_ships} held at anchorage` : ''}`}</Tooltip>
        </CircleMarker>}
      </MapContainer>
      {tilesFailed && <div className="absolute bottom-2 left-2 z-[500] text-[11px] text-amber-300 bg-black/70 px-2 py-1">
        Map tiles could not be loaded; ports and the plan are shown on a plain background.</div>}
    </div>
  );
}

function Row({ k, v }) {
  return <div className="flex justify-between gap-4 py-1.5 text-xs border-b border-white/5">
    <span className="text-neutral-500">{k}</span><span className="mono text-neutral-200 text-right">{v}</span></div>;
}

function SidePanel({ result }) {
  if (!result) return <p className="text-xs text-neutral-500">Run a simulation to see the plan.</p>;
  const ev = result.evaluator_full_capacity || {};
  const dc = result.delay_cost || {};
  const cb = result.cost_breakdown_usd || {};
  const texts = result.agent_assessments || {};
  return (
    <div className="space-y-6">
      <div>
        <h3 className="text-sm font-bold text-white mb-2">Allocation ({result.allocation_method})</h3>
        <table className="w-full text-[11px] mono">
          <thead><tr className="text-neutral-500 text-left"><th>Port</th><th>Ships</th><th>/day</th><th>Travel d</th><th>Load</th></tr></thead>
          <tbody>{(result.ship_allocation || []).filter((a) => a.vessels_per_day > 0).map((a) => (
            <tr key={a.port} className="border-t border-white/5">
              <td className="py-1 pr-2">{a.port.replace('Port of ', '')}</td>
              <td>{a.vessels}{a.vessels_waiting ? `+${a.vessels_waiting}` : ''}</td><td>{a.vessels_per_day}</td>
              <td>{a.travel_time_days}</td><td>{a.utilisation === null ? 'bypass' : `${Math.round(a.utilisation * 100)}%`}</td>
            </tr>))}</tbody>
        </table>
        <p className="mt-2 text-[11px] text-neutral-500">Ships = placed now + held at anchorage (assigned when room frees up).</p>
        <Row k="Demand" v={`${result.demand?.vessels} ships (${result.demand?.source})`} />
        <Row k={`Held at anchorage (no port above ${Math.round((result.rho_max || 0) * 100)}%)`} v={result.excess_ships} />
        <Row k="At full capacity (evaluator)" v={`${ev.travel_time_days} d avg; ${Math.round((ev.queued_share || 0) * 100)}% of ships wait`} />
      </div>
      <div>
        <h3 className="text-sm font-bold text-white mb-2">Carbon and costs</h3>
        <Row k="CO2" v={`${fmtNum(result.carbon_details?.total_co2_tonnes, 0)} t`} />
        <Row k={`EU ETS (${result.carbon_details?.ets_year})`} v={fmtUsd(result.carbon_details?.carbon_cost_usd)} />
        <Row k="Fuel for rerouting" v={fmtUsd(cb.rerouting_cost)} />
        <Row k="Vessel time" v={fmtUsd(cb.operational_cost)} />
        <Row k="Costs without trade delay" v={fmtUsd(result.costs_excluding_delay_usd)} />
        <Row k="Trade delay" v={dc.usd_per_unit_r != null ? `${fmtUsd(dc.cargo_value_usd)} cargo × ${dc.delay_days} extra d × r` : 'not available'} />
        {(dc.table || []).map((t) => <Row key={t.r_per_day} k={`  if r = ${+(t.r_per_day * 100).toFixed(2)}%/day`} v={fmtUsd(t.delay_cost_usd)} />)}
        <p className="mt-2 text-[11px] text-neutral-500">No single total: r has no source yet (Hummels &amp; Schaur 2013 to be added).</p>
      </div>
      <div>
        <h3 className="text-sm font-bold text-white mb-2">Agent explanations (LLM text; every number from code)</h3>
        {[['Supervisor', texts.supervisor], ['Route Optimization', texts.route], ['Inventory', texts.inventory], ['Financial Auditor', texts.financial]].map(([k, t]) => (
          <details key={k} open className="mb-2 border border-white/10 px-3 py-2">
            <summary className="text-xs font-semibold text-neutral-200 cursor-pointer">{k}</summary>
            <div className="mt-2">{t ? <Markdown text={t} /> : <span className="text-[11px] text-neutral-500">{NA}</span>}</div>
          </details>))}
      </div>
    </div>
  );
}

export default function Simulate() {
  const [reference, setReference] = useState(null);
  const [refError, setRefError] = useState(null);
  const [form, setForm] = useState({ port_id: 'P001', severity: 'critical', closure_share: 1.0 });
  const [submitError, setSubmitError] = useState(null);
  const [tilesFailed, setTilesFailed] = useState(false);
  const { run, stream, follow } = useRun();

  const [replays, setReplays] = useState([]);
  const [health, setHealth] = useState(null);
  useEffect(() => {
    getJSON('/reference').then(setReference).catch((e) => setRefError(String(e)));
    getJSON('/replays').then((r) => setReplays(r.replays)).catch(() => setReplays([]));
    getJSON('/health').then(setHealth).catch(() => setHealth(null));
  }, []);

  const startReplay = async (name) => {
    setSubmitError(null);
    try {
      const r = await postJSON(`/replays/${name}`, {});
      follow(r.run_id, r.gate_applicable, r.replay);
    } catch (err) {
      setSubmitError(String(err));
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    setSubmitError(null);
    try {
      const r = await postJSON('/simulate', { ...form, closure_share: Number(form.closure_share) });
      follow(r.run_id, r.gate_applicable);
    } catch (err) {
      setSubmitError(String(err));
    }
  };

  const ports = (reference?.ports || []).slice().sort((a, b) => a.name.localeCompare(b.name));
  const running = run && !FINAL.has(run.status);
  return (
    <PageShell eyebrow="stage 4 · live simulation" title="Simulate a" accent="Disruption."
               sub="Pick a port, severity and closure share. The four agents run on the API; the plan is drawn on the map.">
      {refError && <div className="mb-6 text-sm text-rose-300">API not reachable ({refError}). Start it with ./demo.sh.</div>}
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_420px] gap-8">
        <div className="space-y-6">
          <CredCard className="p-5">
            <form onSubmit={submit} className="flex flex-wrap items-end gap-4 text-xs">
              <label className="flex flex-col gap-1">Port
                <select className="bg-black border border-white/20 px-2 py-1.5 min-w-[240px]" value={form.port_id}
                        onChange={(e) => setForm({ ...form, port_id: e.target.value })}>
                  {ports.map((p) => <option key={p.port_id} value={p.port_id}>{p.name}</option>)}
                </select></label>
              <label className="flex flex-col gap-1">Severity
                <select className="bg-black border border-white/20 px-2 py-1.5" value={form.severity}
                        onChange={(e) => setForm({ ...form, severity: e.target.value })}>
                  {(reference?.severities || []).map((s) => <option key={s} value={s}>{s}</option>)}
                </select></label>
              <label className="flex flex-col gap-1">Closure share
                <input type="number" min="0.05" max="1" step="0.05" value={form.closure_share}
                       className="bg-black border border-white/20 px-2 py-1.5 w-24"
                       onChange={(e) => setForm({ ...form, closure_share: e.target.value })} /></label>
              <button type="submit" disabled={!reference || running || health?.replay_only}
                      className="px-4 py-2 bg-[#E11D48] text-white font-semibold disabled:opacity-40">
                {running ? 'Running…' : 'Run simulation'}</button>
            </form>
            {submitError && <p className="mt-3 text-xs text-rose-300">{submitError}</p>}
            {health?.replay_only && <p className="mt-3 text-xs text-amber-300">Replay-only mode: live runs are off. Choose a saved run below.</p>}
            {replays.length > 0 && (
              <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
                <span className="text-neutral-500">Cached replays (no internet, Groq or PortWatch):</span>
                {replays.map((r) => (
                  <button key={r.name} type="button" disabled={running} onClick={() => startReplay(r.name)}
                          className="px-3 py-1.5 border border-white/20 text-neutral-200 hover:border-[#E11D48] disabled:opacity-40">
                    {r.label} · recorded {r.recorded_utc.slice(0, 10)}</button>))}
              </div>)}
          </CredCard>
          {run?.replay && <div className="border border-amber-400/40 bg-amber-400/5 px-4 py-2 text-xs text-amber-200">{run.replay.label}</div>}
          <PlanMap reference={reference} result={run?.result} tilesFailed={tilesFailed} onTileError={() => setTilesFailed(true)} />
          <CredCard className="p-5">
            <h3 className="text-sm font-bold text-white mb-3">Agent timeline {stream.startsWith('fallback') && <span className="text-amber-300 text-[11px] font-normal">(live stream unavailable: shown from GET /runs/{'{id}'})</span>}</h3>
            {!run && <p className="text-xs text-neutral-500">No run yet.</p>}
            <ol className="space-y-1.5 text-xs mono">
              {(run?.messages || []).map((m, i) => (
                <li key={i} className="flex gap-3">
                  {m.type === 'gate' && <span className="text-neutral-400">{run.gateApplicable === false
                    ? 'Signal gate: not applicable (user simulation: no news signal)'
                    : `Signal gate: ${m.action} (score ${m.score}), ${m.enforced ? 'enforced' : 'not enforced (manual scenario)'}`}</span>}
                  {m.type === 'agent' && <span className="text-emerald-300">{AGENT_LABEL[m.agent] || m.agent} finished in {m.seconds} s</span>}
                  {m.type === 'final' && <span className={m.status === 'failed' ? 'text-rose-300' : 'text-white'}>Run {m.status}{m.error ? `: ${m.error}` : ''}</span>}
                </li>))}
              {running && <li className="text-neutral-500">waiting for the next agent…</li>}
            </ol>
          </CredCard>
        </div>
        <CredCard className="p-5 h-fit"><SidePanel result={run?.result} /></CredCard>
      </div>
    </PageShell>
  );
}
