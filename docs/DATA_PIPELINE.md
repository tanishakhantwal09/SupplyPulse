# Data pipeline: from 3,251,756 raw GDELT events to 622,699 candidate events

Written 6 Dec 2026 from the code and the saved data (read-only; nothing was changed or re-run). Every count below
says where it comes from:

- **Logged**: printed by a script and kept (notebook output or `dataset_summary.txt` on branch `my-local-edits`).
- **Recomputed**: counted again on 6 Dec 2026 from the files that still exist (read-only).
- **Stated**: written in docs/BUILD_PLAN.md with no log or file behind it in the repo.

**Name used here: "candidate events", not "disruption events".** The filters keep negative, much-mentioned news near
a port; they do not check that the news is about a disruption. There is no event-type filter, and 60 % of the kept
2023 events are cooperation news (section 6.2). Whether an event is a real disruption is what the 100-event labelling
and the relevance experiment (Phase 3) are for.

## 1. The short answer

1. `fetch_gdelt_master.py` downloaded **2 of GDELT's 96 daily export files** (09:00 and 16:30 UTC) for every day from
   1 Jan 2020 to 7 Aug 2026, and kept only events where **Actor1 or Actor2 is one of 30 trading countries**.
   Result: **3,251,756 raw events** (Stated) in one CSV per year.
2. `enrich_gdelt.py` kept an event only if its **tone is below −2**, it has **at least 3 mentions**, it has
   coordinates, and **one of the 50 SupplyPulse ports is within 800 nm** of where it happened. It then added port,
   routes, commodities, severity, duration, freight impact, vessel count and "decision" columns.
3. `merge_enriched.py` joined the years, dropped repeated event ids, shuffled (seed 42) and split 70/30.
   Result: **622,699 candidate events** = 435,889 development + 186,810 held-out (Logged and Recomputed).
4. `fix_severity.py` later **replaced the `severity` label** of the merged file with a different rule. It changed no
   rows, but it changed 472,607 labels (section 6.1).
5. The CSVs were converted to Parquet by a script that is not in the repo (docs/AUDIT.md section 4).

**No event-type (CAMEO) filter is applied anywhere in this chain.** Every CAMEO event code is kept. The only content
filters are tone, mentions, the 30 countries and the 800 nm distance (section 6.2).

Overall, 622,699 / 3,251,756 = **19.1 %** of the raw events were kept. A step-by-step breakdown can only be
recomputed for 2023, because 2023 is the only raw year file still on disk: there, **17.7 %** were kept (section 3).

## 2. Which scripts are in the chain

| Order | Script | Reads | Writes | In the 622,699 chain? |
|---|---|---|---|---|
| 1 | `fetch_gdelt_master.py` | GDELT 2.0 export files (data.gdeltproject.org) | `dataset/raw/gdelt_master/gdelt_<year>.csv` | **Yes** |
| 2 | `enrich_gdelt.py` (+ rules in `agents/enrichment_rules.py`) | the year files, `dataset/reference/{ports,routes,commodities}.json` | `dataset/enriched/enriched_<year>.csv` | **Yes** |
| 3 | `merge_enriched.py` | the enriched year files | `dataset/final/master_enriched.csv`, `training_set.csv`, `validation_set_REAL_ONLY.csv` | **Yes** |
| 4 | `fix_severity.py` | `master_enriched.csv` | overwrites `master_enriched.csv` (severity column only) | **Yes** |
| 5 | CSV → Parquet (script not in the repo) | the CSVs | `dataset/final/*.parquet` | **Yes** |
| – | `fetch_gdelt_bulk.py` | 10 GDELT files (26 Jul – 4 Aug 2026, 16:30 only) | `dataset/raw/gdelt_extra/gdelt_combined.csv` | No (section 7) |
| – | `clean_gdelt_bulk.py` | `gdelt_combined.csv` | `dataset/clean/gdelt_bulk_clean.csv` | No (section 7) |
| – | `split_dataset.py` | `dataset/master/real_data.csv` + synthetic scenarios | `dataset/final/training_set.csv` etc. | No (section 7) |

