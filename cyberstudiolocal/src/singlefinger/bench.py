"""任务：T0–T3 主线、T4–T6 扩展占位的协议，T0 的参考与回合，判定器。协议的冻结与成功率口径在核心（cyberstudio/bench.py）。

控制器只读可部署观测；判定器只用真实机器人也能测到的量（关节编码器），仿真特权量仅作诊断。
"""
from __future__ import annotations

import numpy as np

from cyberstudio.physics import SensorModel, TwinTemplate
from cyberstudio.physics.controllers import Reference, make_controller
from cyberstudio.schemas import SplitSpec, TaskSpec, Threshold

T0_RATE = 100.0
T0_DURATION = 4.0
T0_WINDOW = (0.5, 4.0)


def _robust_splits(reference_status="available") -> list[SplitSpec]:
    return [
        SplitSpec(name="train", dimension="reference", status="available",
                  description="控制器整定用参考（多正弦 0.3–1.2 Hz）"),
        SplitSpec(name="dev", dimension="reference", status="available",
                  description="同分布开发集，种子与 train 不重叠"),
        SplitSpec(name="heldout_unseen", dimension="reference", status=reference_status,
                  description="未见参考族：梯形保持 + 1.2–2.0 Hz 段，整定时从不使用"),
        SplitSpec(name="dynamics_perturbed", dimension="dynamics", status="available",
                  description="隐藏目标的扰动族（摩擦、时延、质量偏移），用于鲁棒性评测",
                  config={"target": "hidden/finger-h1-perturbed"}),
        SplitSpec(name="object_generalization", dimension="object", status="reserved",
                  description="物体集划分（T1–T3 适用；单指 T0 不涉及物体）"),
        SplitSpec(name="zero_shot_real", dimension="domain", status="reserved",
                  description="冻结策略零样本迁移到真实 CyberHand（Real 适配器到位后启用）"),
        SplitSpec(name="few_shot_adaptation", dimension="adaptation", status="reserved",
                  description="给定等额真机/隐藏探测预算后的适配；单列首次部署与适配后成功率",
                  config={"adaptation_budget": {"hidden_probes": 4}}),
    ]


