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


STALE = ["captions_0406d23.md", "table4_detection_placeholder_0406d23.tex", "table1_llm_vs_code_6548d66.tex",
         "fig1_scenario_sweep_0000000.pdf", "table3_sun_validation_c012d19.tex"]
NOT_GENERATED = ["architecture_diagram.pdf", "fig5_architecture.pdf", "notes.md", "captions_notes.md",
                 "fig1_scenario_sweep_draft.png", "table1_mine.tex"]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("figures")
    for name in STALE + NOT_GENERATED:
        (out / name).write_text("x")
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
                f"fig4_llm_vs_code_{llm}.pdf", f"table1_scenario_sweep_{sweep}-{commit('sweep_significance.json')}.tex", f"table2_llm_vs_code_{llm}.tex",
                f"sun_validation_text_{commit('validation_sun2026.json')}.md",
                "table4_detection_placeholder.tex", "captions.md",
                f"gap_ablation_text_{commit('gap_ablation.json.gz')}.md"}
    assert expected <= names
    cases = "-".join(dict.fromkeys(commit(f"case_study_{e}.json") for e in mf.CASE_ORDER))
    assert f"table3_case_studies_{cases}.tex" in names
    assert all((out / n).exists() for n in names)
    figures = [n for n in names if n.startswith("fig")]
    assert len({n.split("_")[0] for n in figures}) == 4                 # at most 5 figures: 4 generated
    tables = [n for n in names if re.match(r"table\d_", n)]
    assert sorted(n.split("_", 1)[0] for n in tables) == ["table1", "table2", "table3", "table4"]
    assert not any("sun" in n for n in tables)                          # Sun et al.: text, not a table
    for name, info in manifest["sources"].items():
        import hashlib
        assert hashlib.sha256((common.RESULTS_DIR / name).read_bytes()).hexdigest() == info["sha256"]


def test_captions_separate_the_two_fifties_and_follow_the_wording_rule(built):
    out, _ = built
    text = (out / "captions.md").read_text()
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
            blocks = re.findall(r"\\begin\{tabular\}\{(\w+)\}(.*?)\\end\{tabular\}", t, re.S)
            assert blocks and t.count(r"\toprule") == t.count(r"\bottomrule") == len(blocks)
            for spec, body in blocks:
                head, rows = body.split(r"\midrule", 1)
                for line in head.strip().splitlines():
                    if not line.startswith((r"\toprule", r"\cmidrule")) and r"\multicolumn" not in line:
                        assert line.count(" & ") == len(spec) - 1, (name, line)      # column names
                for line in rows.split(r"\bottomrule")[0].strip().splitlines():
                    assert line.count(" & ") == len(spec) - 1, (name, line)


def test_table1_is_the_scenario_sweep_with_a_canal_block(built):
    out, _ = built
    sweep = _results("scenario_sweep.json.gz")
    res, c = sweep["results"], sweep["config"]["git_commit"][:7]
    t = next(out.glob(f"table1_scenario_sweep_{c}-*.tex")).read_text()
    ports, canals = mf.sweep_rows(res)
    assert len(ports) == len(canals) == 8
    ue = ports[mf.UE]
    assert round(ue[0][2], 3) == 2.647 and round(ue[1][2], 3) == 2.172 and ue[0][0] == 0
    assert round(canals[mf.UE][0], 3) == 4.005 and round(canals[mf.UE][1], 3) == 0.748
    assert round(canals["capped_system_optimal"][0], 3) == 3.790
    assert "All 528 port scenarios" in t and "408 without fallback ports" in t and "36 canal and strait" in t
    assert r"SupplyPulse (capped UE) & \textbf{0.000} & \textbf{0.017} & 2.647" in t   # uncapped SO 2.635 is lower
    assert r"Uncapped SO & 0.351 & 0.114 & \textbf{2.635}" in t


def test_case_study_caption_agrees_with_the_e1_verdict(built):
    out, _ = built
    cases = _cases()
    lo, obs, hi = mf.e1_bracket(cases)
    assert mf.VERDICTS["E1"][0] == "bracketed" and lo < obs < hi       # the verdict holds on the numbers
    text = (out / "captions.md").read_text()
    section = text.split("## Table III:", 1)[1].split("\n## ", 1)[0]
    assert (f"E1's observed waiting share ({obs:.3f}) lies between the main run (p95 capacity, {lo:.3f}) and the "
            f"stated-capacity run ({hi:.3f})") in section
    assert (lo, obs, hi) == pytest.approx((0.417, 0.868, 1.0), abs=5e-4)
    assert "own inputs" not in section and "brackets" not in section
    rows = {r["event"]: r for r in mf.case_rows(cases)}
    assert rows["E1"]["stated_capacity"] == "waiting 1.000"
    assert rows["E2"]["stated_capacity"] == rows["E3"]["stated_capacity"] == "--"
    tex = next(out.glob("table3_case_studies_*.tex")).read_text()
    assert "Stated capacity" in tex and "closure share 0.71 is measured; its runs use 1.0" in tex


def test_sun_text_reports_both_co2_ratios_against_the_published_one(built):
    out, _ = built
    text = next(out.glob("sun_validation_text_*.md")).read_text()
    assert "(1.40)" in text and "published 1.53" in text and "it is 1.58" in text
    assert "sailing time only" in text and "1.249" in text and "including port time" in text


def test_dirty_source_is_refused(tmp_path):
    (tmp_path / "x.json").write_text(json.dumps({"config": {"git_dirty": True}, "results": {}}))
    with pytest.raises(SystemExit, match="not from a clean commit"):
        mf.Sources(tmp_path).load("x.json")


