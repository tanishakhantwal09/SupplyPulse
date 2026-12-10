"""Every paper figure and table, generated ONLY from promoted files in experiments/results/ (no experiment is rerun).

Paper (IEEE, 6-8 pages): Figures 1-4 and Tables I-IV below (I scenario sweep, II LLM vs code, III case studies,
IV detection placeholder); the system architecture diagram is drawn by hand and is not generated here. Text for the
paper body: the Sun et al. (2026) voyage-level check. Supplementary (repository only, not counted in the paper's
tables): the full gap-ablation table and a one-paragraph text summary of it.

Each output is named with the commit of the promoted result(s) it comes from (several commits joined by "-"), never
with the commit make_figures runs at: outputs without one source result (captions.md, the detection placeholder)
carry no commit. The build commit is recorded only in MANIFEST.json, which lists every output with its source files,
their commits and SHA-256s. After writing, the build removes files in the output folder that match GENERATED_NAMES
(names this script produces or produced) and are not in the new manifest; any other file is never touched. Refuses
to run on a dirty tree (results must be traceable).

Style: IEEE single-column width (3.5 in), 8 pt serif, grayscale (markers, hatching, gray levels), no titles inside
images. Figures as PDF (for the paper; git-ignored, as PDFs are never committed) and PNG at 300 dpi (committed
preview); tables as LaTeX (booktabs).

Run:  python3 -m experiments.make_figures
"""
import argparse
import gzip
import hashlib
import json
import random
import re
import statistics
from datetime import date

from experiments import archive_raw, common

OUT_DIR = common.ROOT / "experiments" / "figures"
RESULTS = common.RESULTS_DIR
WIDTH_IN = 3.5          # IEEE single column
FONT_PT = 8

STRATEGIES = ["capped_user_equilibrium", "capped_system_optimal", "system_optimal", "user_equilibrium",
              "bpr_no_split", "free_capacity_split", "score_no_bpr", "nearest"]
LABELS = {"capped_user_equilibrium": "SupplyPulse (capped UE)", "capped_system_optimal": "Capped SO",
          "system_optimal": "Uncapped SO", "user_equilibrium": "Uncapped UE", "bpr_no_split": "BPR, no split",
          "free_capacity_split": "Free-capacity split", "score_no_bpr": "Score, no BPR", "nearest": "Nearest port"}
TEXT_LABELS = {"capped_user_equilibrium": "SupplyPulse", "capped_system_optimal": "the capped system optimum",
               "system_optimal": "the uncapped system optimum", "user_equilibrium": "the uncapped user equilibrium",
               "bpr_no_split": "BPR without split", "free_capacity_split": "the free-capacity split",
               "score_no_bpr": "score without BPR", "nearest": "the nearest port"}
MARKERS = {"capped_user_equilibrium": "*", "capped_system_optimal": "x", "system_optimal": "^",
           "user_equilibrium": "v", "bpr_no_split": "s", "free_capacity_split": "D", "score_no_bpr": "P",
           "nearest": "o"}

# Case-study verdicts: fixed by hand from docs/EXPERIMENTS.md, "Case studies: verdict definitions" (fixed 9 Dec 2026)
# and the "five-event summary" table; the files hold the comparisons, not the verdict words. A test checks that each
# keyword equals the bold verdict in that table. (keyword in EXPERIMENTS, label printed in Table III)
VERDICTS = {"E1": ("bracketed", "bracketed"), "E2": ("not supported", "not supported"),
            "E5": ("direction only with true duration", "direction only with true duration"),
            "E3": ("supports", "supports (indicative)"), "E4": ("not assessable", "not assessable")}
CASE_ORDER = ["E1", "E2", "E5", "E3", "E4"]
SHORT_NAMES = {"E1": "E1 Ever Given (Suez)", "E2": "E2 Yantian", "E5": "E5 Red Sea", "E3": "E3 Shanghai",
               "E4": "E4 Panama drought"}
# Observed waiting share where it is fixed by the protocol rather than measured (EXPERIMENTS verdict definitions):
# E5 = 0 (no reopening, no queue: the missing transits did not wait); E4 = not measured (no bypass node, no backlog).
OBSERVED_BY_PROTOCOL = {"E5": "0 (divert)", "E4": "not measured"}
PANAMA_RUN = ("P049-low-31-12-2020", 1, "llm_tool")
UE = "capped_user_equilibrium"


# ── sources ───────────────────────────────────────────────────────────────────────────────────────────────────
class Sources:
    """Loads promoted files and remembers each one's commit and SHA-256 for the manifest."""

    def __init__(self, results_dir=RESULTS):
        self.dir, self.used = results_dir, {}

    def load(self, name):
        path = self.dir / name
        raw = path.read_bytes()
        data = json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)
        cfg = data.get("config", {})
        if cfg.get("git_dirty") is not False:
            raise SystemExit(f"{name}: not from a clean commit (git_dirty {cfg.get('git_dirty')!r})")
        self.used[name] = {"commit": cfg.get("git_commit"), "sha256": hashlib.sha256(raw).hexdigest()}
        return data["results"], (cfg.get("git_commit") or "")[:7]

    def raw_archive(self, fname):
        bad = archive_raw.verify(self.dir / "raw")
        if bad:
            raise SystemExit(f"raw archive does not match its manifest: {bad}")
        raw = (self.dir / "raw" / fname).read_bytes()
        self.used[f"raw/{fname}"] = {"commit": None, "sha256": hashlib.sha256(raw).hexdigest()}
        return [json.loads(line) for line in gzip.decompress(raw).decode("utf-8").splitlines() if line.strip()]


def tag(*commits):
    return "-".join(dict.fromkeys(c for c in commits if c))


# Names this script produces or has produced (output names carry source-result commits). Only files matching these
# exactly may be removed as stale; hand-made files (e.g. the architecture diagram) never match.
_C = r"[0-9a-f]{7}(?:-[0-9a-f]{7})*"
GENERATED_NAMES = re.compile(
    rf"^(?:(?:fig1_scenario_sweep|fig2_price_of_anarchy|fig3_relevance_funnel|fig4_llm_vs_code)_{_C}\.(?:pdf|png)"
    rf"|(?:table1_scenario_sweep|table1_llm_vs_code|table2_llm_vs_code|table2_case_studies|table3_case_studies"
    rf"|table3_sun_validation|tableS1_gap_ablation)_{_C}\.tex"
    rf"|table4_detection_placeholder(?:_{_C})?\.tex"
    rf"|(?:gap_ablation_text|sun_validation_text)_{_C}\.md"
    rf"|captions(?:_{_C})?\.md)$")


def remove_stale(out_dir, keep):
    """Delete generated outputs (GENERATED_NAMES) that are not in the current manifest; returns their names."""
    removed = []
    for f in sorted(out_dir.iterdir()):
        if f.is_file() and f.name not in keep and f.name != "MANIFEST.json" and GENERATED_NAMES.match(f.name):
            f.unlink()
            removed.append(f.name)
    return removed


