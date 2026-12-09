"""Port capacity C_i and static utilisation from IMF PortWatch observed daily port calls.

Source: IMF PortWatch, Daily_Ports_Data, accessed 29 Nov 2026 (portwatch.imf.org; ArcGIS FeatureServer
Daily_Ports_Data, field `portcalls`). The 12-month snapshot used here is saved in the repository
(SNAPSHOT_FILE, written by fetch_portwatch_snapshot.py), so results can be reproduced without re-fetching.

Units and meaning (BUILD_PLAN 5):
  - Capacity is in VESSEL CALLS PER DAY, all vessel types that PortWatch counts (cargo + tanker),
    NOT in TEU.
  - C_i = the CAPACITY_PERCENTILE-th percentile of daily port calls over the window. The 95th percentile
    is the highest level the port regularly handled, NOT a true physical maximum.
  - Static utilisation = 12-month mean daily calls / C_i.
  - Zero-call days are missing data: left out of the mean and the percentile, and counted per port.
  - Suez, Panama and Malacca (since 29 Nov 2026): the same rule on PortWatch Daily_Chokepoints_Data daily
    transits (field n_total), same window, zero days missing (CHOKEPOINT_IDS). The open-ocean bypass routes
    (Cape of Good Hope, Lombok, Cape Horn) stay uncongested and keep their unused hand-set values.

This replaces the old rule vessel_capacity = max(20, round(annual_teu_millions * 2.5)).
"""
import gzip
import json
import math
from contextlib import contextmanager

from agents.reference_data import ROOT

SNAPSHOT_FILE = ROOT / "data" / "portwatch" / "daily_ports_2025-11-21_2026-11-20.json.gz"
SOURCE = "IMF PortWatch, Daily_Ports_Data, accessed 29 Nov 2026"
CHOKEPOINT_SNAPSHOT_FILE = ROOT / "data" / "portwatch" / "daily_chokepoints_2025-11-21_2026-11-20.json.gz"
CHOKEPOINT_SOURCE = "IMF PortWatch, Daily_Chokepoints_Data, accessed 29 Nov 2026"
CHOKEPOINT_FIELD = "n_total"   # daily transits, all vessel types
WINDOW = ("2025-11-21", "2026-11-20")   # the last 12 months available on 29 Nov 2026 (365 days)
# User decision, 29 Nov 2026: p95 main, p90 and p99 as sensitivity runs.
CAPACITY_PERCENTILE = 95
SENSITIVITY_PERCENTILES = (90, 99)

# SupplyPulse cargo port -> the IMF PortWatch port ids that together make up that port.
# Verified 29 Nov 2026 against the live Daily_Ports_Data service with `portname LIKE '%term%'` queries,
# checked by name and country (PortWatch names in the comments). The 6 canals, straits and bypass
# routes are not PortWatch ports and are not listed.
PORTWATCH_IDS = {
    "Port of Shanghai":                ["port1188"],                          # Shanghai
    "Port of Singapore":               ["port1201"],                          # Singapore
    "Port of Ningbo-Zhoushan":         ["port824", "port1429"],               # Ningbo + Zhoushan
    "Port of Shenzhen":                ["port1189", "port1414", "port242"],   # Shekou (Shenzhen) + Yantian + Chiwan
    "Port of Guangzhou":               ["port425", "port2401"],               # Guangzhou (Nansha) + Guangzhou (Huangpu);
                                                                              # not the Nansha LNG terminal (port2483)
    "Port of Busan":                   ["port1065"],                          # Busan
    "Port of Tokyo-Yokohama":          ["port1305", "port1417"],              # Tokyo + Yokohama
    "Port of Osaka-Kobe":              ["port862", "port581"],                # Osaka + Kobe
    "Port of Tanjung Pelepas":         ["port1269"],                          # Tanjung Pelepas
    "Port Klang":                      ["port960"],                           # Port Klang
    "Port of Ho Chi Minh":             ["port1291", "port903"],               # Saigon + Cai Mep (Cai Mep lies in Ba Ria-Vung
                                                                              # Tau province; included by user decision)
    "Port of Laem Chabang":            ["port1197"],                          # Laem Chabang
    "Port of Jakarta (Tanjung Priok)": ["port514"],                           # Tanjung Priok
    "Port of Mumbai (JNPT)":           ["port776"],                           # Mumbai-Jawaharlal Nehru (Nhava Sheva)
    "Port of Mundra":                  ["port777"],                           # Mundra
    "Port of Colombo":                 ["port254"],                           # Colombo
    "Port of Jebel Ali (Dubai)":       ["port744"],                           # Jebel Ali
    "Port of Salalah":                 ["port746"],                           # Salalah
    "Port of Jeddah":                  ["port518"],                           # Jeddah
    "Port Said":                       ["port192"],                           # Port Said
    "Port of Rotterdam":               ["port1114"],                          # Rotterdam
    "Port of Antwerp-Bruges":          ["port57", "port1424"],                # Antwerp + Zeebrugge
    "Port of Hamburg":                 ["port446"],                           # Hamburg
    "Port of Felixstowe":              ["port343"],                           # Felixstowe
    "Port of Southampton":             ["port1216"],                          # Southampton
    "Port of Barcelona":               ["port118"],                           # Barcelona
    "Port of Valencia":                ["port1348"],                          # Valencia
    "Port of Genoa":                   ["port387"],                           # Genova
    # PortWatch has ONE entry for both, port664 "Los Angeles-Long Beach". Its calls are split between the
    # two ports by annual TEU (ASSUMPTION: no per-port call counts are available).
    "Port of Los Angeles":             ["port664"],
    "Port of Long Beach":              ["port664"],
    "Port of Seattle-Tacoma":          ["port1248", "port1175"],              # Tacoma + Seattle
    "Port of New York-New Jersey":     ["port815"],                           # New York-New Jersey
    "Port of Savannah":                ["port1170"],                          # Savannah
    "Port of Houston":                 ["port481"],                           # Houston (US-TX)
    "Port of Vancouver":               ["port1350"],                          # Vancouver (CAN)
    "Port of Santos":                  ["port1160"],                          # Santos
    "Port of Callao":                  ["port1045"],                          # Callao
    "Port of Colon":                   ["port1035"],                          # Colon
    "Port of Durban":                  ["port311"],                           # Durban
    "Port of Cape Town":               ["port215"],                           # Cape Town
    "Port of Lagos (Apapa)":           ["port626"],                           # Lagos
    "Port of Melbourne":               ["port729"],                           # Melbourne
    "Port of Sydney (Botany)":         ["port161"],                           # Port Botany (port1243 "Sydney" has no calls)
    "Port of Brisbane":                ["port174"],                           # Brisbane
}