def default_tasks() -> list[TaskSpec]:
    t0 = TaskSpec(
        task_id="T0", version=1, title="单指跟踪", en="FINGER TRACKING", tier="main", robot="finger-v1",
        purpose="测量单指对给定轨迹的跟踪能力及响应延迟。",
        init_conditions="单指由参考首帧对应的指令初态开始，先保持 0.5 s；随后执行已知幅频的目标序列。",
        pass_rule="计分窗内 MCP/PIP 平均 RMSE、最大滞后与最大误差均低于冻结阈值，且关节不越界。",
        thresholds=[
            Threshold(metric="rmse_rad", op="<", value=0.035, unit="rad", note="MCP/PIP 均方根误差平均"),
            Threshold(metric="lag_ms", op="<", value=20.0, unit="ms", note="互相关估计的最大通道滞后"),
            Threshold(metric="max_err_rad", op="<", value=0.12, unit="rad"),
            Threshold(metric="limit_violations", op="==", value=0, unit="count"),
        ],
        scoring_window_s=list(T0_WINDOW), duration_s=T0_DURATION, control_rate_hz=T0_RATE,
        controller_observation_set="deployable", scorer_observations=["q_obs(mcp,pip)", "reference"],
        privileged_in_sim_only=["q_true", "qd", "act_force", "params"],
        splits=_robust_splits(), eval_seeds=[11, 23, 47], episodes_per_seed=5, runnable=True,
        failure_evidence="跟踪超差、延迟超限、越界的时间窗；目标/实测曲线与指令时钟。",
        diagnostics="目标/响应曲线、RMSE、滞后、超调、失败窗。", owner="平台 / 物理建模 · 机械组提供先验")
    blocked = ["多指灵巧手模型（CyberHand URDF 预计 12/10，或参考灵巧手）",
               "Mimic 通用参考追踪控制器", "物体位姿与接触观测"]
    t1 = TaskSpec(task_id="T1", version=1, title="指尖捏合", en="PRECISION PINCH", tier="main", robot="hand-tbd",
                  purpose="验证拇指与食指能否按参考建立稳定接触。",
                  init_conditions="拇指与食指从指定预抓位接近已定位物体。",
                  pass_rule="两指均建立指定接触，独立持物达到规定时长，滑移与物体位移低于限值。",
                  thresholds=[Threshold(metric="hold_s", op=">=", value=2.0, unit="s", note="草案"),
                              Threshold(metric="slip_mm", op="<", value=5.0, unit="mm", note="草案")],
                  scorer_observations=["contacts(thumb,index)", "object_pose"], splits=_robust_splits("reserved"),
                  blocked_by=blocked, failure_evidence="接触出现先后、双指重叠接触时长、相对位移、掉落或超时。",
                  owner="Retarget · 接触锚点 / Mimic · 持物控制")
    t2 = TaskSpec(task_id="T2", version=1, title="稳定抓握", en="STABLE GRASP", tier="main", robot="hand-tbd",
                  purpose="检查多指持物能否承受预先约定的扰动。",
                  init_conditions="由受支撑物体开始，形成多指抓握，移除支撑并施加约定扰动。",
                  pass_rule="保持及扰动窗口内无掉落，末态位姿在容差内。",
                  thresholds=[Threshold(metric="drop", op="==", value=0, unit="bool", note="草案"),
                              Threshold(metric="final_pos_err_mm", op="<", value=10.0, unit="mm", note="草案")],
                  scorer_observations=["object_pose", "disturbance_log"], splits=_robust_splits("reserved"),
                  blocked_by=blocked, failure_evidence="物体轨迹、保持时间、扰动大小与时刻、滑移/掉落率。",
                  owner="Mimic · 鲁棒控制 / 平台 · 扰动评测")
    t3 = TaskSpec(task_id="T3", version=1, title="单轴转球", en="AXIAL ROTATION", tier="main", robot="hand-tbd",
                  purpose="验证手指在连续接触切换中能否稳定转动物体。",
                  init_conditions="稳定持球，给定旋转轴、方向、目标角与时间窗。",
                  pass_rule="沿规定轴达到目标角并保持，轴外偏差在容差内，全程持球（对话草案：180°、10 s、±10°、保持 1 s）。",
                  thresholds=[Threshold(metric="rotation_deg", op=">=", value=170.0, unit="deg", note="180±10 草案"),
                              Threshold(metric="off_axis_deg", op="<", value=10.0, unit="deg", note="草案"),
                              Threshold(metric="hold_s", op=">=", value=1.0, unit="s", note="草案"),
                              Threshold(metric="drop", op="==", value=0, unit="bool")],
                  duration_s=10.0, scorer_observations=["object_orientation", "contacts"],
                  splits=_robust_splits("reserved"), blocked_by=blocked,
                  failure_evidence="连续解包的有符号转角、轴外偏差、接触切换与掉落帧。",
                  owner="Retarget · 接触参考 / Mimic · 手物追踪")
    ext = [
        TaskSpec(task_id="T4", version=1, title="方块旋转", en="CUBE REORIENTATION", tier="advanced", robot="hand-tbd",
                 purpose="物体姿态与重抓握（进阶）。", init_conditions="待定义", pass_rule="待定义", blocked_by=blocked),
        TaskSpec(task_id="T5", version=1, title="转笔", en="PEN SPINNING", tier="challenge", robot="hand-tbd",
                 purpose="动态操作（挑战，不阻塞主线）。", init_conditions="待定义", pass_rule="待定义", blocked_by=blocked),
        TaskSpec(task_id="T6", version=1, title="双手拧瓶盖", en="BIMANUAL CAP", tier="challenge", robot="hand-tbd",
                 purpose="人体、语义、双手触觉的完整耦合；固定基座不支持双手时仅做重定向与任务准备。",
                 init_conditions="待定义", pass_rule="待定义", blocked_by=blocked + ["双手平台"]),
    ]
    return [t0, t1, t2, t3, *ext]


# ---------------------------------------------------------------- T0 参考与执行