# ── formatting ────────────────────────────────────────────────────────────────────────────────────────────────
def f3(x, sign=False):
    if x is None:
        return "--"
    return (f"{x:+.3f}" if sign else f"{x:.3f}").replace("-", "$-$")


def ci(stat, sign=False):
    lo, hi = stat["ci95"]
    return f"{f3(stat['mean'], sign)} [{f3(lo, sign)}, {f3(hi, sign)}]"


def tex_escape(s):
    for a, b in (("&", r"\&"), ("%", r"\%"), ("_", r"\_"), ("#", r"\#")):
        s = s.replace(a, b)
    return s


def tabular(spec, columns, rows, group_header=()):
    """booktabs tabular; group_header: raw lines (e.g. multicolumn + cmidrule) above the column names."""
    lines = [rf"\begin{{tabular}}{{{spec}}}", r"\toprule", *group_header, " & ".join(columns) + r" \\", r"\midrule"]
    lines += [" & ".join(r) + r" \\" for r in rows]
    return lines + [r"\bottomrule", r"\end{tabular}"]


def tex_table(columns, rows, spec, note=None, wide=False, label="", group_header=(), extra=()):
    env = "table*" if wide else "table"
    lines = [f"% generated by experiments/make_figures.py; do not edit by hand", rf"\begin{{{env}}}[t]",
             r"\centering", r"\footnotesize", *tabular(spec, columns, rows, group_header), *extra]
    if note:
        width = r"\textwidth" if wide else r"\columnwidth"
        lines.append(rf"\par\smallskip\parbox{{{width}}}{{\scriptsize {note}}}")
    lines += [rf"\label{{{label}}}" if label else "", rf"\end{{{env}}}", ""]
    return "\n".join(x for x in lines if x != "")


# ── matplotlib ────────────────────────────────────────────────────────────────────────────────────────────────
def plt_setup():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams.update({
        "font.family": "serif", "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
        "mathtext.fontset": "stix", "font.size": FONT_PT, "axes.labelsize": FONT_PT, "xtick.labelsize": FONT_PT - 1,
        "ytick.labelsize": FONT_PT - 1, "legend.fontsize": FONT_PT - 1, "axes.linewidth": 0.6,
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "lines.linewidth": 0.8, "pdf.fonttype": 42,
        "ps.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 300,
        "axes.prop_cycle": matplotlib.cycler(color=["black"])})
    return plt


def save(fig, out_dir, stem):
    paths = []
    for ext, meta in (("pdf", {"CreationDate": None, "ModDate": None}), ("png", {"Software": None})):
        p = out_dir / f"{stem}.{ext}"
        fig.savefig(p, bbox_inches="tight", pad_inches=0.02, metadata=meta)
        paths.append(p)
    return paths


# ── Figure 1: scenario sweep ──────────────────────────────────────────────────────────────────────────────────
# One short phrase per strategy that the paper does not define elsewhere (gap_ablation.py docstring).
STRATEGY_PHRASES = {"bpr_no_split": "all ships to the one port with the best score using congested (BPR) travel time",
                    "score_no_bpr": "all ships to the one port with the best score using sailing time only"}


def headline_sentence(sweep):
    """The sweep's headline in the agreed wording (10 Dec 2026): never "fastest". Raises if the data no longer
    support any part of it, so the text cannot go stale silently."""
    allp, nofb = sweep["summary"]["equal_weights"], sweep["summary_without_fallback_ports"]["equal_weights"]
    ue, so, uso = (allp[k] for k in (UE, "capped_system_optimal", "system_optimal"))
    n_all, n_fb = sweep["scenarios"], len(sweep["fallback"]["ports"])
    n_nofb = n_all - sweep["fallback"]["scenarios"]
    if not (ue["planned_overload_share"] == 0 and abs(ue["travel_time_days"] - so["travel_time_days"]) < 0.01
            and uso["travel_time_days"] < ue["travel_time_days"]
            and nofb["system_optimal"]["travel_time_days"] > nofb[UE]["travel_time_days"]):
        raise SystemExit("headline sentence no longer matches the sweep: rewrite it")
    return (f"Across all {n_all} port scenarios, SupplyPulse plans zero overload at the travel time of the "
            f"capacity-constrained optimum (within 0.01 d); the uncapped optimum is "
            f"{ue['travel_time_days'] - uso['travel_time_days']:.3f} d faster only by sending "
            f"{uso['planned_overload_share']:.0%} of ships above capacity. Without the {n_fb} fallback ports "
            f"({n_nofb} scenarios), the uncapped optimum is slower than SupplyPulse "
            f"({nofb['system_optimal']['travel_time_days']:.3f} vs {nofb[UE]['travel_time_days']:.3f} d).")


def fig_sweep(plt, sweep, out_dir, commit):
    allp, nofb = sweep["summary"]["equal_weights"], sweep["summary_without_fallback_ports"]["equal_weights"]
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 2.2))
    handles = []
    for s in STRATEGIES:
        if s == "capped_system_optimal":          # same point as SupplyPulse: annotated, not drawn
            continue
        a, b = allp[s], nofb[s]
        big = s == UE
        ax.plot([a["planned_overload_share"], b["planned_overload_share"]], [a["travel_time_days"],
                b["travel_time_days"]], color="0.75", lw=0.5, zorder=1)
        kw = dict(marker=MARKERS[s], ms=9 if big else 4.5, ls="none", zorder=3 if big else 2)
        ax.plot(a["planned_overload_share"], a["travel_time_days"], color="black", **kw)
        ax.plot(b["planned_overload_share"], b["travel_time_days"], color="0.55", **kw)
        handles.append(Line2D([], [], color="black", marker=MARKERS[s], ls="none", ms=6 if big else 4,
                              label=LABELS[s]))
    ue = allp[UE]
    ax.annotate("Capped SO (same point)", xy=(ue["planned_overload_share"] + 0.022, ue["travel_time_days"]),
                xytext=(0.06, ue["travel_time_days"]), fontsize=FONT_PT - 1.5, va="center",
                arrowprops=dict(arrowstyle="-", lw=0.5, color="black", shrinkA=1, shrinkB=0))
    ax.set_xlabel("Planned overload share (ships sent above capacity)")
    ax.set_ylabel("Mean travel time (days)")
    ax.set_xlim(-0.03, 0.62)
    ax.grid(True, color="0.9", lw=0.4)
    n_all, n_nofb = sweep["scenarios"], sweep["scenarios"] - sweep["fallback"]["scenarios"]
    handles += [Patch(color="black", label=f"All {n_all} scenarios"),
                Patch(color="0.55", label=f"{n_nofb} without fallback ports")]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.45, -0.22), ncol=2, frameon=False,
              handletextpad=0.3, columnspacing=1.0, labelspacing=0.3, fontsize=FONT_PT - 1)
    stem = f"fig1_scenario_sweep_{commit}"
    paths = save(fig, out_dir, stem)
    plt.close(fig)
    so, uso, near = allp["capped_system_optimal"], allp["system_optimal"], allp["nearest"]
    caption = (
        f"Planned overload share against mean travel time for eight allocation strategies over the {sweep['scenarios']}-"
        f"scenario sweep ({sweep['ports']} cargo ports $\\times$ closure shares "
        f"{'/'.join(str(x) for x in sweep['closure_shares'])} $\\times$ expected durations "
        f"{'/'.join(str(int(x)) for x in sweep['durations_hours'])} h; every scenario weighted equally). Black: all "
        f"{n_all} scenarios; gray: the {n_nofb} scenarios without the {len(sweep['fallback']['ports'])} fallback "
        f"ports (fewer than three cargo ports within 1,500 nm). BPR, no split: "
        f"{STRATEGY_PHRASES['bpr_no_split']}; score, no BPR: {STRATEGY_PHRASES['score_no_bpr']}. "
        f"SupplyPulse (capped user equilibrium) plans no overload and has a mean travel time of "
        f"{ue['travel_time_days']:.3f} d ({nofb[UE]['travel_time_days']:.3f} d without fallback ports); the capped "
        f"system optimum lies on the same point ({so['travel_time_days']:.3f} d). " + headline_sentence(sweep) +
        f" The nearest port overloads {near['planned_overload_share']:.0%} at {near['travel_time_days']:.3f} d."
    ).replace("%", "\\%")
    return paths, caption


