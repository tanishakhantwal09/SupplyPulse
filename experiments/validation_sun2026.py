"""Validation of the Suez -> Cape rerouting against Sun R. et al. (2026) (method A, voyage level).

SupplyPulse's router only computes one diversion leg (Suez Canal -> Cape of Good Hope point), which is not
the extra length of an Asia-Europe voyage. This check therefore builds Singapore -> Rotterdam via Suez and via
the Cape from waypoints, with SupplyPulse's own distance (Haversine great circle), speed and CO2 model, and
compares RATIOS only (Cape / Suez), never absolute values:

  distance ratio  vs  Vaca-Cabrero et al. (2024) sea distances Singapore-Algeciras, Table 4, p. 10
                      (6,889.98 nm via Suez, 10,694.69 nm via the Cape), their "+49.1%" (p. 11, a different
                      voyage: Houston-Algeciras-Dubai) and "nearly 30% more distance" (Schøyen & Bråthen 2011,
                      cited in Sun et al. p. 2)
  time ratio      vs  Sun et al. Table 10, p. 13: round-trip time 114.02 d (Cape) / 91.28 d (Suez)
  CO2 ratio       vs  Sun et al. Table 10, p. 13: GHG per round trip 42,886 / 28,038 t CO2e

CO2 rows: (1) SupplyPulse as is (CO2 per nm does not depend on speed, so the CO2 ratio = the distance ratio);
(2) with a (v / v_ref)^2 speed correction: "For a cubic fuel consumption function, total fuel consumed (and hence
CO2 produced) is proportional to the square of the speed", Psaraftis & Kontovas (2014), Transportation Research
Part C 44, footnote 8, p. 26 of the peer-reviewed accepted manuscript (DTU Orbit). The same paper (section 2.2.1,
p. 4) warns that the cubic law may not be realistic for high-speed large container vessels.

Waypoints: ports.json coordinates plus coordinates from Wikidata (P625), saved in
data/waypoints/wikidata_waypoints.json with the fetch date and revision ids.
  A2 (MAIN RESULT, decision 29 Nov 2026) = sea-path waypoints: A1 plus Cap-Vert, Cape Finisterre and Ushant,
       so the great circles do not cut across West Africa, Spain and France.
  A1 (reported next to it) = the first agreed waypoints (Bab-el-Mandeb and Gibraltar added to ports.json points).

Time: our ratio is SAILING TIME ONLY; Sun's round trips include time in port, which is about the same on both
routes and therefore lowers their ratio. The two are not the same quantity.

Limitations (reported in the result): great circles are shorter than real sea routes; Sun's round trips include
time in port and both directions, which narrows their time ratio compared with sailing alone; the Suez Canal
point in ports.json is its northern entry, so the canal transit is not a separate leg.

Run:  python3 -m experiments.validation_sun2026 [--out-dir DIR]
"""
import argparse
import json

from agents import carbon
from agents import route_optimization_agent as route
from agents.reference_data import ROOT, port_by_name
from experiments import common

WAYPOINT_FILE = ROOT / "data" / "waypoints" / "wikidata_waypoints.json"
MAIN_VARIANT = "A2"   # sea-path waypoints (decision 29 Nov 2026); A1 is reported next to it

# Sun R. et al. (2026), Transportation Research Part A 203, 104737, Table 10, p. 13 (total averages).
SUN = {"round_trip_days": {"cape": 114.02, "suez": 91.28},
       "ghg_t_co2e": {"cape": 42886, "suez": 28038},
       "speed_knots": {"cape": 16.20, "suez": 15.28}}
