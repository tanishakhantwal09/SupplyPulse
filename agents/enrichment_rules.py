"""The dataset enrichment rules, in one place (moved out of enrich_gdelt.py on 4 Dec 2026, unchanged).

enrich_gdelt.py runs the whole enrichment when it is imported, so its rules could not be reused. They now live here
and enrich_gdelt.py imports them; the simulator (agents/simulation.py) and the live feed use the same rules, so a
user-simulated event is built exactly like a dataset event. Every value keeps its ASSUMPTION label.
"""
import math

from agents.reference_data import ports, routes

EARTH_RADIUS_NM = 3440.065  # Earth radius in nautical miles (same value as agents/route_optimization_agent.py)

# ASSUMPTION: an event is linked to a port only within 800 nm; no source (BUILD_PLAN 5, irrelevant-news item).
MAX_EVENT_PORT_NM = 800

# ASSUMPTION: freight-rate impact (%) by severity, set by hand; no source. Used as freight_impact_pct.
FREIGHT_IMPACT = {
    'critical': {'min': 35, 'max': 65, 'mean': 48},
    'high':     {'min': 15, 'max': 35, 'mean': 24},
    'medium':   {'min': 5,  'max': 15, 'mean': 9},
    'low':      {'min': 1,  'max': 5,  'mean': 3},
}

# ASSUMPTION: event duration (hours) by severity, set by hand; no source. Still used for every event
# (agents/demand.py spreads the PortWatch demand over max(duration_days, 1)).
DURATION_MAP = {
    'critical': 144, 'high': 72, 'medium': 36, 'low': 12
}

# ASSUMPTION: vessels affected by port type and severity, set by hand; no source. Since 29 Nov 2026 the
# pipeline uses PortWatch demand instead (agents/demand.py); these counts remain only as the labelled
# FALLBACK for open-ocean bypass routes.
VESSELS_BY_PORT_TYPE = {
    'mega_hub':     {'critical': 350, 'high': 180, 'medium': 80,  'low': 25},
    'major_hub':    {'critical': 180, 'high': 90,  'medium': 40,  'low': 12},
    'regional_hub': {'critical': 80,  'high': 40,  'medium': 18,  'low': 6},
    'chokepoint':   {'critical': 500, 'high': 250, 'medium': 100, 'low': 30},
    'alternate_route': {'critical': 50, 'high': 25, 'medium': 10, 'low': 3},
}


def haversine_nm(lat1, lon1, lat2, lon2):
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_NM * math.asin(math.sqrt(a))


def find_nearest_port(lat, lon, max_nm=MAX_EVENT_PORT_NM):
    """(port, distance in nm) of the nearest of the 50 ports, or (None, None) if none is within max_nm."""
    nearest = None
    min_dist = float('inf')
    for port in ports():
        try:
            dist = haversine_nm(lat, lon, port['lat'], port['lon'])
            if dist < min_dist:
                min_dist = dist
                nearest = port
        except (KeyError, TypeError, ValueError):
            continue
    if nearest and min_dist <= max_nm:
        return nearest, round(min_dist, 1)
    return None, None


def find_affected_routes(port_id):
    return [route['route_id'] for route in routes() if port_id in route.get('key_ports', [])]


def find_affected_commodities(port_id, route_ids, ordered=False):
    """Up to 5 commodity terms of the port and its routes.

    The dataset (ordered=False) took the first 5 of a Python set, whose order changes between runs; that is kept
    exactly for the dataset script. ordered=True sorts them first, so a user simulation is reproducible."""
    affected = set()
    port = next((p for p in ports() if p['port_id'] == port_id), None)
    if port:
        affected.update(port.get('commodities', []))
    for route_id in route_ids:
        route = next((r for r in routes() if r['route_id'] == route_id), None)
        if route:
            affected.update(route.get('primary_commodities', []))
    return (sorted(affected) if ordered else list(affected))[:5]


def estimate_freight_impact(severity, num_mentions):
    base = FREIGHT_IMPACT.get(severity, FREIGHT_IMPACT['medium'])
    mention_multiplier = min(1.5, 1 + (num_mentions / 100))
    impact = base['mean'] * mention_multiplier
    return round(min(impact, base['max']), 2)


