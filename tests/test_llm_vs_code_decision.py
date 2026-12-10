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
    assert felix["room_below_95_ships"] == pytest.approx(13.92, abs=0.01)
    over95 = 14                                                        # room 13.92: at most 13 whole ships
    assert over95 <= felix["room_at_capacity_ships"]
    assert m.validate_plan({"allocation": {"Port of Felixstowe": over95, "Port of Antwerp-Bruges": 34 - over95}},
                           c, alts) == ["over_95"]
    assert m.validate_plan({"allocation": {"Port of Felixstowe": 13, "Port of Antwerp-Bruges": 21}}, c, alts) == []
    big = _case(vessels=400)
    assert "over_capacity" in m.validate_plan({"allocation": {"Port of Felixstowe": 400}}, big, _alts(big))
    assert m.validate_plan({"allocation": {"Port of Antwerp-Bruges": 30, m.HOLD: 4}}, c, alts) == []


def test_room_is_exact_and_the_whole_ship_limit_rounds_down():
    assert m.room_ships(2.32, 6.0) == 13.92 and m.whole_ship_cap(13.92) == 13
    assert m.room_ships(2.0, 6.0) == 12.0 and m.whole_ship_cap(12.0) == 12
    assert m.room_ships(2.38, 1.0) == 2.38 and m.whole_ship_cap(2.38) == 2
    assert m.room_ships(-1.0, 6.0) == 0.0


def test_prompt_shows_exact_room_and_the_hold_rule():
    c = _case(port_id="P036", severity="low", vessels=15, hours=12.0, year=2026)
    user = m.build_user_prompt(c, _alts(c), "llm_alone")
    assert "room below 95% (ships, whole event)" in user and "| 2.38 |" in user and "max ships" not in user
    assert "2.38 allows at most 2 ships" in m.SYSTEM_PROMPT and "Hold at anchorage" in m.SYSTEM_PROMPT
    assert "including those held at anchorage, must add up to the total" in m.SYSTEM_PROMPT


def test_every_whole_ship_plan_is_valid_for_the_50_cases():
    cases = m.load_cases()
    assert len(cases) == 50
    assert {s: sum(c["severity"] == s for c in cases) for s in m.STRATA} == m.STRATA
    for c in cases:
        alts = _alts(c)
        whole = m.whole_ship_plan(c, alts)
        assert all(isinstance(v, int) for v in whole.values())
        assert sum(whole.values()) == c["vessels"]
        assert m.validate_plan({"allocation": whole, "reason": ""}, c, alts) == []
        exact = m.code_plan(c, alts)["allocation"]
        assert sum(exact.values()) == pytest.approx(c["vessels"])


def test_whole_ship_plan_never_exceeds_the_room():
    c = _case(port_id="P036", severity="low", vessels=15, hours=12.0, year=2026)
    exact = m.code_plan(c, _alts(c))["allocation"]                        # 2.52, 2.52, 2.38, hold 7.58
    assert exact["Port of Colon"] == pytest.approx(2.376)
    assert m.whole_ship_plan(c, _alts(c)) == {"Port of Cape Town": 2, "Port of Callao": 2, "Port of Colon": 2,
                                              m.HOLD: 9}


def test_code_arm_is_the_fractional_capped_ue():
    c = _case()
    alts = _alts(c)
    plan = m.code_plan(c, alts)
    per_day = route.ships_per_day(c["vessels"], c["duration_hours"])
    assert m.flows_from_alloc(plan["allocation"], c, alts) == pytest.approx(plan["flows"])
    assert [v for k, v in plan["allocation"].items() if k != m.HOLD] == pytest.approx(
        [f * c["vessels"] / per_day for f in plan["flows"] if f > 0])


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
    assert t == pytest.approx(ref[ga.SUPPLYPULSE_STRATEGY]["travel_time_days"], rel=1e-9)   # same flows


def test_bootstrap_is_deterministic_and_resamples_cases():
    data = {"a": [1.0, 1.0], "b": [0.0, 0.0], "c": [1.0, 0.0]}
    ci1, ci2 = m.bootstrap_ci(data, m.mean), m.bootstrap_ci(data, m.mean)
    assert ci1 == ci2 and 0.0 <= ci1[0] <= 0.5 <= ci1[1] <= 1.0
    assert m.bootstrap_ci({"a": [2.0], "b": [2.0]}, m.mean) == [2.0, 2.0]
    assert m.bootstrap_ci({"a": []}, m.mean) is None


