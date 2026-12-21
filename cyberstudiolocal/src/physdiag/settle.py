"""松手以后放一会儿：物体自己站不站得住。最便宜的一步物理验证，不要策略：把机器人挪开（浮动基座移到很远的地方），
物体从参考里那一帧的位姿、零速度开始，只受重力与环境，算 seconds 秒，看它移了多远、转了多少、有没有倒。

这只回答“这个摆放在物理上稳不稳”，不回答“策略能不能把它放成这样”。物体的初速度是 0，真实松手时可能不是。
"""
from __future__ import annotations

import mujoco as mj
import numpy as np

from .trace import Trace


def run(tr: Trace, config: dict) -> dict:
    """先在要看的那一帧放一次，再在基线帧（默认轨迹的第一帧：物体还没被碰过）放一次。基线本身就不稳，说明是场景的初始状态
    （穿模、悬空）的问题，不能算到动作头上：excess_mm 是多出基线的部分。"""
    out = _once(tr, config)
    if config.get("baseline", True) and out.get("bodies"):
        base_cfg = config | {"frame": int(config.get("baseline_frame", 0)), "source_frame": None}
        base = _once(tr, base_cfg)
        out["baseline"] = {k: base[k] for k in ("stable", "bodies", "from")} if base.get("bodies") else base
        if base.get("bodies"):
            excess = max(out["bodies"][b]["max_moved_mm"] - base["bodies"][b]["max_moved_mm"] for b in out["bodies"])
            out["excess_over_baseline_mm"] = round(excess, 2)
            out["metrics"]["diag.settle_excess_mm"] = round(excess, 2)
            if not base["stable"]:
                out["notes"].append("基线帧本身也不稳：物体的初始状态有问题（穿模或悬空），不稳不能只算到这一帧的动作上")
    return out


def _once(tr: Trace, config: dict) -> dict:
    bodies = config.get("bodies") or []
    if not bodies:
        raise ValueError("settle 要给 bodies：看哪几个物体稳不稳")
    m, d = tr.model, mj.MjData(tr.model)
    if config.get("source_frame") is not None and tr.frames is not None:
        k = int(np.searchsorted(tr.frames, int(config["source_frame"])))
    else:
        k = int(config.get("frame", len(tr.qpos) - 1))
    d.qpos[:] = tr.qpos[k]
    d.qvel[:] = 0
    if int(m.jnt_type[0]) == int(mj.mjtJoint.mjJNT_FREE):
        d.qpos[2] += float(config.get("robot_away_m", 50.0))      # 机器人挪开：不再碰到任何东西
    mj.mj_forward(m, d)
    ids = {b: mj.mj_name2id(m, mj.mjtObj.mjOBJ_BODY, b) for b in bodies}
    if bad := [b for b, i in ids.items() if i < 0]:
        raise ValueError(f"场景里没有这些物体：{bad}")
    p0 = {b: d.xpos[i].copy() for b, i in ids.items()}
    R0 = {b: d.xmat[i].reshape(3, 3).copy() for b, i in ids.items()}
    steps = int(float(config.get("seconds", 2.0)) / m.opt.timestep)
    worst = {b: 0.0 for b in bodies}
    for _ in range(steps):
        mj.mj_step(m, d)
        if not np.all(np.isfinite(d.qpos)):
            return {"stable": False, "diverged": True, "note": "数值发散"}
        for b, i in ids.items():
            worst[b] = max(worst[b], float(np.linalg.norm(d.xpos[i] - p0[b])))
    out = {}
    for b, i in ids.items():
        R = d.xmat[i].reshape(3, 3)
        ang = float(np.degrees(np.arccos(np.clip((np.trace(R0[b].T @ R) - 1) / 2, -1, 1))))
        tilt = float(np.degrees(np.arccos(np.clip(R[2, 2], -1, 1))))
        out[b] = {"moved_mm": round(float(np.linalg.norm(d.xpos[i] - p0[b])) * 1000, 2), "max_moved_mm": round(worst[b] * 1000, 2),
                  "rotated_deg": round(ang, 2), "tilt_from_vertical_deg": round(tilt, 2),
                  "speed_mm_s_end": round(float(np.linalg.norm(d.cvel[i][3:])) * 1000, 2)}
    tol_mm, tol_deg = float(config.get("tol_mm", 10)), float(config.get("tol_deg", 5))
    stable = all(v["max_moved_mm"] <= tol_mm and v["rotated_deg"] <= tol_deg for v in out.values())
    return {"stable": stable, "bodies": out, "from": {"frame": k, "source_frame": int(tr.frames[k]) if tr.frames is not None else None},
            "seconds": float(config.get("seconds", 2.0)), "timestep": float(m.opt.timestep), "tolerance": {"mm": tol_mm, "deg": tol_deg},
            "metrics": {"diag.settle_stable": int(stable), "diag.settle_max_moved_mm": max(v["max_moved_mm"] for v in out.values()),
                        "diag.settle_rotated_deg": max(v["rotated_deg"] for v in out.values())},
            "notes": ["机器人移开后物体从零速度开始，只说明这个摆放本身稳不稳，不说明策略能放成这样",
                      "接触参数用场景里登记的；碰撞掩码不相交的物体之间（例如椅子与圆桌）物理上不会互相挡"]}
