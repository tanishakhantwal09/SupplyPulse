"""Gap 1 ablation (no LLM, development set only).

Diverted ships (since 29 Nov 2026, agents/demand.py): mean daily PortWatch calls of the disrupted port x closure
share (main 1.0; --closure-share 0.5 / 0.25), spread over max(duration_days, 1); canals and straits keep the
dataset's severity-rule count (no PortWatch port mapping). --demand severity_rule uses the dataset count everywhere.

Strategies compared for every event (ships per day = vessels / max(duration_days, 1)):
  nearest             : all ships to the nearest usable alternate (Haversine distance)
  score_no_bpr        : all ships to the best port by the 0.40/0.35/0.25 score, using sailing time only
  free_capacity_split     : the old split, in proportion to free daily capacity (ignores distance)
  user_equilibrium        : uncapped Wardrop (1952) user equilibrium (agents/wardrop.py)
  capped_user_equilibrium : SupplyPulse: capacity-constrained user equilibrium (ceiling RHO_MAX)
  system_optimal          : uncapped Wardrop system optimum (minimum total time of all ships)
  capped_system_optimal   : capacity-constrained system optimum (ceiling RHO_MAX)
  bpr_no_split            : all ships to the best port by the score, using travel time with all ships there

One evaluator for every strategy (fair_port, since 29 Nov 2026), weighted by diverted ships. Each link is
judged at its real capacity C_i on the ships it serves over the event (placed + waiting for it):
  - travel time         : sailing + BPR port time (v capped at 1) + Newell queue wait, over ALL ships
  - port time           : p_i * (1 + 0.15 * v^4), v = (L_i + min(x_i, C_i - L_i)) / C_i <= 1; 0 on bypasses
  - waiting ships       : Newell (1982) fluid queue at room C_i - L_i: E_i = (x_i - mu_i) D, W_i = x_i D / (2 mu_i)
  - planned overload share : share of ships the plan itself sends to a port above C_i at the moment of
                          allocation (placed flow x_i with (L_i + x_i) / C_i > 1)
  - queued share        : share of ships that wait (the Newell queue above)
  - max utilisation     : highest offered V/C of any congested link that serves ships
  - system total time   : ship-days per day of ALL ships at the receiving links (diverted + existing), BPR
                          on the placed flow (the system-optimum objective)
  - M/G/1 waiting time  : Pollaczek-Khinchine mean wait (separate metric; application to ports:
                          Rauca et al. 2025); unstable-queue share; open-ocean bypasses have no queue
  - CO2 and EU ETS cost : agents/carbon.py
  - excess-demand share : the strategy's OWN unplaced share (capped strategies; RHO_MAX); those ships are
                          judged by the evaluator at the links that serve them later
Plus the signal-gate outcome counts by severity.

The routing result depends only on (port, severity, vessels, duration, year) when utilisation
is static, so each distinct case is computed once and weighted by its number of events.

Run:  python3 -m experiments.gap_ablation --gate enforce|off [--sample N] [--out-dir DIR]
"""
import argparse
import math
import os

from agents import carbon, confidence, demand, evaluation, port_capacity, wardrop
from agents.evaluation import fair_port  # noqa: F401  (kept as ga.fair_port)
from agents import route_optimization_agent as route
from agents.reference_data import port_by_id, ports
from experiments import common

# ── M/G/1 (Pollaczek-Khinchine) ──────────────────────────────────────────────
# Wq = lambda * E[S^2] / (2 * (1 - rho)),  E[S^2] = (1 + cs^2) * E[S]^2,  rho = lambda * E[S].
# Pollaczek (1930), Khinchine (1932); textbook form: Kleinrock (1975), Queueing Systems Vol. 1.
# Sensitivity (28 Nov 2026): Rauca et al. (2025), Logistics 9, 122, p. 16, use a service-time coefficient of
# variation Cs = 0.2 for a single BULK-CARGO pier (Constanta); it does not transfer directly to container ports,
# so it is run only as a sensitivity (--scv 0.04, since scv = Cs^2).
SERVICE_TIME_SCV = 1.0  # ASSUMPTION: squared coefficient of variation of service time (1.0 = exponential,
                        # i.e. the M/M/1 special case); kept as the main setting.