HEADLINE = ("Across all 528 port scenarios, SupplyPulse plans zero overload at the travel time of the capacity-constrained "
            "optimum (within 0.01 d); the uncapped optimum is 0.012 d faster only by sending 35% of ships above "
            "capacity. Without the 10 fallback ports (408 scenarios), the uncapped optimum is slower than SupplyPulse "
            "(2.213 vs 2.172 d).")


def test_headline_sentence_is_the_agreed_wording_and_in_the_captions(built):
    out, _ = built
    assert mf.headline_sentence(_results("scenario_sweep.json.gz")["results"]) == HEADLINE
    captions = (out / "captions.md").read_text()
    for item in ("## Fig. 1:", "## Table I:"):
        section = captions.split(item, 1)[1].split("\n## ", 1)[0]
        assert HEADLINE.replace("%", "\\%") in section
    assert HEADLINE in " ".join(DOCS.read_text(encoding="utf-8").split())         # wrapped lines joined


def test_no_fastest_claim_in_generated_texts_or_experiments(built):
    out, manifest = built
    texts = {n: (out / n).read_text() for n in manifest["outputs"] if n.endswith((".md", ".tex"))}
    texts["EXPERIMENTS.md"] = DOCS.read_text(encoding="utf-8")
    assert len(texts) > 5
    for name, text in texts.items():
        assert not re.search(r"fastest", text, re.I), name


def test_table1_cites_a_checked_source_or_says_constructed_ablation(built):
    out, _ = built
    t = next(out.glob("table1_scenario_sweep_*.tex")).read_text()
    docs = DOCS.read_text(encoding="utf-8")
    section = docs.split("**Baseline sources", 1)[1].split("\n\n", 2)[1]
    assert set(mf.BASELINE_SOURCES) == set(mf.STRATEGIES) - {mf.UE}           # all 7 baselines
    for k, src in mf.BASELINE_SOURCES.items():
        assert src in t
        cited = [a for a in ("Wardrop (1952", "Beckmann et al. (1955", "Correa et al. (2004", "Bureau of Public Roads")
                 if a in src]
        assert cited or src == "constructed ablation"
    for name, short in (("Wardrop", "Wardrop, J.G. (1952)"), ("Beckmann", "Beckmann, M.J., McGuire"),
                        ("Correa", "Correa, J.R., Schulz"), ("BPR", "U.S. Bureau of Public Roads (1964)")):
        assert short in section, name
    assert section.count("**Constructed ablation**") == 4


def test_table1_significance_block_matches_the_promoted_file(built):
    out, _ = built
    sig = _results("sweep_significance.json")
    assert sig["config"]["git_dirty"] is False
    assert sig["config"]["source"]["commit"] == _results("scenario_sweep.json.gz")["config"]["git_commit"]
    t = next(out.glob("table1_scenario_sweep_*.tex")).read_text()
    rows = {r[0]: r for r in mf.significance_rows(sig["results"])}
    assert rows["Capped SO"][1:] == ["$-$0.0014 [$-$0.0028, $-$0.0004]", "0.002",
                                     "$-$0.0016 [$-$0.0033, $-$0.0005]", "0.002"]
    assert rows["Uncapped SO"][2] == "0.128" and rows["Uncapped SO"][4] == "0.004"
    assert " & ".join(rows["Nearest port"]) in t
    assert "10,000 resamples, seed 42" in t and "port-level mean differences" in t


CAPPED_SO = ("SupplyPulse vs capped SO differs by about 2 minutes per ship: statistically detectable but practically "
             "negligible; it arises because SO minimises the planning model's cost while all strategies are scored by "
             "the separate fair evaluator.")


def test_capped_so_sentence_in_table1_and_experiments(built):
    out, _ = built
    assert mf.capped_so_sentence(_results("sweep_significance.json")["results"]) == CAPPED_SO
    assert CAPPED_SO in next(out.glob("table1_scenario_sweep_*.tex")).read_text()
    assert CAPPED_SO in " ".join(DOCS.read_text(encoding="utf-8").split())


def test_bpr_constants_cite_the_checked_page_everywhere():
    from agents import wardrop
    src = (common.ROOT / "agents" / "wardrop.py").read_text()
    assert wardrop.BPR_ALPHA == 0.15 and wardrop.BPR_BETA == 4.0                # values unchanged
    assert src.count("Sheffi (1985), Urban Transportation Networks, p. 358, eq. [13.20]") == 2
    assert "p. 358, eq. [13.20]" in DOCS.read_text(encoding="utf-8").split("| 0.15, 4 |", 1)[1].split("\n", 1)[0]
    assert "Sheffi 1985, p. 358, eq. 13.20" in mf.BASELINE_SOURCES["bpr_no_split"]


def test_output_names_never_carry_the_build_commit(built):
    out, manifest = built
    assert manifest["make_figures_commit"] == "abc1234"
    assert not any("abc1234" in n for n in manifest["outputs"])
    assert "abc1234" not in (out / "captions.md").read_text()
    assert json.loads((out / "MANIFEST.json").read_text())["make_figures_commit"] == "abc1234"


def test_stale_generated_outputs_are_removed_and_nothing_else(built):
    out, manifest = built
    assert sorted(manifest["removed"]) == sorted(STALE)
    assert not any((out / n).exists() for n in STALE)
    assert all((out / n).read_text() == "x" for n in NOT_GENERATED)          # hand-made files untouched
    assert "removed" not in json.loads((out / "MANIFEST.json").read_text())
    assert all(mf.GENERATED_NAMES.match(n) for n in manifest["outputs"])
