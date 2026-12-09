# SupplyPulse: open items, assumptions, limitations and planned work

Compiled 29 Nov 2026 from docs/BUILD_PLAN.md, docs/EXPERIMENTS.md, docs/RETIRED.md, the code (every `ASSUMPTION` label) and
the git log (105 commits up to 56cd05a). One row per item. **Status:** done / open / planned.
"Where logged" names the file (and section or commit) that records it. Results are from the development set only;
the held-out set (186,810 events) has not been used.

## Summary

| Type | Done | Open | Planned |
|---|---|---|---|
| A. Build and correctness items | 31 | 0 | – |
| B. Open items and decisions | 10 done | 15 | – |
| C. Constants still labelled ASSUMPTION | 7 done | 38 | – |
| D. Limitations (to state in the paper) | – | 14 | – |
| E. Planned stages | 3 done (E7–E9) | – | 7 planned; E2, E3 future work |

Most important before results are reported: **B1 r for the trade-delay
cost**, **B2/B19 enrichment noise and candidate events** (Phase 3), and the **ASSUMPTIONS in C1–C12**.

## A. Done (for the record)

| # | Item | Status | Where logged | Notes |
|---|---|---|---|---|
| A1 | Stage 1 honesty fixes (signal gate replaces 91/82/71%, Route LLM explains only, risk 0/0.5/1, EU ETS coverage and phase-in, whole-word commodity matching, no fabricated dev-server output, 73 tests) | done | BUILD_PLAN 4a; commits 5c3494f–37cddd0 | |
| A2 | F1 0.974, $0.0009 and the other old figures retired, not deleted | done | RETIRED.md; bad3a32 | |
| A3 | `GDLET.py` brought in as `experiments/labeling/count_events_per_year.py` | done | Stage 1 local edits; 5c3494f | confirmed in the repo |
| A4 | BPR delay blow-up (Shanghai 74 d → about 1 d): standard α 0.15, β 4, ships spread per day | done | BUILD_PLAN 5.1; e40c287 | |
| A5 | Wardrop user equilibrium allocation; free-capacity split kept as ablation | done | EXPERIMENTS "Gap 1"; 76bc8c8 | |
| A6 | Capacity-constrained UE (RHO_MAX 0.95) is SupplyPulse's plan; 8-strategy ablation | done | EXPERIMENTS A2; 3577304, 0941333 | |
| A7 | Candidate ports within 1,500 nm; Newell waiting time in every average | done | EXPERIMENTS A3; b7d84e7 | |
| A8 | Gate compares the unrounded score (13,272 gate-enforced development events) | done | BUILD_PLAN 4a; 2c08b68, a3e00dc | |
| A9 | Gate enforced for live GDELT events only; manual scenarios always run | done | BUILD_PLAN 2; 53e2dcb | |
| A10 | Port capacity C_i = p95 of PortWatch daily port calls; TEU × 2.5 and the floor of 20 removed | done | EXPERIMENTS "Port capacity"; 4b0d1b2 | |
| A11 | Multi-terminal PortWatch mapping (Shenzhen, Guangzhou, Ningbo, Tokyo, Osaka, Antwerp, Seattle, Ho Chi Minh + Cai Mep, Sydney → Port Botany); same mapping for live utilisation | done | port_capacity.py; 4b0d1b2 | |
| A12 | Suez, Panama, Malacca capacity from PortWatch Daily_Chokepoints_Data transits (55 → 51, 220 → 256, 38 → 37) | done | EXPERIMENTS "Port capacity"; e6fc116 | |
| A13 | Zero-call days treated as missing (mean, p95, utilisation), counted per port | done | EXPERIMENTS; c515f5e | 23 of 44 ports have some |
| A14 | Demand = PortWatch mean daily calls/transits × closure share | done | EXPERIMENTS "Diverted ships"; c515f5e, e6fc116 | |
| A15 | One fair evaluator for every strategy (Newell queue at C_i, BPR v ≤ 1) | done | EXPERIMENTS "Gap ablation: method"; 8d889c9 | |
| A16 | Over-capacity share split into planned overload share and queued share | done | EXPERIMENTS; c515f5e | |
| A17 | CO2 1,027 kg/nm (597 sensitivity), Vaca-Cabrero et al. 2024 | done | carbon.py; bcf700b | |
| A18 | EUA EUR 69.38/t, Trading Economics July 2024, as used by Vaca-Cabrero (pp. 10–11); "no date" note corrected | done | carbon.py, published_values.json; bcf700b | |
| A19 | Speed 16.20 kn = 388.8 nm/day (Sun et al. 2026, Table 10), 15.28 kn sensitivity | done | route_optimization_agent.py; bcf700b | |
| A20 | Explainability shows 388.8 nm/day with "Sun et al. 2026, Table 10", not 400 | done | Explainability.jsx; this commit | |
| A21 | M/G/1 sensitivities Cs 0.2 and 0.114 (Rauca et al. 2025) | done | gap_ablation.py; bcf700b | |
| A22 | Published values C1–C4 copied from the PDFs, page and table for each | done | published_values.json; 4a5fe8f | |
| A23 | Voyage-level validation against Sun et al. 2026 (method A; A2 waypoints main) | done | EXPERIMENTS "Validation"; c7ae4a7, ce2a21b | |
| A24 | Runs write only to `experiments/runs/` (ignored); git state at run start; promote only clean results | done | EXPERIMENTS rules; bdeec4a | all 15 current results `git_dirty: false` |
| A25 | Five legacy scripts write to `experiments/runs/`; outputs marked LEGACY | done | RETIRED.md; c012d19 | |
| A26 | `generate_graphs.py` and `generate_paper_figures.py` write to `experiments/runs/graphs/`; their old figures marked LEGACY | done | RETIRED.md; this commit | |
| A27 | Old result files compressed to `.json.gz` | done | 56cd05a | |
| A28 | Inventory reallocation ports location-aware | done | BUILD_PLAN 5.4; 8b3a12a | |
| A29 | Dashboard: no hand-typed values; strict JSON (no NaN); last run kept across refresh; whole vs exact ships; capped-port note | done | BUILD_PLAN 5.4; 56f5c73, 28999a3, 8442b8b | |
| A30 | Line endings protected (`.gitattributes`, line-ending test) | done | a9ecb5d | |
| A31 | Groq check after calibration (Shanghai, 29 Nov 2026): 4 calls, 3,285 in / 925 out tokens, 3.2 s, no truncation; every number traced to the code | done | this file, B12 | see B12 for the checker flags |

