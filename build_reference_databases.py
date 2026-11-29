import json
import os
import pandas as pd

os.makedirs("dataset/reference", exist_ok=True)

# ── DATABASE 1: MAJOR WORLD PORTS ─────────────────────────────────────────────
# 50 major ports covering all global trade corridors
# Data: real port coordinates, country, annual TEU capacity, port type
# ASSUMPTION: annual_teu_millions: the source and year of these TEU figures were not
#   recorded when this database was built; they must be checked against a dated
#   published source before any capacity-based result is reported (BUILD_PLAN 5).
# ASSUMPTION: each port's 'commodities' tags were typed by hand, with no source. They decide
#   which ports can take reallocated cargo (agents/inventory_agent.py, port_handles).

ports = [
    # EAST ASIA
    {"port_id": "P001", "name": "Port of Shanghai", "country": "China", "country_code": "CHN",
     "lat": 31.2304, "lon": 121.4737, "region": "East Asia",
     "annual_teu_millions": 47.3, "port_type": "mega_hub",
     "commodities": ["electronics", "textiles", "machinery", "consumer_goods", "chemicals"],
     "strategic_importance": "critical",
     "alternate_ports": ["P002", "P004", "P006"]},

    {"port_id": "P002", "name": "Port of Singapore", "country": "Singapore", "country_code": "SGP",
     "lat": 1.2897, "lon": 103.8501, "region": "Southeast Asia",
     "annual_teu_millions": 37.5, "port_type": "mega_hub",
     "commodities": ["electronics", "oil", "chemicals", "machinery", "consumer_goods"],
     "strategic_importance": "critical",
     "alternate_ports": ["P011", "P012", "P013"]},

    {"port_id": "P003", "name": "Port of Ningbo-Zhoushan", "country": "China", "country_code": "CHN",
     "lat": 29.8683, "lon": 121.5440, "region": "East Asia",
     "annual_teu_millions": 33.4, "port_type": "mega_hub",
     "commodities": ["electronics", "machinery", "chemicals", "steel", "textiles"],
     "strategic_importance": "critical",
     "alternate_ports": ["P001", "P004", "P006"]},

    {"port_id": "P004", "name": "Port of Shenzhen", "country": "China", "country_code": "CHN",
     "lat": 22.5431, "lon": 114.0579, "region": "East Asia",
     "annual_teu_millions": 28.8, "port_type": "mega_hub",
     "commodities": ["electronics", "semiconductors", "consumer_goods", "textiles"],
     "strategic_importance": "critical",
     "alternate_ports": ["P005", "P001", "P002"]},

    {"port_id": "P005", "name": "Port of Guangzhou", "country": "China", "country_code": "CHN",
     "lat": 23.1291, "lon": 113.2644, "region": "East Asia",
     "annual_teu_millions": 24.6, "port_type": "major_hub",
     "commodities": ["consumer_goods", "electronics", "textiles", "machinery"],
     "strategic_importance": "high",
     "alternate_ports": ["P004", "P001", "P002"]},

    {"port_id": "P006", "name": "Port of Busan", "country": "South Korea", "country_code": "KOR",
     "lat": 35.1796, "lon": 129.0756, "region": "East Asia",
     "annual_teu_millions": 22.7, "port_type": "mega_hub",
     "commodities": ["electronics", "automobiles", "steel", "machinery", "chemicals"],
     "strategic_importance": "critical",
     "alternate_ports": ["P007", "P001", "P002"]},

    {"port_id": "P007", "name": "Port of Tokyo-Yokohama", "country": "Japan", "country_code": "JPN",
     "lat": 35.4437, "lon": 139.6380, "region": "East Asia",
     "annual_teu_millions": 18.3, "port_type": "major_hub",
     "commodities": ["automobiles", "electronics", "machinery", "chemicals"],
     "strategic_importance": "high",
     "alternate_ports": ["P008", "P006", "P002"]},

    {"port_id": "P008", "name": "Port of Osaka-Kobe", "country": "Japan", "country_code": "JPN",
     "lat": 34.6937, "lon": 135.5023, "region": "East Asia",
     "annual_teu_millions": 14.2, "port_type": "major_hub",
     "commodities": ["automobiles", "machinery", "electronics", "steel"],
     "strategic_importance": "high",
     "alternate_ports": ["P007", "P006", "P002"]},

    # SOUTHEAST ASIA
    {"port_id": "P009", "name": "Port of Tanjung Pelepas", "country": "Malaysia", "country_code": "MYS",
     "lat": 1.3667, "lon": 103.5500, "region": "Southeast Asia",
     "annual_teu_millions": 11.0, "port_type": "major_hub",
     "commodities": ["palm_oil", "electronics", "rubber", "timber", "consumer_goods"],
     "strategic_importance": "high",
     "alternate_ports": ["P002", "P010", "P013"]},

    {"port_id": "P010", "name": "Port Klang", "country": "Malaysia", "country_code": "MYS",
     "lat": 3.0000, "lon": 101.4000, "region": "Southeast Asia",
     "annual_teu_millions": 13.7, "port_type": "major_hub",
     "commodities": ["palm_oil", "electronics", "rubber", "consumer_goods"],
     "strategic_importance": "high",
     "alternate_ports": ["P002", "P009", "P013"]},

    {"port_id": "P011", "name": "Port of Ho Chi Minh", "country": "Vietnam", "country_code": "VNM",
     "lat": 10.7769, "lon": 106.7009, "region": "Southeast Asia",
     "annual_teu_millions": 8.1, "port_type": "regional_hub",
     "commodities": ["textiles", "electronics", "footwear", "furniture", "agricultural"],
     "strategic_importance": "medium",
     "alternate_ports": ["P002", "P012", "P010"]},

    {"port_id": "P012", "name": "Port of Laem Chabang", "country": "Thailand", "country_code": "THA",
     "lat": 13.0783, "lon": 100.8800, "region": "Southeast Asia",
     "annual_teu_millions": 8.8, "port_type": "regional_hub",
     "commodities": ["automobiles", "electronics", "agricultural", "chemicals", "textiles"],
     "strategic_importance": "medium",
     "alternate_ports": ["P002", "P010", "P011"]},

    {"port_id": "P013", "name": "Port of Jakarta (Tanjung Priok)", "country": "Indonesia",
     "country_code": "IDN", "lat": -6.1000, "lon": 106.8800, "region": "Southeast Asia",
     "annual_teu_millions": 7.6, "port_type": "regional_hub",
     "commodities": ["palm_oil", "coal", "agricultural", "consumer_goods", "textiles"],
     "strategic_importance": "medium",
     "alternate_ports": ["P002", "P010", "P009"]},

    # SOUTH ASIA
    {"port_id": "P014", "name": "Port of Mumbai (JNPT)", "country": "India", "country_code": "IND",
     "lat": 18.9322, "lon": 72.9781, "region": "South Asia",
     "annual_teu_millions": 6.1, "port_type": "major_hub",
     "commodities": ["textiles", "pharmaceuticals", "machinery", "chemicals", "agricultural"],
     "strategic_importance": "high",
     "alternate_ports": ["P015", "P016", "P002"]},

    {"port_id": "P015", "name": "Port of Mundra", "country": "India", "country_code": "IND",
     "lat": 22.8397, "lon": 69.7103, "region": "South Asia",
     "annual_teu_millions": 6.8, "port_type": "major_hub",
     "commodities": ["coal", "fertilizers", "agricultural", "chemicals", "consumer_goods"],
     "strategic_importance": "high",
     "alternate_ports": ["P014", "P016", "P017"]},

    {"port_id": "P016", "name": "Port of Colombo", "country": "Sri Lanka", "country_code": "LKA",
     "lat": 6.9271, "lon": 79.8612, "region": "South Asia",
     "annual_teu_millions": 7.2, "port_type": "major_hub",
     "commodities": ["textiles", "tea", "agricultural", "consumer_goods", "transshipment"],
     "strategic_importance": "high",
     "alternate_ports": ["P014", "P017", "P002"]},

    # MIDDLE EAST
    {"port_id": "P017", "name": "Port of Jebel Ali (Dubai)", "country": "UAE", "country_code": "ARE",
     "lat": 25.0118, "lon": 55.0694, "region": "Middle East",
     "annual_teu_millions": 14.5, "port_type": "mega_hub",
     "commodities": ["oil", "consumer_goods", "electronics", "machinery", "food"],
     "strategic_importance": "critical",
     "alternate_ports": ["P018", "P019", "P016"]},

    {"port_id": "P018", "name": "Port of Salalah", "country": "Oman", "country_code": "OMN",
     "lat": 16.9700, "lon": 54.0000, "region": "Middle East",
     "annual_teu_millions": 4.4, "port_type": "regional_hub",
     "commodities": ["oil", "transshipment", "consumer_goods", "food"],
     "strategic_importance": "medium",
     "alternate_ports": ["P017", "P019", "P016"]},

    {"port_id": "P019", "name": "Port of Jeddah", "country": "Saudi Arabia", "country_code": "SAU",
     "lat": 21.5433, "lon": 39.1728, "region": "Middle East",
     "annual_teu_millions": 5.7, "port_type": "major_hub",
     "commodities": ["oil", "petrochemicals", "food", "machinery", "consumer_goods"],
     "strategic_importance": "high",
     "alternate_ports": ["P017", "P020", "P018"]},

    {"port_id": "P020", "name": "Port Said", "country": "Egypt", "country_code": "EGY",
     "lat": 31.2565, "lon": 32.2841, "region": "Middle East",
     "annual_teu_millions": 4.6, "port_type": "major_hub",
     "commodities": ["transshipment", "consumer_goods", "food", "chemicals"],
     "strategic_importance": "critical",
     "alternate_ports": ["P021", "P019", "P033"]},

    # EUROPE
    {"port_id": "P021", "name": "Port of Rotterdam", "country": "Netherlands", "country_code": "NLD",
     "lat": 51.9244, "lon": 4.4777, "region": "Northern Europe",
     "annual_teu_millions": 15.3, "port_type": "mega_hub",
     "commodities": ["oil", "chemicals", "machinery", "consumer_goods", "agricultural", "electronics"],
     "strategic_importance": "critical",
     "alternate_ports": ["P022", "P023", "P024"]},

    {"port_id": "P022", "name": "Port of Antwerp-Bruges", "country": "Belgium", "country_code": "BEL",
     "lat": 51.2993, "lon": 4.3615, "region": "Northern Europe",
     "annual_teu_millions": 12.0, "port_type": "mega_hub",
     "commodities": ["chemicals", "consumer_goods", "machinery", "agricultural", "electronics"],
     "strategic_importance": "critical",
     "alternate_ports": ["P021", "P023", "P024"]},

    {"port_id": "P023", "name": "Port of Hamburg", "country": "Germany", "country_code": "DEU",
     "lat": 53.5753, "lon": 9.9835, "region": "Northern Europe",
     "annual_teu_millions": 8.7, "port_type": "major_hub",
     "commodities": ["machinery", "automobiles", "chemicals", "consumer_goods", "electronics"],
     "strategic_importance": "high",
     "alternate_ports": ["P021", "P022", "P024"]},

    {"port_id": "P024", "name": "Port of Felixstowe", "country": "UK", "country_code": "GBR",
     "lat": 51.9600, "lon": 1.3500, "region": "Northern Europe",
     "annual_teu_millions": 4.1, "port_type": "major_hub",
     "commodities": ["consumer_goods", "electronics", "machinery", "agricultural", "chemicals"],
     "strategic_importance": "high",
     "alternate_ports": ["P025", "P021", "P022"]},

    {"port_id": "P025", "name": "Port of Southampton", "country": "UK", "country_code": "GBR",
     "lat": 50.9097, "lon": -1.4044, "region": "Northern Europe",
     "annual_teu_millions": 2.1, "port_type": "regional_hub",
     "commodities": ["consumer_goods", "automobiles", "machinery"],
     "strategic_importance": "medium",
     "alternate_ports": ["P024", "P021", "P022"]},

    {"port_id": "P026", "name": "Port of Barcelona", "country": "Spain", "country_code": "ESP",
     "lat": 41.3809, "lon": 2.1228, "region": "Southern Europe",
     "annual_teu_millions": 3.6, "port_type": "major_hub",
     "commodities": ["automobiles", "consumer_goods", "chemicals", "agricultural", "textiles"],
     "strategic_importance": "high",
     "alternate_ports": ["P027", "P028", "P021"]},

    {"port_id": "P027", "name": "Port of Valencia", "country": "Spain", "country_code": "ESP",
     "lat": 39.4561, "lon": -0.3188, "region": "Southern Europe",
     "annual_teu_millions": 5.7, "port_type": "major_hub",
     "commodities": ["agricultural", "automobiles", "consumer_goods", "chemicals"],
     "strategic_importance": "high",
     "alternate_ports": ["P026", "P028", "P021"]},

    {"port_id": "P028", "name": "Port of Genoa", "country": "Italy", "country_code": "ITA",
     "lat": 44.4056, "lon": 8.9463, "region": "Southern Europe",
     "annual_teu_millions": 2.6, "port_type": "regional_hub",
     "commodities": ["consumer_goods", "machinery", "chemicals", "agricultural"],
     "strategic_importance": "medium",
     "alternate_ports": ["P026", "P027", "P021"]},

    # NORTH AMERICA
    {"port_id": "P029", "name": "Port of Los Angeles", "country": "USA", "country_code": "USA",
     "lat": 33.7295, "lon": -118.2620, "region": "North America West",
     "annual_teu_millions": 10.7, "port_type": "mega_hub",
     "commodities": ["consumer_goods", "electronics", "machinery", "agricultural", "automobiles"],
     "strategic_importance": "critical",
     "alternate_ports": ["P030", "P031", "P032"]},

    {"port_id": "P030", "name": "Port of Long Beach", "country": "USA", "country_code": "USA",
     "lat": 33.7543, "lon": -118.2139, "region": "North America West",
     "annual_teu_millions": 9.1, "port_type": "mega_hub",
     "commodities": ["consumer_goods", "electronics", "machinery", "agricultural"],
     "strategic_importance": "critical",
     "alternate_ports": ["P029", "P031", "P032"]},

    {"port_id": "P031", "name": "Port of Seattle-Tacoma", "country": "USA", "country_code": "USA",
     "lat": 47.5480, "lon": -122.4302, "region": "North America West",
     "annual_teu_millions": 3.9, "port_type": "major_hub",
     "commodities": ["agricultural", "consumer_goods", "machinery", "electronics"],
     "strategic_importance": "high",
     "alternate_ports": ["P029", "P030", "P032"]},

    {"port_id": "P032", "name": "Port of New York-New Jersey", "country": "USA", "country_code": "USA",
     "lat": 40.6840, "lon": -74.0440, "region": "North America East",
     "annual_teu_millions": 9.5, "port_type": "mega_hub",
     "commodities": ["consumer_goods", "chemicals", "machinery", "agricultural", "pharmaceuticals"],
     "strategic_importance": "critical",
     "alternate_ports": ["P033", "P034", "P029"]},

    {"port_id": "P033", "name": "Port of Savannah", "country": "USA", "country_code": "USA",
     "lat": 32.0835, "lon": -81.0998, "region": "North America East",
     "annual_teu_millions": 5.7, "port_type": "major_hub",
     "commodities": ["consumer_goods", "agricultural", "machinery", "chemicals"],
     "strategic_importance": "high",
     "alternate_ports": ["P032", "P034", "P035"]},

    {"port_id": "P034", "name": "Port of Houston", "country": "USA", "country_code": "USA",
     "lat": 29.7604, "lon": -95.3698, "region": "North America Gulf",
     "annual_teu_millions": 3.8, "port_type": "major_hub",
     "commodities": ["oil", "petrochemicals", "agricultural", "machinery", "consumer_goods"],
     "strategic_importance": "high",
     "alternate_ports": ["P033", "P035", "P032"]},

    {"port_id": "P035", "name": "Port of Vancouver", "country": "Canada", "country_code": "CAN",
     "lat": 49.2827, "lon": -123.1207, "region": "North America West",
     "annual_teu_millions": 3.6, "port_type": "major_hub",
     "commodities": ["agricultural", "coal", "consumer_goods", "machinery", "lumber"],
     "strategic_importance": "high",
     "alternate_ports": ["P031", "P029", "P030"]},

    # LATIN AMERICA
    {"port_id": "P036", "name": "Port of Santos", "country": "Brazil", "country_code": "BRA",
     "lat": -23.9618, "lon": -46.3322, "region": "South America",
     "annual_teu_millions": 4.7, "port_type": "major_hub",
     "commodities": ["agricultural", "iron_ore", "consumer_goods", "chemicals", "automobiles"],
     "strategic_importance": "high",
     "alternate_ports": ["P037", "P038"]},

    {"port_id": "P037", "name": "Port of Callao", "country": "Peru", "country_code": "PER",
     "lat": -12.0464, "lon": -77.1428, "region": "South America",
     "annual_teu_millions": 2.6, "port_type": "regional_hub",
     "commodities": ["minerals", "agricultural", "consumer_goods", "chemicals"],
     "strategic_importance": "medium",
     "alternate_ports": ["P036", "P038"]},

    {"port_id": "P038", "name": "Port of Colon", "country": "Panama", "country_code": "PAN",
     "lat": 9.3647, "lon": -79.9010, "region": "Central America",
     "annual_teu_millions": 4.8, "port_type": "major_hub",
     "commodities": ["transshipment", "consumer_goods", "agricultural", "chemicals"],
     "strategic_importance": "critical",
     "alternate_ports": ["P034", "P036", "P029"]},

    # AFRICA
    {"port_id": "P039", "name": "Port of Durban", "country": "South Africa", "country_code": "ZAF",
     "lat": -29.8587, "lon": 31.0218, "region": "Southern Africa",
     "annual_teu_millions": 2.9, "port_type": "major_hub",
     "commodities": ["minerals", "agricultural", "consumer_goods", "chemicals", "automobiles"],
     "strategic_importance": "high",
     "alternate_ports": ["P040", "P041"]},

    {"port_id": "P040", "name": "Port of Cape Town", "country": "South Africa", "country_code": "ZAF",
     "lat": -33.9249, "lon": 18.4241, "region": "Southern Africa",
     "annual_teu_millions": 1.1, "port_type": "regional_hub",
     "commodities": ["agricultural", "minerals", "consumer_goods"],
     "strategic_importance": "high",
     "alternate_ports": ["P039", "P041"]},

    {"port_id": "P041", "name": "Port of Lagos (Apapa)", "country": "Nigeria", "country_code": "NGA",
     "lat": 6.4530, "lon": 3.3958, "region": "West Africa",
     "annual_teu_millions": 1.5, "port_type": "regional_hub",
     "commodities": ["oil", "consumer_goods", "agricultural", "chemicals"],
     "strategic_importance": "medium",
     "alternate_ports": ["P039", "P040"]},

    # AUSTRALIA
    {"port_id": "P042", "name": "Port of Melbourne", "country": "Australia", "country_code": "AUS",
     "lat": -37.8136, "lon": 144.9631, "region": "Oceania",
     "annual_teu_millions": 3.0, "port_type": "major_hub",
     "commodities": ["agricultural", "minerals", "consumer_goods", "chemicals", "machinery"],
     "strategic_importance": "high",
     "alternate_ports": ["P043", "P044"]},

    {"port_id": "P043", "name": "Port of Sydney (Botany)", "country": "Australia", "country_code": "AUS",
     "lat": -33.9500, "lon": 151.1900, "region": "Oceania",
     "annual_teu_millions": 2.7, "port_type": "major_hub",
     "commodities": ["consumer_goods", "agricultural", "machinery", "chemicals"],
     "strategic_importance": "high",
     "alternate_ports": ["P042", "P044"]},

    {"port_id": "P044", "name": "Port of Brisbane", "country": "Australia", "country_code": "AUS",
     "lat": -27.3818, "lon": 153.1175, "region": "Oceania",
     "annual_teu_millions": 1.4, "port_type": "regional_hub",
     "commodities": ["agricultural", "minerals", "consumer_goods"],
     "strategic_importance": "medium",
     "alternate_ports": ["P042", "P043"]},

    # STRATEGIC CHOKEPOINTS (treated as virtual ports)
    {"port_id": "P045", "name": "Suez Canal (Northern Entry)", "country": "Egypt",
     "country_code": "EGY", "lat": 31.2565, "lon": 32.3211, "region": "Middle East",
     "annual_teu_millions": 0, "port_type": "chokepoint",
     "commodities": ["all — Asia-Europe corridor"],
     "strategic_importance": "critical",
     "alternate_ports": ["P046", "P039", "P040"]},

    {"port_id": "P046", "name": "Cape of Good Hope Route", "country": "South Africa",
     "country_code": "ZAF", "lat": -34.3568, "lon": 18.4741, "region": "Southern Africa",
     "annual_teu_millions": 0, "port_type": "alternate_route",
     "commodities": ["all — Suez bypass"],
     "strategic_importance": "critical",
     "alternate_ports": ["P039", "P040"]},

    {"port_id": "P047", "name": "Strait of Malacca", "country": "International",
     "country_code": "INT", "lat": 2.5000, "lon": 101.5000, "region": "Southeast Asia",
     "annual_teu_millions": 0, "port_type": "chokepoint",
     "commodities": ["all — Asia traffic"],
     "strategic_importance": "critical",
     "alternate_ports": ["P048"]},

    {"port_id": "P048", "name": "Lombok Strait (Malacca bypass)", "country": "Indonesia",
     "country_code": "IDN", "lat": -8.7500, "lon": 115.8700, "region": "Southeast Asia",
     "annual_teu_millions": 0, "port_type": "alternate_route",
     "commodities": ["all — Malacca bypass"],
     "strategic_importance": "high",
     "alternate_ports": ["P002", "P013"]},

    {"port_id": "P049", "name": "Panama Canal", "country": "Panama",
     "country_code": "PAN", "lat": 9.0800, "lon": -79.6800, "region": "Central America",
     "annual_teu_millions": 0, "port_type": "chokepoint",
     "commodities": ["all — Americas traffic"],
     "strategic_importance": "critical",
     "alternate_ports": ["P050"]},

    {"port_id": "P050", "name": "Cape Horn Route", "country": "International",
     "country_code": "INT", "lat": -55.9833, "lon": -67.2667, "region": "South America",
     "annual_teu_millions": 0, "port_type": "alternate_route",
     "commodities": ["all — Panama bypass"],
     "strategic_importance": "high",
     "alternate_ports": ["P036", "P039"]},
]

