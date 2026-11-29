"""IMF PortWatch client: live port utilisation with a static fallback.

Source: IMF PortWatch (2023), portwatch.imf.org, Daily_Ports_Data service
(satellite AIS-derived daily port calls).

Utilisation = trailing 7-day average daily port calls (summed over the port's PortWatch ids) /
vessel_capacity from ports.json, which is the 95th percentile of the same port calls over 12 months
(agents/port_capacity.py). Both are vessel calls per day, all vessel types, not TEU.

Returned source labels:
  'portwatch_live'   fetched from the API in this call
  'portwatch_cache'  a cached API value up to CACHE_MAX_AGE_DAYS old
  'static'           the static current_utilization in ports.json
"""
import json
import os
import time
from datetime import datetime, timedelta

import requests

from agents.port_capacity import PORTWATCH_IDS
from agents.reference_data import REFERENCE_DIR, ports

PORTWATCH_BASE_URL = (
    "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services/"
    "Daily_Ports_Data/FeatureServer/0/query"
)
CACHE_FILE = REFERENCE_DIR / "portwatch_cache.json"
CACHE_MAX_AGE_DAYS = 7      # ASSUMPTION: PortWatch updates daily; a week-old value is still usable.
TRAILING_DAYS = 7           # ASSUMPTION: 7-day average smooths day-to-day noise.
REQUEST_TIMEOUT_SECONDS = 10  # ASSUMPTION

# Port name (as in ports.json) -> the IMF PortWatch port ids that make up that port. One mapping for
# capacity and live utilisation: agents/port_capacity.py (verified 29 Nov 2026). The 6 canals, straits
# and bypass routes are not PortWatch ports, so they use the static value.
PORT_NAME_MAP = PORTWATCH_IDS


def _capacity_for(port_name):
    """Daily vessel capacity used to normalise PortWatch calls.

    When several SupplyPulse ports share a PortWatch id (Los Angeles and Long Beach), their
    capacities are summed, so the shared calls are not counted twice.
    """
    ids = PORT_NAME_MAP.get(port_name)
    if not ids:
        return 0
    sharing = [n for n, other in PORT_NAME_MAP.items() if set(other) & set(ids)]
    caps = {p["name"]: p.get("vessel_capacity", 0) for p in ports()}
    return sum(caps.get(n, 0) for n in sharing)


def load_cache():
    try:
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE) as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_cache(cache):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        with open(CACHE_FILE, "w") as f:
            json.dump(cache, f, indent=2)
    except Exception:
        pass


def fetch_portwatch_utilization(port_name):
    """Return (utilisation, source) or (None, None) when no live data is available."""
    cache = load_cache()
    cache_key = port_name.lower().replace(" ", "_")
    ids = PORT_NAME_MAP.get(port_name)
    capacity = _capacity_for(port_name)
    if not ids or not capacity:
        return None, None
    port_id = ",".join(ids)

    cached = cache.get(cache_key)
    if cached and cached.get("portid") == port_id and cached.get("capacity_used") == capacity:
        try:
            if datetime.now() - datetime.fromisoformat(cached["timestamp"]) < timedelta(days=CACHE_MAX_AGE_DAYS):
                return cached["utilization"], "portwatch_cache"
        except (KeyError, ValueError):
            pass

    try:
        id_list = ", ".join(f"'{i}'" for i in ids)
        params = {
            "where": f"portid IN ({id_list})",
            "outFields": "portid,portname,portcalls,date",
            "orderByFields": "date DESC",
            "resultRecordCount": (TRAILING_DAYS + 3) * len(ids),  # a few spare days in case one id lags
            "f": "json",
        }
        response = requests.get(PORTWATCH_BASE_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code == 200:
            features = response.json().get("features", [])
            if features:
                daily_calls = _calls_by_date(features, len(ids))
                if not daily_calls:
                    return None, None
                avg_daily_calls = sum(daily_calls) / len(daily_calls)
                utilization = round(avg_daily_calls / capacity, 3)
                cache[cache_key] = {
                    "utilization": utilization,
                    "timestamp": datetime.now().isoformat(),
                    "source": "portwatch_live",
                    "portid": port_id,
                    "capacity_used": capacity,
                    "avg_daily_calls": round(avg_daily_calls, 1),
                    "sample_days": len(daily_calls),
                    "port_name": port_name,
                }
                save_cache(cache)
                return utilization, "portwatch_live"
    except Exception as e:  # network down, bad JSON, ...
        print(f"  [PortWatch API] Could not fetch {port_name}: {e}")
    return None, None


def _calls_by_date(features, n_ids):
    """Total calls per date over a port's ids, for the latest TRAILING_DAYS dates that have all ids."""
    by_date = {}
    for f in features:
        a = f["attributes"]
        calls, seen = by_date.get(a["date"], (0, 0))
        by_date[a["date"]] = (calls + (a.get("portcalls", 0) or 0), seen + 1)
    complete = sorted((d for d, (_, seen) in by_date.items() if seen == n_ids), reverse=True)
    return [by_date[d][0] for d in complete[:TRAILING_DAYS]]


def get_port_utilization(port_name, static_utilization):
    """Return (utilisation, source). Falls back to the static value when PortWatch is unavailable."""
    from agents.llm_utils import static_util

    if not static_util():
        live, source = fetch_portwatch_utilization(port_name)
        if live is not None:
            return live, source
    return static_utilization, "static"


if __name__ == "__main__":
    for name in ["Port of Singapore", "Port of Long Beach", "Suez Canal (Northern Entry)"]:
        start = time.time()
        print(name, fetch_portwatch_utilization(name), f"({time.time() - start:.2f}s)")