## B. Open items and decisions

| # | Item | Status | Where logged | What is needed to close it |
|---|---|---|---|---|
| B1 | **Cost model.** Inventory at risk and trade delay dominate: in the 29 Nov Groq check (Shanghai, 592 ships) they are USD 10.90 B and 3.15 B of USD 14.19 B (99%). They come from C1–C5, none sourced. | open (r only) | BUILD_PLAN 5.1 and 5.2 | Cost model replaced 1 Dec 2026 (agents/costs.py, agents/trade_value.py): fuel 164.9 USD/nm, vessel time 37,997 USD/day × delay days, EU ETS; trade delay = cargo value × delay × r, reported over a grid of r with no single total. Still open: r from Hummels & Schaur (2013), AER 103(7), with page and table, once the PDF is in the folder (E12). |
| B2 | **Enrichment noise.** Irrelevant news tagged critical in the development set (e.g. a Multan crime story → USD 3.98 B). | built (8 Dec 2026); detection quality waits for the labels (E6) | BUILD_PLAN 5.4 | `agents/relevance.py`: keyword prefilter on the URL slug (frozen list, ASSUMPTION) + zero-shot facebook/bart-large-mnli (Yin et al. 2019), threshold 0.5 (0.3 / 0.7 sensitivity), fixed in advance. Live events: relevance -> gate -> agents. Development set: 435,889 -> keywords 6,356 (1.46%) -> classifier 4,080 (0.94%) -> gate 50 (0.011%); `experiments/results/relevance_counts.json.gz`. Main results not filtered; sensitivity `gap_ablation_relevance_0.5`. The Multan story has no keyword and is stopped. Closes when E6 gives precision. See also B19. |
| B3 | **Live-feed distance limit.** The live demo maps an event to the nearest port with no distance limit (a Kuwait story was mapped to Genoa); `enrich_gdelt.py` uses 800 nm. | done (4 Dec 2026; merged with Stage 4) | first found 26 Nov 2026 (Stage 1 report); this file | experiments/live_demo.py keeps only events within 800 nm of a port and maps them with the dataset rule (agents/enrichment_rules.py); the dev server and GET/POST /live use it; tests. Merged with Stage 4. |
| B4 | Gate passes few events: 3% of development events reach PROCEED (13,272 of 435,889). With the original severity label, 516 of 520 critical events reach PROCEED, but the gate and the severity rule share inputs, so this says nothing about detection quality (D14). | open | BUILD_PLAN 5.1 | Decide with Tanisha whether the gate design changes; thresholds must not be tuned on the held-out set; score against the 100 labels (E6). |
| B5 | Port risk rating not used in allocation (travel time only). | open | BUILD_PLAN 5.2 | Decide whether high-risk ports are excluded from the candidates. |
| B6 | Two "waiting ship" numbers: the pipeline reports the plan's own excess under RHO_MAX (Shanghai: 133 ships), the fair evaluator counts ships that wait at real capacity (7.4). | done (29 Nov 2026) | EXPERIMENTS "Gap ablation: method"; this file | The plan's figure is the main one ("133 ships held at anchorage so no port exceeds 95%"); Explainability also shows the evaluator's figure at full capacity, labelled; commit 83eb400. |
| B7 | Canal and strait **live** utilisation is still the static value (no live PortWatch chokepoint fetch). | open | this file | Add a live fetch from Daily_Chokepoints_Data with the same 7-day rule, or state that canals are static. |
| B8 | Newell queue assumptions: room μ unchanged after the event, FIFO, waiting ships served pro rata by the same ports. | open | BUILD_PLAN 5.2; queueing.py | Check against data or state as limitations. |
| B9 | `annual_teu_millions` has no recorded source or year (now used only for the LA/Long Beach split). | open | build_reference_databases.py | Cite a dated TEU source, or keep as ASSUMPTION. |
| B10 | Port `commodities` tags typed by hand (drive Inventory reallocation ports). | open | build_reference_databases.py; inventory_agent.py | Source them or keep as ASSUMPTION. |
| B11 | Old GitHub token was in the git remote URL. The URL is now clean (checked 29 Nov 2026). | open (Tanisha's action) | BUILD_PLAN 4b | Tanisha confirms the token was revoked at github.com/settings/tokens. |
| B12 | Number-and-wording check flagged 3 numbers in the Financial Auditor text (49,794 t, 186%, 95%) as "single-port option" not named. They are correct: the paragraph starts "In the single-port option…", but the checker only carries a label into sentences starting with a pronoun ("It", "This", "However, this…"), not "The delay…". Also the Supervisor wrote "48.0% of freight rates" (it means a 48.0% freight-rate increase). | done (29 Nov 2026) | this file | A label in a paragraph's first sentence now carries through the paragraph (tests); Supervisor prompt fixed (no "nearest", "an X% freight-rate increase"); commit 5cb7577. Groq check 29 Nov: all four texts pass. |
| B13 | BUILD_PLAN is out of date in places: §0 and §4 ("code lost", "last updated 26 Nov"), §3 lists FastAPI as current, §4a still describes the old over-capacity metric, §6.7 says results are written to `experiments/results/`; `docs/sample_run/` is from older code. | done (29 Nov 2026) | BUILD_PLAN; docs/sample_run | BUILD_PLAN refreshed (d04c4bb); docs/sample_run regenerated from the current code (298344e). |
| B14 | **Single-port options scored by the same evaluator as the split plan** (they used to show "all to Ningbo" as faster, 2.988 d vs 3.7 d). | done (29 Nov 2026) | agents/evaluation.py; commit 83eb400 | Now 12.008 d with 78% of ships waiting vs the split plan 2.898 d on the same evaluator; test checks the pipeline and the ablation agree. |
| B15 | **Inventory exposure counts cargo more than once:** each matched commodity takes its share of ALL containers (Shanghai: 0.9 + 0.7 + 0.7 = 2.3 × the 473,600 containers on the ships). | done (1 Dec 2026) | agents/inventory_agent.py; found 29 Nov 2026 | Cargo valued once (PortWatch tonnes × value per tonne) and split across commodities with weights normalised to 1; exposure is information, not a cost; test checks the shares sum to 1. |
| B16 | **Cost formulas:** trade delay = one day's trade value per day of delay (not a time cost of the delayed cargo); operating cost uses the event duration, not the extra days; freight increase = freight % × rerouting cost. | done except r (1 Dec 2026) | agents/financial_auditor_agent.py; found 29 Nov 2026 | Trade delay = cargo value × delay days × r (Option B); vessel time uses the delay days; freight % increase dropped. |
| B17 | The live feed still builds its event with its own severity rule and hand-set freight / vessel / duration values (only the 800 nm rule now matches the dataset) | done (8 Dec 2026) | experiments/live_demo.py | `experiments/live_demo.build_live_event`: severity from `assign_severity` (the original label, as in the development file), and duration, freight (with the real mention count), vessels (port-type FALLBACK only), routes, sorted commodities and decision_* from `enrichment_rules.event_rule_fields`, the helper the simulator (POST /simulate) uses too. Missing news values count as 0 for the rules (the gate still rejects them). tests/test_live_event_rules.py. |
| B18 | **Severity label and derived fields disagree.** `fix_severity.py` relabelled 472,607 of 622,699 candidate events after enrichment (critical 740 → 161,094). `duration_hours`, `freight_impact_pct`, `vessels_affected` and every `decision_*` column still follow the original label. The pipeline takes REROUTE from the stored label but the event length from `duration_hours`. | done (8 Dec 2026) | docs/DATA_PIPELINE.md 6.1, 9; EXPERIMENTS | Tanisha chose the ORIGINAL label (assign_severity): every derived field already follows it, fix_severity.py has no source or ASSUMPTION label, and it marks 26% of candidate events critical. `training_set_v2_original.parquet` (make_dataset_v2.py) is the development file; the 12 gap-ablation files, scenario_tables and published_comparison were rerun at 0a2625f and promoted: all strategy summaries unchanged, only distinct cases (852 → 706, 3,221 → 1,466) and the gate split by severity changed. labelling_kit.py scores the original label (reads duration_hours). |
| B19 | **No event-type filter: the 622,699 are candidate events, not disruption events.** No CAMEO code or QuadClass is used; 60 % of the kept 2023 events are cooperation news (root 04 "Consult" alone is 19.9 %). | open (measured by E6) | docs/DATA_PIPELINE.md 6.2 | Use "candidate events" in docs and the paper. Only 1.46% of development events (1.44% of held-out) have a shipping keyword in the URL; 103 of the 13,272 gate-passing events do. The relevance labels (E6) measure how many are real disruptions. |
| B20 | **Reproducibility gaps in the dataset build.** Six of the seven raw year files and the download log are gone, so 3,251,756 cannot be re-checked (2023 recomputes exactly); the CSV → Parquet script is not in the repo; `affected_commodities` (Python set order) and `decision_estimated_cost_usd` (unseeded random) would differ in a rerun. | open | docs/DATA_PIPELINE.md 6.5 | State as a limitation. Option, not a task: the missing raw files could be downloaded again from GDELT (public data) with `fetch_gdelt_master.py`'s settings (09:00 and 16:30 UTC files, the 30 countries) if a full recount is ever needed. |
| B21 | **Old dataset scripts.** (a) `enrich_gdelt.py` and `clean_gdelt_bulk.py` swap the names of GDELT columns 27/28 (`EventBaseCode`/`EventRootCode`): checked 8 Dec 2026, no effect on the 622,699 (the columns are never read); it only changes 729 of 909 `disruption_type` labels in the unused `gdelt_bulk_clean.csv` / `real_data.csv`. (b) `split_dataset.py` writes to the same file names as `merge_enriched.py`. (c) `fetch_gdelt_master.py` would misalign columns if it resumed mid-year. | open | docs/DATA_PIPELINE.md 7 | Mark `split_dataset.py`, `fetch_gdelt_bulk.py`, `clean_gdelt_bulk.py` and `merge_gdelt.py` as outdated (header comment) or move them to an `old/` folder, after Tanisha's yes. Not urgent: nothing current uses them. |
| B22 | **EDA notebook wording.** `notebooks/SupplyPulse_EDA.ipynb` and `create_eda_notebook.py` call the 622,699 "disruption events". | open | docs/DATA_PIPELINE.md | Left as is (old generated artifact). Reword to "candidate events" if the notebook is regenerated. |
| B25 | Dashboard `/simulate`: no separate "Wait at <canal>" row or map marker for ships waiting at a closed canal (OPEN_ITEMS B24); the API already returns it as an alternate with `link_type: wait_at_canal`. | after paper submission (Tanisha, 9 Dec 2026) | dev_dashboard/src/pages/Simulate.jsx | Show the wait row (ships, average wait, expected closure) and a marker at the canal. |
| B24 | **No "wait at the canal" option.** For a canal/strait closure every strategy sent all ships to the bypass route (or the nearest port), so the model could never predict ships waiting for the canal to reopen (found 9 Dec 2026 while planning the case studies). | done (9 Dec 2026; merged on time, inside the 10 Dec time box) | agents/wardrop.py, agents/route_optimization_agent.py, agents/evaluation.py; EXPERIMENTS "Case studies: protocol" | Wait option inside the same capacity-constrained Wardrop equilibrium (wait cost D/2 + x·D/(2μ), μ = C − L; bypass = sourced extra time minus the skipped transit); same choice set for every strategy; port events bit-for-bit unchanged; 26 + 4 tests (tests/test_canal_wait.py). Merged 0e1b2cf; reruns promoted 7ecc7dd and, with the queued split, self-enforcement, price of anarchy and decomposition, 35f647d (EXPERIMENTS "Canal closures: wait or divert"). SupplyPulse stays UE (BUILD_PLAN 2). Dashboard row: B25. |
| B23 | `experiments/live_demo.py` still pre-selects its live event with the old substring keyword filter (`is_valid_supply_chain_event`: URL, location and actor names) before the relevance stage runs. Demo only: the API and the pipeline apply `agents/relevance.py`. | after paper submission (Tanisha, 8 Dec 2026) | experiments/live_demo.py | Replace the pre-selection with `agents/relevance.py` (keywords, then classifier). |
## C. Constants still labelled ASSUMPTION (no source yet)

| # | Constant (value) | File | Status | What is needed to close it |
|---|---|---|---|---|
| C1 | Containers per affected ship, by severity: `CONTAINERS_PER_VESSEL` 800 / 400 / 200 / 100 (containers per ship and containers_per_vessel are the same constant) | agents/inventory_agent.py | done (removed 1 Dec 2026) | No longer used: the cargo is valued from PortWatch trade tonnes. |
| C2 | Exposed share by commodity sensitivity: `SENSITIVITY_SHARE` 0.9 / 0.7 / 0.4 / 0.2 | agents/inventory_agent.py | open (narrowed) | Now only relative weights for splitting the cargo across commodities (normalised to 1; ranking information). No source. |
| C3 | Inventory risk share: `INVENTORY_RISK_SHARE` 0.15 | agents/financial_auditor_agent.py | done (removed 1 Dec 2026) | Inventory at risk dropped from the cost (no source). |
| C4 | Daily trade value delayed: `DAILY_TRADE_VALUE_USD` 850 M / 350 M / 120 M / 40 M by severity | agents/financial_auditor_agent.py | done (1 Dec 2026) | Replaced by PortWatch mean daily import + export tonnes (metric tons) × port value per tonne from Verschuur, Koks & Hall (2022) dataset doi:10.17632/vzzy3b9gg4.1 (CC BY 4.0, 2015 USD); fallback world average USD 808.5/t (p. 3), labelled (only Malacca uses it). |
| C5 | Vessel day rate: `OPERATING_COST_PER_VESSEL_DAY_USD` 25,000 | agents/financial_auditor_agent.py | done (1 Dec 2026) | Sun R. et al. (2026) p. 11 Eqs. 5–6 at 18,875 TEU (Table 9) = USD 37,997/day × delay days; sensitivity Wen et al. 2024 Table 3 (35,000) and Sun L. et al. 2024 p. 9 (75,210). Limitation D13. |
| C6 | Rerouting cost: `COST_PER_NM_USD` 45 per ship per nm, × `SEVERITY_COST_MULTIPLIER` 1.8 / 1.4 / 1.2 / 1.0 | agents/route_optimization_agent.py | done (1 Dec 2026) | Fuel cost 1,027 / 3.114 × USD 500/t = USD 164.9/nm (Sun L. et al. 2024 p. 9; Sun R. et al. 2026 p. 11); no severity multiplier. |
| C7 | `EUR_TO_USD` 1.08 | agents/carbon.py | open | Dated exchange rate (e.g. ECB reference rate for July 2024, to match the EUA date). |
| C8 | Financial alert thresholds by severity: 100 M / 50 M / 10 M / 1 M USD | agents/financial_auditor_agent.py | open | Source or ASSUMPTION; since 1 Dec 2026 the alert compares the costs WITHOUT the trade-delay part. |
| C9 | Freight-rate impact by severity (`FREIGHT_IMPACT`, used as `freight_impact_pct`) | enrich_gdelt.py | done (dropped 1 Dec 2026) | The freight % increase is no longer a cost part. The dataset column freight_impact_pct is still shown to the Supervisor as a rule-based estimate. |
| C10 | Free-flow port time p_i = 1.0 d; canal transit 1.0 d | agents/route_optimization_agent.py | open | Dated time-in-port statistic (e.g. UNCTAD); results are sensitive to it. |
| C11 | `RHO_MAX` 0.95 (utilisation ceiling) | agents/route_optimization_agent.py | open | Source; Shanghai sensitive (0.90 → more waiting). |
| C12 | Candidate radius 1,500 nm; minimum 3 candidates | agents/route_optimization_agent.py | open | Source; sensitivity 1,000 / 2,000 nm done. |
| C13 | Severity → duration: 144 / 72 / 36 / 12 h (`DURATION_MAP`) | enrich_gdelt.py (labelled 29 Nov 2026) | open | Source (durations of past closures). |
| C14 | REROUTE decision rule: critical or high → REROUTE | agents/langgraph_orchestrator.py; enrich_gdelt.py | open | A decision model; never score it against the dataset column made by the same rule. |
| C15 | Closure share 1.0 (sensitivity 0.5, 0.25) | agents/demand.py | open | Scenario parameter; a source per event type if available. |
| C16 | FALLBACK vessel counts for bypass-route events (alternate_route 50 / 25 / 10 / 3 by severity) | enrich_gdelt.py (`capacity_map`); agents/demand.py | open | PortWatch transits for Lombok / Cape, or a source; 1,568 development events use it. |
| C17 | LA / Long Beach split of the one PortWatch entry by annual TEU | agents/port_capacity.py | open | Per-port call counts. |
| C18 | Bypass-route capacities (Cape 300, Lombok 150, Cape Horn 250) and their utilisation (unused by the routing) | build_reference_databases.py | open | None needed while bypasses are uncongested; say so in the paper. |
| C19 | Hand-made alternative lists for canals, straits and bypass routes | ports.json; route_optimization_agent.py | open | Source or ASSUMPTION. |
| C20 | One CO2 value per nm for every ship (no ship size, no speed term) | agents/carbon.py | open | Size and speed-dependent factor (see D5). |
| C21 | M/G/1 SCV 1.0 (main), one server per port with rate = C_i | experiments/gap_ablation.py | open | Port-level service-time data. |
| C22 | Gate weights 0.40 / 0.35 / 0.25, thresholds 0.35 / 0.60, saturation 50 mentions and tone 10 | agents/confidence.py | open | Design choice (BUILD_PLAN 2); evaluate against the 100 labels. |
| C23 | Comparison score weights 0.40 / 0.35 / 0.25, risk by strategic importance, congestion warning at 90% | agents/route_optimization_agent.py | open | Comparison only; label in the paper. |
| C24 | Arrivals spread evenly over max(duration_days, 1) | route_optimization_agent.py; queueing.py | open | Limitation (D7). |
| C25 | Waiting ships sail to the same ports in proportion to the placed flow | route_optimization_agent.py; gap_ablation.py | open | See B8. |
| C26 | Event-to-port distance limit 800 nm | enrich_gdelt.py (labelled 29 Nov 2026) | open | Source or ASSUMPTION; also apply to the live feed (B3). |
| C27 | Haversine great-circle distances | route_optimization_agent.py | open | Limitation (D1). |
| C28 | EU ETS: berth emissions not modelled; canals count as non-EU; UK ETS not modelled | agents/carbon.py | open | Berth fuel-use source; UK ETS rules. |
| C29 | Missing event date → current year (flagged) | agents/financial_auditor_agent.py | open | Keep, flagged. |
| C30 | Reallocation ports shown per commodity: 2 | agents/inventory_agent.py | open | Display choice. |
| C31 | Strategic-importance risk: critical 0, high 0.5, other 1 | agents/route_optimization_agent.py | open | Source or ASSUMPTION. |
| C32 | LLM settings: temperature 0.1, reasoning effort "low", 3 attempts, 60 s timeout, 5 s retry wait | agents/llm_utils.py | open | Settings, not data; state in the paper. |
| C33 | PortWatch client: cache 7 days, trailing 7-day average, 10 s timeout | agents/portwatch_client.py | open | Settings; state in the paper. |
| C34 | Live feed scans the last 2 hours of GDELT | dev_dashboard/server.py | open | Setting. |
| C35 | Number check rounding tolerance 2% | experiments/llm_number_check.py | open | Setting. |
| C36 | Dataset `estimated_cost_usd` column uses a random USD 8,000–25,000 factor (not used by the pipeline) | enrich_gdelt.py (labelled 29 Nov 2026) | open | Do not report that column. |
| C37 | p95 as capacity (the highest regularly observed level, not a true maximum); p90 / p99 sensitivity done | agents/port_capacity.py | open | Decision recorded; state in the paper. |
| C38 | Capacity in vessel calls per day, all vessel types (not TEU) | agents/port_capacity.py | open | Decision recorded; see D8. |
| C39 | Zero-call days treated as missing data | agents/port_capacity.py; agents/demand.py | open | Decision recorded; check whether small ports' zero days are real (Port Said 39). |
| C40 | Default utilisation 0.70 if a port record has none | agents/route_optimization_agent.py | open | Never hit with the current ports.json; keep or remove. |
| C41 | `MIN_EVENT_DAYS` 1 (events shorter than a day use one day of capacity) | agents/route_optimization_agent.py; agents/demand.py | open | Setting. |
| C42 | Severity multipliers and decision rules inside the dataset columns (`decision_*`, `decision_confidence`) | enrich_gdelt.py | open | Retired as evaluation labels (RETIRED.md); do not report. |
| C43 | Value per container by commodity (`avg_value_per_container_usd`, e.g. electronics 85,000) and the commodity sensitivity tags | dataset/reference/commodities.json | done (1 Dec 2026) | Value per container no longer used (replaced by value per tonne); the sensitivity tags remain only for priority and the C2 weights. |
| C44 | Daily time cost r of delayed cargo: grid 0.1%, 0.25%, 0.5%, 1%, 2% per day (a sensitivity grid, not a value) | agents/costs.py | open | r from Hummels & Schaur (2013) once the PDF is added (E12); until then no single total. |
| C45 | Value per tonne in 2015 USD, not adjusted for inflation; import + export tonnes include transhipment (same basis as the Verschuur throughput) | agents/trade_value.py | open | A dated deflator, or state in the paper. Guangzhou uses Nansha only (Huangpu is not in the 2015 data). |

## D. Limitations (to state in the paper)

| # | Limitation | Status | Where logged | What is needed to close it |
|---|---|---|---|---|
| D1 | Great-circle distances are shorter than sea routes (Cape path 4% short, Gibraltar → Rotterdam 8% short, A2) | open | EXPERIMENTS "Validation" | Sea-route distances (e.g. a published distance table). |
| D2 | A canal closure is one diversion leg (Suez → Cape point), not a whole-voyage reroute. Since 4 Dec 2026 the cost model's extra delay subtracts the normal port time at the disrupted port (option C), but the onward leg to the cargo's destination is still not modelled. | open | BUILD_PLAN 5.2; EXPERIMENTS "Validation" | Voyage-level routing for canal events. |
| D3 | Event footprint: only the disrupted port is closed; nearby candidates (Ningbo, 82 nm from Shanghai) may be hit by the same typhoon | open | BUILD_PLAN 5.2 | Exclude ports inside the event footprint. |
| D4 | M/G/1 assumes steady state; a 6-day surge is not, so M/G/1 waits are indicative only | open | BUILD_PLAN 5.2; EXPERIMENTS | State in the paper (the Newell queue is the main waiting model). |
| D5 | CO2 has no speed term: our Cape ÷ Suez CO2 ratio 1.40 misses Sun's 1.53; with (v/v_ref)² it is 1.58 | open | EXPERIMENTS "Validation" | Speed-dependent CO2 (Psaraftis & Kontovas 2014 warn the cubic law may not hold for large fast container ships). |
| D6 | Our time ratio is sailing-only; Sun's round trips include port time | open | EXPERIMENTS "Validation" | Add port time to the voyage check, or keep the note. |
| D7 | Arrivals assumed even over the event; first-in first-out queue | open | queueing.py | Data on arrival patterns. |
| D8 | PortWatch counts ship calls, not ship size, so ports served by very large ships get a low C_i (Shenzhen p95 26; LA + Long Beach about 15) | open | EXPERIMENTS "Port capacity" | TEU-weighted capacity, if a source exists. |
| D9 | Static utilisation in every experiment (reproducible); live PortWatch values change daily | open | EXPERIMENTS rules | State in the paper. |
| D10 | One constructed Singapore → Rotterdam voyage vs Sun's 542 measured voyages | open | EXPERIMENTS "Validation" | More origin–destination pairs. |
| D11 | "Real-time" only where the live GDELT / PortWatch feed is used; experiments are on historical events | open | BUILD_PLAN 2 | Wording rule in the paper. |
| D12 | Detection accuracy not yet measured (labels not done); old F1 is circular | open | BUILD_PLAN 2; RETIRED.md | E6. |
| D13 | Vessel day rate is a container-ship rate (Sun R. et al. 2026), while the PortWatch demand counts all vessel types | open | agents/costs.py | Day rates for bulk carriers and tankers from a source, weighted by the port's call mix. |
| D14 | **Paper note (Tanisha, 8 Dec 2026):** the signal gate and `assign_severity` share inputs (mentions, Goldstein, tone), so "516 of 520 critical events reach PROCEED" is not evidence of detection quality: the two rules agree because they read the same numbers. Detection quality is reported only against the human labels (E6). | open | docs/DATA_PIPELINE.md 9; B18 | Wording rule in the paper. |

## E. Planned stages

| # | Item | Status | Where logged | What is needed to close it |
|---|---|---|---|---|
| E1 | Final Groq check after the build is finished (all four agents, number-and-wording check, tokens, time); then refresh `docs/sample_run/` | planned | BUILD_PLAN 4a Part B; this file | Run when B1 and B12 are done. |
| E2 | Stage 2b: `agents/architectures.py` (sequential, parallel, hierarchical) | future work (8 Dec 2026 plan), not built | BUILD_PLAN 4a; EXPERIMENTS "Stage 2b" | Approved 1 Dec 2026: sequential, parallel, supervisor-routed with an LLM routing call (invalid JSON → code rule, counted as a failure; routing agreement with the severity rule reported). Starts after the cost model is merged. |
| E3 | Stage 2b: `experiments/architecture_benchmark.py` | future work (8 Dec 2026 plan), not built | BUILD_PLAN 4a | Approved 1 Dec 2026: 3 architectures × (30 events by severity + 5 cold runs); time (cold/warm separately), tokens, number-check pass rate; 95% bootstrap CIs; about 424K tokens. |
| E4 | Stage 2b: `experiments/llm_vs_code_decision.py` (Jannelli-style evidence) | planned | BUILD_PLAN 4a | Approved 1 Dec 2026: code / LLM alone / LLM + solver tool, 50 events stratified by severity × 2 repeats; agreement, number errors, invalid plans, token cost; 95% bootstrap CIs; about 330K tokens. Max 180K tokens a day, estimate shown before each day. |
| E5 | `make_figures.py`: paper figures from the new result files only | planned | BUILD_PLAN 7.3 | Build after the results are final; old figures stay LEGACY. |
| E6 | Relevance labelling by Tanisha and Mirza (held-out): 100 random + 100 keyword-matched events, blind sheets; kappa, then precision (main), recall (random sample, 95% interval), F1 of the gate alone vs relevance + gate (`labelling_kit.py --score-relevance`) | planned | experiments/labeling/README.md; BUILD_PLAN 2, 7.2 | The two reviewers fill `experiments/labeling/relevance_sheet_tanisha.csv` and `relevance_sheet_mirza.csv` (label yes/no, basis article/url_only) independently, following the guide in the README. `label_sheet.csv` (100 events, never filled) is replaced and kept unchanged. |
| E7 | Stage 4: FastAPI `api/main.py` (POST /simulate, POST /runs, WS /runs/{id}/stream, GET /runs/{id}, GET /results) and `agents/simulation.py` | done: merged into major-project (tag v0.9-demo) | BUILD_PLAN 4a Stage 4 | api/main.py: POST /simulate, /runs, /live, WS /runs/{id}/stream, GET /runs, /results, /reference, /replays; agents/simulation.py with the dataset rules; tests for every endpoint. Waiting for Tanisha's check in Chrome. |
| E8 | Stage 4: dashboard `/simulate` page with a Leaflet map of the ports and routes, simulator form, live agent timeline | done: merged into major-project (tag v0.9-demo) | BUILD_PLAN 4a Stage 4 | /simulate page: Leaflet + OpenStreetMap (attribution; plain background if tiles fail), plan on the map, bypass sea lanes from the Verschuur et al. network, WebSocket timeline with GET fallback; /results page with a two-panel chart. Waiting for the check in Chrome. |
| E9 | Stage 4: cached replay mode for when Groq rate-limits | done: merged into major-project (tag v0.9-demo) | BUILD_PLAN 2 (deployment) | Three real runs in data/replays/ (13,384 Groq tokens); POST /replays/{name}; ./demo.sh --replay runs with no internet, Groq or PortWatch. |
| E10 | PostgreSQL (SQLAlchemy, Alembic, JSONB), Run History page, Docker Compose, deploy (Vercel, Render, Neon/Supabase; reference data and a small held-out sample only) | after paper submission (8 Dec 2026 plan) | BUILD_PLAN 2, 7.4 | After the paper is submitted (Tanisha, 8 Dec 2026); retiring the old port-5001 dev server too. |
| E11 | Final held-out evaluation; then the research paper (on hold until the project is complete); queued gaps: Arrhenius decay for perishables, geopolitical escalation tracking | planned | BUILD_PLAN 0, 2, 8 | After E1–E6. Other open deliverable: SPM plan cover needs the Amity logo and the SPM teacher's name (BUILD_PLAN 9). |
| E12 | Add Hummels & Schaur (2013), "Time as a trade barrier", AER 103(7), to "30 RESEARCH PAPERS/"; take r with page and table; then report one total | planned | agents/costs.py; this file | Tanisha adds the PDF. |
