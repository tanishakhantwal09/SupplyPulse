import React, { useEffect, useState } from 'react';
import PageShell from '../components/layout/PageShell';
import { CredCard } from '../components/ui/primitives';
import { NA } from '../lib/format';
import { getJSON } from '../lib/api';

// Every number on this page is read from experiments/results/ through the Stage 4 API (GET /results/...).
const STRATEGIES = [
  ['nearest', 'Nearest port'],
  ['score_no_bpr', 'Score, no BPR'],
  ['free_capacity_split', 'Free-capacity split'],
  ['user_equilibrium', 'Uncapped UE'],
  ['capped_user_equilibrium', 'SupplyPulse (capped UE)'],
  ['system_optimal', 'Uncapped SO'],
  ['capped_system_optimal', 'Capped SO'],
  ['bpr_no_split', 'BPR, no split'],
];
const SENSITIVITY = [
  ['gap_ablation.json.gz', 'Main (closure 1.0, p95, 1,500 nm, SCV 1.0, 1,027 kg/nm, 16.20 kn)'],
  ['gap_ablation_closure_0.5.json.gz', 'Closure share 0.5'],
  ['gap_ablation_closure_0.25.json.gz', 'Closure share 0.25'],
  ['gap_ablation_capacity_p90.json.gz', 'Capacity p90'],
  ['gap_ablation_capacity_p99.json.gz', 'Capacity p99'],
  ['gap_ablation_radius_1000.json.gz', 'Radius 1,000 nm'],
  ['gap_ablation_radius_2000.json.gz', 'Radius 2,000 nm'],
  ['gap_ablation_scv_0.04.json.gz', 'Cs 0.2 (SCV 0.04)'],
  ['gap_ablation_scv_0.013.json.gz', 'Cs 0.114 (SCV 0.013)'],
  ['gap_ablation_co2_597.json.gz', 'CO2 597 kg/nm'],
  ['gap_ablation_speed_15.28.json.gz', 'Speed 15.28 kn'],
];
const BAR = '#E11D48';                 // the dashboard accent: one series per chart, one hue
const GRID = 'rgba(255,255,255,0.08)';
const f = (x, d = 3) => (x === null || x === undefined ? NA : (+x).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
const pct = (x) => (x === null || x === undefined ? NA : `${(x * 100).toFixed(1)}%`);

// Horizontal bars: <= 24px thick, 4px rounded data end, square at the baseline, value at the tip, hover tooltip.
function BarChart({ title, subtitle, rows, max, format, tickFormat, ticks }) {
  const [hover, setHover] = useState(null);
  const W = 520, labelW = 170, right = 70, rowH = 30, barH = 18, top = 8;
  const H = top + rows.length * rowH + 24;
  const x = (v) => labelW + ((W - labelW - right) * v) / max;
  return (
    <figure className="relative">
      <figcaption className="mb-2"><div className="text-sm font-bold text-white">{title}</div>
        <div className="text-[11px] text-neutral-500">{subtitle}</div></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label={title}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={top} y2={H - 22} stroke={GRID} strokeWidth="1" />
            <text x={x(t)} y={H - 8} fill="#737373" fontSize="10" textAnchor="middle">{tickFormat(t)}</text>
          </g>))}
        {rows.map((r, i) => {
          const y = top + i * rowH + (rowH - barH) / 2;
          const w = Math.max(0, x(r.value) - labelW);
          const rad = Math.min(4, w);
          const d = `M${labelW},${y} h${Math.max(0, w - rad)} a${rad},${rad} 0 0 1 ${rad},${rad} v${barH - 2 * rad} a${rad},${rad} 0 0 1 ${-rad},${rad} h${-Math.max(0, w - rad)} z`;
          return (
            <g key={r.label} onMouseEnter={() => setHover({ ...r, y })} onMouseLeave={() => setHover(null)}>
              <rect x="0" y={top + i * rowH} width={W} height={rowH} fill="transparent" />
              <text x={labelW - 8} y={y + barH / 2 + 4} textAnchor="end" fontSize="11"
                    fill={r.highlight ? '#ffffff' : '#a3a3a3'} fontWeight={r.highlight ? 700 : 400}>{r.label}</text>
              {w > 0 && <path d={d} fill={BAR} opacity={hover && hover.label !== r.label ? 0.55 : 1} />}
              <text x={labelW + w + 6} y={y + barH / 2 + 4} fontSize="11" fill="#e5e5e5">{format(r.value)}</text>
            </g>);
        })}
      </svg>
      {hover && (
        <div className="pointer-events-none absolute right-2 top-8 bg-black/90 border border-white/15 px-3 py-2 text-[11px] text-neutral-200">
          <div className="font-semibold">{hover.label}</div><div>{title}: {format(hover.value)}</div>
        </div>)}
    </figure>
  );
}

