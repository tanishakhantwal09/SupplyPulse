"""User-simulated disruption events (Stage 4, POST /simulate): same rules as the dataset enrichment.

A user picks a port, a severity and a closure share. The event is built with agents/enrichment_rules.py, exactly as
enrich_gdelt.py built dataset events, except that there is no news signal: a user simulation is a manual scenario
(data_source USER_SIMULATION), so the signal gate is shown as "not applicable" and never blocks the run.

- duration: DURATION_MAP[severity] (ASSUMPTION, as in the dataset)
- freight_impact_pct: estimate_freight_impact(severity, 0 mentions) = the severity's mean (event information only;
  it is not costed since 1 Dec 2026)
- affected routes: routes that call at the port; affected commodities: the dataset rule, sorted for reproducibility
- vessels_affected: the dataset's port-type rule, used only as the labelled FALLBACK for open-ocean bypass routes;
  every other location gets its demand from IMF PortWatch (agents/demand.py)
"""
from datetime import datetime, timezone

from agents import enrichment_rules as rules
from agents.confidence import USER_SIMULATION
from agents.reference_data import port_by_id

SEVERITIES = tuple(rules.DURATION_MAP)          # critical, high, medium, low


class SimulationError(ValueError):
    """Bad input for a simulated event (unknown port, severity or closure share)."""


def build_event(port_id, severity, closure_share=1.0, now=None):
    port = port_by_id(port_id)
    if port is None:
        raise SimulationError(f"unknown port id {port_id!r}")
    severity = str(severity).lower()
    if severity not in SEVERITIES:
        raise SimulationError(f"severity must be one of {', '.join(SEVERITIES)}")
    try:
        share = float(closure_share)
    except (TypeError, ValueError):
        raise SimulationError("closure share must be a number in (0, 1]") from None
    if not 0 < share <= 1:
        raise SimulationError("closure share must be in (0, 1]")
    now = now or datetime.now(timezone.utc)
    routes_here = rules.find_affected_routes(port["port_id"])
    return {
        "event_id": f"SIM-{port['port_id']}-{severity}-{now.strftime('%Y%m%dT%H%M%S')}",
        "event_date": now.date().isoformat(),
        "data_source": USER_SIMULATION,
        "event_location": f"{port['name']} (user simulation)",
        "nearest_port_id": port["port_id"],
        "nearest_port_name": port["name"],
        "nearest_port_country": port.get("country"),
        "port_type": port.get("port_type"),
        "port_strategic_importance": port.get("strategic_importance"),
        "distance_to_port_nm": 0.0,
        "severity": severity,
        "affected_routes": routes_here,
        "affected_commodities": rules.find_affected_commodities(port["port_id"], routes_here, ordered=True),
        "freight_impact_pct": rules.estimate_freight_impact(severity, 0),
        "vessels_affected": rules.estimate_vessels(port, severity),
        "duration_hours": rules.DURATION_MAP[severity],
        "closure_share": share,
        # No news signal for a user simulation: the gate is not applicable (it is never enforced for manual runs).
        "num_mentions": None, "goldstein_scale": None, "avg_tone": None, "source_url": None,
    }
