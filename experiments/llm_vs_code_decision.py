"""LLM vs code: does an LLM make SupplyPulse's routing decision as well as the code, alone or with the solver as a tool?

Protocol: docs/EXPERIMENTS.md "LLM vs code decision: protocol" (fixed 9 Dec 2026, before any Groq call).
Jannelli et al. (2025), journal version, printed p. 29, Appendix 4 Table 1 (three arms).

Arms: code (capped user equilibrium, 0 tokens) / llm_alone / llm_tool (the solver as a tool).
Runs are saved one by one to experiments/runs/llm_vs_code_decision/runs.jsonl, so a day can stop and the next resume.

Run:
  python3 -m experiments.llm_vs_code_decision --gate off --dry-run            # estimate only, no Groq call
  python3 -m experiments.llm_vs_code_decision --gate off --pilot [--used-elsewhere N]
  python3 -m experiments.llm_vs_code_decision --gate off --run [--used-elsewhere N] [--max-runs K]
  python3 -m experiments.llm_vs_code_decision --gate off --report             # result file from the saved runs
"""
import argparse
import hashlib
import math
import inspect
import json
import os
import random
import re
import time
from datetime import datetime, timezone

from agents import evaluation, llm_utils
from agents import route_optimization_agent as route
from agents.reference_data import port_by_id
from experiments import common
from experiments import gap_ablation as ga
from experiments.llm_number_check import check_text, find_numbers, normalise

ARMS = ("code", "llm_alone", "llm_tool")
LLM_ARMS = ("llm_alone", "llm_tool")
STRATA = {"critical": 13, "high": 13, "medium": 12, "low": 12}      # protocol: 50 cases
REPEATS = 2
PILOT_CASE_REPEATS = 4
MAX_TOKENS = 600                 # ASSUMPTION (protocol): low reasoning + a JSON answer; not tuned
MAX_CALLS_TOOL_ARM = 3
DAILY_LIMIT = 175_000            # stop before a run would pass this (the rule is 180K a day)
BOOTSTRAP_RESAMPLES = 2000
PRICES_PER_M = {"input": 0.17, "cached_input": 0.09, "output": 0.36}  # USD per M tokens, BUILD_PLAN 4a
HOLD = "Hold at anchorage"
SOLVER_TOOL = "solve_allocation"
RUN_DIR = common.RUNS_DIR / "llm_vs_code_decision"
RECORDS = RUN_DIR / "runs.jsonl"
# Estimate only (dry run and the daily guard): characters per input token, the LOWEST of the four agents in the
# 9 Dec 2026 Suez replay (3,260 input tokens for 11,285 prompt characters; per agent 3.35-3.73). Lower = safer.
CHARS_PER_TOKEN = 3.35
EXPECTED_ANSWER_TOKENS = 300     # ASSUMPTION for the estimate; the replay's Route answer was 208
EXPECTED_TOOL_CALL_TOKENS = 80   # ASSUMPTION for the estimate (a call with no arguments)
CASE_KEYS = ["nearest_port_id", "severity", "vessels_affected", "duration_hours", "year"]


# ── prompt ────────────────────────────────────────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You plan where ships go when a port, canal or strait is disrupted.
Allocate EVERY ship to exactly one option from the table. Rules:
- Use only option names from the table, written exactly as shown.
- The ships you allocate must add up to the total given.
- A port may not go above 95% of its capacity: the ships you send to a port must not be more than its "room below
  95%" (ships over the whole event). Ships are whole, so a room of 2.38 allows at most 2 ships.
- Open-ocean routes and waiting at a canal have no capacity limit.
- Ships that do not fit as whole ships go to "Hold at anchorage" (they wait offshore until a port has room). The
  ships you allocate, including those held at anchorage, must add up to the total.
