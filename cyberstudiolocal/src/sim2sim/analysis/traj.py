"""轨迹对照：同初态、同控制序列下两条轨迹的逐步差异与“分叉时间”。"""
from __future__ import annotations

import numpy as np

from .. import rot

THRESH_DEG = (1.0, 10.0, 45.0)


def divergence(a: dict, b: dict, profile: dict) -> dict:
    """a、b 为同构数组（qpos 等）。返回逐步差异曲线与方块姿态差首次超过阈值的时间。"""
    dt = float(profile["timing"]["control_dt"])
    qa = np.asarray(profile["robot"]["qpos_adr"])
    oa = profile["object"]["qpos_adr"]
    n = min(len(a["qpos"]), len(b["qpos"]))
    dj = np.abs(a["qpos"][:n, qa] - b["qpos"][:n, qa]).max(axis=1)
    dp = np.linalg.norm(a["qpos"][:n, oa:oa + 3] - b["qpos"][:n, oa:oa + 3], axis=1) * 1000.0
    do = np.degrees(rot.quat_error_magnitude(a["qpos"][:n, oa + 3:oa + 7], b["qpos"][:n, oa + 3:oa + 7]))
    first = {}
    for th in THRESH_DEG:
        idx = np.flatnonzero(do > th)
        first[f"{th:g}deg"] = None if len(idx) == 0 else round(float(idx[0] * dt), 3)
    return {"n": int(n), "dt": dt, "joint_maxabs_rad": dj.astype(np.float32), "cube_pos_mm": dp.astype(np.float32),
            "cube_ori_deg": do.astype(np.float32), "first_exceed_s": first}


def summarize_divergences(divs: list[dict], horizons_s=(0.1, 0.5, 1.0, 2.0, 5.0)) -> dict:
    out = {"n": len(divs), "at": {}, "first_exceed_s": {}}
    if not divs:
        return out
    dt = divs[0]["dt"]
    for h in horizons_s:
        k = int(round(h / dt))
        vals = [d for d in divs if d["n"] > k]
        if not vals:
            continue
        out["at"][f"{h:g}s"] = {
            "n": len(vals),
            "joint_maxabs_rad_median": float(np.median([d["joint_maxabs_rad"][k] for d in vals])),
            "cube_pos_mm_median": float(np.median([d["cube_pos_mm"][k] for d in vals])),
            "cube_ori_deg_median": float(np.median([d["cube_ori_deg"][k] for d in vals])),
            "cube_ori_deg_p90": float(np.quantile([d["cube_ori_deg"][k] for d in vals], 0.9)),
        }
    for key in divs[0]["first_exceed_s"]:
        xs = [d["first_exceed_s"][key] for d in divs]
        hit = [x for x in xs if x is not None]
        out["first_exceed_s"][key] = {"n_exceeded": len(hit), "n": len(xs),
                                      "median_s": None if not hit else float(np.median(hit))}
    return out


def median_curve(divs: list[dict], key: str, *, max_steps: int | None = None, stride: int = 1) -> dict:
    """多条分叉曲线的逐步中位数与 25/75 分位（只统计仍有数据的回合）。"""
    if not divs:
        return {"t": [], "median": [], "q25": [], "q75": []}
    T = max(d["n"] for d in divs) if max_steps is None else max_steps
    dt = divs[0]["dt"]
    t, med, q25, q75, cnt = [], [], [], [], []
    for k in range(0, T, stride):
        vals = [float(d[key][k]) for d in divs if d["n"] > k]
        if len(vals) < max(3, len(divs) // 4):
            break
        t.append(round(k * dt, 3))
        med.append(float(np.median(vals)))
        q25.append(float(np.quantile(vals, 0.25)))
        q75.append(float(np.quantile(vals, 0.75)))
        cnt.append(len(vals))
    return {"t": t, "median": med, "q25": q25, "q75": q75, "n": cnt}