# ── Table I: scenario sweep summary (headline result) ─────────────────────────────────────────────────────────
TABLE_ORDER = ["capped_user_equilibrium", "capped_system_optimal", "system_optimal", "user_equilibrium",
               "free_capacity_split", "bpr_no_split", "score_no_bpr", "nearest"]


def sweep_rows(sweep):
    """Port block: (planned overload, queued at ports, travel time) for all and without fallback ports; canal block:
    (travel time, waiting share). Equal weights, as in Fig. 1."""
    allp, nofb = sweep["summary"]["equal_weights"], sweep["summary_without_fallback_ports"]["equal_weights"]
    cs = sweep["canals_and_straits"]
    ports = {k: tuple((m[k]["planned_overload_share"], m[k]["queued_at_ports_share"], m[k]["travel_time_days"])
                      for m in (allp, nofb)) for k in TABLE_ORDER}
    canals = {k: (cs["summary_equal_weights"][k]["travel_time_days"], cs["wait_share"][k]) for k in TABLE_ORDER}
    return ports, canals


# Short citations for Table I's footnote. Every source was checked on 10 Dec 2026 (where: docs/EXPERIMENTS.md,
# "Baseline sources"); "constructed ablation" = no verifiable published source.
BASELINE_SOURCES = {
    "user_equilibrium": "Wardrop (1952, p. 345), Beckmann et al. (1955, Ch. 3)",
    "system_optimal": "Wardrop (1952, p. 345), Beckmann et al. (1955, Ch. 4)",
    "capped_system_optimal": "Correa et al. (2004)",
    "bpr_no_split": "constructed ablation (port time: Bureau of Public Roads 1964; $\\alpha$ 0.15, $\\beta$ 4 as in "
                    "Sheffi 1985, p. 358, eq. 13.20)",
    "score_no_bpr": "constructed ablation",
    "free_capacity_split": "constructed ablation",
    "nearest": "constructed ablation",
}


def p_text(p):
    return "--" if p is None else ("$<$0.001" if p < 0.001 else f"{p:.3f}")


def significance_rows(sig):
    """Per baseline: travel-time difference mean [95% CI] and port-level Wilcoxon p, for both subsets."""
    rows = []
    for k in TABLE_ORDER[1:]:
        cells = [tex_escape(LABELS[k])]
        for sub in ("all", "without_fallback_ports"):
            c = sig["subsets"][sub]["comparisons"][k]["travel_time_days"]
            lo, hi = c["ci95_cluster_bootstrap"]
            f4 = lambda x: f"{x:+.4f}".replace("-", "$-$")
            cells += [f"{f4(c['mean'])} [{f4(lo)}, {f4(hi)}]",
                      p_text(c["wilcoxon_port_level"]["p_value"])]
        rows.append(cells)
    return rows


def capped_so_sentence(sig):
    """Agreed wording (10 Dec 2026); refused if the data no longer give about 2 minutes and p < 0.05 in both subsets."""
    c = [sig["subsets"][s]["comparisons"]["capped_system_optimal"]["travel_time_days"] for s in sig["subsets"]]
    if not all(round(abs(x["mean"]) * 24 * 60) == 2 and x["wilcoxon_port_level"]["p_value"] < 0.05 for x in c):
        raise SystemExit("capped-SO sentence no longer matches the significance result: rewrite it")
    return ("SupplyPulse vs capped SO differs by about 2 minutes per ship: statistically detectable but practically "
            "negligible; it arises because SO minimises the planning model's cost while all strategies are scored "
            "by the separate fair evaluator.")


