# Sample run (29 Nov 2026, Port of Shanghai)

These two files are one example output of the pipeline from the **current code** (branch `major-project`,
29 Nov 2026), kept for reference.

- Event: the manual test scenario `SHANGHAI_CRITICAL` (tests/sample_events.py): Port of Shanghai, critical,
  144 hours. Demand from IMF PortWatch: 98.68 calls/day × closure share 1.0 × 6 days = 592 ships.
- Static utilisation (`SUPPLYPULSE_STATIC_UTIL=1`), real Groq call (openai/gpt-oss-20b): 4 calls,
  3,501 input / 907 output tokens, 3.42 s, no truncation. The number-and-wording check passed for all four texts.
- **The cost figures rest on unsourced constants** (docs/OPEN_ITEMS.md B1, C1–C9): do not quote the cost total
  or its parts as results until the cost model is calibrated.

The older sample (3 Nov 2026, Port of Mundra, old code) is in git history.

The live pipeline writes `agents/pipeline_result.json` and `agents/pipeline_attribution.json`, which are ignored by
git because they change on every run.