# Vaca-Cabrero et al. (2024), Sustainability 16, 10433, Table 4, p. 10 (Scenario 3.1 / 3.2), nautical miles.
VACA_SINGAPORE_ALGECIRAS_NM = {"suez": 6889.98, "cape": 10694.69}
VACA_ALGECIRAS_ROTTERDAM_NM = 1353.17
VACA_PCT_P11 = 49.1          # p. 11, Houston-Algeciras-Dubai circumnavigating Africa (a different voyage)
SCHOYEN_BRATHEN_PCT = 30     # "nearly 30% more distance", Sun et al. p. 2, citing Schøyen & Bråthen (2011)

ROUTES = {
    # A1: only ports.json points + Bab-el-Mandeb and Gibraltar. The Cape route keeps Gibraltar as its one Atlantic
    # waypoint; without it, Cape -> Rotterdam would cut straight across Africa.
    "A1": {"suez": ["Port of Singapore", "Port of Colombo", "Bab-el-Mandeb", "Port of Jeddah",
                    "Suez Canal (Northern Entry)", "Port Said", "Strait of Gibraltar", "Port of Rotterdam"],
           "cape": ["Port of Singapore", "Cape of Good Hope Route", "Strait of Gibraltar", "Port of Rotterdam"],
           "cape_to_gibraltar": ["Port of Singapore", "Cape of Good Hope Route", "Strait of Gibraltar"]},
    # A2: + Cap-Vert, Cape Finisterre, Ushant. A Cape ship to Rotterdam does not enter Gibraltar, so Gibraltar is
    # used on the Cape side only for the Singapore -> Gibraltar comparison with Vaca-Cabrero.
    "A2": {"suez": ["Port of Singapore", "Port of Colombo", "Bab-el-Mandeb", "Port of Jeddah",
                    "Suez Canal (Northern Entry)", "Port Said", "Strait of Gibraltar", "Cape Finisterre", "Ushant",
                    "Port of Rotterdam"],
           "cape": ["Port of Singapore", "Cape of Good Hope Route", "Cap-Vert", "Cape Finisterre", "Ushant",
                    "Port of Rotterdam"],
           "cape_to_gibraltar": ["Port of Singapore", "Cape of Good Hope Route", "Cap-Vert", "Strait of Gibraltar"]},
}


def load_points():
    wp = json.load(open(WAYPOINT_FILE))
    pts = {n: (w["lat"], w["lon"]) for n, w in wp["waypoints"].items()}
    return pts, wp


def point(name, wikidata):
    if name in wikidata:
        return wikidata[name]
    p = port_by_name(name)
    if p is None:
        raise KeyError(name)
    return p["lat"], p["lon"]


def path_nm(names, wikidata, upto=None):
    pts = [point(n, wikidata) for n in names[: (names.index(upto) + 1) if upto else None]]
    return sum(route.haversine_nm(*a, *b) for a, b in zip(pts, pts[1:]))


def ratio(a, b):
    return a / b