def table_sweep(sweep, sig, out_dir, commit):
    ports, canals = sweep_rows(sweep)
    n_all, n_nofb = sweep["scenarios"], sweep["scenarios"] - sweep["fallback"]["scenarios"]
    cs = sweep["canals_and_straits"]
    n_canal = cs["scenarios"]
    canal_names = sorted({r["port"] for r in cs["cases"]})
    best = lambda i, j: min(v[i][j] for v in ports.values())
    bold = lambda x, b, fmt: (rf"\textbf{{{fmt(x)}}}" if abs(x - b) < 5e-4 else fmt(x))
    f = lambda x: f"{x:.3f}"
    rows = []
    for k in TABLE_ORDER:
        cells = [tex_escape(LABELS[k])]
        for i in (0, 1):
            po, qp, tt = ports[k][i]
            cells += [bold(po, best(i, 0), f), bold(qp, best(i, 1), f), bold(tt, best(i, 2), f)]
        rows.append(cells)
    head = [r" & \multicolumn{3}{c}{All " + str(n_all) + r" port scenarios} & \multicolumn{3}{c}{" + str(n_nofb) +
            r" without fallback ports} \\", r"\cmidrule(lr){2-4}\cmidrule(lr){5-7}"]
    cols = ["Strategy"] + ["Planned overload", "Queued at ports", "Travel time (d)"] * 2
    best_c = min(v[0] for v in canals.values())
    canal_rows = [[tex_escape(LABELS[k]), bold(canals[k][0], best_c, f), f(canals[k][1])] for k in TABLE_ORDER]
    canal_head = [r"\multicolumn{3}{l}{" + f"{n_canal} canal and strait scenarios ({', '.join(canal_names)})" +
                  r"} \\", r"\cmidrule(lr){1-3}"]
    sig_head = [r"\multicolumn{5}{l}{SupplyPulse minus baseline, travel time per scenario (d)} \\",
                r" & \multicolumn{2}{c}{All " + str(n_all) + r"} & \multicolumn{2}{c}{" + str(n_nofb) + r"} \\",
                r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}"]
    sig_cols = ["Baseline", "Mean [95\\% CI]", "$p$", "Mean [95\\% CI]", "$p$"]
    extra = [r"\par\medskip", *tabular("lcc", ["Strategy", "Travel time (d)", "Waiting share"], canal_rows,
                                          canal_head),
             r"\par\medskip", *tabular("lcccc", sig_cols, significance_rows(sig), sig_head)]
    over_p = max(sub["comparisons"][k]["planned_overload_share"]["wilcoxon_port_level"]["p_value"]
                 for sub in sig["subsets"].values() for k in TABLE_ORDER[2:])
    note = (f"Equal weight per scenario. Port scenarios: {sweep['ports']} cargo ports $\\times$ closure shares "
            f"{'/'.join(str(x) for x in sweep['closure_shares'])} $\\times$ expected durations "
            f"{'/'.join(str(int(x)) for x in sweep['durations_hours'])} h; fallback ports have fewer than three cargo "
            f"ports within 1,500 nm. Planned overload: share of ships the plan sends above a port's capacity; queued at "
            f"ports: share of ships that wait at a receiving port; travel time: sailing plus port time plus waiting, "
            f"mean over all ships. Canal scenarios: the same closure shares and durations; ships may wait for the "
            f"reopening (waiting share: share of ships that wait at the canal; ports have no canal waiting). Nearest "
            f"port, score without BPR and BPR without split send every ship to wait. Bold: lowest in the column. "
            f"Lower block: paired differences, descriptive over this fixed grid; 95\\% CI by cluster bootstrap "
            f"(ports resampled with all their scenarios, 10,000 resamples, seed 42); $p$: two-sided Wilcoxon "
            f"signed-rank test on port-level mean differences ({sweep['ports']} and "
            f"{sig['subsets']['without_fallback_ports']['n_ports']} ports; ports with zero difference dropped), no "
            f"multiple-comparison correction. Planned overload: SupplyPulse's is 0 in every scenario, so its "
            f"difference is minus the baseline's (upper block); port-level $p \\le$ {over_p:.3f} for every baseline "
            f"that overloads, in both subsets (capped SO never overloads). " + capped_so_sentence(sig) +
            " Sources: "
            + "; ".join(f"{tex_escape(LABELS[k])}: {BASELINE_SOURCES[k]}" for k in TABLE_ORDER[1:]) + ".")
    text = tex_table(cols, rows, "l" + "c" * 6, note, wide=True, label="tab:sweep", group_header=head, extra=extra)
    path = out_dir / f"table1_scenario_sweep_{commit}.tex"
    path.write_text(text)
    ue, so = ports[UE][0], ports["capped_system_optimal"][0]
    caption = (
        f"Scenario sweep, eight allocation strategies: planned overload, share of ships queued at ports and mean "
        f"travel time over the {n_all} port-closure scenarios and the {n_nofb} without fallback ports (upper "
        f"block), and mean travel time and waiting share over the {n_canal} canal and strait closure scenarios "
        f"(lower block). " + headline_sentence(sweep) + f" On canals the capped system optimum is faster "
        f"({canals['capped_system_optimal'][0]:.3f} vs {canals[UE][0]:.3f} d; Fig. 2).").replace("%", "\\%")
    return [path], caption


# ── Figure 2: price of anarchy ────────────────────────────────────────────────────────────────────────────────
def canal_wait_share_by_duration(sweep, strategy):
    from experiments.scenario_sweep import wait_share
    rows = sweep["canals_and_straits"]["cases"]
    hours = sorted({r["duration_hours"] for r in rows}, reverse=True)
    return {h: statistics.mean(wait_share(r, strategy) for r in rows if r["duration_hours"] == h) for h in hours}


def fig_poa(plt, sweep, out_dir, commit):
    poa = sweep["price_of_anarchy"]
    durs = sorted(poa["canal_by_duration_hours"], key=float, reverse=True)
    cats = [("Ports", poa["port_events"]), ("Canals", poa["canal_events"])] + \
           [(f"{float(h):.0f} h", poa["canal_by_duration_hours"][h]) for h in durs]
    pct = [(v["ratio"] - 1) * 100 for _, v in cats]
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 1.9))
    x = list(range(len(cats)))
    styles = [dict(color="white", hatch=""), dict(color="0.45", hatch="")] + \
             [dict(color="0.82", hatch="////")] * len(durs)
    top = max(pct)
    for i, (p, st) in enumerate(zip(pct, styles)):
        ax.bar(i, p, width=0.62, color=st["color"], edgecolor="black", linewidth=0.6, hatch=st["hatch"])
        label = f"{p:+.2f}%" if abs(p) < 0.1 else f"{p:+.1f}%"
        ax.text(i, max(p, 0) + top * 0.03, label.replace("-", "\u2212"), ha="center", va="bottom",
                fontsize=FONT_PT - 1.5)
    ax.axhline(0, color="black", lw=0.6)
    ax.set_xticks(x, [f"{c[0]}\nn={c[1]['n']}" for c in cats])
    ax.set_ylim(min(0, min(pct)) - top * 0.04, top * 1.3)
    ax.set_ylabel("% slower than capped SO\n(mean travel time)")
    ax.text((2 + len(cats) - 1) / 2, top * 1.27, "canals by expected duration", ha="center", va="top",
            fontsize=FONT_PT - 1.5)
    stem = f"fig2_price_of_anarchy_{commit}"
    paths = save(fig, out_dir, stem)
    plt.close(fig)
    cs = sweep["canals_and_straits"]
    se = cs["self_enforcement"]
    w_ue, w_so = canal_wait_share_by_duration(sweep, UE), canal_wait_share_by_duration(sweep, "capped_system_optimal")
    ws = lambda w: " / ".join(f"{w[h]:.2f}" for h in w)
    hrs = " / ".join(f"{h:.0f}" for h in w_ue)
    pe, ce = poa["port_events"], poa["canal_events"]
    caption = (
        f"Price of anarchy in the sweep: how much slower SupplyPulse (capped user equilibrium) is than the capped "
        f"system optimum (SO), in % of mean travel time, for the {pe['n']} port scenarios, the {ce['n']} canal and "
        f"strait scenarios (Suez, Malacca, Panama), and the canal scenarios by expected duration (n = scenarios per "
        f"bar). On ports the two plans give the same travel time ({f"{pe['ratio'] - 1:+.2%}".replace("-", "$-$")}; "
        f"{pe['supplypulse_travel_days']:.3f} vs {pe['capped_so_travel_days']:.3f}"
        f" d); on canals the equilibrium is {ce['ratio'] - 1:.1%} slower ({ce['supplypulse_travel_days']:.3f} vs "
        f"{ce['capped_so_travel_days']:.3f} d), because each ship weighs only its own wait. In exchange, the "
        f"equilibrium is self-enforcing: no ship SupplyPulse sends to a bypass would gain by waiting instead (share "
        f"{se[UE]['share_that_would_gain_by_waiting']:.0f}), whereas "
        f"{se['capped_system_optimal']['share_that_would_gain_by_waiting']:.0%} of the capped SO's bypass ships would "
        f"(mean gain {se['capped_system_optimal']['mean_gain_days']:.2f} d) and "
        f"{se['free_capacity_split']['share_that_would_gain_by_waiting']:.0%} of the free-capacity split's "
        f"({se['free_capacity_split']['mean_gain_days']:.2f} d). Share of canal ships that wait for the reopening, "
        f"by expected duration {hrs} h: SupplyPulse {ws(w_ue)}; capped SO {ws(w_so)} (overall "
        f"{cs['wait_share'][UE]:.3f} and {cs['wait_share']['capped_system_optimal']:.3f}).").replace("%", "\\%")
    return paths, caption, {"wait_share_by_duration": {"supplypulse": w_ue, "capped_so": w_so}}


