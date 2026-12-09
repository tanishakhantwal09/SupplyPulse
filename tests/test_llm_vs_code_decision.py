"""LLM vs code decision (Stage 2b): the 0-token parts. No Groq call: every LLM here is a fake."""
import json
from datetime import datetime, timezone

import pytest
from langchain_core.messages import AIMessage

from agents import llm_utils
from agents import route_optimization_agent as route
from experiments import llm_vs_code_decision as m


def _case(port_id="P025", severity="critical", vessels=34, hours=144.0, year=2024):
    c = {"port_id": port_id, "severity": severity, "vessels": vessels, "duration_hours": hours, "year": year,
         "events": 1}
    c["case_id"] = m.case_id(c)
    return c


def _alts(c):
    return route.get_alternate_ports(c["port_id"], c["severity"], c["vessels"], c["duration_hours"])


def _msg(content="", tool_calls=None, inp=100, out=50):
    return AIMessage(content=content, tool_calls=tool_calls or [],
                     usage_metadata={"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out,
                                     "output_token_details": {"reasoning": 5}})


class FakeLLM:
    """Returns scripted messages in order; records what it was sent."""

    def __init__(self, script):
        self.script, self.sent, self.tools = list(script), [], None

    def bind_tools(self, tools):
        self.tools = tools
        return self

    def invoke(self, messages):
        self.sent.append(list(messages))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _answer(alloc, reason="Shortest travel time."):
    return json.dumps({"allocation": alloc, "reason": reason})


# ── parser ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_parse_plan_accepts_json_and_a_fence():
    p = m.parse_plan('```json\n{"allocation": {"A": 3, "B": 2}, "reason": "ok"}\n```')
    assert p == {"allocation": {"A": 3, "B": 2}, "reason": "ok"}
    assert m.parse_plan('{"allocation": {"A": 3.0}}')["allocation"] == {"A": 3}


@pytest.mark.parametrize("text", ["", "no json here", '{"allocation": {"A": 2.5}}', '{"allocation": {"A": -1}}',
                                  '{"allocation": {"A": true}}', '{"allocation": [1, 2]}', '{"allocation": {"A": 1}',
                                  '{"plan": {"A": 1}}'])
def test_parse_plan_rejects_broken_answers(text):
    assert m.parse_plan(text) is None


# ── validator ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_validator_finds_each_kind_of_invalid_plan():
    c = _case()
    alts = _alts(c)
    rows = {r["name"]: r for r in m.option_rows(alts, 6.0)}
    felix = rows["Port of Felixstowe"]
    assert m.validate_plan(None, c, alts) == ["broken_json"]
    assert m.validate_plan({"allocation": {"Port of Atlantis": 34}}, c, alts) == ["unknown_option"]
    assert m.validate_plan({"allocation": {"Port of Antwerp-Bruges": 33}}, c, alts) == ["wrong_total"]
    over95 = felix["max_ships"] + 1
    assert over95 <= felix["max_ships_at_capacity"]
    assert m.validate_plan({"allocation": {"Port of Felixstowe": over95, "Port of Antwerp-Bruges": 34 - over95}},
                           c, alts) == ["over_95"]
    big = _case(vessels=400)
    assert "over_capacity" in m.validate_plan({"allocation": {"Port of Felixstowe": 400}}, big, _alts(big))
    assert m.validate_plan({"allocation": {"Port of Antwerp-Bruges": 30, m.HOLD: 4}}, c, alts) == []


def test_max_ships_is_room_times_days_rounded_up():
    assert m.max_ships(2.32, 6.0) == 14          # 13.92 -> 14
    assert m.max_ships(2.0, 6.0) == 12           # exact: no extra ship
    assert m.max_ships(-1.0, 6.0) == 0


def test_every_code_plan_is_valid_for_the_50_cases():
    cases = m.load_cases()
    assert len(cases) == 50
    assert {s: sum(c["severity"] == s for c in cases) for s in m.STRATA} == m.STRATA
    for c in cases:
        alts = _alts(c)
        plan = m.code_plan(c, alts)
        assert sum(plan["allocation"].values()) == c["vessels"]
        assert m.validate_plan({"allocation": plan["allocation"], "reason": ""}, c, alts) == []


