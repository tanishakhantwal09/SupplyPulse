"""Inventory Agent: exposed stock by commodity. The LLM only explains the figures."""
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage
from rich import box
from rich.panel import Panel
from rich.table import Table

from agents import trade_value
from agents.llm_utils import console, invoke_with_retry
from agents.reference_data import commodities, port_by_id, ports
from agents.route_optimization_agent import haversine_nm

# Exposure (decided 1 Dec 2026): the cargo on the diverted ships is valued ONCE, from PortWatch trade volume x a
# port-level value per tonne (agents/trade_value.py), and split across the matched commodities. It is information
# for ranking only; it is not a cost and is not added to any total. (Replaces containers per vessel by severity and
# value per container, which had no source and counted the same containers once per commodity.)
# ASSUMPTION: relative weights of the commodities in the cargo, by supply-chain sensitivity (no source); they are
# normalised over the matched commodities, so the shares sum to 1 and each tonne is counted once.
SENSITIVITY_WEIGHT = {"critical": 0.9, "high": 0.7, "medium": 0.4, "low": 0.2}
PRIORITY_BY_SENSITIVITY = {"critical": "P1", "high": "P2", "medium": "P3", "low": "P4"}
INVENTORY_MAX_TOKENS = 700  # BUILD_PLAN section 2.
REALLOCATION_PORTS_PER_COMMODITY = 2  # ASSUMPTION: show two candidate ports per commodity.
# Ports that are not cargo ports and so cannot receive reallocated cargo.
NON_CARGO_PORT_TYPES = {"chokepoint", "alternate_route"}


def _words(text):
    return set(re.findall(r"[a-z]+", str(text).lower().replace("_", " ")))


def match_commodities(affected_terms):
    """Whole-word matching of event commodity terms to commodities.json.

    A term matches when all its words appear as whole words. A match on the
    commodity NAME wins over a match on a subcategory. So "chemicals" matches
    "Chemicals and Pharmaceuticals", not "Oil and Petrochemicals", and
    "palm_oil" does not match "Oil and Petrochemicals".
    Returns (matched commodity records, unmatched terms).
    """
    matched_ids, unmatched = [], []
    for term in affected_terms:
        tw = _words(term)
        if not tw:
            continue
        by_name = [c for c in commodities() if tw <= _words(c["name"])]
        hits = by_name or [c for c in commodities()
                           if any(tw <= _words(s) for s in c.get("subcategories", []))]
        if not hits:
            unmatched.append(term)
        for c in hits:
            if c["commodity_id"] not in matched_ids:
                matched_ids.append(c["commodity_id"])
    matched = [c for c in commodities() if c["commodity_id"] in matched_ids]
    return matched, unmatched


def port_handles(port, commodity):
    """True when one of the port's commodity tags matches the commodity name or a subcategory.

    ASSUMPTION: the 'commodities' tags in ports.json were typed by hand when the database was
    built (build_reference_databases.py); they have no source.
    """
    cwords = _words(commodity["name"]).union(*[_words(s) for s in commodity.get("subcategories", [])])
    return any(_words(tag) and _words(tag) <= cwords for tag in port.get("commodities", []))


def reallocation_ports(commodity, disrupted_port_id, route_output=None, n=REALLOCATION_PORTS_PER_COMMODITY):
    """Up to n candidate ports for reallocating this commodity, for THIS disruption (28 Nov 2026 rule):

    1. ports in the route plan that receive ships and handle the commodity (most ships first);
    2. then the nearest other ports to the disrupted port (Haversine) that handle it.
    The disrupted port, canals/straits and open-ocean bypass routes are never chosen.
    Returns [{"port", "basis", "distance_nm"}].
    """
    origin = port_by_id(disrupted_port_id)
    if not origin:
        return []

    def eligible(p):
        return (p and p["port_id"] != disrupted_port_id and p.get("port_type") not in NON_CARGO_PORT_TYPES
                and port_handles(p, commodity))

    def dist(p):
        return haversine_nm(origin["lat"], origin["lon"], p["lat"], p["lon"])

    chosen = []
    plan = sorted((route_output or {}).get("alternate_ports_analyzed", []),
                  key=lambda a: -a.get("vessels_diverted_here", 0))
    for a in plan:
        p = port_by_id(a.get("port_id"))
        if a.get("vessels_diverted_here", 0) > 0 and eligible(p):
            chosen.append({"port": p["name"], "basis": "receives ships in the route plan",
                           "distance_nm": dist(p)})
    taken = {c["port"] for c in chosen}
    for p in sorted((p for p in ports() if eligible(p) and p["name"] not in taken), key=dist):
        if len(chosen) >= n:
            break
        chosen.append({"port": p["name"], "basis": "nearest port that handles it", "distance_nm": dist(p)})
    return chosen[:n]