# ── Figure 3: relevance funnel ────────────────────────────────────────────────────────────────────────────────
def funnel_counts(rel):
    c = rel["counts"]
    t = c["by_threshold"]["0.5"]
    return [("All news events (development set)", c["all"]), ("Keyword prefilter", c["after_keywords"]),
            ("Relevance classifier, threshold 0.5", t["after_classifier"]), ("Gate: PROCEED", t["after_gate"])]


def fig_funnel(plt, rel, out_dir, commit):
    steps = funnel_counts(rel)
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 1.45))
    y = list(range(len(steps)))[::-1]
    grays = ["0.85", "0.65", "0.45", "0.2"]
    total = steps[0][1]
    for yi, (name, n), g in zip(y, steps, grays):
        ax.barh(yi, n, height=0.62, color=g, edgecolor="black", linewidth=0.6)
        share = "" if n == total else f" ({n / total:.2%})"
        ax.text(n * 1.25, yi, f"{n:,}{share}", va="center", fontsize=FONT_PT - 1)
    ax.set_xscale("log")
    ax.set_xlim(10, total * 15)
    ax.set_yticks(y, [s[0] for s in steps])
    ax.set_xlabel("Events (log scale)")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    stem = f"fig3_relevance_funnel_{commit}"
    paths = save(fig, out_dir, stem)
    plt.close(fig)
    c = rel["counts"]
    caption = (
        f"Relevance funnel on the development set: {steps[0][1]:,} news events, {steps[1][1]:,} after the keyword "
        f"prefilter on the URL slug, {steps[2][1]:,} after the zero-shot relevance classifier (threshold 0.5, fixed "
        f"in advance), and {steps[3][1]:,} that the gate then passes (PROCEED). With the gate alone, "
        f"{c['gate_alone_proceed']:,} events pass. These {steps[3][1]} events are news events and are unrelated to "
        f"the 50 closure scenarios of the LLM-vs-code experiment (Fig. 4, Table II), which were sampled from the "
        f"development events by severity. Detection quality (precision, recall) is measured against human labels "
        f"(Table IV), not here.")
    return paths, caption


# ── Figure 4 and Table II: LLM vs code ─────────────────────────────────────────────────────────────────────────
def llm_runs(src):
    from experiments.llm_vs_code_decision import usable_records
    records = src.raw_archive("llm_vs_code_decision_runs.jsonl.gz")
    recs, _ = usable_records(records)
    return recs


def llm_differences(recs, llm):
    ref = llm["references"]["code_whole_ships"]["per_case_travel_time_days"]
    groups = {"LLM alone": [], "LLM + tool,\ntool called": [], "LLM + tool,\nnot called": []}
    for r in recs:
        if not r["valid"]:
            continue
        d = r["travel_time_days"] - ref[r["case_id"]]
        key = "LLM alone" if r["arm"] == "llm_alone" else (
            "LLM + tool,\ntool called" if r["tool_called"] else "LLM + tool,\nnot called")
        groups[key].append((d, (r["case_id"], r["repeat"], r["arm"])))
    return groups


def fig_llm(plt, recs, llm, out_dir, commit):
    groups = llm_differences(recs, llm)
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 1.75))
    rng = random.Random(common.SEED)
    names = list(groups)
    for i, name in enumerate(names):
        yi = len(names) - 1 - i
        ds = [d for d, _ in groups[name]]
        ys = [yi + rng.uniform(-0.22, 0.22) for _ in ds]
        ax.plot(ds, ys, ls="none", marker="o", ms=2.6, mfc="none", mec="black", mew=0.5)
        med = statistics.median(ds)
        ax.plot([med, med], [yi - 0.32, yi + 0.32], color="black", lw=1.4)
        ax.text(1.02, yi, f"n={len(ds)}", transform=ax.get_yaxis_transform(), va="center", fontsize=FONT_PT - 1.5)
    ax.axvline(0, color="0.5", lw=0.5, ls=":")
    ax.set_xscale("symlog", linthresh=0.01, linscale=0.6)
    ax.set_xlim(-0.03, 40)
    ax.set_xticks([-0.01, 0, 0.01, 0.1, 1, 10], ["$-$0.01", "0", "0.01", "0.1", "1", "10"])
    ax.set_yticks(range(len(names)), names[::-1])
    ax.set_xlabel("LLM minus code (whole ships), travel time per run (days, symlog)")
    ax.tick_params(axis="y", length=0)
    stem = f"fig4_llm_vs_code_{commit}"
    paths = save(fig, out_dir, stem)
    plt.close(fig)
    alone = [d for d, _ in groups["LLM alone"]]
    tool = [d for name in names[1:] for d, _ in groups[name]]
    worst = max((d, k) for name in names for d, k in groups[name])
    caption = (
        f"Travel-time difference of each valid LLM plan from the code's plan rounded to whole ships (fair evaluator, "
        f"same closure scenario), over 50 closure scenarios drawn from development events $\\times$ 2 repeats per arm "
        f"(not the 50 news events of Fig. 3). Bars: medians; points jittered vertically; the axis is linear within "
        f"$\\pm$0.01 d and logarithmic beyond. Medians: LLM alone {statistics.median(alone):.3f} d, LLM + tool "
        f"{statistics.median(tool):.3f} d. When the LLM called the solver it returned the solver's whole-ship plan "
        f"(all points at 0); the largest error, {worst[0]:+.1f} d, is one run that did not call it and diverted all "
        f"ships around Cape Horn for a 12 h Panama Canal closure.")
    return paths, caption