function StrategyTable({ summary }) {
  const cols = [['planned_overload_share', 'Planned overload', (v) => f(v)], ['queued_share', 'Queued share', (v) => f(v)],
    ['waiting_ship_share', 'Waiting ships (ship-weighted)', (v) => f(v)], ['avg_wait_of_waiting_days', 'Avg wait of waiting ships', (v) => `${f(v)} d`],
    ['travel_time_days', 'Avg travel time, all ships', (v) => `${f(v)} d`], ['mg1_wait_days_stable_ports', 'M/G/1 wait', (v) => `${f(v)} d`],
    ['max_utilisation', 'Max offered V/C', (v) => f(v, 2)], ['co2_tonnes', 'CO2 (t)', (v) => f(v, 0)]];
  return (
    <div className="overflow-x-auto"><table className="w-full text-[11px] mono">
      <thead><tr className="text-neutral-500 text-left">{['Strategy', ...cols.map((c) => c[1])].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
      <tbody>{STRATEGIES.map(([k, label]) => (
        <tr key={k} className={`border-t border-white/5 ${k === 'capped_user_equilibrium' ? 'text-white font-semibold' : 'text-neutral-300'}`}>
          <td className="py-1.5 pr-3">{label}</td>{cols.map(([c, , fmt]) => <td key={c} className="pr-3">{fmt(summary?.[k]?.[c])}</td>)}</tr>))}</tbody>
    </table></div>
  );
}

export default function Results() {
  const [listing, setListing] = useState(null);
  const [files, setFiles] = useState({});
  const [error, setError] = useState(null);

  useEffect(() => {
    const names = ['gap_ablation_gate_off.json.gz', 'validation_sun2026.json', ...SENSITIVITY.map((s) => s[0])];
    getJSON('/results').then(setListing).catch((e) => setError(String(e)));
    Promise.all(names.map((n) => getJSON(`/results/${n}`).then((d) => [n, d]).catch(() => [n, null])))
      .then((pairs) => setFiles(Object.fromEntries(pairs)));
  }, []);

  const main = files['gap_ablation.json.gz'];
  const off = files['gap_ablation_gate_off.json.gz'];
  const val = files['validation_sun2026.json']?.results;
  const sm = main?.results?.summary_event_weighted;
  const rows = (key) => STRATEGIES.map(([k, label]) => ({ label, value: sm?.[k]?.[key] ?? 0, highlight: k === 'capped_user_equilibrium' }));
  const maxTime = Math.max(1, ...STRATEGIES.map(([k]) => sm?.[k]?.travel_time_days ?? 0));
  const timeMax = Math.ceil(maxTime);

  return (
    <PageShell eyebrow="development-set results" title="Experiment" accent="Results."
               sub="Read from experiments/results/ through the API. Development set only (435,889 events; 13,272 after the gate); the held-out set is not used.">
      {error && <div className="mb-6 text-sm text-rose-300">API not reachable ({error}). Start it with ./demo.sh.</div>}
      {main && <p className="mb-6 text-[11px] text-neutral-500 mono">gap_ablation.json.gz · commit {main.config?.git_commit?.slice(0, 7)} · git_dirty {String(main.config?.git_dirty)} · {main.results?.events_evaluated?.toLocaleString()} events, {main.results?.distinct_cases} cases · gate enforced</p>}

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-8 mb-10">
        <CredCard className="p-5"><BarChart title="Average travel time, all ships" subtitle="days, gate enforced (fair evaluator at real capacity)"
          rows={rows('travel_time_days')} max={timeMax} format={(v) => `${f(v)} d`} tickFormat={(t) => `${t}`}
          ticks={Array.from({ length: timeMax + 1 }, (_, i) => i)} /></CredCard>
        <CredCard className="p-5"><BarChart title="Planned overload share" subtitle="share of ships the plan sends to a port above capacity, gate enforced"
          rows={rows('planned_overload_share')} max={1} format={pct} tickFormat={(t) => `${t * 100}%`} ticks={[0, 0.25, 0.5, 0.75, 1]} /></CredCard>
      </section>

      <CredCard className="p-5 mb-8"><h3 className="text-sm font-bold text-white mb-3">Gap ablation, gate enforced ({main?.results?.events_evaluated?.toLocaleString() ?? NA} events)</h3>
        <StrategyTable summary={sm} /></CredCard>
      <CredCard className="p-5 mb-8"><h3 className="text-sm font-bold text-white mb-3">Gap ablation, gate off ({off?.results?.events_evaluated?.toLocaleString() ?? NA} events)</h3>
        <StrategyTable summary={off?.results?.summary_event_weighted} /></CredCard>

      <CredCard className="p-5 mb-8"><h3 className="text-sm font-bold text-white mb-3">Sensitivity (SupplyPulse, gate enforced)</h3>
        <div className="overflow-x-auto"><table className="w-full text-[11px] mono">
          <thead><tr className="text-neutral-500 text-left">{['Run', 'Planned overload', 'Queued share', 'Avg travel time', 'M/G/1 wait', 'CO2 (t)'].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>{SENSITIVITY.map(([n, label]) => { const m = files[n]?.results?.summary_event_weighted?.capped_user_equilibrium; return (
            <tr key={n} className="border-t border-white/5 text-neutral-300"><td className="py-1.5 pr-3">{label}</td><td>{f(m?.planned_overload_share)}</td>
              <td>{f(m?.queued_share, 4)}</td><td>{m ? `${f(m.travel_time_days)} d` : NA}</td><td>{m ? `${f(m.mg1_wait_days_stable_ports)} d` : NA}</td><td>{f(m?.co2_tonnes, 0)}</td></tr>); })}</tbody>
        </table></div></CredCard>

      <CredCard className="p-5 mb-8"><h3 className="text-sm font-bold text-white mb-1">Validation against Sun et al. (2026): Cape ÷ Suez ratios</h3>
        <p className="text-[11px] text-neutral-500 mb-3">A2 (sea-path waypoints) is the main result. Our time ratio is sailing time only; Sun&apos;s round trips include port time.</p>
        {val ? <table className="w-full text-[11px] mono">
          <thead><tr className="text-neutral-500 text-left"><th className="py-2">Quantity</th><th>Published (Sun et al. 2026)</th><th>A2 (main)</th><th>A1</th></tr></thead>
          <tbody>
            <tr className="border-t border-white/5"><td className="py-1.5">Distance</td><td>–</td><td>{f(val.variants.A2.distance_ratio)}</td><td>{f(val.variants.A1.distance_ratio)}</td></tr>
            <tr className="border-t border-white/5"><td className="py-1.5">Time (sailing only, Sun&apos;s speeds)</td><td>{f(val.published.sun_round_trip_time_ratio)} (round trip)</td><td>{f(val.variants.A2.time_ratio_sun_speeds)}</td><td>{f(val.variants.A1.time_ratio_sun_speeds)}</td></tr>
            <tr className="border-t border-white/5"><td className="py-1.5">CO2, as modelled</td><td>{f(val.published.sun_ghg_ratio)}</td><td>{f(val.variants.A2.co2_ratio_supplypulse)}</td><td>{f(val.variants.A1.co2_ratio_supplypulse)}</td></tr>
            <tr className="border-t border-white/5"><td className="py-1.5">CO2 with (v/v_ref)² speed correction</td><td>{f(val.published.sun_ghg_ratio)}</td><td>{f(val.variants.A2.co2_ratio_speed_corrected)}</td><td>{f(val.variants.A1.co2_ratio_speed_corrected)}</td></tr>
          </tbody></table> : <p className="text-xs text-neutral-500">{NA}</p>}
      </CredCard>

      <CredCard className="p-5"><h3 className="text-sm font-bold text-white mb-3">Result files</h3>
        <table className="w-full text-[11px] mono"><thead><tr className="text-neutral-500 text-left"><th className="py-2">File</th><th>Commit</th><th>git_dirty</th><th>Status</th></tr></thead>
          <tbody>{(listing?.files || []).map((r) => (
            <tr key={r.name} className="border-t border-white/5 text-neutral-400"><td className="py-1 pr-3">{r.name}</td><td>{r.git_commit?.slice(0, 7) ?? NA}</td>
              <td>{r.git_dirty === null || r.git_dirty === undefined ? NA : String(r.git_dirty)}</td><td>{r.status === 'legacy' ? 'LEGACY (not a result)' : r.status}</td></tr>))}</tbody></table>
      </CredCard>
    </PageShell>
  );
}