def split_exposure(matched, cargo_value_usd, cargo_tonnes):
    """[(commodity, share, tonnes, value)]: the cargo split across the matched commodities, each tonne counted once."""
    weights = [SENSITIVITY_WEIGHT[c["supply_chain_sensitivity"]] for c in matched]
    total = sum(weights)
    out = []
    for c, w in zip(matched, weights):
        share = w / total if total else 0.0
        out.append((c, share, None if cargo_tonnes is None else round(cargo_tonnes * share),
                    None if cargo_value_usd is None else cargo_value_usd * share))
    return out


SYSTEM_PROMPT = """You are the Inventory Agent in SupplyPulse.
All exposure figures were calculated by deterministic code. Explain them in plain language.
Use only the numbers and port names given. Do not invent quantities, regions or timelines."""


def inventory_agent(state, route_agent_output=None):
    console.print(Panel("[bold magenta]INVENTORY AGENT[/bold magenta]\nCalculating commodity exposure...",
                        border_style="magenta"))
    severity = state["severity"]
    vessels = int(state["vessels_affected"])
    terms = state.get("affected_commodities")
    terms = json.loads(terms) if isinstance(terms, str) else list(terms or [])
    recommended = (route_agent_output or {}).get("recommended_port", {}).get("name")

    matched, unmatched = match_commodities(terms)
    demand = state.get("demand") or {}
    cargo = trade_value.cargo_value(state["nearest_port_name"], state.get("duration_hours"), demand.get("closure_share"))
    analysis = []
    for c, share, tonnes, value in split_exposure(matched, cargo["cargo_value_usd"], cargo.get("cargo_tonnes")):
        realloc = reallocation_ports(c, state.get("nearest_port_id"), route_agent_output)
        analysis.append({
            "commodity": c["name"],
            "sensitivity": c["supply_chain_sensitivity"],
            "cargo_share": round(share, 3),
            "exposed_tonnes": tonnes,
            "exposure_value": value,
            "priority": PRIORITY_BY_SENSITIVITY[c["supply_chain_sensitivity"]],
            "typical_disruption_days": c.get("typical_disruption_impact_days"),  # from commodities.json
            # Location-aware rule (route-plan ports first, then nearest ports that handle it).
            "reallocation_ports": [r["port"] for r in realloc],
            "reallocation_basis": realloc,
        })
    total = cargo["cargo_value_usd"] if matched else 0
    analysis.sort(key=lambda a: (a["priority"], -(a["exposure_value"] or 0)))

    t = Table(title="Commodity Exposure", box=box.ROUNDED, border_style="magenta")
    for col in ["Commodity", "Sensitivity", "Share of cargo", "Tonnes", "Value (USD)", "Priority"]:
        t.add_column(col)
    for a in analysis:
        t.add_row(a["commodity"], a["sensitivity"], f"{a['cargo_share']:.0%}",
                  f"{a['exposed_tonnes']:,}" if a["exposed_tonnes"] is not None else "n/a",
                  f"${a['exposure_value']:,.0f}" if a["exposure_value"] is not None else "n/a", a["priority"])
    console.print(t)
    if unmatched:
        console.print(f"  [yellow]No commodity record for: {', '.join(unmatched)} (not priced)[/yellow]")

    user_prompt = f"""Port disruption: {state['nearest_port_name']} (severity {severity.upper()})
Vessels affected: {vessels}. Code-selected alternate port: {recommended or 'none'}
Exposure by commodity (calculated by code):
{json.dumps([{k: (round(a[k]) if k == 'exposure_value' and a[k] is not None else a[k]) for k in ('commodity', 'sensitivity', 'exposed_tonnes', 'exposure_value', 'priority', 'typical_disruption_days', 'reallocation_ports')} for a in analysis], indent=2)}
Total cargo on the diverted ships (each tonne counted once): {f"${total:,.0f}" if total is not None else "not available"}
(The exposure is information for ranking; it is not a cost.)
Terms with no commodity record (not priced): {', '.join(unmatched) or 'none'}

Write:
1. TOP PRIORITY: which commodity comes first and why, using the priority and exposure above (2 sentences).
2. REALLOCATION: which listed reallocation ports could take the top 2 commodities (1-2 sentences).
3. CAVEAT: one sentence: the cargo value comes from PortWatch trade volume and a value per tonne from
   Verschuur et al. (2022), but its split across commodities uses assumed weights.
Use only numbers given above. Do not calculate new numbers (no sums, differences or percentages)."""
    explanation = invoke_with_retry([SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_prompt)],
                                    INVENTORY_MAX_TOKENS, agent="inventory")
    console.print(Panel(explanation, border_style="green", title="Inventory Agent: explanation"))

    return {
        "inventory_analysis": analysis,
        "total_exposure_value_usd": total,
        "exposure_note": "cargo of the diverted ships, valued once (PortWatch tonnes x value per tonne); information, not a cost",
        "cargo": cargo,
        "unmatched_commodities": unmatched,
        "llm_reasoning": explanation,
        "agent": "inventory",
    }
