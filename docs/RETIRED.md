# Retired figures

These numbers were produced by the old code. They are kept in the repo so nothing is hidden,
but **they must not be reported** in the paper, the dashboard or a presentation.

| Figure | Where it appears | Why it is retired |
|---|---|---|
| Rerouting F1 **0.974** (precision 0.95, recall 1.0, accuracy 0.967) | `experiments/results/formal_evaluation.json`, `experiments/formal_evaluation.py`, `generate_graphs.py` (fallback) | **Circular.** The "ground truth" `decision_reroute` was written by `enrich_gdelt.py` as `severity in ['critical','high']`, and the pipeline decides with the same rule. It measures the rule against itself. |
| F1 0.967 / baseline 0.812 / "port accuracy 90%" | old `dev_dashboard/src/pages/Evaluation.jsx` (removed in Stage 1) | Typed in by hand. They do not even match the result files (which say F1 0.974 and plan correctness 0.467). |
| Rule-baseline F1 0.857 | `experiments/results/brintrup_baseline.json` | Same circular labels. |
| Cost per analysis **$0.0009** | `formal_evaluation.json`, `brintrup_baseline.json`, both scripts, `generate_graphs.py` | **ASSUMPTION, not measured:** 1,500 tokens × 4 calls × $0.15 per million tokens. |
| Cost per analysis $0.0006, "99.9% savings", "1,000× faster" | old `Evaluation.jsx` (removed) | Typed in by hand, no basis. |
| Comparison with Brintrup/AlMahri 2026 (F1 0.962–0.991, $0.0836, 229.8 s) | `brintrup_baseline.json`, `formal_evaluation.json` | Preprint (arXiv:2601.09680): disclosed reference only, never evidence (BUILD_PLAN section 2). |
| Confidence 91% / 82% / 71% (and 93/88/84/92% on the dashboard) | old orchestrator and dashboard; still in the dataset column `decision_confidence` | Fixed by severity, not calculated. Replaced by the signal gate (`agents/confidence.py`). |

## LEGACY result files (marked 29 Nov 2026)

These files in `experiments/results/` were written by the old scripts and are kept unchanged (nothing deleted).
They are **LEGACY**: produced by old code, before the PortWatch capacities, the fair evaluator and the calibration,
and they must not be reported. The scripts now write to `experiments/runs/` (git-ignored), like every other
experiment, so running them no longer changes these files.

| LEGACY file | Written by |
|---|---|
| `experiments/results/brintrup_baseline.json` | `experiments/brintrup_baseline.py` |
| `experiments/results/formal_evaluation.json` | `experiments/formal_evaluation.py` |
| `experiments/results/live_proof.json` | `experiments/live_demo.py` |
| `experiments/results/paper_comparison.json` | `experiments/paper_scenarios.py` |
| `experiments/results/parametric_evaluation.json` | `experiments/parametric_evaluation.py` |
| `experiments/results/graphs/parametric_fig1_divergence_curve.png`, `parametric_fig2_saturation_heatmap.png`, `parametric_fig3_financial_cost.png` | `experiments/parametric_evaluation.py` |

| `experiments/results/graphs/chart1_f1_comparison.png`, `chart2_response_time.png`, `chart3_carbon_penalty.png`, `chart4_feature_matrix.png` | `generate_graphs.py` (shows the retired F1 and cost figures above) |
| `experiments/results/graphs/fig5_system_architecture.png`, `fig6_bpr_congestion_curve.png`, `fig7_confidence_zones.png`, `fig8_agent_pipeline.png` | `generate_paper_figures.py` (old BPR, gate and pipeline figures) |

`generate_graphs.py` and `generate_paper_figures.py` also write to `experiments/runs/graphs/` now (29 Nov 2026), so no
script changes a tracked file. The paper figures will come from the new results (planned `make_figures.py`).

## What replaces them

- **Detection accuracy:** 100 held-out events labelled by two reviewers (Tanisha and Mirza); Cohen's kappa for label
  reliability, then precision, recall and F1 of the gate against those labels (Stage 2-3, `experiments/labelling_kit.py`).
- **Cost per analysis:** measured token counts from `llm_usage` in every run result
  (`agents/llm_utils.py`, `USAGE`), multiplied by a dated, cited Groq price.
- **Comparison with published systems:** peer-reviewed C1-C4 in `experiments/published_comparison.py` (Stage 2-3).

Each retired result file carries a `_status` block saying the same thing.
