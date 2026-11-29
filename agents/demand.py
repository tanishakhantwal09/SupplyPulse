"""Diverted ships per day from IMF PortWatch observed port calls (decision 29 Nov 2026).

  diverted ships per day = mean daily PortWatch port calls of the disrupted port x closure share
  ships over the event   = ships per day x max(duration_days, 1)

- Same data and unit as the capacity C_i (agents/port_capacity.py): vessel calls per day, all vessel types
  (cargo + tanker), 12-month snapshot 21 Nov 2025 - 20 Nov 2026 (IMF PortWatch, Daily_Ports_Data, accessed
  29 Nov 2026). Zero-call days are missing data and are left out of the mean.
- Closure share is a SCENARIO PARAMETER, not tied to severity: main run 1.0 (full closure), sensitivity 0.5
  and 0.25. ASSUMPTION: no source for how much of a port's traffic a given event diverts.
- Duration still comes from the dataset's severity rule (enrich_gdelt.py DURATION_MAP; ASSUMPTION).
- Suez, Panama and Malacca (since 29 Nov 2026): mean daily TRANSITS from IMF PortWatch Daily_Chokepoints_Data
  (same window, zero days missing) x closure share.
- The open-ocean bypass routes (Cape of Good Hope, Lombok, Cape Horn) have no PortWatch mapping used here, so
  their demand falls back to the dataset's severity-rule vessel count, labelled FALLBACK in the result.
"""
from functools import lru_cache

from agents import port_capacity
from agents.reference_data import ports

CLOSURE_SHARE = 1.0                      # main run: full closure (scenario parameter)
SENSITIVITY_CLOSURE_SHARES = (0.5, 0.25)
MIN_EVENT_DAYS = 1.0                     # same rule as route_optimization_agent.ships_per_day
PORTWATCH = "portwatch_mean_calls"
FALLBACK = "severity_rule_fallback"


@lru_cache(maxsize=None)
def _calls_table():
    snap = port_capacity.load_snapshot()
    sh = port_capacity.shares(ports())
    out = {}
    for name in port_capacity.PORTWATCH_IDS:
        calls, zero_days = port_capacity.observed_calls(snap, name, sh[name])
        out[name] = {"mean_daily_calls": sum(calls) / len(calls), "days_used": len(calls), "zero_call_days": zero_days,
                     "source_dataset": port_capacity.SOURCE}
    choke = port_capacity.load_chokepoint_snapshot()
    for name in port_capacity.CHOKEPOINT_IDS:
        calls, zero_days = port_capacity.observed_transits(choke, name)
        out[name] = {"mean_daily_calls": sum(calls) / len(calls), "days_used": len(calls), "zero_call_days": zero_days,
                     "source_dataset": port_capacity.CHOKEPOINT_SOURCE}
    return out


def zero_call_days():
    """{port: number of zero-call days left out as missing data}."""
    return {n: v["zero_call_days"] for n, v in _calls_table().items()}


def diverted_demand(port_name, duration_hours, closure_share=None, fallback_vessels=None):
    """Ships diverted over the event, ships per day and where the number comes from."""
    share = CLOSURE_SHARE if closure_share is None else float(closure_share)
    if not 0 < share <= 1:
        raise ValueError(f"closure share must be in (0, 1], got {share}")
    days = max(float(duration_hours or 0) / 24.0, MIN_EVENT_DAYS)
    row = _calls_table().get(port_name)
    if row is None:
        if fallback_vessels is None:
            raise ValueError(f"{port_name}: no PortWatch port mapping and no fallback vessel count")
        return {"vessels": int(fallback_vessels), "ships_per_day": int(fallback_vessels) / days, "source": FALLBACK,
                "closure_share": None, "mean_daily_calls": None, "zero_call_days": None,
                "note": ("FALLBACK: no PortWatch mapping (open-ocean bypass route: Cape of Good Hope, Lombok, Cape Horn); "
                         "dataset severity-rule vessel count used")}
    per_day = row["mean_daily_calls"] * share
    return {"vessels": int(round(per_day * days)), "ships_per_day": per_day, "source": PORTWATCH,
            "closure_share": share, "mean_daily_calls": round(row["mean_daily_calls"], 2),
            "days_used": row["days_used"], "zero_call_days": row["zero_call_days"],
            "note": f"{row['source_dataset']}; zero-call days left out as missing data"}


def apply_to_event(event, closure_share=None):
    """Copy of the event with vessels_affected replaced by the PortWatch demand.

    The dataset's own count is kept as dataset_vessels_affected; event['closure_share'] (if present)
    overrides the default closure share."""
    share = event.get("closure_share", closure_share)
    d = diverted_demand(event["nearest_port_name"], event.get("duration_hours"), share,
                        fallback_vessels=event.get("vessels_affected"))
    return {**event, "dataset_vessels_affected": event.get("vessels_affected"), "vessels_affected": d["vessels"],
            "demand": d}
