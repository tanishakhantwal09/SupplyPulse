import requests
import zipfile
import io
import pandas as pd
import json
import os
import time
import math
from agents.enrichment_rules import MAX_EVENT_PORT_NM, assign_severity, event_rule_fields, find_nearest_port
from datetime import datetime, timezone, timedelta
from agents.confidence import score_signal
from agents import relevance
from agents.langgraph_orchestrator import run_supplypulse
from agents.reference_data import DATA_DIR
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

console = Console()

SUPPLY_CHAIN_KEYWORDS = [
    'port', 'ship', 'vessel', 'cargo', 'freight', 'maritime',
    'shipping', 'harbor', 'harbour', 'dock', 'container',
    'logistics', 'supply chain', 'trade route', 'tanker',
    'export', 'import', 'customs', 'tariff', 'sanction',
    'embargo', 'semiconductor', 'manufacturer', 'factory',
    'shortage', 'disruption', 'delay', 'blockade', 'strike',
    'typhoon', 'hurricane', 'earthquake', 'flood', 'canal',
    'suez', 'panama', 'strait', 'chokepoint', 'oil', 'gas',
    'trade war', 'tariff', 'geopolit', 'inflation', 'supply'
]

REJECT_KEYWORDS = [
    'murder', 'rape', 'assault', 'sexual', 'crime', 'police',
    'court', 'arrest', 'prison', 'jail', 'suicide', 'shooting',
    'stabbing', 'celebrity', 'sports', 'football', 'basketball',
    'baseball', 'soccer', 'tennis', 'election', 'vote', 'politician',
    'senator', 'congress', 'parliament', 'divorce', 'wedding',
    'entertainment', 'movie', 'music', 'actor', 'singer'
]

TRADING_NATIONS = [
    'CHN', 'USA', 'DEU', 'JPN', 'KOR', 'SGP',
    'NLD', 'GBR', 'IND', 'ARE', 'MYS', 'THA',
    'FRA', 'ITA', 'AUS', 'CAN', 'SAU', 'IDN'
]

# ── Gap 2: Epistemic Confidence Scoring ──────────────────────────────────────
def compute_confidence_score(row):
    """Gap 2 signal gate for a raw GDELT row (columns 31 NumMentions, 30 Goldstein, 34 AvgTone).

    Uses the shared gate in agents/confidence.py (inspired by Angelopoulos and
    Bates 2023; NOT a conformal method).
    """
    g = score_signal(row[31], row[30], row[34])
    return g["score"], g["action"], g["reason"]


# ── GDELT URL generation ──────────────────────────────────────────────────────
def get_gdelt_urls(hours_back=48):
    urls = []
    now = datetime.utcnow()
    rounded = now - timedelta(
        minutes=now.minute % 15,
        seconds=now.second,
        microseconds=now.microsecond
    )
    for i in range(hours_back * 4):
        dt = rounded - timedelta(minutes=15 * i)
        ts = dt.strftime("%Y%m%d%H%M%S")
        url = f"http://data.gdeltproject.org/gdeltv2/{ts}.export.CSV.zip"
        urls.append((ts, url))
    return urls


def try_fetch_file(ts, url):
    try:
        r = requests.get(url, timeout=15)
        if r.status_code != 200:
            return None, None
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            with z.open(z.namelist()[0]) as f:
                df = pd.read_csv(f, sep="\t", header=None, low_memory=False)
        return ts, df
    except Exception:
        return None, None


def is_valid_supply_chain_event(row):
    """
    Two-stage keyword filter:
    1. Must contain at least one supply chain keyword
    2. Must NOT contain any reject keyword
    """
    url      = str(row[60]).lower() if pd.notna(row[60]) else ''
    location = str(row[51]).lower() if pd.notna(row[51]) else ''
    actor1   = str(row[6]).lower()  if pd.notna(row[6])  else ''
    actor2   = str(row[16]).lower() if pd.notna(row[16]) else ''
    combined = f"{url} {location} {actor1} {actor2}"

    if any(kw in combined for kw in REJECT_KEYWORDS):
        return False
    return any(kw in combined for kw in SUPPLY_CHAIN_KEYWORDS)


def score_event(row):
    tone      = float(row[34]) if pd.notna(row[34]) else 0
    goldstein = float(row[30]) if pd.notna(row[30]) else 0
    mentions  = int(row[31])   if pd.notna(row[31]) else 0
    return abs(tone) + abs(goldstein) + (mentions * 0.1)


