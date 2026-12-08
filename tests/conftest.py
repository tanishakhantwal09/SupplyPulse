"""Every test runs offline: no LLM call, no PortWatch call, no result files written."""
import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("SUPPLYPULSE_NO_LLM", "1")
    monkeypatch.setenv("SUPPLYPULSE_STATIC_UTIL", "1")
    monkeypatch.setenv("SUPPLYPULSE_NO_SAVE", "1")
    monkeypatch.setenv("SUPPLYPULSE_QUIET", "1")
    monkeypatch.delenv("SUPPLYPULSE_FAKE_LLM_SECONDS", raising=False)
    # Relevance classifier (agents/relevance.py): never loaded in tests. A test that needs a score uses fake_relevance.
    from agents import relevance

    def offline_classifier(slugs, batch_size=None):
        raise relevance.RelevanceUnavailable("tests are offline: use the fake_relevance fixture")
    monkeypatch.setattr(relevance, "classifier_scores", offline_classifier)


@pytest.fixture
def fake_relevance(monkeypatch):
    """Call fake_relevance(score) to make the zero-shot classifier return `score` for every slug."""
    from agents import relevance

    def set_score(score):
        monkeypatch.setattr(relevance, "classifier_scores", lambda slugs, batch_size=None: [score] * len(slugs))
    return set_score