# ── LLM loop with a fake LLM ──────────────────────────────────────────────────────────────────────────────────
def test_llm_alone_is_one_call():
    c = _case()
    fake = FakeLLM([_msg(_answer({"Port of Antwerp-Bruges": 21, "Port of Felixstowe": 13}))])
    text, tool_called, calls, tokens, _, user, _ = m.run_llm_arm(fake, c, _alts(c), "llm_alone")
    assert calls == 1 and tool_called is False and fake.tools is None
    assert tokens == {"input": 100, "output": 50, "reasoning": 5, "cached_input": 0}
    assert "room below 95%" in user and m.HOLD in user


def test_tool_arm_calls_the_solver_and_then_answers():
    c = _case()
    fake = FakeLLM([_msg(tool_calls=[{"name": m.SOLVER_TOOL, "args": {}, "id": "t1"}]),
                    _msg(_answer({"Port of Antwerp-Bruges": 20, "Port of Felixstowe": 14}))])
    text, tool_called, calls, tokens, sources, _, _ = m.run_llm_arm(fake, c, _alts(c), "llm_tool")
    assert tool_called and calls == 2 and tokens["input"] == 200
    assert fake.tools == [m.TOOL_SCHEMA]
    tool_msg = fake.sent[1][-1]
    result = json.loads(tool_msg.content)
    assert result["allocation_whole_ships"] == m.whole_ship_plan(c, _alts(c))
    assert result["ships_exact"] == {k: round(v, 2) for k, v in m.code_plan(c, _alts(c))["allocation"].items()}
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
        plan = json.dumps({"allocation": m.whole_ship_plan(c, _alts(c)), "reason": "As the solver."})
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
    assert all(x["valid"] and x["agreement_whole_ships"]["share_overlap"] == 1.0 for x in recs)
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
    assert a["runs"] == 4 and a["valid_runs"] == 3 and a["invalid_rate"]["mean"] == pytest.approx(0.25)
    assert a["invalid_rate"]["n"] == 4                                  # invalid rate over ALL runs
    assert a["invalid_plans"] == [{"case_id": cases[0]["case_id"], "repeat": 1, "reasons": ["broken_json"],
                                   "status": "answered"}]
    assert a["vs_code_whole_ships"]["share_overlap"]["mean"] == 1.0
    assert a["vs_code_whole_ships"]["share_overlap"]["n"] == 3            # valid plans only
    assert a["vs_code_whole_ships"]["travel_time_minus_ref_days"]["mean"] == pytest.approx(0.0)
    assert isinstance(a["vs_code"]["travel_time_minus_ref_days"]["mean"], float)   # can be < 0 (UE is not SO)
    assert a["travel_time_days"]["n"] == 3 and len(a["vs_code"]["same_top_option"]["ci95"]) == 2
    assert a["truncation_rate"]["mean"] == 0.0 and a["number_error_rate"]["mean"] == 0.0
    assert a["tokens"]["case_repeats"] == 4 and a["tokens"]["per_case_repeat"] == 150
    assert a["cost_usd"]["total"] == pytest.approx(4 * m.cost_usd({"input": 100, "cached_input": 0, "output": 50}))
    assert a["repeat_consistency"]["cases_both_valid"] == 1 and a["repeat_consistency"]["same_plan"] == 1.0
    assert set(res["references"]) == {"code", "code_whole_ships"}
    per = res["references"]["code_whole_ships"]["per_case_travel_time_days"]
    assert set(per) == {c["case_id"] for c in cases}
    assert res["references"]["code_whole_ships"]["travel_time_days"] == pytest.approx(sum(per.values()) / len(per))
    t = res["llm_tool"]
    assert t["tool_call_rate"]["mean"] == 1.0 and t["invalid_rate"]["mean"] == 0.0
    assert t["tool_call_rate_by_severity"]["critical"] == {"rate": 1.0, "runs": 4}
    assert t["by_tool_called"]["called"]["runs"] == 4 and t["by_tool_called"]["not_called"]["runs"] == 0
    assert res["settings"]["model"] == llm_utils.MODEL_NAME and res["pilot_counted"] is True
    assert res["post_hoc_numeric_strings"]["llm_alone"]["runs_changed_to_valid"] == []
    assert "not pre-registered" in res["post_hoc_numeric_strings"]["label"]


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
    plan = json.dumps({"allocation": m.whole_ship_plan(c, _alts(c)), "reason": "x"})
    m.run(FakeLLM([_msg(""), _msg(plan)]), [c], False, 0, max_runs=1, path=path, git=GIT)
    r = m.load_records(path)[0]
    assert r["status"] == "empty_answer" and r["invalid_reasons"] == ["broken_json"]