# Rauca et al. (2025) state Cs = 0.2 (p. 16), but the code in their Table 4 (p. 17) computes
# Cs = 20 / 175.2 h = 0.114. Both are run as sensitivities (scv = Cs^2).
RAUCA_CS_STATED = 0.2
RAUCA_CS_CODE = 0.114
SCV_SENSITIVITIES = (RAUCA_CS_STATED ** 2, RAUCA_CS_CODE ** 2)
# ASSUMPTION: each receiving port is modelled as ONE server whose service rate equals its daily
# vessel_capacity from ports.json (IMF PortWatch p95 of daily port calls, agents/port_capacity.py);
# arrivals = current daily load + diverted ships per day.
# ASSUMPTION: canals and straits (port_type chokepoint) are treated the same way; open-ocean
# bypass routes (port_type alternate_route) are uncongested and have no queue.

COLUMNS = ["event_id", "event_date", "severity", "nearest_port_id", "vessels_affected", "duration_hours",
           "num_mentions", "goldstein_scale", "avg_tone"]
STRATEGIES = ["nearest", "score_no_bpr", "free_capacity_split", "user_equilibrium", "capped_user_equilibrium",
              "system_optimal", "capped_system_optimal", "bpr_no_split"]
SUPPLYPULSE_STRATEGY = "capped_user_equilibrium"
METRICS = ["planned_overload_share", "queued_share", "travel_time_days", "port_time_days", "travel_time_no_queue_days",
           "waiting_ships", "avg_wait_of_waiting_days", "unplaceable_ships", "system_total_time",
           "unstable_queue_share", "mg1_wait_days_stable_ports", "excess_demand_share", "max_utilisation",
           "co2_tonnes", "ets_cost_usd", "ports_used",
           # 9 Dec 2026: queued_share split into queued at receiving ports and waiting at a closed canal (B24)
           "queued_at_ports_share", "waiting_at_canal_share"]
DEVIATION_TOL_DAYS = 1e-6   # numerical: a gain smaller than this (about 0.1 s) counts as no gain


def mg1_wait_days(arrivals_per_day, capacity_per_day, scv=SERVICE_TIME_SCV):
    """Mean waiting time in queue (days). Infinite when the queue is unstable (rho >= 1)."""
    if capacity_per_day <= 0:
        return math.inf
    es = 1.0 / capacity_per_day
    rho = arrivals_per_day * es
    if rho >= 1:
        return math.inf
    es2 = (1 + scv) * es ** 2
    return arrivals_per_day * es2 / (2 * (1 - rho))


def _single(alts, idx, per_day):
    return [per_day if i == idx else 0.0 for i in range(len(alts))]


def allocations(alts, vessels, duration_hours):
    """Ships PER DAY per alternate (same order as alts) for each strategy."""
    per_day = route.ships_per_day(vessels, duration_hours)
    max_cost = max(a["estimated_cost_usd"] for a in alts) or 1

    def score(a, t, max_t):
        return (route.SCORE_WEIGHTS["risk"] * a["risk_score"]
                + route.SCORE_WEIGHTS["delay"] * t / (max_t or 1)
                + route.SCORE_WEIGHTS["cost"] * a["estimated_cost_usd"] / max_cost)

    sail = [a["sailing_time_days"] for a in alts]
    t_all = [route.link_times(a, per_day)["travel_time_days"] for a in alts]
    links = [route.to_link(a) for a in alts]
    capped = [route.to_link(a, capped=True) for a in alts]
    return {
        "nearest": _single(alts, min(range(len(alts)), key=lambda i: alts[i]["distance_nm"]), per_day),
        "score_no_bpr": _single(alts, min(range(len(alts)), key=lambda i: score(alts[i], sail[i], max(sail))), per_day),
        "free_capacity_split": route.free_capacity_flows(alts, per_day),
        "user_equilibrium": wardrop.solve(links, per_day, wardrop.UE)["flows"],
        "capped_user_equilibrium": wardrop.solve(capped, per_day, wardrop.UE)["flows"],
        "system_optimal": wardrop.solve(links, per_day, wardrop.SO)["flows"],
        "capped_system_optimal": wardrop.solve(capped, per_day, wardrop.SO)["flows"],
        "bpr_no_split": _single(alts, min(range(len(alts)), key=lambda i: score(alts[i], t_all[i], max(t_all))), per_day),
    }


