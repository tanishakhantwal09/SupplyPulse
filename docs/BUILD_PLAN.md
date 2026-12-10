# SupplyPulse: build plan, decisions and handoff (single source of truth)

Last updated 8 Dec 2026 (branch `major-project`). A new chat must read this whole file, then docs/OPEN_ITEMS.md,
before doing anything. If anything here is wrong, Tanisha corrects it and this file is updated.

## 0. Where we are right now (read first)

- **CODE FROZEN, 10 Dec 2026, at commit f29c027** (branch `major-project`; ahead of the planned 20 Dec date, on
  Tanisha's instruction). The freeze covers every result and figure the paper uses: scenario sweep (4e2b4d0), its
  significance (a27da57), gap ablation (4e2b4d0), case studies E1–E5, LLM vs code (6548d66), relevance counts
  (1e31fa6), Sun et al. check (c012d19), figures and tables (make_figures at 053270d, outputs f29c027). **After the
  freeze only two kinds of change are allowed:** (a) the held-out detection evaluation (Table IV), once both label
  sheets (`relevance_sheet_tanisha.csv`, `relevance_sheet_mirza.csv`) are committed; (b) bug fixes. Any bug fix that
  would change a reported number is shown to Tanisha first. Documentation may still be corrected.
- **Priority order (Tanisha, 26 Nov 2026):** the research paper is the real goal. It will be published, so the system
  must be correct and every result defensible. Interviews matter less. Paper writing is ON HOLD until the project is
  complete.
- **Code:** the lost major-project code was rebuilt from Section 4a on branch `major-project`
  (github.com/tanishakhantwal09/SupplyPulse), committed in small steps and pushed after each. `main` is fast-forwarded
  to `major-project` at milestones (5 Dec 2026; again 8 Dec 2026 after Phase 1b); `major-project` is the branch to
  work on.
- **Done:** Stage 1 (honesty fixes), the audit (docs/AUDIT.md), Stage 2a (no-LLM experiments, calibrated, run in
  full on the development set), the cost model (1 Dec 2026), Stage 4 (API, live map, results page, replays; tag
  `v0.9-demo`), Phase 1 (docs/DATA_PIPELINE.md, 8 Dec 2026) and Phase 1b (one severity label and the live feed on the
  shared rules, 8 Dec 2026). See Section 4a and docs/EXPERIMENTS.md.
- **Plan to the paper (Tanisha, 8 Dec 2026; replaces the earlier 10-phase list of the same day):**
  - The paper goes to a **Scopus-indexed conference**. **Code freeze: 20 Dec 2026.**
  - Order (each step: a short list first, then Tanisha's "yes"; after it, tests + dashboard build, small commits,
    push, BUILD_PLAN and OPEN_ITEMS updated, report):
    1. Data pipeline documentation (docs/DATA_PIPELINE.md). **Done 8 Dec 2026.**
    2. Phase 1b: one severity label (B18; decided 8 Dec 2026: the ORIGINAL label, assign_severity), then the live
       feed on the shared rules (B17). **Done 8 Dec 2026:** `training_set_v2_original.parquet` is the development
       file; the gap ablation, scenario tables and published comparison were rerun and promoted (strategy summaries
       unchanged); the live feed and the simulator share `enrichment_rules.event_rule_fields`.
    3. Relevance stage + labelling files (B2, B19). **Built 8 Dec 2026:** `agents/relevance.py` (live order relevance -> gate -> agents),
       development counts and a relevance-filtered gap-ablation sensitivity run (promoted), labelling README
       and blind sheets (100 random + 100 keyword-matched held-out events). Waiting for the labels.
    4. Scenario sweep. **Done 8 Dec 2026:** `experiments/scenario_sweep.py`, 528 cargo-port scenarios + 36
       canal/strait scenarios, promoted (commit 951c0b7); paired comparison, fallback split and traffic-weighted
       line in docs/EXPERIMENTS.md.
    5. Case studies. PortWatch history checked 8 Dec 2026: daily port calls and chokepoint transits start 1 Jan 2019
       (Suez 2021 covered). **Done 9 Dec 2026:** E1–E5 promoted, verdicts in docs/EXPERIMENTS.md.
    6. LLM-vs-code experiment only (`experiments/llm_vs_code_decision.py`, Section 4a), token estimate approved
       before each day's Groq run. **Done 10 Dec 2026:** promoted (report 6548d66, runs ff5e364), raw answers archived.
    7. Code freeze (planned 20 Dec 2026). **Done 10 Dec 2026 at f29c027** (see the first point of this section).
    8. Held-out evaluation (labelling kit; the 100 labels by Tanisha and Mirza). Waiting for both label sheets.
    9. Figures (`experiments/make_figures.py`, from promoted result files only). **Done 10 Dec 2026:** Figures 1–4,
       Tables I–IV (IV a placeholder until step 8), Sun et al. text, supplementary gap ablation, captions; the
       architecture diagram is drawn by hand. Also done before the freeze: baseline sources checked (EXPERIMENTS,
       "Baseline sources") and the sweep's paired differences with cluster bootstrap and port-level Wilcoxon
       (`experiments/sweep_significance.py`).
  - **Future work, not built:** the architecture benchmark (`agents/architectures.py`,
    `experiments/architecture_benchmark.py`).
  - **After paper submission:** PostgreSQL, Docker, deployment, retiring the old port-5001 dev server.
  - Waiting on Tanisha: Hummels & Schaur (2013) for r (B1, E12).
- Before building anything large, first list what is done and what is left, and wait for Tanisha's "yes".
- History rewritten on 5 Dec 2026 to remove co-author lines; old→new commit map in docs/commit_map.txt. (A one-off,
  approved by Tanisha for this task only; the never-force-push rule below still holds. Older clones must re-clone.)

## 1. What the project is

- **Title:** SupplyPulse: An Autonomous Multi-Agent LLM Framework for Real-Time Supply Chain Disruption Monitoring and
  Emergency Rerouting.
- **People:** B.Tech CSE, Amity University Noida. Team ARGO: Tanisha Khantwal (A2305223248, project manager, research,
  agent design) and Mirza Farman (A2305223245, backend, agents, frontend, testing). Guide: Dr. Dolly Sharma.
- **What it does:** a user simulates a disruption at a port (for example Shanghai closed by a typhoon), or one is
  detected from news. Four agents return one rerouting plan:
  - **Supervisor:** assesses the event and coordinates.
  - **Route Optimization:** shares the diverted ships across receiving ports (capacity-constrained Wardrop equilibrium).
  - **Inventory:** works out exposed stock and where to reallocate it.
  - **Financial Auditor:** costs the plan and the single-port options, including EU ETS carbon.
- **Research claim:** existing work monitors OR reroutes; SupplyPulse does both in one coordinated multi-agent LLM
  pipeline, validated on real data. Always word it "in our search", never "none exist".
- **Target venue:** a Scopus-indexed conference (Tanisha, 8 Dec 2026; earlier: IEEE Access or Springer Nature
  Computer Science). The conference format is applied last.

## 2. Decisions already made (do not reopen)

### LLM and agents
- **LLM:** openai/gpt-oss-20b on the Groq free tier (200K tokens a day, 8K tokens a minute), reasoning effort "low".
  Retry wait of 60 s on HTTP 429; a truncated answer is flagged, not retried. max_tokens: 700 for Supervisor and
  Inventory, 400 for Route and Financial.
- **Orchestration:** LangGraph. Deterministic code calculates every number; the LLM only writes the explanation (Gap 3).
  Prompts say "use only numbers given above"; code supplies shares and "lower/higher than" words.
  `experiments/llm_number_check.py` checks every number in the texts (from the code, and correctly labelled).

### Data
- **GDELT 2.0:** 3,251,756 raw events (2020 to 2026), stored as Parquet. master_enriched has 622,699 **candidate
  events** (not "disruption events": nothing checks that the news is about a disruption), split into 435,889
  development and 186,810 held-out (validation_set_REAL_ONLY). The held-out set is never used for tuning.
  Every step, the funnel and the enrichment rules: docs/DATA_PIPELINE.md. The 3,251,756 cannot be re-checked
  (only the 2023 raw file is left); 2023 recomputes exactly (550,986 raw → 97,476 kept).
- **Reference DBs:** 50 ports (44 cargo ports, 3 canals/straits, 3 open-ocean bypass routes), 10 routes, 8 commodities.
- **IMF PortWatch** (decided 29 Nov 2026), snapshots saved in `data/portwatch/` (21 Nov 2025 – 20 Nov 2026,
  accessed 29 Nov 2026):
  - Capacity C_i = 95th percentile of daily port calls (Daily_Ports_Data; canals: daily transits from
    Daily_Chokepoints_Data), in vessel calls per day, all vessel types, not TEU; p90 / p99 as sensitivity.
  - Static utilisation = 12-month mean ÷ C_i; live utilisation = last 7 days' mean ÷ C_i (same mapping).
  - Diverted ships per day = mean daily calls (canals: transits) × closure share (scenario parameter: 1.0 main,
    0.5 and 0.25 sensitivity); duration from the severity rule (ASSUMPTION). Bypass-route events keep the dataset
    count, labelled FALLBACK.
  - Zero-call days are missing data. LA / Long Beach share one PortWatch entry, split by TEU (ASSUMPTION).
- The Parquet files are on Tanisha's Mac, not in the repo.

### Research gaps
Each gap is tied to a cited paper and a measurable before/after.
- **Gap 1:** BPR port time (U.S. Bureau of Public Roads 1964, α 0.15, β 4) and a **capacity-constrained Wardrop (1952)
  user equilibrium**: no port above RHO_MAX = 0.95 of capacity (ASSUMPTION); ships that do not fit are held at
  anchorage (Newell 1982 fluid queue) and served later by the same ports. Candidates: cargo ports within 1,500 nm
  (ASSUMPTION). The uncapped UE/SO, capped SO, free-capacity split and single-port strategies are ablation strategies.
  **One fair evaluator** (agents/evaluation.py: Newell queue at full capacity C_i, BPR v ≤ 1) scores every strategy
  and every single-port option, so numbers compared side by side come from the same model. The plan's own figure
  (ships held so that no port exceeds 95%) is the main one shown; the evaluator's figure is shown next to it, labelled.
- **Gap 2:** three-factor confidence gate with weights 0.40/0.35/0.25 and thresholds 0.35 and 0.60, comparing the
  unrounded score. Inspired by Angelopoulos and Bates 2023; it is NOT a conformal method.
  - **Gate policy (26 Nov 2026):** enforced for **live GDELT events only**. Manual scenarios always run; the score is
    shown, labelled "manual scenario – user-confirmed disruption".
  - All labelled events in experiments/labeling/ (random 100, targeted 50, maritime 40; no overlap) are from the
    **held-out** set: evaluation only, never for designing rules.
- **Gap 3:** deterministic attribution lineage (Turpin et al., NeurIPS 2023).
- **Gap 7:** EU ETS carbon cost with Directive (EU) 2023/959 coverage and phase-in, following Vaca-Cabrero et al. 2024:
  CO2 1,027 kg/nm (597 sensitivity), EUA EUR 69.38/t (Trading Economics, July 2024, as used by Vaca-Cabrero pp. 10–11).
  Speed 16.20 kn = 388.8 nm/day (Sun et al. 2026, Table 10; 15.28 kn sensitivity).
- **Cost model (decided 1 Dec 2026; agents/costs.py, agents/trade_value.py):** fuel for rerouting = ships × nm ×
  USD 164.9/nm (1,027 / 3.114 t fuel per nm × USD 500/t; Sun L. et al. 2024 p. 9, Sun R. et al. 2026 p. 11; no severity
  multiplier); vessel time = ships × USD 37,997/day × extra delay days (Sun R. et al. 2026 Eqs. 5–6 at 18,875 TEU; sensitivity
  Wen et al. 2024 USD 35,000 and Sun L. et al. 2024 USD 75,210; container-ship rates while demand counts all vessel
  types); EU ETS carbon. **Trade delay = cargo value × extra delay days × r** (extra delay = travel time − the normal port time at the disrupted port, p_i × (1 + 0.15 u⁴) at its static utilisation; decided 4 Dec 2026; the onward leg is not modelled, D2), where cargo value = PortWatch trade tonnes ×
  port value per tonne (Verschuur, Koks & Hall 2022, Mendeley doi:10.17632/vzzy3b9gg4.1, CC BY 4.0, 2015 USD; world
  average USD 808.5/t from p. 3 only as a labelled fallback). r has no source until Hummels & Schaur (2013, AER 103(7))
  is added, so the delay cost is a table over r and there is **no single total**. Inventory at risk and the freight %
  increase are dropped; commodity exposure (each tonne counted once) is information for ranking only. Ports with no
  PortWatch trade rows are missing data, labelled in the result (none in the snapshot of 4 Dec 2026; Colón's earlier "no rows" was a PortWatch server fault).
- **Queued:** Arrhenius decay for perishables; geopolitical escalation tracking.

### Evaluation rules
- **Dr. Sharma's standards:** mathematically grounded novelty with measurable results matters more than the frontend;
  the paper must compare SupplyPulse with 2 to 3 published systems (the most important part); its references may
  differ from the review paper's.
- **No preprints as evidence:** the Brintrup/AlMahri 2026 preprint stays only as a disclosed reference.
- **The old F1 of 0.974 is circular and retired** (docs/RETIRED.md). Detection accuracy is reported only against 100
  held-out events labelled by two reviewers (Tanisha and Mirza): Cohen's kappa, then precision, recall and F1.
- **"Real-time":** say "evaluated on held-out historical events". Claim real-time only where the live GDELT/PortWatch
  feed is actually used.
- **Reproducibility:** every run writes to `experiments/runs/` (git-ignored) and records its git state at the start;
  `experiments/promote_results.py` copies a result into `experiments/results/` only if `git_dirty` is false and its
  commit is HEAD. Development set only, seed 42, static utilisation.

### Storage and deployment (decided 26 Nov 2026; after the research-critical work)
- **PostgreSQL**, not MongoDB, using SQLAlchemy and Alembic. Tables: ports, routes, commodities, runs, agent steps,
  options; LLM text and attribution records in JSONB; indexes on the filter fields. A Run History page in React.
- Parquet stays for the GDELT dataset.
- Docker Compose, then deploy: frontend on Vercel, backend on Render, free Neon or Supabase PostgreSQL, a cached replay
  mode for when Groq rate-limits; the deployed version uses the reference data and a small held-out sample.
- No Node.js backend: Node is only tooling (npm, Vite). MongoDB is left for a future separate project.

### Working style
- Simple wording; Tanisha dislikes complicated phrasing.
- Show a list and wait for "yes" before big changes; commit in small steps and push after each.
- Never invent numbers: every constant cites a source or carries "ASSUMPTION: <reason>".
- Never commit .env, API keys, Parquet files or publisher PDFs; never force-push; ask before deleting any file.
- No "Co-Authored-By" or "Claude-Session" lines in commit messages (Tanisha, 5 and 8 Dec 2026).
- Don't change existing result numbers or core maths unless the phase says so; if something would change a reported
  number, stop and tell Tanisha first (8 Dec 2026).
- Results go to experiments/runs/ and are promoted only if git_dirty is false. The held-out set is used only by
  labelling_kit.py for the final evaluation.
- Never run Groq experiments on a day Tanisha says she has a demo or interview; never above 180K tokens a day.
- Run tests with `./venv/bin/python -m pytest` (venv_old/ is broken).
- **A failing test stops the command (Tanisha, 8 Dec 2026).** Before any commit or push, check pytest's own exit code
  (`./venv/bin/python -m pytest || exit 1`, or `set -o pipefail` when the output goes through `tail`/`grep`). A pipe
  such as `pytest | tail -1 && git commit` hides a failure: on 8 Dec this let a commit and push through with 1 failed
  test (51d5a17). A failure is diagnosed, never rerun until it passes, and never fixed by loosening the test.
- **Keep each file's line endings** (some tracked files are CRLF; `tests/test_line_endings.py` checks it). Python's
  `read_text()` / `write_text()` turn CRLF into LF: edit with `open(path, newline="")` or bytes instead.
- Give complete files, not diffs.
- Her setup: macOS, zsh, venv, python3/pip3. Never pass low_memory to read_parquet.
- Fix push rejections with `git pull origin <branch> --rebase` (never force-push).
- **SupplyPulse stays the capacity-constrained user equilibrium (Tanisha, 9 Dec 2026).** 9 Dec: on canal events SO
  beats UE (price of anarchy). SupplyPulse stays UE: a stable plan no carrier wants to deviate from, and the
  behavioural prediction tested in the case studies. Switching after seeing the ranking would be choosing the method
  on the results.

## 3. Tech stack

- **Now:** Python 3.14, LangGraph, Groq API (openai/gpt-oss-20b), pandas, Parquet, IMF PortWatch (ArcGIS REST),
  GDELT 2.0; a small development API server (`dev_dashboard/server.py`, Python http.server, strict JSON);
  FastAPI + Uvicorn API with a WebSocket progress stream (`api/main.py`, Stage 4); React 19 + Vite + Tailwind
  dashboard with a Leaflet `/simulate` map (`dev_dashboard/`, about 4,200 lines of JSX); pytest (329 tests, offline,
  8 Dec 2026). About 9,700 lines of tracked Python outside the tests (old dataset scripts included).
- **After paper submission (8 Dec 2026 plan):** PostgreSQL, Docker, deployment (Vercel/Render), retiring the old
  port-5001 dev server (`dev_dashboard/server.py`).

## 4. Code status

- **Branch `major-project`** holds all the rebuilt work, Stage 4 included. `main` is fast-forwarded to it at
  milestones (5 Dec and 8 Dec 2026; never merged or forced); the old minor-project code (becae87, 26 Sep 2026) is in
  its history.
- **History:** the original Stages 1–4 commits (a8770bf, 5ff2581, f583b0b, 3 Nov 2026) were lost with a reset cloud
  workspace; they were never on GitHub. On 26 Nov 2026 Tanisha's local edits were saved (branch `my-local-edits`),
  main was audited (docs/AUDIT.md) and the stages are being rebuilt from Section 4a.
- **Security:** the git remote URL no longer contains the old GitHub token (checked 29 Nov 2026). Tanisha still
  confirms the token was revoked at github.com/settings/tokens (docs/OPEN_ITEMS.md B11).

### 4a. Stages (the rebuild specification and its status)

**Stage 1: honesty fixes** — **DONE 26 Nov 2026** (commits 5c3494f to 37cddd0).
- Severity-fixed 91/82/71% confidence replaced by the signal gate; Route LLM explains instead of choosing; risk term
  0/0.5/1; congestion-adjusted delay priced; EU ETS coverage and phase-in; invented CII mapping removed; whole-word
  commodity matching; the dev server no longer fabricates results; Long Beach PortWatch id fixed.
- Shared agents/llm_utils.py: get_llm, invoke_with_retry, USAGE token counter, switches SUPPLYPULSE_NO_LLM,
  SUPPLYPULSE_QUIET, SUPPLYPULSE_STATIC_UTIL, SUPPLYPULSE_NO_SAVE, SUPPLYPULSE_FAKE_LLM_SECONDS.
- requirements.txt, README "How to run", dashboard shows only real run values, F1 0.974 and $0.0009 retired,
  run outputs untracked (sample in docs/sample_run/), local edits merged (GDLET.py →
  experiments/labeling/count_events_per_year.py).

**Stages 2 and 3: experiments** (docs/EXPERIMENTS.md)
- **Stage 2a — DONE and run in full (29 Nov 2026)**, no LLM, development set:
  - `experiments/gap_ablation.py`: eight strategies, one fair evaluator; metrics: planned overload share, queued share,
    travel time of all ships, waiting, M/G/1 wait (Rauca et al. 2025; SCV 1.0 main, Cs 0.2 / 0.114 sensitivity),
    CO2 and ETS, gate split. Gate enforced (13,272 events) and gate off (435,889), plus sensitivities: closure share,
    capacity percentile, radius, Cs, CO2 per nm, speed.
  - `experiments/scenario_tables.py`: Shanghai and Suez strategy tables (before/after calibration kept).
  - `experiments/validation_sun2026.py`: voyage-level Cape ÷ Suez ratios against Sun et al. 2026 (A2 sea-path
    waypoints main, A1 next to it).
  - `experiments/published_comparison.py`: C1 Rauca / Wen, C2 Vaca-Cabrero, C3 Sun et al. 2026, C4 Jannelli; every
    value copied from the PDFs with page and table (`experiments/published_values.json`).
  - `experiments/labelling_kit.py`: ready; waits for the two reviewers' labels.
  - `experiments/llm_number_check.py`: number-and-wording check of the LLM texts.
- **Stage 2b — approved 1 Dec 2026. Changed by the 8 Dec 2026 plan (Section 0): only the LLM-vs-code experiment is
  built; `agents/architectures.py` and the architecture benchmark are future work, not built.** The original
  specification is kept below for the record:
  - `agents/architectures.py`: sequential (Supervisor → Route → Inventory → Financial), parallel (Route and Inventory
    side by side; Inventory then uses the nearest-port rule) and supervisor-routed (an **LLM routing call** picks the
    agents; invalid routing JSON → fall back to the severity code rule and count it as a failure; report routing
    agreement with the severity rule). All three must give identical numbers (test).
  - `experiments/architecture_benchmark.py`: 3 architectures × (30 events, 10 each critical/high/medium, + 5 cold runs
    in fresh processes). Metrics: response time (cold and warm separately), tokens, number-check pass rate, identical
    numbers across architectures. About 424K tokens.
  - `experiments/llm_vs_code_decision.py` (Jannelli et al. 2025, journal version, printed p. 29, Appendix 4 Table 1):
    three arms, code decides / LLM alone / LLM with the solver as a tool; 50 events stratified by severity × 2 repeats.
    Metrics: decision agreement with the code (port with most ships, share of ships at the same ports), number errors,
    invalid plans (ship total, port above 95% or capacity, unknown port, broken JSON), token cost. About 330K tokens.
  - **Cost per analysis** from `llm_usage`: input × USD 0.17/M + cached input × USD 0.09/M + output × USD 0.36/M
    (console.groq.com/docs/model/openai/gpt-oss-20b, accessed 1 Dec 2026), reported as the list-price equivalent
    (free tier = USD 0), after confirming that reasoning tokens are billed as output.
  - **Every metric** gets a 95% bootstrap confidence interval (fixed seed). **Every result file** records temperature,
    reasoning_effort and model id, the same for all arms. Development set only, seed 42, gate setting explicit, static
    utilisation.
  - **Token budget:** Groq free plan for gpt-oss-20b (console.groq.com/docs/rate-limits, checked 1 Dec 2026): 30
    requests/min, 1,000 requests/day, 8K tokens/min, 200K tokens/day. **Never above 180K tokens a day**; the token
    estimate for each day is shown to Tanisha before that day's run. About 750K tokens in all, about 5 days.

**Stage 4: application — DONE: built on branch `stage4-api-map` (4 Dec 2026), merged into `major-project` (tag `v0.9-demo`).** Start it with `./demo.sh` (`--offline`, `--replay`); see README section 6. Bypass routes on the map are drawn on the Verschuur et al. (2022) maritime network; the dataset enrichment rules moved to `agents/enrichment_rules.py` (unchanged) so simulated and live events use them.
- `api/main.py` (FastAPI): POST /simulate (event for any of the 50 ports, same rules as the enrichment,
  `agents/simulation.py`), POST /runs, WS /runs/{id}/stream, GET /runs/{id}, GET /results; failed runs reported as
  failed; live feed with the 800 nm distance limit.
- Dashboard `/simulate` page: Leaflet map of the ports and routes, simulator form, live agent timeline, the plan.
- Cached replay mode; user-simulated events marked USER_SIMULATION.

## 5. Known open issues (summary)

The complete list (open items, every ASSUMPTION constant, limitations, planned stages, with status) is in
**docs/OPEN_ITEMS.md**. The main ones:

1. **Cost model (B1):** replaced on 1 Dec 2026 with sourced parts (Section 2). Still open: the daily time cost r
   (Hummels & Schaur 2013, PDF to be added); until then no single total.
2. **Enrichment noise and candidate events (B2, B19):** irrelevant news in the dataset (e.g. a Multan crime story),
   no event-type filter; the relevance stage is step 3 of the 8 Dec 2026 plan.
3. **Live feed (B3, B17): done.** The 800 nm port limit (4 Dec 2026) and the dataset's rules for severity and the
   event fields (8 Dec 2026).
4. **Gate passes few events (B4):** 3% of development events reach PROCEED (516 of 520 critical with the original
   severity label, not evidence of detection quality since both read the same inputs, OPEN_ITEMS D14); score against the labels.
5. **Constants still ASSUMPTION:** p_i = 1.0 d, RHO_MAX 0.95, radius 1,500 nm, severity → duration, REROUTE rule,
   closure share, FALLBACK counts, EUR → USD 1.08 and others (OPEN_ITEMS C1–C42).
6. **Limitations for the paper:** great-circle distances, canal closure as one diversion leg, event footprint, M/G/1
   steady state, CO2 without a speed term, calls not ship size, gate and severity rule sharing inputs (OPEN_ITEMS
   D1–D14).

## 6. Audit checklist (done 26 Nov 2026, docs/AUDIT.md; keep as the standard)

1. **It runs:** fresh venv, `pip3 install -r requirements.txt`, the offline test suite passes, the dashboard builds.
2. **Formulas match the cited papers:** BPR, Wardrop equilibrium, Newell queue, M/G/1, gate weights and thresholds,
   EU ETS coverage / phase-in / price source, Haversine distance.
3. **No fabricated or hard-coded numbers** in the agents, API or dashboard.
4. **No data leakage:** the held-out set is not used in tuning or rule design.
5. **The LLM never decides a number.**
6. **Robustness:** Groq 429 and timeouts, PortWatch down (fallback), unknown port or commodity, zero-capacity
   alternatives, empty news feed, malformed LLM output.
7. **Reproducibility:** fixed seeds; runs write to `experiments/runs/` and are promoted only when clean.
8. **The cost model gives plausible outputs** on known disruptions (Shanghai 2022, Suez 2021) — sourced parts done 1 Dec 2026; r still open (B1).

## 7. Remaining build work

The finishing plan in Section 0 (phases 1b to 10) replaces the old list here. After it: final Groq check, refresh
docs/sample_run/, held-out evaluation (labelling kit), then the research paper.

## 8. Research paper (after the project is complete)

- **Built around:** the gap results (ablation); the comparison with published systems C1 to C4 (at least 2 to 3
  strong ones); detection accuracy against the 100 labelled events; LLM-vs-code evidence; architecture comparison;
  response time (cold and warm separately) and measured cost per analysis.
- **Rules:** peer-reviewed sources only; British spelling; no Oxford comma unless needed; simple wording; facts,
  numbers and citations exactly as in the sources; "in our search" wording for the novelty claim; IEEE format last.
- **Separate from the review paper:** "Multi-Agent and LLM-Based Maritime Disruption Response: A Review" (Khantwal,
  Farman, Sharma), finished 4 Nov 2026; see claude/literature-review-handoff.md.

## 9. Other deliverables already finished (for context)

- **Minor project (7th semester):** report submitted 26 Oct 2026; viva 3 Nov 2026 (done).
- **SPM project plan (TEAM_ARGO_PROJECT_PLAN.docx):** one project of 28 working weeks (10 Aug to 30 Oct 2026, semester
  break 2 Nov 2026 to 1 Jan 2027 not counted, then 4 Jan to 23 Apr 2027), 22 activities A to V, critical path 140 days,
  lab-file cover page, index and page borders added. Still needs the Amity logo and the SPM teacher's name on the cover.
- **Timeline on record:** 8th-semester work runs January to April 2027: implementation, experiments, graphs, paper.
