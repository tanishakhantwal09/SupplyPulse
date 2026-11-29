"""Number-and-wording check: a number must come from the code AND be described correctly."""
from experiments.llm_number_check import check_text

PROMPT = """Port disruption: Port of Shanghai (severity CRITICAL), 350 ships affected

SPLIT PLAN (this is the recommendation: ships are shared across several ports):
- Port of Busan: 109 ships, BPR delay 1.26 d, rerouting $3,966,837
- Ship-weighted BPR delay of the split plan: 3.03 days

SPLIT PLAN COST, six parts (USD):
- Rerouting: 30,385,340
- TOTAL: 9,117,711,732

SINGLE-PORT OPTIONS (what-if only, NOT the plan: ALL 350 ships sent to ONE port):
- Min Cost: Port of Busan, cost $12,737,550, delay 2.46 d, CO2 9,353 t
"""


def test_correct_text_passes():
    text = ("**COST ASSESSMENT**\nThe split plan totals $9,117,711,732, with rerouting about $30 million.\n"
            "**TRADE-OFF**\nAs a single-port option, sending all 350 ships to Busan costs $12,737,550 "
            "with a 2.46-day delay, versus 3.03 days for the split plan.")
    r = check_text(PROMPT, text)
    assert r["ok"], r
    assert r["numbers"] >= 6


def test_number_not_in_prompt_is_flagged():
    r = check_text(PROMPT, "The split plan saves $5,000,000.")
    assert [x["number"] for x in r["not_from_code"]] == ["$5,000,000"]
    assert not r["ok"]


def test_single_port_figure_described_as_the_plan_is_flagged():
    # This is what the 26 Nov 2026 Groq run did with Busan's 2.46 days.
    r = check_text(PROMPT, "Busan keeps the cost low at $12,737,550 and reduces the delay to 2.46 days.")
    assert {x["number"] for x in r["mislabelled"]} == {"$12,737,550", "2.46"}


def test_split_figure_described_as_single_port_is_flagged():
    r = check_text(PROMPT, "The single-port option has a delay of 1.26 days.")
    assert [x["number"] for x in r["mislabelled"]] == ["1.26"]


def test_list_markers_are_ignored():
    r = check_text(PROMPT, "1. The split plan total is $9,117,711,732.\n2. Done.")
    assert r["ok"] and r["numbers"] == 1


def test_unicode_hyphen_and_narrow_space_are_understood():
    # The 28 Nov 2026 Groq run wrote "single‑port" (non-breaking hyphen) and "9,353 t".
    text = "The single‑port option to Busan costs $12,737,550 with a 2.46 days delay."
    r = check_text(PROMPT, text)
    assert r["mislabelled"] == [] and r["not_from_code"] == []


def test_derived_percentage_is_flagged():
    r = check_text(PROMPT, "These two parts are more than 90 % of the split plan total $9,117,711,732.")
    assert [x["number"] for x in r["not_from_code"]] == ["90 %"]


def test_a_sentence_referring_back_inherits_the_label():
    # Pattern from the 28 Nov 2026 Groq run: the option is named once, then "It also offers ...".
    text = ("The single-port option to Busan has a rerouting cost of $12,737,550. "
            "It also offers a delay of 2.46 days.")
    assert check_text(PROMPT, text)["ok"]


def test_referring_back_does_not_hide_a_real_mislabel():
    text = "The split plan totals $9,117,711,732. It also has a delay of 2.46 days."   # 2.46 is single-port
    assert [x["number"] for x in check_text(PROMPT, text)["mislabelled"]] == ["2.46"]


def test_connective_before_the_reference_is_allowed():
    text = "The single-port option to Busan costs $12,737,550. However, this option has a 2.46-day delay."
    assert check_text(PROMPT, text)["ok"]


def test_chain_of_referring_sentences():
    text = ("The single-port option to Busan costs $12,737,550. It also has a 2.46-day delay. "
            "However, this option emits 9,353 t.")
    assert check_text(PROMPT, text)["ok"]


def test_label_in_the_first_sentence_carries_through_the_paragraph():
    # Pattern from the 29 Nov 2026 Groq run: "In the single-port option, ... The delay (...) is lower than ..."
    text = ("**TRADE-OFF**\nIn the single-port option, sending all 350 ships to Busan costs $12,737,550. "
            "The delay (2.46 days) is lower than the split plan delay (3.03 days), and the CO2 (9,353 t) is shown. "
            "However, this option is a what-if.")
    assert check_text(PROMPT, text)["ok"]


def test_label_does_not_carry_into_the_next_paragraph():
    text = "In the single-port option, Busan costs $12,737,550.\nThe delay is 2.46 days."
    assert [x["number"] for x in check_text(PROMPT, text)["mislabelled"]] == ["2.46"]


def test_split_led_paragraph_still_flags_a_single_port_figure():
    text = "The split plan totals $9,117,711,732, and the delay is 2.46 days."
    assert [x["number"] for x in check_text(PROMPT, text)["mislabelled"]] == ["2.46"]