# ── Gap 1: BPR congestion inputs ──────────────────────────────────────────────
# vessel_capacity: daily vessel-throughput proxy the port/chokepoint can absorb.
# current_utilization: baseline V/C ratio (0-1) before any rerouted volume lands.
# Chokepoints/alternate routes have annual_teu_millions=0 (they're transit
# corridors, not cargo-handling ports) so they're calibrated by hand against
# real transit rates; cargo ports use IMF PortWatch observed port calls (below).
# ASSUMPTION (all 6 values below): set by hand when the database was built; the
# transit-rate figures in the comments were not taken from a cited source.
# Since 28 Nov 2026 the routing code treats the three 'alternate_route' entries
# (P046, P048, P050) as uncongested open-ocean bypasses and ignores their capacity.
CHOKEPOINT_CAPACITY = {
    "P045": 55,   # replaced 29 Nov 2026 by PortWatch Daily_Chokepoints_Data (below); was ASSUMPTION, no source
    "P046": 300,  # ASSUMPTION: Cape of Good Hope; open-ocean bypass, number only meant "very large"
    "P047": 220,  # replaced 29 Nov 2026 by PortWatch Daily_Chokepoints_Data (below); was ASSUMPTION, no source
    "P048": 150,  # ASSUMPTION: Lombok Strait; Malacca bypass, number only meant "ample spare capacity"
    "P049": 38,   # replaced 29 Nov 2026 by PortWatch Daily_Chokepoints_Data (below); was ASSUMPTION, no source
    "P050": 250,  # ASSUMPTION: Cape Horn Route; open-ocean bypass, number only meant "very large"
}
# ASSUMPTION: baseline utilisation of each chokepoint, set by hand, no source.
CHOKEPOINT_UTILIZATION = {
    "P045": 0.88, "P046": 0.15, "P047": 0.85,
    "P048": 0.20, "P049": 0.90, "P050": 0.10,
}
# Cargo ports (since 29 Nov 2026): capacity and static utilisation from observed daily port calls.
# Source: IMF PortWatch, Daily_Ports_Data, accessed 29 Nov 2026 (saved snapshot, agents/port_capacity.py).
# vessel_capacity = 95th percentile of daily port calls, 21 Nov 2025 - 20 Nov 2026, in vessel calls per day
# (all vessel types, not TEU; the highest regularly observed level, not a true maximum).
# current_utilization = 12-month mean daily calls / vessel_capacity.
# This replaces the old rule max(20, round(annual_teu_millions * 2.5)) and its floor of 20.
# Suez, Panama and Malacca (since 29 Nov 2026): the same rule on daily transits, IMF PortWatch,
# Daily_Chokepoints_Data, accessed 29 Nov 2026 (field n_total, same window, zero days missing).
# The 3 open-ocean bypass routes keep their hand-set values, which the routing code does not use.
from agents.port_capacity import (capacity_table, chokepoint_table, load_chokepoint_snapshot,  # noqa: E402
                                  load_snapshot)