def test_truncated_call_is_its_own_invalid_category(tmp_path):
    path = tmp_path / "runs.jsonl"
    c = _case()
    plan = json.dumps({"allocation": m.whole_ship_plan(c, _alts(c)), "reason": "x"})
    cut = _msg(plan)
    cut.response_metadata = {"finish_reason": "length"}          # parses, but was cut off at max_tokens
    m.run(FakeLLM([cut, _msg(plan)]), [c], False, 0, max_runs=1, path=path, git=GIT)
    recs = m.load_records(path)
    alone, tool = recs
    assert alone["truncated"] and alone["invalid_reasons"] == ["truncated"] and not alone["valid"]
    assert not tool["truncated"] and tool["valid"]
    res = m.summarise_arm(recs, "llm_alone", {"code": {}, "code_whole_ships": {}})
    assert res["truncation_rate"]["mean"] == 1.0 and res["invalid_reasons"]["truncated"] == 1
    assert res["invalid_rate"]["mean"] == 1.0


def test_raising_the_token_cap_changes_the_prompt_hash(monkeypatch):
    before = m.prompt_template_hash()
    monkeypatch.setattr(m, "MAX_TOKENS", 800)
    assert m.prompt_template_hash() != before


def test_number_check_counts_the_llms_own_allocation_as_sourced():
    prompt = "Ships to allocate: 10 in total.\nPort of Callao | 2.52"
    reason = "Send 8 ships to Callao and 2 to Savannah."
    own = {"Port of Callao": 8, "Port of Savannah": 2}
    assert m.number_errors(prompt, reason, own) == []
    # a mismatch with the JSON allocation is still an error (exact match only, no 2% tolerance)
    errs = m.number_errors(prompt, "Send 7 ships to Callao and 3 to Savannah.", own)
    assert [e["number"] for e in errs] == ["7", "3"]
    assert [e["number"] for e in m.number_errors(prompt, reason, {})] == ["8", "2"]


def test_tool_code_and_cap_rule_are_in_the_template_hash(monkeypatch):
    before = m.prompt_template_hash()
    import inspect
    src = inspect.getsource(m.prompt_template_hash)
    for name in ("tool_result", "whole_ship_plan", "code_plan", "room_ships", "whole_ship_cap", "validate_plan",
                 "run_llm_arm"):
        assert name in src
    real = inspect.getsource

    def changed(obj):
        out = real(obj)
        return out + "# changed" if obj is m.tool_result else out
    monkeypatch.setattr(m.inspect, "getsource", changed)
    assert m.prompt_template_hash() != before


def test_lenient_post_hoc_parser_reads_numeric_strings_only():
    text = '{"allocation": {"A": "2", "B": 3, "C": "4.0"}, "reason": "r"}'
    assert m.parse_plan(text) is None                                   # main results: strict parser unchanged
    assert m.parse_plan_lenient(text)["allocation"] == {"A": 2, "B": 3, "C": 4}
    for bad in ('{"allocation": {"A": "two"}}', '{"allocation": {"A": "2.5"}}', '{"allocation": {"A": "-1"}}'):
        assert m.parse_plan_lenient(bad) is None


def test_post_hoc_rejudges_saved_answers_without_llm_calls():
    c = _case()
    whole = m.whole_ship_plan(c, _alts(c))
    text = json.dumps({"allocation": {k: str(v) for k, v in whole.items()}, "reason": "x"})
    rec = {"case_id": c["case_id"], "repeat": 1, "arm": "llm_alone", "text": text, "truncated": False,
           "valid": False, "invalid_reasons": ["broken_json"]}
    out = m.lenient_records([rec], [c])[0]
    assert out["valid"] and out["changed"] and out["agreement_whole_ships"]["share_overlap"] == 1.0
    cut = dict(rec, truncated=True)
    assert not m.lenient_records([cut], [c])[0]["valid"]                # truncated stays invalid


def test_repeat_consistency():
    r = lambda case, rep, alloc, valid=True, text="t": {"case_id": case, "repeat": rep, "valid": valid,
                                                        "allocation": alloc, "text": text}
    rs = [r("a", 1, {"X": 3, "Y": 1}), r("a", 2, {"X": 3, "Y": 1}),
          r("b", 1, {"X": 3, "Y": 1}), r("b", 2, {"X": 2, "Y": 1}),
          r("c", 1, {"X": 1}), r("c", 2, None, valid=False)]
    out = m.repeat_consistency(rs)
    assert out["cases_with_both_repeats"] == 3 and out["cases_both_valid"] == 2
    assert out["same_top_option"] == 1.0 and out["same_plan"] == 0.5