def table_llm(llm, out_dir, commit):
    a, t = llm["llm_alone"], llm["llm_tool"]
    row = lambda name, fa, ft: [name, fa(a), ft(t)]
    n = lambda arm: f" (n={arm['valid_runs']})"
    rows = [
        row("Invalid plans, all 100 runs", lambda x: ci(x["invalid_rate"]), lambda x: ci(x["invalid_rate"])),
        row("Truncated answers", lambda x: f"{x['invalid_reasons']['truncated']} of {x['runs']}",
            lambda x: f"{x['invalid_reasons']['truncated']} of {x['runs']}"),
        row("Same top port as code", lambda x: ci(x["vs_code"]["same_top_option"]),
            lambda x: ci(x["vs_code"]["same_top_option"])),
        row("Ship-share agreement, code", lambda x: ci(x["vs_code"]["share_overlap"]),
            lambda x: ci(x["vs_code"]["share_overlap"])),
        row("Ship-share agreement, code (whole)", lambda x: ci(x["vs_code_whole_ships"]["share_overlap"]),
            lambda x: ci(x["vs_code_whole_ships"]["share_overlap"])),
        row("Travel time minus code (d)", lambda x: ci(x["vs_code"]["travel_time_minus_ref_days"], True),
            lambda x: ci(x["vs_code"]["travel_time_minus_ref_days"], True)),
        row("Travel time minus code (whole) (d)",
            lambda x: ci(x["vs_code_whole_ships"]["travel_time_minus_ref_days"], True),
            lambda x: ci(x["vs_code_whole_ships"]["travel_time_minus_ref_days"], True)),
        row("Solver tool called", lambda x: "--", lambda x: ci(x["tool_call_rate"])),
        row("Same plan in both repeats", lambda x: f"{x['repeat_consistency']['same_plan']:.3f}",
            lambda x: f"{x['repeat_consistency']['same_plan']:.3f}"),
        row("Tokens per scenario-repeat", lambda x: f"{x['tokens']['per_case_repeat']:,.0f}",
            lambda x: f"{x['tokens']['per_case_repeat']:,.0f}"),
    ]
    cols = ["", f"LLM alone{n(a)}", f"LLM + tool{n(t)}"]
    note = ("Mean [95\\% CI]; CIs by case bootstrap (scenarios resampled with both repeats, 2,000 resamples). "
            "Agreement and travel time on valid plans only. Code: SupplyPulse's capped user equilibrium (0 tokens); "
            "code (whole): the same plan rounded to whole ships within each port's room, like for like with the "
            "LLM. Model gpt-oss-20b, temperature 0.1, low reasoning.")
    text = tex_table(cols, [[tex_escape(r[0]), r[1], r[2]] for r in rows], "lcc", note, label="tab:llm")
    path = out_dir / f"table2_llm_vs_code_{commit}.tex"
    path.write_text(text)
    vw = a["vs_code_whole_ships"]["travel_time_minus_ref_days"]
    caption = (
        f"LLM vs code on the routing decision: 50 closure scenarios drawn from development events, 2 repeats per LLM "
        f"arm (gpt-oss-20b). LLM alone against the code's whole-ship plan is not distinguishable on average "
        f"({f3(vw['mean'], True)} d, CI {f3(vw['ci95'][0], True)} to {f3(vw['ci95'][1], True)}, crosses 0), less consistent across "
        f"repeats, with occasional large errors. With the solver as a tool, the LLM called it in "
        f"{t['tool_call_rate']['mean']:.0%} of runs.").replace("%", "\\%")
    return [path], caption


# ── Table III: case studies ───────────────────────────────────────────────────────────────────────────────────
def canal_waiting_share(res, run):
    c = res["comparison"][run][UE]
    w = c["predicted_waiting_ships"]
    b = c["predicted_bypass_ships_per_day"] * res["runs"][run]["duration_hours"] / 24.0
    return w / (w + b) if w + b > 0 else None


def observed_waiting_share(res):
    obs = res["observed"]
    if "backlog_ships" not in obs or "bypass" not in obs:
        return None
    start, end = obs["bypass"]["shifted_window"]
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    bypass = obs["bypass"]["extra_per_day_shifted"] * days
    return obs["backlog_ships"] / (obs["backlog_ships"] + bypass)


def port_summary(res, run, baselines):
    """'all to X; rho r1 / r2, d1/n / d2/n' (one value per baseline)."""
    c = res["comparison"][run][UE]
    pred = c["predicted_extra_per_day"]
    total = sum(pred.values())
    top = max(pred, key=pred.get)
    one = f"all to {top.replace('Port of ', '')}; " if total and pred[top] / total >= 0.999 else ""
    cmps = [c[f"extra_vs_{b}"] for b in baselines]
    rho = " / ".join(f3(x["spearman"], True) for x in cmps)
    dirs = " / ".join(f"{sum(x['direction_agrees'].values())}/{len(x['direction_agrees'])}" for x in cmps)
    return f"{one}$\\rho$ {rho}; direction {dirs}"


def case_rows(cases):
    rows = []
    for e in CASE_ORDER:
        res = cases[e]
        ms = res["measured_closure_share"]
        prim = res["primary_baseline"]
        share = f"{ms[prim]:.2f}" if prim else f"{ms['28day']:.2f} / {ms['year_earlier']:.2f}"
        if res["kind"] == "canal":
            main = f"waiting {canal_waiting_share(res, 'main'):.3f}"
            pf = f"waiting {canal_waiting_share(res, 'perfect_foresight'):.3f}"
            stated = f"waiting {canal_waiting_share(res, 'stated_capacity'):.3f}"
            ow = observed_waiting_share(res)
            obs = f"{ow:.3f}" if ow is not None else OBSERVED_BY_PROTOCOL[e]
        else:
            bases = [prim] if prim else ["28day", "year_earlier"]
            main = port_summary(res, "main", bases)
            pf = port_summary(res, "perfect_foresight", bases)
            if pf == main:
                pf = "same as main"
            stated = "--"
            obs = "via $\\rho$"
        rows.append({"event": e, "name": SHORT_NAMES[e], "kind": res["kind"], "closure_share": share, "main": main,
                     "perfect_foresight": pf, "stated_capacity": stated, "observed": obs, "verdict": VERDICTS[e][1]})
    return rows


def e1_bracket(cases):
    """E1 observed waiting share and the two runs that bracket it (main, p95 capacity; stated capacity)."""
    e1 = cases["E1"]
    return (canal_waiting_share(e1, "main"), observed_waiting_share(e1), canal_waiting_share(e1, "stated_capacity"))