_capacity = {**capacity_table(load_snapshot(), ports), **chokepoint_table(load_chokepoint_snapshot())}
for p in ports:
    if p["name"] in _capacity and p["port_type"] == "chokepoint":
        p["vessel_capacity"] = _capacity[p["name"]]["vessel_capacity"]
        p["current_utilization"] = _capacity[p["name"]]["current_utilization"]
    elif p["port_type"] in ("chokepoint", "alternate_route"):
        p["vessel_capacity"] = CHOKEPOINT_CAPACITY[p["port_id"]]
        p["current_utilization"] = CHOKEPOINT_UTILIZATION[p["port_id"]]
    else:
        p["vessel_capacity"] = _capacity[p["name"]]["vessel_capacity"]
        p["current_utilization"] = _capacity[p["name"]]["current_utilization"]

# ── DATABASE 2: MAJOR SHIPPING ROUTES ────────────────────────────────────────
routes = [
    {
        "route_id": "R001",
        "name": "Asia-Europe Main Line (via Suez)",
        "description": "Primary trade route connecting East Asia to Northern Europe via Suez Canal",
        "key_ports": ["P001", "P002", "P006", "P020", "P021", "P022", "P023"],
        "chokepoints": ["P047", "P045"],
        "alternate_route": "R002",
        "avg_transit_days": 28,
        "alternate_transit_days": 42,
        "annual_trade_value_billion_usd": 600,
        "primary_commodities": ["electronics", "textiles", "machinery", "consumer_goods", "chemicals"],
        "disruption_impact": "critical",
        "landmark_events": ["2021 Suez blockage", "2023-2024 Red Sea crisis"]
    },
    {
        "route_id": "R002",
        "name": "Asia-Europe via Cape of Good Hope",
        "description": "Alternative Asia-Europe route bypassing Suez via southern Africa",
        "key_ports": ["P001", "P002", "P039", "P040", "P021", "P022"],
        "chokepoints": ["P046"],
        "alternate_route": "R001",
        "avg_transit_days": 42,
        "alternate_transit_days": 28,
        "annual_trade_value_billion_usd": 0,
        "primary_commodities": ["all"],
        "disruption_impact": "low",
        "landmark_events": ["2024 Red Sea diversion — thousands of vessels rerouted here"]
    },
    {
        "route_id": "R003",
        "name": "Transpacific Eastbound (Asia-North America West Coast)",
        "description": "Highest volume route connecting East Asia to US West Coast",
        "key_ports": ["P001", "P003", "P006", "P007", "P029", "P030", "P031"],
        "chokepoints": ["P047"],
        "alternate_route": "R004",
        "avg_transit_days": 14,
        "alternate_transit_days": 28,
        "annual_trade_value_billion_usd": 700,
        "primary_commodities": ["electronics", "consumer_goods", "machinery", "textiles", "automobiles"],
        "disruption_impact": "critical",
        "landmark_events": ["2021-2022 LA/Long Beach port congestion", "COVID-19 container shortage"]
    },
    {
        "route_id": "R004",
        "name": "Asia-North America East Coast (via Panama)",
        "description": "Asia to US East Coast via Panama Canal",
        "key_ports": ["P001", "P002", "P049", "P032", "P033"],
        "chokepoints": ["P049"],
        "alternate_route": "R003",
        "avg_transit_days": 24,
        "alternate_transit_days": 35,
        "annual_trade_value_billion_usd": 300,
        "primary_commodities": ["consumer_goods", "electronics", "agricultural", "chemicals"],
        "disruption_impact": "critical",
        "landmark_events": ["2024 Panama Canal drought — capacity reduced 36%"]
    },
    {
        "route_id": "R005",
        "name": "Intra-Asia Regional Route",
        "description": "Short-sea shipping connecting East and Southeast Asian ports",
        "key_ports": ["P001", "P004", "P006", "P007", "P002", "P010", "P012"],
        "chokepoints": ["P047"],
        "alternate_route": "R006",
        "avg_transit_days": 5,
        "alternate_transit_days": 9,
        "annual_trade_value_billion_usd": 400,
        "primary_commodities": ["electronics", "semiconductors", "consumer_goods", "chemicals"],
        "disruption_impact": "high",
        "landmark_events": ["2022 Taiwan Strait tensions", "COVID Shanghai lockdown 2022"]
    },
    {
        "route_id": "R006",
        "name": "Asia-Middle East-India Route",
        "description": "Connecting East Asia to Middle East and South Asia",
        "key_ports": ["P001", "P002", "P016", "P014", "P017", "P019"],
        "chokepoints": ["P047"],
        "alternate_route": "R001",
        "avg_transit_days": 18,
        "alternate_transit_days": 25,
        "annual_trade_value_billion_usd": 250,
        "primary_commodities": ["oil", "electronics", "textiles", "machinery", "consumer_goods"],
        "disruption_impact": "high",
        "landmark_events": ["2023-2024 Red Sea Houthi attacks"]
    },
    {
        "route_id": "R007",
        "name": "Europe-North America North Atlantic Route",
        "description": "Connecting Northern Europe to US East Coast",
        "key_ports": ["P021", "P022", "P023", "P024", "P032", "P033"],
        "chokepoints": [],
        "alternate_route": "R008",
        "avg_transit_days": 10,
        "alternate_transit_days": 14,
        "annual_trade_value_billion_usd": 200,
        "primary_commodities": ["machinery", "automobiles", "chemicals", "consumer_goods"],
        "disruption_impact": "medium",
        "landmark_events": ["2022 Russia-Ukraine war — Black Sea trade impact"]
    },
    {
        "route_id": "R008",
        "name": "Middle East-Europe Red Sea Route",
        "description": "Oil and goods from Middle East to Europe via Red Sea and Suez",
        "key_ports": ["P017", "P019", "P020", "P045", "P021", "P022"],
        "chokepoints": ["P045"],
        "alternate_route": "R009",
        "avg_transit_days": 12,
        "alternate_transit_days": 26,
        "annual_trade_value_billion_usd": 400,
        "primary_commodities": ["oil", "petrochemicals", "consumer_goods", "food"],
        "disruption_impact": "critical",
        "landmark_events": ["2023-2024 Houthi attacks — 12% of world trade diverted"]
    },
    {
        "route_id": "R009",
        "name": "Africa Coastal Route",
        "description": "Connecting African ports — also serves as Europe-Asia bypass",
        "key_ports": ["P039", "P040", "P041", "P046"],
        "chokepoints": [],
        "alternate_route": "R001",
        "avg_transit_days": 20,
        "alternate_transit_days": 28,
        "annual_trade_value_billion_usd": 80,
        "primary_commodities": ["minerals", "agricultural", "oil", "consumer_goods"],
        "disruption_impact": "medium",
        "landmark_events": ["2024 — surge in vessels rerouting around Africa due to Red Sea crisis"]
    },
    {
        "route_id": "R010",
        "name": "Transpacific Westbound (North America-Asia)",
        "description": "US agricultural and commodity exports to Asia",
        "key_ports": ["P029", "P030", "P035", "P001", "P006", "P007"],
        "chokepoints": ["P047"],
        "alternate_route": "R004",
        "avg_transit_days": 16,
        "alternate_transit_days": 30,
        "annual_trade_value_billion_usd": 200,
        "primary_commodities": ["agricultural", "lumber", "chemicals", "machinery"],
        "disruption_impact": "high",
        "landmark_events": ["2018-2019 US-China trade war tariff impacts"]
    },
]

