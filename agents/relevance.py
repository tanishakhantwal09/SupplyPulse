"""Relevance stage: is a news event about a disruption to ports, shipping or supply chains? (OPEN_ITEMS B2, B19)

Why: the 622,699 dataset events are candidate events (no event-type filter, docs/DATA_PIPELINE.md); the signal gate
(agents/confidence.py) measures how strong a news signal is, not what it is about, so it cannot detect relevance.

Two steps, offline, no Groq. Only the URL slug is used (GDELT gives no headline):
  1. Keyword prefilter on the slug. It is meant to keep recall high; the classifier handles precision.
  2. Zero-shot classifier facebook/bart-large-mnli (Yin, Hay and Roth, EMNLP 2019, "Benchmarking Zero-shot Text
     Classification", entailment approach), run only on events that pass step 1.

Slug: the URL path (domain and query removed), a final file extension (.html, .php, ...) removed, every non-letter
turned into a space, lowercase, single spaces. ASSUMPTION: the slug stands in for the headline.

Keyword match: a slug word matches a keyword if it equals the keyword or the keyword + "s" (so "houthis",
"terminals", "cyclones" match); a two-word keyword matches the same two words in a row. Whole words only ("sports"
does not match "port"). ASSUMPTION: the list below has no source; it was fixed by Tanisha on 8 Dec 2026 BEFORE any
held-out sample was drawn and is FROZEN: tests/test_relevance.py fails if it changes.

Zero-shot score (how it is computed): the slug is the premise and HYPOTHESIS the hypothesis. The model gives three
logits (contradiction, neutral, entailment; config id2label 0/1/2). The neutral logit is dropped and
    score = exp(l_entail) / (exp(l_contradiction) + exp(l_entail)),
i.e. P(entailment) against contradiction for the single hypothesis. This is what the transformers zero-shot
pipeline computes with multi_label=True; with one label and multi_label=False that pipeline would return 1.0 for
every text, so it is not used. Inference on CPU in float32, eval mode, so a run is reproducible.

Threshold: relevant if score >= THRESHOLD (0.5, ASSUMPTION fixed in advance; 0.3 and 0.7 are sensitivity runs). The
threshold is never tuned on held-out data.
"""
import math
import re
from functools import lru_cache
from urllib.parse import urlparse

MODEL_ID = "facebook/bart-large-mnli"
MODEL_REVISION = "d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"   # Hugging Face commit, checked 8 Dec 2026 (MIT licence)
HYPOTHESIS = "This news is about a disruption to ports, shipping or supply chains."
THRESHOLD = 0.5                       # ASSUMPTION, fixed before any result was seen
SENSITIVITY_THRESHOLDS = (0.3, 0.7)
BATCH_SIZE = 32

# FROZEN 8 Dec 2026 (Tanisha). ASSUMPTION: no source. Plural "s" forms match through the rule above.
KEYWORDS = (
    # ports and port work
    "port", "harbour", "harbor", "seaport", "dock", "docker", "dockworker", "longshore", "stevedore",
    "terminal", "berth",
    # ships and cargo
    "ship", "shipping", "shipment", "vessel", "cargo", "freight", "container", "tanker", "maritime", "seafarer",
    "logistics",
    # routes and chokepoints
    "supply chain", "canal", "strait", "suez", "panama", "hormuz", "malacca", "red sea", "blockade", "houthi",
    # weather that closes ports
    "typhoon", "hurricane", "cyclone",
)

_EXTENSION = re.compile(r"\.(s?html?|php\d?|aspx?|jsp|cms|cfm)$", re.IGNORECASE)
_NON_LETTERS = re.compile(r"[^a-z]+")


class RelevanceUnavailable(RuntimeError):
    """The classifier could not be loaded or run. A live run stops and reports this (no keyword-only fallback)."""


def slug_text(url):
    """The URL slug as plain words (see the module docstring)."""
    if not isinstance(url, str) or not url.strip():
        return ""
    path = urlparse(url.strip()).path
    path = _EXTENSION.sub("", path)
    return " ".join(_NON_LETTERS.sub(" ", path.lower()).split())


def keyword_hits(slug):
    """Keywords found in a slug (in KEYWORDS order, each once)."""
    words = slug.split()
    plural = set(words)
    pairs = {f"{a} {b}" for a, b in zip(words, words[1:])}
    hits = []
    for kw in KEYWORDS:
        if " " in kw:
            first, second = kw.split()
            if kw in pairs or f"{first} {second}s" in pairs:
                hits.append(kw)
        elif kw in plural or kw + "s" in plural:
            hits.append(kw)
    return hits


def entailment_score(logits):
    """P(entailment) against contradiction from one row of [contradiction, neutral, entailment] logits."""
    c, e = float(logits[0]), float(logits[2])
    m = max(c, e)
    return math.exp(e - m) / (math.exp(c - m) + math.exp(e - m))


@lru_cache(maxsize=1)
def _model():
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        tok = AutoTokenizer.from_pretrained(MODEL_ID, revision=MODEL_REVISION)
        model = AutoModelForSequenceClassification.from_pretrained(MODEL_ID, revision=MODEL_REVISION)
    except Exception as e:  # noqa: BLE001 - any failure means the stage is unavailable
        raise RelevanceUnavailable(f"zero-shot classifier {MODEL_ID}@{MODEL_REVISION[:8]} could not be loaded: "
                                   f"{type(e).__name__}: {e}") from e
    labels = {v.lower(): k for k, v in model.config.id2label.items()}
    if (labels.get("contradiction"), labels.get("entailment")) != (0, 2):
        raise RelevanceUnavailable(f"unexpected label order {model.config.id2label}")
    model.eval()
    torch.set_grad_enabled(False)
    return tok, model


def classifier_scores(slugs, batch_size=BATCH_SIZE):
    """Zero-shot scores for a list of slug texts (same order). Raises RelevanceUnavailable on any failure."""
    if not slugs:
        return []
    tok, model = _model()
    try:
        import torch
        out = []
        for i in range(0, len(slugs), batch_size):
            chunk = list(slugs[i:i + batch_size])
            enc = tok(chunk, [HYPOTHESIS] * len(chunk), return_tensors="pt", padding=True, truncation="only_first")
            with torch.inference_mode():
                logits = model(**enc).logits
            out.extend(entailment_score(row.tolist()) for row in logits)
        return out
    except Exception as e:  # noqa: BLE001
        raise RelevanceUnavailable(f"zero-shot classifier failed: {type(e).__name__}: {e}") from e


def assess(url, threshold=THRESHOLD, scorer=None):
    """Relevance of one event from its source URL.

    Returns {slug, keyword_hits, keyword_pass, score, threshold, relevant, model, model_revision}. score is None when
    the keyword prefilter already rejects the event (the classifier is not run). scorer replaces classifier_scores
    (tests). Raises RelevanceUnavailable if the classifier is needed but cannot run."""
    slug = slug_text(url)
    hits = keyword_hits(slug)
    score = None
    if hits:
        score = (scorer or classifier_scores)([slug])[0]
    return {"slug": slug, "keyword_hits": hits, "keyword_pass": bool(hits), "score": score, "threshold": threshold,
            "relevant": bool(hits) and score >= threshold, "model": MODEL_ID, "model_revision": MODEL_REVISION}
