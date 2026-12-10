"""make_figures: everything from promoted files; verdicts match EXPERIMENTS; numbers match what was reported."""
import gzip
import json
import re
import statistics

import pytest

from experiments import common
from experiments import make_figures as mf

DOCS = common.ROOT / "docs" / "EXPERIMENTS.md"


def _results(name):
    raw = (common.RESULTS_DIR / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def _cases():
    return {e: _results(f"case_study_{e}.json")["results"] for e in mf.CASE_ORDER}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("figures")
    manifest = mf.build(out_dir=out, run_commit="abc1234")
    return out, manifest


def test_verdicts_match_the_five_event_summary_in_experiments():
    text = DOCS.read_text(encoding="utf-8")
    section = text.split("### Case studies: five-event summary", 1)[1].split("\n### ", 1)[0]
    found = {}
    for line in section.splitlines():
        m = re.match(r"\|\s*(E\d)\b", line)
        if m:
            found[m.group(1)] = re.findall(r"\*\*(.+?)\*\*", line)[0]
    assert found == {e: v[0] for e, v in mf.VERDICTS.items()}


def test_case_study_numbers_match_the_reported_values():
    cases = _cases()
    e1, e5 = cases["E1"], cases["E5"]
    assert round(mf.canal_waiting_share(e1, "main"), 3) == 0.417
    assert round(mf.canal_waiting_share(e1, "perfect_foresight"), 3) == 0.387
    assert round(mf.canal_waiting_share(e1, "stated_capacity"), 3) == 1.0
    assert round(mf.observed_waiting_share(e1), 3) == 0.868
    assert mf.canal_waiting_share(e5, "main") == 1.0
    assert mf.canal_waiting_share(e5, "perfect_foresight_stated_capacity") == 0.0
    assert mf.observed_waiting_share(e5) is None                     # fixed by the protocol: 0 (divert)
    rows = {r["event"]: r for r in mf.case_rows(cases)}
    assert "$-$0.406" in rows["E2"]["main"] and "4/10" in rows["E2"]["main"]
    assert "4/7 / 5/7" in rows["E3"]["main"] and "Ningbo-Zhoushan" in rows["E3"]["main"]
    assert rows["E5"]["observed"] == "0 (divert)" and rows["E4"]["observed"] == "not measured"


def test_canal_waiting_share_by_duration_matches_the_per_canal_table():
    sweep = _results("scenario_sweep.json.gz")["results"]
    by_canal = sweep["canals_and_straits"]["by_canal"]
    overall = mf.canal_wait_share_by_duration(sweep, mf.UE)
    for h, v in overall.items():
        per = [c["wait_share_by_duration_hours"][str(h)][mf.UE] for c in by_canal.values()]
        assert v == pytest.approx(statistics.mean(per))


def test_llm_figure_data():
    llm = _results("llm_vs_code_decision.json")["results"]
    src = mf.Sources()
    groups = mf.llm_differences(mf.llm_runs(src), llm)
    sizes = {k: len(v) for k, v in groups.items()}
    assert sizes == {"LLM alone": 97, "LLM + tool,\ntool called": 41, "LLM + tool,\nnot called": 57}
    assert all(abs(d) < 1e-9 for d, _ in groups["LLM + tool,\ntool called"])
    worst = max(d for v in groups.values() for d, _ in v)
    assert worst == pytest.approx(16.114, abs=1e-3)
    alone = [d for d, _ in groups["LLM alone"]]
    mean = sum(alone) / len(alone)
    assert mean == pytest.approx(llm["llm_alone"]["vs_code_whole_ships"]["travel_time_minus_ref_days"]["mean"])


def test_build_writes_every_output_named_with_its_source_commit(built):
    out, manifest = built
    names = set(manifest["outputs"])
    commit = lambda f: _results(f)["config"]["git_commit"][:7]
    sweep, rel, llm = commit("scenario_sweep.json.gz"), commit("relevance_counts.json.gz"), commit(
        "llm_vs_code_decision.json")
    expected = {f"fig1_scenario_sweep_{sweep}.pdf", f"fig1_scenario_sweep_{sweep}.png",
                f"fig2_price_of_anarchy_{sweep}.pdf", f"fig3_relevance_funnel_{rel}.png",
                f"fig4_llm_vs_code_{llm}.pdf", f"table1_llm_vs_code_{llm}.tex",
                f"table3_sun_validation_{commit('validation_sun2026.json')}.tex",
                "table4_detection_placeholder_abc1234.tex", "captions_abc1234.md",
                f"gap_ablation_text_{commit('gap_ablation.json.gz')}.md"}
    assert expected <= names
    cases = "-".join(dict.fromkeys(commit(f"case_study_{e}.json") for e in mf.CASE_ORDER))
    assert f"table2_case_studies_{cases}.tex" in names
    assert all((out / n).exists() for n in names)
    figures = [n for n in names if n.startswith("fig")]
    assert len({n.split("_")[0] for n in figures}) == 4                 # at most 5 figures: 4 generated
    tables = [n for n in names if re.match(r"table\d_", n)]
    assert len({n.split("_")[0] for n in tables}) == 4                  # 4 paper tables (+ supplementary S1)
    for name, info in manifest["sources"].items():
        import hashlib
        assert hashlib.sha256((common.RESULTS_DIR / name).read_bytes()).hexdigest() == info["sha256"]


def test_captions_separate_the_two_fifties_and_follow_the_wording_rule(built):
    out, _ = built
    text = (out / "captions_abc1234.md").read_text()
    assert "unrelated to the 50 closure scenarios" in text            # Fig. 3
    assert "not the 50 news events of Fig. 3" in text                  # Fig. 4
    assert "not distinguishable on average" in text and "crosses 0" in text
    assert "worse on average" not in text
    for item in ("Fig. 1", "Fig. 2", "Fig. 3", "Fig. 4", "Table I", "Table II", "Table III", "Table IV"):
        assert f"## {item}:" in text


def test_gap_ablation_text_makes_no_ranking_claim_the_file_does_not_support(built):
    out, _ = built
    gap = _results("gap_ablation.json.gz")
    text = (out / f"gap_ablation_text_{gap['config']['git_commit'][:7]}.md").read_text()
    s = gap["results"]["summary_event_weighted"]
    faster = [k for k in mf.STRATEGIES if s[k]["travel_time_days"] < s[mf.UE]["travel_time_days"]]
    assert ("lowest" not in text) if faster else True
    for k in faster:
        assert f"{s[k]['travel_time_days']:.3f} d" in text
    assert f"{s[mf.UE]['travel_time_days']:.3f} d" in text


def test_tables_are_valid_booktabs(built):
    out, manifest = built
    for name in manifest["outputs"]:
        if name.endswith(".tex"):
            t = (out / name).read_text()
            assert t.count(r"\toprule") == t.count(r"\bottomrule") == 1
            cols = len(re.search(r"\\begin\{tabular\}\{(\w+)\}", t).group(1))
            for line in t.split(r"\midrule")[1].split(r"\bottomrule")[0].strip().splitlines():
                assert line.count(" & ") == cols - 1, (name, line)


def test_dirty_source_is_refused(tmp_path):
    (tmp_path / "x.json").write_text(json.dumps({"config": {"git_dirty": True}, "results": {}}))
    with pytest.raises(SystemExit, match="not from a clean commit"):
        mf.Sources(tmp_path).load("x.json")