# ── DATABASE 3: COMMODITY-PORT MAPPING ───────────────────────────────────────
commodities = [
    {
        "commodity_id": "C001",
        "name": "Electronics and Semiconductors",
        "subcategories": ["smartphones", "laptops", "chips", "displays", "components"],
        "primary_export_ports": ["P001", "P004", "P006", "P007", "P002"],
        "primary_import_ports": ["P029", "P030", "P032", "P021", "P022"],
        "primary_routes": ["R003", "R001", "R005"],
        "supply_chain_sensitivity": "critical",
        "avg_value_per_container_usd": 85000,
        "typical_disruption_impact_days": 14,
        "key_chokepoints": ["P047", "P045", "P049"],
        "landmark_disruptions": [
            "2021 semiconductor shortage — $500B global impact",
            "2022 Shanghai lockdown — Apple, Samsung production halted"
        ]
    },
    {
        "commodity_id": "C002",
        "name": "Oil and Petrochemicals",
        "subcategories": ["crude_oil", "LNG", "refined_products", "petrochemicals"],
        "primary_export_ports": ["P017", "P019", "P034", "P018"],
        "primary_import_ports": ["P021", "P029", "P032", "P007", "P014"],
        "primary_routes": ["R008", "R006", "R003"],
        "supply_chain_sensitivity": "critical",
        "avg_value_per_container_usd": 120000,
        "typical_disruption_impact_days": 7,
        "key_chokepoints": ["P045", "P047", "P049"],
        "landmark_disruptions": [
            "2022 Russia-Ukraine — Black Sea oil disruption",
            "2023-2024 Red Sea crisis — tanker rerouting surge"
        ]
    },
    {
        "commodity_id": "C003",
        "name": "Textiles and Apparel",
        "subcategories": ["clothing", "footwear", "fabric", "accessories"],
        "primary_export_ports": ["P001", "P004", "P011", "P012", "P014"],
        "primary_import_ports": ["P029", "P032", "P021", "P022", "P024"],
        "primary_routes": ["R003", "R001", "R005"],
        "supply_chain_sensitivity": "high",
        "avg_value_per_container_usd": 35000,
        "typical_disruption_impact_days": 21,
        "key_chokepoints": ["P047", "P045"],
        "landmark_disruptions": [
            "2020 COVID factory closures in Bangladesh and Vietnam",
            "2021 Suez blockage — fashion season delays"
        ]
    },
    {
        "commodity_id": "C004",
        "name": "Agricultural Products and Food",
        "subcategories": ["grain", "soybeans", "wheat", "meat", "dairy", "fresh_produce"],
        "primary_export_ports": ["P035", "P029", "P036", "P039", "P042"],
        "primary_import_ports": ["P017", "P019", "P021", "P001", "P014"],
        "primary_routes": ["R010", "R007", "R009"],
        "supply_chain_sensitivity": "critical",
        "avg_value_per_container_usd": 28000,
        "typical_disruption_impact_days": 7,
        "key_chokepoints": ["P045", "P049"],
        "landmark_disruptions": [
            "2022 Russia-Ukraine war — global wheat supply shock",
            "2024 Red Sea crisis — food price inflation in Middle East and Africa"
        ]
    },
    {
        "commodity_id": "C005",
        "name": "Automobiles and Auto Parts",
        "subcategories": ["passenger_cars", "commercial_vehicles", "engines", "parts"],
        "primary_export_ports": ["P023", "P006", "P007", "P026", "P008"],
        "primary_import_ports": ["P032", "P021", "P029", "P014", "P017"],
        "primary_routes": ["R007", "R001", "R003"],
        "supply_chain_sensitivity": "high",
        "avg_value_per_container_usd": 55000,
        "typical_disruption_impact_days": 30,
        "key_chokepoints": ["P045", "P047"],
        "landmark_disruptions": [
            "2021 semiconductor shortage — auto plant shutdowns worldwide",
            "2022 Shanghai lockdown — Tesla production halted"
        ]
    },
    {
        "commodity_id": "C006",
        "name": "Machinery and Industrial Equipment",
        "subcategories": ["construction", "manufacturing", "medical", "agricultural_machinery"],
        "primary_export_ports": ["P023", "P021", "P001", "P007", "P029"],
        "primary_import_ports": ["P014", "P017", "P036", "P039", "P041"],
        "primary_routes": ["R001", "R006", "R007"],
        "supply_chain_sensitivity": "high",
        "avg_value_per_container_usd": 75000,
        "typical_disruption_impact_days": 21,
        "key_chokepoints": ["P045", "P047", "P049"],
        "landmark_disruptions": [
            "2020 COVID — construction project delays globally",
            "2021-2022 supply chain bottlenecks"
        ]
    },
    {
        "commodity_id": "C007",
        "name": "Chemicals and Pharmaceuticals",
        "subcategories": ["industrial_chemicals", "fertilizers", "medicines", "APIs"],
        "primary_export_ports": ["P021", "P022", "P034", "P014", "P001"],
        "primary_import_ports": ["P029", "P032", "P017", "P036", "P039"],
        "primary_routes": ["R007", "R003", "R006"],
        "supply_chain_sensitivity": "critical",
        "avg_value_per_container_usd": 95000,
        "typical_disruption_impact_days": 14,
        "key_chokepoints": ["P045", "P047"],
        "landmark_disruptions": [
            "2020 COVID — PPE and medicine supply crisis",
            "2022 India API export restrictions"
        ]
    },
    {
        "commodity_id": "C008",
        "name": "Raw Materials and Minerals",
        "subcategories": ["iron_ore", "coal", "copper", "lithium", "rare_earths"],
        "primary_export_ports": ["P042", "P039", "P036", "P035", "P015"],
        "primary_import_ports": ["P001", "P003", "P006", "P023", "P021"],
        "primary_routes": ["R009", "R010", "R001"],
        "supply_chain_sensitivity": "high",
        "avg_value_per_container_usd": 22000,
        "typical_disruption_impact_days": 10,
        "key_chokepoints": ["P046", "P047"],
        "landmark_disruptions": [
            "2022 nickel price shock — LME trading halted",
            "2023 lithium supply chain tensions China-Australia"
        ]
    },
]