def estimate_vessels(port, severity):
    port_type = port.get('port_type', 'regional_hub')
    vessels = VESSELS_BY_PORT_TYPE.get(port_type, VESSELS_BY_PORT_TYPE['regional_hub'])
    return vessels.get(severity, 40)


def assign_severity(goldstein, tone, mentions):
    """ASSUMPTION: rule-based severity from the GDELT signal (BUILD_PLAN 5, irrelevant-news item)."""
    score = 0
    if goldstein <= -7:    score += 3
    elif goldstein <= -4:  score += 2
    elif goldstein <= -1:  score += 1
    if tone <= -8:         score += 2
    elif tone <= -4:       score += 1
    if mentions >= 50:     score += 2
    elif mentions >= 15:   score += 1
    if score >= 6:   return 'critical'
    elif score >= 4: return 'high'
    elif score >= 2: return 'medium'
    else:            return 'low'


def decision_fields(port, severity, affected_routes, freight_impact):
    """The dataset's decision_* columns for one severity label (added 8 Dec 2026 for the versioned dataset, B18).

    The same rules as enrich_gdelt.generate_agent_decision, without its random decision_estimated_cost_usd (dropped
    from the versioned files) and its retired confidence. ASSUMPTION: REROUTE and inventory reallocation if critical
    or high, delay if medium, financial alert if freight impact > 20 %; no source. make_dataset_v2.py checks that
    these rules reproduce every stored decision_* value when given the original severity label."""
    reroute = severity in ('critical', 'high')
    alt_port_name = None
    alt_ids = port.get('alternate_ports', [])
    if alt_ids:
        alt = next((p for p in ports() if p['port_id'] == alt_ids[0]), None)
        if alt:
            alt_port_name = alt['name']
    alt_route = None
    add_transit_days = 0
    primary = next((r for r in routes() if r['route_id'] == affected_routes[0]), None) if affected_routes else None
    if primary:
        alt_route_id = primary.get('alternate_route')
        if alt_route_id:
            alt_r = next((r for r in routes() if r['route_id'] == alt_route_id), None)
            if alt_r:
                alt_route = alt_r['name']
        if reroute:
            # defaults 20 / 30 days as in enrich_gdelt.py (ASSUMPTION; every route in routes.json has both fields)
            add_transit_days = max(0, primary.get('alternate_transit_days', 30) - primary.get('avg_transit_days', 20))
    return {
        "decision_reroute": reroute,
        "decision_alternate_port": alt_port_name,
        "decision_alternate_route": alt_route,
        "decision_transit_days_added": add_transit_days,
        "decision_inventory_realloc": reroute,
        "decision_financial_alert": freight_impact > 20,
        "decision_delay_recommended": severity == 'medium',
    }


def event_rule_fields(port, severity, num_mentions=0):
    """The rule-based fields of one event at `port` with `severity` (8 Dec 2026, B17).

    One helper for every event built outside the dataset: the user simulator (agents/simulation.py) and the live
    GDELT feed (experiments/live_demo.py). Same rules as enrich_gdelt.py built the dataset with, so a live or
    simulated event looks like a development-set row with the same severity:
      affected_routes       routes that call at the port (find_affected_routes)
      affected_commodities  the dataset rule, sorted so the result is reproducible (ordered=True)
      freight_impact_pct    estimate_freight_impact(severity, num_mentions) (event information; not costed)
      vessels_affected      port-type rule; used only as the labelled FALLBACK (the pipeline takes PortWatch demand)
      duration_hours        DURATION_MAP[severity]
      decision_*            decision_fields(...) (the dataset's rule-based columns; the pipeline does not read them)
    Every rule is an ASSUMPTION with no source, as in the dataset (docs/DATA_PIPELINE.md 6)."""
    routes_here = find_affected_routes(port['port_id'])
    freight = estimate_freight_impact(severity, num_mentions)
    return {
        "severity": severity,
        "affected_routes": routes_here,
        "affected_commodities": find_affected_commodities(port['port_id'], routes_here, ordered=True),
        "freight_impact_pct": freight,
        "vessels_affected": estimate_vessels(port, severity),
        "duration_hours": DURATION_MAP[severity],
        **decision_fields(port, severity, routes_here, freight),
    }
