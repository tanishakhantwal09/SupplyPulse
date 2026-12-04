import React from 'react';
import { Compass, DollarSign, Package } from 'lucide-react';
import PageShell from '../components/layout/PageShell';
import { useSupplyPulse } from '../context/SupplyPulseContext';
import { NA, fmtUsd, hasPlan } from '../lib/format';
import { CredCard, RunStatusBanner, SeverityBadge } from '../components/ui/primitives';

export default function Explainability() {
  const { pipelineResult, selectedEvent } = useSupplyPulse();

  // Values come only from the last real run; formulas match the code.
  const r = pipelineResult;
  const plan = hasPlan(r);
  const cb = r?.cost_breakdown_usd || {};
  const dc = r?.delay_cost;
  const v = (x) => (plan ? x : NA);
  const alloc = r?.ship_allocation || [];
  const ceilingPct = Math.round((r?.rho_max ?? 0) * 100);
  const ev = r?.evaluator_full_capacity;
  const pct = (x) => (x == null ? NA : `${Math.round(x * 100)}%`);
  const recAlloc = alloc.find(a => a.port === r?.recommended_alternate_port);
  // Whole ships are rounded; the per-day flow is not. Show both so "0 ships, 0.08/day" is not a puzzle.
  const shipText = (a) => `${a.port}: ${a.vessels} whole (${a.vessels_exact ?? NA} exact, ${a.vessels_per_day}/day)`;
  const capNote = recAlloc?.at_cap
    ? `${recAlloc.port} is full (at the ${Math.round((r?.rho_max ?? 0) * 100)}% cap): a full port can be faster than T. Its travel time is ${recAlloc.travel_time_days} days, T is ${r?.equilibrium_time_days} days.`
    : 'not at its cap: its travel time equals T';

  const pillars = [
    {
      icon: Compass,
      tag: 'WARDROP EQUILIBRIUM',
      title: 'Ship Allocation Math',
      rows: [
        { label: 'Disrupted Seaport', value: r?.disrupted_port ?? selectedEvent?.nearest_port_name ?? NA },
        { label: 'Port with Most Ships', value: v(`${r?.recommended_alternate_port} (${r?.alternate_port_country})`) },
        { label: 'Great-circle Distance', value: v(`${r?.distance_nm} nm`) },
        { label: 'Equilibrium Travel Time T', value: v(`${r?.equilibrium_time_days} days`) },
        { label: 'Ports Receiving Ships', value: v(alloc.filter(a => a.vessels_per_day > 0).map(shipText).join('; ')), wrap: true },
        { label: 'Most-ships Port vs T', value: v(capNote), wrap: true },
        // B6: the plan's own figure is the main one.
        { label: 'Held at Anchorage (plan)', value: v(`${r?.excess_ships ?? NA} ships held so that no port exceeds ${ceilingPct}% of capacity; served later by the same ports`), wrap: true },
        // The same plan scored by the one evaluator used for every comparison (clearly labelled).
        { label: 'At Full Capacity (evaluator)', value: v(ev ? `If every port could run at 100% of capacity: ${ev.waiting_ships} ships would wait (${pct(ev.queued_share)}), average wait ${ev.avg_wait_of_waiting_days} d; average travel time of all ships ${ev.travel_time_days} d. Same evaluator as the single-port options.` : NA), wrap: true }
      ],
      formula: 't_i = s_i + p_i·(1 + 0.15·((L_i + x_i)/C_i)^4) = T at every port below the ceiling, L_i + x_i ≤ 0.95·C_i;  s_i = d_i / 388.8 nm/day (16.20 kn, Sun et al. 2026, Table 10),  d = 2R·arcsin(√(sin²(Δφ/2) + cos φ1·cos φ2·sin²(Δλ/2))), R = 3440.065 nm',
      note: 'Ships are allocated by a capacity-constrained Wardrop (1952) user equilibrium: no port is filled above 95% of capacity (ASSUMPTION, keeps the queue stable); ports below that share the same travel time T, a full port may be faster, and no unused port is faster. Ships that do not fit wait (excess demand). Port time uses the BPR function, U.S. Bureau of Public Roads (1964). s_i = sailing time, p_i = free-flow port time (1.0 day, ASSUMPTION), L_i = ships already at the port per day, C_i = daily capacity in vessel calls per day (95th percentile of IMF PortWatch daily port calls, 12 months; canals and straits: ASSUMPTION), x_i = diverted ships per day. Whole ships per port are x_i spread over the event and rounded so the total is exact (largest remainder); the per-day flow is not rounded, so a port can get 0 whole ships but a small flow per day. Open-ocean bypass routes have no port time. The 0.40 risk + 0.35 time + 0.25 cost score is shown for comparison only and is not used for allocation.'
    },
    {
      icon: Package,
      tag: 'COMMODITY EXPOSURE',
      title: 'Inventory Exposure',
      rows: [
        { label: 'Priority Cargo', value: v(r?.top_priority_commodity) },
        { label: 'Cargo on Diverted Ships (information)', value: v(fmtUsd(r?.inventory_exposure_usd)), wrap: true },
        { label: 'Unmatched Commodity Terms', value: v((r?.unmatched_commodities || []).join(', ') || 'none') }
      ],
      formula: 'Cargo value = PortWatch trade tonnes/day × value per tonne × closure share × days;  commodity share = weight_c / Σ weights',
      note: 'Trade volume: IMF PortWatch (metric tons). Value per tonne: Verschuur, Koks & Hall (2022), Mendeley dataset doi:10.17632/vzzy3b9gg4.1 (2015 values). The split across commodities uses assumed weights, normalised so each tonne is counted once. This is information for ranking, not a cost.'
    },
    {
      icon: DollarSign,
      tag: 'COST AUDIT',
      title: 'Financial Impact',
      rows: [
        { label: 'Fuel for Rerouting', value: v(fmtUsd(cb.rerouting_cost)) },
        { label: 'Vessel Time', value: v(fmtUsd(cb.operational_cost)) },
        { label: 'EU ETS Carbon', value: v(fmtUsd(cb.carbon_penalty)) },
        { label: 'Without Trade Delay', value: v(fmtUsd(r?.costs_excluding_delay_usd)) },
        { label: 'Trade Delay (r not sourced)', value: v(dc?.usd_per_unit_r != null ? `${fmtUsd(dc.cargo_value_usd)} cargo × ${dc.delay_days} extra days × r; ` + (dc.table || []).map(t => `r ${+(t.r_per_day * 100).toFixed(2)}%/day: ${fmtUsd(t.delay_cost_usd)}`).join(', ') : 'not available for this location'), wrap: true },
        { label: 'Single-port options', value: v((r?.single_port_options || []).map(o => `${o.port}: ${o.option} (${o.safety_label}); travel time ${o.delay_days} d, ${pct(o.queued_share)} of ships wait`).join('; ') + (ev ? `. Split plan on the same evaluator: ${ev.travel_time_days} d, ${pct(ev.queued_share)} wait.` : '') || 'none'), wrap: true },
        { label: 'Alert', value: v(`${r?.financial_alert ? 'TRIGGERED' : 'not triggered'} (threshold ${fmtUsd(r?.alert_threshold_usd)})`) }
      ],
      formula: 'C_fuel = ships × nm × 164.9 USD/nm;  C_time = ships × 37,997 USD/day × extra delay days;  C_carbon = EU ETS;  C_delay = cargo value × extra delay days × r (no single total);  extra delay = travel time − p_i·(1 + 0.15·u⁴) at the disrupted port',
      note: 'EU ETS coverage and phase-in follow Directive (EU) 2023/959. CO2 1,027 kg/nm and EUA EUR 69.38/t (Trading Economics, July 2024) as used by Vaca-Cabrero et al. (2024). Fuel: 1,027/3.114 t fuel per nm × USD 500/t (Sun L. et al. 2024; Sun R. et al. 2026). Vessel time: Sun R. et al. (2026) Eqs. 5–6 at 18,875 TEU (a container-ship rate; the ships counted include all types). r has no source yet (Hummels & Schaur 2013 to be added). Alert thresholds are assumptions and use the costs without trade delay.'
    }
  ];

  return (
    <PageShell
      eyebrow="explainable multi-agent rationale"
      title="Why the System"
      accent="Decided."
      sub="The formulas the code uses, with the values from the last run. Constants without a source are marked as assumptions."
      right={
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-2 text-xs">
            <span className="cred-label text-[10px] text-neutral-500">Signal gate</span>
            <span className="mono text-sm font-bold text-emerald-400">{r?.signal_gate ? `${r.signal_gate.action} ${r.signal_gate.score ?? ''}` : NA}</span>
          </div>
          {r?.severity && <SeverityBadge severity={r.severity} />}
        </div>
      }
    >
      <RunStatusBanner />
      {/* ── 1. Explainable Decision Matrix ───────────────────────────────── */}
      <section className="grid grid-cols-1 md:grid-cols-3 gap-8 mb-16">
        {pillars.map((p) => (
          <CredCard key={p.title} elevated hover={false} className="p-8 flex flex-col justify-between">
            <div>
              <div className="flex items-center justify-between border-b border-[rgba(225,29,72,0.25)] pb-5 mb-6">
                <div className="flex items-center gap-3">
                  <div className="flex h-9 w-9 items-center justify-center bg-[rgba(225,29,72,0.12)] border border-[rgba(225,29,72,0.35)] text-[#E11D48]">
                    <p.icon className="h-4.5 w-4.5" />
                  </div>
                  <h3 className="text-base font-bold text-white tracking-tight">{p.title}</h3>
                </div>
                <span className="mono text-[10px] font-semibold text-neutral-500">
                  {p.tag}
                </span>
              </div>

              {/* Rows (Clean Dividers, No Nested Inset Boxes) */}
              <div className="divide-y divide-[rgba(225,29,72,0.2)] mb-6">
                {p.rows.map((row) => (
                  <div key={row.label} className="flex items-center justify-between gap-3 py-2.5 text-xs">
                    <span className="cred-label text-[10px] text-neutral-500 shrink-0">{row.label}</span>
                    <span className={`mono font-semibold text-neutral-200 max-w-[55%] text-right ${row.wrap ? 'whitespace-normal break-words' : 'truncate'}`}>
                      {row.value}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {/* Formula & Explanatory Note */}
            <div className="mt-4 pt-4 border-t border-[rgba(225,29,72,0.25)] space-y-3">
              <div className="mono text-[11px] text-[#E11D48] overflow-x-auto bg-black/40 p-3 border border-[rgba(225,29,72,0.2)]">
                {p.formula}
              </div>
              <p className="text-xs text-neutral-400 leading-relaxed">
                {p.note}
              </p>
            </div>
          </CredCard>
        ))}
      </section>
    </PageShell>
  );
}