What is still on disk: only `gdelt_2023.csv` of the seven raw year files (the other six and `progress.txt` are gone),
no `dataset/enriched/` year files, and the three Parquet files in `dataset/final/`.

## 3. Every step, in order

### Step 1. Download (`fetch_gdelt_master.py`)

- **Files:** GDELT 2.0 "export" files, `http://data.gdeltproject.org/gdeltv2/<YYYYMMDDhhmmss>.export.CSV.zip`.
  GDELT publishes one every 15 minutes (96 a day); the script takes only `090000` and `163000`, so about
  **2.1 % of GDELT's events**. 1 Jan 2020 – 7 Aug 2026 is 2,411 days, so 4,822 files were requested.
  Failed downloads (HTTP error, bad zip) are skipped and not retried. In 2023, 727 of the 730 files are present
  (Recomputed from `DATEADDED`).
- **Columns used:** column 7 (`Actor1CountryCode`) and column 17 (`Actor2CountryCode`). All 61 columns are saved.
- **Filter:** keep a row if Actor1 **or** Actor2 country code is one of 30: CHN, USA, DEU, JPN, KOR, SGP, NLD, GBR, IND,
  ARE, MYS, THA, FRA, ITA, BRA, AUS, CAN, RUS, SAU, ZAF, IDN, VNM, PAK, BGD, EGY, NGA, MEX, ARG, TUR, POL.
  ASSUMPTION: the list has no source in the code.
- **Deduplication:** `drop_duplicates()` on whole rows (all 61 columns identical) before each save.
- **Year:** an event goes into the file of the year of the *download file*, not of the event date (section 6.4).
- **Output:** 3,251,756 rows in total (Stated; the per-year totals the script prints were not kept).
  2023: 550,986 rows (Recomputed). In the 2023 file, every row passes the 30-country check, there are no repeated
  rows and no repeated `GLOBALEVENTID`s (Recomputed).

### Step 2. Enrichment filters (`enrich_gdelt.py`, function `enrich_chunk`)

Each year file is read in chunks of 50,000 rows (`header=0`, `encoding_errors='ignore'`) and given the GDELT column
names. Rows are checked in this order; a row that fails a check is dropped:

| Check | Code | Columns |
|---|---|---|
| 2a. Coordinates are exactly (0, 0) | `if lat == 0 and lon == 0: continue` | `ActionGeo_Lat`, `ActionGeo_Long` |
| 2b. Any error while reading the row (e.g. `NumMentions` missing, so `int(NaN)` fails) | `except Exception: continue` | all used columns |
| 2c. Tone not negative enough | `if tone >= -2 ...: continue` | `AvgTone` |
| 2d. Too few mentions | `... or mentions < 3: continue` | `NumMentions` |
| 2e. No port within 800 nm | `find_nearest_port` returns None | `ActionGeo_Lat/Long` vs the 50 points in `ports.json` |

Notes on missing values:

- `float(x or 0)` turns a **missing** value into NaN, not 0 (NaN counts as "true" in Python). So missing coordinates
  are not caught by check 2a; they are dropped at check 2e, because every distance is NaN and no port is found.
- A missing `AvgTone` would pass check 2c (NaN ≥ −2 is false). None of the 622,699 rows has a missing tone.
- A missing `GoldsteinScale` is kept as NaN; it then adds nothing to the severity score. 8 rows have it.
- Check 2e uses the great-circle (Haversine) distance from where the event happened (`ActionGeo`) to each of the
  50 points in `ports.json`. The 50 points include 3 canals/straits and 3 open-ocean bypass routes, not only ports.
  `MAX_EVENT_PORT_NM = 800` is an ASSUMPTION (`agents/enrichment_rules.py`).
- 387 rows show `avg_tone = -2.0`: their real tone is just below −2 and was rounded to 2 decimals when saved.

### Step 3. Deduplication within a year (`enrich_gdelt.py`)

