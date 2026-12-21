"""Bounded F501 geometry edits. Operates on copies; never edits a task or an evaluator.

The object trajectories are frozen observations (T_world_object). Acceptance is
strictly about a local reference candidate, not a rollout or a physical result.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def _check(report):
    rows = report["events"] + report["forbidden"] + report["human_evidence"]
    failure = report["earliest_failure"]
    earliest = None
    if failure:
        why = failure["why"] if failure["id"] != "leg_push" else "腿部接触椅子，是否施力未知"
        earliest = dict(id=failure["id"], frame=failure.get("source_frame"), why=why)
    return dict(
        events={r["id"]: r.get("source_frame") for r in rows},
        statuses={r["id"]: r["status"] for r in rows},
        counts={r["id"]: r.get("frames_true", 0) for r in report["forbidden"]},
        order_ok=report["order"]["ok"],
        earliest=earliest,
        violations=[x["id"] for x in report["failure_candidates"]],
    )


def _ease(a):
    return np.sin(.5 * np.pi * np.clip(a, 0, 1)) ** 2


def _depths(mj, m, d, q):
    # Peak penetration by unordered body pair, in millimetres.
    d.qpos[:] = q
    mj.mj_fwdPosition(m, d)
    pairs = {}
    for (a, b), distance in zip(m.geom_bodyid[d.contact.geom], d.contact.dist):
        key = (min(a, b), max(a, b))
        pairs[key] = max(pairs.get(key, 0.), -1000. * float(distance))
    return pairs


def _envelope(mj, tr, q, mask):
    d = mj.MjData(tr.model)
    env = {}
    for row in q[mask]:
        for pair, depth in _depths(mj, tr.model, d, row).items():
            env[pair] = max(env.get(pair, 0.), depth)
    return env


def _ignite(mj, tr, before, mask, env):
    """Delay distal finger flexion. Search small shoulder/arm offsets only near first contact."""
    m, d = tr.model, mj.MjData(tr.model)
    original = tr.qpos
    q = original.copy()
    frames = tr.frames
    clearance = before["events"]["clearance"]
    first = before["events"]["index_on_slider"]
    if first is None or clearance is None or first >= clearance:
        return q, {}
    arm = ("l_shoulder_aa", "l_shoulder_ie", "l_shoulder_fe", "l_elbow_fe", "l_wrist_roll")
    finger = ("L_J7", "L_J8", "L_J9", "L_J10")
    arm_idx = [int(m.joint(name).qposadr[0]) for name in arm]
    finger_idx = [int(m.joint(name).qposadr[0]) for name in finger]
    ranges = np.array([m.joint(name).range for name in arm])
    lo, hi = frames[mask][[0, -1]]
    last = min(hi, clearance + 8)
    if last <= first:
        return q, {}
    alpha = _ease(np.minimum((frames - lo) / 10., (last - frames) / 10.))
    # Lightly extend and abduct the index on approach; restore the seed after clearance.
    q[:, finger_idx] += alpha[:, None] * (np.array([-.1, -.28, .2, -.3]) - q[:, finger_idx])
    fingers = {m.body("L_P"+str(i)).id for i in range(9, 13)}
    hand = {i for i in range(m.nbody) if m.body(i).name.startswith("L_P")}
    trigger = m.body("ig_trigger").id
    tool = {trigger, m.body("igniter").id}

    def touched(pairs):
        return any((a in hand and b in tool) or (b in hand and a in tool) for a, b in pairs)

    def feasible(row, retain):
        pairs = _depths(mj, m, d, row)
        if retain and not touched(pairs):
            return False
        if any((a == trigger and b in fingers) or (b == trigger and a in fingers) for a, b in pairs):
            return False
        return all(z <= env.get(p, 0.) + 1e-4 for p, z in pairs.items())

    # Fixed proposal budget and seed; new proposals are scored on the current geometry.
    offsets = np.random.default_rng(77).normal(size=(1800, 5)) * [.018, .018, .018, .022, .02]
    offsets = offsets[np.argsort(np.sum(offsets**2, axis=1))]
    prev = np.zeros(5)
    trials = changed = 0
    for i in np.flatnonzero(mask & (frames >= first - 4) & (frames <= first + 13)):
        retain = touched(_depths(mj, m, d, original[i]))
        if feasible(q[i], retain):
            prev[:] = 0.
            continue
        for delta in np.vstack([prev, offsets]):
            trials += 1
            test = q[i].copy()
            test[arm_idx] = np.clip(test[arm_idx]+delta, *ranges.T)
            if feasible(test, retain):
                prev = test[arm_idx]-q[i, arm_idx]
                q[i] = test
                changed += 1
                break
        else:
            raise ArithmeticError("手臂局部搜索未找到满足接触要求的候选")
    return q, {"arm_trials": trials, "arm_frames": changed, "seed": 77}


def _chair(mj, tr, before, mask, env):
    """Solve a torso + two feet pose-constrained IK with knee deflection."""
    m, d = tr.model, mj.MjData(tr.model)
    q = tr.qpos.copy()
    start = before["events"]["leg_push"]
    if start is None:
        return q, {}
    knee, chair = m.body("l_knee_fe_link").id, m.body("chair0").id
    depth = env.get((min(knee, chair), max(knee, chair)), 0.)
    if depth <= 0.:
        return q, {}
    fixed = [m.body(n).id for n in ("torso_link", "l_foot_link", "r_foot_link")]
    # Local joint order in the F501 Apollo MJCF. Arms, hands, objects remain fixed.
    names = ["torso_yaw", "torso_roll", "torso_pitch"] + [
        side + "_" + suffix for side in ("l", "r")
        for suffix in ("hip_ie", "hip_aa", "hip_fe", "knee_fe", "ankle_ie", "ankle_pd")]
    which = np.r_[0:6, [int(m.joint(n).dofadr[0]) for n in names]]
    J, residual = np.zeros((19, m.nv)), np.zeros(19)
    knee_J, rot, step = np.zeros((3, m.nv)), np.zeros(3), np.zeros(m.nv)
    lo, hi = tr.frames[mask][[0, -1]]
    begin, finish = max(lo, start - 12), min(hi, start + before["counts"]["leg_push"] + 14)
    weight = _ease(np.minimum((tr.frames - begin) / 14., (finish - tr.frames) / 14.))
    max_error = 0.
    # The chair lies on the negative Y side of this knee in the supplied scene.
    shift = min(.025, (depth + 5.5) / 1000.)
    for i in np.flatnonzero(weight > 0.):
        d.qpos[:] = q[i]
        mj.mj_kinematics(m, d)
        pos, quat = d.xpos[fixed].copy(), d.xquat[fixed].copy()
        target_y = d.xpos[knee, 1] + weight[i] * shift
        for _ in range(12):
            mj.mj_kinematics(m, d)
            mj.mj_comPos(m, d)
            for j, body in enumerate(fixed):
                a = 6*j
                mj.mj_jacBody(m, d, J[a:a+3], J[a+3:a+6], body)
                residual[a:a+3] = pos[j]-d.xpos[body]
                mj.mju_subQuat(rot, quat[j], d.xquat[body])
                residual[a+3:a+6] = d.xmat[body].reshape(3,3) @ rot
            mj.mj_jacBody(m, d, knee_J, None, knee)
            J[-1] = knee_J[1]
            residual[-1] = target_y - d.xpos[knee, 1]
            error = float(np.max(np.abs(residual)))
            if error < 1e-8:
                max_error = max(max_error, error)
                break
            jac = J[:, which]
            step[which] = jac.T @ np.linalg.solve(jac @ jac.T + np.eye(19) * 1e-6, residual)
            mj.mj_integratePos(m, d.qpos, step, 1.)
        else:
            raise ArithmeticError("足部与躯干位姿约束未收敛")
        q[i] = d.qpos
    return q, {"knee_offset_mm": round(shift * 1000., 3), "ik_max_component_m_or_rad": max_error}



def optimize(package_path, task_id, qpos=None):
    """Return the full selected reference and evidence from the proposed edit.

    On veto, the selected reference is an unchanged copy of the input. 'after'
    describes the rejected proposal too, for review and diagnosis.
    """
    import mujoco as mj
    if task_id not in ("01_ignite", "02_chair"):
        raise ValueError(f"任务不支持局部参考编辑 {task_id}")
    from physdiag import events, trace
    from physdiag.adapter import preset
    root = Path(package_path)
    with np.load(root / "reference/robot_seed.npz", allow_pickle=False) as seed:
        frames = seed["frame"]
        reference = np.array(seed["apollo_qpos"] if qpos is None else qpos, dtype=float, copy=True)
    if reference.shape != (1175,81) or not np.isfinite(reference).all():
        raise ValueError("需要 F501 的 1175 × 81 完整机器人参考")
    task = json.loads((root / "tasks" / task_id / "task.json").read_text())
    if task["id"] != task_id or task["scene_id"] != "F501":
        raise ValueError("任务版本与场景不一致")
    tr = trace.load_package(root, task)
    sl = slice(*task["sequence_slice"])
    if not np.array_equal(frames, np.arange(206, 1381)) or not np.array_equal(frames[sl], tr.frames):
        raise ValueError("两份输入的原帧不一致")
    tr.qpos[:, :81] = reference[sl]
    spec = preset("f501-apollo/" + task_id)
    ignite = task_id == "01_ignite"
    window = [282, 436] if ignite else [1226, 1361]
    method = ("延后左手食指屈曲，搜索小幅左臂姿态修正，净空后恢复原动作。"
              if ignite else "保持躯干、两脚的位置和朝向，通过逆运动学让左膝避开椅子。")
    mask = (tr.frames >= window[0]) & (tr.frames <= window[1])
    before = _check(events.run(tr, spec, stride=1))
    env = _envelope(mj, tr, tr.qpos, mask)
    baseline = tr.qpos.copy()
    veto = []
    try:
        candidate, search = (_ignite if ignite else _chair)(mj, tr, before, mask, env)
    except ArithmeticError as exc:
        veto.append(str(exc))
        candidate, search = baseline.copy(), {}
    changed = np.any(candidate != baseline, axis=1)
    outside = int(np.sum(changed & ~mask))
    if outside or not np.array_equal(candidate[:, 81:], baseline[:, 81:]):
        veto.append("窗口外或物体参考发生变化")
    model = tr.model
    pos = model.jnt_qposadr[model.jnt_limited.astype(bool)]
    lower, upper = model.jnt_range[model.jnt_limited.astype(bool)].T
    def excess(x):
        return np.maximum(0., np.maximum(lower - x[:,pos], x[:,pos] - upper))
    if np.any(excess(candidate) > excess(baseline) + 1e-9):
        veto.append("关节越界量增加")
    depths = _envelope(mj, tr, candidate, mask)
    if any(mm > env.get(pair, 0.) + 1e-4 for pair, mm in depths.items()):
        veto.append("窗口内存在新增或加深的物体对穿透峰值")
    tr.qpos[:] = candidate
    after = _check(events.run(tr, spec, stride=1))
    if any(after["counts"][k] > count for k, count in before["counts"].items()):
        veto.append("有禁项触发次数增加")
    if any(after["statuses"][k] != status for k, status in before["statuses"].items()
           if status in ("occurred", "clear", "unknown", "not_checked")):
        veto.append("原有事件、缺测状态或检查覆盖发生退化")
    if not after["order_ok"]:
        veto.append("已测事件的先后关系仍不满足要求")
    if ignite:
        idx, gap = after["events"]["index_on_slider"], after["events"]["clearance"]
        if before["order_ok"] or idx is None or gap is None or idx <= gap:
            veto.append("没有改善净空与食指接触顺序")
    elif not before["counts"]["leg_push"] or after["counts"]["leg_push"] != 0:
        veto.append("未消除腿部与椅子的原始几何接触")
    accepted = not veto
    if accepted:
        reference[sl] = candidate[:, :81]
    limits = ["只对运动学参考做局部检查，未验证真实接触力、动力学可跟踪性或整段通关。",
              "手部和道具时钟、触发滑块行程仍需独立验证。" if ignite else
              "椅子使用重建轨迹，扶手分区与承重未独立验证。"]
    if not accepted:
        reason = "、".join(veto)
    elif ignite:
        reason = (f"食指触及滑块从 F{before['events']['index_on_slider']} 调到 F{idx}，"
                  f"晚于净空 F{gap}。工具无接触上升及碰烛等独立疑点仍需复核。")
    else:
        reason = (f"腿部触椅从 {before['counts']['leg_push']} 帧降至 0 帧。"
                  f"双手触扶手仍在 F{after['events']['both_armrests_contact']}，承重未知。")
    details = dict(
        accepted=accepted, task_id=task_id, window=window, method=method,
        decision="保留局部候选" if accepted else "回滚至原参考",
        reason=reason,
        changed_frames=int(changed.sum()), outside_changed=outside,
        changed_channels=np.flatnonzero(np.any(candidate != baseline, axis=0)).tolist(),
        actual_window=tr.frames[changed][[0,-1]].tolist() if changed.any() else [],
        before=before, after=after, limits=limits, search=search, source="T_world_object",
        spec=spec["id"], version=spec["version"], training_executed=False,
    )
    return reference, details

