"""接触时序：把模型里的原生接触传感器（mjSENS_CONTACT 的 found 字段）归并成可读的分组。

分组按传感器名前缀（上游 mjlab 传感器名）与手指编号，名字解析见 groups()；两种后端读同一组传感器，口径一致。
"""
from __future__ import annotations

import re

import numpy as np

PREFIX = {"tip_object_contact": "指尖–方块", "palm_object_found": "掌心/近端–方块",
          "distal_finger_object_found": "远端指节–方块", "finger_collision": "手指自碰撞"}


def groups(profile: dict) -> dict[str, list[int]]:
    """返回 分组名 → 传感器列下标。指尖按手指拆成 5 组，其余各一组。"""
    out: dict[str, list[int]] = {}
    for i, s in enumerate(profile["contact_sensors"]):
        name = s["name"]
        for pre in PREFIX:
            if name.startswith(pre + "_"):
                if pre == "tip_object_contact":
                    m = re.search(r"finger(\d)", name)
                    key = f"tip_f{m.group(1)}" if m else pre
                else:
                    key = pre
                out.setdefault(key, []).append(i)
                break
    return out


def timeline(arrays: dict, profile: dict) -> dict[str, np.ndarray]:
    """每组每步是否有接触（bool，长度 T+1）。"""
    c = arrays["contact"]
    return {k: (c[:, idx] > 0).any(axis=1) for k, idx in groups(profile).items()}


def summarize(arrays: dict, profile: dict, *, end_reason: str | None = None, pre_drop_s: float = 1.0) -> dict:
    tl = timeline(arrays, profile)
    dt = float(profile["timing"]["control_dt"])
    out = {"fraction": {k: round(float(v.mean()), 4) for k, v in tl.items()}}
    tips = [k for k in tl if k.startswith("tip_f")]
    if tips:
        n_tips = np.sum([tl[k] for k in tips], axis=0)
        out["tips_in_contact_mean"] = round(float(n_tips.mean()), 3)
        if end_reason == "drop":
            k = max(1, int(round(pre_drop_s / dt)))
            out["pre_drop"] = {"window_s": pre_drop_s, "tips_in_contact_mean": round(float(n_tips[-k:].mean()), 3),
                               "fraction": {g: round(float(v[-k:].mean()), 4) for g, v in tl.items()}}
    return out


def downsample(tl: dict[str, np.ndarray], stride: int) -> dict[str, list[int]]:
    return {k: [int(x) for x in v[::stride]] for k, v in tl.items()}
