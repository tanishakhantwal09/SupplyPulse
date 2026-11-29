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
| 0.15, 4 | BPR alpha, beta | U.S. Bureau of Public Roads (1964), Traffic Assignment Manual |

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

### Results after calibration (29 Nov 2026)

One rerun with everything calibrated so far: **C_i** = PortWatch p95 (above), the **fair evaluator** (one Newell queue at
real capacity for every strategy), **CO2 1,027 kg/nm**, **EUA EUR 69.38/t**, **speed 16.20 kn = 388.8 nm/day**. Still
ASSUMPTION: p_i = 1.0 d, RHO_MAX = 0.95, radius 1,500 nm, SCV 1.0, EUR→USD 1.08, the 6 chokepoint values, and the vessel
counts and durations from the dataset rules. Development set only, seed 42, no sampling, static utilisation, no LLM.

**Shanghai and Suez, old vs new** (`experiments/scenario_tables.py`; new = `experiments/results/scenario_tables.json`;
old = `experiments/results/before_calibration/scenario_tables_stage0.json`: TEU × 2.5 capacities, old evaluator, old
constants. The same folder keeps stage 1 = new capacities only and stage 2 = + fair evaluator, to separate the effects.)

**Shanghai** (P001, critical, 350 ships over 144 h; candidates within 1,500 nm: Ningbo-Zhoushan, Busan, Guangzhou, Shenzhen, Osaka-Kobe, Tokyo-Yokohama, Ho Chi Minh)

| Strategy | Version | Ships per port | Max offered V/C | Ships waiting | Avg wait of waiting ships | Avg travel time, all ships | Avg port time | Over-capacity share | CO2 (t) |
|---|---|---|---|---|---|---|---|---|---|
| capped UE (SupplyPulse) | old | Ningbo-Zhoushan 101, Busan 96, Guangzhou 78, Shenzhen 75 | 0.95 | 0.0 | 0.00 d | 2.193 d | 1.109 d | 0.00 | 9,016 |
|  | new | Ningbo-Zhoushan 104, Osaka-Kobe 83, Busan 57, Guangzhou 49, Tokyo-Yokohama 30, Shenzhen 27 | 0.95 | 0.0 | 0.00 d | 2.391 d | 1.118 d | 0.00 | 177,959 |
| uncapped UE | old | Ningbo-Zhoushan 350 | 1.44 | 0.0 | 0.00 d | 1.858 d | 1.653 d | 1.00 | 1,705 |
|  | new | Ningbo-Zhoushan 350 | 1.41 | 218.8 | 8.00 d | 6.363 d | 1.150 d | 1.00 | 29,439 |
| capped SO | old | Ningbo-Zhoushan 101, Busan 96, Guangzhou 66, Shenzhen 63, Osaka-Kobe 24 | 0.95 | 0.0 | 0.00 d | 2.199 d | 1.101 d | 0.00 | 9,131 |
|  | new | Ningbo-Zhoushan 104, Osaka-Kobe 83, Busan 57, Guangzhou 49, Tokyo-Yokohama 30, Shenzhen 27 | 0.95 | 0.0 | 0.00 d | 2.391 d | 1.118 d | 0.00 | 177,959 |
| uncapped SO | old | Ningbo-Zhoushan 233, Busan 107, Guangzhou 10 | 1.21 | 0.0 | 0.00 d | 1.786 d | 1.259 d | 0.67 | 4,384 |
|  | new | Ningbo-Zhoushan 260, Busan 84, Guangzhou 4, Shenzhen 2 | 1.24 | 137.3 | 5.78 d | 3.881 d | 1.148 d | 0.98 | 64,663 |
| free-capacity split | old | Ningbo-Zhoushan 61, Shenzhen 61, Guangzhou 58, Busan 55, Tokyo-Yokohama 48, Osaka-Kobe 41, Ho Chi Minh 26 | 0.87 | 0.0 | 0.00 d | 2.653 d | 1.072 d | 0.00 | 13,175 |
|  | new | Ningbo-Zhoushan 78, Tokyo-Yokohama 67, Osaka-Kobe 62, Busan 45, Ho Chi Minh 40, Guangzhou 37, Shenzhen 21 | 0.92 | 0.0 | 0.00 d | 2.811 d | 1.101 d | 0.00 | 238,825 |
| nearest | old | Ningbo-Zhoushan 350 | 1.44 | 0.0 | 0.00 d | 1.858 d | 1.653 d | 1.00 | 1,705 |
|  | new | Ningbo-Zhoushan 350 | 1.41 | 218.8 | 8.00 d | 6.363 d | 1.150 d | 1.00 | 29,439 |
| score, no BPR | old | Ningbo-Zhoushan 350 | 1.44 | 0.0 | 0.00 d | 1.858 d | 1.653 d | 1.00 | 1,705 |
|  | new | Ningbo-Zhoushan 350 | 1.41 | 218.8 | 8.00 d | 6.363 d | 1.150 d | 1.00 | 29,439 |
| BPR, no split | old | Ningbo-Zhoushan 350 | 1.44 | 0.0 | 0.00 d | 1.858 d | 1.653 d | 1.00 | 1,705 |
|  | new | Ningbo-Zhoushan 350 | 1.41 | 218.8 | 8.00 d | 6.363 d | 1.150 d | 1.00 | 29,439 |