def _excess(demand, flows):
    """Ships per day not assigned; floating-point noise below 1e-9 of demand counts as 0."""
    gap = demand - sum(flows)
    return gap if gap > 1e-9 * max(demand, 1.0) else 0.0


def deviation_by_waiting(alts, flows):
    """Self-enforcement at a closed canal (9 Dec 2026): of the ships the plan sends to a non-wait option (bypass or a
    port), the share whose wait cost at the plan's own solution is lower than the cost of the option they were sent
    to, and their mean gain from switching to waiting (days). Costs are the model's link costs (what the ships plan
    with): wait = D/2 + x_w D/(2 mu) at the plan's waiting flow x_w; bypass = its extra time. None for port events."""
    w = next((i for i, a in enumerate(alts) if a.get("wait")), None)
    if w is None:
        return {"bypass_ships_per_day": None, "bypass_gain_by_waiting_share": None,
                "bypass_mean_gain_by_waiting_days": None}
    c_wait = wardrop.travel_time(route.to_link(alts[w]), flows[w])
    sent = gaining = gain_x = 0.0
    for i, (a, x) in enumerate(zip(alts, flows)):
        if i == w or x <= 0:
            continue
        gain = wardrop.travel_time(route.to_link(a), x) - c_wait
        sent += x
        if gain > DEVIATION_TOL_DAYS:
            gaining += x
            gain_x += gain * x
    return {"bypass_ships_per_day": sent,
            "bypass_gain_by_waiting_share": gaining / sent if sent > 0 else None,
            "bypass_mean_gain_by_waiting_days": gain_x / gaining if gaining > 0 else None}


def evaluate_allocation(alts, flows, vessels, origin_cc, year, demand_per_day=None, duration_hours=24,
                        scv=None):
    """Metrics for one allocation (flows = ships per day the strategy places immediately).

    Fair evaluation (29 Nov 2026): whatever strategy sent the ships, each link is judged by fair_port()
    on the ships it serves over the event. Ships a capped strategy could not place (its own excess demand)
    are served later by the same links in proportion to the placed flow, so they count at those links.
    Time averages are over ALL ships; ships at a link with no room at all are counted as unplaceable,
    not averaged in. The M/G/1 wait is a separate metric.
    """
    scv = SERVICE_TIME_SCV if scv is None else scv
    demand = demand_per_day if demand_per_day is not None else sum(flows)
    placed_flow = sum(flows)
    assigned_ships = round(vessels * placed_flow / demand) if demand > 0 else 0
    ships = route.split_vessels(assigned_ships, flows)
    all_ships = route.split_vessels(vessels, flows) if placed_flow > 0 else ships   # waiting ships served later
    days = evaluation.event_days(duration_hours)
    ev = evaluation.evaluate(alts, flows, demand, days)        # the ONE evaluator (agents/evaluation.py)
    served = ev["served_per_day"]
    unstable = wait_w = finite = 0.0
    co2 = ets = 0.0
    for a, x, n in zip(alts, served, all_ships):
        if x <= 0:
            continue
        if a["congested"]:
            wq = mg1_wait_days(a["port_capacity"] * a["port_utilization"] + x, a["port_capacity"], scv)
        else:
            wq = 0.0  # open-ocean bypass: no queue
        if math.isinf(wq):
            unstable += x
        else:
            wait_w += wq * x
            finite += x
        c = carbon.calculate_carbon(a["distance_nm"], n, origin_cc, a.get("country_code"), year)
        co2 += c["total_co2_tonnes"]
        ets += c["carbon_cost_usd"]
    served_total = sum(served) or 1.0
    return {
        "planned_overload_share": ev["planned_overload_share"],   # (a) plan sends ships above C_i at allocation
        "queued_share": ev["queued_share"],                       # (b) ships that wait (Newell queue at C_i)
        "queued_at_ports_share": ev["queued_at_ports_share"],     # (b1) of which queued at receiving ports
        "waiting_at_canal_share": ev["waiting_at_canal_share"],   # (b2) of which waiting at a closed canal
        "travel_time_days": ev["travel_time_days"],               # ALL placeable ships, queue wait included
        "port_time_days": ev["port_time_days"],
        "travel_time_no_queue_days": ev["travel_time_no_queue_days"],
        "waiting_ships": ev["waiting_ships"],
        "avg_wait_of_waiting_days": ev["avg_wait_of_waiting_days"],
        "total_waiting_ship_days": ev["total_waiting_ship_days"],
        "unplaceable_ships": ev["unplaceable_ships"],
        "system_total_time": wardrop.system_total_time([route.to_link(a) for a in alts], flows),
        "unstable_queue_share": unstable / served_total,
        "mg1_wait_days_stable_ports": (wait_w / finite) if finite else None,
        "excess_demand_share": _excess(demand, flows) / demand if demand > 0 else 0.0,   # the strategy's own plan
        "excess_ships": vessels - assigned_ships,
        "max_utilisation": ev["max_offered_vc"],        # highest offered V/C, (L + x) / C, at a congested link
        "co2_tonnes": co2,
        "ets_cost_usd": ets,
        "ports_used": sum(1 for n in all_ships if n > 0),
        "ports": {a["name"]: n for a, n in zip(alts, ships) if n > 0},
        "ports_all_ships": {a["name"]: n for a, n in zip(alts, all_ships) if n > 0},
        **deviation_by_waiting(alts, flows),
    }


