# Relevance labels for the held-out evaluation (OPEN_ITEMS B2, B19, E6)

Written 8 Dec 2026, **before any sample was drawn**. The keyword list, the classifier, its threshold (0.5) and the
gate thresholds were all fixed before this file was committed; nothing is tuned on these labels.

## 1. What is labelled

Two samples from the **held-out set** (`validation_set_REAL_ONLY.parquet`, 186,810 events), drawn by
`python3 -m experiments.labelling_kit --make-samples` (seed 42):

- **Random sample:** 100 events drawn at random from the whole held-out set.
- **Keyword sample:** 100 events drawn at random from the held-out events that pass the keyword prefilter of
  `agents/relevance.py`, after removing the random sample's events.

Neither sample contains an event that is in an older label file in this folder (`label_sheet.csv`, `labels_*.csv`).

The 200 events are shuffled together (seed 42) into **one sheet per reviewer**, so a reviewer cannot tell which
sample an event came from:

- `relevance_sheet_tanisha.csv`, `relevance_sheet_mirza.csv`: columns `event_id, url, headline, port, label, basis`.
  `headline` (added 8 Dec 2026, before any label was entered) is the page `<title>`, fetched with `fetch_title` from
  `fetch_headlines.py`; the same text is in both sheets. It is empty for the 85 of 200 pages that could not be
  read: no answer or an error (72), or a page that gave no headline, such as a bot check, a region block or only the
  site's name (13). Text that had been read in the wrong encoding was repaired (2 headlines).
- `relevance_sample_key.csv`: which sample each event is in. Reviewers do not open it.

The sheets show no keyword hits, classifier score or gate result. `label_sheet.csv` (100 random held-out events,
"disruption 1/0/X", never filled) is replaced by these sheets for E6; it is kept unchanged.

## 2. Labelling guide

Fill `label` with **yes** or **no**, and `basis` with **article** or **url_only**.

**RELEVANT (yes)** = an event that disrupts or threatens port operations, shipping or a maritime trade route:

- port closures or congestion;
- strikes by dock, port or shipping workers;
- attacks on or seizures of ships;
- canal or strait blockages;
- groundings or collisions that block traffic;
- extreme weather hitting a port or route;
- sanctions or blockades that stop shipping.

**NOT RELEVANT (no)** = news that only mentions a port city or a ship, for example:

- crime in Port Harcourt;
- illness on a cruise ship with no effect on a port;
- anniversaries such as Pearl Harbor;
- the Panama Papers;
- general diplomacy or trade policy with no disruption;
- opinion pieces.

Rules:

- Read the headline; open the article if the headline is unclear or empty. basis = article if you read the headline
  or article, url_only if neither could be read.
- **Label independently. Do not discuss any event until both sheets are complete.** Disagreements are settled
  afterwards by discussion and recorded in the `adjudicated` column of the key file.
- Do not change `event_id`, `url` or `port`, and do not sort or delete rows.

## 3. How the numbers are computed

Notation: N = held-out events; K = held-out events that pass the keyword filter (N_K of them); U = the rest
(N_U = N - N_K). The random sample has r_K events in K and r_U in U. The keyword-stratum sample is the keyword
sample plus the random sample's K events (100 + r_K events, all drawn at random from K); the U-stratum sample is the
random sample's U events. Stratum weight W_h = N_h / n_h (events in the stratum ÷ labelled events from it).

1. **Label reliability first:** Cohen's kappa (Cohen 1960) between the two reviewers on all 200 events, and raw
   agreement. Then the agreed labels: events where both agree, plus adjudicated events.

2. **Three arms scored, each with the same metrics and intervals** (fixed in advance):
   - **Gate alone:** gate action PROCEED (`agents/confidence.py`, score >= 0.60).
   - **Relevance alone:** keyword hit AND classifier score >= 0.5.
   - **Relevance + gate:** keyword hit AND classifier score >= 0.5 AND gate PROCEED.
   - Sensitivity: relevance alone and relevance + gate with classifier thresholds 0.3 and 0.7.

   *Why three arms (added 8 Dec 2026, after the samples were drawn but before any label was entered):* on the
   development set the gate keeps only 50 of the 4,080 classifier-relevant events, and only 103 of its 13,272
   passing events have a shipping keyword (`experiments/results/relevance_counts.json.gz`). The two stages barely
   overlap, so relevance + gate alone could hide what each stage does; relevance alone is scored too. This was seen
   before labelling. **The gate thresholds (0.35 / 0.60) are NOT changed.**

3. **Precision (the main detection number), from both samples:**
   P = Σ_h W_h·TP_h / Σ_h W_h·PP_h, over the strata h = K, U, where PP_h = labelled events in stratum h the detector
   marks positive and TP_h = those labelled relevant.
   - Relevance alone and relevance + gate only mark keyword events positive (PP_U = 0), so their precision is the
     plain share of relevant events among their positives in the keyword-stratum sample; 95% Wilson interval.
   - Gate alone marks events in both strata positive, so the two strata are combined with their weights; 95%
     interval from a stratified bootstrap (resampling within each stratum's labelled events, 10,000 draws, seed 42,
     percentile interval).

4. **Recall: only a weighted estimate from the random sample, always with its 95% interval.**
   Every event in a simple random sample has the same weight (N / 100), so the weighted estimate equals the share of
   the random sample's relevant events that the detector marks positive. 95% Wilson interval. If the random sample
   has few relevant events the interval is very wide; it is reported as it is (Tanisha, 8 Dec 2026). If it has no
   relevant event, recall is reported as "not estimable (0 relevant events in the random sample)".

5. **Recall within keyword-matched events (conditional on the keyword filter):** the share of the relevant events in
   the keyword sample that the classifier keeps (score >= 0.5; also at 0.3 and 0.7); 95% Wilson interval. This is
   NOT the overall recall: relevant events without a keyword are missed by design and are not counted here.

6. **F1** = 2PR / (P + R) from the point estimates in 3 and 4; 95% interval from the same stratified bootstrap.

7. **Prevalence:** the share of relevant events in the random sample, with a 95% Wilson interval.

All results are written by `experiments/labelling_kit.py` with `purpose='final_evaluation'`; the held-out set is
used for nothing else.

References: Yin, Hay and Roth (2019), "Benchmarking Zero-shot Text Classification", EMNLP (the classifier);
Cohen (1960), "A coefficient of agreement for nominal scales" (kappa); Wilson (1927) (score interval).
