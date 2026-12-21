"""两个版本的策略回放并排看：训练配置差在哪（只差参考文件，还是还改了别的）；参考差在哪几段、差多少；结果差多少；
训练轮次与结果是什么关系。用来回答“继续加轮数有没有用”“是不是参考的问题”这类问题，也给审核看两边条件一不一致。
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

import numpy as np

from . import tracking
from .trace import Trace

IGNORED = re.compile(r"^\s*(experiment_name|run_name|file|load_run|resume_path|log_root|seed_dir)\s*:", re.I)


def _cfg_diff(a: Path, b: Path) -> list[str]:
    if not (a.exists() and b.exists()):
        return [f"缺配置文件：{a.name if not a.exists() else b.name}"]
    la, lb = a.read_text().splitlines(), b.read_text().splitlines()
    out = []
    for line in difflib.unified_diff(la, lb, lineterm="", n=0):
        if line.startswith(("---", "+++", "@@")):
            continue
        out.append(line)
    return out


def run(a: Trace, b: Trace, roots: tuple[Path, Path], config: dict) -> dict:
    ta, tb = tracking.run(a, config), tracking.run(b, config)
    diffs = {}
    for name in ("agent.yaml", "env.yaml"):
        lines = _cfg_diff(roots[0] / name, roots[1] / name)
        meaningful = [x for x in lines if not IGNORED.match(x[1:])]
        diffs[name] = {"changed_lines": len(lines), "beyond_names_and_reference_file": meaningful[:20]}
    only_reference = all(not v["beyond_names_and_reference_file"] for v in diffs.values())
    ra, rb = a.ref, b.ref
    ref_diff = {}
    same_len = len(ra["t"]) == len(rb["t"])
    for k in ("obj_pose", "wrist_l", "wrist_r", "tips_l", "tips_r", "q_left", "q_right", "contact_l", "contact_r"):
        if k not in ra or k not in rb:
            continue
        if not same_len or ra[k].shape != rb[k].shape:
            ref_diff[k] = {"same_shape": False}
            continue
        x, y = ra[k].astype(float), rb[k].astype(float)
        dif = np.abs(x - y).reshape(len(x), -1).max(1)
        changed = np.nonzero(dif > (0.5 if k.startswith("contact") else 1e-4))[0]
        ref_diff[k] = {"max_abs": round(float(dif.max()), 5), "frames_changed": int(changed.size),
                       "changed_t": [round(float(ra["t"][changed[0]]), 2), round(float(ra["t"][changed[-1]]), 2)] if changed.size else None}
    windows = []
    if same_len:
        ch = np.zeros(len(ra["t"]), bool)
        for k in ("wrist_l", "wrist_r", "q_left", "q_right", "tips_l", "tips_r"):
            if k in ra and k in rb and ra[k].shape == rb[k].shape:
                ch |= np.abs(ra[k].astype(float) - rb[k].astype(float)).reshape(len(ch), -1).max(1) > 1e-4
        start = None
        for i, c in enumerate(np.r_[ch, False]):
            if c and start is None:
                start = i
            elif not c and start is not None:
                windows.append({"ref_idx": [start, i - 1], "t": [round(float(ra["t"][start]), 2), round(float(ra["t"][i - 1]), 2)]})
                start = None
    ia, ib = a.meta.get("iteration"), b.meta.get("iteration")
    pa, pb = ta["metrics"]["diag.kp_mm_max"], tb["metrics"]["diag.kp_mm_max"]
    reading = []
    if only_reference:
        reading.append("两次训练的配置除了名字与参考文件以外完全一样：结果的差别来自参考（单一干预），但只有一个种子、一条标称起点的回放")
    else:
        reading.append("两次训练的配置除了参考还有别的不同：结果的差别不能只归到参考上")
    if ia and ib and pa is not None and pb is not None and ia > ib and pa > pb:
        reading.append(f"A 训练了 {ia} 轮，误差峰值 {pa:.1f} mm；B 只训练了 {ib} 轮，峰值 {pb:.1f} mm：多练没有追上换参考的效果")
    return {"a": {"run": ta["run"], "peak": ta["peak"], "metrics": ta["metrics"], "end": ta["end"],
                  "first_crossing": ta["first_crossing"], "reference_moves_without_contact": ta["reference_moves_without_contact"]},
            "b": {"run": tb["run"], "peak": tb["peak"], "metrics": tb["metrics"], "end": tb["end"],
                  "first_crossing": tb["first_crossing"], "reference_moves_without_contact": tb["reference_moves_without_contact"]},
            "config_diff": diffs, "only_reference_differs": only_reference, "reference_diff": ref_diff,
            "reference_changed_windows": windows[:20],
            "metrics": {"diag.kp_mm_max_delta": round(pb - pa, 3), "diag.only_reference_differs": int(only_reference),
                        "diag.iteration_a": ia, "diag.iteration_b": ib},
            "reading": reading,
            "notes": ["每边只有一条标称起点的回放：是描述，不是成功率；要下结论，得在同一评测协议下多起点、多种子重评",
                      "两边的误差各自对着各自的参考算"]}