**Suez Canal** (P045, critical, 500 ships over 144 h; hand-made list: Cape of Good Hope bypass, Durban, Cape Town)

| Strategy | Version | Ships per port | Max offered V/C | Ships waiting | Avg wait of waiting ships | Avg travel time, all ships | Avg port time | Over-capacity share | CO2 (t) |
|---|---|---|---|---|---|---|---|---|---|
| capped UE (SupplyPulse) | old | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.041 d | 0.000 d | 0.00 | 119,445 |
|  | new | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.331 d | 0.000 d | 0.00 | 2,062,473 |
| uncapped UE | old | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.041 d | 0.000 d | 0.00 | 119,445 |
|  | new | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.331 d | 0.000 d | 0.00 | 2,062,473 |
| capped SO | old | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.041 d | 0.000 d | 0.00 | 119,445 |
|  | new | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.331 d | 0.000 d | 0.00 | 2,062,473 |
| uncapped SO | old | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.041 d | 0.000 d | 0.00 | 119,445 |
|  | new | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.331 d | 0.000 d | 0.00 | 2,062,473 |
| free-capacity split | old | Cape of Good Hope 465, Cape Town 18, Durban 17 | 0.67 | 0.0 | 0.00 d | 10.081 d | 0.073 d | 0.00 | 119,069 |
|  | new | Cape of Good Hope 486, Durban 8, Cape Town 6 | 0.73 | 0.0 | 0.00 d | 10.345 d | 0.029 d | 0.00 | 2,059,475 |
| nearest | old | Durban 500 | 4.69 | 0.0 | 0.00 d | 82.543 d | 73.368 d | 1.00 | 109,144 |
|  | new | Durban 500 | 8.33 | 474.8 | 59.51 d | 67.097 d | 1.150 d | 1.00 | 1,884,596 |
| score, no BPR | old | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.041 d | 0.000 d | 0.00 | 119,445 |
|  | new | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.331 d | 0.000 d | 0.00 | 2,062,473 |
| BPR, no split | old | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.041 d | 0.000 d | 0.00 | 119,445 |
|  | new | Cape of Good Hope 500 | – | 0.0 | 0.00 d | 10.331 d | 0.000 d | 0.00 | 2,062,473 |


Reading:
- **Shanghai.** With the PortWatch capacities SupplyPulse spreads the 350 ships over 6 ports instead of 4 (Osaka-Kobe and
  Tokyo-Yokohama gained room; Shenzhen lost it). Nothing waits and no port goes over 95%. The strategies that send
  everything to Ningbo-Zhoushan now get **219 ships waiting 8.0 days**, because the evaluator no longer lets BPR absorb
  the overload. Before, they looked fastest (1.858 d) only because BPR has no capacity limit.
- **Suez.** Every strategy except "nearest" sends all or almost all ships round the Cape (no queue). Travel time rises from 10.041 to 10.331 d
  because of the lower speed. "All to Durban" now shows its real cost: 475 ships waiting about 60 days, instead of a
  BPR port time of 73 days (old capacities) or 722 days (new capacities, old evaluator).