def t0_reference(split: str, seed: int, episode: int = 0, duration: float = T0_DURATION, rate: float = T0_RATE) -> dict:
    """按 (split, seed, episode) 确定性生成 MCP/PIP 关节参考（RobotReference.v1）。"""
    rng = np.random.default_rng([sum(map(ord, split)), seed, episode])  # 不用 hash()：进程间随机化
    n = int(round(duration * rate))
    t = np.arange(n) / rate
    centers = np.array([0.65, 0.75])
    vals = np.zeros((n, 2))
    if split == "heldout_unseen":
        for j in range(2):
            amp = rng.uniform(0.25, 0.4)
            f = rng.uniform(1.2, 2.0)
            tri = 2 * np.abs((t * 0.5 + rng.uniform(0, 1)) % 1 - 0.5) * 2 - 1     # 三角波
            hold = np.clip(1.6 * tri, -1, 1)                                     # 梯形保持
            vals[:, j] = centers[j] + amp * 0.6 * hold + 0.08 * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28))
    else:
        for j in range(2):
            comps = rng.integers(2, 4)
            freqs = rng.uniform(0.3, 1.2, size=comps)
            amps = rng.uniform(0.08, 0.2, size=comps)
            ph = rng.uniform(0, 2 * np.pi, size=comps)
            vals[:, j] = centers[j] + np.sum(amps[None] * np.sin(2 * np.pi * freqs[None] * t[:, None] + ph[None]), 1)
    vals[:, 0] = np.clip(vals[:, 0], -0.25, 1.50)
    vals[:, 1] = np.clip(vals[:, 1], 0.05, 1.65)
    return {"schema_version": "RobotReference.v1", "reference_id": f"t0-{split}-s{seed}-e{episode}",
            "robot_version": "finger-v1", "artifact_kind": "reference", "dt": 1.0 / rate, "n": n,
            "channels": [{"name": "joint_pos:mcp", "kind": "joint_pos", "units": "rad", "frame": "joint"},
                         {"name": "joint_pos:pip", "kind": "joint_pos", "units": "rad", "frame": "joint"}],
            "values": vals.round(6).tolist(), "producer": "builtin.t0.reference@1", "split": split,
            "quality_labels": {"generator": "multisine" if split != "heldout_unseen" else "trapezoid+sine"}}


def run_t0_episode(template: TwinTemplate, params: dict, controller_pkg: dict, reference: dict, *,
                   sensor: SensorModel | None = None, rng=None, cancel=None, safety: bool = False) -> dict:
    vals = np.asarray(reference["values"], dtype=float)
    ref = Reference(vals, reference["dt"])
    ctl = make_controller(controller_pkg, ref)
    filt = None
    if safety:     # 目标侧安全滤波：控制器输出先经限幅/限速再下发
        from cyberstudio.physics.probes import SafetyFilter
        filt = SafetyFilter(template.actuators, template.command_limits, 1.0 / reference["dt"], vals[0])
        raw = ctl
        ctl = lambda t, obs: filt(raw(t, obs))  # noqa: E731
    duration = reference["n"] * reference["dt"]
    sim = template.simulate(params, q0_cmd=vals[0], duration_s=duration, rate_hz=1.0 / reference["dt"],
                            settle_s=0.5, controller=ctl, sensor=sensor, rng=rng, cancel=cancel)
    out = sim.arrays(privileged=True)
    out["reference"] = vals
    if filt is not None:
        out["safety_interventions"] = np.array([filt.interventions])
    return out


def _lag(x, y, dt, max_lag=0.12):
    from cyberstudio.sysid.compare import lag_seconds
    return lag_seconds(x, y, dt, max_lag)


def score_t0(traj: dict, spec: dict) -> dict:
    """单个 episode 判定。traj 至少含 t, reference(n,2), q_obs(n,≥2)。"""
    t = np.asarray(traj["t"])
    ref = np.asarray(traj["reference"])
    q = np.asarray(traj["q_obs"])[:, :2]
    w0, w1 = spec.get("scoring_window_s") or list(T0_WINDOW)
    m = (t >= w0) & (t <= w1)
    err = q[m] - ref[m]
    dt = float(t[1] - t[0])
    rmse_ch = np.sqrt(np.mean(err ** 2, axis=0))
    lags = [_lag(ref[m, j], q[m, j], dt) for j in range(2)]
    lag_ms = max((abs(l) * 1000 for l in lags if l is not None), default=None)
    limits = [(-0.35, 1.60), (0.0, 1.75)]
    viol = int(sum(np.sum((q[:, j] < lo - 1e-3) | (q[:, j] > hi + 1e-3)) for j, (lo, hi) in enumerate(limits)))
    metrics = {"rmse_rad": float(np.mean(rmse_ch)), "rmse_mcp": float(rmse_ch[0]), "rmse_pip": float(rmse_ch[1]),
               "lag_ms": lag_ms, "max_err_rad": float(np.max(np.abs(err))), "limit_violations": viol}
    ok = True
    reason = "goal_reached"
    names = {"rmse_rad": "tracking_rmse_exceeded", "lag_ms": "lag_exceeded", "max_err_rad": "max_error_exceeded",
             "limit_violations": "joint_limit_violation"}
    for th in spec.get("thresholds", []):
        v = metrics.get(th["metric"])
        if v is None:
            ok, reason = False, f"{th['metric']}_unmeasurable"
            break
        passed = {"<": v < th["value"], "<=": v <= th["value"], ">": v > th["value"], ">=": v >= th["value"],
                  "==": abs(v - th["value"]) < 1e-9}[th["op"]]
        if not passed:
            ok, reason = False, names.get(th["metric"], f"{th['metric']}_failed")
            break
    # 失败证据：误差超过最大误差阈值一半的连续时间窗
    thr = next((th["value"] for th in spec.get("thresholds", []) if th["metric"] == "max_err_rad"), 0.12) / 2
    e = np.max(np.abs(q - ref), axis=1)
    bad = (e > thr) & (t >= w0)
    windows = []
    i = 0
    while i < len(bad):
        if bad[i]:
            j = i
            while j + 1 < len(bad) and bad[j + 1]:
                j += 1
            windows.append([float(t[i]), float(t[j]), "跟踪超差", float(e[i:j + 1].max())])
            i = j + 1
        else:
            i += 1
    return {"result": "success" if ok else "failure", "terminal_reason": reason, "metrics": metrics,
            "failure_windows": windows[:8]}


