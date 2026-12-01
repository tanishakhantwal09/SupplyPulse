"""Cost constants with sources (cost model decided 1 Dec 2026, docs/OPEN_ITEMS.md B1).

Rerouting (fuel) cost per nautical mile:
  fuel burnt per nm = CO2 per nm / CO2 per tonne of HFO;  cost per nm = fuel per nm x fuel price
  - CO2 per nm: agents/carbon.py (1,027 kg/nm, Vaca-Cabrero et al. 2024, Tables 3-4, p. 10)
  - 3.114 t CO2 per t HFO: Sun L., Wang X., Hu Z., Ning Z. (2024), Carbon and cost accounting for liner shipping
    under the European Union Emission Trading System, Frontiers in Marine Science 11, 1291968, p. 9 (carbon factor
    of HFO)
  - USD 500 per t: Sun R., Abouarghoub W., Demir E., Potter A. (2026), Transportation Research Part A 203, 104737,
    p. 11 (average IFO 380 price, February 2023 to February 2024)
  No severity multiplier (the old 1.8 / 1.4 / 1.2 / 1.0 had no source).

Vessel day rate (capital + operating cost per ship per day), applied to the extra (delay) days:
  Sun R. et al. (2026), p. 11, Eq. 5: capital = 0.5977 x TEU + 4835.7 USD/day; Eq. 6: operating = 1.093 x TEU +
  1249.3 USD/day; at the mean ship size of their fleet, 18,875 TEU (Table 9, p. 13) = USD 37,997 per day.
  Sensitivity: Wen et al. (2024), J. Mar. Sci. Eng. 12, 114, Table 3, p. 14 (daily chartering cost of a 10,000-TEU
  containership, Clarkson 2018): USD 35,000; Sun L. et al. (2024), p. 9 (total fixed cost per day of a 19,150-TEU
  containership): USD 75,210.
  LIMITATION: these are container-ship rates, while the PortWatch demand counts all vessel types.

Trade-delay cost = cargo value of the diverted ships x delay days x r, where r is the daily time cost as a share of
the cargo value. r has NO source yet: it will be taken from Hummels, D. & Schaur, G. (2013), Time as a trade barrier,
American Economic Review 103(7), with page and table, once the PDF is in "30 RESEARCH PAPERS/". Until then the delay
cost is reported as a formula with a sensitivity table over TIME_COST_RATE_GRID, and there is NO single total.
"""
from agents import carbon

CO2_T_PER_T_HFO = 3.114              # Sun L. et al. (2024), Frontiers in Marine Science 11, 1291968, p. 9.
FUEL_PRICE_USD_PER_T = 500.0         # Sun R. et al. (2026), Transportation Research Part A 203, 104737, p. 11.


def fuel_t_per_nm():
    return carbon.CO2_KG_PER_NM / 1000.0 / CO2_T_PER_T_HFO


def fuel_cost_usd_per_nm():
    """About USD 164.9 per nm with the main CO2 factor (1,027 kg/nm)."""
    return fuel_t_per_nm() * FUEL_PRICE_USD_PER_T


# Sun R. et al. (2026), p. 11, Eqs. 5-6, and Table 9, p. 13 (mean ship size).
DAY_RATE_SHIP_TEU = 18875
DAY_RATE_CAPITAL = (0.5977, 4835.7)     # USD/day = a x TEU + b (Eq. 5)
DAY_RATE_OPERATING = (1.093, 1249.3)    # USD/day = a x TEU + b (Eq. 6)


def day_rate_usd(teu=DAY_RATE_SHIP_TEU):
    return (DAY_RATE_CAPITAL[0] * teu + DAY_RATE_CAPITAL[1]) + (DAY_RATE_OPERATING[0] * teu + DAY_RATE_OPERATING[1])


DAY_RATE_SENSITIVITY = {
    "Wen et al. (2024), Table 3, p. 14: charter of a 10,000-TEU ship (Clarkson 2018)": 35000.0,
    "Sun L. et al. (2024), p. 9: total fixed cost of a 19,150-TEU ship": 75210.0,
}
DAY_RATE_LIMITATION = "container-ship rates; the PortWatch demand counts all vessel types"

# ASSUMPTION: a sensitivity GRID only, not a value for r (daily time cost as a share of cargo value). r will come from
# Hummels & Schaur (2013), AER 103(7), with page and table, when the PDF is added.
TIME_COST_RATE_GRID = (0.001, 0.0025, 0.005, 0.01, 0.02)
TIME_COST_RATE_SOURCE = "not yet sourced: Hummels & Schaur (2013), AER 103(7), PDF to be added"