def test_case_selection_is_reproducible_and_interleaved():
    a, b = m.load_cases(), m.load_cases()
    assert [c["case_id"] for c in a] == [c["case_id"] for c in b]
    assert [c["severity"] for c in a[:4]] == ["critical", "high", "medium", "low"]   # the pilot covers all four
    assert len({c["case_id"] for c in a}) == 50


def test_code_plan_holds_the_excess_at_anchorage():
    c = _case(port_id="P001", vessels=3000)
    plan = m.code_plan(c, _alts(c))
    assert plan["allocation"].get(m.HOLD, 0) > 0 and sum(plan["allocation"].values()) == 3000


# ── agreement, evaluator, bootstrap ───────────────────────────────────────────────────────────────────────────
def test_agreement():
    assert m.agreement({"A": 6, "B": 4}, {"A": 6, "B": 4}) == {"same_top_option": True, "share_overlap": 1.0}
    assert m.agreement({"A": 10}, {"B": 10}) == {"same_top_option": False, "share_overlap": 0.0}
    a = m.agreement({"A": 6, "B": 4}, {"A": 4, "B": 6})
    assert a["same_top_option"] is False and a["share_overlap"] == pytest.approx(0.8)
    assert m.agreement({"A": 5, "B": 5}, {"B": 7, "C": 3})["same_top_option"] is True    # tie at the top shares B


def test_fair_travel_time_matches_the_gap_ablation_for_the_code_plan():
    from experiments import gap_ablation as ga
    c = _case()
    alts = _alts(c)
    t = m.fair_travel_time(m.code_plan(c, alts)["allocation"], c, alts)
    ref = ga.evaluate_case(c["port_id"], c["severity"], c["vessels"], c["duration_hours"], c["year"])
    assert t == pytest.approx(ref[ga.SUPPLYPULSE_STRATEGY]["travel_time_days"], rel=0.02)   # whole ships vs flows


def test_bootstrap_is_deterministic_and_resamples_cases():
    data = {"a": [1.0, 1.0], "b": [0.0, 0.0], "c": [1.0, 0.0]}
    ci1, ci2 = m.bootstrap_ci(data, m.mean), m.bootstrap_ci(data, m.mean)
    assert ci1 == ci2 and 0.0 <= ci1[0] <= 0.5 <= ci1[1] <= 1.0
    assert m.bootstrap_ci({"a": [2.0], "b": [2.0]}, m.mean) == [2.0, 2.0]
    assert m.bootstrap_ci({"a": []}, m.mean) is None


# ── LLM loop with a fake LLM ──────────────────────────────────────────────────────────────────────────────────
def test_llm_alone_is_one_call():
    c = _case()
    fake = FakeLLM([_msg(_answer({"Port of Antwerp-Bruges": 20, "Port of Felixstowe": 14}))])
    text, tool_called, calls, tokens, _, user, _ = m.run_llm_arm(fake, c, _alts(c), "llm_alone")
    assert calls == 1 and tool_called is False and fake.tools is None
    assert tokens == {"input": 100, "output": 50, "reasoning": 5, "cached_input": 0}
    assert "max ships" in user and m.HOLD in user


def test_tool_arm_calls_the_solver_and_then_answers():
    c = _case()
    fake = FakeLLM([_msg(tool_calls=[{"name": m.SOLVER_TOOL, "args": {}, "id": "t1"}]),
                    _msg(_answer({"Port of Antwerp-Bruges": 20, "Port of Felixstowe": 14}))])
    text, tool_called, calls, tokens, sources, _, _ = m.run_llm_arm(fake, c, _alts(c), "llm_tool")
    assert tool_called and calls == 2 and tokens["input"] == 200
    assert fake.tools == [m.TOOL_SCHEMA]
    tool_msg = fake.sent[1][-1]
    assert json.loads(tool_msg.content)["allocation"] == m.code_plan(c, _alts(c))["allocation"]
    assert "Wardrop" in sources                                   # tool output counts as a number source


def test_tool_arm_stops_after_three_calls():
    c = _case()
    call = _msg(tool_calls=[{"name": m.SOLVER_TOOL, "args": {}, "id": "t"}])
    fake = FakeLLM([call, call, call])
    _, tool_called, calls, _, _, _, _ = m.run_llm_arm(fake, c, _alts(c), "llm_tool")
    assert calls == m.MAX_CALLS_TOOL_ARM and tool_called


