# SupplyPulse experiments (Stages 2-3)

Rules for every experiment (BUILD_PLAN sections 2 and 6):

- **Development set only** (435,889 events) for building and comparing. The held-out set (186,810 events) is
  loaded only through `experiments.common.load_held_out(..., purpose="final_evaluation")`, and only for the final
  detection-accuracy score. Nothing is tuned on it.
- **Gate setting is explicit.** Every experiment states `enforce_gate=True/False` (a required `--gate` flag
  for the ablation) and the setting is saved in its result file. This is separate from the pipeline policy,
  where the gate is enforced for live GDELT events only.
- **Every result file** in `experiments/results/` records the git commit, seed (42), dataset split, gate setting,
  model and key constants (`experiments/common.py: run_metadata`).
- **Runs never write tracked files** (since 29 Nov 2026). Every run writes to `experiments/runs/` (git-ignored) and
  records the git state at its START (`git_dirty` counts modified tracked files and untracked, non-ignored files).
  `python3 -m experiments.promote_results NAME ...` copies a result into `experiments/results/` only if
  `git_dirty` is false and its commit is HEAD. (Before, parallel runs wrote tracked result files while the other
  runs were still going, which set `git_dirty` to true.) Ablation results are written as `.json.gz`.
- **No numbers from memory.** Published values come only from the PDFs (`experiments/published_values.json`).
- Static port utilisation (`ports.json`) is used so results are reproducible; live PortWatch values change daily.
- **Response times: cold and warm runs are reported separately.** Every run result has `timing_condition`:
  `portwatch` = `cold` (a utilisation was fetched live from PortWatch in that run), `warm` (all from the local cache)
  or `static`, and `llm_client` = `new` (Groq client created in that run), `reused` or `disabled`.
  Use `experiments.common.split_by_timing(results)`; never average cold and warm runs together.

## Stage 2a (no LLM)

| Script | What it does | Data | Status |
|---|---|---|---|
| `experiments/common.py` | Loaders, held-out guard, seeded sampling, gate filter, result writer | — | built, tested |
| `experiments/gap_ablation.py` | Gap 1 ablation: eight strategies (nearest, score without BPR, free-capacity split, uncapped/capped user equilibrium (capped = SupplyPulse), uncapped/capped system optimum, BPR without split), one fair evaluator. Over-capacity share, travel time, waiting ships, M/G/1 wait, CO2 / EU ETS, gate split | development | run at full size 29 Nov 2026 (calibrated) |
| `experiments/labelling_kit.py` | Cohen's kappa between the two reviewers; gate precision / recall / F1 against agreed labels; severity baseline | 100 held-out events (final evaluation) | built, tested; waiting for labels |
| `experiments/published_comparison.py` | C1-C4 comparison from `published_values.json` | PDFs | values filled from the PDFs with page and table (28 Nov 2026); status COMPLETE; values not given by a paper are marked `not_in_paper` |
| `experiments/llm_number_check.py` | Every number in an LLM text must come from that agent's prompt and be described as the right thing (split plan vs single-port option) | run output | built, tested |

### Ship allocation model (since 28 Nov 2026)

SupplyPulse allocates diverted ships by a **Wardrop (1952) user equilibrium** (`agents/wardrop.py`).
Travel time of a diverted ship at receiving link i, with x_i diverted ships per day:

`t_i(x_i) = s_i + p_i · (1 + 0.15 · ((L_i + x_i) / C_i)^4)`

| Symbol | Meaning | Source |
|---|---|---|
| s_i | sailing time = Haversine great-circle distance / 388.8 nm per day | distance from ports.json coordinates (great-circle, so shorter than real sea routes: ASSUMPTION); speed 16.20 kn, Sun et al. (2026), Table 10, p. 13 (sensitivity 15.28 kn) |
| p_i | free-flow port time: 1.0 day for ports, 1.0 day transit + normal queue for canals/straits | **ASSUMPTION**, no source yet; results are sensitive to it (table below) |
| L_i | ships already at the port per day = current utilisation × capacity | cargo ports: 12-month mean daily port calls (IMF PortWatch, Daily_Ports_Data, accessed 29 Nov 2026) |
| C_i | daily capacity (vessel_capacity), vessel calls per day | cargo ports: p95 of daily port calls, 21 Nov 2025 – 20 Nov 2026 (same source); canals/straits: ASSUMPTION |
| 0.15, 4 | BPR alpha, beta | U.S. Bureau of Public Roads (1964), Traffic Assignment Manual; values as stated in Sheffi, Y. (1985), Urban Transportation Networks, Prentice-Hall, p. 358, eq. [13.20] ("α = 0.15 and β = 4.0 are typically used"; checked 10 Dec 2026 in the MIT-hosted PDF, PDF page 374) |

Every port used has the same travel time T; every unused port has t_i(0) ≥ T. T is found by bisection
(tolerance max(1e-9 days, 1e-12·T), at most 200 iterations). Every ship is assigned, even above total capacity.
**Open-ocean bypass routes** (port_type `alternate_route`: Cape of Good Hope Route, Lombok Strait, Cape Horn Route)
are uncongested: t_i = s_i, no capacity limit; if one is used, T = its s_i. **Canals and straits** (port_type
`chokepoint`: Suez Canal, Panama Canal, Strait of Malacca) are treated like ports.

The **system optimum** minimises the total time of all ships at the links (diverted + existing):
every port used has the same marginal time `s_i + p_i · (1 + 0.75 · v_i^4)`, v_i = (L_i + x_i)/C_i.

The recommended port is the port with the most ships. The 0.40 risk + 0.35 time + 0.25 cost score is shown for
comparison only and is not used for allocation.

### Port capacity C_i (since 29 Nov 2026)

**Source:** IMF PortWatch, Daily_Ports_Data, accessed 29 Nov 2026 (field `portcalls`). The 12-month snapshot is saved in
`data/portwatch/daily_ports_2025-11-21_2026-11-20.json.gz` (written by `fetch_portwatch_snapshot.py`, with the fetch date),
so every result can be reproduced without re-fetching. Code: `agents/port_capacity.py`; `build_reference_databases.py`
writes the values into `ports.json`.

- **Unit:** capacity is in **vessel calls per day, all vessel types PortWatch counts (cargo + tanker), not TEU.**
- **C_i = 95th percentile** of the daily port calls over 21 Nov 2025 – 20 Nov 2026 (365 days, linear interpolation).
  The p95 is the **highest level the port regularly handled, not a true physical maximum**; a port can exceed it on
  a few days a year. Sensitivity: p90 and p99 (`gap_ablation --capacity-percentile 90|99`).
- **Zero-call days are missing data** (decision 29 Nov 2026): they are left out of the mean and the percentile and
  counted per port (23 of 44 ports have some; most: Port Said 39, Jebel Ali 30, Cape Town 24, Jeddah 18,
  Seattle-Tacoma 11; Shanghai 3). The list is saved in every ablation result (`zero_call_days_per_port`).
- **Static utilisation** = 12-month mean daily calls ÷ C_i. Live utilisation = last 7 days' mean daily calls ÷ C_i,
  with the same PortWatch ids.
- **Ports made of several PortWatch entries** are summed: Shenzhen = Shekou + Yantian + Chiwan; Guangzhou = Nansha +
  Huangpu (not the Nansha LNG terminal); Ningbo-Zhoushan = Ningbo + Zhoushan; Tokyo-Yokohama; Osaka-Kobe;
  Antwerp-Bruges = Antwerp + Zeebrugge; Seattle-Tacoma; Ho Chi Minh = Saigon + Cai Mep. Sydney uses Port Botany.
- **Los Angeles and Long Beach** share one PortWatch entry; its calls are split by annual TEU (**ASSUMPTION**).
- **Suez Canal, Panama Canal, Strait of Malacca** (since 29 Nov 2026): the same rule on daily **transits** from
  IMF PortWatch, Daily_Chokepoints_Data, accessed 29 Nov 2026 (field `n_total`, same window, zero days missing; no
  zero days in the year). Snapshot: `data/portwatch/daily_chokepoints_2025-11-21_2026-11-20.json.gz`.

  | Canal / strait | Old C (hand-set) | Old util | New C = p95 transits | New util (mean ÷ p95) | Mean transits/day |
  |---|---|---|---|---|---|
  | Suez Canal | 55 | 0.88 | 51 | 0.808 | 41.18 |
  | Strait of Malacca | 220 | 0.85 | 256 | 0.882 | 225.86 |
  | Panama Canal | 38 | 0.90 | 37 | 0.841 | 31.10 |

- **Open-ocean bypass routes** (Cape of Good Hope, Lombok, Cape Horn) stay uncongested; their hand-set values are
  not used by the routing code.
- **Replaced:** the old rule `max(20, round(annual_teu_millions × 2.5))` (no source; 25 of 44 ports sat on the floor of 20)
  and the TEU-based baseline utilisation formula. 41 of 44 ports changed by more than 10%.
- **Limitation:** calls count ships, not their size, so ports served by very large ships (Shenzhen p95 26,
  Los Angeles + Long Beach about 15) get a low C_i compared with their TEU throughput.

### Diverted ships (demand, since 29 Nov 2026)

`agents/demand.py`, used by the pipeline and by every experiment:

- **Ships per day = mean daily PortWatch calls of the disrupted port × closure share**, in the same unit as C_i
  (vessel calls per day, all vessel types; same 12-month snapshot; zero-call days left out).
- **Closure share is a scenario parameter**, not tied to severity: main run **1.0** (full closure), sensitivity **0.5**
  and **0.25** (ASSUMPTION: no source for how much traffic an event diverts). An event can carry its own
  `closure_share`.
- **Duration** still comes from the dataset's severity rule (ASSUMPTION); ships over the event = ships per day ×
  max(duration_days, 1).