# SupplyPulse canal/strait -> IMF PortWatch chokepoint id (Daily_Chokepoints_Data; names checked 29 Nov 2026).
# Capacity C_i = p95 of daily transits, static utilisation = mean / p95, demand = mean x closure share
# (decision 29 Nov 2026). Lombok and the Cape of Good Hope stay uncongested open-ocean bypass routes and are not
# mapped; Cape Horn has no PortWatch chokepoint entry (the Magellan Strait is a different passage).
CHOKEPOINT_IDS = {
    "Suez Canal (Northern Entry)": "chokepoint1",   # Suez Canal
    "Panama Canal":                "chokepoint2",   # Panama Canal
    "Strait of Malacca":           "chokepoint5",   # Malacca Strait
}


# Canal capacity SENSITIVITY (protocol of 9 Dec 2026, docs/EXPERIMENTS.md "Case studies: protocol"): the canal's
# stated capacity, in transits per day, instead of p95 (the observed busy level, not a physical capacity).
CANAL_STATED_CAPACITY = {
    # Suez Canal Authority 2015 New Suez Canal target "97 ships per day by 2023" (up from 49); secondary sources
    # (time.com/3979867/egypt-new-suez; gcaptain.com/drewry-new-suez-canal-targets-ambitious); a target, not a limit.
    "Suez Canal (Northern Entry)": 97.0,
    # Normal operation, 36 transits per day, ACP deputy administrator via Reuters (seatrade-maritime.com,
    # "Panama Canal increases capacity to 34 daily slots"); secondary source, no ACP advisory states it as capacity.
    "Panama Canal": 36.0,
    # No canal-authority figure (open strait). Maritime Institute of Malaysia, 122,640 vessels/year = 336/day
    # (conference presentation, not peer reviewed; RSIS commentary 3 Dec 2009).
    "Strait of Malacca": 122640 / 365,
}


@contextmanager
def stated_canal_capacity():
    """Sensitivity run: each canal's capacity C = its stated capacity, with its usual traffic L (= utilisation x C)
    kept the same, in the loaded reference data (ports.json in memory; restored afterwards)."""
    from agents.reference_data import ports
    saved = {}
    for p in ports():
        if p["name"] in CANAL_STATED_CAPACITY:
            saved[p["name"]] = (p["vessel_capacity"], p["current_utilization"])
            load = p["vessel_capacity"] * p["current_utilization"]
            p["vessel_capacity"] = CANAL_STATED_CAPACITY[p["name"]]
            p["current_utilization"] = load / p["vessel_capacity"]
    try:
        yield {n: CANAL_STATED_CAPACITY[n] for n in saved}
    finally:
        for p in ports():
            if p["name"] in saved:
                p["vessel_capacity"], p["current_utilization"] = saved[p["name"]]


def canal_room():
    """{canal: {C, L, mu = C - L}} for the capacities currently loaded (ships per day)."""
    from agents.reference_data import ports
    out = {}
    for p in ports():
        if p["name"] in CHOKEPOINT_IDS:
            C, L = p["vessel_capacity"], p["vessel_capacity"] * p["current_utilization"]
            out[p["name"]] = {"C": round(C, 3), "L": round(L, 3), "mu": round(C - L, 3)}
    return out