# ── Main GDELT fetch ──────────────────────────────────────────────────────────
def near_a_port(row):
    """Same rule as the dataset enrichment (agents/enrichment_rules.py): an event counts only if one of the
    50 ports is within MAX_EVENT_PORT_NM (800 nm, ASSUMPTION). Fixes OPEN_ITEMS B3 (a Kuwait story mapped to Genoa)."""
    lat = pd.to_numeric(row[56], errors='coerce')
    lon = pd.to_numeric(row[57], errors='coerce')
    if pd.isna(lat) or pd.isna(lon) or (lat == 0 and lon == 0):
        return False
    return find_nearest_port(float(lat), float(lon))[0] is not None


def fetch_live_gdelt_event(hours_back=48, require_proceed=True):
    """Find the strongest real supply-chain event in recent GDELT 2.0 files.

    Returns (event, file_timestamp), or (None, None) when there is no live event.
    With require_proceed=False the event is returned even if the gate holds or
    rejects it (the gate result is in event['signal_gate']).
    """
    console.print(Panel(
        f"[bold white]SUPPLYPULSE LIVE INGESTION PROOF[/bold white]\n\n"
        f"[cyan][SYSTEM CLOCK]:[/cyan]      "
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
        f"[cyan][GDELT ENDPOINT]:[/cyan]   "
        f"http://data.gdeltproject.org/gdeltv2/lastupdate.txt\n"
        f"[dim]Scanning for genuine supply chain disruption signals...[/dim]",
        border_style="white",
        title="LIVE DATA VERIFICATION"
    ))

    gdelt_urls         = get_gdelt_urls(hours_back=hours_back)
    best_event         = None
    best_score         = 0
    found_ts           = None
    files_scanned      = 0
    supply_chain_found = False

    console.print(
        f"  [yellow]→[/yellow] Scanning GDELT files — "
        f"supply chain events only (crime/politics rejected)..."
    )

    # First pass — last 2 hours (8 files)
    for ts, url in gdelt_urls[:8]:
        files_scanned += 1
        fetched_ts, df = try_fetch_file(ts, url)
        if df is None:
            continue

        filtered  = df[df[7].isin(TRADING_NATIONS) | df[17].isin(TRADING_NATIONS)]
        filtered  = filtered[pd.to_numeric(filtered[34], errors='coerce') < -2]
        sc_events = filtered[filtered.apply(is_valid_supply_chain_event, axis=1)]
        sc_events = sc_events[sc_events.apply(near_a_port, axis=1)] if len(sc_events) else sc_events

        if len(sc_events) > 0:
            top       = sc_events.apply(score_event, axis=1).idxmax()
            row       = sc_events.loc[top]
            row_score = score_event(row)
            if row_score > best_score:
                best_score         = row_score
                best_event         = row
                found_ts           = ts
                supply_chain_found = True

    # Second pass — scan further back if nothing found
    if best_event is None:
        console.print(
            f"  [yellow]→[/yellow] No valid supply chain event in last 2 hours "
            f"— scanning 48-hour window..."
        )
        for ts, url in gdelt_urls[8:]:
            files_scanned += 1
            fetched_ts, df = try_fetch_file(ts, url)
            if df is None:
                continue

            filtered  = df[df[7].isin(TRADING_NATIONS) | df[17].isin(TRADING_NATIONS)]
            filtered  = filtered[pd.to_numeric(filtered[34], errors='coerce') < -3]
            sc_events = filtered[filtered.apply(is_valid_supply_chain_event, axis=1)]
            sc_events = sc_events[sc_events.apply(near_a_port, axis=1)] if len(sc_events) else sc_events

            if len(sc_events) > 0:
                top       = sc_events.apply(score_event, axis=1).idxmax()
                row       = sc_events.loc[top]
                row_score = score_event(row)
                if row_score > best_score:
                    best_score         = row_score
                    best_event         = row
                    found_ts           = ts
                    supply_chain_found = True

            if best_event is not None and files_scanned >= 20:
                break

    if best_event is None:
        console.print("[red]No valid supply chain disruption detected in last 48 hours.[/red]")
        console.print(
            "[yellow]All events were either non-maritime or rejected "
            "as irrelevant (crime/politics/entertainment).[/yellow]"
        )
        return None, None

    event_row = best_event
    console.print(
        f"  [yellow]→[/yellow] Files scanned: {files_scanned} | "
        f"Supply chain event found: {'Yes' if supply_chain_found else 'Fallback'}"
    )
    console.print(f"  [yellow]→[/yellow] Source file timestamp: {found_ts}")

    # ── Extract event details ─────────────────────────────────────────────────
    event_id   = str(int(event_row[0]))
    event_date = str(event_row[1])
    source_url = str(event_row[60]) if pd.notna(event_row[60]) else "N/A"

    location_raw = str(event_row[51]) if pd.notna(event_row[51]) else ""
    location = location_raw if len(location_raw) > 5 else (
        str(event_row[36]) if pd.notna(event_row[36]) else "Unknown Location"
    )

    lat       = float(event_row[56]) if pd.notna(event_row[56]) else 0
    lon       = float(event_row[57]) if pd.notna(event_row[57]) else 0
    # Missing values stay missing (NaN); the gate then rejects the event.
    goldstein = float(event_row[30]) if pd.notna(event_row[30]) else float('nan')
    tone      = float(event_row[34]) if pd.notna(event_row[34]) else float('nan')
    mentions  = int(event_row[31])   if pd.notna(event_row[31]) else float('nan')

    console.print(f"\n  [yellow]→[/yellow] [cyan][RAW GDELT EVENT ID]:[/cyan] {event_id}")
    console.print(f"  [yellow]→[/yellow] [cyan][NEWS HEADLINE / URL]:[/cyan] {source_url[:80]}")
    console.print(f"  [yellow]→[/yellow] [cyan][EVENT LOCATION]:[/cyan] {location}")
    console.print(
        f"  [yellow]→[/yellow] [cyan][GOLDSTEIN SCORE]:[/cyan] {goldstein} | "
        f"[cyan][TONE]:[/cyan] {tone} | "
        f"[cyan][MENTIONS]:[/cyan] {mentions}"
    )

    # ── Relevance stage first (8 Dec 2026, B2/B19): relevance -> gate -> agents ──────────────────────────────
    # In this standalone demo (require_proceed=True) the event is checked here, before the gate. The API and the
    # dev server pass require_proceed=False; the pipeline (agents/langgraph_orchestrator.py) then applies the same
    # stage. relevance.RelevanceUnavailable is not caught: the demo stops and says why.
    if require_proceed:
        rel = relevance.assess(source_url)
        console.print(f"  [yellow]→[/yellow] [cyan][RELEVANCE]:[/cyan] keywords {rel['keyword_hits'] or 'none'}; "
                      f"score {rel['score'] if rel['score'] is None else round(rel['score'], 3)}; "
                      f"{'relevant' if rel['relevant'] else 'NOT relevant'} (threshold {rel['threshold']})")
        if not rel['relevant']:
            console.print("[yellow]Not about ports, shipping or supply chains: the pipeline is not run.[/yellow]")
            return None, None

    # ── Gap 2: Epistemic confidence check ────────────────────────────────────
    confidence, action, reason = compute_confidence_score(event_row)

    conf_color = 'green' if action == 'PROCEED' else 'yellow' if action == 'MONITOR_AND_HOLD' else 'red'
    console.print(
        f"\n  [yellow]→[/yellow] [cyan][EPISTEMIC CONFIDENCE SCORE]:[/cyan] "
        f"[{conf_color}]{confidence}[/{conf_color}]"
    )
    console.print(
        f"  [yellow]→[/yellow] [cyan][AGENT ACTIVATION DECISION]:[/cyan] "
        f"[{conf_color}]{action}[/{conf_color}]"
    )
    console.print(f"  [yellow]→[/yellow] [cyan][REASON]:[/cyan] {reason}")

    if action == 'REJECTED' and require_proceed:
        console.print(Panel(
            f"[bold red]EVENT REJECTED — PIPELINE NOT ACTIVATED[/bold red]\n\n"
            f"Confidence Score : {confidence}\n"
            f"Reason           : {reason}\n\n"
            f"[dim]This prevents false-alarm rerouting on unverified or "
            f"low-signal events.[/dim]",
            border_style="red"
        ))
        return None, None

    if action == 'MONITOR_AND_HOLD' and require_proceed:
        console.print(Panel(
            f"[bold yellow]MONITOR AND HOLD — LOW CERTAINTY SIGNAL[/bold yellow]\n\n"
            f"Confidence Score : {confidence}\n"
            f"Reason           : {reason}\n\n"
            f"[dim]Event logged. Agents will not be activated until "
            f"confidence ≥ 0.60.[/dim]",
            border_style="yellow"
        ))
        return None, None

    # ── Dataset membership check ──────────────────────────────────────────────
    try:
        all_df = pd.read_parquet(DATA_DIR / 'master_enriched.parquet', columns=['event_id'])
        in_dataset = event_id in all_df['event_id'].astype(str).values
        status = (
            "[red]YES — already in dataset[/red]"
            if in_dataset else
            "[green]NO — genuinely new live event not in dataset[/green]"
        )
    except Exception:
        status = "[yellow]dataset check skipped[/yellow]"

    console.print(f"  [yellow]→[/yellow] [cyan][IN DATASET]:[/cyan] {status}")

    # ── Port mapping (dataset rule: nearest of the 50 ports, only within 800 nm) ──────────────────────────
    nearest_port, min_dist = find_nearest_port(lat, lon) if not (lat == 0 and lon == 0) else (None, None)
    if nearest_port is None:
        console.print(f"[red]No port within {MAX_EVENT_PORT_NM} nm of the live event; it is not mapped to a port.[/red]")
        return None, None

    # ── Severity and rule-based fields: the dataset's rules (OPEN_ITEMS B17, 8 Dec 2026) ─────────────────────
    live_event = build_live_event(
        event_id=event_id, event_date=event_date, location=location, lat=lat, lon=lon, goldstein=goldstein,
        tone=tone, mentions=mentions, source_url=source_url, port=nearest_port, distance_nm=min_dist)
    live_event.update({
        # Gap 2 metadata
        'confidence_score':           confidence,
        'confidence_action':          action,
        'signal_gate':                score_signal(mentions, goldstein, tone),
        'gdelt_file_timestamp':       found_ts,
    })

    return live_event, found_ts


