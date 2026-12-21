"""策略回放对参考：物体的位置、姿态、关键点误差，逐帧复算；按参考里的接触把过程切成几段，找误差第一次越过各条线的时刻；
对照参考里标的手指接触与回放里实际的接触；查参考自己是否自洽（物体在动、却没有任何一只手碰着它）。

复算的关键点误差与回放里记录的 kp_mm 放在一起报：两者对不上，说明对参考的理解（坐标系、关键点、对齐）有问题，后面的结论都不可靠。
"""
from __future__ import annotations

import mujoco as mj
import numpy as np

from .trace import Trace

LINES_MM = (10.0, 25.0, 50.0)          # 验收线、一半、偏差中止线（F501 旧项目的口径，见 README 与看守脚本）
MIN_PHASE_S = 0.2


def _quat_angle_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = a / np.linalg.norm(a, axis=-1, keepdims=True)
    b = b / np.linalg.norm(b, axis=-1, keepdims=True)
    dot = np.clip(np.abs(np.sum(a * b, axis=-1)), 0, 1)
    return np.degrees(2 * np.arccos(dot))


def _rot(q: np.ndarray) -> np.ndarray:
    out = np.zeros((len(q), 9))
    for i, x in enumerate(q):
        mj.mju_quat2Mat(out[i], x / np.linalg.norm(x))
    return out.reshape(-1, 3, 3)


def phases(contact_l: np.ndarray, contact_r: np.ndarray, t: np.ndarray) -> list[dict]:
    """参考里哪只手在接触：不变的连续段（太短的并进前一段）。"""
    state = np.where(contact_l.any(1) & contact_r.any(1), "双手", np.where(contact_l.any(1), "左手", np.where(contact_r.any(1), "右手", "无接触")))
    segs, start = [], 0
    for i in range(1, len(state) + 1):
        if i == len(state) or state[i] != state[start]:
            segs.append({"name": str(state[start]), "first": start, "last": i - 1})
            start = i
    merged = []
    for s in segs:
        if merged and t[s["last"]] - t[s["first"]] < MIN_PHASE_S:
            merged[-1]["last"] = s["last"]
        else:
            merged.append(s)
    for k, s in enumerate(merged):
        s["name"] = f"{k + 1:02d} {s['name']}"
    return merged


def run(tr: Trace, config: dict) -> dict:
    if tr.kind != "policy_replay":
        raise ValueError("误差复算要的是策略回放（ManipulationReplay）")
    ref, idx = tr.ref, tr.ref["ref_idx"]
    sim, want = tr.ref["obj_pose_sim"], tr.ref["obj_pose"][idx].astype(float)
    pos_mm = np.linalg.norm(sim[:, :3] - want[:, :3], axis=1) * 1000
    rot_deg = _quat_angle_deg(sim[:, 3:], want[:, 3:])
    kp = np.array((tr.meta.get("reference_meta") or {}).get("kp") or [], float)
    kp_mm = None
    if kp.size:
        Rs, Rw = _rot(sim[:, 3:]), _rot(want[:, 3:])
        ps = np.einsum("tij,kj->tki", Rs, kp) + sim[:, None, :3]
        pw = np.einsum("tij,kj->tki", Rw, kp) + want[:, None, :3]
        kp_mm = np.linalg.norm(ps - pw, axis=2).mean(1) * 1000
    recorded = ref.get("kp_mm")
    agree = None
    if kp_mm is not None and recorded is not None:
        agree = float(np.max(np.abs(kp_mm - recorded)))
    main = kp_mm if kp_mm is not None else pos_mm
    t = tr.t
    cl, cr = ref["contact_l"][idx], ref["contact_r"][idx]
    ph = phases(cl, cr, t)

    def where(i: int) -> dict:
        return {"frame": int(i), "t": round(float(t[i]), 3), "ref_idx": int(idx[i]),
                "phase": next((p["name"] for p in ph if p["first"] <= i <= p["last"]), None)}
    crossings = {}
    for line in config.get("lines_mm") or LINES_MM:
        hit = np.nonzero(main > line)[0]
        crossings[f"{line:g}mm"] = where(int(hit[0])) if hit.size else None
    peak = int(np.argmax(main))
    per_phase = [{"phase": p["name"], "t": [round(float(t[p["first"]]), 2), round(float(t[p["last"]]), 2)],
                  "kp_mm_max": round(float(main[p["first"]:p["last"] + 1].max()), 2),
                  "rot_deg_max": round(float(rot_deg[p["first"]:p["last"] + 1].max()), 2)} for p in ph]
    # 参考自己是否自洽：物体在动（参考里的物体速度），却没有手碰着它
    ro = tr.ref["obj_pose"].astype(float)
    rt = tr.ref["t"].astype(float)
    v = np.r_[0, np.linalg.norm(np.diff(ro[:, :3], axis=0), axis=1) / np.maximum(np.diff(rt), 1e-9)] * 1000
    unheld = (v > float(config.get("moving_mm_s", 30))) & ~(tr.ref["contact_l"].any(1) | tr.ref["contact_r"].any(1))
    rise = ro[:, 2] - ro[0, 2]
    spans, start = [], None
    for i, u in enumerate(np.r_[unheld, False]):
        if u and start is None:
            start = i
        elif not u and start is not None:
            if rt[i - 1] - rt[start] >= 0.1:
                spans.append({"ref_idx": [start, i - 1], "t": [round(float(rt[start]), 2), round(float(rt[i - 1]), 2)],
                              "rise_mm": round(float((rise[i - 1] - rise[start]) * 1000), 1),
                              "speed_mm_s_max": round(float(v[start:i].max()), 1)})
            start = None
    end = {"frames": len(t), "reference_frames": int(len(ro)), "last_ref_idx": int(idx[-1]),
           "reached_end": bool(idx[-1] >= len(ro) - 1), "done": tr.meta.get("done"), "success": tr.meta.get("success")}
    return {"metrics": {"diag.kp_mm_max": round(float(main.max()), 3), "diag.kp_mm_mean": round(float(main.mean()), 3),
                        "diag.pos_mm_max": round(float(pos_mm.max()), 3), "diag.rot_deg_max": round(float(rot_deg.max()), 3),
                        "diag.left_tip_mm_mean": round(float(np.mean(ref["left_mm"])), 3) if ref.get("left_mm") is not None else None,
                        "diag.right_tip_mm_mean": round(float(np.mean(ref["right_mm"])), 3) if ref.get("right_mm") is not None else None,
                        "diag.reference_unheld_spans": len(spans)},
            "run": {k: tr.meta.get(k) for k in ("task", "run", "iteration")}, "end": end,
            "peak": where(peak) | {"kp_mm": round(float(main[peak]), 2), "rot_deg": round(float(rot_deg[peak]), 2)},
            "first_crossing": crossings, "per_phase": per_phase, "phases": ph,
            "recomputed_vs_recorded_kp_mm_max_abs_diff": None if agree is None else round(agree, 4),
            "reference_moves_without_contact": spans,
            "reference": {k: (tr.meta.get("reference_meta") or {}).get(k) for k in ("contact_label", "repair", "grasp", "obj_state", "candidate_only")},
            "notes": ["误差是策略回放对它自己那一版参考的误差：不同版本的参考不同，误差只能说明“跟没跟上自己的参考”，不能直接说明哪版更像人",
                      "回放是同事在平台外训练的检查点，在标称起点重新推理的一条轨迹（sim，导入的外部结果）：一条轨迹，不是成功率"]}
