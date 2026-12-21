"""F501 运动学证据。独立于 v0.2.0 的顺序检查，区分几何观察、明确矛盾、缺证项。

本模块只分析参考或以参考物体配合候选机器人姿态。不能由输入轨迹证明物理成功。
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from . import events, trace
from .adapter import preset

TRACKS = ("T_world_object", "T_task_object")
_TASKS = ("01_ignite", "02_chair")


def _task_id(task):
    key = task if isinstance(task, str) else task.get("id")
    if key not in _TASKS:
        raise ValueError("只接受 01_ignite 或 02_chair")
    return key


def _free_address(model, body):
    b = model.body(body)
    j = int(b.jntadr[0])
    if j < 0 or model.jnt_type[j] != mj.mjtJoint.mjJNT_FREE:
        raise ValueError(f"{body} 缺少自由关节")
    return int(model.jnt_qposadr[j])


def _prepare(package, task, prediction):
    root = Path(package)
    if isinstance(task, dict):
        task = task.get("task", task)
    key = _task_id(task)
    if isinstance(task, str):
        task = json.loads((root / "tasks" / key / "task.json").read_text())
    if task.get("id") != key or task.get("scene_id") != "F501":
        raise ValueError("任务与 F501 场景不匹配")
    tr = trace.load_package(root, task)
    if tr.meta.get("scene_id") != "F501" or _free_address(tr.model, "igniter") != 81:
        raise ValueError("请使用 F501 Apollo 场景与 81 维机器人姿态")
    if "frame_inclusive" in task:
        lo, hi = task["frame_inclusive"]
        if not np.array_equal(tr.frames, np.arange(lo, hi + 1)):
            raise ValueError("任务声明的原始帧范围与参考切片不一致")
    if prediction is not None:
        q = np.asarray(prediction, dtype=float)
        if q.shape != (len(tr.qpos), 81) or not np.isfinite(q).all():
            raise ValueError("prediction 应与任务逐帧对齐，形状为 [N,81] 且数值有限")
        tr.qpos[:, :81] = q
    tr.meta.update(T_world_target=task["T_world_target"],
                   robot_track="prediction" if prediction is not None else "apollo_qpos")
    manifest = json.loads((root / "manifest.json").read_text())
    return tr, manifest, root / manifest["reference"]["aligned"], slice(*task["sequence_slice"])


def _branch(prepared, object_track, variants):
    if object_track not in TRACKS:
        raise ValueError("object_track 必须是 T_world_object 或 T_task_object")
    tr, manifest, path, segment = prepared
    q = tr.qpos.copy()
    with np.load(path, allow_pickle=False) as seq:
        names = seq["object_names"].tolist()
        if object_track not in seq.files:
            raise ValueError(f"参考缺少 {object_track}，不能替用另一版物体轨迹")
        poses = seq[object_track][segment]
        for body in ("igniter", "chair0"):
            keys = [k for k in names if manifest["objects"].get(k) == body]
            if len(keys) != 1:
                raise ValueError(f"物体轨迹与 {body} 无法唯一对应")
            transform = poses[:, names.index(keys[0])]
            R = transform[:, :3, :3]
            if (not np.isfinite(transform).all() or not np.allclose(R.swapaxes(1, 2) @ R, np.eye(3), atol=1e-6)
                    or not np.allclose(np.linalg.det(R), 1) or not np.allclose(transform[:, 3], [0, 0, 0, 1])):
                raise ValueError(f"{object_track} 中 {body} 的刚体变换无效")
            adr = _free_address(tr.model, body)
            q[:, adr:adr + 3] = transform[:, :3, 3]
            q[:, adr + 3:adr + 7] = np.array([trace._mat2quat(r) for r in R])
    result = replace(tr, qpos=q, meta=tr.meta | {"object_track": object_track})
    return trace.apply_variants(result, variants or [])


def load_trace(package: Path, task: str | dict, *, object_track: str, variants=None, prediction=None) -> trace.Trace:
    """prediction 只替换任务分段 [N,81] 的机器人姿态，负例在选好物体轨迹后应用。"""
    return _branch(_prepare(package, task, prediction), object_track, variants)


def _runs(mask):
    edges = np.diff(np.r_[0, mask, 0])
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    return starts, ends


def _longest(mask):
    starts, ends = _runs(mask)
    return int((ends - starts).max(initial=0))


def _first(frames, mask):
    return int(frames[np.argmax(mask)]) if mask.any() else None


def _contact(ev, a, b):
    return np.array([(a, b) in row.pairs for row in ev.frames])


def _pose(tr, body):
    i = _free_address(tr.model, body)
    q = tr.qpos[:, i:i + 7]
    return q[:, :3] * 1000, Rotation.from_quat(q[:, [4, 5, 6, 3]])


def _release(tr, touching, xyz, rot):
    # 末次接触之后的连续无接触尾段。物体轨迹由参考给定，静止也不能证明自由释放后的稳定。
    hits = np.flatnonzero(touching)
    obs = dict(final_separation_frame=None, post_release_frames=0, post_release_seconds=None,
               post_release_max_drift_mm=None, post_release_max_rotation_deg=None)
    if not len(hits) or hits[-1] == len(touching) - 1:
        return obs
    i = hits[-1] + 1
    obs.update(final_separation_frame=int(tr.frames[i]), post_release_frames=int(len(xyz) - i),
               post_release_seconds=float(tr.t[-1] - tr.t[i]))
    if i < len(touching) - 1:
        obs.update(post_release_max_drift_mm=float(np.linalg.norm(xyz[i:] - xyz[i], axis=1).max()),
                   post_release_max_rotation_deg=float(np.rad2deg((rot[i].inv() * rot[i:]).magnitude()).max()))
    return obs


def _chair(ev, spec):
    tr = ev.tr
    # 仅借用 v0.2.0 的扶手区域与拉椅时窗。全时窗计数，不用“曾经连续 5 帧”代替过程。
    window = next(e["window"] for e in spec["events"] if e["id"] == "both_armrests_contact")
    w = next((x for x in tr.windows if x["name"] == window), None)
    if w is None or not 0 <= w["first"] <= w["last"] < len(tr.frames):
        raise ValueError("缺少完整拉椅窗口")
    use = slice(w["first"], w["last"] + 1)
    frames = tr.frames[use]
    left = _contact(ev, "L_hand", "armrest_L")[use]
    right = _contact(ev, "R_hand", "armrest_R")[use]
    both, zero = left & right, ~(left | right)
    hands = _contact(ev, "L_hand", "chair") | _contact(ev, "R_hand", "chair")
    legs = _contact(ev, "legs", "chair")
    torso = _contact(ev, "torso", "chair")
    back = _contact(ev, "L_hand", "backrest") | _contact(ev, "R_hand", "backrest")
    xyz, rot = _pose(tr, "chair0")
    z = rot.as_matrix()[:, 2, 2]
    tilt = np.rad2deg(np.arccos(np.clip(z, -1, 1)))
    delta = xyz[-1, :2] - xyz[0, :2]
    obs = dict(pull_frames=len(frames), pull_window=[int(frames[0]), int(frames[-1])],
               armrest_contact_frames=dict(both=int(both.sum()), one=int((left ^ right).sum()), zero=int(zero.sum())),
               longest_both_frames=_longest(both), longest_zero_frames=_longest(zero),
               no_hand_chair_frames=int((~hands[use]).sum()), leg_contact_frames=int(legs.sum()),
               leg_contact_first_frame=_first(tr.frames, legs), leg_contact_pull_frames=int(legs[use].sum()),
               torso_contact_frames=int(torso.sum()), backrest_contact_frames=int(back.sum()),
               horizontal_mm=float(np.linalg.norm(delta)), max_tilt_deg=float(tilt.max()), final_tilt_deg=float(tilt[-1]),
               max_rise_mm=float(xyz[:, 2].max() - xyz[0, 2]), target_progress_mm=None, target_error_mm=None,
               target_distance_mm=None, target_direction=None, **_release(tr, hands, xyz, rot))
    starts, ends = _runs(~hands[use])
    if len(starts):
        j = int(np.argmax(ends - starts))
        obs["longest_no_hand_interval"] = [int(frames[starts[j]]), int(frames[ends[j] - 1])]
    else:
        obs["longest_no_hand_interval"] = None
    issues, failed = [], []
    if not both.any():
        failed.append("no_bilateral_armrest_contact_in_window")
    if zero.any():
        issues.append("pull_window_without_armrest_contact")
    if legs.any():
        issues.append("leg_chair_contact")
    if back.any():
        issues.append("hand_backrest_contact")
    if torso.any():
        issues.append("torso_chair_contact")
    if (z <= 0).any():
        failed.append("chair_up_axis_horizontal_or_inverted")
    if hands[-1]:
        issues.append("hand_chair_contact_at_end")
    target = tr.meta.get("T_world_target")
    if target is not None:
        T = np.asarray(target, float)
        if T.shape != (4, 4) or not np.isfinite(T).all():
            raise ValueError("T_world_target 必须是有限的 4×4 变换")
        goal = 1000 * T[:3, 3]
        axis = goal[:2] - xyz[0, :2]
        length = float(np.linalg.norm(axis))
        obs.update(target_distance_mm=length, target_error_mm=float(np.linalg.norm(goal - xyz[-1])))
        if length > 0:
            projection = float(delta @ (axis / length))
            obs.update(target_progress_mm=projection, target_direction="outward" if projection > 0 else "non_outward")
            if projection <= 0:
                failed.append("no_outward_progress")
    unknown = ["both_armrests_loaded", "leg_compensation", "backrest_grasp", "chair_pulled_upright",
               "hands_released", "chair_stable", "neighbour_disturbance"]
    return obs, issues, failed, unknown


def _ignite(ev, spec):
    tr = ev.tr
    criteria = {e["id"]: e for e in spec["events"]}

    def first_proxy(key, after=None):
        p = criteria[key]
        return ev.first(p["when"], min_frames=p.get("min_frames", 1), window=p.get("window"), after=after)[1]

    def frame(i):
        return int(tr.frames[i]) if i is not None else None

    lift = first_proxy("left_lift")
    clearance = first_proxy("clearance", lift) if lift is not None else None
    slider = _contact(ev, "L_index", "trigger")
    guard = _contact(ev, "L_index", "guard")
    table = _contact(ev, "igniter", "round_table")
    hand = _contact(ev, "L_hand", "igniter")
    candle = _contact(ev, "L_hand", "candles") | _contact(ev, "igniter", "candles")
    xyz, rot = _pose(tr, "igniter")
    near = {key: frame(first_proxy("tip_near_" + key)) for key in ("wick3", "wick2", "wick1")}
    obs = dict(slider_contact_first_frame=_first(tr.frames, slider), slider_contact_frames=int(slider.sum()),
               slider_contact_proxy_first_frame=frame(first_proxy("index_on_slider")),
               guard_contact_first_frame=_first(tr.frames, guard), guard_contact_frames=int(guard.sum()),
               guard_without_slider_frames=int((guard & ~slider).sum()),
               grip_lift_proxy_first_frame=frame(lift), clearance_proxy_first_frame=frame(clearance),
               wick_proximity_first_frame=near, candle_contact_frames=int(candle.sum()),
               table_contact_frames=int(table.sum()), table_contact_first_frame=_first(tr.frames, table),
               table_proximity_proxy_first_frame=frame(first_proxy("table_support")),
               **_release(tr, hand, xyz, rot))
    issues, failed = [], []
    # 旧规则的 moving 使用三维速度，另列 z 向上运动，避免把平移和下降也标作升高。
    rule = next(e for e in spec["forbidden"] if e["id"] == "unheld_rise")
    pickup = next((w for w in tr.windows if w["name"] == rule["window"]), None)
    if pickup is not None:
        absent = np.zeros(len(hand), bool)
        for i in range(pickup["first"], pickup["last"] + 1):
            absent[i] = ev.holds(rule["when"], i)
        rising = absent & (np.diff(xyz[:, 2], prepend=xyz[0, 2]) > 0)
        obs.update(no_hand_motion_proxy_frames=int(absent.sum()), no_hand_rising_proxy_frames=int(rising.sum()),
                   no_hand_motion_proxy_first_frame=_first(tr.frames, absent))
        if _longest(absent) >= rule["min_frames"]:
            issues.append("motion_without_left_hand_contact")
    if clearance is not None and slider[:clearance].any():
        issues.append("slider_contact_before_clearance_proxy")
    if candle.any():
        issues.append("candle_contact")
    if not slider.any():
        issues.append("no_slider_contact_observed")
    if not table.any():
        issues.append("no_round_table_contact_observed")
    if hand[-1]:
        issues.append("hand_igniter_contact_at_end")
    unknown = ["left_lift_loaded", "index_in_aperture", "slider_force", "trigger_stroke", "wick3", "wick2", "wick1",
               "table_support", "release", "stable", "candle_toppling", "neighbour_disturbance"]
    return obs, issues, failed, unknown


def assess_trace(tr: trace.Trace, *, object_track: str) -> dict:
    """运动学观察。status 只可为 failed 或 unknown，保留明确矛盾和缺证项的独立列表。"""
    key = _task_id(tr.meta["task"])
    if object_track not in TRACKS or tr.meta.get("object_track", "T_world_object") != object_track:
        raise ValueError("object_track 与实际加载的物体轨迹不符")
    if (tr.kind not in ("kinematic_reference", "counterexample")
            or tr.meta.get("source_kind", "kinematic_reference") != "kinematic_reference"):
        raise ValueError("该入口只接受运动学参考及其几何负例")
    if tr.frames is None or len(tr.frames) != len(tr.qpos) or not len(tr.frames) or np.any(np.diff(tr.frames) != 1):
        raise ValueError("需要连续完整的原始帧号")
    if len(tr.t) != len(tr.frames) or not np.isfinite(tr.t).all() or np.any(np.diff(tr.t) <= 0):
        raise ValueError("需要与轨迹对齐且严格递增的时间戳")
    if not np.isfinite(tr.qpos).all() or np.any(np.linalg.norm(tr.qpos[:, 3:7], axis=1) == 0):
        raise ValueError("姿态包含非有限值或无效基座四元数")
    spec = preset("f501-apollo/" + key)
    if spec["version"] != "0.2.0":
        raise ValueError("应绑定 v0.2.0 的分组与几何条件")
    ev = events.Evaluator(tr, spec)
    obs, issues, failed, unknown = (_chair if key == "02_chair" else _ignite)(ev, spec)
    return dict(schema_version="F501KinematicAssessment.v1", task=key, object_track=object_track,
                robot_track=tr.meta.get("robot_track", "unspecified"), geometry_spec=spec["version"],
                evidence="fixture" if tr.kind == "counterexample" else "human",
                status="failed" if failed else "unknown", observations=obs, issues=issues, failures=failed,
                unknown=unknown, scope="运动学参考的几何诊断。物体轨迹来自外部参考，未验证承重、动力学或释放后稳定。")


def evaluate(package: Path, task: str | dict, *, object_track: str, variants=None, prediction=None) -> dict:
    tr = load_trace(package, task, object_track=object_track, variants=variants, prediction=prediction)
    return assess_trace(tr, object_track=object_track)


def evaluate_both(package: Path, task: str | dict, *, variants=None, prediction=None) -> dict:
    """同一场景、机器人姿态和帧号，分别配合重建估计与经调整的任务参考。"""
    prepared = _prepare(package, task, prediction)
    return {key: assess_trace(_branch(prepared, key, variants), object_track=key) for key in TRACKS}