def evaluate_case(port_id, severity, vessels, duration_hours, year, radius_nm=None, scv=None, strategies=None):
    alts = route.get_alternate_ports(port_id, severity, int(vessels), float(duration_hours), radius_nm=radius_nm)
    origin_cc = (port_by_id(port_id) or {}).get("country_code")
    out = {}
    per_day = route.ships_per_day(int(vessels), duration_hours)
    for name, flows in allocations(alts, int(vessels), duration_hours).items():
        if strategies and name not in strategies:
            continue
        out[name] = evaluate_allocation(alts, flows, int(vessels), origin_cc, year, per_day, duration_hours, scv)
    return out


def _weighted_mean(rows, strategy, key):
    pairs = [(r["events"], r[strategy][key]) for r in rows if r[strategy][key] is not None]
    total = sum(w for w, _ in pairs)
    return sum(w * v for w, v in pairs) / total if total else None


def summarise(rows, strategies=None):
    summary = {}
    for s in strategies or STRATEGIES:
        m = {k: _weighted_mean(rows, s, k) for k in METRICS}
        # Ship-weighted, not event-weighted: average wait of a WAITING ship, and share of ships that wait.
        waiting = sum(r["events"] * r[s]["waiting_ships"] for r in rows)
        ships = sum(r["events"] * r["vessels"] for r in rows)
        m["avg_wait_of_waiting_days"] = (sum(r["events"] * r[s]["waiting_ships"] * r[s]["avg_wait_of_waiting_days"]
                                             for r in rows if r[s]["avg_wait_of_waiting_days"] is not None
                                             and r[s]["waiting_ships"] > 0) / waiting) if waiting else 0.0
        m["waiting_ship_share"] = waiting / ships if ships else 0.0
        summary[s] = m
    return summary


DEMAND_SOURCES = ("portwatch", "severity_rule")