def build():
    wikidata, wp_meta = load_points()
    v_sp = route.SAILING_SPEED_KNOTS
    sun_speed_ratio = SUN["speed_knots"]["cape"] / SUN["speed_knots"]["suez"]
    out = {"published": {
        "sun_round_trip_time_ratio": ratio(SUN["round_trip_days"]["cape"], SUN["round_trip_days"]["suez"]),
        "sun_ghg_ratio": ratio(SUN["ghg_t_co2e"]["cape"], SUN["ghg_t_co2e"]["suez"]),
        "sun_speed_ratio": sun_speed_ratio,
        "vaca_singapore_algeciras_ratio": ratio(VACA_SINGAPORE_ALGECIRAS_NM["cape"], VACA_SINGAPORE_ALGECIRAS_NM["suez"]),
        "vaca_p11_pct": VACA_PCT_P11, "schoyen_brathen_pct": SCHOYEN_BRATHEN_PCT},
        "waypoints_source": {"file": str(WAYPOINT_FILE.relative_to(ROOT)), "fetched_at_utc": wp_meta["fetched_at_utc"],
                             "points": wp_meta["waypoints"]},
        "main_variant": MAIN_VARIANT,
        "time_ratio_note": ("ours = sailing time only; Sun's round trips include time in port, which lowers "
                            "their ratio"),
        "variants": {}}
    for var, r in ROUTES.items():
        d = {k: path_nm(r[k], wikidata) for k in ("suez", "cape")}
        d_gib = {"suez": path_nm(r["suez"], wikidata, upto="Strait of Gibraltar"),
                 "cape": path_nm(r["cape_to_gibraltar"], wikidata)}
        d_ratio = d["cape"] / d["suez"]
        co2 = {k: d[k] * carbon.CO2_KG_PER_NM / 1000 for k in d}           # t CO2 per ship, one way
        out["variants"][var] = {
            "waypoints": r,
            "distance_nm": d,
            "distance_ratio": d_ratio,
            "singapore_gibraltar_nm": d_gib,
            "singapore_gibraltar_vs_vaca": {k: d_gib[k] / VACA_SINGAPORE_ALGECIRAS_NM[k] for k in d_gib},
            "gibraltar_rotterdam_nm": d["suez"] - d_gib["suez"],
            "gibraltar_rotterdam_vs_vaca": (d["suez"] - d_gib["suez"]) / VACA_ALGECIRAS_ROTTERDAM_NM,
            "time_ratio_supplypulse_speed": d_ratio,                          # same speed both ways
            "time_ratio_sun_speeds": (d["cape"] / SUN["speed_knots"]["cape"]) / (d["suez"] / SUN["speed_knots"]["suez"]),
            "sailing_days_supplypulse_speed": {k: d[k] / (v_sp * 24) for k in d},
            "co2_t_per_ship_one_way": co2,
            "co2_ratio_supplypulse": co2["cape"] / co2["suez"],
            "co2_ratio_speed_corrected": d_ratio * sun_speed_ratio ** 2,      # Psaraftis & Kontovas (2014), fn 8
        }
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out-dir", default=None)
    args = p.parse_args(argv)
    common.capture_git_state()   # git state at the START of the run
    res = build()
    pub = res["published"]
    print(f"Sun: time ratio {pub['sun_round_trip_time_ratio']:.3f}, GHG ratio {pub['sun_ghg_ratio']:.3f}; "
          f"Vaca Singapore-Algeciras ratio {pub['vaca_singapore_algeciras_ratio']:.3f}")
    for var in sorted(res["variants"], key=lambda k: k != MAIN_VARIANT):
        v = res["variants"][var]
        print(f"{var}{' (main)' if var == MAIN_VARIANT else ''}: Suez {v['distance_nm']['suez']:,.0f} nm, Cape {v['distance_nm']['cape']:,.0f} nm, ratio {v['distance_ratio']:.3f}; "
              f"Sing-Gib vs Vaca {v['singapore_gibraltar_vs_vaca']['suez']:.3f} / {v['singapore_gibraltar_vs_vaca']['cape']:.3f}; "
              f"Gib-Rtm vs Vaca {v['gibraltar_rotterdam_vs_vaca']:.3f}; time ratio (Sun speeds) {v['time_ratio_sun_speeds']:.3f}; "
              f"CO2 ratio {v['co2_ratio_supplypulse']:.3f}, speed-corrected {v['co2_ratio_speed_corrected']:.3f}")
    path = common.write_result("validation_sun2026", res, {
        "enforce_gate": False, "gate_role": "not used: one fixed voyage", "dataset_split": "none",
        "method": "A: voyage-level waypoints, ratios only", "sailing_speed_knots": route.SAILING_SPEED_KNOTS,
        "co2_kg_per_nm": carbon.CO2_KG_PER_NM,
        "speed_correction": "(v / v_ref)^2, Psaraftis & Kontovas (2014) TR-C 44, footnote 8, p. 26 (accepted manuscript)",
    }, out_dir=args.out_dir)
    print(f"written: {path}")
    return res


if __name__ == "__main__":
    main()