def test_rate_limit_waits_then_retries():
    waits = []
    fake = FakeLLM([RuntimeError("429 rate limit"), _msg("{}")])
    resp, u = m.call_llm(fake, [], sleep=waits.append)
    assert waits == [llm_utils.RATE_LIMIT_WAIT_SECONDS] and u["input"] == 100


# ── records, resume, guard, pilot rule ────────────────────────────────────────────────────────────────────────
GIT = {"git_commit": "abc1234", "git_dirty": False}


def _script_for(cases, n_case_repeats):
    out = []
    for c, _ in m.run_order(cases)[:n_case_repeats]:
        plan = json.dumps({"allocation": m.code_plan(c, _alts(c))["allocation"], "reason": "As the solver."})
        out += [_msg(plan), _msg(tool_calls=[{"name": m.SOLVER_TOOL, "args": {}, "id": "t"}]), _msg(plan)]
    return out


def test_run_records_resume_and_pilot(tmp_path):
    cases = [_case(), _case(port_id="P001", vessels=500)]
    path = tmp_path / "runs.jsonl"
    fake = FakeLLM(_script_for(cases, 4))
    assert m.run(fake, cases, pilot_only=True, used_elsewhere=0, max_runs=3, path=path, git=GIT) == 3
    recs = m.load_records(path)
    assert len(recs) == 6 and [r["pilot"] for r in recs] == [True] * 6
    r = recs[1]
    for key in ("model", "temperature", "reasoning_effort", "max_tokens", "prompt_template_hash", "parser_hash",
                "prompt_sha256", "git_commit", "git_dirty", "tool_called"):
        assert key in r
    assert r["model"] == llm_utils.MODEL_NAME and r["temperature"] == llm_utils.TEMPERATURE
    assert all(x["valid"] and x["agreement"]["share_overlap"] == 1.0 for x in recs)
    # resume: only the 4th case-repeat is left
    assert m.run(fake, cases, pilot_only=False, used_elsewhere=0, path=path, git=GIT) == 1
    recs = m.load_records(path)
    assert len(recs) == 8 and not fake.script and [r["pilot"] for r in recs[6:]] == [False, False]


def test_runs_under_an_old_prompt_are_run_again(tmp_path, monkeypatch):
    cases = [_case()]
    path = tmp_path / "runs.jsonl"
    m.run(FakeLLM(_script_for(cases, 1)), cases, pilot_only=True, used_elsewhere=0, max_runs=1, path=path, git=GIT)
    monkeypatch.setattr(m, "SYSTEM_PROMPT", m.SYSTEM_PROMPT + " (changed after the pilot)")
    fake = FakeLLM(_script_for(cases, 1))
    assert m.run(fake, cases, pilot_only=False, used_elsewhere=0, max_runs=1, path=path, git=GIT) == 1
    recs, kept = m.usable_records(m.load_records(path))
    assert kept is False and all(not r["pilot"] for r in recs) and len(recs) == 2


def test_dirty_tree_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="dirty"):
        m.run(FakeLLM([]), [_case()], False, 0, path=tmp_path / "r.jsonl", git={"git_commit": "x", "git_dirty": True})


def test_daily_guard_stops_before_the_limit(tmp_path):
    cases = [_case()]
    path = tmp_path / "runs.jsonl"
    assert m.guard(170_000, 4_000) and not m.guard(172_000, 4_000)
    assert m.run(FakeLLM([]), cases, False, used_elsewhere=m.DAILY_LIMIT, path=path, git=GIT) == 0
    today = datetime.now(timezone.utc).date().isoformat()
    recs = [{"utc": f"{today}T10:00:00+00:00", "tokens": {"input": 1000, "output": 200}},
            {"utc": "2020-01-01T10:00:00+00:00", "tokens": {"input": 9999, "output": 9999}}]
    assert m.tokens_today(recs) == 1200


def _rec(case, pilot, template="T", parser="P", arm="llm_alone", valid=True):
    return {"case_id": case, "repeat": 1, "arm": arm, "pilot": pilot, "prompt_template_hash": template,
            "parser_hash": parser, "valid": valid}


