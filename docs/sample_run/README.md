# Sample run (4 Dec 2026, Port of Shanghai)

These two files are one example output of the pipeline from the **current code** (branch `major-project`,
cost model of 1 Dec 2026), kept for reference.

- Event: the manual test scenario `SHANGHAI_CRITICAL` (tests/sample_events.py): Port of Shanghai, critical,
  144 hours. Demand from IMF PortWatch: 98.68 calls/day × closure share 1.0 × 6 days = 592 ships.
- Static utilisation (`SUPPLYPULSE_STATIC_UTIL=1`), real Groq call (openai/gpt-oss-20b): 4 calls,
  3,734 input / 944 output tokens, 3.06 s, no truncation. The number-and-wording check passed for all four texts.
- Costs: fuel, vessel time and EU ETS are costed with sources (agents/costs.py). The trade-delay cost is
  cargo value × delay × r and is given over a grid of r: **r has no source yet, so there is no single total**
  (docs/OPEN_ITEMS.md B1, E12).

Older samples (3 Nov and 29 Nov 2026) are in git history.

The live pipeline writes `agents/pipeline_result.json` and `agents/pipeline_attribution.json`, which are ignored by
git because they change on every run.