- **CO2** is about 17 times higher everywhere (1,027 instead of about 59.5 kg/nm).

### Full gap ablation (development set, seed 42, no sampling, static utilisation)

Result files in `experiments/results/`: `gap_ablation.json` (gate enforced, main), `gap_ablation_gate_off.json.gz`
(gate off; gzip-compressed), and the sensitivity files listed below. Every file records its configuration (git commit,
gate setting, radius, RHO_MAX, p_i, SCV, capacity source and percentile, CO2 per nm, speed, EUA price). All runs used
commit c2f12c6; they were run 5 at a time, so `git_dirty` is true in some files only because the other runs had already
written their tracked result files (no code was changed). The pre-calibration results are in git history (commit 3f77bf0).

**Run 1, gate enforced: 13,272 events, 852 distinct cases.**

| Strategy | Over-capacity share | Avg travel time, all ships | Avg port time | Waiting-ship share | Avg wait of waiting ships | M/G/1 wait (stable ports) | Own excess demand | Max offered V/C | CO2 (t) | EU ETS (USD) |
|---|---|---|---|---|---|---|---|---|---|---|
| nearest | 0.991 | 16.342 d | 1.147 d | 0.838 | 22.290 d | 2.235 d | 0.000 | 4.11 | 88,116 | 72,595 |
| score without BPR | 0.869 | 15.018 d | 1.101 d | 0.742 | 21.399 d | 0.164 d | 0.000 | 3.89 | 94,108 | 31,897 |
| free-capacity split | 0.616 | 5.609 d | 1.085 d | 0.427 | 5.452 d | 0.484 d | 0.000 | 1.46 | 148,577 | 104,476 |
| uncapped UE | 0.863 | 5.957 d | 1.099 d | 0.550 | 5.644 d | 0.305 d | 0.000 | 1.75 | 129,577 | 80,024 |
| **capped UE (SupplyPulse)** | 0.616 | 5.520 d | 1.092 d | 0.427 | 5.460 d | 1.062 d | 0.398 | 1.53 | 145,721 | 87,526 |
| uncapped SO | 0.734 | 5.537 d | 1.092 d | 0.470 | 5.378 d | 1.931 d | 0.000 | 1.49 | 138,553 | 81,152 |
| capped SO | 0.616 | 5.521 d | 1.091 d | 0.427 | 5.460 d | 1.044 d | 0.398 | 1.53 | 145,745 | 87,656 |
| BPR without split | 0.869 | 13.662 d | 1.101 d | 0.696 | 20.903 d | 0.161 d | 0.000 | 3.42 | 108,555 | 87,184 |

**Run 2, gate off: 435,889 events, 3,221 distinct cases.**

| Strategy | Over-capacity share | Avg travel time, all ships | Avg port time | Waiting-ship share | Avg wait of waiting ships | M/G/1 wait (stable ports) | Own excess demand | Max offered V/C | CO2 (t) | EU ETS (USD) |
|---|---|---|---|---|---|---|---|---|---|---|
| nearest | 0.897 | 7.321 d | 1.145 d | 0.782 | 13.520 d | 0.763 d | 0.000 | 2.85 | 32,563 | 24,924 |
| score without BPR | 0.732 | 6.813 d | 1.084 d | 0.670 | 13.026 d | 0.381 d | 0.000 | 2.67 | 35,076 | 12,284 |
| free-capacity split | 0.403 | 4.358 d | 1.055 d | 0.339 | 3.675 d | 0.531 d | 0.000 | 1.16 | 54,125 | 38,958 |
| uncapped UE | 0.754 | 4.123 d | 1.082 d | 0.489 | 3.635 d | 0.416 d | 0.000 | 1.55 | 45,196 | 27,475 |
| **capped UE (SupplyPulse)** | 0.403 | 4.139 d | 1.070 d | 0.339 | 3.680 d | 0.902 d | 0.233 | 1.23 | 51,930 | 31,976 |
| uncapped SO | 0.573 | 4.003 d | 1.073 d | 0.395 | 3.509 d | 1.052 d | 0.000 | 1.29 | 48,542 | 28,858 |
| capped SO | 0.403 | 4.140 d | 1.068 d | 0.339 | 3.680 d | 0.885 d | 0.233 | 1.23 | 51,945 | 31,969 |
| BPR without split | 0.711 | 6.130 d | 1.079 d | 0.606 | 11.664 d | 0.192 d | 0.000 | 2.01 | 43,322 | 28,919 |

