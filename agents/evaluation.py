"""ONE evaluator for every allocation, at each link's real capacity C_i (no RHO_MAX).

Used by the gap ablation (experiments/gap_ablation.py), by the Route agent for the split plan and by the
Financial Auditor for the single-port options, so every number compared side by side comes from here.

For a link serving x ships per day over an event of D days (placed ships + those that wait for it):
  room            mu_i = C_i - L_i (existing traffic keeps its slots)
  queue           Newell (1982) fluid queue (agents/queueing.py): if x > mu_i, E_i = (x - mu_i) D ships wait,
                  each W_i = x D / (2 mu_i) on average; mu_i <= 0 -> the ships cannot be placed (flagged)
  BPR port time   p_i (1 + 0.15 v^4) with v = (L_i + min(x, mu_i)) / C_i <= 1: once a port is full the extra
                  delay is the queue, so BPR above v = 1 would count the same overload twice
  open-ocean bypass: no queue and no port time
  wait at the canal (OPEN_ITEMS B24): the x D waiting ships each wait D/2 + x D / (2 mu) on average (expected
                  closure D, mu = C - L after reopening, Newell fluid queue); counted as waiting ships, no sailing,
                  never a planned overload; mu <= 0 -> the ships cannot be placed (flagged)
Ships a capped plan could not place (its own excess demand) are served later by the same links in proportion
to the placed flow, so they count at those links like every other ship.
"""
from agents import wardrop
from agents.queueing import fluid_queue

MIN_EVENT_DAYS = 1.0  # same rule as route_optimization_agent.ships_per_day


def event_days(duration_hours):
    return max(float(duration_hours or 0) / 24.0, MIN_EVENT_DAYS)


def fair_port(a, x, days):
    """Evaluator figures for one link (see module docstring)."""
    n = x * days
    if a.get("wait"):
        mu = a["port_capacity"] - a["port_capacity"] * a["port_utilization"]   # same as wardrop.Link.wait_room
        if mu <= 0:
            return {"ships": n, "sail_port_days": 0.0, "port_days": 0.0, "E": n, "EW": 0.0, "placeable": False,
                    "offered_vc": None}
        D = a["closure_days"]
        wait = D / 2 + x * D / (2 * mu)
        return {"ships": n, "sail_port_days": n * a["sailing_time_days"], "port_days": 0.0, "E": n, "EW": n * wait,
                "placeable": True, "offered_vc": None}
    if not a["congested"]:
        return {"ships": n, "sail_port_days": n * a["sailing_time_days"], "port_days": 0.0, "E": 0.0, "EW": 0.0,
                "placeable": True, "offered_vc": None}
    C = a["port_capacity"]
    L = C * a["port_utilization"]
    mu = C - L
    q = fluid_queue(x, mu, days)
    v = min((L + min(x, max(mu, 0.0))) / C, 1.0)
    port_t = a["free_flow_days"] * (1 + wardrop.BPR_ALPHA * v ** wardrop.BPR_BETA)
    return {"ships": n, "sail_port_days": n * (a["sailing_time_days"] + port_t), "port_days": n * port_t,
            "E": q["waiting_ships"], "EW": q["total_waiting_ship_days"] if q["placeable"] else 0.0,
            "placeable": q["placeable"], "offered_vc": (L + x) / C}


def evaluate(alts, flows, demand_per_day, days):
    """Evaluator summary for one allocation.

    flows: ships per day the plan places immediately at each link (same order as alts);
    demand_per_day: all diverted ships per day (placed + waiting).
    """
    placed_flow = sum(flows)
    scale = demand_per_day / placed_flow if placed_flow > 0 else 0.0
    served = [x * scale for x in flows]
    n_all = sail_port = port = E = EW = unplaceable = planned_over = canal_E = 0.0
    max_vc = None
    per_port = {}
    for a, x, x_plan in zip(alts, served, flows):
        if x <= 0:
            continue
        f = fair_port(a, x, days)
        per_port[a["name"]] = f
        if not f["placeable"]:
            unplaceable += f["ships"]
        else:
            n_all += f["ships"]
            sail_port += f["sail_port_days"]
            port += f["port_days"]
            E += f["E"]
            EW += f["EW"]
            if a.get("wait"):
                canal_E += f["E"]
        if a["congested"]:
            max_vc = f["offered_vc"] if max_vc is None else max(max_vc, f["offered_vc"])
            if (a["port_capacity"] * a["port_utilization"] + x_plan) / a["port_capacity"] > 1:
                planned_over += x_plan        # the plan itself sends these ships into a port above C_i
    all_ships = demand_per_day * days
    return {
        "travel_time_days": (sail_port + EW) / n_all if n_all else None,   # ALL placeable ships, queue wait included
        "port_time_days": port / n_all if n_all else None,
        "travel_time_no_queue_days": sail_port / n_all if n_all else None,
        "waiting_ships": E,
        "avg_wait_of_waiting_days": EW / E if E > 0 else 0.0,
        "total_waiting_ship_days": EW,
        "queued_share": E / all_ships if all_ships > 0 else 0.0,           # combined (kept for comparison)
        # split (9 Dec 2026): ships queued at receiving ports vs ships waiting at a closed canal (OPEN_ITEMS B24)
        "queued_at_ports_share": (E - canal_E) / all_ships if all_ships > 0 else 0.0,
        "waiting_at_canal_share": canal_E / all_ships if all_ships > 0 else 0.0,
        "planned_overload_share": planned_over / demand_per_day if demand_per_day > 0 else 0.0,
        "unplaceable_ships": unplaceable,
        "max_offered_vc": max_vc,
        "served_per_day": served,
        "per_port": per_port,
    }


def summary(ev, ndigits=3):
    """Rounded, JSON-friendly subset for results, prompts and the dashboard."""
    r = lambda x, d=ndigits: None if x is None else round(x, d)
    return {"basis": "fair evaluator at full capacity C_i (Newell queue, BPR v <= 1)",
            "travel_time_days": r(ev["travel_time_days"]), "port_time_days": r(ev["port_time_days"]),
            "waiting_ships": r(ev["waiting_ships"], 1), "avg_wait_of_waiting_days": r(ev["avg_wait_of_waiting_days"]),
            "queued_share": r(ev["queued_share"]), "planned_overload_share": r(ev["planned_overload_share"]),
            "max_offered_vc": r(ev["max_offered_vc"]), "unplaceable_ships": r(ev["unplaceable_ships"], 1)}