`drop_duplicates(subset=['event_id'])` on the year's enriched rows (`event_id` = `GLOBALEVENTID`).

### Step 4. Merge, deduplicate across years, split (`merge_enriched.py`)

- Joins the seven enriched year files (2020 first) and adds `year` (the file's year).
- `drop_duplicates(subset=['event_id'])` across years (the first, i.e. earliest year, is kept).
- `event_date` (from `SQLDATE`) is parsed as a date; dates that do not parse would become empty (none did).
- Shuffle with `sample(frac=1, random_state=42)`, then the first `int(0.70 × n)` rows are development and the rest
  held-out: int(0.7 × 622,699) = 435,889 and 622,699 − 435,889 = 186,810.

### Step 5. Severity relabelled (`fix_severity.py`)

Re-reads `master_enriched.csv`, replaces `severity` with a new rule (section 5) and saves it. No rows are dropped.

### Step 6. CSV → Parquet

No script in the repo. Checked (Recomputed): all three Parquet files have the counts above, every `event_id` is
unique, development and held-out share no event, and together they are exactly the master. The development
Parquet has the relabelled severity too, so it was made from the relabelled master. (Only event ids of the held-out
file were read, for this check.)

## 4. The funnel

### All years

| # | Step | Rows after | Dropped | Source |
|---|---|---:|---:|---|
| 0 | GDELT 2.0, 4,822 export files (2 a day), 2020-01-01 – 2026-08-07 | not recorded | – | – |
| 1 | Actor1/Actor2 in the 30 countries; identical rows removed | **3,251,756** | not recorded | Stated (BUILD_PLAN, 26 Nov 2026) |
| 2–3 | Enrichment filters (tone, mentions, coordinates, 800 nm) and dedup within each year | not recorded per year | – | Logs not kept |
| 4 | Merge 2020–2026 and dedup across years | **622,699** candidate events | 2,629,057 (80.9 %) over steps 2–4 | Logged + Recomputed |
| 5 | Severity relabelled | 622,699 | 0 | Recomputed |
| 6 | Split 70/30 (seed 42) | **435,889** dev + **186,810** held-out | 0 | Logged + Recomputed |

Rows per file year in the final 622,699 (Recomputed from the `year` column):

| 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 (to 7 Aug) | Total |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 118,738 | 93,283 | 80,428 | 97,476 | 94,662 | 86,767 | 51,345 | 622,699 |

### 2023, step by step (Recomputed)

The checks in step 2 were applied again, in the same order and in the same 50,000-row chunks, to
`dataset/raw/gdelt_master/gdelt_2023.csv`. The result is **exactly the 97,476 event ids** that carry `year = 2023` in
`master_enriched.parquet` (no id missing, no id extra), so this reproduction matches the original run.

| Step | Rows after | Dropped | Share of raw dropped |
|---|---:|---:|---:|
| Raw 2023 file (after the 30-country filter) | 550,986 | – | – |
| 2a. Coordinates exactly (0, 0) | 550,986 | 0 | 0.0 % |
| 2b. Read errors (e.g. missing mentions) | 550,986 | 0 | 0.0 % |
| 2c. `AvgTone >= -2` | 239,730 | 311,256 | 56.5 % |
| 2d. `NumMentions < 3` | 120,192 | 119,538 | 21.7 % |
| 2e. Coordinates missing (no port can be found) | 116,015 | 4,177 | 0.8 % |
| 2e. Nearest port farther than 800 nm | 97,476 | 18,539 | 3.4 % |
| 3. Repeated `event_id` within 2023 | 97,476 | 0 | 0.0 % |
| 4. Repeated `event_id` from an earlier year | 97,476 | 0 | 0.0 % |
| **Kept** | **97,476** | 453,510 | **17.7 % kept** |

## 5. What enrichment adds to each row

Copied from GDELT: `event_id` (`GLOBALEVENTID`), `event_date` (`SQLDATE`), `event_location` (`ActionGeo_FullName`),
`event_country` (`ActionGeo_CountryCode`, a FIPS 10-4 code such as `CH` for China, not ISO), `event_lat`/`event_lon`
(rounded to 4 decimals), `goldstein_scale` and `avg_tone` (2 decimals), `num_mentions`, `source_url`, and
`data_source = "GDELT_real"`. `merge_enriched.py` adds `year`.

The reference files `ports.json`, `routes.json` and `commodities.json` used here are unchanged since the first commit
(a0fa011) in every field the enrichment reads (checked 6 Dec 2026), so the rules below can be checked against the
current files.

| Column | Rule | Source / label | Checked on the 622,699 rows |
|---|---|---|---|
| `nearest_port_id`, `_name`, `_country`, `port_type`, `port_strategic_importance` | The nearest of the 50 `ports.json` points by Haversine distance, if ≤ 800 nm | ASSUMPTION (800 nm) | all 50 points used; port_type matches `ports.json` for all rows |
| `distance_to_port_nm` | That distance, 1 decimal | computed | max 800.0 |
| `affected_routes` | Every route in `routes.json` whose `key_ports` lists the port (JSON list; can be empty) | reference data | 194,508 rows have no route |
| `affected_commodities` | Port's `commodities` + each route's `primary_commodities`, put in a Python *set*, first 5 taken | reference data; which 5 depends on set order, which can change between runs | 540,270 rows have 5 |
| `severity` (original, at enrichment) | Score: Goldstein ≤ −7 → +3, ≤ −4 → +2, ≤ −1 → +1; tone ≤ −8 → +2, ≤ −4 → +1; mentions ≥ 50 → +2, ≥ 15 → +1. Score ≥ 6 critical, ≥ 4 high, ≥ 2 medium, else low | ASSUMPTION (`assign_severity`) | no longer stored; it can be read back from `duration_hours` (one value per severity). The rule gives the same answer for 622,636 rows; the other 63 differ only because the saved inputs are rounded |
| `severity` (stored now) | `fix_severity.py`: critical if Goldstein ≤ −5, or (tone ≤ −8 and mentions ≥ 20), or mentions ≥ 100; else high if Goldstein ≤ −3, or (tone ≤ −5 and mentions ≥ 10), or mentions ≥ 40; else medium if Goldstein ≤ −1, or tone ≤ −3, or mentions ≥ 10; else low. Missing values count as 0 | **no source and no ASSUMPTION label in the script** | matches all 622,699 rows |
| `duration_hours` | critical 144, high 72, medium 36, low 12 (original severity) | ASSUMPTION (`DURATION_MAP`) | matches original severity for all rows |
| `freight_impact_pct` | mean[sev] × min(1.5, 1 + mentions/100), capped at max[sev]; mean/max: critical 48/65, high 24/35, medium 9/15, low 3/5 (original severity) | ASSUMPTION (`FREIGHT_IMPACT`) | matches original severity for all rows |
| `vessels_affected` | Table by port type × severity, e.g. mega_hub 350/180/80/25, chokepoint 500/250/100/30 (original severity) | ASSUMPTION (`VESSELS_BY_PORT_TYPE`); since 29 Nov 2026 used only as the FALLBACK demand | matches original severity for all rows |
| `decision_reroute` | original severity is critical or high | ASSUMPTION; same rule as the pipeline, so it is not ground truth (AUDIT section 4) | matches all rows; 88,010 true |
| `decision_alternate_port`, `_alternate_route`, `_transit_days_added` | port's first `alternate_ports`; primary route's `alternate_route`; alternate minus normal transit days if rerouting | reference data | – |
| `decision_inventory_realloc`, `_delay_recommended`, `_financial_alert` | original severity critical/high; original severity medium; freight impact > 20 % | ASSUMPTION | financial alert matches all rows |
| `decision_estimated_cost_usd` | freight impact × vessels × `np.random.uniform(8000, 25000)`, **no seed** | ASSUMPTION, not reproducible; not used by the pipeline | – |
| `decision_confidence` | fixed by severity: 0.91 / 0.82 / 0.71 / 0.58 | RETIRED (docs/RETIRED.md) | – |

## 6. Things a reader must know

### 6.1 Severity and the columns built from it disagree

`fix_severity.py` changed `severity` after every other column had been built from the original severity. It
relabelled 472,607 of 622,699 rows:

| Severity | Original (at enrichment) | Stored now |
|---|---:|---:|
| critical | 740 | 161,094 |
| high | 87,270 | 58,969 |
| medium | 187,119 | 326,561 |
| low | 347,570 | 76,075 |

`duration_hours`, `freight_impact_pct`, `vessels_affected` and all `decision_*` columns still follow the
*original* severity. The current pipeline takes REROUTE vs MONITOR from the *stored* severity
(`agents/langgraph_orchestrator.py`) but the event length from `duration_hours` (`agents/demand.py`,
`agents/evaluation.py`). For example, an event stored as "critical" can have the 12-hour duration of an original
"low".

Where the other event sources stand:

- **User simulator** (`agents/simulation.py`): the user picks the severity, and the duration follows it through
  `DURATION_MAP`, so the two agree.
- **Live feed** (`experiments/live_demo.py`): until 8 Dec 2026 it used the same rule as `fix_severity.py` and
  hand-set freight / vessel / duration values. **Since 8 Dec 2026 (OPEN_ITEMS B17)** it uses `assign_severity` and
  `enrichment_rules.event_rule_fields`, the same helper as the user simulator, so a live event follows the same rules
  as the development file (original label).

This disagreement is OPEN_ITEMS B18. **Resolved 8 Dec 2026** (section 9): the development file now uses the
original label, so `severity` and every derived column agree.

### 6.2 No event-type filter

No CAMEO code (`EventCode`, `EventBaseCode`, `EventRootCode`) or `QuadClass` is used anywhere in the chain. The kept
2023 events by CAMEO root code (Recomputed; names from the CAMEO codebook used by GDELT):

| Root | Meaning | Kept 2023 | Share |
|---|---|---:|---:|
| 04 | Consult | 19,426 | 19.9 % |
| 01 | Make public statement | 13,654 | 14.0 % |
| 17 | Coerce | 9,228 | 9.5 % |
| 19 | Fight | 8,896 | 9.1 % |
| 11 | Disapprove | 8,641 | 8.9 % |
| 02 | Appeal | 6,434 | 6.6 % |
| 05 | Engage in diplomatic cooperation | 4,574 | 4.7 % |
| 03 | Express intent to cooperate | 3,914 | 4.0 % |
| 08 | Yield | 3,701 | 3.8 % |
| 12 | Reject | 2,844 | 2.9 % |
| 09 | Investigate | 2,676 | 2.7 % |
| 18 | Assault | 2,674 | 2.7 % |
| 07 | Provide aid | 2,544 | 2.6 % |
| 13 | Threaten | 2,115 | 2.2 % |
| 06 | Engage in material cooperation | 1,795 | 1.8 % |
| 10 | Demand | 1,382 | 1.4 % |
| 16 | Reduce relations | 1,331 | 1.4 % |
| 14 | Protest | 1,219 | 1.3 % |
| 15 | Exhibit force posture | 392 | 0.4 % |
| 20 | Use unconventional mass violence | 36 | 0.0 % |

By QuadClass: verbal cooperation 48,002, material cooperation 10,716, verbal conflict 16,201, material conflict
22,557. So **60 % of the kept 2023 events are cooperation events**; only negative tone makes them "disruptions". The
events are also not about shipping as such: the most common nearest ports are New York-New Jersey (108,995),
Houston (56,042) and Southampton (46,945), because much news is located in the USA and the UK. This matches the
irrelevant-news item in BUILD_PLAN section 5 and is why the 100-event labelling matters.

### 6.3 A 2 % sample, not all of GDELT

Two of 96 files a day means the 3,251,756 events are a fixed-time sample (09:00 and 16:30 UTC), about 2.1 % of
GDELT's export events for those countries. Missed downloads were not retried (2023: 3 of 730 files missing).

### 6.4 Event date vs year

`year` is the year of the download file. `event_date` (`SQLDATE`) is the date GDELT gives the event, which can be
much earlier: 7,383 rows have an event year different from `year`, 2,278 are dated before 2020, and the earliest is
1 Jan 1920 (Recomputed). The EDA notebook's "Date range 1920-01-01 to 2026-08-07" comes from this.

### 6.5 Reproducibility gaps

- 3,251,756 cannot be checked: six of seven raw year files, the download log and the printed totals are gone.
  2023 (550,986 raw → 97,476 kept) is the only year that can be rerun, and it reproduces exactly.
- The CSV → Parquet script is not in the repo.
- `affected_commodities` (set order) and `decision_estimated_cost_usd` (unseeded random) would differ in a rerun.
- `fetch_gdelt_master.py` resumes by reading its own CSV back (columns named `"0"`–`"60"` as text) and joining it with
  new chunks (columns 0–60 as numbers). A run that resumed mid-year would have produced misaligned columns. The 2023
  file has the normal 61 columns, so this did not happen there; the other years cannot be checked.

## 7. The other scripts named in the request (not in the chain)

- **`fetch_gdelt_bulk.py`**: 10 files (16:30 UTC, 26 Jul – 4 Aug 2026), 12 countries (the first 12 of the 30). Writes
  `gdelt_combined.csv` (4,173 rows, Recomputed). Nothing in the 622,699 chain reads it.
- **`clean_gdelt_bulk.py`**: reads `gdelt_combined.csv` with `header=None`, so its header line becomes a data row
  (dropped by the tone filter). Keeps 17 columns, drops missing coordinates, keeps `AvgTone < -2` and
  `NumMentions >= 3`, adds a Goldstein-based severity and a `disruption_type`, drops repeated `GLOBALEVENTID`.
  Writes `gdelt_bulk_clean.csv` (909 rows, Recomputed). It has two errors (see "The swapped column names" below):
  its column list swaps `EventRootCode` and `EventBaseCode`, and its `disruption_map` names do not match CAMEO (CAMEO 14
  is "Protest", not "mass_violence").
- **`split_dataset.py`**: an older script (AUDIT section 4). It splits `dataset/master/real_data.csv` (981 rows) 70/30
  and adds 2,000 synthetic scenarios to the training part. It writes to the **same file names** as
  `merge_enriched.py` (`dataset/final/training_set.csv`, `validation_set_REAL_ONLY.csv`), so running it would
  overwrite those CSVs (the Parquet files would not change).

## 8. How the counts were recomputed

Read-only Python on 6 Dec 2026 (project venv):

- **Final counts, per-year counts, invariants, and checking every enrichment rule column by column:** read from
  `dataset/final/master_enriched.parquet` and `training_set.parquet`. Of the held-out Parquet only `event_id` was
  read, to check that the sets do not overlap. Nothing was tuned or chosen.
- **2023 funnel:** the checks of `enrich_chunk` were applied again to `gdelt_2023.csv`, in order and in 50,000-row
  chunks, with `agents/enrichment_rules.py` and the current `ports.json`. The kept ids were compared with the 2023 ids
  in the master Parquet.
- **`fix_severity.py` rule and original severity:** the rule was applied to the stored inputs. The original severity
  was read back from `duration_hours`, which has one value per severity.

### The swapped column names (checked 8 Dec 2026, read-only)

`enrich_gdelt.py` and `clean_gdelt_bulk.py` name GDELT columns 27 and 28 `EventRootCode` and `EventBaseCode`. The GDELT
2.0 order is the other way round: 27 is `EventBaseCode`, 28 is `EventRootCode`. For example, a row with codes
`061, 061, 06` has base code 061 and root code 06.

- **The 622,699 candidate events: no effect.** `enrich_gdelt.py` gives the columns these names but never reads them,
  and neither do `merge_enriched.py`, `fix_severity.py` or any agent. No CAMEO column is saved in the Parquet files.
  The 2023 recomputation (section 4), which does not use these columns at all, keeps exactly the same 97,476 events.
  The swap did not change which events were kept or any label.
- **`gdelt_bulk_clean.csv` (not in the chain): the labels changed, not the rows.** Its filters do not use the codes,
  so the same 909 rows are kept either way. With the real root code, 729 of the 909 rows would get a different
  `disruption_type`. As run, 798 are "other", because base codes such as 61 are not in the map; with the real root
  code, 180 would be "other". Even then the map's names are not CAMEO names.
- **Where those labels go:** `merge_gdelt.py` copies them into `dataset/master/real_data.csv`, which only the old
  `split_dataset.py` reads. The dashboard's `disruption_type` comes from `dataset/scenarios/sample_scenarios.json`,
  not from this file. So nothing current uses the wrong labels.

## 9. One severity label: versioned files and the held-out set (Phase 1b, 8 Dec 2026)

- `make_dataset_v2.py` writes a **new** development file, `training_set_v2_<label>.parquet`, plus a manifest. In it,
  `duration_hours`, `freight_impact_pct`, `vessels_affected` and the `decision_*` columns all follow one chosen label,
  recomputed with `agents/enrichment_rules.py`. The label is either `original` (assign_severity) or `stored`
  (fix_severity.py). It drops `decision_estimated_cost_usd` and adds `severity_rule`. The existing Parquet files are
  only read. A built-in check, run on all 435,889 development rows, confirms that the shared rules give exactly the
  stored derived values when used with the original label.
- **Decision (Tanisha, 8 Dec 2026): the ORIGINAL label** (`assign_severity`, read back from `duration_hours`). Reasons:
  1. every derived field (`duration_hours`, `freight_impact_pct`, `vessels_affected`, all `decision_*`) already
     follows it;
  2. `fix_severity.py` has no source and no ASSUMPTION label;
  3. `fix_severity.py` marks 26% of candidate events critical (113,082 of 435,889 development events), against 520
     (0.1%) with the original rule.
  `assign_severity` itself is also a hand-set rule with no source (ASSUMPTION, OPEN_ITEMS C-section).
- **Applied (8 Dec 2026):** `dataset/final/training_set_v2_original.parquet` (435,889 rows; critical 520, high 61,223,
  medium 131,055, low 243,091; 330,982 labels differ from the stored `severity`; every derived field unchanged) is the
  development file. Every loader reads it through `agents/reference_data.DEV_FILE` (`SUPPLYPULSE_DEV_FILE` may name
  another development file); a missing file is an error that says how to build it, with no fallback to the old file.
  Its manifest (row count, label rule, sha256 of the input and output files) is in
  `data/dataset_versions/training_set_v2_original.parquet.manifest.json`. `training_set.parquet` is unchanged.
- **Effect on the results:** all strategy summaries are unchanged (docs/EXPERIMENTS.md); only the number of distinct
  cases (severity is part of the case key) and the gate split by severity changed.
- **The held-out file is not touched and not rebuilt.** It holds both labels: `severity` (the fix_severity.py label)
  and the original label, which can be read back from `duration_hours` (144 / 72 / 36 / 12 h, one value per label).
- **Which label the final evaluation uses:**
  - The gate scores (the primary detection result in `experiments/labelling_kit.py`) do not use severity, so the
    label choice does not affect them.
  - The severity baseline ("critical or high" as a detector, and the severity × label crosstab) uses **the original
    label**, read back from `duration_hours` with the same mapping as `make_dataset_v2.original_label`, without
    changing the file (`labelling_kit.with_original_severity`). `labelling_kit.py` reads one more held-out column,
    `duration_hours`, at the final evaluation only (Tanisha approved, 8 Dec 2026). The result file records
    `severity_label`.
  - The gate and `assign_severity` share their inputs (mentions, Goldstein, tone), so their agreement is not evidence
    of detection quality; detection is reported only against the human labels (OPEN_ITEMS D14).
