"""Plot M1 (v6a) robustness sweeps: success and drop rate vs pinned factor."""
import json, re, sys
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
root = Path(sys.argv[1] if len(sys.argv) > 1 else "eval/lunchbox_m1_sweeps")
BLUE, TEXT, TEXT2, GRID, BAND = "#257de0", "#191919", "#666666", "#e6e6e6", "#f2f2f2"
F = {"friction": ("Box friction coefficient", (0.5, 1.1), 1), "mass": ("Box mass (g)", (60, 250), 1000), "size": ("Box size (x nominal)", (0.85, 1.15), 1)}
pts = {k: [] for k in F}
for d in root.iterdir():
    m = re.match(r"v6a__(\w+)-([\d.]+)$", d.name)
    if m and (d / "summary.json").exists():
        s = json.loads((d / "summary.json").read_text())
        pts[m[1]].append((float(m[2]) * F[m[1]][2], s["success_rate"] * 100, s["success_ci95"] * 100, s["drop_rate"] * 100))
plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "xtick.color": TEXT2, "ytick.color": TEXT2})
fig, ax = plt.subplots(2, 3, figsize=(11, 5.8), squeeze=False)
for j, k in enumerate(F):
    p = sorted(pts[k]); x = [q[0] for q in p]
    for i, (idx, lab) in enumerate([(1, "Success rate (%)"), (3, "Drop rate (%)")]):
        a = ax[i][j]; lo, hi = F[k][1]; a.axvspan(lo, hi, color=BAND, lw=0, zorder=0)
        y = [q[idx] for q in p]; e = [q[2] for q in p] if idx == 1 else None
        a.errorbar(x, y, yerr=e, color=BLUE, lw=2, marker="o", ms=6, mec="white", mew=1.5, elinewidth=1, capsize=0, zorder=3)
        a.set_ylim(0, 100); a.grid(axis="y", color=GRID); a.set_axisbelow(True)
        for sd in ("top", "right"): a.spines[sd].set_visible(False)
        if j == 0: a.set_ylabel(lab, color=TEXT)
        if i == 1: a.set_xlabel(F[k][0], color=TEXT)
        else: a.set_title(F[k][0], color=TEXT, fontsize=10)
fig.suptitle("M1 final policy (v6a): robustness sweeps (train-DR base, one factor pinned; gray = training range; bars = 95% CI)", color=TEXT, fontsize=10)
fig.tight_layout(); out = root / "m1_sweeps.png"; fig.savefig(out, dpi=150, facecolor="white"); print(out)