- Aim for the shortest travel time for the ships overall.
Answer with JSON only, no other text:
{"allocation": {"<option name>": <whole number of ships>, ...}, "reason": "<one sentence>"}"""

TOOL_PROMPT = (f"\nYou may call the tool {SOLVER_TOOL} once to get the solver's allocation (capacity-constrained "
               "equilibrium) before you answer.")


TOOL_SCHEMA = {"type": "function", "function": {
    "name": SOLVER_TOOL,
    "description": "Returns the solver's allocation of the ships (capacity-constrained Wardrop equilibrium) with the "
                   "travel time of each option.",
    "parameters": {"type": "object", "properties": {}, "required": []}}}


def _fmt(x, nd=2):
    return "-" if x is None else f"{x:.{nd}f}"


def room_ships(room_per_day, days):
    """Room at a port over the whole event, in ships, as shown to the LLM (2 decimals). The whole-ship limit is
    this room: 2.38 allows 2 ships (Tanisha, 9 Dec 2026, after the pilot; replaces the rounded-up cap)."""
    return round(max(0.0, room_per_day * days), 2)


def whole_ship_cap(room):
    return math.floor(room + 1e-9)


def option_rows(alts, days):
    rows = []
    for a in alts:
        C, u = a.get("port_capacity"), a.get("port_utilization")
        load = C * u if C is not None and u is not None else None
        if a.get("wait"):
            kind, room = "wait at canal", None
        elif a.get("congested"):
            kind, room = "port", C * route.RHO_MAX - load
        else:
            kind, room = "open-ocean route", None
        rows.append({"name": a["name"], "type": kind, "distance_nm": a.get("distance_nm"),
                     "sailing_days": a.get("sailing_time_days"), "port_days": a.get("port_time_days"),
                     "capacity_per_day": C if kind == "port" else None,
                     "current_use_per_day": load if kind == "port" else None, "room_below_95_per_day": room,
                     "room_below_95_ships": room_ships(room, days) if kind == "port" else None,
                     "room_at_capacity_ships": room_ships(C - load, days) if kind == "port" else None,
                     "closure_days": a.get("closure_days") if a.get("wait") else None,
                     "canal_room_after_reopening_per_day": (C - load) if a.get("wait") else None})
    return rows


def build_user_prompt(case, alts, arm):
    days = evaluation.event_days(case["duration_hours"])
    port = port_by_id(case["port_id"]) or {}
    lines = [f"Disrupted: {port.get('name', case['port_id'])} ({port.get('port_type', 'port')}), severity "
             f"{case['severity']}, expected duration {case['duration_hours']:.0f} h; event days {days:.2f} "
             "(at least 1).",
             f"Ships to allocate: {case['vessels']} in total ({route.ships_per_day(case['vessels'], case['duration_hours']):.2f} per day).",
             "", "Options (computed by code):",
             "name | type | distance nm | sailing days | port days | capacity/day | current use/day"
             " | room below 95% (ships, whole event) | closure days | canal room after reopening/day"]
    for r in option_rows(alts, days):
        lines.append(" | ".join([r["name"], r["type"], _fmt(r["distance_nm"], 0), _fmt(r["sailing_days"], 3),
                                 _fmt(r["port_days"], 3), _fmt(r["capacity_per_day"]), _fmt(r["current_use_per_day"]),
                                 _fmt(r["room_below_95_ships"]), _fmt(r["closure_days"]),
                                 _fmt(r["canal_room_after_reopening_per_day"])]))
    lines.append(f"{HOLD} | hold | - | - | - | - | - | - | - | -")
    return "\n".join(lines)


def system_prompt(arm):
    return SYSTEM_PROMPT + (TOOL_PROMPT if arm == "llm_tool" else "")


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prompt_template_hash():
    """Changes when the system prompts, the tool (schema, loop, what it returns), the prompt builder, the cap rule or
    the token cap change (pilot rule)."""
    funcs = [build_user_prompt, option_rows, room_ships, whole_ship_cap, validate_plan, code_plan, whole_ship_plan,
             tool_result, run_llm_arm]
    parts = [SYSTEM_PROMPT, TOOL_PROMPT, json.dumps(TOOL_SCHEMA, sort_keys=True), HOLD, f"max_tokens={MAX_TOKENS}",
             f"max_calls_tool_arm={MAX_CALLS_TOOL_ARM}"] + [inspect.getsource(f) for f in funcs]
    return sha256_text("\n".join(parts))


# ── parser and validator ──────────────────────────────────────────────────────────────────────────────────────
def parse_plan(text):
    """{'allocation': {name: int}, 'reason': str} or None (broken JSON). Accepts a ```json fence around the object."""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    alloc = obj.get("allocation") if isinstance(obj, dict) else None
    if not isinstance(alloc, dict):
        return None
    out = {}
    for k, v in alloc.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or v < 0:
            return None
        out[str(k)] = int(v)
    return {"allocation": out, "reason": str(obj.get("reason", ""))}


def validate_plan(plan, case, alts):
    """List of invalid reasons ([] = valid): broken_json, unknown_option, wrong_total, over_95, over_capacity."""
    if plan is None:
        return ["broken_json"]
    reasons = []
    names = {a["name"] for a in alts} | {HOLD}
    if set(plan["allocation"]) - names:
        reasons.append("unknown_option")
    if sum(plan["allocation"].values()) != case["vessels"]:
        reasons.append("wrong_total")
    days = evaluation.event_days(case["duration_hours"])
    for r in option_rows(alts, days):
        n = plan["allocation"].get(r["name"], 0)
        if r["type"] != "port" or n <= 0:
            continue
        if n > r["room_at_capacity_ships"] + 1e-9:
            reasons.append("over_capacity")
        elif n > r["room_below_95_ships"] + 1e-9:
            reasons.append("over_95")
    return sorted(set(reasons))


def parser_hash():
    return sha256_text("".join(inspect.getsource(f) for f in (parse_plan, validate_plan, option_rows, room_ships,
                                                               number_errors)))


# ── code arm, agreement, evaluator ────────────────────────────────────────────────────────────────────────────
def code_plan(case, alts):
    """Arm A, the reference system: the capped user equilibrium exactly as in the main results (fractional ships;
    the excess is held at anchorage). Not checked by the whole-ship validator."""
    per_day = route.ships_per_day(case["vessels"], case["duration_hours"])
    flows = ga.allocations(alts, case["vessels"], case["duration_hours"])[ga.SUPPLYPULSE_STRATEGY]
    ships = {a["name"]: f * case["vessels"] / per_day for a, f in zip(alts, flows) if f > 0}
    held = case["vessels"] - sum(ships.values())
    if held > 1e-9:
        ships[HOLD] = held
    return {"allocation": ships, "flows": flows}


def whole_ship_plan(case, alts):
    """Reference "code (whole ships)": the code's plan in whole ships by largest remainder, never above a port's
    room below 95% as shown to the LLM; ships that do not fit go to hold at anchorage."""
    days = evaluation.event_days(case["duration_hours"])
    caps = {r["name"]: (whole_ship_cap(r["room_below_95_ships"]) if r["type"] == "port" else None)
            for r in option_rows(alts, days)}
    exact = {k: v for k, v in code_plan(case, alts)["allocation"].items() if k != HOLD}
    target = min(case["vessels"], round(sum(exact.values())))
    whole = {k: int(math.floor(v + 1e-9)) if caps[k] is None else min(int(math.floor(v + 1e-9)), caps[k])
             for k, v in exact.items()}
    # largest remainder first; ties broken by name so the plan is reproducible
    for k in sorted(exact, key=lambda k: (-(exact[k] - whole[k]), k)):
        if sum(whole.values()) >= target:
            break
        if caps[k] is None or whole[k] + 1 <= caps[k]:
            whole[k] += 1
    alloc = {k: v for k, v in whole.items() if v > 0}
    if case["vessels"] - sum(alloc.values()) > 0:
        alloc[HOLD] = case["vessels"] - sum(alloc.values())
    return alloc


def shares(alloc):
    total = sum(alloc.values())
    return {k: v / total for k, v in alloc.items() if v > 0} if total else {}


def agreement(code_alloc, llm_alloc):
    """Same option with the most ships (ties: any shared top option counts) and share of ships at the same options."""
    cs, ls = shares(code_alloc), shares(llm_alloc)
    top = lambda s: {k for k, v in s.items() if v == max(s.values())} if s else set()
    return {"same_top_option": bool(top(cs) & top(ls)),
            "share_overlap": sum(min(cs.get(k, 0.0), ls.get(k, 0.0)) for k in set(cs) | set(ls))}


def flows_from_alloc(alloc, case, alts):
    per_day = route.ships_per_day(case["vessels"], case["duration_hours"])
    return [per_day * alloc.get(a["name"], 0) / case["vessels"] for a in alts]


def fair_travel_time(alloc, case, alts):
    """The same fair evaluator as the gap ablation (held ships count as waiting excess demand)."""
    flows = flows_from_alloc(alloc, case, alts)
    per_day = route.ships_per_day(case["vessels"], case["duration_hours"])
    origin = (port_by_id(case["port_id"]) or {}).get("country_code")
    m = ga.evaluate_allocation(alts, flows, case["vessels"], origin, case["year"], per_day, case["duration_hours"])
    return m["travel_time_days"]


def tool_result(case, alts):
    """The solver's plan: its exact (fractional) ships, the same plan in whole ships within each port's room, and
    each option's travel time at the solver's flows."""
    plan = code_plan(case, alts)
    times = {a["name"]: round(route.link_times(a, f)["travel_time_days"], 3) for a, f in zip(alts, plan["flows"])}
    return {"method": "capacity-constrained Wardrop user equilibrium (SupplyPulse)",
            "ships_exact": {k: round(v, 2) for k, v in plan["allocation"].items()},
            "allocation_whole_ships": whole_ship_plan(case, alts), "travel_time_days": times}


def number_errors(sources, reason, allocation):
    """Numbers in the reason that are neither in the prompt or tool result (2% tolerance, llm_number_check) nor an
    exact match to a ship count in the LLM's own JSON allocation (Tanisha, 9 Dec 2026, after the pilot)."""
    own = {float(v) for v in (allocation or {}).values()}
    out = []
    for e in check_text(sources, reason)["not_from_code"]:
        nums = find_numbers(normalise(e["number"]))
        if not (nums and not nums[0][2] and nums[0][1] in own):
            out.append(e)
    return out


# ── LLM calls ─────────────────────────────────────────────────────────────────────────────────────────────────
def _usage(resp):
    meta = getattr(resp, "usage_metadata", None) or {}
    return {"input": int(meta.get("input_tokens") or 0), "output": int(meta.get("output_tokens") or 0),
            "reasoning": int((meta.get("output_token_details") or {}).get("reasoning", 0) or 0),
            "cached_input": int((meta.get("input_token_details") or {}).get("cache_read", 0) or 0)}


def call_llm(llm, messages, sleep=time.sleep):
    """One call with the same retry rules as agents/llm_utils (429: wait 60 s; 3 attempts). (response, usage)."""
    last = None
    for attempt in range(1, llm_utils.MAX_ATTEMPTS + 1):
        try:
            resp = llm.invoke(messages)
            return resp, _usage(resp)
        except Exception as err:  # noqa: BLE001
            last = err
            if attempt == llm_utils.MAX_ATTEMPTS:
                break
            if llm_utils._is_rate_limit(err):
                sleep(llm_utils.RATE_LIMIT_WAIT_SECONDS)
            elif llm_utils._is_timeout(err):
                sleep(llm_utils.TIMEOUT_RETRY_WAIT_SECONDS)
            else:
                break
    raise llm_utils.LLMError(str(last))


def run_llm_arm(llm, case, alts, arm, sleep=time.sleep):
    """Returns (final text, tool_called, calls, token totals, number sources, user prompt, truncated). truncated =
    any call ended with finish_reason "length" (cut off at max_tokens)."""
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
    user = build_user_prompt(case, alts, arm)
    messages = [SystemMessage(content=system_prompt(arm)), HumanMessage(content=user)]
    tokens = {"input": 0, "output": 0, "reasoning": 0, "cached_input": 0}
    sources = system_prompt(arm) + "\n" + user
    model = llm.bind_tools([TOOL_SCHEMA]) if arm == "llm_tool" else llm
    tool_called, calls, truncated = False, 0, False
    while True:
        resp, u = call_llm(model, messages, sleep)
        calls += 1
        truncated = truncated or llm_utils._finish_reason(resp) == "length"
        tokens = {k: tokens[k] + u[k] for k in tokens}
        tool_calls = getattr(resp, "tool_calls", None) or []
        if arm == "llm_tool" and tool_calls and calls < MAX_CALLS_TOOL_ARM:
            tool_called = True
            messages.append(resp)
            result = json.dumps(tool_result(case, alts))
            sources += "\n" + result
            for tc in tool_calls:
                messages.append(ToolMessage(content=result, tool_call_id=tc.get("id") or "call"))
            continue
        return (getattr(resp, "content", "") or "").strip(), tool_called, calls, tokens, sources, user, truncated


def cost_usd(tokens):
    paid_input = tokens["input"] - tokens["cached_input"]
    return (paid_input * PRICES_PER_M["input"] + tokens["cached_input"] * PRICES_PER_M["cached_input"]
            + tokens["output"] * PRICES_PER_M["output"]) / 1e6


# ── cases ─────────────────────────────────────────────────────────────────────────────────────────────────────
def case_id(c):
    return f"{c['port_id']}-{c['severity']}-{c['vessels']}-{int(c['duration_hours'])}-{c['year']}"


def select_cases(df, strata=STRATA, seed=common.SEED):
    """Distinct cases (gap-ablation keys), stratified by severity, sampled with the seed; cases with no candidates
    are skipped. Interleaved by severity so the pilot covers every severity."""
    df = df.assign(year=df["event_date"].astype(str).str[:4].astype(int))
    counts = df.groupby(CASE_KEYS).size().reset_index(name="events").sort_values(CASE_KEYS)
    picked = {}
    for sev, n in strata.items():
        pool = counts[counts["severity"] == sev].reset_index(drop=True)
        order = list(range(len(pool)))
        random.Random(f"{seed}-{sev}").shuffle(order)
        chosen = []
        for i in order:
            r = pool.iloc[i]
            c = {"port_id": r["nearest_port_id"], "severity": sev, "vessels": int(r["vessels_affected"]),
                 "duration_hours": float(r["duration_hours"]), "year": int(r["year"]), "events": int(r["events"])}
            try:
                route.get_alternate_ports(c["port_id"], sev, c["vessels"], c["duration_hours"])
            except (route.UnknownPortError, route.NoAlternatesError):
                continue
            c["case_id"] = case_id(c)
            chosen.append(c)
            if len(chosen) == n:
                break
        if len(chosen) < n:
            raise RuntimeError(f"only {len(chosen)} usable {sev} cases (need {n})")
        picked[sev] = chosen
    out = []
    for i in range(max(strata.values())):
        out += [picked[s][i] for s in strata if i < len(picked[s])]
    return out


def load_cases():
    df = common.load_dev(columns=["nearest_port_id", "severity", "vessels_affected", "duration_hours", "event_date"])
    df, _ = ga.apply_demand(df, "portwatch")
    return select_cases(df)


def run_order(cases):
    """(case, repeat) in order: repeat 1 for every case, then repeat 2. The first PILOT_CASE_REPEATS are the pilot."""
    return [(c, r) for r in range(1, REPEATS + 1) for c in cases]


# ── estimate and budget ───────────────────────────────────────────────────────────────────────────────────────
def estimate_run(case, alts):
    """{arm: (expected tokens, worst-case tokens)} for one case-repeat."""
    out = {}
    for arm in LLM_ARMS:
        inp = (len(system_prompt(arm)) + len(build_user_prompt(case, alts, arm))) / CHARS_PER_TOKEN
        if arm == "llm_alone":
            out[arm] = (inp + EXPECTED_ANSWER_TOKENS, inp + MAX_TOKENS)
        else:
            inp1 = inp + len(json.dumps(TOOL_SCHEMA)) / CHARS_PER_TOKEN
            inp2 = inp1 + EXPECTED_TOOL_CALL_TOKENS + len(json.dumps(tool_result(case, alts))) / CHARS_PER_TOKEN
            out[arm] = (inp1 + EXPECTED_TOOL_CALL_TOKENS + inp2 + EXPECTED_ANSWER_TOKENS,
                        inp1 + MAX_TOKENS + inp2 + MAX_TOKENS)
    return out


def load_records(path=RECORDS):
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def tokens_today(records, today=None):
    today = today or datetime.now(timezone.utc).date().isoformat()
    return sum(r["tokens"]["input"] + r["tokens"]["output"] for r in records if r["utc"][:10] == today)


def guard(used_today, worst_next, limit=DAILY_LIMIT):
    """True if the next run may start without passing the daily limit."""
    return used_today + worst_next <= limit


# ── one run ───────────────────────────────────────────────────────────────────────────────────────────────────
def run_one(llm, case, repeat, arm, pilot, git, sleep=time.sleep):
    alts = route.get_alternate_ports(case["port_id"], case["severity"], case["vessels"], case["duration_hours"])
    code = code_plan(case, alts)["allocation"]
    code_whole = whole_ship_plan(case, alts)
    rec = {"case_id": case["case_id"], "severity": case["severity"], "repeat": repeat, "arm": arm, "pilot": pilot,
           "model": llm_utils.MODEL_NAME, "temperature": llm_utils.TEMPERATURE,
           "reasoning_effort": llm_utils.REASONING_EFFORT, "max_tokens": MAX_TOKENS,
           "prompt_template_hash": prompt_template_hash(), "parser_hash": parser_hash(), **git,
           "utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    # An API failure after the retries (no response: bad key, network, rate limit) raises LLMError and stops the run
    # WITHOUT a record, so it is resumed later; it is not the model's answer. An empty answer is broken JSON.
    text, tool_called, calls, tokens, sources, user, truncated = run_llm_arm(llm, case, alts, arm, sleep)
    status = "answered" if text else "empty_answer"
    plan = parse_plan(text)
    # A truncated call is its own invalid category (Tanisha, 9 Dec 2026, before the pilot), even if the cut-off
    # answer happens to parse.
    invalid = sorted(set(validate_plan(plan, case, alts)) | ({"truncated"} if truncated else set()))
    rec.update({"status": status, "text": text, "truncated": truncated, "prompt_sha256": sha256_text(system_prompt(arm) + "\n" + user),
                "calls": calls, "tokens": tokens, "cost_usd": cost_usd(tokens), "invalid_reasons": invalid,
                "valid": not invalid, "allocation": plan["allocation"] if plan else None,
                "reason": plan["reason"] if plan else None, "code_allocation": code,
                "code_whole_ships_allocation": code_whole})
    if arm == "llm_tool":
        rec["tool_called"] = tool_called
    if plan and plan["reason"]:
        rec["number_errors"] = len(number_errors(sources, plan["reason"], plan["allocation"]))
    else:
        rec["number_errors"] = None
    if not invalid:
        rec["agreement"] = agreement(code, plan["allocation"])
        rec["agreement_whole_ships"] = agreement(code_whole, plan["allocation"])
        rec["travel_time_days"] = fair_travel_time(plan["allocation"], case, alts)
    return rec


def append_record(rec, path=RECORDS):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def run(llm, cases, pilot_only, used_elsewhere, max_runs=None, path=RECORDS, sleep=time.sleep, git=None):
    """Run the next case-repeats not yet saved (both LLM arms each), within the daily guard. Records are marked as
    pilot only when run with pilot_only (the first PILOT_CASE_REPEATS case-repeats)."""
    if git is None:
        state = common.capture_git_state()
        git = {"git_commit": state["commit"], "git_dirty": state["dirty"]}
    if git["git_dirty"] is not False:
        raise SystemExit("git tree is dirty: commit first (Groq runs are refused on a dirty tree)")
    # Done = saved under the CURRENT prompt template and parser; after a change, earlier runs are not reused (the
    # pilot rule then excludes the pilot runs and the same case-repeats run again as main runs).
    tpl, prs = prompt_template_hash(), parser_hash()
    done = {(r["case_id"], r["repeat"], r["arm"]) for r in load_records(path)
            if r["prompt_template_hash"] == tpl and r["parser_hash"] == prs}
    order = run_order(cases)
    todo = order[:PILOT_CASE_REPEATS] if pilot_only else order
    n = 0
    for case, repeat in todo:
        arms = [a for a in LLM_ARMS if (case["case_id"], repeat, a) not in done]
        if not arms:
            continue
        if max_runs is not None and n >= max_runs:
            break
        alts = route.get_alternate_ports(case["port_id"], case["severity"], case["vessels"], case["duration_hours"])
        worst = sum(estimate_run(case, alts)[a][1] for a in arms)
        used = tokens_today(load_records(path)) + used_elsewhere
        if not guard(used, worst):
            print(f"stopped: {used:,} tokens used today + up to {worst:,.0f} for the next run > {DAILY_LIMIT:,}")
            break
        for arm in arms:
            try:
                rec = run_one(llm, case, repeat, arm, pilot=pilot_only, git=git, sleep=sleep)
            except llm_utils.LLMError as e:
                print(f"stopped: API failure after retries ({e}); nothing saved for this run, resume later")
                return n
            append_record(rec, path)
            print(f"{case['case_id']} r{repeat} {arm:<9} valid={rec['valid']} {rec['invalid_reasons']} "
                  f"tokens {rec['tokens']['input']}+{rec['tokens']['output']}")
        n += 1
    return n


# ── report ────────────────────────────────────────────────────────────────────────────────────────────────────
def bootstrap_ci(values_by_case, stat, resamples=BOOTSTRAP_RESAMPLES, seed=common.SEED):
    """Percentile 95% CI, resampling CASES (each with all its repeats). values_by_case: {case_id: [values]}."""
    ids = sorted(k for k, v in values_by_case.items() if v)
    if not ids:
        return None
    rng = random.Random(seed)
    stats = []
    for _ in range(resamples):
        sample = [x for _ in ids for x in values_by_case[ids[rng.randrange(len(ids))]]]
        stats.append(stat(sample))
    stats.sort()
    return [stats[int(0.025 * (resamples - 1))], stats[int(0.975 * (resamples - 1))]]


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def usable_records(records):
    """Pilot runs count only if the prompt template and parser are unchanged after the pilot (pilot rule). The main
    runs must all share one prompt template (no prompt change after the main runs start)."""
    main = [r for r in records if not r["pilot"]]
    pilot = [r for r in records if r["pilot"]]
    templates = {r["prompt_template_hash"] for r in main}
    if len(templates) > 1:
        raise RuntimeError("the prompt template changed during the main runs")
    if not main:
        return pilot, True
    ref = main[0]
    keep = all(r["prompt_template_hash"] == ref["prompt_template_hash"] and r["parser_hash"] == ref["parser_hash"]
               for r in pilot)
    return (pilot + main if keep else main), keep


INVALID_KINDS = ("truncated", "broken_json", "unknown_option", "wrong_total", "over_95", "over_capacity")
REFS = ("code", "code_whole_ships")


def _top(alloc):
    s = shares(alloc)
    return {k for k, v in s.items() if v == max(s.values())} if s else set()


def _by_case(rs, key):
    """{case_id: [key(r) for its runs, None dropped]} for the cluster bootstrap (cases resampled with repeats)."""
    out = {}
    for r in rs:
        v = key(r)
        out.setdefault(r["case_id"], [])
        if v is not None:
            out[r["case_id"]].append(v)
    return out


def _stat(rs, key):
    """Mean over runs where key is not None, its n, and the case-bootstrap 95% CI."""
    vals = [key(r) for r in rs if key(r) is not None]
    return {"mean": mean(vals), "n": len(vals), "ci95": bootstrap_ci(_by_case(rs, key), mean)}


def comparison(rs, refs):
    """Agreement and fair-evaluator travel time on valid plans, against each reference (LLM minus reference)."""
    agree_key = {"code": "agreement", "code_whole_ships": "agreement_whole_ships"}
    out = {"valid_runs": sum(r["valid"] for r in rs),
           "travel_time_days": _stat(rs, lambda r: r["travel_time_days"] if r["valid"] else None)}
    for ref in REFS:
        out[f"vs_{ref}"] = {
            "same_top_option": _stat(rs, lambda r: float(r[agree_key[ref]]["same_top_option"]) if r["valid"] else None),
            "share_overlap": _stat(rs, lambda r: r[agree_key[ref]]["share_overlap"] if r["valid"] else None),
            "travel_time_minus_ref_days": _stat(
                rs, lambda r: r["travel_time_days"] - refs[ref][r["case_id"]] if r["valid"] else None)}
    return out


def repeat_consistency(rs):
    """Share of cases whose two repeats (both valid) give the same top option, and exactly the same plan."""
    by = {}
    for r in rs:
        by.setdefault(r["case_id"], {})[r["repeat"]] = r
    pairs = [(d[1], d[2]) for d in by.values() if 1 in d and 2 in d]
    both = [(a, b) for a, b in pairs if a["valid"] and b["valid"]]
    return {"cases_with_both_repeats": len(pairs), "cases_both_valid": len(both),
            "same_top_option": mean([float(_top(a["allocation"]) == _top(b["allocation"])) for a, b in both]),
            "same_plan": mean([float(a["allocation"] == b["allocation"]) for a, b in both]),
            "same_answer_text": mean([float(a["text"] == b["text"]) for a, b in pairs])}


def summarise_arm(recs, arm, refs):
    rs = [r for r in recs if r["arm"] == arm]
    with_reason = [r for r in rs if r["number_errors"] is not None]
    case_repeats = {(r["case_id"], r["repeat"]) for r in rs}
    tok = lambda r: r["tokens"]["input"] + r["tokens"]["output"]
    out = {"runs": len(rs),
           "invalid_rate": _stat(rs, lambda r: 0.0 if r["valid"] else 1.0),
           "invalid_reasons": {k: sum(k in r["invalid_reasons"] for r in rs) for k in INVALID_KINDS},
           "invalid_plans": [{"case_id": r["case_id"], "repeat": r["repeat"], "reasons": r["invalid_reasons"],
                              "status": r["status"]} for r in rs if not r["valid"]],
           "truncation_rate": _stat(rs, lambda r: float(r["truncated"])),
           "number_error_rate": {**_stat(rs, lambda r: float(r["number_errors"] > 0)
                                         if r["number_errors"] is not None else None),
                                 "runs_with_a_reason": len(with_reason),
                                 "errors_per_run": mean([r["number_errors"] for r in with_reason])},
           **comparison(rs, refs),
           "repeat_consistency": repeat_consistency(rs),
           "tokens": {"case_repeats": len(case_repeats), "total": sum(tok(r) for r in rs),
                      "per_case_repeat": mean([tok(r) for r in rs]),
                      "input_per_case_repeat": mean([r["tokens"]["input"] for r in rs]),
                      "cached_input_per_case_repeat": mean([r["tokens"]["cached_input"] for r in rs]),
                      "output_per_case_repeat": mean([r["tokens"]["output"] for r in rs]),
                      "reasoning_per_case_repeat": mean([r["tokens"]["reasoning"] for r in rs]),
                      "calls_per_case_repeat": mean([r["calls"] for r in rs])},
           "cost_usd": {"total": sum(r["cost_usd"] for r in rs), "per_case_repeat": mean([r["cost_usd"] for r in rs])}}
    if arm == "llm_tool":
        out["tool_call_rate"] = _stat(rs, lambda r: float(r["tool_called"]))
        out["tool_call_rate_by_severity"] = {
            s: {"rate": mean([float(r["tool_called"]) for r in rs if r["severity"] == s]),
                "runs": sum(r["severity"] == s for r in rs)} for s in STRATA}
        out["by_tool_called"] = {
            "called": {"runs": sum(r["tool_called"] for r in rs),
                       **comparison([r for r in rs if r["tool_called"]], refs)},
            "not_called": {"runs": sum(not r["tool_called"] for r in rs),
                           **comparison([r for r in rs if not r["tool_called"]], refs)}}
    return out


# ── descriptive post-hoc check (added after seeing the results, not pre-registered) ──────────────────────────
_NUMERIC_STRING = re.compile(r"^\s*\d+(?:\.0+)?\s*$")


def parse_plan_lenient(text):
    """As parse_plan, but a ship count written as a numeric string ("2") is read as the number. Post-hoc only."""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    alloc = obj.get("allocation") if isinstance(obj, dict) else None
    if not isinstance(alloc, dict):
        return None
    fixed = {k: (float(v) if isinstance(v, str) and _NUMERIC_STRING.match(v) else v) for k, v in alloc.items()}
    return parse_plan(json.dumps({"allocation": fixed, "reason": obj.get("reason", "")}))


def lenient_records(recs, cases):
    """Re-judge the SAVED answers with the lenient parser (no new LLM call). Truncated runs stay invalid."""
    by_id = {c["case_id"]: c for c in cases}
    out = []
    for r in recs:
        c = by_id[r["case_id"]]
        alts = route.get_alternate_ports(c["port_id"], c["severity"], c["vessels"], c["duration_hours"])
        plan = parse_plan_lenient(r["text"])
        invalid = sorted(set(validate_plan(plan, c, alts)) | ({"truncated"} if r["truncated"] else set()))
        n = dict(r, invalid_reasons=invalid, valid=not invalid, allocation=plan["allocation"] if plan else None,
                 changed=(not invalid) != r["valid"])
        if not invalid:
            n["agreement"] = agreement(code_plan(c, alts)["allocation"], plan["allocation"])
            n["agreement_whole_ships"] = agreement(whole_ship_plan(c, alts), plan["allocation"])
            n["travel_time_days"] = fair_travel_time(plan["allocation"], c, alts)
        out.append(n)
    return out


def post_hoc_numeric_strings(recs, cases, refs, main):
    lenient = lenient_records(recs, cases)
    out = {"label": "descriptive, added after seeing the results (not pre-registered): saved answers re-parsed "
                    "accepting numeric strings (\"2\" as 2); no new Groq calls"}
    for arm in LLM_ARMS:
        rs = [r for r in lenient if r["arm"] == arm]
        cmp = comparison(rs, refs)
        out[arm] = {"runs_changed_to_valid": [{"case_id": r["case_id"], "repeat": r["repeat"]}
                                              for r in rs if r["changed"]],
                    "invalid_rate": _stat(rs, lambda r: 0.0 if r["valid"] else 1.0),
                    "invalid_rate_main": main[arm]["invalid_rate"]["mean"],
                    **cmp}
    return out


def report(cases, records):
    recs, pilot_counted = usable_records(records)
    refs = {"code": {}, "code_whole_ships": {}}
    for c in cases:
        alts = route.get_alternate_ports(c["port_id"], c["severity"], c["vessels"], c["duration_hours"])
        refs["code"][c["case_id"]] = fair_travel_time(code_plan(c, alts)["allocation"], c, alts)
        refs["code_whole_ships"][c["case_id"]] = fair_travel_time(whole_ship_plan(c, alts), c, alts)
    # per-case travel times are stored so figures can pair each saved LLM run with its reference (no rerun)
    ref_out = {k: {"travel_time_days": mean(list(v.values())), "n_cases": len(v),
                   "travel_time_days_ci": bootstrap_ci({c: [t] for c, t in v.items()}, mean),
                   "per_case_travel_time_days": dict(sorted(v.items()))} for k, v in refs.items()}
    arms = {arm: summarise_arm(recs, arm, refs) for arm in LLM_ARMS}
    return {"cases": len(cases), "case_repeats_per_arm": {a: arms[a]["tokens"]["case_repeats"] for a in LLM_ARMS},
            "pilot_counted": pilot_counted, "references": ref_out, **arms,
            "post_hoc_numeric_strings": post_hoc_numeric_strings(recs, cases, refs, arms),
            "settings": {"model": llm_utils.MODEL_NAME, "temperature": llm_utils.TEMPERATURE,
                         "reasoning_effort": llm_utils.REASONING_EFFORT, "max_tokens": MAX_TOKENS,
                         "prompt_template_hashes": sorted({r["prompt_template_hash"] for r in recs}),
                         "parser_hashes": sorted({r["parser_hash"] for r in recs}),
                         "run_commits": sorted({r["git_commit"] for r in recs}),
                         "runs_git_dirty": sorted({r["git_dirty"] for r in recs})}}


def dry_run(cases):
    rows, exp, worst = [], 0.0, 0.0
    for c in cases:
        alts = route.get_alternate_ports(c["port_id"], c["severity"], c["vessels"], c["duration_hours"])
        e = estimate_run(c, alts)
        rows.append((c["case_id"], len(alts), e))
        exp += REPEATS * sum(v[0] for v in e.values())
        worst += REPEATS * sum(v[1] for v in e.values())
    pilot = run_order(cases)[:PILOT_CASE_REPEATS]
    pe = pw = 0.0
    for c, _ in pilot:
        alts = route.get_alternate_ports(c["port_id"], c["severity"], c["vessels"], c["duration_hours"])
        e = estimate_run(c, alts)
        pe += sum(v[0] for v in e.values())
        pw += sum(v[1] for v in e.values())
    return {"cases": len(cases), "case_repeats": len(cases) * REPEATS, "llm_calls_min": len(cases) * REPEATS * 2,
            "expected_tokens": exp, "worst_case_tokens": worst, "pilot_expected": pe, "pilot_worst": pw,
            "per_case": rows}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--gate", choices=["off"], required=True,
                   help="gate setting (protocol: off, so the sample can be stratified by severity)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--pilot", action="store_true")
    g.add_argument("--run", action="store_true")
    g.add_argument("--report", action="store_true")
    p.add_argument("--used-elsewhere", type=int, default=0, help="Groq tokens already used today outside this script")
    p.add_argument("--max-runs", type=int, default=None)
    args = p.parse_args(argv)
    common.require_gate_setting(False)
    os.environ["SUPPLYPULSE_STATIC_UTIL"] = "1"
    os.environ["SUPPLYPULSE_QUIET"] = "1"
    cases = load_cases()
    if args.dry_run:
        d = dry_run(cases)
        by_sev = {}
        for c in cases:
            by_sev[c["severity"]] = by_sev.get(c["severity"], 0) + 1
        print(f"cases {d['cases']} {by_sev}; case-repeats {d['case_repeats']}; LLM calls at least {d['llm_calls_min']}")
        print(f"pilot (first {PILOT_CASE_REPEATS} case-repeats): expected {d['pilot_expected']:,.0f}, "
              f"worst {d['pilot_worst']:,.0f} tokens")
        print(f"all runs: expected {d['expected_tokens']:,.0f}, worst case {d['worst_case_tokens']:,.0f} tokens")
        return
    if args.report:
        common.capture_git_state()
        res = report(cases, load_records())
        path = common.write_result("llm_vs_code_decision", res, {
            "enforce_gate": False, "gate_role": "off: stratified by severity (protocol)",
            "dataset_split": "development", "llm_enabled": True, **res["settings"]})
        print(f"written: {path}")
        return
    os.environ.pop("SUPPLYPULSE_NO_LLM", None)
    llm = llm_utils.get_llm(MAX_TOKENS)
    n = run(llm, cases, pilot_only=args.pilot, used_elsewhere=args.used_elsewhere, max_runs=args.max_runs)
    print(f"case-repeats run now: {n}")


if __name__ == "__main__":
    main()