def all_ids():
    return sorted({pid for ids in PORTWATCH_IDS.values() for pid in ids})


def percentile(values, q):
    """Linear-interpolation percentile (numpy's default method)."""
    v = sorted(values)
    if not v:
        raise ValueError("no values")
    k = (len(v) - 1) * q / 100
    f, c = math.floor(k), math.ceil(k)
    return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)


def load_snapshot(path=SNAPSHOT_FILE):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def shares(port_records):
    """Share of a PortWatch id's calls given to each SupplyPulse port.

    1.0 unless several SupplyPulse ports share one id (Los Angeles and Long Beach); then the calls
    are split by annual TEU (ASSUMPTION)."""
    teu = {p["name"]: p.get("annual_teu_millions", 0) for p in port_records}
    out = {}
    for name, ids in PORTWATCH_IDS.items():
        sharing = [n for n, other in PORTWATCH_IDS.items() if set(other) & set(ids)]
        total = sum(teu.get(n, 0) for n in sharing)
        out[name] = teu.get(name, 0) / total if len(sharing) > 1 and total > 0 else 1.0
    return out


def daily_calls(snapshot, name, share=1.0):
    """{date: port calls} for one SupplyPulse port: its PortWatch ids summed, times its share."""
    by_date = {}
    for pid in PORTWATCH_IDS[name]:
        for date, calls in snapshot["ports"][pid]["daily"]:
            by_date[date] = by_date.get(date, 0) + (calls or 0)
    return {d: c * share for d, c in by_date.items()}


def observed_calls(snapshot, name, share=1.0):
    """(daily calls on days with at least one call, number of zero-call days) for one SupplyPulse port.

    Zero-call days are treated as MISSING data, not as days without traffic (decision 29 Nov 2026), so they
    are left out of the mean and the percentile and counted separately. A day is zero when the port's
    total over all its PortWatch ids is 0."""
    calls = list(daily_calls(snapshot, name, share).values())
    observed = [c for c in calls if c > 0]
    return observed, len(calls) - len(observed)


def capacity_table(snapshot, port_records, q=CAPACITY_PERCENTILE):
    """{port name: capacity, utilisation and the inputs behind them} for every PortWatch-mapped port."""
    sh = shares(port_records)
    table = {}
    for name in PORTWATCH_IDS:
        calls, zero_days = observed_calls(snapshot, name, sh[name])
        cap = percentile(calls, q)
        if cap <= 0:
            raise ValueError(f"{name}: percentile {q} of daily port calls is 0; check the PortWatch mapping")
        mean = sum(calls) / len(calls)
        table[name] = {"vessel_capacity": round(cap, 2), "current_utilization": round(mean / cap, 3),
                       "mean_daily_calls": round(mean, 2), "days_used": len(calls), "zero_call_days": zero_days,
                       "percentile": q, "portwatch_ids": PORTWATCH_IDS[name], "share_of_ids": round(sh[name], 4)}
    return table


def load_chokepoint_snapshot(path=CHOKEPOINT_SNAPSHOT_FILE):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def observed_transits(snapshot, name):
    """(daily transits on days with at least one transit, number of zero days) for one canal/strait."""
    calls = [c or 0 for _, c in snapshot["chokepoints"][CHOKEPOINT_IDS[name]]["daily"]]
    observed = [c for c in calls if c > 0]
    return observed, len(calls) - len(observed)


def chokepoint_table(snapshot, q=CAPACITY_PERCENTILE):
    """{canal/strait: capacity, utilisation and inputs} from PortWatch daily transits (zero days missing)."""
    table = {}
    for name, pid in CHOKEPOINT_IDS.items():
        calls, zero_days = observed_transits(snapshot, name)
        cap = percentile(calls, q)
        mean = sum(calls) / len(calls)
        table[name] = {"vessel_capacity": round(cap, 2), "current_utilization": round(mean / cap, 3),
                       "mean_daily_calls": round(mean, 2), "days_used": len(calls), "zero_call_days": zero_days,
                       "percentile": q, "portwatch_ids": [pid], "share_of_ids": 1.0}
    return table


def apply_percentile(q):
    """Sensitivity runs only: recompute capacity and static utilisation of the cargo ports at
    percentile q, in the loaded reference data (ports.json in memory; the file is not changed)."""
    from agents.reference_data import ports
    records = ports()
    table = {**capacity_table(load_snapshot(), records, q), **chokepoint_table(load_chokepoint_snapshot(), q)}
    for p in records:
        if p["name"] in table:
            p["vessel_capacity"] = table[p["name"]]["vessel_capacity"]
            p["current_utilization"] = table[p["name"]]["current_utilization"]
    return table