def apply_demand(df, demand_source="portwatch", closure_share=None):
    """Replace vessels_affected by the PortWatch demand (agents/demand.py); 'severity_rule' keeps the
    dataset's count. Returns (df, {demand source: events})."""
    if demand_source not in DEMAND_SOURCES:
        raise ValueError(f"demand_source must be one of {DEMAND_SOURCES}")
    if demand_source == "severity_rule":
        return df.assign(demand_source="severity_rule"), {"severity_rule": int(len(df))}
    keys = ["nearest_port_id", "duration_hours", "vessels_affected"]
    table = {}
    for pid, dur, ves in df[keys].drop_duplicates().itertuples(index=False):
        name = (port_by_id(pid) or {}).get("name")
        d = demand.diverted_demand(name, dur, closure_share, fallback_vessels=ves) if name else \
            {"vessels": int(ves), "source": demand.FALLBACK}
        table[(pid, dur, ves)] = (d["vessels"], d["source"])
    looked_up = [table[k] for k in df[keys].itertuples(index=False, name=None)]
    out = df.assign(vessels_affected=[v for v, _ in looked_up], demand_source=[src for _, src in looked_up])
    return out, {k: int(v) for k, v in out["demand_source"].value_counts().items()}


def relevance_filter(df, relevance_file, threshold=None):
    """Keep the events the relevance stage marks relevant (keyword hit and score >= threshold), using the scores
    saved by experiments/relevance_counts.py. Refuses a file from a sample or from another development file.
    Returns (filtered frame, config entries for the result file)."""
    from agents import relevance
    threshold = relevance.THRESHOLD if threshold is None else threshold
    saved = common.read_result_file(relevance_file)
    cfg, res = saved["config"], saved["results"]
    if cfg.get("sample_size") is not None:
        raise ValueError("the relevance file comes from a sample; use the full development-set run")
    if cfg.get("dev_file_sha256") != common.dev_file_info()["dev_file_sha256"]:
        raise ValueError("the relevance file was computed on a different development file")
    if cfg.get("relevance_model_revision") != relevance.MODEL_REVISION:
        raise ValueError("the relevance file used another classifier revision")
    ke = res["keyword_events"]
    keep = {e for e, sc in zip(ke["event_id"], ke["score"]) if sc is not None and sc >= threshold}
    out = df[df["event_id"].astype(str).isin(keep)]
    return out, {"relevance_filter": True, "relevance_file": str(relevance_file), "relevance_threshold": threshold,
                 "relevance_file_git_commit": cfg.get("git_commit"), "relevance_model_revision": relevance.MODEL_REVISION,
                 "events_before_relevance_filter": len(df), "events_after_relevance_filter": len(out),
                 "relevance_status": "SENSITIVITY run (Tanisha, 8 Dec 2026): the main results are not filtered"}


CANAL_IDS = frozenset(p["port_id"] for p in ports() if p.get("port_type") in route.CANAL_PORT_TYPES)
SO_REFERENCE = "capped_system_optimal"


def _mean(rows, strategy, key, weight="events"):
    pairs = [(r[weight], r[strategy][key]) for r in rows if r[strategy][key] is not None]
    total = sum(w for w, _ in pairs)
    return sum(w * v for w, v in pairs) / total if total else None


def price_of_anarchy(rows, weight="events"):
    """SupplyPulse (capped UE) mean travel time / capped SO mean travel time, port events and canal events apart,
    with the canal events by duration (9 Dec 2026)."""
    def ratio(rs):
        ue, so = _mean(rs, SUPPLYPULSE_STRATEGY, "travel_time_days", weight), _mean(rs, SO_REFERENCE,
                                                                                    "travel_time_days", weight)
        return {"supplypulse_travel_days": ue, "capped_so_travel_days": so,
                "ratio": ue / so if ue is not None and so else None, "n": len(rs)}
    port = [r for r in rows if r["port_id"] not in CANAL_IDS]
    canal = [r for r in rows if r["port_id"] in CANAL_IDS]
    return {"port_events": ratio(port), "canal_events": ratio(canal),
            "canal_by_duration_hours": {str(h): ratio([r for r in canal if r["duration_hours"] == h])
                                        for h in sorted({r["duration_hours"] for r in canal}, reverse=True)}}


