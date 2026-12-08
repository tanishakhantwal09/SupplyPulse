"""Supervisor Agent: assesses the event and states what the other agents will check.

It does not pick a port, a risk rating or any number; those come from code.
"""
import json

from langchain_core.messages import HumanMessage, SystemMessage
from rich.panel import Panel

from agents.llm_utils import console, invoke_with_retry
from agents.reference_data import routes

SUPERVISOR_MAX_TOKENS = 700  # BUILD_PLAN section 2.

SYSTEM_PROMPT = """You are the Supervisor Agent of SupplyPulse.
You coordinate exactly four agents: Supervisor, Route Optimization, Inventory, Financial Auditor.
Never mention any other agents.
Do NOT choose an alternate port, route, corridor, risk rating, probability or any other number:
those are calculated by code later. Use only the figures and names given.
Describe the port as "disrupted" and ships as "affected" or "diverted". Never use the words
halted, grounded, stranded, closed or nearest (receiving ports are chosen later by code, by travel time
and capacity, not by distance). Write the freight figure as "an X% freight-rate increase". Use only numbers given above. Do not calculate new numbers (no sums, differences or percentages).
The affected routes are routes that CALL AT the disrupted port; a route's name (for example
"via Suez") describes the route, not a second disruption. Do not say a route or canal is closed.
Write exactly these 3 sections, at most 3 sentences each:
1. SITUATION ASSESSMENT: what happened and why it matters for shipping.
2. IMMEDIATE ACTIONS: the operational steps to start now.
3. AGENT DELEGATION: what Route Optimization, Inventory and Financial Auditor will each calculate. The Financial
   Auditor costs fuel, vessel time, EU ETS carbon and the trade delay of the diverted cargo; it does NOT cost the
   freight-rate change (that figure is event information only)."""


def _parse_list(value):
    return json.loads(value) if isinstance(value, str) else list(value or [])


def _demand_note(event):
    d = event.get("demand") or {}
    if d.get("source") == "portwatch_mean_calls":
        return (f" (the port's mean daily PortWatch calls {d['mean_daily_calls']} x closure share "
                f"{d['closure_share']} over the event)")
    if d.get("source"):
        return " (dataset rule-based estimate)"
    return ""


def build_user_prompt(event):
    route_ids = _parse_list(event.get("affected_routes"))
    route_names = [r["name"] for r in routes() if r["route_id"] in route_ids]
    return f"""DISRUPTION EVENT
Event date: {event.get('event_date', 'N/A')}
Location: {event.get('event_location', 'N/A')}
Disrupted port: {event['nearest_port_name']} ({event.get('nearest_port_country', 'N/A')})
Severity label (rule-based): {event['severity'].upper()}
Port type: {event.get('port_type', 'N/A')}; strategic importance: {event.get('port_strategic_importance', 'N/A')}

IMPACT INPUTS (rule-based estimates from the dataset enrichment)
- Distance from event to port: {event.get('distance_to_port_nm', 'N/A')} nm
- Affected routes (routes that call at this port): {', '.join(route_names or route_ids) or 'none'}
- At-risk commodities: {', '.join(_parse_list(event.get('affected_commodities'))) or 'none'}
- Freight-rate increase estimate (event information only, not costed): {event.get('freight_impact_pct', 'N/A')}% (a freight-rate increase, not a share of freight rates)
- Ships diverted: {event.get('vessels_affected', 'N/A')}{_demand_note(event)}
- Duration estimate: {event.get('duration_hours', 'N/A')} hours

NEWS SIGNAL (GDELT)
- Goldstein scale: {event.get('goldstein_scale', 'N/A')}
- Average tone: {event.get('avg_tone', 'N/A')}
- Mentions: {event.get('num_mentions', 'N/A')}
- Source: {event.get('source_url', 'N/A')}"""


def supervisor_agent(event):
    console.print(Panel("[bold blue]SUPERVISOR AGENT[/bold blue]\nAssessing the event...", border_style="blue"))
    console.print(f"  Port: [bold]{event['nearest_port_name']}[/bold]   Severity: {event['severity'].upper()}")
    messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=build_user_prompt(event))]
    text = invoke_with_retry(messages, SUPERVISOR_MAX_TOKENS, agent="supervisor")
    console.print(Panel(text, border_style="green", title="Supervisor Agent: assessment"))
    return text


if __name__ == "__main__":
    # Uses the DEVELOPMENT set. The held-out set is only for final evaluation.
    import pandas as pd

    from agents.reference_data import dev_file
    df = pd.read_parquet(dev_file())
    for sev in ["critical", "high", "medium"]:
        supervisor_agent(df[df["severity"] == sev].iloc[0].to_dict())