def test_pilot_rule():
    same = [_rec("a", True), _rec("b", False)]
    assert m.usable_records(same) == (same, True)
    changed = [_rec("a", True, template="old"), _rec("b", False)]
    recs, kept = m.usable_records(changed)
    assert kept is False and [r["case_id"] for r in recs] == ["b"]
    parser_changed = [_rec("a", True, parser="old"), _rec("b", False)]
    assert m.usable_records(parser_changed)[1] is False
    with pytest.raises(RuntimeError, match="changed during the main runs"):
        m.usable_records([_rec("a", False, template="T1"), _rec("b", False, template="T2")])


def test_report_counts_invalid_over_all_runs_and_rest_on_valid_only(tmp_path):
    cases = [_case(), _case(port_id="P001", vessels=500)]
    path = tmp_path / "runs.jsonl"
    script = _script_for(cases, 4)
    script[0] = _msg("not json")                                    # first llm_alone answer is broken
    m.run(FakeLLM(script), cases, False, 0, path=path, git=GIT)
    res = m.report(cases, m.load_records(path))
    a = res["llm_alone"]
    assert a["runs"] == 4 and a["valid_runs"] == 3 and a["invalid_rate"] == pytest.approx(0.25)
    assert a["invalid_reasons"]["broken_json"] == 1 and a["share_overlap"] == 1.0
    assert res["llm_tool"]["tool_call_rate"] == 1.0 and res["llm_tool"]["invalid_rate"] == 0.0
    assert res["settings"]["model"] == llm_utils.MODEL_NAME and res["pilot_counted"] is True


def test_dry_run_estimate():
    cases = m.load_cases()
    d = m.dry_run(cases)
    assert d["case_repeats"] == 100 and d["llm_calls_min"] == 200
    assert 0 < d["pilot_expected"] < d["pilot_worst"] < m.DAILY_LIMIT
    assert d["expected_tokens"] < d["worst_case_tokens"]
    c = cases[0]
    e = m.estimate_run(c, _alts(c))
    assert e["llm_tool"][0] > e["llm_alone"][0]


def test_prompt_and_parser_hashes_are_stable():
    assert m.prompt_template_hash() == m.prompt_template_hash() and len(m.parser_hash()) == 64


def test_api_failure_stops_without_a_record(tmp_path):
    path = tmp_path / "runs.jsonl"
    fake = FakeLLM([RuntimeError("401 invalid api key")])
    assert m.run(fake, [_case()], False, 0, path=path, git=GIT) == 0
    assert m.load_records(path) == []


def test_empty_answer_is_broken_json(tmp_path):
    path = tmp_path / "runs.jsonl"
    c = _case()
    plan = json.dumps({"allocation": m.code_plan(c, _alts(c))["allocation"], "reason": "x"})
    m.run(FakeLLM([_msg(""), _msg(plan)]), [c], False, 0, max_runs=1, path=path, git=GIT)
    r = m.load_records(path)[0]
    assert r["status"] == "empty_answer" and r["invalid_reasons"] == ["broken_json"]


def test_truncated_call_is_its_own_invalid_category(tmp_path):
    path = tmp_path / "runs.jsonl"
    c = _case()
    plan = json.dumps({"allocation": m.code_plan(c, _alts(c))["allocation"], "reason": "x"})
    cut = _msg(plan)
    cut.response_metadata = {"finish_reason": "length"}          # parses, but was cut off at max_tokens
    m.run(FakeLLM([cut, _msg(plan)]), [c], False, 0, max_runs=1, path=path, git=GIT)
    recs = m.load_records(path)
    alone, tool = recs
    assert alone["truncated"] and alone["invalid_reasons"] == ["truncated"] and not alone["valid"]
    assert not tool["truncated"] and tool["valid"]
    res = m.summarise_arm(recs, "llm_alone")
    assert res["truncation_rate"] == 1.0 and res["invalid_reasons"]["truncated"] == 1 and res["invalid_rate"] == 1.0


def test_raising_the_token_cap_changes_the_prompt_hash(monkeypatch):
    before = m.prompt_template_hash()
    monkeypatch.setattr(m, "MAX_TOKENS", 800)
    assert m.prompt_template_hash() != before