def self_enforcement(rows, strategies=None, weight="events"):
    """Canal events: per strategy, the share of bypass/port ships that would gain by waiting at the plan's own
    solution, and their mean gain (days), weighted by events x ships per day (9 Dec 2026)."""
    out = {}
    for s in strategies or STRATEGIES:
        sent = gaining = gain = 0.0
        for r in rows:
            m = r[s]
            if r["port_id"] not in CANAL_IDS or not m["bypass_ships_per_day"]:
                continue
            x = r[weight] * m["bypass_ships_per_day"]
            g = x * (m["bypass_gain_by_waiting_share"] or 0.0)
            sent, gaining = sent + x, gaining + g
            gain += g * (m["bypass_mean_gain_by_waiting_days"] or 0.0)
        out[s] = {"share_that_would_gain_by_waiting": gaining / sent if sent else None,
                  "mean_gain_days": gain / gaining if gaining else None}
    return out


def canal_decomposition(rows, evaluate, weight="events", strategies=None):
    """Old vs new canal travel time split into the bypass redefinition and the wait option (9 Dec 2026):
    A = before 9 Dec (great-circle distance to the bypass marker, no wait option), B = extra-time bypass, no wait
    option, C = extra-time bypass + wait option (the current model). evaluate(row) re-scores one canal row."""
    canal = [r for r in rows if r["port_id"] in CANAL_IDS]
    if not canal:
        return None
    with route.canal_model(wait=False, extra_time_bypass=False):
        a_rows = [{**r, **evaluate(r)} for r in canal]
    with route.canal_model(wait=False, extra_time_bypass=True):
        b_rows = [{**r, **evaluate(r)} for r in canal]
    out = {}
    for s in strategies or STRATEGIES:
        a, b, c = (_mean(x, s, "travel_time_days", weight) for x in (a_rows, b_rows, canal))
        out[s] = {"A_before_9_dec": a, "B_extra_time_bypass_no_wait": b, "C_current": c,
                  "from_bypass_redefinition": b - a, "from_waiting": c - b}
    return out