- **Suez, Panama and Malacca** use their mean daily PortWatch **transits** × closure share (Suez 41.18/day, so a
  6-day full closure = 247 ships instead of the dataset's 500).
- **Open-ocean bypass routes** as disrupted locations (development set: Lombok 1,467 events, Cape of Good Hope 63,
  Cape Horn 38) keep the dataset's severity-rule vessel count, labelled `FALLBACK` (`demand.source =
  severity_rule_fallback`). Cape Horn has no PortWatch chokepoint entry; Lombok and the Cape are not mapped because
  they stay bypass routes.
- The dataset's own count is kept as `dataset_vessels_affected`. `gap_ablation --demand severity_rule` reproduces
  the old demand.

### A2: capacity-constrained equilibrium (since 28 Nov 2026, SupplyPulse's plan)

BPR has no hard capacity limit, but the M/G/1 queue is unstable at utilisation ≥ 1, so the two models disagreed
above capacity. SupplyPulse now uses a **utilisation ceiling RHO_MAX = 0.95 (ASSUMPTION: keeps M/G/1 stable; no source)**:
each congested link takes at most `L_i + x_i <= RHO_MAX · C_i`, so `x_i(T) = min(uncapped x_i(T), RHO_MAX·C_i − L_i)`
(0 if the link is already at or above the ceiling). Open-ocean bypass routes have no cap. Ports below the ceiling share
one travel time T; a port at the ceiling may be faster (t_i < T); unused ports have t_i(0) ≥ T. If demand is larger
than the total capped room and no bypass route exists, the ships that fit are assigned and the rest is reported as
**excess demand (ships waiting)**: never hidden, never forced over the cap, and not priced (no sourced waiting-cost model).
The uncapped user equilibrium and system optimum are kept as ablation strategies, plus a capped system optimum.

Shanghai (manual scenario, 350 ships over 144 h = 58.33 ships/day, p_i = 1.0 d, static utilisation, no LLM).
Per-port columns are Busan / Shenzhen / Singapore; M/G/1 wait in hours:

| Strategy | Ships per port | % of capacity | BPR port time (d) | M/G/1 wait | Avg travel time | Avg port time | Max utilisation | Excess demand | CO2 (t) |
|---|---|---|---|---|---|---|---|---|---|
| capped UE (main) | 96 / 103 / 96 | 95% / 95% / 95% | 1.122 / 1.122 / 1.122 | 8.0 h / 6.3 h / 4.9 h | 3.731 d | 1.122 d | 95% | 55 ships (9.11/day) | 18,326 |
| uncapped UE | 259 / 91 / 0 | 143% / 92% / 78% | 1.623 / 1.108 / 1.056 | unstable / 3.9 h / 0.9 h | 2.746 d | 1.489 d | 143% | 0 | 10,467 |
| capped SO | 96 / 103 / 96 | 95% / 95% / 95% | 1.122 / 1.122 / 1.122 | 8.0 h / 6.3 h / 4.9 h | 3.731 d | 1.122 d | 95% | 55 ships (9.11/day) | 18,326 |
| uncapped SO | 184 / 166 / 0 | 121% / 109% / 78% | 1.319 / 1.216 / 1.056 | unstable / unstable / 0.9 h | 2.637 d | 1.270 d | 121% | 0 | 11,385 |
| free-capacity split | 109 / 121 / 120 | 99% / 99% / 99% | 1.143 / 1.144 / 1.146 | 37.4 h / 33.7 h / 34.1 h | 3.823 d | 1.144 d | 99% | 0 | 22,312 |
| all-to-Busan | 350 / 0 / 0 | 169% / 71% / 78% | 2.233 / 1.038 / 1.056 | unstable / 0.8 h / 0.9 h | 3.356 d | 2.233 d | 169% | 0 | 9,353 |

Times are averaged over the ships that are assigned, so capped and uncapped rows are not directly comparable on time
(the capped rows leave 55 ships waiting). Shanghai's demand exceeds the total capped room (49.2 ships/day), so all three
ports fill to the ceiling and the capped UE equals the capped SO.

RHO_MAX sensitivity of the main plan:

| RHO_MAX | Ships (B / Sh / Si) | % of capacity | Excess demand | Avg travel time | Max M/G/1 wait |
|---|---|---|---|---|---|
| 0.90 | 78 / 82 / 68 | 90% / 90% / 90% | 122 ships (20.26/day) | 3.598 d | 3.8 h |
| 0.95 | 96 / 103 / 96 | 95% / 95% / 95% | 55 ships (9.11/day) | 3.731 d | 8.0 h |
| 0.98 | 106 / 116 / 113 | 98% / 98% / 98% | 15 ships (2.42/day) | 3.793 d | 20.6 h |

### Gap ablation: method

For each event, the alternates of its port are taken from `ports.json`. Ships are spread over the event,
`ships per day = vessels / max(duration_days, 1)`.

| Strategy | Ships go to |
|---|---|
| `nearest` | all to the nearest usable alternate (Haversine) |
| `score_no_bpr` | all to the best port by 0.40 risk + 0.35 sailing time + 0.25 cost |
| `free_capacity_split` | in proportion to free daily capacity (the old split; ignores distance) |
| `user_equilibrium` | uncapped Wardrop user equilibrium (ablation) |
| `capped_user_equilibrium` | **SupplyPulse**: capacity-constrained user equilibrium, ceiling RHO_MAX = 0.95 |
| `system_optimal` | uncapped Wardrop system optimum (ablation) |
| `capped_system_optimal` | capacity-constrained system optimum, ceiling RHO_MAX = 0.95 |
| `bpr_no_split` | all to the best port by the same score, using travel time with all ships there |

**Baseline sources (checked 10 Dec 2026; nothing cited from memory).** Each source was read where stated; a baseline
with no verifiable published source is labelled a constructed ablation.

| Baseline | Source | Where it was checked |
|---|---|---|
| Uncapped UE | Wardrop, J.G. (1952), Some theoretical aspects of road traffic research, Proceedings of the Institution of Civil Engineers 1(3), 325–362, DOI 10.1680/ipeds.1952.11259: first criterion, p. 345. Beckmann, M.J., McGuire, C.B., Winsten, C.B. (1955), Studies in the Economics of Transportation, RAND RM-1488-PR: Ch. 3 "Equilibrium" (§3.1.1 Formulation of the Equilibrium Conditions, p. 3.5) | Wardrop: text of the local PDF `30 RESEARCH PAPERS/Maritime, congestion, routing/[7]Wardrop 1952.pdf`, journal p. 345 (both criteria read); volume, issue, pages, year from the Crossref record of the DOI (the ICE page refused access). Beckmann: RAND product page rand.org/pubs/research_memoranda/RM1488.html (title, authors, 1955, RM-1488-PR, publisher RAND) and the contents pages ii–iii of the RAND PDF (scanned; read as page images). The 1956 Yale University Press edition was not checked, so the RAND memorandum is cited |
| Uncapped SO | Wardrop (1952), second criterion (average journey time a minimum), p. 345. Beckmann et al. (1955), Ch. 4 "Efficiency" (§4.3 Efficient Transportation in Networks, p. 4.13; §4.4.2 Equilibrium and Efficiency Flows, p. 4.25) | as above |
| Capped SO | Correa, J.R., Schulz, A.S., Stier-Moses, N.E. (2004), Selfish routing in capacitated networks, Mathematics of Operations Research 29(4), 961–976, DOI 10.1287/moor.1040.0098: Wardrop equilibria and the system optimum in networks with arc capacities (also the source for SupplyPulse's capped UE) | Crossref record of the DOI, including the abstract (the INFORMS page refused access) |
| BPR, no split | **Constructed ablation** (single-port rule: SupplyPulse's score with BPR travel time, all ships to one port). Its port-time function: U.S. Bureau of Public Roads (1964), Traffic Assignment Manual (Urban Planning Division, U.S. Department of Commerce) | Manual: Google Books record (title, Bureau of Public Roads, 1964). That the BPR function t = t0 (1 + (v/c)^α) comes from this manual: Spiess, H. (1990), Conical volume-delay functions, Transportation Science 24(2), 153–158, DOI 10.1287/trsc.24.2.153, p. 153 eq. (2) and reference 2 (local scanned PDF `[8]spiess-1990-…pdf`, read as page images; Crossref record). The constants α = 0.15, β = 4 (wardrop.py): Sheffi, Y. (1985), Urban Transportation Networks: Equilibrium Analysis with Mathematical Programming Methods, Prentice-Hall, p. 358, eq. [13.20], which gives t_a = t_a⁰ [1 + α (x_a / c′_a)^β], attributes it to the U.S. Bureau of Public Roads and states that α = 0.15 and β = 4.0 are typically used; there c′_a is the "practical capacity" (travel time 15% above free flow), while SupplyPulse uses C_i, the p95 daily capacity (unchanged). Checked 10 Dec 2026 in the free PDF hosted by MIT (web.mit.edu/sheffi/www/documents/sheffi_urban_trans_networks.pdf, PDF page 374; publisher and year on web.mit.edu/sheffi/www/urbanTransportation.html); the 1964 manual itself was not accessed |
| Score, no BPR | **Constructed ablation** (SupplyPulse's earlier weighted score 0.40 risk + 0.35 sailing time + 0.25 cost, all ships to the best port) | no published source |
| Free-capacity split | **Constructed ablation** (SupplyPulse's earlier split, in proportion to free daily capacity, ignoring distance) | no published source |
| Nearest port | **Constructed ablation** (all ships to the nearest usable alternate). Related but not the same rule: Soltani and Al-e-Hashem (2023), Transportation Research Part C 153, 104146, send a skipped port's cargo to the nearest port of the new route | local PDF `[10]Soltani & Al-e-Hashem (2023)…pdf` (HAL preprint, pp. 4 and 9) |

Not cited: Larsson and Patriksson (1999), Side constrained traffic equilibrium models, Transportation Research Part B
33(4), 233–264: the Crossref record was read but the abstract was not accessible, so its content was not checked.

Metrics: **one evaluator for every strategy** (since 29 Nov 2026, `fair_port` in `experiments/gap_ablation.py`),
weighted by diverted ships and then by events. Whatever strategy sent the ships, each link is judged at its
**real capacity C_i** (RHO_MAX is not used here) on the ships it serves over the event, x_i per day:

| Step | Formula |
|---|---|
| Room for diverted ships | μ_i = C_i − L_i (existing traffic keeps its slots) |
| x_i ≤ μ_i | no queue |
| x_i > μ_i | Newell (1982) fluid queue: E_i = (x_i − μ_i)·D ships wait, each W_i = x_i·D / (2μ_i); total E_i × W_i ship-days |
| μ_i ≤ 0 | the ships there are counted as unplaceable, not averaged in |
| Port time, every ship at i | p_i·(1 + 0.15·v⁴), v = (L_i + min(x_i, μ_i)) / C_i ≤ 1 |
| Ship time | s_i + port time (+ W_i for a waiting ship); averaged over **all** ships |
| Open-ocean bypass | no queue, no port time |

- **Why BPR's v stops at 1:** once a port is full the extra delay is the queue; BPR above 1 would count it twice.
  (Before, all 500 Suez ships at Durban gave V/C 8.3 and a BPR port time of 722 days.)
- **A capped plan's waiting ships** are served later by its ports in proportion to the placed flow, so they count at
  those ports like every other ship. The strategy's own unplaced share is still reported (excess-demand share).
- **Planned overload share** (since 29 Nov 2026): share of all diverted ships that the plan itself sends to a port
  above C_i at the moment of allocation (placed flow x_i with (L_i + x_i)/C_i > 1). Capped plans are always 0.
  **Queued share**: share of all diverted ships that wait (the Newell queue above). Both replace the old
  "over-capacity share", which mixed the two. **Max utilisation**: highest offered V/C. **Travel time without queue**: sailing + BPR port time only.
- **System total time**: ship-days per day of all ships at the receiving links, BPR on the placed flow (the
  system-optimum objective; the system optimum is lowest on it, tested).
- **M/G/1 wait** (separate metric): Pollaczek–Khinchine, `Wq = λ·E[S²] / (2(1 − ρ))`, `E[S²] = (1 + cs²)·E[S]²`. Each congested link is one
  server with service rate = `vessel_capacity` per day (ASSUMPTION); arrivals = current load + diverted ships per day.
  `cs² = 1.0` is the main setting (ASSUMPTION, exponential service); sensitivities cs = 0.2 and 0.114 (Rauca et al. 2025).
  Unstable queues (ρ ≥ 1) are reported as a share of ships; the mean wait is over stable links only.
- **CO2 and EU ETS cost**: `agents/carbon.py` (Directive (EU) 2023/959), with the event year for the phase-in.
- **Excess-demand share**: the strategy's own ships per day that do not fit under its ceiling (capped strategies only).
- **Limitation:** M/G/1 assumes a steady state; a 6-day surge is not a steady state, so the waits are indicative only.

Because utilisation is static and vessels / duration follow the dataset rules, the result depends only on
(port, severity, vessels, duration, year). Each distinct case is computed once and weighted by its number of events.

### A3: candidate ports and waiting ships (since 28 Nov 2026)

**Candidate ports.** The hand-made 3-port `alternate_ports` lists left out obvious ports (Shanghai never got
Ningbo-Zhoushan, 82 nm away). For a disrupted **cargo port**, the candidates are now every cargo port within
**1,500 nm (ASSUMPTION: about 3.9 days at 388.8 nm/day; no source)**, excluding the disrupted port; if fewer than
**3 (ASSUMPTION)** are inside the radius, the nearest cargo ports are added (Santos and Lagos have none within 1,500 nm;
Callao, Durban and Cape Town have one). For a disrupted **canal, strait or bypass route** the alternative is a
different route, so its hand-made list (with the bypass routes) is kept (ASSUMPTION, no source).

**Waiting ships** (Newell, G.F. (1982), *Applications of Queueing Theory*, 2nd ed., deterministic queueing).
With diverted arrivals λ ships/day, room under the ceiling μ ships/day and event length D days (λ > μ, no bypass):

- **E = (λ − μ) · D** is the number of ships that **cannot be placed immediately** and wait at anchorage;
- **W = λ · D / (2μ)** is the average wait of a waiting ship;
- **total waiting = E × W ship-days**, which is the area between the cumulative arrival and departure curves
  (checked numerically in `tests/test_queueing.py`);
- the average wait over all diverted ships is E × W / (λ · D) = (λ − μ) · D / (2μ).

ASSUMPTIONS: arrivals spread evenly; after the event the ports keep the same room μ; first-in first-out; waiting
ships then sail to the same ports in proportion to the placed flow. **Every time average is over ALL ships**
(waiting ships included), so all strategies are compared over the same ships; "ships waiting" and "average wait of
waiting ships" are reported separately.

### Results: full rerun with PortWatch demand (29 Nov 2026)

One rerun with everything calibrated so far: **C_i** = PortWatch p95 (ports: Daily_Ports_Data; Suez, Panama, Malacca:
Daily_Chokepoints_Data; zero days missing), **demand** = PortWatch mean daily calls/transits × closure share 1.0, the
**fair evaluator**, **CO2 1,027 kg/nm**, **EUA EUR 69.38/t**, **16.20 kn**. Still ASSUMPTION: closure share, durations
(severity rule), p_i = 1.0 d, RHO_MAX = 0.95, radius 1,500 nm, SCV 1.0, EUR→USD 1.08. Development set only, seed 42,
no sampling, static utilisation, no LLM. All 15 result files: commit c012d19, `git_dirty: false` (written to
`experiments/runs/`, then promoted). The earlier calibrated run with severity-rule demand is in git history (commit fd21191).

Severity relabelled to the original rule (8 Dec): all strategy summaries unchanged; only case groupings and the gate split by severity changed.
(Phase 1b, B18. The 12 gap-ablation files, `scenario_tables` and `published_comparison` were rerun on
`training_set_v2_original.parquet` at commit 0a2625f, `git_dirty: false`, and promoted; each gap-ablation file records
`dev_file` and its sha256. Of 1,632 summary numbers, 1,604 are bit-for-bit equal and 28 differ only in the 16th
significant digit (summation order); the Shanghai/Suez tables are identical. `validation_sun2026` does not read the
dataset and still comes from c012d19. The previous files are in git history.)

**Metrics:** *planned overload share* = share of ships the plan itself sends to a port above C_i at allocation;
*queued share* = share of ships that wait (Newell queue at C_i), event-weighted like the other means; the
ship-weighted share of waiting ships is shown next to it.

**Shanghai and Suez, before vs after** (`experiments/scenario_tables.py`; after = `experiments/results/scenario_tables.json`;
before = `experiments/results/before_calibration/scenario_tables_stage0.json`: TEU × 2.5 capacities, old evaluator, old
constants, severity-rule demand). *Before, the queued share is the old evaluator's, which never queued an uncapped
strategy (BPR absorbed every overload), so "0.00*" there does not mean nobody waited. "Planned overload" before = the
old over-capacity share, which used the placed flow, i.e. the same definition.

**Shanghai (P001, critical, 144 h).** Before: 350 ships (severity rule). After: **592 ships** = 98.68/day × closure 1.0 × 6 days (IMF PortWatch, Daily_Ports_Data, accessed 29 Nov 2026).

| Strategy | | Ships per port | Planned overload | Queued share | Avg wait of waiting ships | Avg travel time, all ships | Max offered V/C | CO2 (t) |
|---|---|---|---|---|---|---|---|---|
| **capped UE (SupplyPulse)** | before | Ningbo-Zhoushan 101, Busan 96, Guangzhou 78, Shenzhen 75 | 0.00 | 0.00* | 0.00 d | 2.193 d | 0.95 | 9,016 |
| | after | Ningbo-Zhoushan 133, Tokyo-Yokohama 113, Osaka-Kobe 107, Busan 73, Ho Chi Minh 68, Guangzhou 63, Shenzhen 35 | 0.00 | 0.01 | 3.07 d | 2.898 d | 1.01 | 404,354 |
| capped SO | before | Ningbo-Zhoushan 101, Busan 96, Guangzhou 66, Shenzhen 63, Osaka-Kobe 24 | 0.00 | 0.00* | 0.00 d | 2.199 d | 0.95 | 9,131 |
| | after | Ningbo-Zhoushan 133, Tokyo-Yokohama 113, Osaka-Kobe 107, Busan 73, Ho Chi Minh 68, Guangzhou 63, Shenzhen 35 | 0.00 | 0.01 | 3.07 d | 2.898 d | 1.01 | 404,354 |
| uncapped UE | before | Ningbo-Zhoushan 350 | 1.00 | 0.00* | 0.00 d | 1.858 d | 1.44 | 1,705 |
| | after | Ningbo-Zhoushan 488, Busan 104 | 1.00 | 0.65 | 10.72 d | 8.528 d | 1.66 | 89,035 |
| uncapped SO | before | Ningbo-Zhoushan 233, Busan 107, Guangzhou 10 | 0.67 | 0.00* | 0.00 d | 1.786 d | 1.21 | 4,384 |
| | after | Ningbo-Zhoushan 298, Busan 128, Osaka-Kobe 70, Guangzhou 62, Shenzhen 34 | 0.72 | 0.37 | 6.45 d | 4.401 d | 1.31 | 201,575 |
| free-capacity split | before | Ningbo-Zhoushan 61, Shenzhen 61, Guangzhou 58, Busan 55, Tokyo-Yokohama 48, Osaka-Kobe 41, Ho Chi Minh 26 | 0.00 | 0.00* | 0.00 d | 2.653 d | 0.87 | 13,175 |
| | after | Ningbo-Zhoushan 131, Tokyo-Yokohama 113, Osaka-Kobe 105, Busan 76, Ho Chi Minh 68, Guangzhou 64, Shenzhen 35 | 1.00 | 0.01 | 3.02 d | 2.887 d | 1.00 | 404,731 |
| nearest | before | Ningbo-Zhoushan 350 | 1.00 | 0.00* | 0.00 d | 1.858 d | 1.44 | 1,705 |
| | after | Ningbo-Zhoushan 592 | 1.00 | 0.78 | 13.65 d | 12.008 d | 1.86 | 49,794 |
| score, no BPR | before | Ningbo-Zhoushan 350 | 1.00 | 0.00* | 0.00 d | 1.858 d | 1.44 | 1,705 |
| | after | Ningbo-Zhoushan 592 | 1.00 | 0.78 | 13.65 d | 12.008 d | 1.86 | 49,794 |
| BPR, no split | before | Ningbo-Zhoushan 350 | 1.00 | 0.00* | 0.00 d | 1.858 d | 1.44 | 1,705 |
| | after | Ningbo-Zhoushan 592 | 1.00 | 0.78 | 13.65 d | 12.008 d | 1.86 | 49,794 |

**Suez Canal (P045, critical, 144 h).** Before: 500 ships (severity rule). After: **247 ships** = 41.18/day × closure 1.0 × 6 days (IMF PortWatch, Daily_Chokepoints_Data, accessed 29 Nov 2026).

| Strategy | | Ships per port | Planned overload | Queued share | Avg wait of waiting ships | Avg travel time, all ships | Max offered V/C | CO2 (t) |
|---|---|---|---|---|---|---|---|---|
| **capped UE (SupplyPulse)** | before | Cape of Good Hope 500 | 0.00 | 0.00* | 0.00 d | 10.041 d | – | 119,445 |
| | after | Cape of Good Hope 247 | 0.00 | 0.00 | 0.00 d | 10.331 d | – | 1,018,862 |
| capped SO | before | Cape of Good Hope 500 | 0.00 | 0.00* | 0.00 d | 10.041 d | – | 119,445 |
| | after | Cape of Good Hope 247 | 0.00 | 0.00 | 0.00 d | 10.331 d | – | 1,018,862 |
| uncapped UE | before | Cape of Good Hope 500 | 0.00 | 0.00* | 0.00 d | 10.041 d | – | 119,445 |
| | after | Cape of Good Hope 247 | 0.00 | 0.00 | 0.00 d | 10.331 d | – | 1,018,862 |
| uncapped SO | before | Cape of Good Hope 500 | 0.00 | 0.00* | 0.00 d | 10.041 d | – | 119,445 |
| | after | Cape of Good Hope 247 | 0.00 | 0.00 | 0.00 d | 10.331 d | – | 1,018,862 |
| free-capacity split | before | Cape of Good Hope 465, Cape Town 18, Durban 17 | 0.00 | 0.00* | 0.00 d | 10.081 d | 0.67 | 119,069 |
| | after | Cape of Good Hope 240, Durban 4, Cape Town 3 | 0.00 | 0.00 | 0.00 d | 10.344 d | 0.67 | 1,017,362 |
| nearest | before | Durban 500 | 1.00 | 0.00* | 0.00 d | 82.543 d | 4.69 | 109,144 |
| | after | Durban 247 | 1.00 | 0.90 | 28.71 d | 36.304 d | 4.35 | 930,991 |
| score, no BPR | before | Cape of Good Hope 500 | 0.00 | 0.00* | 0.00 d | 10.041 d | – | 119,445 |
| | after | Cape of Good Hope 247 | 0.00 | 0.00 | 0.00 d | 10.331 d | – | 1,018,862 |
| BPR, no split | before | Cape of Good Hope 500 | 0.00 | 0.00* | 0.00 d | 10.041 d | – | 119,445 |
| | after | Cape of Good Hope 247 | 0.00 | 0.00 | 0.00 d | 10.331 d | – | 1,018,862 |

Reading:
- **Shanghai.** Demand rises from 350 to 592 ships (98.68 calls/day for 6 days), just above all the room the 7 candidate
  ports have at full capacity (98.1/day). SupplyPulse uses all 7 ports, sends no ship above C_i, and 1% of ships wait
  about 3 days; average 2.898 d. The free-capacity split ends almost the same (2.887 d), but its planned overload is
  1.00: it puts every port slightly above C_i. Sending everything to Ningbo-Zhoushan makes 78% of ships wait 13.7 days.
- **Suez.** Demand falls from 500 to 247 ships (41.18 transits/day). Every strategy except "nearest" goes round the Cape
  (10.331 d, no queue). "All to Durban" makes 90% of ships wait about 29 days.

### Full gap ablation (development set, seed 42, no sampling, static utilisation)

Result files in `experiments/results/`, all `.json.gz`: `gap_ablation` (gate enforced, main), `gap_ablation_gate_off`, and
the sensitivity files below. Every file records its configuration (git commit and `git_dirty`, gate, demand source and
closure share, capacity source and percentile, radius, RHO_MAX, p_i, SCV, CO2 per nm, speed, EUA price) and the
zero-call days per port. Bypass-route events (Lombok 1,467, Cape of Good Hope 63, Cape Horn 38 in the development set)
use the labelled FALLBACK demand.

Values updated 10 Dec 2026 to the promoted files (commit 4e2b4d0, clean), which include the canal-wait option (9 Dec, OPEN_ITEMS B24): ships at a closed canal can wait for the reopening, and waiting ships emit no extra CO2 (ASSUMPTION). Values before the canal-wait option are kept only in the labelled "before → now" note under "Canal closures: wait or divert" and in git history (before 7ecc7dd).

**Run 1, gate enforced: 13,272 events, 706 distinct cases** (852 with the old fix_severity label: severity is part of the case key) (demand: 13,237 events PortWatch, 35 FALLBACK).

| Strategy | Planned overload share | Queued share (all) | (a) Queued at ports | (b) Waiting at canals | Waiting ships, ship-weighted | Avg wait of waiting ships | Avg travel time, all ships | Avg port time | M/G/1 wait (stable ports) | Unstable M/G/1 share | Own excess demand | Max offered V/C | CO2 (t) | EU ETS (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| nearest | 0.810 | 0.474 | 0.434 | 0.040 | 0.644 | 9.867 d | 5.368 d | 1.094 d | 0.289 d | 0.810 | 0.000 | 1.58 | 16,987 | 32,847 |
| score without BPR | 0.729 | 0.449 | 0.408 | 0.040 | 0.616 | 10.043 d | 5.380 d | 1.090 d | 0.179 d | 0.729 | 0.000 | 1.56 | 18,621 | 17,003 |
| free-capacity split | 0.147 | 0.055 | 0.054 | 0.002 | 0.122 | 2.800 d | 3.930 d | 1.038 d | 0.313 d | 0.147 | 0.000 | 0.90 | 53,989 | 52,897 |
| uncapped UE | 0.709 | 0.371 | 0.332 | 0.039 | 0.484 | 5.493 d | 4.112 d | 1.089 d | 1.023 d | 0.709 | 0.000 | 1.34 | 21,289 | 34,602 |
| **capped UE (SupplyPulse)** | 0.000 | 0.093 | 0.054 | 0.039 | 0.221 | 5.152 d | 3.416 d | 1.065 d | 0.888 d | 0.147 | 0.069 | 0.98 | 31,087 | 47,263 |
| uncapped SO | 0.417 | 0.190 | 0.166 | 0.025 | 0.295 | 3.717 d | 3.384 d | 1.073 d | 0.709 d | 0.417 | 0.000 | 1.12 | 32,571 | 40,496 |
| capped SO | 0.000 | 0.078 | 0.054 | 0.025 | 0.180 | 3.701 d | 3.379 d | 1.064 d | 0.864 d | 0.147 | 0.069 | 0.98 | 38,331 | 47,086 |
| BPR without split | 0.693 | 0.412 | 0.372 | 0.040 | 0.574 | 7.723 d | 4.882 d | 1.089 d | 0.626 d | 0.693 | 0.000 | 1.39 | 23,673 | 18,483 |

**Run 2, gate off: 435,889 events, 1,466 distinct cases** (3,221 with the old label) (demand: 434,321 events PortWatch, 1,568 FALLBACK).

| Strategy | Planned overload share | Queued share (all) | (a) Queued at ports | (b) Waiting at canals | Waiting ships, ship-weighted | Avg wait of waiting ships | Avg travel time, all ships | Avg port time | M/G/1 wait (stable ports) | Unstable M/G/1 share | Own excess demand | Max offered V/C | CO2 (t) | EU ETS (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| nearest | 0.836 | 0.507 | 0.456 | 0.051 | 0.677 | 5.064 d | 3.759 d | 1.084 d | 0.179 d | 0.836 | 0.000 | 1.60 | 7,793 | 15,057 |
| score without BPR | 0.729 | 0.463 | 0.412 | 0.051 | 0.642 | 5.157 d | 3.787 d | 1.078 d | 0.268 d | 0.729 | 0.000 | 1.55 | 8,711 | 9,173 |
| free-capacity split | 0.146 | 0.048 | 0.046 | 0.002 | 0.103 | 1.501 d | 3.823 d | 1.029 d | 0.307 d | 0.146 | 0.000 | 0.90 | 29,710 | 27,782 |
| uncapped UE | 0.719 | 0.397 | 0.347 | 0.051 | 0.533 | 3.002 d | 3.208 d | 1.078 d | 7.129 d | 0.719 | 0.000 | 1.36 | 9,514 | 16,219 |
| **capped UE (SupplyPulse)** | 0.000 | 0.097 | 0.046 | 0.051 | 0.216 | 3.143 d | 3.129 d | 1.054 d | 0.928 d | 0.143 | 0.064 | 0.98 | 16,046 | 24,304 |
| uncapped SO | 0.418 | 0.216 | 0.168 | 0.048 | 0.349 | 2.270 d | 2.960 d | 1.061 d | 0.822 d | 0.418 | 0.000 | 1.12 | 13,465 | 19,977 |
| capped SO | 0.000 | 0.094 | 0.046 | 0.048 | 0.201 | 2.574 d | 3.123 d | 1.052 d | 0.889 d | 0.143 | 0.064 | 0.97 | 17,451 | 24,241 |
| BPR without split | 0.682 | 0.423 | 0.372 | 0.051 | 0.605 | 4.075 d | 3.658 d | 1.076 d | 0.534 d | 0.682 | 0.000 | 1.39 | 10,906 | 10,542 |

**Gate split by severity** (development set, 435,889 events; severity = original `assign_severity` label since 8 Dec 2026):

| Severity | PROCEED | MONITOR_AND_HOLD | REJECTED | With the old fix_severity label: PROCEED |
|---|---|---|---|---|
| critical | 516 | 4 | 0 | 12,680 |
| high | 12,122 | 49,101 | 0 | 450 |
| medium | 576 | 55,499 | 74,980 | 142 |
| low | 58 | 40,419 | 202,614 | 0 |
| total | 13,272 | 145,023 | 277,594 | 13,272 |

The gate and `assign_severity` read the same inputs (mentions, Goldstein, tone), so their agreement (516 of 520 critical
events reach PROCEED) is not evidence of detection quality; detection is reported only against the human labels
(OPEN_ITEMS D14, E6).

**Sensitivity (SupplyPulse = capped UE, gate enforced):**

| Run | File | Planned overload | Queued share (all) | (a) at ports | (b) at canals | Avg wait of waiting ships | Avg travel time, all ships | M/G/1 wait | CO2 (t) | EU ETS (USD) |
|---|---|---|---|---|---|---|---|---|---|---|
| main (closure 1.0, p95, 1,500 nm, SCV 1.0, 1,027 kg/nm, 16.20 kn) | `gap_ablation.json.gz` | 0.000 | 0.0927 | 0.0537 | 0.0389 | 5.152 d | 3.416 d | 0.888 d | 31,087 | 47,263 |
| closure share 0.5 | `gap_ablation_closure_0.5.json.gz` | 0.000 | 0.0399 | 0.0002 | 0.0397 | 4.847 d | 2.841 d | 1.288 d | 13,009 | 22,351 |
| closure share 0.25 | `gap_ablation_closure_0.25.json.gz` | 0.000 | 0.0399 | 0.0000 | 0.0399 | 3.264 d | 2.510 d | 0.708 d | 5,074 | 8,361 |
| capacity p90 | `gap_ablation_capacity_p90.json.gz` | 0.000 | 0.1147 | 0.0785 | 0.0362 | 5.376 d | 3.693 d | 6.371 d | 34,248 | 48,099 |
| capacity p99 | `gap_ablation_capacity_p99.json.gz` | 0.000 | 0.0553 | 0.0161 | 0.0393 | 4.917 d | 3.051 d | 0.728 d | 28,476 | 45,445 |
| radius 1,000 nm | `gap_ablation_radius_1000.json.gz` | 0.000 | 0.1224 | 0.0834 | 0.0389 | 5.441 d | 3.572 d | 0.877 d | 29,688 | 47,263 |
| radius 2,000 nm | `gap_ablation_radius_2000.json.gz` | 0.000 | 0.0475 | 0.0086 | 0.0389 | 6.261 d | 3.377 d | 1.346 d | 33,719 | 48,544 |
| Cs 0.2 (SCV 0.04) | `gap_ablation_scv_0.04.json.gz` | 0.000 | 0.0927 | 0.0537 | 0.0389 | 5.152 d | 3.416 d | 0.462 d | 31,087 | 47,263 |
| Cs 0.114 (SCV 0.013) | `gap_ablation_scv_0.013.json.gz` | 0.000 | 0.0927 | 0.0537 | 0.0389 | 5.152 d | 3.416 d | 0.450 d | 31,087 | 47,263 |
| CO2 597 kg/nm | `gap_ablation_co2_597.json.gz` | 0.000 | 0.0927 | 0.0537 | 0.0389 | 5.152 d | 3.416 d | 0.888 d | 18,071 | 27,474 |
| speed 15.28 kn | `gap_ablation_speed_15.28.json.gz` | 0.000 | 0.0928 | 0.0537 | 0.0390 | 5.169 d | 3.533 d | 0.888 d | 31,005 | 47,261 |

Reading:
- **Demand is much smaller than the severity rule assumed.** Over the gate-enforced events, the diverted ships fall from
  1.56 million to 0.59 million (−62%); at New York-New Jersey, the most frequent port (18% of events), from 429,450 to
  71,915. So waiting drops a lot compared with the previous run (SupplyPulse: 42.7% → 11.6% of ships waiting,
  ship-weighted; travel time 5.520 → 3.526 d; both figures from before the canal-wait option of 9 Dec).
- **SupplyPulse never overloads a port at allocation** (planned overload 0), but with the canal-wait option both
  system optima have a **shorter mean travel time** with the gate enforced: capped SO 3.379 d and uncapped SO
  3.384 d against SupplyPulse's 3.416 d. The gap is on canal closures, where each ship weighs only its own wait (price of anarchy:
  ratio 1.147 on the 38 canal cases, 0.9996 on the 668 port cases; "Canal closures: wait or divert"). Slower:
  free-capacity split 3.930, uncapped UE 4.112, single-port strategies 4.88–5.38 d. The uncapped SO sends 41.7% of
  ships into ports above C_i and 19.0% queue. (Before the canal-wait option SupplyPulse had the lowest average
  travel time, 3.526 d; that statement no longer holds.)
- **Gate off**, the uncapped SO's mean travel time is 2.960 d (planned overload 41.8%) against SupplyPulse's 3.129 d
  (capped SO 3.123 d).
- **Single-port strategies** (gate enforced) send 69–81% of ships above C_i, and 41–47% of ships queue, 7.7–10.0 days
  each on average.
- **Closure share** matters most at the ports: at 0.5 almost no ship queues at a port (0.02%) and travel time is
  2.841 d; at 0.25, 2.510 d; about 4% of ships still wait at a closed canal in both. Then capacity percentile (p90:
  7.9% queued at ports; p99: 1.6%) and radius (1,000 nm: 8.3%; 2,000 nm: 0.9%).
- **Cs changes only the M/G/1 wait**, CO2 597 kg/nm scales CO2 and ETS by 597/1,027, 15.28 kn adds 0.12 d.
- The **unstable M/G/1 share** of the capped plans (0.147) is not a planned overload: it comes from the waiting ships,
  which the evaluator adds to the arrivals at the ports that serve them.

### Relevance stage (8 Dec 2026, OPEN_ITEMS B2, B19)

`agents/relevance.py`: keyword prefilter on the URL slug (frozen list, ASSUMPTION), then the zero-shot classifier
facebook/bart-large-mnli (Yin, Hay and Roth, EMNLP 2019; revision d7645e12) with the hypothesis "This news is about
a disruption to ports, shipping or supply chains." Score = P(entailment) against contradiction; relevant if score >=
0.5 (ASSUMPTION fixed in advance; 0.3 / 0.7 sensitivity). Applied to live GDELT events (relevance -> gate -> agents);
the development-set experiments above are NOT filtered. Result: `experiments/results/relevance_counts.json.gz`
(commit 1e31fa6, `git_dirty: false`, CPU, 311 s for the classifier).

| Development set (435,889 events) | Threshold 0.3 | **Threshold 0.5** | Threshold 0.7 |
|---|---|---|---|
| after keywords | 6,356 (1.46%) | 6,356 (1.46%) | 6,356 (1.46%) |
| after classifier | 4,629 (1.06%) | **4,080 (0.94%)** | 3,504 (0.80%) |
| after gate (PROCEED) | 59 | **50** | 46 |

The gate alone passes 13,272 events; only 103 of them have a shipping keyword. Most frequent keywords: ship 1,401,
hurricane 705, port 661, houthi 642, strait 534. These counts say nothing yet about precision: that comes from the
held-out labels (experiments/labeling/README.md).

**Sensitivity: gap ablation on the relevant events** (`gap_ablation_relevance_0.5.json.gz`, commit 4e2b4d0 with the
canal-wait option, gate enforced, threshold 0.5: 50 events, 40 distinct cases). SupplyPulse (capped UE): planned
overload 0.000, queued 0.095, average travel time 3.470 d (main run 3.416 d); capped SO 3.449 d, uncapped SO 3.466 d
(planned overload 0.466), nearest port 6.277 d (planned overload 0.920). Same order as the main run (capped SO,
uncapped SO, then SupplyPulse), on far fewer events. (Before the canal-wait option: 3.536 d, capped SO 3.537 d,
uncapped SO 3.554 d, commit 1bfc81d.)

### Scenario sweep: the main rerouting result (8 Dec 2026, BUILD_PLAN 0 step 4)

`experiments/scenario_sweep.py`, result `experiments/results/scenario_sweep.json.gz` (commit 951c0b7,
`git_dirty: false`). Every cargo port (44) x closure share (1.0, 0.5, 0.25) x duration (144, 72, 36, 12 h, the
severity rule, ASSUMPTION) = **528 scenarios**, each built exactly as POST /simulate builds it (PortWatch demand for
all 528) and scored by the one fair evaluator (`gap_ablation.evaluate_case`). No LLM, no gate, static utilisation,
EU ETS year 2026 (ASSUMPTION).

**Main summary, every scenario weighted equally:**

| Strategy | Planned overload | Queued share | Average travel time (d) |
|---|---|---|---|
| **SupplyPulse (capped UE)** | **0.000** | **0.0171** | **2.647** |
| Capped SO | 0.000 | 0.0171 | 2.648 |
| Uncapped SO | 0.351 | 0.1138 | 2.635 |
| Uncapped UE | 0.500 | 0.2053 | 2.963 |
| BPR, no split | 0.477 | 0.2091 | 3.493 |
| Free-capacity split | 0.053 | 0.0169 | 3.724 |
| Score, no BPR | 0.502 | 0.2335 | 3.804 |
| Nearest port | 0.551 | 0.2645 | 3.818 |

**In short (agreed wording, 10 Dec 2026):** Across all 528 port
scenarios, SupplyPulse plans zero overload at the travel time of the capacity-constrained optimum (within 0.01 d);
the uncapped optimum is 0.012 d faster only by sending 35% of ships above capacity. Without the 10 fallback ports
(408 scenarios), the uncapped optimum is slower than SupplyPulse (2.213 vs 2.172 d).

**Extra line, weighted by the disrupted port's PortWatch traffic (mean daily calls):** SupplyPulse 2.473 d (overload
0), capped SO 2.474 d, uncapped SO 2.545 d (overload 0.541), nearest port 6.024 d (overload 0.767).

**Paired comparison per scenario** (SupplyPulse travel time minus the other; positive = SupplyPulse slower; ties are
differences under 1e-9 d):

| SupplyPulse minus | Median | Worst case (max) | Other faster | Ties | SupplyPulse faster |
|---|---|---|---|---|---|
| Capped SO, all 528 | 0.000 d | **+0.0095 d** (Sydney, high, 0.5) | **38 (7.2%)** | 338 | 152 |
| Capped SO, 408 without fallback ports | 0.000 d | +0.0043 d (Antwerp-Bruges, critical, 0.25) | 33 (8.1%) | 244 | 131 |
| Uncapped SO, all 528 | 0.000 d | **+2.542 d** (Durban, low, 1.0) | **198 (37.5%)** | 166 | 164 |
| Uncapped SO, 408 without fallback ports | 0.000 d | +0.738 d (Singapore, low, 0.5) | 148 (36.3%) | 129 | 131 |

- SupplyPulse **loses to uncapped SO in 37.5% of scenarios**, by up to 2.54 days. In those scenarios uncapped SO's
  plan overloads on average 59.5% of the ports it uses (planned overload 0.595); SupplyPulse's never does.
- Against capped SO (also no overload) the difference is tiny both ways: at most 0.0095 d slower, at most 0.037 d
  faster.
- SupplyPulse has the lowest travel time of all eight strategies in 57.0% of scenarios, zero planned overload in
  100%, and the lowest mean travel time at 27 of 44 ports.

**Paired differences with cluster bootstrap and port-level Wilcoxon** (`experiments/sweep_significance.py`, result
`sweep_significance.json`, commit a27da57, clean; reads the promoted `scenario_sweep.json.gz`, commit 4e2b4d0; no
scenario rerun). Per scenario: SupplyPulse minus the baseline (negative = SupplyPulse lower, i.e. faster or less
overload). Ties: |difference| ≤ 1e-9. 95% CI: cluster bootstrap of the scenario mean, ports resampled with
replacement with all their scenarios (scenarios of one port are not independent), 10,000 resamples, seed 42,
percentile interval. Wilcoxon signed-rank (two-sided) on the **port-level** mean differences (44 ports; 34 without
fallback ports), not on single scenarios. Zero handling: Wilcoxon's original method (SciPy zero_method "wilcox"):
ports whose mean difference is 0 (≤ 1e-9) are dropped before ranking; their number is the "zero" column; "+ / −"
counts the remaining ports where SupplyPulse is higher / lower; exact null distribution when no |difference| ties,
otherwise the normal approximation with tie correction (all planned-overload tests). **Descriptive over a fixed
scenario grid** (44 ports × 3 closure shares × 4 durations), not a random sample of disruptions; no correction for
multiple comparisons (7 baselines × 2 metrics × 2 subsets).

*All 528 scenarios, 44 ports:*

| SupplyPulse minus | Travel time: mean [95% CI] (d) | Median | Ties | SupplyPulse lower / higher | Wilcoxon, ports: zero; + / −; W; p | Planned overload: mean [95% CI] | Ties | Wilcoxon, ports: zero; p |
|---|---|---|---|---|---|---|---|---|
| Capped SO | -0.0014 [-0.0028, -0.0004] | +0.0000 | 338 | 152 / 38 | 13; 8 / 23; 92; 0.002 | +0.000 [+0.000, +0.000] | 528 | 44; not computed (all 0) |
| Uncapped SO | +0.0122 [-0.0353, +0.0693] | +0.0000 | 166 | 164 / 198 | 4; 13 / 27; 296; 0.128 | -0.351 [-0.439, -0.263] | 303 | 15; <0.001 |
| Uncapped UE | -0.3165 [-0.4553, -0.1891] | +0.0000 | 207 | 198 / 123 | 5; 6 / 33; 65; <0.001 | -0.500 [-0.592, -0.405] | 245 | 8; <0.001 |
| Free-capacity split | -1.0770 [-1.3969, -0.8065] | -0.8456 | 0 | 493 / 35 | 0; 0 / 44; 0; <0.001 | -0.053 [-0.098, -0.015] | 500 | 38; 0.024 |
| BPR, no split | -0.8465 [-1.3339, -0.4572] | -0.0884 | 142 | 310 / 76 | 3; 5 / 36; 45; <0.001 | -0.477 [-0.585, -0.369] | 276 | 11; <0.001 |
| Score, no BPR | -1.1568 [-2.2259, -0.4858] | -0.0264 | 147 | 297 / 84 | 4; 5 / 35; 42; <0.001 | -0.502 [-0.608, -0.394] | 263 | 10; <0.001 |
| Nearest port | -1.1717 [-2.2578, -0.4817] | +0.0000 | 183 | 237 / 108 | 4; 5 / 35; 42; <0.001 | -0.551 [-0.650, -0.453] | 237 | 7; <0.001 |

*408 without fallback ports, 34 ports:*

| SupplyPulse minus | Travel time: mean [95% CI] (d) | Median | Ties | SupplyPulse lower / higher | Wilcoxon, ports: zero; + / −; W; p | Planned overload: mean [95% CI] | Ties | Wilcoxon, ports: zero; p |
|---|---|---|---|---|---|---|---|---|
| Capped SO | -0.0016 [-0.0033, -0.0005] | +0.0000 | 244 | 131 / 33 | 6; 7 / 21; 69; 0.002 | +0.000 [+0.000, +0.000] | 408 | 34; not computed (all 0) |
| Uncapped SO | -0.0405 [-0.0679, -0.0154] | +0.0000 | 129 | 131 / 148 | 3; 8 / 23; 105; 0.004 | -0.342 [-0.437, -0.246] | 236 | 11; <0.001 |
| Uncapped UE | -0.3819 [-0.5452, -0.2372] | +0.0000 | 154 | 164 / 90 | 4; 5 / 25; 26; <0.001 | -0.493 [-0.602, -0.383] | 190 | 7; <0.001 |
| Free-capacity split | -0.8006 [-0.9637, -0.6443] | -0.7793 | 0 | 381 / 27 | 0; 0 / 34; 0; <0.001 | -0.059 [-0.108, -0.010] | 384 | 29; 0.039 |
| BPR, no split | -0.8873 [-1.4794, -0.4358] | -0.0937 | 109 | 247 / 52 | 2; 4 / 28; 17; <0.001 | -0.451 [-0.578, -0.324] | 224 | 10; <0.001 |
| Score, no BPR | -1.2888 [-2.5898, -0.4702] | -0.0284 | 114 | 234 / 60 | 3; 4 / 27; 17; <0.001 | -0.483 [-0.613, -0.353] | 211 | 9; <0.001 |
| Nearest port | -1.4480 [-2.7880, -0.5705] | +0.0000 | 134 | 196 / 78 | 3; 4 / 27; 17; <0.001 | -0.554 [-0.672, -0.436] | 182 | 6; <0.001 |
Reading:
- **Capped SO:** the same planned overload in every scenario (0) and a mean travel-time difference of −0.0014 d
  [−0.0028, −0.0004] (SupplyPulse lower); 23 ports lower, 8 higher, 13 equal; p = 0.002 (port level).
  SupplyPulse vs capped SO differs by about 2 minutes per ship: statistically detectable but practically negligible;
  it arises because SO minimises the planning model's cost while all strategies are scored by the separate fair
  evaluator.
- **Uncapped SO, all 528:** travel time not distinguishable (+0.0122 d [−0.0353, +0.0693], p = 0.13); planned overload
  −0.351 [−0.439, −0.263] (p < 0.001). **Without fallback ports:** SupplyPulse lower, −0.0405 d [−0.0679, −0.0154],
  p = 0.004.
- **Every other baseline:** SupplyPulse lower in both travel time and planned overload, all CIs below 0, p ≤ 0.039.

**3-port fallback:** 120 scenarios (10 ports) use the nearest-port fallback (fewer than 3 cargo ports within
1,500 nm, ASSUMPTION): Brisbane, Callao, Cape Town, Colon, Durban, Lagos (Apapa), Melbourne, New York-New Jersey,
Santos, Sydney (Botany). Without them (408 scenarios): SupplyPulse 2.172 d, capped SO 2.174 d, uncapped SO 2.213 d
(overload 0.342), nearest port 3.620 d.

**Where SupplyPulse does worst (mean over the port's 12 scenarios):** Durban 4.378 d vs nearest port 3.630 d (overload
0.667); Brisbane 3.348 d vs uncapped SO 2.786 d (0.684); Melbourne 3.040 d vs 2.634 d (0.522); Santos 8.024 d vs
7.716 d (0.885); Seattle-Tacoma 1.487 d vs nearest 1.406 d (0.333); Los Angeles 1.764 d vs uncapped SO 1.695 d
(0.624). The first four are fallback ports.

**By closure share and duration** (SupplyPulse vs uncapped SO, travel days; uncapped SO overload):
- closure 1.0: 3.114 vs 3.078 (0.522); 0.5: 2.555 vs 2.551 (0.405); 0.25: 2.272 vs 2.275 (0.127).
- 144 h: 2.695 vs 2.957; 72 h: 2.650 vs 2.647; 36 h: 2.624 vs 2.492; 12 h: 2.619 vs 2.442 (overload 0.34-0.36).
  Uncapped SO is faster on short closures because it can overload ports; it is slower on the longest ones.

**Canals and straits, separate table (not in the main summary), 36 scenarios:** Suez, Panama, Malacca with
PortWatch chokepoint demand. *Before 9 Dec 2026 (no wait option; kept for comparison, superseded by the next
section):* every strategy except two gave 7.772 d with no overload (free-capacity split 7.776 d); nearest port
10.060 d (overload 0.333).

### Canal closures: wait or divert (9 Dec 2026, OPEN_ITEMS B24)

**What changed.** A closed canal now has a "Wait at <canal>" option inside the same capacity-constrained Wardrop
equilibrium (method and ASSUMPTIONs (a)-(c) in "Case studies: protocol" below), and a bypass costs its EXTRA time
relative to transiting the canal. Same choice set for every strategy. Port events are bit-for-bit unchanged (528
sweep scenarios, 668 port cases in each gap-ablation file, the Shanghai table). Files: commit 4e2b4d0, all 15
promoted with git_dirty false (35f647d); every value that existed before is identical to 0e1b2cf (7ecc7dd), only new
fields were added.

**Decision (Tanisha, 9 Dec 2026, BUILD_PLAN 2):** SupplyPulse stays the capacity-constrained user equilibrium (UE).
On canal events the system optimum (SO) is faster: this is the price of anarchy. UE is a stable plan no carrier wants
to deviate from, and it is the behavioural prediction the case studies test.

**"Queued" is now split** into (a) queued at receiving ports and (b) waiting at a closed canal; the combined
`queued_share` is kept for comparison. Waiting ships emit no extra CO2 (ASSUMPTION (c)).

**Main gap ablation** (13,272 events, 706 cases; 38 canal cases = 536 events), event-weighted:

| Strategy | Travel (d) before → now | Queued (combined) before → now | (a) at ports | (b) at canals |
|---|---|---|---|---|
| SupplyPulse (capped UE) | 3.526 → 3.416 | 0.054 → 0.093 | 0.054 | 0.039 |
| Capped SO | 3.527 → 3.379 | 0.054 → 0.078 | 0.054 | 0.025 |
| Uncapped SO | 3.533 → 3.384 | 0.166 → 0.191 | 0.166 | 0.025 |
| Uncapped UE | 4.222 → 4.112 | 0.332 → 0.371 | 0.332 | 0.039 |
| Free-capacity split | 3.982 → 3.930 | 0.054 → 0.055 | 0.054 | 0.002 |
| Nearest/wait | 5.959 → 5.368 | 0.468 → 0.474 | 0.434 | 0.040 |

Planned overload shares are unchanged except nearest (0.848 → 0.810: nearest now waits at the canal instead of
overloading the nearest port). The 12 sensitivity files show the same pattern, with 0 port cases changed in each.

**Canal table, sweep (36 scenarios, equal weights):**

| Strategy | Before | Now, p95: travel / waiting | Now, stated capacity: travel / waiting |
|---|---|---|---|
| Nearest/wait | 10.060 (overload 0.333) | 6.185 / 1.000 | 4.000 / 1.000 |
| SupplyPulse (capped UE) | 7.772 | 4.005 / 0.748 | 3.385 / 0.840 |
| Capped SO = uncapped SO | 7.772 | 3.790 / 0.658 | 3.270 / 0.785 |
| Free-capacity split | 7.776 | 9.789 / 0.088 | 9.487 / 0.225 |

No canal strategy overloads a port; every queued ship in this table is waiting at the canal. Room in the canal after
reopening, μ = C − L (ships/day), p95 → stated: Suez 9.792 → 55.792, Malacca 30.208 → 110.208, Panama 5.883 → 4.883
(the stated 36/day is below the p95 of 37).

Share waiting by expected duration at p95, 144 / 72 / 36 / 12 h, SupplyPulse (capped SO in brackets):
- Suez 0.79 / 1.0 / 1.0 / 1.0 (0.54 / 0.86 / 1.0 / 1.0); Malacca 0.0 / 0.07 / 0.44 / 0.68 (0.0 / 0.03 / 0.22 / 0.42);
  Panama 1.0 at every duration (0.84 / 1.0 / 1.0 / 1.0): the Cape Horn detour is 19.25 extra days.

**Price of anarchy** = SupplyPulse (capped UE) travel ÷ capped SO travel:

| | Port events | Canal events | Canal, 144 h | 72 h | 36 h | 12 h |
|---|---|---|---|---|---|---|
| Sweep (528 / 36 scenarios) | 0.9995 (2.647 / 2.648 d) | 1.057 (4.005 / 3.790 d) | 1.097 | 1.030 | 1.016 | 1.027 |
| Main gap ablation (668 / 38 cases) | 0.9996 (3.245 / 3.246 d) | 1.147 (7.497 / 6.536 d) | 1.082 (6 cases) | 1.159 (18) | 1.000 (9) | 1.000 (5) |

On port events UE and capped SO are the same to 4 digits (ratio just below 1 because the evaluator scores real
capacity, not the plan's). On canal events UE is 6-15% slower.

**Self-enforcement on canal events:** of the ships a plan sends to the bypass (or a port), the share whose wait cost
at that plan's own solution is lower than the cost of the option they were sent to, and their mean gain from
switching to waiting. Costs are the model's link costs (what ships plan with).

| Strategy | Gap ablation: share / mean gain (d) | Sweep p95 | Sweep stated |
|---|---|---|---|
| SupplyPulse (capped UE) | 0 / – | 0 / – | 0 / – |
| Capped SO = uncapped SO | 1.000 / 2.98 | 0.730 / 0.68 | 0.621 / 0.60 |
| Free-capacity split | 0.935 / 7.47 | 0.537 / 6.47 | 0.677 / 6.72 |

SO is faster only because it asks bypass ships to take a route that costs them more than waiting would: it is not
stable without coordination (a carrier would deviate). UE has no such ships, as expected.

**Where the old → new canal change comes from** (travel days; A = before 9 Dec: great-circle distance to the bypass
marker, no wait option; B = sourced extra-time bypass, no wait option; C = now). Computed with
`gap_ablation.canal_decomposition` (stored in the promoted files for all canals together; per canal recomputed from
the promoted rows):

| | SupplyPulse A → B → C | Bypass redefinition (B − A) | Waiting (C − B) | Capped SO: redefinition / waiting |
|---|---|---|---|---|
| Gap ablation, all canals (536 events) | 10.212 → 9.131 → 7.497 | −1.081 | −1.634 | −1.081 / −2.595 |
| Gap ablation, Suez (505) | 10.331 → 8.786 → 7.509 | −1.545 | −1.277 | −1.545 / −2.297 |
| Gap ablation, Malacca (8) | 2.813 → 1.813 → 1.813 | −1.000 | 0.000 | −1.000 / −0.002 |
| Gap ablation, Panama (23) | 10.173 → 19.249 → 9.202 | +9.076 | −10.047 | +9.076 / −10.047 |
| Sweep, all canals (36) | 7.772 → 9.949 → 4.005 | +2.177 | −5.945 | +2.177 / −6.160 |
| Sweep, Suez (12) | 10.331 → 8.786 → 4.355 | −1.545 | −4.431 | −1.545 / −4.694 |
| Sweep, Malacca (12) | 2.813 → 1.813 → 1.781 | −1.000 | −0.032 | −1.000 / −0.098 |
| Sweep, Panama (12) | 10.173 → 19.249 → 5.878 | +9.076 | −13.371 | +9.076 / −13.687 |

In words: for Suez the sourced Cape distance (3,804.71 nm extra) is 1.5 d shorter than the old great-circle marker
distance, and waiting saves a further 1.3 d (gap ablation) to 4.4 d (sweep). For Malacca the only change is the
skipped 1-day transit (Lombok keeps its great-circle distance) and almost no one waits. For Panama the sourced Cape
Horn detour (7,873 nm extra) is 9.1 d LONGER than the old marker distance, so without waiting the result would be
worse; waiting takes it back below the old value. The sweep weights the three canals equally, so Panama's +9.1 d
makes the redefinition positive there; the gap ablation is 94% Suez events, so it is negative.

### PortWatch history check (8 Dec 2026, for the case studies; nothing built)

One test download (`Daily_Ports_Data`, `Daily_Chokepoints_Data`, IMF PortWatch ArcGIS services) for 20 Mar - 5 Apr
2021: all 17 days present for Rotterdam, Singapore, Shanghai (port calls) and the Suez Canal (transits, `n_total`).
Earliest date in both services, and for each of these four ids: **1 Jan 2019**. Suez transits drop from 54 (20 Mar)
to 2 (25 Mar) and recover to 88 (3 Apr), which matches the Ever Given blockage. During the check the service was
being refreshed (row count and last date changed between two runs; Singapore was missing in the first run and
present in the second), so a case study must save the downloaded rows with a checksum.

### Case studies: protocol (fixed 9 Dec 2026, BEFORE any event-window data is downloaded or analysed)

Purpose: check the model against what IMF PortWatch observed during five real disruptions. **Caveat:** real
behaviour is not optimal (ships queue, lines cancel sailings, contracts fix routes, demand drops). Agreement means
the model is *plausible*; disagreement is not automatically a model error. Every event is reported, including poor
agreement. No LLM, seed 42, a clean commit; results are promoted only if `git_dirty` is false.

**Already seen before this protocol (stated honestly):** on 8 Dec 2026 the PortWatch history check showed Suez daily
transits around the Ever Given (54 on 20 Mar 2021, 2 on 25 Mar, 88 on 3 Apr). So the post-reopening surge (88/day)
was seen before the canal capacity rule below was fixed. Nothing else in any event window has been looked at.

**Wait-or-bypass at canals (added 9 Dec 2026, OPEN_ITEMS B24).** Before this date the model had no "wait at the
canal" option: for a canal closure every strategy sent all ships to the bypass (or the nearest port). This was found
while planning the case studies (9 Dec), BEFORE any case-study analysis, and the option was added with **no parameter
fitted to E1** or to any other event. The severity rule's longest expected duration is 144 h, so for open-ended
closures such as E5 the expected-duration run will likely predict waiting while ships actually diverted. This is a
known limit of the duration rule; it is not tuned away, and the perfect-foresight run is reported next to it.

How the option is defined (fixed now, before any run):
- Wait cost per waiting ship = D/2 + x·D/(2μ): D = expected closure duration (days), x = waiting ships per day,
  μ = C − L = the canal's spare room after reopening (C = capacity, L = usual daily transits), Newell (1982) fluid
  queue, first in first out. Bypass cost = EXTRA time via the bypass relative to transiting the canal. Ships choose
  the lower cost inside the same capacity-constrained Wardrop equilibrium; every strategy gets the same choice set.
- Bypass extra time = extra sailing distance ÷ 388.8 nm/day − the canal transit time the bypass ship skips
  (CANAL_FREE_FLOW_DAYS, 1.0 day, existing ASSUMPTION). A waiting ship has no extra sailing: after the wait it makes
  its normal canal voyage. Extra distances: Suez → Cape of Good Hope 3,804.71 nm (Vaca-Cabrero et al. 2024, Table 4,
  p. 10: Singapore-Algeciras 10,694.69 nm via the Cape − 6,889.98 nm via Suez); Panama → Cape Horn 7,873 nm (New
  York-San Francisco 13,135 nm via Magellan − 5,262 nm via Panama, historical distance table,
  [USF ETC](https://etc.usf.edu/maps/pages/10400/10479/10479z.htm); secondary source); Malacca → Lombok: no sourced
  figure, the current great-circle distance from the strait to the Lombok marker is kept (ASSUMPTION). Port
  alternatives of a canal (Durban and Cape Town for Suez) keep their great-circle distance (a different endpoint;
  limitation).
- ASSUMPTION (a): the wait cost is averaged over arrivals (D/2 + x·D/(2μ)); early arrivals wait longer than late
  ones. ASSUMPTION (b): waiting ships are served only after reopening, not by the canal's remaining capacity during
  a partial closure. ASSUMPTION (c): waiting ships emit 0 extra CO2 (fuel burnt at anchor is ignored).

**Events and windows (inclusive; confirmed by Tanisha 9 Dec 2026).** Priority E1, E2, E5; E3 and E4 if time allows.

| Event | Window | Disrupted node (PortWatch id) | Sources |
|---|---|---|---|
| E1 Ever Given, Suez (full closure) | 23-29 Mar 2021 (7 days); actual closure about 151 h (grounding, morning of 23 Mar, to refloat, 15:05 local on 29 Mar) | Suez Canal (chokepoint1) | [Seatrade](https://www.seatrade-maritime.com/containers/ever-given-blocking-suez-canal-re-floated); [Al Jazeera](https://www.aljazeera.com/news/2021/3/29/traffic-in-suez-canal-resumes-after-stranded-ship-refloated) |
| E2 Yantian COVID shutdown (partial) | 21 May - 23 Jun 2021 (34 days; full operations resumed 00:00 on 24 Jun) | Yantian (port1414), not the whole Port of Shenzhen | [Seatrade](https://www.seatrade-maritime.com/ports-logistics/yantian-port-to-resume-full-operations-on-24-june); [S&P Global](https://www.spglobal.com/energy/en/news-research/latest-news/shipping/062421-chinas-yantian-port-resumes-full-operations-normalcy-next-on-agenda) |
| E5 Red Sea / Houthi (partial; Suez to Cape) | 15 Dec 2023 - 13 Mar 2024 (90 days; the disruption has no end date, so a fixed window) | Suez Canal (chokepoint1); Bab el-Mandeb (chokepoint4) reported for information | [Marine Log](https://www.marinelog.com/news/maersk-red-sea-transits-paused/); [Maritime Executive](https://www.maritime-executive.com/article/maersk-and-hapag-pause-red-sea-runs-as-industry-calls-for-immediate-action) |
| E3 Shanghai lockdown (partial; demand also fell) | 1 Apr - 31 May 2022 (61 days; lifted 1 Jun) | Shanghai (port1188) | [PBS](https://www.pbs.org/newshour/world/shanghai-begins-a-return-to-normalcy-as-2-month-covid-lockdown-eases); [Global News](https://globalnews.ca/news/8879660/shanghai-covid-lockdown-lifted-june-1/amp) |
| E4 Panama drought (SECONDARY, descriptive) | 3 Nov - 14 Dec 2023 (42 days; deepest slot cuts, Advisory A-48-2023; ends before E5 because Suez, a Panama bypass, is itself disrupted after 15 Dec) | Panama Canal (chokepoint2) | [ACP A-54-2023](https://pancanal.com/en/panama-canal-to-increase-daily-transits-to-24-starting-in-january/); [Seatrade](https://www.seatrade-maritime.com/containers/panama-canal-making-drastic-cuts-to-booking-slots-as-drought-worsens) |

E4: the real bypass is mixed (Suez, Cape of Good Hope, US land bridge, cancelled sailings) and the model's only
Panama alternative is the Cape Horn route, which has no PortWatch chokepoint; a single predicted ÷ observed ratio is
therefore limited, and E4 is reported descriptively.

**Baselines.** (1) The 28 days before the window, same nodes. (2) Sensitivity: the same calendar window one year
earlier. **Primary baseline rule (fixed now):** the 28-day baseline unless flagged; if flagged, the one-year-earlier
window if that is not flagged; if both are flagged, both are reported with no primary.

| Event | 28-day baseline | One year earlier | 12-month capacity period | Primary |
|---|---|---|---|---|
| E1 | 23 Feb - 22 Mar 2021 | 23-29 Mar 2020: COVID onset (flag) | 23 Mar 2020 - 22 Mar 2021: COVID (flag) | 28-day |
| E2 | 23 Apr - 20 May 2021 | 21 May - 23 Jun 2020: COVID (flag) | 21 May 2020 - 20 May 2021: COVID, Ever Given knock-on (flag) | 28-day |
| E5 | 17 Nov - 14 Dec 2023: Houthi attacks from 19 Nov, Panama cuts (flag) | 15 Dec 2022 - 14 Mar 2023 | 15 Dec 2022 - 14 Dec 2023: Panama drought from Jul 2023 (flag) | one year earlier |
| E3 | 4-31 Mar 2022: Shenzhen lockdown 14-20 Mar (a candidate port), Pudong phase from 28 Mar (flag) | 1 Apr - 31 May 2021: Yantian from 21 May (a candidate port) (flag) | 1 Apr 2021 - 31 Mar 2022: Yantian 2021 (flag) | both, no primary |
| E4 | 6 Oct - 2 Nov 2023: already restricted (flag) | 3 Nov - 14 Dec 2022 | 3 Nov 2022 - 2 Nov 2023: restrictions from Jul 2023 (flag) | one year earlier |

In E5, part of the extra Cape traffic in early 2024 is ships avoiding Panama (flag). The 12-month capacity period
ends the day before the window and never overlaps it.

**Capacity and utilisation:** the current method, computed from the 12 months before each event: C = p95 of daily
calls (ports) or transits (canals, `n_total`), utilisation = 12-month mean ÷ p95, zero-count days left out as missing
data. Set in memory for the nodes involved only (`ports.json` is not changed). Note: p95 is the observed busy level,
not a physical capacity.

**Canal capacity sensitivity (fixed now): the canal's stated capacity.** μ = C − L is reported for each canal under
both, in the sweep and in each case study.
- Suez: 97 ships/day, the Suez Canal Authority's 2015 New Suez Canal target ("97 ships per day by 2023", up from 49),
  reported in [Time](https://time.com/3979867/egypt-new-suez) and
  [gCaptain](https://gcaptain.com/drewry-new-suez-canal-targets-ambitious/). The SCA's own page was not found, so
  this is a secondary source; it is a target, not a measured physical limit (a single day of 107 transits has been
  reported, [The National](https://www.thenationalnews.com/mena/2021/09/29/suez-canal-records-highest-daily-transit-rate-in-its-history)).
- Panama: 36 transits/day, normal operation as stated by the ACP deputy administrator (Reuters, via
  [Seatrade](https://www.seatrade-maritime.com/maritime-transportation/panama-canal-increases-capacity-to-34-daily-slots));
  secondary source, no ACP advisory found that states 36 as design capacity.
- Malacca: no canal-authority figure exists (it is an open strait). Best sourced figure: 122,640 vessels/year
  (= 336/day), Maritime Institute of Malaysia, conference presentation
  ([slides](https://www.studylib.net/doc/5579522/analysis-of-carrying-capacity-and-critical-governance-str...);
  [RSIS](https://rsis.edu.sg/rsis-publication/rsis/1277-the-straits-of-malacca-and-sin/)); not peer reviewed.

**Closure share (every partial event, port or canal), measured:** share = 1 − (window mean ÷ baseline mean) at the
disrupted node, clipped to [0, 1] (a window mean above the baseline gives 0). E1 is a full closure: the model uses
1.0 and the measured share is reported as a check. Predicted diverted ships per day = baseline mean × share (= the
calls or transits per day missing at the disrupted node).

**Closure duration (fixed now):** main = the EXPECTED duration known at decision time, the severity rule's critical
duration (144 h) for all five events. Sensitivity "perfect foresight" = the actual duration: E1 151 h, E2 34 days,
E3 61 days, E4 42 days, E5 90 days.

**Pre-registered runs.** Canal events (E1, E4, E5): (1) main: 144 h, p95; (2) perfect foresight, p95; (3) 144 h,
stated capacity; (4) perfect foresight + stated capacity. Port events (E2, E3): (1) and (2). All are reported; no
run is chosen after seeing results.

**Strategies compared:** SupplyPulse (capped UE), capped SO, uncapped SO, uncapped UE, free-capacity split, nearest
port (labelled "nearest/wait" in canal tables: with the wait option it picks waiting, distance 0).

**Port events (E2, E3), metrics fixed now:**
- Observed extra calls per candidate port per day = window mean − baseline mean. Predicted extra calls per candidate
  port per day = the strategy's ships per day at that port (placed now + those served later). Both in ships/day.
- n = candidate ports (E2: 10, E3: 7). Spearman rank correlation (average ranks for ties) only if n ≥ 5; otherwise
  the direction of change per port and the share going to the top port. Top-k overlap with k = min(3, n − 1).
- E2 limitations: PortWatch lists Yantian (port1414) separately, so the disrupted node is Yantian; but the model's
  "Port of Shenzhen" is Shekou + Yantian + Chiwan, so diversion from Yantian to Shekou or Chiwan is invisible to the
  model; and Hong Kong (port474, a real receiving port in 2021) is not in the 44-port list. Observed changes at
  Shekou + Chiwan, Hong Kong and Dachan Bay (port2029) are reported for information only.
- E3: demand also fell, so the measured share mixes lost cargo and diverted ships; the model treats all of it as
  diverted, which overstates the predicted extra calls.

**Canal events (E1, E4, E5), metrics fixed now:**
- Observed backlog (E1 only, the event with a reopening) = Σ over the closure days of (baseline mean − actual daily
  transits), in SHIPS. Check: the days the post-reopening surge (actual − baseline) takes to clear it. Compared with
  the model's predicted waiting ships (ships). For E4 and E5 the same sum is reported as "missing transits", not a
  queue.
- Diverted ships: predicted vs observed extra bypass transits in SHIPS PER DAY (Cape of Good Hope, chokepoint7). The
  observed Cape window is shifted by the sailing time from Suez to the Cape marker (great-circle 4,016 nm ÷ 388.8
  nm/day = 10 days, ASSUMPTION); the unshifted window is a sensitivity. For E4, Suez (chokepoint1) is shown descriptively.
- Predicted ÷ observed for each. For E1, the model's split between waiting and diverting is part of the test.
- E1 report: the observed post-reopening surge (transits/day) next to the model's canal capacity (p95, and the stated
  capacity), reported as it is, not adjusted.

**Data:** raw daily rows for the windows, baselines and capacity periods (only the ids used) saved under
`data/portwatch/history/` with a SHA-256 manifest; the code verifies the checksums before every run. Source: IMF
PortWatch (portwatch.imf.org), Daily_Ports_Data and Daily_Chokepoints_Data. No held-out GDELT data is read.

**Protocol addendum: implementation details (fixed 9 Dec 2026, after the canal-wait change and BEFORE any
event-window data is downloaded).** These were not fixed above; they are fixed now so none is chosen on results.
- Dates: windows, baselines and capacity periods are inclusive. 28-day baseline = the 28 days ending the day before
  the window. One year earlier = the window's start date one year earlier, same number of days (E5: 15 Dec 2022 -
  14 Mar 2023, 90 days). Capacity period = the window's start date one year earlier to the day before the window.
- Means: window and baseline means include zero-count days (a closure day can really be 0); a date with no row is
  missing, left out and counted. Capacity and utilisation leave zero days out, as fixed above (the current method,
  `agents/port_capacity.py`: p95 rounded to 0.01, utilisation = mean ÷ p95 rounded to 0.001).
- Nodes involved = the disrupted node and its candidate alternatives (the same list the model uses); their capacity
  and utilisation come from the 12-month capacity period. Open-ocean bypass routes stay uncongested (no capacity).
- Model demand: diverted ships per day = primary baseline mean × closure share (E3, no primary: the 28-day baseline
  for the model run, the one-year-earlier result reported next to it); ships over the event = that × D days, rounded
  to whole ships, D = the run's duration. Severity: critical (the 144 h rule); carbon year = the event's year.
- Predicted waiting ships (canal events) = the strategy's flow to "Wait at <canal>" × D (ships). Predicted diverted
  ships per day = the strategy's flow to the open-ocean bypass (Cape of Good Hope for Suez); flows to bypass PORTS
  (Durban, Cape Town) are reported separately and not counted as Cape transits.
- Cape of Good Hope observed: window shifted +10 days (E1: 2-8 Apr 2021); its baseline is the event's own baseline
  period, NOT shifted (pre-event traffic). Sensitivity: the unshifted window.
- E1 backlog: closure days = the E1 window (23-29 Mar 2021). Clearance: from 30 Mar 2021, the days until the
  cumulative surge (actual − baseline mean) reaches the backlog; Suez and the Cape are downloaded to 32 days after
  the window end for this (to 30 Apr 2021); if not cleared by then, reported as "not cleared within 32 days".
- Surge vs capacity (E1): the highest daily transits after reopening and the number of days above C (p95 and
  stated).
- Predicted ÷ observed is reported only between quantities with the same unit (ships with ships, ships/day with
  ships/day; the code refuses anything else), and only when the observed value is above 0.

### Case study E1: Ever Given, Suez, 23-29 Mar 2021 (9 Dec 2026)

File: `experiments/results/case_study_E1.json` (commit ca6733a, git_dirty false, seed 42, no LLM; PortWatch history
checked against its manifest). Protocol and addendum above; nothing was changed after the run.

**Observed (IMF PortWatch, Suez chokepoint1, Cape of Good Hope chokepoint7):**
- Suez daily transits: 23 Mar 38, 24 Mar 14, 25 Mar 2, 26-28 Mar 9 / 9 / 10, 29 Mar 33; window mean 16.43/day.
- Baselines: 28-day (23 Feb - 22 Mar 2021, primary) 57.18/day; one year earlier (23-29 Mar 2020, flagged COVID)
  54.29/day. Measured closure share 0.713 (28-day) and 0.697 (one year earlier). The model uses 1.0 (full closure);
  PortWatch still counts 2-38 transits a day in the window (the grounding day, the reopening day, and ships counted
  on closure days).
- Backlog (missing transits over the 7 window days) = **285.2 ships**. Not cleared within 32 days (to 30 Apr): the
  cumulative surge (actual − 57.18) reached 210.7 ships (74%) on 11 Apr, then traffic fell below the baseline
  (cumulative 109.3 on 30 Apr). The highest day after reopening was 88 transits (3 Apr).
- Cape of Good Hope: baseline 48.50/day (23 Feb - 22 Mar); shifted window (2-8 Apr) 54.71/day, so **6.21 extra
  transits/day**; unshifted window (sensitivity) 1.64 extra/day.
- Capacity period 23 Mar 2020 - 22 Mar 2021 (flagged COVID): Suez C = p95 65.0/day, L = 52.65/day, μ = 12.35;
  Durban C 11.0, utilisation 0.586; Cape Town C 5.0, utilisation 0.552. Stated capacity: C 97, μ 44.35.
- Surge vs model capacity (reported as is, not adjusted): 11 of the 32 days after reopening were above p95 (65);
  none was above the stated capacity (97).

**Model** (diverted ships = 57.18/day × D: 343 ships for 144 h, 360 for 151 h). Waiting ships are compared with the
backlog (ships), Cape ships/day with the observed extra Cape transits/day (shifted; unshifted in brackets).

| Run | Strategy | Waiting ships | ÷ backlog 285.2 | Cape ships/day | ÷ observed 6.21 (1.64) | Travel (d) |
|---|---|---|---|---|---|---|
| Main (144 h, p95, μ 12.35) | SupplyPulse (capped UE) | 142.9 | 0.50 | 33.35 | 5.37 (20.3) | 8.786 |
| | Capped SO = uncapped SO | 71.5 | 0.25 | 45.26 | 7.28 (27.6) | 8.183 |
| | Uncapped UE | 142.9 | 0.50 | 33.35 | 5.37 (20.3) | 8.786 |
| | Free-capacity split | 15.5 | 0.05 | 53.17 | 8.56 (32.4) | 8.602 |
| | Nearest/wait | 343.0 | 1.20 | 0 | 0 | 16.887 |
| Perfect foresight (151 h, p95) | SupplyPulse (capped UE) | 139.3 | 0.49 | 35.08 | 5.64 (21.4) | 8.786 |
| | Capped SO = uncapped SO | 69.7 | 0.24 | 46.15 | 7.43 (28.1) | 8.240 |
| | Free-capacity split | 16.2 | 0.06 | 53.22 | 8.56 (32.4) | 8.610 |
| | Nearest/wait | 360.0 | 1.26 | 0 | 0 | 17.721 |
| Stated capacity (144 h, μ 44.35) | SupplyPulse (capped UE) | 343.0 | 1.20 | 0 | 0 | 6.867 |
| | Capped SO = uncapped SO | 256.6 | 0.90 | 14.40 | 2.32 (8.8) | 6.622 |
| | Free-capacity split | 49.7 | 0.17 | 47.62 | 7.66 (29.0) | 8.072 |
| | Nearest/wait | 343.0 | 1.20 | 0 | 0 | 6.867 |
| Perfect foresight + stated | SupplyPulse (capped UE) | 360.0 | 1.26 | 0 | 0 | 7.204 |
| | Capped SO = uncapped SO | 250.1 | 0.88 | 17.46 | 2.81 (10.6) | 6.827 |
| | Free-capacity split | 52.2 | 0.18 | 47.66 | 7.67 (29.0) | 8.097 |
| | Nearest/wait | 360.0 | 1.26 | 0 | 0 | 7.204 |

Uncapped UE equals SupplyPulse in every run (no port is near its cap). Small flows to Durban and Cape Town (free-
capacity split only, about 1.4 ships/day) are not counted as Cape transits (addendum).

**In words.** Observed: about 285 transits were missing and about 6 extra ships a day passed the Cape, so most
ships waited (roughly 285 waiting against about 43 diverting over the 7 days, if the Cape excess is all Suez traffic).
SupplyPulse at the main setting (p95 capacity) predicts the right *kind* of answer, a mix of waiting and diverting,
but splits it the wrong way: half the observed waiting and 5 times the observed Cape diversion. The reason is μ: with
p95 = 65 the canal has only 12.35 ships/day of spare room after reopening, so the model expects a long queue and
sends many ships round the Cape. With the stated capacity (97, μ 44.35) SupplyPulse predicts that every ship waits
(1.20 × the backlog, no diversion), and SO is closest (0.90 × backlog, 2.3 × the Cape excess). Real traffic peaked at
88/day, between the two capacities. Perfect foresight (151 h instead of 144 h) changes little. These are the
pre-registered runs, reported as they came out; agreement is plausibility, not proof (caveat above).

**E1, descriptive, added after seeing the results (not pre-registered; Tanisha, 9 Dec 2026).** No capacity or
parameter was changed; the pre-registered ratios above stay as they are.

*Share waiting* = waiting ships ÷ (waiting ships + Cape bypass ships). Observed: backlog ÷ (backlog + extra Cape
transits over the shifted window) = 285.2 ÷ (285.2 + 6.21 × 7 = 43.5) = **0.868**. Model: waiting ships ÷ (waiting +
Cape ships per day × D). Ships sent to Durban or Cape Town (free-capacity split only, 7.6-8.9 ships) are left out of
both parts. Note: the "÷ backlog" column in the table above is NOT the share waiting; it compares ship counts.

| Strategy | Main (144 h, p95) | Perfect foresight (151 h, p95) | Stated capacity (144 h) | Perfect foresight + stated |
|---|---|---|---|---|
| Observed | 0.868 | 0.868 | 0.868 | 0.868 |
| SupplyPulse (capped UE) = uncapped UE | 0.417 (−45.1 pp) | 0.387 (−48.1 pp) | 1.000 (+13.2 pp) | 1.000 (+13.2 pp) |
| Capped SO = uncapped SO | 0.208 (−65.9 pp) | 0.193 (−67.4 pp) | 0.748 (−12.0 pp) | 0.695 (−17.3 pp) |
| Free-capacity split | 0.046 (−82.1 pp) | 0.046 (−82.1 pp) | 0.148 (−72.0 pp) | 0.148 (−72.0 pp) |
| Nearest/wait | 1.000 (+13.2 pp) | 1.000 (+13.2 pp) | 1.000 (+13.2 pp) | 1.000 (+13.2 pp) |

(pp = percentage points from the observed 0.868.) UE closer than capped SO in 3 of 4 runs (main 45.1 vs 65.9 pp,
perfect foresight 48.1 vs 67.4 pp, perfect foresight + stated 13.2 vs 17.3 pp); in the stated-capacity run (144 h)
capped SO is closer (12.0 vs 13.2 pp).

*Backlog vs the queue reported at the time.* PortWatch gives about 285 missing transits over 23-29 Mar. When the
ship was refloated on 29 Mar, the Suez Canal Authority (SCA) chairman, Osama Rabie, said 422 vessels were waiting
(Reuters, via [TimesLive, 29 Mar 2021](https://www.timeslive.co.za/news/africa/2021-03-29-traffic-in-suez-canal-resumes-after-stranded-ship-refloated/);
earlier reports gave at least 369, [Khaleej Times](https://www.khaleejtimes.com/world/mena/as-it-happened-ever-given-ship-blocking-suez-canal-has-been-freed)).
The two count different things (transits missing from PortWatch's daily counts vs ships in the queue at one moment),
and PortWatch still counts transits during the blockage (below), so its backlog is smaller. The pre-registered
ratios keep the PortWatch figure. With the SCA's 422-ship queue instead of PortWatch's 285, the observed waiting
share would be about 0.907 (422 ÷ (422 + 43.5)); the pre-registered figures stay.

*Clearance.* The cumulative measure (actual − baseline, from 30 Mar) is confounded: after the surge, traffic fell
below the pre-event baseline (ships that had diverted round the Cape, cancelled sailings), so the cumulative surge
stops growing before it reaches the backlog. External reference only: the SCA said on Saturday 3 Apr 2021 that all
422 queued ships had passed ([Al Jazeera, 3 Apr 2021](https://www.aljazeera.com/news/2021/4/3/suez-canal-shipping-backlog-to-end-on-saturday)),
5 days after reopening; 3 Apr is also PortWatch's busiest day after reopening (88 transits).

*Closure share 0.713.* During a full blockage PortWatch still counts 2-38 transits a day (the grounding and reopening
days, and ships counted on closure days); the main run uses 1.0, as the protocol fixed.

*Summary.* Observed canal throughput after reopening (peak 88/day) lay between the p95 capacity (65) and the stated
capacity (97); the predicted waiting share is bracketed by these two capacity measures (SupplyPulse: 0.417 at p95,
1.000 at the stated capacity, observed 0.868; perfect foresight 0.387 and 1.000).

### Case study E2: Yantian COVID shutdown, 21 May - 23 Jun 2021 (9 Dec 2026)

File: `experiments/results/case_study_E2.json` (commit 633c011, git_dirty false, seed 42, no LLM; PortWatch history
checked against its manifest). Protocol and addendum above; nothing was changed after the run.

**Observed (IMF PortWatch, daily port calls):**
- Yantian (port1414): window mean 2.15 calls/day. Baselines: 28-day (23 Apr - 20 May 2021, primary) 9.64/day; one
  year earlier (21 May - 23 Jun 2020, flagged COVID) 11.21/day. Measured closure share **0.777** (28-day; 0.808 one
  year earlier). Yantian lost 7.50 calls/day.
- Capacity period 21 May 2020 - 20 May 2021 (flagged): the 10 candidates' C and utilisation are in the file
  (e.g. Guangzhou C 49.0, utilisation 0.769; Singapore 137.0, 0.863; Laem Chabang 1 zero day).

| Candidate port | Window mean | Extra calls/day vs 28-day (primary) | vs one year earlier (flagged) |
|---|---|---|---|
| Ningbo-Zhoushan | 74.65 | +5.11 | +29.32 |
| Osaka-Kobe | 56.29 | +3.90 | +3.41 |
| Ho Chi Minh | 42.79 | +1.79 | +4.97 |
| Tanjung Pelepas | 12.26 | +0.80 | +1.82 |
| Shanghai | 113.76 | +0.73 | −7.44 |
| Laem Chabang | 6.68 | −0.36 | +1.32 |
| Busan | 56.24 | −1.23 | +0.09 |
| Singapore | 114.71 | −3.76 | −0.94 |
| Guangzhou | 34.91 | −5.02 | −4.29 |
| Port Klang | 18.50 | −8.57 | −7.24 |
| Sum of the 10 | | −6.60 | +21.03 |

For information only (not model candidates, protocol): Shekou −0.87 and Chiwan −0.06 (together −0.93), Hong Kong
−1.75, Dachan Bay −0.28 calls/day vs the 28-day baseline.

**Model** (diverted ships = 9.64 × 0.777 = 7.50/day; 45 ships for 144 h, 255 for 816 h). The two runs give the same
flows per day (no candidate is near its cap), so one table covers both. n = 10 candidates: Spearman (average ranks)
and top-3 overlap.

| Strategy | Predicted extra calls/day | Spearman vs 28-day / one year earlier | Top-3 overlap | Direction agrees (of 10) | Travel (d) |
|---|---|---|---|---|---|
| SupplyPulse (capped UE) = uncapped UE = capped SO = uncapped SO = nearest | Guangzhou 7.50, others 0 | −0.406 / −0.290 | 0.00 / 0.00 | 4 / 3 | 1.253 |
| Free-capacity split | Ningbo 1.41, Shanghai 1.24, Singapore 0.83, Osaka-Kobe 0.78, Klang 0.78, Busan 0.64, Ho Chi Minh 0.57, Guangzhou 0.50, Laem Chabang 0.45, Tanjung Pelepas 0.30 | +0.236 / −0.055 | 0.33 / 0.33 | 5 / 6 | 3.441 |

Observed top 3 (both baselines): Ningbo-Zhoushan, Osaka-Kobe, Ho Chi Minh. Every equilibrium strategy sends all
7.50 ships/day to Guangzhou, the nearest candidate (1.253 d), because Guangzhou has 11.3 ships/day of room below its
p95 (C 49.0 × (1 − 0.769)); so UE, SO and nearest coincide. Guangzhou's calls actually fell (−5.02/day).

**In words.** E2 is a poor match, reported as it came out. The model predicts that Yantian's ships go to the nearest
port with room (Guangzhou); observed calls rose most at Ningbo-Zhoushan, Osaka-Kobe and Ho Chi Minh, and fell at
Guangzhou. Against the 28-day baseline the 10 candidates together LOST 6.6 calls/day while Yantian lost 7.5, so the
missing Yantian calls do not show up as extra calls at the candidates: ships waited, skipped the call or went to
ports outside the list. The spread-out free-capacity split ranks better (Spearman +0.236) but still weakly. Limits
fixed in the protocol: the model's "Port of Shenzhen" is Shekou + Yantian + Chiwan, so a move from Yantian to
Shekou or Chiwan is invisible (observed: both fell), and Hong Kong is not a candidate (observed: fell).

**E2, descriptive, added after seeing the results (not pre-registered).**
- Guangzhou had its own COVID outbreak in the same window: China's first Delta outbreak began on 21 May 2021 in
  Guangzhou ([PMC9046578](https://pmc.ncbi.nlm.nih.gov/articles/PMC9046578)), with cases in Nansha district, where
  Guangzhou's main container port is, from 4 June ([CNBC, 7 Jun 2021](https://www.cnbc.com/2021/06/07/china-guangzhou-delta-covid-variant.html)).
  The model's choice of Guangzhou was made without knowing this.
- Nearby ports outside the candidate list (protocol: for information only). Event mean − baseline mean, calls/day,
  computed from the committed history with `case_studies.window_mean` (no missing days):

  | Port (PortWatch id) | Window mean | vs 28-day | vs one year earlier |
  |---|---|---|---|
  | Shekou + Chiwan (port1189 + port242) | 10.00 | −0.93 | −1.12 |
  | Hong Kong (port474) | 45.35 | −1.75 | −2.06 |
  | Dachan Bay (port2029) | 1.32 | −0.28 | +0.47 |
  | All three | 56.68 | −2.97 | −2.71 |
  | Yantian (port1414), for comparison | 2.15 | −7.50 | −9.06 |

  Yantian's missing calls do not appear at these nearby ports either: together they also lost calls (about 3/day).

**E2 limitations (stated plainly).**
- (a) A port closure has no wait or skip option in the model (only canals have a wait option, since 9 Dec), so the
  model can only redistribute ships. Observed total calls at all 10 candidates fell (−6.6/day vs the 28-day
  baseline), which fits blank sailings (skipped calls) rather than diversion.
- (b) The model assumes a single disruption, but Guangzhou, the port it chose, had its own outbreak in the same
  window (above).
- (c) Shekou and Chiwan are inside the model's "Port of Shenzhen" node and Hong Kong is not in the port list, so the
  nearest real alternatives cannot be chosen.
- (d) With all flow on one port, Spearman is dominated by ties (nine ports at 0) and the other two top-3 places are
  filled by 0-ship ports picked by name (Port Klang, Busan; the code's tie rule, fixed before the run). E2 therefore
  does not discriminate between strategies.

**Future work (from E2):** a wait/skip option for port closures, and terminal-level nodes for multi-terminal ports
(e.g. Yantian, Shekou and Chiwan as separate nodes instead of one "Port of Shenzhen").

### Case study E5: Red Sea / Houthi, Suez to Cape, 15 Dec 2023 - 13 Mar 2024 (9 Dec 2026)

File: `experiments/results/case_study_E5.json` (commit 4fbdef7, git_dirty false, seed 42, no LLM; PortWatch history
checked against its manifest). Protocol and addendum above; nothing was changed after the run.

**Observed (IMF PortWatch):**
- Suez (chokepoint1): window mean 48.74 transits/day. Baselines: one year earlier (15 Dec 2022 - 14 Mar 2023,
  primary) 70.87/day; 28-day (17 Nov - 14 Dec 2023, flagged: Houthi attacks from 19 Nov, Panama cuts) 75.71/day.
  Measured closure share **0.312** (primary; 0.356 vs the 28-day baseline). Missing transits over the 90 days =
  **1,991 ships** (reported as missing transits, not a queue: the disruption has no reopening).
- Cape of Good Hope (chokepoint7): baseline (15 Dec 2022 - 14 Mar 2023, not shifted) 41.49/day; shifted window
  (25 Dec 2023 - 23 Mar 2024) 79.32/day, so **37.83 extra transits/day** (unshifted window: 34.79).
- Bab el-Mandeb (chokepoint4, for information): window 40.19/day vs 71.50 one year earlier and 77.11 in the 28 days
  before.
- Capacity period 15 Dec 2022 - 14 Dec 2023 (flagged: Panama drought from Jul 2023): Suez C = p95 89.0/day,
  L = 73.78/day, μ = 15.22; stated capacity C 97, μ 23.22. Durban C 11.0, utilisation 0.643; Cape Town C 6.0, 0.448
  (40 zero days).

**Model** (diverted ships = 70.87 × 0.312 = 22.12/day; 133 ships for 144 h, 1,991 for the 90-day perfect
foresight). Cape ships/day are compared with the observed extra Cape transits/day: 37.83 shifted (34.79 unshifted).

| Run | Strategy | Waiting ships | Cape ships/day | ÷ observed 37.83 (34.79) | Travel (d) |
|---|---|---|---|---|---|
| Main (144 h, p95, μ 15.22) | SupplyPulse (capped UE) = uncapped UE | 133.0 | 0 | 0 (0) | 7.370 |
| | Capped SO = uncapped SO | 88.1 | 7.49 | 0.20 (0.22) | 6.871 |
| | Free-capacity split | 7.3 | 20.37 | 0.54 (0.59) | 8.535 |
| | Nearest/wait | 133.0 | 0 | 0 (0) | 7.370 |
| Perfect foresight (90 days, p95) | SupplyPulse (capped UE) = uncapped UE | 0 | 22.12 | 0.58 (0.64) | 8.786 |
| | Capped SO = uncapped SO | 0 | 22.12 | 0.58 (0.64) | 8.786 |
| | Free-capacity split | 109.2 | 20.33 | 0.54 (0.58) | 11.023 |
| | Nearest/wait | 1,991.0 | 0 | 0 (0) | 110.412 |
| Stated capacity (144 h, μ 23.22) | SupplyPulse = UE = capped SO = uncapped SO | 133.0 | 0 | 0 (0) | 5.864 |
| | Free-capacity split | 10.8 | 19.80 | 0.52 (0.57) | 8.386 |
| | Nearest/wait | 133.0 | 0 | 0 (0) | 5.864 |
| Perfect foresight + stated | SupplyPulse = UE = capped SO = uncapped SO | 0 | 22.12 | 0.58 (0.64) | 8.786 |
| | Free-capacity split | 161.9 | 19.76 | 0.52 (0.57) | 12.067 |
| | Nearest/wait | 1,991.0 | 0 | 0 (0) | 87.874 |

Small flows to Durban and Cape Town (free-capacity split only, about 0.6 ships/day) are not counted as Cape transits.

**In words.** In reality the missing Suez traffic diverted round the Cape; nobody waited for a reopening. As stated
in the protocol before the run, the main run (expected duration 144 h, the longest the severity rule gives) predicts
that SupplyPulse's ships all wait: a 6-day wait looks cheaper than the 8.8-day Cape detour. This is the known limit
of the duration rule, reported and not adjusted. With the actual duration known (perfect foresight, 90 days) every
equilibrium strategy sends all 22.12 ships/day round the Cape, which is 0.58 of the observed Cape excess (0.64
unshifted); the capacity measure does not change this.

**E5, descriptive, added after seeing the results (not pre-registered).**
- The observed Cape excess (37.83/day) is larger than the Suez loss the model diverts (22.12/day). Part of it is ships
  avoiding the Panama Canal in the same months (flagged in the protocol). Bab el-Mandeb also lost more traffic
  (about 31 transits/day) than Suez (about 22); the difference is traffic that passes Bab el-Mandeb but not Suez
  (to and from Red Sea ports), which the model does not include. The model's demand comes from the Suez loss only.
- The predicted ÷ observed ratio below 1 in the perfect-foresight run therefore does not mean the model diverts too
  few of the ships it was given: it diverts all of them.
- Under perfect foresight the model sends 100% of its input (22.12 ships/day) to the Cape. The 0.58 ratio reflects
  the observed Cape excess (37.83/day) being larger than the Suez loss given to the model (22.12/day; 1.71 times).
- Observed Cape excess ÷ Bab el-Mandeb loss (descriptive only): Bab el-Mandeb lost 31.31 transits/day against the
  one-year-earlier baseline (71.50 → 40.19), so 37.83 ÷ 31.31 = 1.21 (1.11 with the unshifted Cape window; 1.02
  against the flagged 28-day baseline, loss 36.92/day). Even the larger Bab el-Mandeb loss does not account for all
  of the Cape excess.

### Case studies: verdict definitions (fixed 9 Dec 2026, AFTER E1, E2 and E5 were reported, BEFORE E3 and E4 run)

Written by Tanisha on 9 Dec 2026. E1, E2 and E5 were already known when these were written; E3 and E4 had not been
run. The verdict is for SupplyPulse (capped UE), the system's own plan.

- **"supports"**: the main run matches the observed direction.
  - Port events: Spearman > 0 AND the direction agrees at a majority (more than half) of candidate ports, against the
    primary baseline. E3 has no primary: it is judged against each baseline and both verdicts are reported.
  - Canal events: predicted waiting share within 15 percentage points of the observed one, OR the same wait/divert
    majority (both above 0.5 or both below 0.5).
- **"bracketed"**: the observed value lies between the main run and a pre-registered sensitivity run (perfect
  foresight, stated capacity, or both).
- **"direction only with true duration"**: the main run is wrong, and the perfect-foresight run (p95) passes the
  "supports" test.
- **"not supported"**: none of the above.

Details fixed now (not in the wording above):
- Order: the checks are made in the order listed; the first that holds is the verdict.
- Canal quantity: waiting share = waiting ships ÷ (waiting ships + Cape/bypass ships), as in the E1 descriptive table.
  Observed: E1 0.868 (PortWatch backlog and shifted Cape excess); E5 0 (no reopening, no queue: the missing
  transits did not wait, protocol). E4 has no observed bypass node and no backlog (Cape Horn has no PortWatch
  chokepoint; the protocol makes E4 descriptive), so its observed waiting share is not measured and its verdict is
  **"not assessable"**.
- "Between" is strict: an observed value equal to one run's value is not between (that run matches it, and is
  judged by its own test).
- "Bracketed" needs one scalar, so it applies to canal events only; for port events the verdict is "supports",
  "direction only with true duration" or "not supported".

### Case study E3: Shanghai lockdown, 1 Apr - 31 May 2022 (9 Dec 2026; indicative only)

File: `experiments/results/case_study_E3.json` (commit 33a477a, git_dirty false, seed 42, no LLM). Both baselines
are flagged, so there is no primary; the model runs on the 28-day baseline (addendum) and is compared with both.
Indicative only: demand also fell (protocol).

**Observed (IMF PortWatch):** Shanghai (port1188) window mean 82.97 calls/day; 28-day baseline (4-31 Mar 2022,
flagged) 94.21, one year earlier (1 Apr - 31 May 2021, flagged) 116.44. Measured closure share **0.119** (28-day) and
0.287 (one year earlier). Capacity period 1 Apr 2021 - 31 Mar 2022 (flagged).

| Candidate port | Window mean | Extra calls/day vs 28-day | vs one year earlier |
|---|---|---|---|
| Ningbo-Zhoushan | 73.95 | +4.24 | +5.02 |
| Guangzhou | 35.36 | +3.50 | −2.39 |
| Shenzhen | 19.25 | +2.14 | +0.20 |
| Ho Chi Minh | 42.82 | +1.11 | +0.44 |
| Busan | 56.02 | −0.95 | −1.64 |
| Tokyo-Yokohama | 64.33 | −1.81 | −2.97 |
| Osaka-Kobe | 54.18 | −3.46 | −0.93 |
| Sum of the 7 | | +4.76 | −2.28 |

Observed top 3: Guangzhou, Ningbo-Zhoushan, Shenzhen (28-day); Ho Chi Minh, Ningbo-Zhoushan, Shenzhen (one year
earlier).

**Model** (diverted ships = 94.21 × 0.119 = 11.25/day; 67 ships for 144 h, 686 for 61 days; the per-day flows are
the same in both runs). n = 7: Spearman and top-3.

| Strategy | Predicted extra calls/day | Spearman 28-day / one year earlier | Top-3 overlap | Direction agrees (of 7) | Travel (d) |
|---|---|---|---|---|---|
| SupplyPulse (capped UE) = uncapped UE = capped SO = uncapped SO = nearest | Ningbo-Zhoushan 11.17-11.25, others 0 | +0.612 / +0.612 | 0.67 / 0.33 | 4 / 5 | 1.284 |
| Free-capacity split | Ningbo 2.88, Tokyo-Yokohama 1.89, Osaka-Kobe 1.72, Busan 1.29, Guangzhou 1.29, Ho Chi Minh 1.29, Shenzhen 0.80 | −0.143 / +0.179 | 0.33 / 0.33 | 4 / 3 | 2.702 |

**In words.** Every equilibrium strategy sends all of Shanghai's diverted ships to Ningbo-Zhoushan, the nearest
candidate with room: consistent with the largest observed gain (Ningbo-Zhoushan); indicative only, one port takes
all flow. As in E2, all
flow is on one port, so Spearman is dominated by ties (six ports at 0) and the result says mainly that the model's
one port was the observed leader. Indicative only: demand fell during the lockdown, so the measured share mixes lost
cargo and diverted ships, and both baselines are flagged.

### Case study E4: Panama drought, 3 Nov - 14 Dec 2023 (9 Dec 2026; secondary, descriptive)

File: `experiments/results/case_study_E4.json` (commit 33a477a, git_dirty false, seed 42, no LLM).

**Observed (IMF PortWatch):** Panama (chokepoint2) window mean 23.10 transits/day; one year earlier (3 Nov - 14 Dec
2022, primary) 33.83; 28-day (6 Oct - 2 Nov 2023, flagged) 30.04. Measured closure share **0.317** (primary; 0.231
vs 28-day). Missing transits over the 42 days = 451 ships. Suez (for information): 76.31/day in the window vs 72.57
one year earlier and 77.00 in the 28 days before. Capacity period 3 Nov 2022 - 2 Nov 2023 (flagged): C = p95 36.0,
utilisation 0.89, L 32.04, μ 3.96. The stated capacity is also 36, so the stated-capacity runs are identical to the
p95 runs (μ 3.96 in all four).

**Model** (diverted ships = 33.83 × 0.317 = 10.74/day; 64 ships for 144 h, 451 for 42 days). The only bypass in the
model is the Cape Horn route (19.25 extra days), which has no PortWatch chokepoint, so there is no observed bypass to
compare with.

| Run | SupplyPulse = UE = capped SO = uncapped SO | Free-capacity split | Nearest/wait |
|---|---|---|---|
| Main (144 h, p95) | all 64 wait, 11.081 d | 10.48/day Cape Horn, 1.1 wait, 18.970 d | all wait, 11.081 d |
| Perfect foresight (42 days) | all 10.74/day via Cape Horn, 19.249 d | 10.55/day Cape Horn, 7.8 wait, 19.296 d | all 451 wait, 77.944 d |
| Stated capacity (= main, C 36) | as main | as main | as main |
| Perfect foresight + stated (= perfect foresight) | as perfect foresight | as perfect foresight | as perfect foresight |

**In words (descriptive).** With 144 h expected the model has every ship wait for Panama; with the true 42 days it
sends every ship round Cape Horn. In reality ships queued, paid for slots, went via Suez or the Cape of Good Hope,
used the US land bridge or cancelled sailings (protocol), none of which the model's single Cape Horn alternative can
show. Suez traffic was slightly above its one-year-earlier level in the window (+3.7/day), so no large shift to Suez
is visible in these counts. No predicted ÷ observed ratio is reported.

### Case studies: five-event summary (9 Dec 2026)

Verdicts per the definitions above (for SupplyPulse, capped UE). Main = the system's own inputs (expected duration
144 h, canal capacity p95). Perfect foresight and stated capacity are pre-registered sensitivity runs, not the main
result.

| Event | Type | Primary baseline | Closure share (measured; model) | Main run | Perfect foresight | Stated capacity (canals) | Verdict |
|---|---|---|---|---|---|---|---|
| E1 Ever Given | canal, full closure | 28-day | 0.713; 1.0 | waiting share 0.417 (observed 0.868) | 0.387 | 1.000 (with perfect foresight 1.000) | **bracketed** (0.868 lies between the main run, 0.417, and the stated-capacity run, 1.000) |
| E2 Yantian | port, partial | 28-day | 0.777 | all to Guangzhou; Spearman −0.406, direction 4 of 10 | same as main | – | **not supported** |
| E5 Red Sea | canal, partial | one year earlier | 0.312 | all wait (observed: divert, waiting share 0) | all to the Cape (waiting share 0) | all wait (with perfect foresight all to the Cape) | **direction only with true duration** |
| E3 Shanghai (indicative) | port, partial | none (both flagged) | 0.119 (28-day); 0.287 (one year earlier) | all to Ningbo-Zhoushan; Spearman +0.612 / +0.612, direction 4 / 5 of 7 | same as main | – | **supports**, against both baselines: consistent with the largest observed gain (Ningbo-Zhoushan); indicative only, one port takes all flow |
| E4 Panama (descriptive) | canal, partial | one year earlier | 0.317 | all wait | all via Cape Horn | = main (stated 36 = p95 36) | **not assessable** (no observed bypass node or backlog) |

With the actual duration AND the stated canal capacity, the model reproduces both observed behaviours (E1 mostly
wait, E5 divert); with the system's own inputs (144 h cap, p95) it does not. (The combined run is a sensitivity, not
the main result: SupplyPulse's waiting share is 1.000 in E1, observed 0.868, and 0 in E5, observed 0.)

**Case-study limitations.**
- Port closures have no wait or skip option in the model; it can only redistribute ships to other ports.
- E2: total calls at the candidate ports fell (−6.6/day against the 28-day baseline), which is consistent with blank
  sailings (skipped calls) rather than diversion, though some ports did gain (e.g. Ningbo-Zhoushan +5.1/day).
- The expected duration comes from the severity rule (longest 144 h), so open-ended closures (E5, E4) are planned as
  short waits.
- Canal capacity is the p95 of observed transits, not the canal's surge capacity after a reopening (E1 peaked at
  88/day against p95 65).
- Multi-terminal ports are one node (Yantian, Shekou and Chiwan are one "Port of Shenzhen"), and some real
  alternatives (Hong Kong) are not in the port list.

**Future work.** A wait/skip option at closed ports; duration estimation for open-ended closures; a surge-capacity
measure for canals; terminal-level nodes for multi-terminal ports.

### Cost model: Shanghai and Suez before / after (4 Dec 2026)

Cost model of 1 Dec 2026 (BUILD_PLAN 2; `agents/costs.py`, `agents/trade_value.py`) with the **extra-delay baseline of
4 Dec 2026 (option C)**: extra delay = the plan's average travel time of all ships − the normal port time the ships would
have spent at the disrupted port anyway, p_i × (1 + 0.15 u⁴) at that port's own static utilisation u (same BPR rule as at
the receiving ports; open-ocean bypass routes have no port time). Vessel time and trade delay use the extra delay.
Same scenarios as the strategy tables (critical, 144 h, PortWatch demand, closure share 1.0, static utilisation, no LLM).
**Before** = commit f05cff1 (old cost model), recomputed on 4 Dec 2026. Trade volume: IMF PortWatch snapshot
`data/portwatch/daily_trade_2025-11-21_2026-11-20.json.gz` (fetched 4 Dec 2026; all 55 ids present). Value per tonne:
Verschuur, Koks & Hall (2022) dataset, `data/verschuur2022/` (2015 USD).

| | Shanghai | Suez |
|---|---|---|
| Travel time of all ships (plan) | 3.701 d (1.713 sailing + 1.122 port + 0.866 held waiting) | 10.331 d (sailing to the Cape point) |
| Normal port time at the disrupted port | 1.047 d (p_i 1.0, u 0.748) | 1.064 d (canal p_i 1.0, u 0.808) |
| **Extra delay** | **2.65 d** | **9.27 d** |

| Part (USD) | Shanghai before | Shanghai after | Suez before | Suez after |
|---|---|---|---|---|
| Rerouting / fuel | 31.9 M (45 USD/nm × 1.8) | 65.0 M (164.9 USD/nm) | 80.4 M | 163.6 M |
| Operating / vessel time | 88.8 M (25,000/day × 6 d) | 59.7 M (37,997/day × 2.65 d) | 37.0 M | 87.0 M (× 9.27 d) |
| EU ETS carbon | 0 | 0 | 0 | 0 |
| Freight increase | 15.3 M | dropped | 38.6 M | dropped |
| Inventory at risk | 10,904.6 M | dropped | 5,735.3 M | dropped |
| Trade delay | 3,145.6 M (850 M/day × 3.7 d) | **27,743 M × r** | 8,781.4 M | **89,389 M × r** |
| **Total** | **14,186.3 M** | **no single total**; without trade delay **124.7 M** | **14,672.7 M** | **no single total**; without trade delay **250.6 M** |

Cargo on the diverted ships (information, not a cost): Shanghai 1,410,605 t/day × USD 1,235.19/t × 6 d = **USD 10.45 B**;
Suez 1,541,235 t/day × USD 1,043.09/t (flows through the canal) × 6 d = **USD 9.65 B**. Trade delay = cargo value × extra
delay × r.

Trade delay over the r grid (ASSUMPTION grid, not a value for r; r will come from Hummels & Schaur 2013):

| r per day | Shanghai: trade delay | Shanghai: with the other parts | Suez: trade delay | Suez: with the other parts |
|---|---|---|---|---|
| 0.1% | 27.7 M | 152.4 M | 89.4 M | 340.0 M |
| 0.25% | 69.4 M | 194.1 M | 223.5 M | 474.0 M |
| 0.5% | 138.7 M | 263.4 M | 446.9 M | 697.5 M |
| 1% | 277.4 M | 402.1 M | 893.9 M | 1,144.5 M |
| 2% | 554.9 M | 679.6 M | 1,787.8 M | 2,038.4 M |

Vessel-time sensitivity: Shanghai 55.0 M (USD 35,000/day, Wen et al. 2024) and 118.2 M (USD 75,210/day, Sun L. et al.
2024); Suez 80.1 M and 172.2 M. Commodity exposure (each tonne once, assumed weights): Shanghai electronics 39.1%
(USD 4.09 B), textiles 30.4%, machinery 30.4%; Suez oil and chemicals 50% each.

**Limitation (D2), next to the baseline:** the onward leg is not modelled. Cargo landed at an alternate port still has to
reach its destination, and a ship sent round the Cape would have continued from Suez to Europe; destinations are not known,
so the true extra voyage time is unknown (the voyage-level check against Sun et al. 2026 below shows how different the
whole-voyage figure is for Suez). p_i = 1.0 d is itself an ASSUMPTION (C10).

Reading: the old totals were dominated by two unsourced parts (inventory at risk and a severity-based daily trade value).
With sourced inputs and the extra-delay baseline, the parts without the trade delay are USD 125 M (Shanghai) and USD 251 M
(Suez); the trade delay depends on r and ranges from about a fifth of that (r = 0.1%/day) to several times it (2%/day).

### Validation against Sun et al. (2026): voyage level, method A (29 Nov 2026)

`experiments/validation_sun2026.py` → `experiments/results/validation_sun2026.json`. SupplyPulse's router only computes
one diversion leg (Suez Canal → Cape point), not the extra length of an Asia–Europe voyage, so this check builds
**Singapore → Rotterdam via Suez and via the Cape** from waypoints and compares **ratios only** (Cape ÷ Suez), using
SupplyPulse's own distance (Haversine), speed and CO2 model.

**Waypoints.** ports.json coordinates (Singapore, Colombo, Jeddah, Suez Canal northern entry, Port Said, Cape of Good Hope
Route, Rotterdam) plus Wikidata coordinates (property P625; fetched 29 Nov 2026, saved with revision ids in
`data/waypoints/wikidata_waypoints.json`): Bab-el-Mandeb (Q83318) and Strait of Gibraltar (Q36124). **A1** uses only those.
**A2** also adds Cap-Vert (Q216889), Cape Finisterre (Q1136198) and Ushant (Q16685979), because in A1 the great circles cut
across West Africa, Spain and France. A2 was added after seeing A1, so both are reported.

**A2 (sea-path waypoints) is the main result; A1 is reported next to it.**

**Path check against published sea distances** (Vaca-Cabrero et al. 2024, Table 4, p. 10, Singapore–Algeciras and
Algeciras–Rotterdam):

| Leg | Vaca-Cabrero | **A2 (main)** | A1 |
|---|---|---|---|
| Singapore → Gibraltar via Suez | 6,889.98 nm | 6,840 nm (-0.7%) | 6,840 nm (-0.7%) |
| Singapore → Gibraltar via the Cape | 10,694.69 nm | 10,240 nm (-4.3%) | 9,650 nm (-9.8%) |
| Gibraltar → Rotterdam | 1,353.17 nm | 1,250 nm (-7.6%) | 1,048 nm (-22.5%) |

**Ratios, Cape ÷ Suez:**

| Quantity | Published | **A2 (main)** | A1 |
|---|---|---|---|
| Distance, Singapore → Rotterdam | Vaca-Cabrero Singapore–Algeciras 1.552 (Table 4); "nearly 30% more" (Schøyen & Bråthen 2011, in Sun p. 2) | 1.403 (11,354 / 8,090 nm) | 1.356 (10,698 / 7,888 nm) |
| Time, sailing only, one speed (16.20 kn) | Sun round trip 1.249 (114.02 / 91.28 d, Table 10, p. 13; includes port time) | 1.403 | 1.356 |
| Time, sailing only, Sun's speeds (16.20 kn Cape, 15.28 kn Suez) | same | 1.324 | 1.279 |
| CO2, SupplyPulse as is (1,027 kg/nm, no speed term) | Sun GHG 1.530 (42,886 / 28,038 t CO2e, Table 10) | 1.403 | 1.356 |
| CO2 with (v / v_ref)² speed correction | same | 1.578 | 1.524 |

**Time is not like for like:** our time ratio is **sailing time only**, while Sun's round trips **include time in
port**. Port time is about the same on both routes, so it lowers their ratio.

The speed correction is from Psaraftis & Kontovas (2014), Transportation Research Part C 44, footnote 8 (p. 26 of the
peer-reviewed accepted manuscript): for a cubic fuel curve, CO2 over a voyage is proportional to the square of the speed.
The same paper (section 2.2.1, p. 4) warns that the cubic law may not hold for high-speed large container ships.

Reading:
- **Distance (A2).** Singapore → Gibraltar via Suez is within 1% of the published sea distance, via the Cape 4% short,
  Gibraltar → Rotterdam 8% short (A1: 10% and 23% short, because its great circles cross land). On Vaca-Cabrero's own
  leg, Singapore → Gibraltar, our Cape ÷ Suez ratio is 1.50 (A1 1.41) against their 1.55. To Rotterdam it is 1.40
  (A1 1.36), between "nearly 30%" and 1.55; it is lower than on the Gibraltar leg because a Cape ship to Rotterdam
  does not need to reach Gibraltar.
- **Time (A2).** Our sailing-only ratio is 1.32 at Sun's speeds (1.40 at one speed), higher than Sun's round-trip
  1.249, as expected because their figure includes port time.
- **CO2 (A2).** Without a speed term our CO2 ratio equals the distance ratio (1.40) and **misses Sun's +53%**. With the
  (v / v_ref)² correction it is 1.58 (A1 1.52), against Sun's 1.530. Most of the gap is the speed effect (ships went
  faster via the Cape); SupplyPulse's CO2 model has no speed term.
- **Limitations:** great circles; one origin–destination pair; Sun's figures are averages over 542 measured voyages,
  ours are one constructed voyage; the canal transit is not a separate leg (the Suez point is the northern entry).

## Stage 2b (LLM, not started)

`agents/architectures.py`, `experiments/architecture_benchmark.py`, `experiments/llm_vs_code_decision.py`.
Groq budget: a confirmation run used 3,047 tokens (2,068 in, 979 out); the free tier is 200K tokens per day.

### LLM vs code decision: protocol (fixed 9 Dec 2026, BEFORE any Groq call; BUILD_PLAN 4a, approved 1 Dec)

Question (Jannelli et al. 2025, journal version, printed p. 29, Appendix 4 Table 1): does an LLM make the routing
decision as well as the code, alone or with the solver as a tool? `experiments/llm_vs_code_decision.py`.

**Arms.** (A) code: SupplyPulse's capped user equilibrium, exactly as in the main results (fractional ships; the
excess is held at anchorage; 0 tokens). It is the reference system and is not checked by the whole-ship validator.
(B) LLM alone: the prompt gives the event (disrupted node, severity, duration, ships in total and per day) and the
candidate table the code uses (name, type, distance, sailing time, port time, capacity, current use, room below 95%
over the whole event in ships, 2 decimals; for a canal's wait option the expected closure and μ) plus "Hold at
anchorage"; the LLM returns a JSON allocation of whole ships.
(C) LLM + solver tool: the same prompt plus one tool, `solve_allocation`, which returns arm A's allocation (exact
ships, 2 decimals, and the "code (whole ships)" plan below) and each option's travel time; the LLM may call it, then
returns the same JSON. At most 3 LLM calls per run in arm C.

**Whole ships (Tanisha, 9 Dec 2026, after the pilot; replaces the rounded-up "max ships" cap, which gave the LLM up
to one extra ship per full port).** The LLM must allocate whole ships; the code may split ships. A plan is valid only
if every port's ships are within its room below 95% as shown (room 2.38 → at most 2 ships); ships that do not fit as
whole ships go to "Hold at anchorage", and the plan must still add up to the total (both stated in the prompt).
Reference **"code (whole ships)"**: arm A's plan rounded to whole ships by largest remainder, never above a port's
room; leftover ships go to hold at anchorage; scored with the same fair evaluator. All 50 such plans pass the LLM's
validator (test). The LLM is reported against both the code and the code (whole ships); the second comparison is
like-for-like.

**Settings (the same for B and C):** openai/gpt-oss-20b, temperature 0.1, reasoning_effort "low" (agents/llm_utils.py),
max_tokens 600 per call (ASSUMPTION: room for low reasoning plus a JSON answer; not tuned).

**Events.** 50 distinct development cases (gap-ablation case keys: port, severity, ships, duration, year), stratified
by severity: 13 critical, 13 high, 12 medium, 12 low, sampled with seed 42. Gate setting explicit: **off** (with the
gate on, 516 of the 520 PROCEED events are critical, so the sample could not be stratified). PortWatch demand, static
utilisation. Cases with no candidates are skipped and the next sampled case is used. 2 repeats per case for arms B
and C (arm A is deterministic: once per case).

**Metrics.** Each with a 95% bootstrap confidence interval (percentile, 2,000 resamples, seed 42; cases are resampled
with both repeats, because repeats of one case are not independent).
- Invalid rate, over ALL runs: broken JSON (an empty answer counts as broken JSON), unknown option name, wrong ship total, a
  port above 95% of capacity or above capacity (per day, with its current use). Each invalid plan is a failure.
  Over 95% = ships above the room shown; over capacity = ships above the room at 100%.
- On valid plans only, with n stated: agreement with the code and with the code (whole ships) (same option with
  the most ships; share of ships at the same options = Σ min(code share, LLM share)); **fair-evaluator travel time**
  of each plan (`agents/evaluation.py`, the same evaluator as the gap ablation; added 9 Dec 2026, before any run),
  and the LLM minus code and LLM minus code (whole ships) difference, paired by case.
- Number errors in the LLM's one-sentence reason (`experiments/llm_number_check.py`). A number that exactly
  matches a ship count in the LLM's own JSON allocation counts as sourced (Tanisha, 9 Dec 2026, after the pilot);
  any other number not in the prompt or tool result is an error.
- Truncation (Tanisha, 9 Dec 2026, before the pilot): a call ending with finish_reason "length" is logged as
  "truncated", its own category, also counted in the invalid rate; the truncation rate is reported per arm. If
  any pilot call is truncated, stop after the pilot; raising the 600-token cap then counts as a change (the cap
  is part of the prompt-template hash), so the pilot reruns as main runs.
- Arm C: whether the solver tool was called, per run, and the tool-call rate.
- Tokens per run (input, cached input, output, reasoning) and the list-price cost (BUILD_PLAN 4a prices).

**Pilot rule.** The first 4 case-repeats (arms B and C) are a pilot, run first. If the prompt or the parser changes
after the pilot, the pilot runs are excluded from the results; if nothing changes, they count. This is checked from
the prompt-template hash and parser hash stored in every run record. No prompt change after the main runs start.
The prompt-template hash covers the system prompts, the tool schema, the tool-arm code (tool loop, what the tool
returns, the code's plans), the prompt builder, the room/cap rule and the token cap.

**Pilot outcome (9 Dec 2026).** 4 case-repeats, 8 runs, 6,711 tokens: all valid, none truncated, tool called in 1
of 4. The rules above marked "after the pilot" changed the prompt and the validator, so the pilot runs are excluded
and the same 4 case-repeats rerun as main runs.

**Records.** Every run record and result file holds the model, temperature, reasoning_effort, max_tokens, the
prompt-template hash, the parser hash, the SHA-256 of the exact prompt, the git commit and git_dirty (Groq calls are
refused on a dirty tree). Runs are saved one by one, so a day can stop and the next day resumes. An API failure
after the retries (no response: bad key, network, rate limit) stops the run without a record and is resumed
later: it is not the model's answer (fixed 9 Dec 2026, before any run). Only runs made with `--pilot` are pilot
runs; a run counts as done only under the current prompt template and parser.

**Token budget.** Never above 180K tokens a day: the script stops before a run that would take the day's total
(this experiment's runs that day plus tokens declared used elsewhere that day) past 175K. `--dry-run` prints the
estimate without any call; the estimate is shown to Tanisha before each day's run.

### LLM vs code decision: results (10 Dec 2026)

`experiments/results/llm_vs_code_decision.json`: report at 18bec75 (clean); all 200 main runs from ff5e364 (clean),
one prompt-template hash and one parser hash. Run over two days: 9 Dec 79 case-repeats, 10 Dec 21 (Groq total for
the day stayed under 175K both days). The 4 pilot case-repeats are excluded (pilot rule: the rules changed after
the pilot) and were rerun as main runs. 50 closure scenarios drawn from development events × 2 repeats per
LLM arm. 95% CIs: case bootstrap (cases resampled
with both repeats, 2,000 resamples, seed 42). Agreement and travel time are on valid plans only, n stated.
Travel time = fair-evaluator travel time in days; "difference" = LLM minus reference, paired by case (> 0: the LLM's
plan is slower).

References (50 cases): code (fractional capped UE) 2.862 days [2.507, 3.272]; code (whole ships) 2.886 [2.521, 3.297].

| | LLM alone | LLM + tool |
|---|---|---|
| Invalid rate (all 100 runs) | 0.030 [0.000, 0.080] (3) | 0.020 [0.000, 0.060] (2) |
| Truncation rate | 0 of 100 | 0 of 100 |
| Number-error rate (runs with a reason) | 0 of 99 | 1 of 98 (0.010 [0.000, 0.031]) |
| Valid plans (n) | 97 | 98 |
| Same top option as code | 0.938 [0.874, 0.990] | 0.969 [0.929, 1.000] |
| Share of ships at the same options as code | 0.907 [0.869, 0.940] | 0.929 [0.898, 0.955] |
| Same top option as code (whole ships) | 0.938 [0.874, 0.990] | 0.969 [0.929, 1.000] |
| Share of ships, vs code (whole ships) | 0.931 [0.890, 0.965] | 0.956 [0.925, 0.981] |
| Travel time (days) | 2.832 [2.482, 3.220] | 3.017 [2.569, 3.569] |
| Difference vs code (days) | +0.033 [+0.020, +0.048] | +0.201 [+0.021, +0.549] |
| Difference vs code (whole ships) (days) | +0.011 [−0.006, +0.025] | +0.181 [+0.007, +0.527] |

Descriptive, added after seeing the results (not pre-registered), next to each mean above: the median, the single
worst run, and the mean without the one Panama Cape Horn run (P049-low-31-12-2020, arm C, repeat 1; see the notes
below), with its CI and n. Computed from the archived raw answers (`experiments/results/raw/`), no reruns. The
Panama run is in arm C only, so the LLM-alone column is the same with or without it. For the yes/no rows the median
is 1 and the worst run is 0 in both arms.

| | LLM alone: median / worst / without Panama | LLM + tool: median / worst / without Panama |
|---|---|---|
| Invalid rate | – / – / 0.030 [0.000, 0.080] (n 100) | – / – / 0.020 [0.000, 0.061] (n 99) |
| Same top option as code | – / – / 0.938 [0.874, 0.990] (n 97) | – / – / 0.979 [0.948, 1.000] (n 97) |
| Share of ships, vs code | 0.964 / 0.368 / 0.907 [0.869, 0.940] | 0.973 / 0.000 / 0.939 [0.914, 0.961] |
| Share of ships, vs code (whole ships) | 1.000 / 0.368 / 0.931 [0.890, 0.965] | 1.000 / 0.000 / 0.966 [0.942, 0.986] |
| Travel time (days) | 2.568 / 8.482 / 2.832 [2.482, 3.220] | 2.589 / 19.249 / 2.850 [2.494, 3.240] |
| Difference vs code (days) | +0.007 / +0.422 / +0.033 [+0.020, +0.048] | +0.007 / +16.114 / +0.037 [+0.017, +0.063] |
| Difference vs code (whole ships) (days) | 0.000 / +0.224 / +0.011 [−0.006, +0.025] | 0.000 / +16.114 / +0.017 [+0.005, +0.033] |

Single worst difference per arm: LLM alone +0.422 days vs code (P043-high-13-72-2022, repeat 1) and +0.224 days
vs code (whole ships) (P012-low-19-12-2026, both repeats: 13 of 19 ships to Singapore); LLM + tool +16.114 days
vs both references (the Panama Cape Horn run). The worst travel time for LLM alone (8.482 days) is a case where
the code's own travel time is also high (P036-low, most ships held at anchorage); it is not a large difference.

Invalid plans (each counted as a failure):
- LLM alone: P002-high-369-72-2023 repeat 1, wrong total (361 of 369 ships) and above 95% (14 ships to Laem Chabang,
  room for 13); P002-high-369-72-2023 repeat 2, unknown option name; P044-medium-9-36-2021 repeat 1, broken JSON
  (ship counts written as strings, "2").
- LLM + tool: P044-medium-9-36-2021 repeats 1 and 2, broken JSON (ship counts written as strings). The parser was
  not changed; these stay invalid in the main results.

**Tool use (arm C).** Tool-call rate 0.41 [0.28, 0.53] (41 of 100 runs): critical 13 of 26 (0.50), high 10 of 26
(0.38), medium 9 of 24 (0.38), low 9 of 24 (0.38).

| Arm C | Tool called (41 runs, 41 valid) | Tool not called (59 runs, 57 valid) |
|---|---|---|
| Same top option as code | 1.000 [1.000, 1.000] | 0.947 [0.877, 1.000] |
| Share of ships, vs code | 0.974 [0.966, 0.981] | 0.897 [0.846, 0.938] |
| Share of ships, vs code (whole ships) | 1.000 [1.000, 1.000] | 0.925 [0.873, 0.966] |
| Difference vs code (days) | +0.002 [−0.005, +0.008] | +0.344 [+0.039, +0.945] |
| Difference vs code (whole ships) (days) | 0.000 [0.000, 0.000] | +0.312 [+0.013, +0.910] |

When the LLM called the solver, it returned the solver's whole-ship plan unchanged in all 41 runs.

**Repeat consistency** (cases whose two repeats were both valid): LLM alone 48 cases, same top option 46 (0.958),
exactly the same plan 24 (0.500); LLM + tool 49 cases, same top option 46 (0.939), same plan 33 (0.673).
Temperature 0.1 still gives different plans for the same case in about a third to a half of cases.

**Tokens and cost** (per case-repeat, list prices, BUILD_PLAN 4a): LLM alone 805 tokens (input 616, of which cached
131; output 189, of which reasoning 125), 1.0 call, USD 0.00016; LLM + tool 1,296 tokens (input 1,116, cached 233;
output 180, reasoning 107), 1.4 calls, USD 0.00024. Totals over 100 case-repeats: 80,476 and 129,576 tokens;
USD 0.016 and 0.024. The code arm uses 0 tokens.

**Post-hoc check: numeric strings (descriptive, added after seeing the results, not pre-registered).** The saved
answers were re-parsed accepting a ship count written as a numeric string ("2" as 2); no new Groq calls.
- LLM alone: 1 run becomes valid; invalid rate 0.030 → 0.020 [0.000, 0.060]; same top option vs code 0.938 →
  0.939; share vs code 0.907 → 0.908; share vs code (whole ships) 0.931 → 0.932; difference vs code (whole ships)
  +0.011 → +0.010 days.
- LLM + tool: 2 runs become valid; invalid rate 0.020 → 0.000; same top option 0.969 → 0.970; share vs code
  0.929 → 0.930; share vs code (whole ships) 0.956 → 0.957; difference vs code (whole ships) +0.181 → +0.178 days.
The format slip changes the invalid rate but not the agreement or travel-time results.

**Descriptive notes (added after seeing the results, not pre-registered).**
- One run dominates the arm C difference: P049-low-31-12-2020 (Panama Canal, 12 h closure), repeat 1, tool not
  called: the LLM sent all 31 ships round Cape Horn instead of waiting for the canal, +16.1 days against the code
  (whole ships), which waits. The other three runs of this case waited. Without that run, arm C's mean difference
  vs code (whole ships) is +0.017 days (n 97). Median difference vs code (whole ships): 0.000 days in both arms.
- Against code (whole ships), the LLM's plan was slower by more than 0.01 days in 22 of 97 valid runs (LLM alone)
  and 13 of 98 (LLM + tool), and faster by more than 0.01 days in 2 and 0.

**In short.** The LLM's plans were nearly always valid (97–98%) and usually picked the code's top option (94–97%).
LLM alone against the code (whole ships), like for like: not distinguishable on average (+0.011 days, CI −0.006
to +0.025, crosses 0), less consistent across repeats (the same plan in 24 of 48 cases; the code gives the same
plan every time), with occasional large errors (up to +0.224 days in one case). With the solver as a tool, the
LLM copied the solver's plan whenever it called it, but it called it in only 41% of runs, and the largest single
error (diverting round Cape Horn for a 12 h closure, +16.1 days) came in a run where it did not. The code does
this at 0 tokens.
