"""Relevance stage (agents/relevance.py): slug, frozen keyword list, score formula, classifier only after keywords.
Offline: the classifier is replaced by a fake scorer, so no test downloads or runs the model."""
import math

import pytest

from agents import relevance as r

FROZEN_KEYWORDS = (
    "port", "harbour", "harbor", "seaport", "dock", "docker", "dockworker", "longshore", "stevedore",
    "terminal", "berth",
    "ship", "shipping", "shipment", "vessel", "cargo", "freight", "container", "tanker", "maritime", "seafarer",
    "logistics",
    "supply chain", "canal", "strait", "suez", "panama", "hormuz", "malacca", "red sea", "blockade", "houthi",
    "typhoon", "hurricane", "cyclone",
)


def test_keyword_list_is_frozen():
    """Fixed 8 Dec 2026 before any held-out sample was drawn. Changing it needs Tanisha's yes and new samples."""
    assert r.KEYWORDS == FROZEN_KEYWORDS
    assert r.THRESHOLD == 0.5 and r.SENSITIVITY_THRESHOLDS == (0.3, 0.7)
    assert r.MODEL_REVISION == "d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"


@pytest.mark.parametrize("url, slug", [
    ("https://www.reuters.com/world/houthis-attack-cargo-ship-red-sea-2024-01-12/", "world houthis attack cargo ship red sea"),
    ("https://port.example.com/news/item.html?id=7", "news item"),          # domain and query removed
    ("https://x.com/a/Typhoon_Closes-PORT.php", "a typhoon closes port"),
    ("N/A", "n a"), ("", ""), (None, ""),
])
def test_slug_text(url, slug):
    assert r.slug_text(url) == slug


def test_keyword_match_whole_words_plurals_and_phrases():
    assert r.keyword_hits("houthis attack cargo ships in red sea") == ["ship", "cargo", "red sea", "houthi"]
    assert r.keyword_hits("global supply chains hit") == ["supply chain"]
    assert r.keyword_hits("sports report airport deport") == []                 # whole words only
    assert r.keyword_hits("dockers and stevedores strike at terminals") == ["docker", "stevedore", "terminal"]


def test_score_is_entailment_against_contradiction():
    assert r.entailment_score([0.0, 5.0, 0.0]) == pytest.approx(0.5)          # neutral logit is ignored
    assert r.entailment_score([1.0, -3.0, 3.0]) == pytest.approx(1 / (1 + math.exp(-2.0)))
    assert r.entailment_score([1000.0, 0.0, 0.0]) == pytest.approx(0.0)        # no overflow


def test_classifier_runs_only_after_the_keyword_filter():
    calls = []

    def fake(slugs):
        calls.append(list(slugs))
        return [0.8]
    a = r.assess("https://news.com/doctor-arrested-in-multan", scorer=fake)
    assert a["keyword_pass"] is False and a["score"] is None and a["relevant"] is False and calls == []
    a = r.assess("https://news.com/strike-shuts-port", scorer=fake)
    assert calls == [["strike shuts port"]] and a["relevant"] is True and a["score"] == 0.8


@pytest.mark.parametrize("score, relevant", [(0.5, True), (0.4999, False)])
def test_threshold_is_inclusive(score, relevant):
    assert r.assess("https://n.com/port-strike", scorer=lambda s: [score])["relevant"] is relevant


def test_unavailable_classifier_is_an_error_not_a_pass(monkeypatch):
    def broken(slugs):
        raise r.RelevanceUnavailable("no model")
    with pytest.raises(r.RelevanceUnavailable):
        r.assess("https://n.com/port-strike", scorer=broken)