def table_cases(cases, out_dir, commit):
    rows = case_rows(cases)
    pfs = {e: canal_waiting_share(cases[e], "perfect_foresight_stated_capacity") for e in ("E1", "E5")}
    e1 = cases["E1"]
    cols = ["Event", "Type", "Closure share", "Main run (SupplyPulse)", "Perfect foresight", "Stated capacity",
            "Observed", "Verdict"]
    body = [[tex_escape(r["name"]), r["kind"], r["closure_share"], r["main"], r["perfect_foresight"],
             r["stated_capacity"], tex_escape(r["observed"]), tex_escape(r["verdict"])] for r in rows]
    note = ("Closure share: measured drop in calls or transits against the primary baseline (E3: 28-day / one year "
            f"earlier, no primary). E1's closure share {e1['measured_closure_share'][e1['primary_baseline']]:.2f} is "
            f"measured; its runs use {e1['model_closure_share']:.1f} (full closure). Canal events: waiting share = "
            "waiting ships $\\div$ (waiting + bypass ships); port events: Spearman $\\rho$ between predicted and "
            "observed extra calls per candidate port, and the number of candidate ports where the direction of "
            "change agrees (E3: against each baseline). Main run: the system's own inputs (expected duration 144 h, "
            "canal capacity p95 of daily transits); perfect foresight: the true duration; stated capacity: the main "
            "run with the canal's stated capacity instead of p95 (sensitivity; ports: --). E3 is indicative only (one "
            "port takes all flow); E4 is descriptive. With the true duration and the stated capacity together: E1 "
            f"waiting {pfs['E1']:.3f}, E5 waiting {pfs['E5']:.3f} (observed 0, divert).")
    text = tex_table(cols, body, "llllllll", note, wide=True, label="tab:cases")
    path = out_dir / f"table3_case_studies_{commit}.tex"
    path.write_text(text)
    lo, obs, hi = e1_bracket(cases)
    caption = ("Five historical disruptions compared with PortWatch observations (IMF PortWatch daily port calls and "
               "chokepoint transits). Verdicts follow definitions fixed before E3 and E4 were run. E1's observed "
               f"waiting share ({obs:.3f}) lies between the main run (p95 capacity, {lo:.3f}) and the "
               f"stated-capacity run ({hi:.3f}). In the Red Sea crisis (E5) the main run plans to wait, where ships "
               "diverted; with the true duration it reproduces the diversion.")
    return [path], caption, rows


# ── Text: Sun et al. (2026) validation (paper body, not a table) ─────────────────────────────────────────────
def sun_text(val, out_dir, commit):
    v, p = val["variants"][val["main_variant"]], val["published"]
    sg = v["singapore_gibraltar_nm"]
    text = (
        f"Voyage-level check against Sun et al. (2026) (`validation_sun2026.json`, commit {commit}, one constructed "
        f"Singapore-Rotterdam voyage, sea-path variant {val['main_variant']}). Our Cape-to-Suez distance ratio is "
        f"{sg['cape'] / sg['suez']:.2f} on the Singapore-Gibraltar leg against {p['vaca_singapore_algeciras_ratio']:.2f} "
        f"published for Singapore-Algeciras (Vaca-Cabrero et al. 2024, Table 4), and {v['distance_ratio']:.2f} to "
        f"Rotterdam. Our time ratio, {v['time_ratio_sun_speeds']:.2f} at Sun's speeds, counts sailing time only, "
        f"while Sun's {p['sun_round_trip_time_ratio']:.3f} is the round trip including port time (Table 10, 542 "
        f"measured voyages), so the two are not like for like. Without a speed term our CO2 ratio equals the distance "
        f"ratio ({v['co2_ratio_supplypulse']:.2f}) and falls short of Sun's published {p['sun_ghg_ratio']:.2f}; with "
        f"the (v/v_ref)^2 correction (Psaraftis and Kontovas 2014) it is {v['co2_ratio_speed_corrected']:.2f}.\n")
    path = out_dir / f"sun_validation_text_{commit}.md"
    path.write_text(text)
    return [path]


# ── Table IV: detection placeholder ───────────────────────────────────────────────────────────────────────────
def table_detection(out_dir):
    rows = [["Gate alone", "--", "--", "--"], ["Relevance filter + gate", "--", "--", "--"]]
    note = ("To be filled after labelling: held-out events (100 random + 100 keyword-matched) labelled blind by two "
            "reviewers; inter-rater agreement Cohen's $\\kappa$ = --. Precision is the main measure; recall from the "
            "random sample, with a 95\\% interval.")
    text = tex_table(["Detector", "Precision", "Recall [95\\% CI]", "F1"], rows, "lccc", note, label="tab:detection")
    path = out_dir / "table4_detection_placeholder.tex"   # no source result yet
    path.write_text(text)
    caption = ("Detection quality on held-out events against two reviewers' labels (placeholder: filled after "
               "labelling; no held-out data has been used).")
    return [path], caption


# ── supplementary: gap ablation ───────────────────────────────────────────────────────────────────────────────
def gap_ablation_outputs(gap, gap_off, out_dir, commit):
    s, so = gap["summary_event_weighted"], gap_off["summary_event_weighted"]
    cols = ["Strategy", "Planned overload", "Queued (all)", "Queued at ports", "Waiting at canals",
            "Avg wait of waiting (d)", "Travel time (d)", "Port time (d)", "CO$_2$ (t)", "Travel time, gate off (d)"]
    rows = [[tex_escape(LABELS[k]), f"{s[k]['planned_overload_share']:.3f}", f"{s[k]['queued_share']:.3f}",
             f"{s[k]['queued_at_ports_share']:.3f}", f"{s[k]['waiting_at_canal_share']:.3f}",
             f"{s[k]['avg_wait_of_waiting_days']:.3f}", f"{s[k]['travel_time_days']:.3f}",
             f"{s[k]['port_time_days']:.3f}", f"{s[k]['co2_tonnes']:,.0f}", f"{so[k]['travel_time_days']:.3f}"]
            for k in STRATEGIES]
    note = (f"Development set, gate enforced: {gap['events_evaluated']:,} news events ({gap['distinct_cases']} distinct "
            f"cases), event-weighted; last column: gate off, {gap_off['events_evaluated']:,} events. Canal closures "
            "include the option to wait for the reopening. Supplementary (repository) table, not one of the paper's "
            "tables.")
    tex = out_dir / f"tableS1_gap_ablation_{commit}.tex"
    tex.write_text(tex_table(cols, rows, "l" + "c" * 9, note, wide=True, label="tab:gap-ablation"))
    ue = s[UE]
    order = sorted(STRATEGIES, key=lambda k: s[k]["travel_time_days"])
    faster = [k for k in order if s[k]["travel_time_days"] < ue["travel_time_days"]]
    no_overload = [k for k in STRATEGIES if s[k]["planned_overload_share"] == 0]
    poa = gap["price_of_anarchy"]
    singles = [s[k]["travel_time_days"] for k in ("nearest", "score_no_bpr", "bpr_no_split")]
    faster_txt = ("; ".join(f"{TEXT_LABELS[k]} {s[k]['travel_time_days']:.3f} d"
                            f" (planned overload {s[k]['planned_overload_share']:.1%})" for k in faster))
    shorter_off = sorted((k for k in STRATEGIES if so[k]["travel_time_days"] < so[UE]["travel_time_days"]),
                         key=lambda k: so[k]["travel_time_days"])
    off_txt = ("; shorter: " + "; ".join(f"{TEXT_LABELS[k]} {so[k]['travel_time_days']:.3f} d (planned overload "
                                         f"{so[k]['planned_overload_share']:.1%})" for k in shorter_off)
               if shorter_off else "; no strategy is shorter")
    text = (
        f"Secondary result, news-event gap ablation (`gap_ablation` and `gap_ablation_gate_off`, commit {commit}). "
        f"Over the {gap['events_evaluated']:,} development-set news events that the gate passes "
        f"({gap['distinct_cases']} distinct cases, event-weighted), SupplyPulse (capped user equilibrium) plans no "
        f"overload (as does {' and '.join(TEXT_LABELS[k] for k in no_overload if k != UE)}) and has a mean travel time "
        f"of {ue['travel_time_days']:.3f} d. "
        + (f"Faster on average: {faster_txt}. " if faster else "No strategy is faster on average. ")
        + f"The gap comes from canal closures: on port events SupplyPulse and the capped system optimum give "
        f"{poa['port_events']['supplypulse_travel_days']:.3f} and {poa['port_events']['capped_so_travel_days']:.3f} d "
        f"(ratio {poa['port_events']['ratio']:.4f}, {poa['port_events']['n']} cases), on canal events "
        f"{poa['canal_events']['supplypulse_travel_days']:.3f} and {poa['canal_events']['capped_so_travel_days']:.3f} d "
        f"(ratio {poa['canal_events']['ratio']:.3f}, {poa['canal_events']['n']} cases), the price of anarchy of "
        f"letting each ship choose for itself. Slower: free-capacity split {s['free_capacity_split']['travel_time_days']:.3f} d, "
        f"uncapped user equilibrium {s['user_equilibrium']['travel_time_days']:.3f} d (planned overload "
        f"{s['user_equilibrium']['planned_overload_share']:.1%}), single-port strategies "
        f"{min(singles):.2f}-{max(singles):.2f} d. Under SupplyPulse {ue['queued_share']:.1%} of ships queue "
        f"({ue['queued_at_ports_share']:.1%} at receiving ports, {ue['waiting_at_canal_share']:.1%} waiting at a "
        f"closed canal). With the gate off ({gap_off['events_evaluated']:,} events), SupplyPulse's mean travel time "
        f"is {so[UE]['travel_time_days']:.3f} d{off_txt}. "
        f"Full table: `{tex.name}` (supplementary).\n")
    md = out_dir / f"gap_ablation_text_{commit}.md"
    md.write_text(text)
    return [tex, md]