**Sensitivity (SupplyPulse = capped UE, gate enforced, 13,272 events):**

| Run | File | Avg travel time, all ships | Waiting-ship share | Avg wait of waiting ships | Over-capacity share | M/G/1 wait | CO2 (t) | EU ETS (USD) |
|---|---|---|---|---|---|---|---|---|
| main (p95, 1,500 nm, SCV 1.0, 1,027 kg/nm, 16.20 kn) | `gap_ablation.json` | 5.520 d | 0.427 | 5.460 d | 0.616 | 1.062 d | 145,721 | 87,526 |
| capacity p90 | `gap_ablation_capacity_p90.json.gz` | 6.456 d | 0.488 | 7.206 d | 0.651 | 43.563 d | 147,076 | 97,373 |
| capacity p99 | `gap_ablation_capacity_p99.json.gz` | 4.639 d | 0.321 | 3.972 d | 0.544 | 0.784 d | 143,645 | 82,052 |
| radius 1,000 nm | `gap_ablation_radius_1000.json` | 6.066 d | 0.469 | 6.706 d | 0.649 | 1.768 d | 140,844 | 87,640 |
| radius 2,000 nm | `gap_ablation_radius_2000.json` | 5.364 d | 0.370 | 5.363 d | 0.607 | 0.782 d | 154,518 | 88,971 |
| Cs 0.2 (SCV 0.04) | `gap_ablation_scv_0.04.json` | 5.520 d | 0.427 | 5.460 d | 0.616 | 0.552 d | 145,721 | 87,526 |
| Cs 0.114 (SCV 0.013) | `gap_ablation_scv_0.013.json.gz` | 5.520 d | 0.427 | 5.460 d | 0.616 | 0.538 d | 145,721 | 87,526 |
| CO2 597 kg/nm | `gap_ablation_co2_597.json.gz` | 5.520 d | 0.427 | 5.460 d | 0.616 | 1.062 d | 84,708 | 50,879 |
| speed 15.28 kn | `gap_ablation_speed_15.28.json.gz` | 5.684 d | 0.427 | 5.460 d | 0.616 | 1.063 d | 145,720 | 87,515 |

Reading:
- **Demand often exceeds what the receiving ports can take.** With capacity in observed calls per day, the dataset's
  vessel counts (for example 350 ships in 6 days for a critical mega-hub) are larger than the free room of the nearby
  ports in many events. In those events every strategy overloads some port, so the over-capacity share is no longer 0
  for the capped plans (0.616 gate enforced). It is the same as the free-capacity split's, because both use all the room
  there is. The capped plans' waiting ships are now judged at the ports that serve them, like everyone else's.
- **SupplyPulse has the lowest average travel time over all ships** (gate enforced 5.520 d; capped SO 5.521 d, uncapped
  SO 5.537 d, free-capacity split 5.609 d, uncapped UE 5.957 d, single-port strategies 13.7–16.3 d). Gate off: uncapped SO
  4.003 d, uncapped UE 4.123 d, SupplyPulse 4.139 d, free-capacity split 4.358 d. So with the fair evaluator the capped
  plan is no longer clearly best on time when the gate is off.
- **Single-port strategies are worst by far**: 70–84% of their ships wait (gate enforced), about 21–22 days each.
- **Capacity percentile matters most**: p90 → travel time 6.456 d and 49% of ships waiting; p99 → 4.639 d and 32%.
  The M/G/1 wait at p90 (43.6 d) is dominated by ports just below ρ = 1.
- **Cs changes only the M/G/1 wait** (1.062 d → 0.552 d at Cs 0.2, 0.538 d at Cs 0.114), as expected: the allocation and
  the Newell queue do not use it. **CO2 597 kg/nm** scales CO2 and ETS by 597/1,027. **Speed 15.28 kn** adds 0.164 d.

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