def run(df, enforce_gate, radius_nm=None, scv=None, strategies=None, demand_source="portwatch", closure_share=None):
    """Run the ablation on a dataframe of development events."""
    common.require_gate_setting(enforce_gate)
    df, demand_counts = apply_demand(df, demand_source, closure_share)
    gated = common.apply_gate(df, enforce_gate=False)  # scores for every event (for the gate split)
    gate_split = (gated.groupby(["severity", "gate_action"]).size().unstack(fill_value=0)
                  .to_dict(orient="index"))
    used = gated[gated["gate_action"] == confidence.PROCEED] if enforce_gate else gated
    used = used.assign(year=used["event_date"].astype(str).str[:4].astype(int))

    keys = ["nearest_port_id", "severity", "vessels_affected", "duration_hours", "year"]
    rows, skipped = [], []
    for case, count in used.groupby(keys).size().items():
        port_id, severity, vessels, duration, year = case
        try:
            metrics = evaluate_case(port_id, severity, vessels, duration, int(year), radius_nm, scv, strategies)
        except (route.UnknownPortError, route.NoAlternatesError) as e:
            skipped.append({"case": dict(zip(keys, map(str, case))), "events": int(count), "reason": str(e)})
            continue
        rows.append({"port_id": port_id, "port": (port_by_id(port_id) or {}).get("name"),
                     "severity": severity, "vessels": int(vessels), "duration_hours": float(duration),
                     "year": int(year), "events": int(count), **metrics})
    return {
        "events_in": int(len(df)),
        "events_evaluated": int(sum(r["events"] for r in rows)),
        "events_skipped": int(sum(s["events"] for s in skipped)),
        "distinct_cases": len(rows),
        "summary_event_weighted": summarise(rows, strategies),
        "price_of_anarchy": price_of_anarchy(rows) if not strategies else None,
        "canal_self_enforcement": self_enforcement(rows, strategies),
        "canal_decomposition": canal_decomposition(
            rows, lambda r: evaluate_case(r["port_id"], r["severity"], r["vessels"], r["duration_hours"], r["year"],
                                          radius_nm, scv, strategies), strategies=strategies),
        "gate_split_by_severity": gate_split,
        "demand_source_events_all": demand_counts,
        "demand_source_events_used": {k: int(v) for k, v in used["demand_source"].value_counts().items()},
        "zero_call_days_per_port": demand.zero_call_days(),
        "skipped": skipped,
        "cases": rows,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--gate", choices=["enforce", "off"], required=True,
                   help="enforce: only events the gate says PROCEED to; off: all events")
    p.add_argument("--sample", type=int, default=None, help="seeded sample size (default: whole development set)")
    p.add_argument("--seed", type=int, default=common.SEED)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--name", default="gap_ablation")
    p.add_argument("--radius-nm", type=float, default=None,
                   help=f"candidate radius (default {route.CANDIDATE_RADIUS_NM} nm, ASSUMPTION)")
    p.add_argument("--scv", type=float, default=None,
                   help=f"M/G/1 service-time SCV (default {SERVICE_TIME_SCV}, ASSUMPTION; Rauca et al. Cs=0.2 -> 0.04)")
    p.add_argument("--strategies", default=None, help="comma-separated subset (sensitivity runs)")
    p.add_argument("--speed-knots", type=float, default=None,
                   help=f"sailing speed (default {route.SAILING_SPEED_KNOTS} kn; sensitivity {route.SAILING_SPEED_KNOTS_SENSITIVITY})")
    p.add_argument("--co2-kg-per-nm", type=float, default=None,
                   help=f"CO2 per nm (default {carbon.CO2_KG_PER_NM}; sensitivity {carbon.CO2_KG_PER_NM_SENSITIVITY})")
    p.add_argument("--demand", choices=DEMAND_SOURCES, default="portwatch",
                   help="portwatch: mean daily calls x closure share (main); severity_rule: the dataset's vessel count")
    p.add_argument("--closure-share", type=float, default=None,
                   help=f"share of the port's calls diverted (default {demand.CLOSURE_SHARE}; sensitivity "
                        f"{', '.join(map(str, demand.SENSITIVITY_CLOSURE_SHARES))})")
    p.add_argument("--capacity-percentile", type=float, default=None,
                   help=f"percentile of PortWatch daily port calls used as C_i (default {port_capacity.CAPACITY_PERCENTILE}; "
                        f"sensitivity {', '.join(map(str, port_capacity.SENSITIVITY_PERCENTILES))})")
    p.add_argument("--relevance-file", default=None,
                   help="sensitivity: keep only events the relevance stage marks relevant, read from a PROMOTED "
                        "experiments/results/relevance_counts.json.gz (full development set, same dev file)")
    p.add_argument("--relevance-threshold", type=float, default=None,
                   help="classifier threshold with --relevance-file (default: agents/relevance.THRESHOLD, 0.5)")
    args = p.parse_args(argv)
    common.capture_git_state()   # git state at the START of the run

    os.environ["SUPPLYPULSE_STATIC_UTIL"] = "1"  # reproducible: no live PortWatch values
    os.environ["SUPPLYPULSE_QUIET"] = "1"
    q = port_capacity.CAPACITY_PERCENTILE if args.capacity_percentile is None else args.capacity_percentile
    if q != port_capacity.CAPACITY_PERCENTILE:
        port_capacity.apply_percentile(q)       # sensitivity: in memory only, ports.json is not changed
    if args.speed_knots is not None:          # sensitivity: module constants, this process only
        route.SAILING_SPEED_NM_PER_DAY = args.speed_knots * 24
    if args.co2_kg_per_nm is not None:
        carbon.CO2_KG_PER_NM = args.co2_kg_per_nm
    df = common.sample(common.load_dev(COLUMNS), args.sample, args.seed)
    rel_config = {}
    if args.relevance_file:            # relevance first, then the gate inside run() (8 Dec 2026, B2/B19)
        df, rel_config = relevance_filter(df, args.relevance_file, args.relevance_threshold)
    enforce = args.gate == "enforce"
    strategies = [x.strip() for x in args.strategies.split(",")] if args.strategies else None
    scv = SERVICE_TIME_SCV if args.scv is None else args.scv
    radius = route.CANDIDATE_RADIUS_NM if args.radius_nm is None else args.radius_nm
    share = demand.CLOSURE_SHARE if args.closure_share is None else args.closure_share
    results = run(df, enforce_gate=enforce, radius_nm=radius, scv=scv, strategies=strategies,
                  demand_source=args.demand, closure_share=share)
    path = common.write_result(args.name, results, {
        "enforce_gate": enforce, "dataset_split": "development", "seed": args.seed,
        "sample_size": args.sample, "utilisation": "static (ports.json)",
        "mg1_service_time_scv": scv,
        "mg1_scv_status": ("ASSUMPTION (main setting)" if scv == SERVICE_TIME_SCV else
                           "SENSITIVITY: Rauca et al. (2025), single bulk-cargo pier: Cs = 0.2 stated (p. 16), "
                           "Cs = 20/175.2 = 0.114 in their code (Table 4, p. 17); scv = Cs^2"),
        "sailing_speed_nm_per_day": route.SAILING_SPEED_NM_PER_DAY,
        "co2_kg_per_nm": carbon.CO2_KG_PER_NM,
        "candidate_radius_nm": radius, "candidate_radius_status": "ASSUMPTION (1,500 nm main setting)",
        "min_candidates": route.MIN_CANDIDATES,
        "waiting_time_model": "Newell (1982) deterministic fluid queue: E = (lambda - mu) D, W = lambda D / (2 mu)",
        "strategies": strategies or STRATEGIES, "supplypulse_strategy": SUPPLYPULSE_STRATEGY,
        "rho_max": route.RHO_MAX, "rho_max_status": "ASSUMPTION (keeps M/G/1 stable; no source yet)",
        "port_free_flow_days": route.PORT_FREE_FLOW_DAYS, "canal_free_flow_days": route.CANAL_FREE_FLOW_DAYS,
        "free_flow_status": "ASSUMPTION (no source yet)",
        "demand_source": args.demand,
        "closure_share": share if args.demand == "portwatch" else None,
        "demand_rule": ("diverted ships per day = mean daily PortWatch calls (zero-call days missing) x closure share; "
                        "canals/straits: dataset severity-rule count (no PortWatch port mapping); "
                        "duration from the severity rule (ASSUMPTION)") if args.demand == "portwatch" else
                       "dataset vessels_affected (enrich_gdelt.py severity rule)",
        **rel_config,
        "capacity_source": port_capacity.SOURCE,
        "capacity_percentile": q, "capacity_window": list(port_capacity.WINDOW),
        "capacity_status": ("cargo ports: percentile of observed daily port calls (vessel calls per day, all vessel "
                            "types, not TEU; the highest regularly observed level, not a true maximum); static "
                            "utilisation = 12-month mean / C_i; LA/Long Beach split by TEU (ASSUMPTION); canals, "
                            "straits and bypass routes: hand-set values (ASSUMPTION)"),
    }, out_dir=args.out_dir, compress=True)
    print(f"events in {results['events_in']:,}, evaluated {results['events_evaluated']:,}, "
          f"skipped {results['events_skipped']:,}, distinct cases {results['distinct_cases']}")
    for s, m in results["summary_event_weighted"].items():
        wait = m["mg1_wait_days_stable_ports"]
        print(f"  {s:<24} planned overload {m['planned_overload_share']:.3f}  queued {m['queued_share']:.3f}  travel(all) {m['travel_time_days']:.3f} d  "
              f"port {m['port_time_days']:.3f} d  waiting share {m['waiting_ship_share']:.3f}  "
              f"wait of waiting {m['avg_wait_of_waiting_days']:.3f} d  unstable {m['unstable_queue_share']:.3f}  "
              f"M/G/1 {('%.3f d' % wait) if wait is not None else 'n/a'}  excess {m['excess_demand_share']:.3f}  "
              f"max util {m['max_utilisation'] if m['max_utilisation'] is None else round(m['max_utilisation'], 3)}  "
              f"CO2 {m['co2_tonnes']:,.0f} t")
    print(f"written: {path}")
    return results


if __name__ == "__main__":
    main()