# ── SAVE ALL THREE DATABASES ──────────────────────────────────────────────────
ports_df = pd.DataFrame(ports)
ports_df.to_csv("dataset/reference/ports.csv", index=False)
with open("dataset/reference/ports.json", "w") as f:
    json.dump(ports, f, indent=2)

routes_df = pd.DataFrame(routes)
routes_df.to_csv("dataset/reference/routes.csv", index=False)
with open("dataset/reference/routes.json", "w") as f:
    json.dump(routes, f, indent=2)

commodities_df = pd.DataFrame(commodities)
commodities_df.to_csv("dataset/reference/commodities.csv", index=False)
with open("dataset/reference/commodities.json", "w") as f:
    json.dump(commodities, f, indent=2)

print("Reference databases built successfully")
print(f"\nPorts database:      {len(ports)} ports (including chokepoints)")
print(f"Routes database:     {len(routes)} major shipping routes")
print(f"Commodities database:{len(commodities)} commodity categories")
print(f"\nFiles saved:")
print(f"  dataset/reference/ports.csv + ports.json")
print(f"  dataset/reference/routes.csv + routes.json")
print(f"  dataset/reference/commodities.csv + commodities.json")
print(f"\nKey coverage:")
print(f"  Regions: East Asia, Southeast Asia, South Asia,")
print(f"           Middle East, Europe, North America,")
print(f"           Latin America, Africa, Oceania")
print(f"  Chokepoints: Suez Canal, Strait of Malacca,")
print(f"               Panama Canal, Cape of Good Hope")
print(f"  Landmark events encoded: COVID-19, Suez blockage,")
print(f"               Red Sea crisis, Panama drought,")
print(f"               Russia-Ukraine war, US-China trade war")