def _or_zero(x):
    """A missing news value counts as 0 for the severity rule and the freight estimate (the dataset never had one:
    enrich_gdelt.py dropped events with fewer than 3 mentions). The gate still sees the missing value and rejects."""
    return 0 if x is None or (isinstance(x, float) and math.isnan(x)) else x


def build_live_event(*, event_id, event_date, location, lat, lon, goldstein, tone, mentions, source_url, port,
                     distance_nm):
    """A live GDELT event in the dataset's format, built with the dataset's rules (B17): severity from
    assign_severity (the original label, as in the development file since 8 Dec 2026), and duration, freight,
    vessels, routes, commodities and decision_* from enrichment_rules.event_rule_fields, the helper the user
    simulator uses too."""
    severity = assign_severity(_or_zero(goldstein), _or_zero(tone), _or_zero(mentions))
    return {
        'event_id':                   event_id,
        'event_date':                 event_date,
        'event_location':             location,
        'event_lat':                  lat,
        'event_lon':                  lon,
        'goldstein_scale':            goldstein,
        'avg_tone':                   tone,
        'num_mentions':               mentions,
        'source_url':                 source_url,
        'data_source':                'GDELT_LIVE_API',
        'nearest_port_id':            port['port_id'],
        'nearest_port_name':          port['name'],
        'nearest_port_country':       port['country'],
        'distance_to_port_nm':        round(distance_nm, 1),
        'port_type':                  port['port_type'],
        'port_strategic_importance':  port['strategic_importance'],
        **event_rule_fields(port, severity, num_mentions=_or_zero(mentions)),
    }


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    console.print(Rule("[bold white]SUPPLYPULSE — LIVE API DEMO[/bold white]"))

    live_event, found_ts = fetch_live_gdelt_event()

    if live_event is None:
        console.print(
            "[red]No high-confidence supply chain event found. "
            "Try again in 15 minutes when GDELT updates.[/red]"
        )
        exit(1)

    console.print(Rule("[bold cyan]DISPATCHING TO GROQ LLM INFERENCE[/bold cyan]", style="cyan"))
    console.print(
        f"  [cyan][GROQ LLM INFERENCE]:[/cyan] Live request dispatching to api.groq.com..."
    )

    start  = time.time()
    result = run_supplypulse(live_event)
    elapsed = round(time.time() - start, 2)

    console.print(f"  [cyan][INFERENCE LATENCY]:[/cyan] {elapsed}s end-to-end 4-agent pipeline")

    proof = {
        'system_clock_utc':      datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'),
        'gdelt_endpoint':        'http://data.gdeltproject.org/gdeltv2/lastupdate.txt',
        'gdelt_file_timestamp':  found_ts,
        'event_id':              live_event['event_id'],
        'source_url':            live_event['source_url'],
        'event_location':        live_event['event_location'],
        'severity':              live_event['severity'],
        'nearest_port':          live_event['nearest_port_name'],
        'epistemic_confidence': {
            'score':   live_event['confidence_score'],
            'action':  live_event['confidence_action'],
            'details': live_event['signal_gate'],
            'reference': ('Inspired by Angelopoulos & Bates (2023); not a conformal method. '
                          'Weights and thresholds are ASSUMPTIONS (agents/confidence.py).'),
        },
        'agent_decision':        result,
        'total_latency_seconds': elapsed
    }

    os.makedirs("experiments/runs", exist_ok=True)   # git-ignored: runs never write tracked files
    with open("experiments/runs/live_proof.json", "w") as f:
        json.dump(proof, f, indent=2, default=str)

    console.print(Rule("[bold green]LIVE PROOF COMPLETE[/bold green]", style="green"))
    console.print(f"\n[bold]Proof saved to: experiments/runs/live_proof.json[/bold]")
    console.print(
        f"[dim]Contains: GDELT endpoint, event ID, clickable URL, "
        f"epistemic confidence score, agent decision — all timestamped.[/dim]"
    )