# ── build ─────────────────────────────────────────────────────────────────────────────────────────────────────
def build(out_dir=OUT_DIR, results_dir=RESULTS, run_commit=None):
    out_dir.mkdir(parents=True, exist_ok=True)
    plt = plt_setup()
    src = Sources(results_dir)
    outputs, captions = {}, []

    def record(key, paths, sources):
        for p in paths:
            outputs[p.name] = {"item": key, "sources": sources}

    sweep, c_sweep = src.load("scenario_sweep.json.gz")
    paths, cap = fig_sweep(plt, sweep, out_dir, c_sweep)
    record("Fig. 1", paths, ["scenario_sweep.json.gz"])
    captions.append(("Fig. 1", paths, cap))
    paths, cap, extra = fig_poa(plt, sweep, out_dir, c_sweep)
    record("Fig. 2", paths, ["scenario_sweep.json.gz"])
    captions.append(("Fig. 2", paths, cap))

    rel, c_rel = src.load("relevance_counts.json.gz")
    paths, cap = fig_funnel(plt, rel, out_dir, c_rel)
    record("Fig. 3", paths, ["relevance_counts.json.gz"])
    captions.append(("Fig. 3", paths, cap))

    llm, c_llm = src.load("llm_vs_code_decision.json")
    recs = llm_runs(src)
    paths, cap = fig_llm(plt, recs, llm, out_dir, c_llm)
    record("Fig. 4", paths, ["llm_vs_code_decision.json", "raw/llm_vs_code_decision_runs.jsonl.gz"])
    captions.append(("Fig. 4", paths, cap))

    sig, c_sig = src.load("sweep_significance.json")
    paths, cap = table_sweep(sweep, sig, out_dir, tag(c_sweep, c_sig))
    record("Table I", paths, ["scenario_sweep.json.gz", "sweep_significance.json"])
    captions.append(("Table I", paths, cap))

    paths, cap = table_llm(llm, out_dir, c_llm)
    record("Table II", paths, ["llm_vs_code_decision.json"])
    captions.append(("Table II", paths, cap))

    cases, commits = {}, []
    for e in CASE_ORDER:
        cases[e], c = src.load(f"case_study_{e}.json")
        commits.append(c)
    paths, cap, _ = table_cases(cases, out_dir, tag(*commits))
    record("Table III", paths, [f"case_study_{e}.json" for e in CASE_ORDER])
    captions.append(("Table III", paths, cap))

    run_commit = run_commit or (common._git("rev-parse", "HEAD") or "")[:7]
    paths, cap = table_detection(out_dir)
    record("Table IV", paths, [])
    captions.append(("Table IV", paths, cap))

    val, c_val = src.load("validation_sun2026.json")
    record("Text: Sun et al. validation", sun_text(val, out_dir, c_val), ["validation_sun2026.json"])

    gap, c_gap = src.load("gap_ablation.json.gz")
    gap_off, c_off = src.load("gap_ablation_gate_off.json.gz")
    paths = gap_ablation_outputs(gap, gap_off, out_dir, tag(c_gap, c_off))
    record("Supplementary S1", paths, ["gap_ablation.json.gz", "gap_ablation_gate_off.json.gz"])

    cap_path = out_dir / "captions.md"
    lines = ["# Figure and table captions (generated by experiments/make_figures.py; build commit in MANIFEST.json)", "",
             "Paste into the paper. Numbers come from the promoted files named after each item. The system "
             "architecture diagram is drawn by hand and has no generated caption.", ""]
    for item, paths, cap in captions:
        lines += [f"## {item}: {', '.join(p.name for p in paths if p.suffix != '.png')}", "", cap, ""]
    cap_path.write_text("\n".join(lines))
    record("Captions", [cap_path], sorted({s for o in outputs.values() for s in o["sources"]}))

    manifest = {"make_figures_commit": run_commit, "sources": src.used, "outputs": outputs, "extra": extra}
    (out_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True, default=str) + "\n")
    unknown = [n for n in outputs if not GENERATED_NAMES.match(n)]
    if unknown:
        raise SystemExit(f"outputs not covered by GENERATED_NAMES: {unknown}")
    manifest["removed"] = remove_stale(out_dir, set(outputs))      # reported, not written to MANIFEST.json
    return manifest


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.parse_args(argv)
    state = common.capture_git_state()
    if state["dirty"] is not False:
        raise SystemExit(f"git tree is dirty: commit first ({state['dirty_files']})")
    m = build()
    print(f"written {len(m['outputs'])} files to {OUT_DIR} at {m['make_figures_commit']}")
    print("removed stale generated outputs:", ", ".join(m["removed"]) or "none")


if __name__ == "__main__":
    main()