# ---------------------------------------------------------------- T1–T3 判定器（用合成测例核对，等待真实轨迹）

def score_t1(traj: dict, spec: dict) -> dict:
    t = np.asarray(traj["t"])
    both = np.asarray(traj["contact_thumb"], bool) & np.asarray(traj["contact_index"], bool)
    dt = float(t[1] - t[0])
    run = best = 0
    for b in both:
        run = run + 1 if b else 0
        best = max(best, run)
    hold_s = best * dt
    obj = np.asarray(traj["object_pos"])
    slip_mm = float(np.max(np.linalg.norm(obj - obj[0], axis=1)) * 1000)
    metrics = {"hold_s": hold_s, "slip_mm": slip_mm}
    return _judge(metrics, spec, {"hold_s": "contact_lost", "slip_mm": "slip_exceeded"})


def score_t2(traj: dict, spec: dict) -> dict:
    z = np.asarray(traj["object_pos"])[:, 2]
    drop = int(np.any(z < traj.get("drop_height", -0.05)))
    err = float(np.linalg.norm(np.asarray(traj["object_pos"])[-1] - np.asarray(traj["object_goal"])) * 1000)
    return _judge({"drop": drop, "final_pos_err_mm": err}, spec, {"drop": "dropped", "final_pos_err_mm": "pose_error"})


def score_t3(traj: dict, spec: dict) -> dict:
    """axis_angle: 绕规定轴的有符号角（rad，可能卷绕）；off_axis: 轴外偏差（rad）。"""
    t = np.asarray(traj["t"])
    ang = np.unwrap(np.asarray(traj["axis_angle"]))
    rot = np.degrees(ang - ang[0]) * traj.get("direction", 1)
    off = float(np.degrees(np.max(np.abs(traj["off_axis"]))))
    target = 170.0
    reached = np.where(rot >= target)[0]
    hold = 0.0
    if reached.size:
        i = reached[0]
        stay = rot[i:] >= target
        k = np.argmin(stay) if not stay.all() else len(stay)
        hold = float(k * (t[1] - t[0]))
    drop = int(np.any(np.asarray(traj.get("dropped", [0]))))
    return _judge({"rotation_deg": float(rot.max()), "off_axis_deg": off, "hold_s": hold, "drop": drop}, spec,
                  {"rotation_deg": "target_not_reached", "off_axis_deg": "off_axis_exceeded",
                   "hold_s": "hold_too_short", "drop": "dropped"})


def _judge(metrics: dict, spec: dict, names: dict) -> dict:
    for th in spec.get("thresholds", []):
        v = metrics.get(th["metric"])
        ok = v is not None and {"<": v < th["value"], "<=": v <= th["value"], ">": v > th["value"],
                                ">=": v >= th["value"], "==": abs(v - th["value"]) < 1e-9}[th["op"]]
        if not ok:
            return {"result": "failure", "terminal_reason": names.get(th["metric"], th["metric"]), "metrics": metrics,
                    "failure_windows": []}
    return {"result": "success", "terminal_reason": "goal_reached", "metrics": metrics, "failure_windows": []}


SCORERS = {"T0": score_t0, "T1": score_t1, "T2": score_t2, "T3": score_t3}
