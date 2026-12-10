"""Aggregate phase-1 eval runs into a markdown report with sweep plots.

Usage: python scripts/eval_report.py eval/phase1
Run names follow scripts/run_eval_suite.sh: <model>__<condition>__s<seed>.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "eval/phase1")
SERIES = {"ours": ("Ours (2048 envs)", "#257de0"), "official": ("Official release", "#f47230")}
TEXT, TEXT2, GRID, BAND = "#191919", "#666666", "#e6e6e6", "#f2f2f2"
TRAIN_RANGE = {"friction": (0.7, 1.3), "mass": (0.4, 1.6), "size": (0.85, 1.15), "push": (0.05, 0.15), "obs_noise": (1, 1)}
FACTOR_LABEL = {
    "friction": "Hand friction (×)",
    "mass": "Cube mass (×)",
    "size": "Cube size (×)",
    "push": "Push speed (m/s)",
    "obs_noise": "Cube-pose obs noise (×)",
}
NAME_RE = re.compile(r"^(?P<model>[^_]+(?:-it\d+)?)__(?P<cond>.+)__s(?P<seed>\d+)$")


def load_runs():
    runs = []
    for d in sorted(ROOT.iterdir()):
        f = d / "summary.json"
        m = NAME_RE.match(d.name)
        if f.is_file() and m:
            runs.append(dict(model=m["model"], cond=m["cond"], seed=int(m["seed"]), **json.loads(f.read_text())))
    return runs


def agg(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    if not vals:
        return None, None
    return float(np.mean(vals)), (float(np.std(vals, ddof=1)) if len(vals) > 1 else None)


def fmt(mean, std, pct=False, nd=2):
    if mean is None:
        return "—"
    if pct:
        s = f"{mean * 100:.1f}%"
        return s + (f" ± {std * 100:.1f}" if std is not None else "")
    s = f"{mean:.{nd}f}"
    return s + (f" ± {std:.{nd}f}" if std is not None else "")


METRICS = [
    ("goals_mean", "Goals / episode (mean)", False, 2),
    ("goals_median", "Goals (median)", False, 1),
    ("goals_ge10", "≥10 goals", True, 1),
    ("drop_rate", "Drop rate", True, 1),
    ("goal_time_s_median", "Time / goal (s, median)", False, 2),
    ("survival_s_mean", "Survival (s)", False, 1),
    ("mean_ori_err", "Mean ori err (rad)", False, 3),
    ("action_jerk_rms", "Action jerk RMS", False, 3),
    ("torque_sat_ratio", "Torque sat. ratio", True, 3),
]


def table(groups, header_label):
    lines = ["| " + header_label + " | n seeds | " + " | ".join(m[1] for m in METRICS) + " |",
             "|---|---|" + "---|" * len(METRICS)]
    for label, rows in groups:
        cells = []
        for key, _, pct, nd in METRICS:
            mean, std = agg(rows, key)
            cells.append(fmt(mean, std, pct, nd))
        lines.append(f"| {label} | {len(rows)} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def sweep_points(runs):
    pts = defaultdict(list)  # (model, factor) -> [(value, goals, goals_ci, drop, drop_ci)]
    for r in runs:
        m = re.match(r"^sweep-(\w+)-([\d.]+)$", r["cond"])
        if m and r["model"] in SERIES:
            pts[(r["model"], m[1])].append(
                (float(m[2]), r["goals_mean"], r.get("goals_mean_ci95") or 0, r["drop_rate"], r.get("drop_rate_ci95") or 0)
            )
    return {k: sorted(v) for k, v in pts.items()}


def plot_sweeps(pts, out_png):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    factors = [f for f in FACTOR_LABEL if any((m, f) in pts for m in SERIES)]
    if not factors:
        return False
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": TEXT2,
                         "xtick.color": TEXT2, "ytick.color": TEXT2, "font.family": "DejaVu Sans"})
    fig, axes = plt.subplots(2, len(factors), figsize=(3.3 * len(factors), 6.2), squeeze=False)
    for j, f in enumerate(factors):
        for i, (metric_idx, ylabel, pct) in enumerate([(1, "Goals / episode", False), (3, "Drop rate", True)]):
            ax = axes[i][j]
            lo, hi = TRAIN_RANGE[f]
            ax.axvspan(lo, hi, color=BAND, zorder=0, lw=0)
            for model, (label, color) in SERIES.items():
                p = pts.get((model, f))
                if not p:
                    continue
                x = [q[0] for q in p]
                y = np.array([q[metric_idx] for q in p]) * (100 if pct else 1)
                e = np.array([q[metric_idx + 1] for q in p]) * (100 if pct else 1)
                ax.errorbar(x, y, yerr=e, color=color, lw=2, marker="o", ms=6, mec="white", mew=1.5,
                            elinewidth=1, capsize=0, label=label, zorder=3)
            ax.grid(axis="y", color=GRID, lw=0.8)
            ax.set_axisbelow(True)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            ax.set_ylim(bottom=0, top=100 if pct else None)
            if j == 0:
                ax.set_ylabel(ylabel + (" (%)" if pct else ""), color=TEXT)
            if i == 1:
                ax.set_xlabel(FACTOR_LABEL[f], color=TEXT)
            else:
                ax.set_title(FACTOR_LABEL[f], color=TEXT, fontsize=10)
    handles, labels = axes[0][0].get_legend_handles_labels()
    from matplotlib.patches import Patch

    handles.append(Patch(color=BAND, label="Training range"))
    fig.legend(handles=handles, loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 1.0), labelcolor=TEXT)
    fig.suptitle("Robustness sweeps (train-DR base, one factor pinned; error bars = 95% CI)", y=1.05, color=TEXT)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, bbox_inches="tight", facecolor="white")
    return True


def main():
    runs = load_runs()
    by = defaultdict(list)
    for r in runs:
        by[(r["model"], r["cond"])].append(r)
    md = [f"# Phase 1 evaluation report", "", f"Generated {datetime.now():%Y-%m-%d %H:%M} from `{ROOT}` ({len(runs)} runs).", "",
          "Episode = 50 s at 50 Hz, 1024 envs per run, one episode per env. Success = orientation error < threshold held 5 steps; "
          "a new goal follows 20 steps later. ± = std across seeds.", ""]

    md += ["## 1. Main comparison (success threshold 0.2 rad)", ""]
    md += [table([(f"{SERIES.get(m, (m,))[0]} — {c}", by[(m, c)]) for m in ("ours", "official") for c in ("nominal", "train_dr") if by[(m, c)]], "Model — condition"), ""]

    strict = [(f"{SERIES.get(m, (m,))[0]} — {c}", by[(m, c + '_thr0.1')]) for m in ("ours", "official") for c in ("nominal", "train_dr") if by[(m, c + '_thr0.1')]]
    if strict:
        md += ["## 2. Strict threshold (0.1 rad), seed 0", "", table(strict, "Model — condition"), ""]

    curve = []
    for c in ("nominal", "train_dr"):
        for it in ("2000", "4000", "6000"):
            if by[(f"ours-it{it}", c)]:
                curve.append((f"iter {it} — {c}", by[(f"ours-it{it}", c)]))
        if by[("ours", c)]:
            curve.append((f"iter 8000 (final) — {c}", by[("ours", c)]))
    if curve:
        md += ["## 3. Learning curve (ours)", "", table(curve, "Checkpoint — condition"), ""]

    pts = sweep_points(runs)
    if pts:
        png = ROOT / "sweeps.png"
        if plot_sweeps(pts, png):
            md += ["## 4. Robustness sweeps", "", f"![sweeps]({png.name})", "",
                   "Gray band = range seen in training. Data table:", ""]
        md += ["| Factor | Value | " + " | ".join(f"{SERIES[m][0]} goals | {SERIES[m][0]} drop" for m in SERIES) + " |",
               "|---|---|" + "---|---|" * len(SERIES)]
        for f in FACTOR_LABEL:
            values = sorted({v for m in SERIES for (v, *_ ) in pts.get((m, f), [])})
            for v in values:
                cells = []
                for m in SERIES:
                    q = next((q for q in pts.get((m, f), []) if q[0] == v), None)
                    cells += ([f"{q[1]:.2f} ± {q[2]:.2f}", f"{q[3] * 100:.1f}%"] if q else ["—", "—"])
                lo, hi = TRAIN_RANGE[f]
                mark = "" if lo <= v <= hi else " ★"
                md.append(f"| {FACTOR_LABEL[f]} | {v:g}{mark} | " + " | ".join(cells) + " |")
        md += ["", "★ = outside the training range.", ""]

    out = ROOT / "report.md"
    out.write_text("\n".join(md))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
