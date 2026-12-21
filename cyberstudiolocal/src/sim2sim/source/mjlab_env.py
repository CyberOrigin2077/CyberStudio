"""Source 环境：上游 mjlab（MuJoCo Warp）回放环境的记录器、模型导出与环境画像提取。

原则：
- 环境配置原样使用上游 ``make_env_cfg(play=True)``；我们只改两处并写进产物：``auto_reset=False``（由记录器显式
  reset，mjlab 保证两种流程等价）与 ``seed``。
- 记录器只读环境状态，不写仿真状态。唯一的可选干预是“目标注入”：用实验方预先抽样的世界系目标替换上游
  ``_sample_goal_in_world``。上游目标是“掌心标签系内均匀随机”，而 SO(3) 均匀分布左乘任意固定旋转仍是均匀分布，
  所以注入不改变目标分布，只让 Source 与 Deploy 拿到同一串目标。
- 导出的 MJB 是 mjlab 实际交给 MuJoCo Warp 的同一个编译模型（含 mjlab 选项），Deploy 环境直接载入它。
"""
from __future__ import annotations

import hashlib
import json
import platform
import re
import time
from pathlib import Path

import numpy as np

TASK = "hand2-reorient"
COMMAND = "reorient_command"
ACTION_TERM = "joint_pos"


# ------------------------------------------------------------------ 构建与导出
# 扰动因素 → 上游训练配置里的随机化事件与区间参数名（play 配置去掉了这些事件，这里按需加回，区间退化为单点）
SOURCE_FACTORS = {"friction": ("robot_friction", "ranges"), "object_mass": ("object_mass", "scale_range"),
                  "kp": ("pd_gains", "kp_range"), "kd": ("pd_gains", "kd_range")}


def perturb_events(full_cfg, perturb: dict) -> dict:
    """用上游训练时同一个随机化函数、同一组几何体/刚体/执行器选择，施加单点扰动（startup 事件，区间 [v, v]）。"""
    import copy
    unknown = sorted(set(perturb) - set(SOURCE_FACTORS))
    if unknown:
        raise ValueError(f"Source 不支持的扰动：{unknown}；可用：{sorted(SOURCE_FACTORS)}（观测延迟目前只在 Deploy 中实现）")
    out = {}
    for factor in ("friction", "object_mass"):
        if factor in perturb:
            name, key = SOURCE_FACTORS[factor]
            term = copy.deepcopy(full_cfg.events[name])
            term.params = {**term.params, key: (float(perturb[factor]), float(perturb[factor]))}
            out[f"s2s_{factor}"] = term
    if "kp" in perturb or "kd" in perturb:      # Kp、Kd 同属一个上游事件；合成一个，避免两个事件互相覆盖
        term = copy.deepcopy(full_cfg.events["pd_gains"])
        kp, kd = float(perturb.get("kp", 1.0)), float(perturb.get("kd", 1.0))
        term.params = {**term.params, "kp_range": (kp, kp), "kd_range": (kd, kd), "distribution": "uniform"}
        out["s2s_pd_gains"] = term
    return out


def candidate_action_cfg(orig, params: dict | None, act_delay: int, step_dt: float):
    """把上游动作项配置换成候选版本（参数缺省即基线值）。"""
    from dataclasses import fields

    from ..controllers import validate_params
    from .candidate_action import CandidateEMAActionCfg
    p = validate_params(params)
    if p.get("obs_extrapolate_steps"):
        raise ValueError("观测时延补偿（obs_extrapolate_steps）目前只在 Deploy 中实现")
    kw = {f.name: getattr(orig, f.name) for f in fields(orig) if f.init}
    if p.get("action_scale") is not None:
        kw["action_scale"] = float(p["action_scale"])
    if p.get("ema_alpha") is not None:
        kw["ema_alpha"] = float(p["ema_alpha"])
    if p.get("warmup_steps") is not None:
        kw["warmup_time_s"] = int(p["warmup_steps"]) * float(step_dt)
    return CandidateEMAActionCfg(**kw, rate_limit=p.get("rate_limit"), act_delay=int(act_delay))


def build_env(num_envs: int, device: str, *, control_hz: int = 50, seed: int = 0, task: str = TASK,
              perturb: dict | None = None, controller: dict | None = None, act_delay: int = 0):
    """perturb：{"friction"|"object_mass"|"kp"|"kd": 倍数}；controller：候选控制器参数；act_delay：执行延迟（控制步）。
    三者都不给时与上游 play 配置完全相同（只改 auto_reset 与 seed）。"""
    from dex_supermimic.tasks.dex_reorient.config.task import make_env_cfg
    from mjlab.envs import ManagerBasedRlEnv
    cfg = make_env_cfg(num_envs, control_hz, play=True, task=task)
    cfg.auto_reset = False
    cfg.seed = int(seed)
    if perturb:
        full = make_env_cfg(num_envs, control_hz, play=False, task=task)
        cfg.events.update(perturb_events(full, perturb))
    upstream = None
    if controller or act_delay:
        from dex_supermimic.tasks.dex_reorient.mdp.actions import warmup_steps
        step_dt = cfg.decimation * cfg.sim.mujoco.timestep
        orig = cfg.actions[ACTION_TERM]
        upstream = {"action_scale": float(orig.action_scale), "ema_alpha": float(orig.ema_alpha),
                    "warmup_steps": int(warmup_steps(orig.warmup_time_s, step_dt))}
        cfg.actions[ACTION_TERM] = candidate_action_cfg(orig, controller, act_delay, step_dt)
    env = ManagerBasedRlEnv(cfg, device=device)
    env._s2s_upstream_controller = upstream     # 环境画像里的 controller 段始终记上游基线值（候选参数另记）
    return env


def applied_model_ratios(env, world: int = 0) -> dict:
    """读回第 world 个并行环境里实际生效的模型参数，与编译模型（名义值）逐项求比值：只报告发生变化的条目。
    用来核对扰动确实生效（不靠配置推断）。"""
    m = env.sim.mj_model
    fields = {"geom_friction[:,0]": ("geom_friction", 0), "body_mass": ("body_mass", None),
              "actuator_gainprm[:,0]": ("actuator_gainprm", 0), "actuator_biasprm[:,1]": ("actuator_biasprm", 1),
              "actuator_biasprm[:,2]": ("actuator_biasprm", 2)}
    out = {}
    for label, (name, col) in fields.items():
        cur = getattr(env.sim.model, name, None)
        if cur is None:
            continue
        cur = cur.detach().cpu().numpy() if hasattr(cur, "detach") else np.asarray(cur)
        nom = np.asarray(getattr(m, name), dtype=np.float64)
        if cur.ndim == nom.ndim + 1:            # 按并行环境展开的字段：(nworld, ...)；未展开时第一维为 1
            cur = cur[world if cur.shape[0] > world else 0]
        val = np.asarray(cur if col is None else cur[..., col], dtype=np.float64).reshape(-1)
        nom = (nom if col is None else nom[..., col]).reshape(-1)
        mask = np.abs(nom) > 1e-12
        ratio = np.where(mask, val / np.where(mask, nom, 1.0), 1.0)
        changed = np.flatnonzero(np.abs(ratio - 1.0) > 1e-6)
        out[label] = {"changed": int(changed.size), "ids": changed.tolist(),
                      "ratio_min": None if not changed.size else round(float(ratio[changed].min()), 6),
                      "ratio_max": None if not changed.size else round(float(ratio[changed].max()), 6)}
    return out


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def export_model(env, out_dir: str | Path) -> dict:
    import mujoco
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    m = env.sim.mj_model
    mjb = out / "model.mjb"
    mujoco.mj_saveModel(m, str(mjb), None)
    info = {"mjb": mjb.name, "mjb_sha256": _sha256_bytes(mjb.read_bytes()), "mujoco_version": mujoco.__version__,
            "nq": m.nq, "nv": m.nv, "nu": m.nu, "nmocap": m.nmocap, "nbody": m.nbody, "ngeom": m.ngeom,
            "nsite": m.nsite, "nsensor": m.nsensor}
    spec = getattr(env.scene, "spec", None)
    if spec is not None:
        try:
            xml = spec.to_xml()
            (out / "model.xml").write_text(xml)
            info["xml"] = "model.xml"
            info["xml_note"] = "仅供阅读：网格以资源名引用，单独载入需同目录网格文件；Deploy 以 MJB 为准"
        except Exception as e:  # noqa: BLE001 - 只影响可读副本
            info["xml_error"] = str(e)[:300]
    return info


def _names(m, objtype, n):
    import mujoco
    return [mujoco.mj_id2name(m, objtype, i) for i in range(n)]


def extract_profile(env, *, control_hz: int) -> dict:
    """从运行中的上游环境提取 Deploy 需要的全部参数（全部按名字记录，不写死关节数）。"""
    import mujoco
    m = env.sim.mj_model
    robot, obj = env.scene["robot"], env.scene["object"]
    act = env.action_manager.get_term(ACTION_TERM)
    cmd = env.command_manager.get_term(COMMAND)
    cfg = env.cfg
    jn = _names(m, mujoco.mjtObj.mjOBJ_JOINT, m.njnt)
    bn = _names(m, mujoco.mjtObj.mjOBJ_BODY, m.nbody)
    sn = _names(m, mujoco.mjtObj.mjOBJ_SITE, m.nsite)
    an = _names(m, mujoco.mjtObj.mjOBJ_ACTUATOR, m.nu)
    q_adr = [int(x) for x in robot.indexing.joint_q_adr.tolist()]
    v_adr = [int(x) for x in robot.indexing.joint_v_adr.tolist()]
    ctrl_ids = [int(x) for x in robot.indexing.ctrl_ids.tolist()]
    target_ids = [int(x) for x in act._target_ids.tolist()]
    joint_names = [jn[int(np.where(m.jnt_qposadr == a)[0][0])] for a in q_adr]
    soft = robot.data.soft_joint_pos_limits[0].detach().cpu().numpy()
    default_q = robot.data.default_joint_pos[0].detach().cpu().numpy()
    robot_root = bn[int(robot.indexing.root_body_id)]
    obj_root = bn[int(obj.indexing.root_body_id)]
    obj_jnt = int(m.body_jntadr[int(obj.indexing.root_body_id)])
    r_def = robot.data.default_root_state[0].detach().cpu().numpy()
    o_def = obj.data.default_root_state[0].detach().cpu().numpy()

    cage = env.reward_manager.get_term_cfg("cage_escape")
    cage_cfg = cage.params["robot_cfg"]
    cage_bodies = [bn[int(robot.indexing.body_ids[i])] for i in cage_cfg.body_ids]
    from dex_supermimic.tasks.dex_reorient.mdp import cage as cage_mod
    drop_cfg = env.termination_manager.get_term_cfg("cage_drop")

    # 观测项（顺序、维度、历史长度）
    om = env.observation_manager
    terms = []
    for name, dim in zip(om.active_terms["policy"], om.group_obs_term_dim["policy"]):
        tcfg = om._group_obs_term_cfgs["policy"][om.active_terms["policy"].index(name)]
        terms.append({"name": name, "func": tcfg.func.__name__, "dim": int(np.prod(dim)) // max(tcfg.history_length, 1),
                      "history": int(tcfg.history_length),
                      "noise": None if tcfg.noise is None or not om.cfg["policy"].enable_corruption else repr(tcfg.noise),
                      "params": {k: v for k, v in (tcfg.params or {}).items() if isinstance(v, (int, float, str))}})

    # 重置事件（Deploy 自己抽样时用；配对实验直接用 Source 记录的初态）
    resets = []
    for name in env.event_manager.active_terms.get("reset", []):
        tc = env.event_manager.get_term_cfg(name)
        p = {}
        for k, v in (tc.params or {}).items():
            if isinstance(v, (int, float, str, bool)) or v is None:
                p[k] = v
            elif isinstance(v, (tuple, list)):
                p[k] = list(v)
            elif isinstance(v, dict):
                p[k] = {kk: list(vv) if isinstance(vv, (tuple, list)) else vv for kk, vv in v.items()}
        resets.append({"name": name, "func": tc.func.__name__, "params": p})
    jr = next((r for r in resets if r["func"] == "reset_joints_within_limits_range"), None)
    low = np.zeros(len(joint_names))
    high = np.zeros(len(joint_names))
    if jr:
        for pat, (lo, hi) in jr["params"].get("position_range", {}).items():
            for i, j in enumerate(joint_names):
                if re.fullmatch(pat, j.split("/")[-1]):
                    low[i], high[i] = lo, hi

    contact = []
    for i in range(m.nsensor):
        name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_SENSOR, i) or ""
        if name.endswith("_found"):
            contact.append({"name": name, "adr": int(m.sensor_adr[i]), "dim": int(m.sensor_dim[i])})

    return {
        "schema_version": "Sim2SimEnvProfile.v1",
        "task": TASK,
        "timing": {"physics_dt": float(m.opt.timestep), "decimation": int(cfg.decimation),
                   "control_dt": float(env.step_dt), "control_hz": int(control_hz),
                   "max_episode_steps": int(env.max_episode_length)},
        "solver": {"integrator": int(m.opt.integrator), "cone": int(m.opt.cone), "solver": int(m.opt.solver),
                   "iterations": int(m.opt.iterations), "ls_iterations": int(m.opt.ls_iterations),
                   "tolerance": float(m.opt.tolerance), "ccd_iterations": int(m.opt.ccd_iterations),
                   "impratio": float(m.opt.impratio), "nconmax": cfg.sim.nconmax, "njmax": cfg.sim.njmax},
        "robot": {"joint_names": joint_names, "actuator_names": [an[c] for c in ctrl_ids],
                  "qpos_adr": q_adr, "dof_adr": v_adr, "ctrl_ids": ctrl_ids, "action_target_ids": target_ids,
                  "default_joint_pos": default_q.tolist(), "soft_joint_pos_limits": soft.tolist(),
                  "root_body": robot_root, "mocap_id": int(m.body_mocapid[int(robot.indexing.root_body_id)]),
                  "default_root_pos": r_def[:3].tolist(), "default_root_quat": r_def[3:7].tolist(),
                  "kp": [float(m.actuator_gainprm[c, 0]) for c in ctrl_ids],
                  "kd_bias": [float(m.actuator_biasprm[c, 2]) for c in ctrl_ids],
                  "force_limit": [float(m.actuator_forcerange[c, 1]) for c in ctrl_ids]},
        "object": {"body": obj_root, "joint": jn[obj_jnt], "qpos_adr": int(m.jnt_qposadr[obj_jnt]),
                   "dof_adr": int(m.jnt_dofadr[obj_jnt]), "default_pos": o_def[:3].tolist(),
                   "default_quat": o_def[3:7].tolist()},
        "controller": {"type": "joint_position_offset_ema",
                       **(getattr(env, "_s2s_upstream_controller", None) or {
                           "action_scale": float(act._action_scale), "ema_alpha": float(act._ema_alpha),
                           "warmup_steps": int(act._warmup_steps)}),
                       "clip_raw": [-1.0, 1.0], "target_clip": "soft_joint_pos_limits",
                       "encoder_bias": robot.data.encoder_bias[0].detach().cpu().numpy().tolist()},
        "observation": {"group": "policy", "concatenate": "per_term_history_oldest_first",
                        "history_fill_on_reset": "first_frame", "terms": terms,
                        "dim": int(sum(t["dim"] * max(t["history"], 1) for t in terms))},
        "task_logic": {"type": "inhand_reorient",
                       "tag_site": sn[int(robot.indexing.site_ids[cmd.tag_site_id])],
                       "palm_body": bn[int(robot.indexing.body_ids[cmd.palm_body_id])],
                       "success_threshold": float(cmd.cfg.success_threshold),
                       "success_hold_steps": int(cmd.cfg.success_hold_steps),
                       "goal_switch_delay": int(cmd.cfg.goal_switch_delay),
                       "min_goal_steps": int(cmd._min_goal_steps()),
                       "goal_distribution": "uniform_SO3_in_tag_frame",
                       "cage": {"bodies": cage_bodies, "margin": float(cage.params.get("margin", 0.01)),
                                "up_margin": float(cage_mod._CAGE_UP_MARGIN),
                                "up_axis": int(cage.params.get("up_axis", 1)),
                                "decay": float(cage.params.get("counter_decay_rate", 0.5)),
                                "max_count": float(cage.params.get("max_count", 15.0)),
                                "max_outside_steps": int(drop_cfg.params["max_outside_steps"])}},
        "reset": {"events": resets, "joint_offset_low": low.tolist(), "joint_offset_high": high.tolist()},
        "contact_sensors": contact,
        "step_semantics": {
            "order": ["process_action", "decimation x (apply ctrl, mj_step)", "episode_len+=1",
                      "terminations (derived quantities stale by one substep)",
                      "rewards incl. cage counter update (stale)", "reset done envs", "forward",
                      "command update (dt=0 for freshly reset envs)", "sense", "observations"],
            "cage_drop_uses_previous_counter": True,
        },
    }


# ------------------------------------------------------------------ 目标注入
def install_goal_queues(env, goals: list[np.ndarray]) -> dict:
    """goals[e] 为第 e 个并行环境的世界系目标序列 (K,4)。用尽时循环并计数。"""
    import torch
    cmd = env.command_manager.get_term(COMMAND)
    state = {"ptr": [0] * env.num_envs, "wraps": [0] * env.num_envs,
             "goals": [np.asarray(g, dtype=np.float64) for g in goals]}

    def sample(env_ids):
        ids = env_ids.detach().cpu().tolist() if hasattr(env_ids, "tolist") else list(env_ids)
        rows = []
        for e in ids:
            g = state["goals"][e]
            k = state["ptr"][e]
            if k >= len(g):
                state["wraps"][e] += 1
                k = 0
            rows.append(g[k])
            state["ptr"][e] = k + 1
        cmd.goal_quat_w[env_ids] = torch.as_tensor(np.stack(rows), dtype=cmd.goal_quat_w.dtype,
                                                    device=cmd.goal_quat_w.device)

    cmd._sample_goal_in_world = sample
    return state


def reset_goal_queue(state: dict, e: int, goals: np.ndarray) -> None:
    state["goals"][e] = np.asarray(goals, dtype=np.float64)
    state["ptr"][e] = 0
    state["wraps"][e] = 0


# ------------------------------------------------------------------ 记录
def _t(x):
    return x.detach().cpu().numpy()


class _Ep:
    def __init__(self):
        self.rows: dict[str, list] = {}

    def add(self, **kw):
        for k, v in kw.items():
            self.rows.setdefault(k, []).append(np.asarray(v))

    def arrays(self) -> dict:
        return {k: np.stack(v) for k, v in self.rows.items()}


def _fetch(env, sens_idx: np.ndarray) -> dict:
    """每步把全部并行环境的状态整批取回 CPU（一次同步），再按环境切片。"""
    d = env.sim.data
    cmd = env.command_manager.get_term(COMMAND)
    counter = getattr(env, "_cage_penalty_counter", None)
    import torch
    c = torch.stack([cmd.hold_counter, cmd.goal_timer, cmd.goal_reach_count, cmd.in_success_window.int(),
                     cmd.window_timer, cmd.success_achieved.int(), cmd.goal_switched.int(),
                     cmd.within_threshold.int()], dim=-1)
    return {"qpos": _t(d.qpos).astype(np.float64), "qvel": _t(d.qvel).astype(np.float64),
            "goal": _t(cmd.goal_quat_w).astype(np.float64), "cmd": _t(c).astype(np.int32),
            "cage": np.zeros(env.num_envs, np.float32) if counter is None else _t(counter).astype(np.float32),
            "contact": _t(d.sensordata)[:, sens_idx].astype(np.float32)}


def _snapshot(env, e: int, sens_idx: np.ndarray, fetched: dict | None = None) -> dict:
    f = fetched if fetched is not None else _fetch(env, sens_idx)
    return {k: v[e] for k, v in f.items()}


CMD_FIELDS = ["hold_counter", "goal_timer", "goal_reach_count", "in_success_window", "window_timer",
              "success_achieved", "goal_switched", "within_threshold"]


def run_episodes(env, policy, *, n_episodes: int, max_steps: int | None = None, profile: dict,
                 goal_state: dict | None = None, goal_lists: list[np.ndarray] | None = None,
                 action_lists: list[np.ndarray] | None = None, record_obs: bool = False,
                 log_every: int = 0) -> list[dict]:
    """并行跑满 n_episodes 个回合并逐步记录。policy(obs_tensor)->action_tensor；action_lists 给定时按回合回放原始动作。

    goal_lists[i] 是第 i 个回合的目标序列（需配合 install_goal_queues）；回合 i 分配给最先空出的并行环境。
    """
    import torch
    E = env.num_envs
    T_max = int(max_steps or env.max_episode_length)
    sens_idx = np.array([c["adr"] for c in profile["contact_sensors"]], dtype=np.int64)
    cmd = env.command_manager.get_term(COMMAND)
    act_term = env.action_manager.get_term(ACTION_TERM)
    ctrl_ids = torch.as_tensor(profile["robot"]["ctrl_ids"], device=env.device)
    d = env.sim.data
    episodes: list[dict] = []
    started = 0
    slot_ep: list[int | None] = [None] * E
    bufs: list[_Ep | None] = [None] * E
    steps = [0] * E
    meta: list[dict] = [dict() for _ in range(E)]

    def begin(e: int, obs_row):
        nonlocal started
        slot_ep[e] = started
        bufs[e] = _Ep()
        steps[e] = 0
        meta[e] = {"episode": started, "env_slot": e,
                   "mocap_pos": _t(d.mocap_pos[e]).astype(np.float64).tolist(),
                   "mocap_quat": _t(d.mocap_quat[e]).astype(np.float64).tolist()}
        snap = _snapshot(env, e, sens_idx)
        bufs[e].add(**snap)
        if record_obs:
            bufs[e].add(obs=_t(obs_row).astype(np.float32))
        started += 1

    # 第一轮：所有槽位先配目标、再 reset
    if goal_state is not None and goal_lists is not None:
        for e in range(E):
            reset_goal_queue(goal_state, e, goal_lists[e % len(goal_lists)] if e < n_episodes else goal_lists[0])
    obs, _ = env.reset()
    for e in range(E):
        if started < n_episodes:
            begin(e, obs["policy"][e])
        else:
            slot_ep[e] = None
    t0 = time.time()
    total_steps = 0
    while any(s is not None for s in slot_ep):
        with torch.no_grad():
            if action_lists is not None:
                a = torch.zeros(E, act_term.action_dim, device=env.device)
                for e in range(E):
                    if slot_ep[e] is not None:
                        seq = action_lists[slot_ep[e]]
                        if steps[e] < len(seq):
                            a[e] = torch.as_tensor(seq[steps[e]], device=env.device)
            else:
                a = policy(obs["policy"])
        obs, _, terminated, time_out, _ = env.step(a)
        total_steps += 1
        tgt = _t(act_term.processed_action).astype(np.float64)
        ctrl = _t(d.ctrl[:, ctrl_ids]).astype(np.float64)
        a_np = _t(a).astype(np.float32)
        obs_np = _t(obs["policy"]).astype(np.float32) if record_obs else None
        drop = _t(env.termination_manager.get_term("cage_drop"))
        nan = _t(env.termination_manager.get_term("nan_guard"))
        time_out_np = _t(time_out)
        fetched = _fetch(env, sens_idx)
        done_ids = []
        for e in range(E):
            if slot_ep[e] is None:
                continue
            snap = _snapshot(env, e, sens_idx, fetched)
            bufs[e].add(action=a_np[e], target=tgt[e], ctrl=ctrl[e], **snap)
            if record_obs:
                bufs[e].add(obs=obs_np[e])
            steps[e] += 1
            reason = None
            if bool(drop[e]):
                reason = "drop"
            elif bool(nan[e]):
                reason = "nan"
            elif bool(time_out_np[e]):
                reason = "timeout"
            elif steps[e] >= T_max or (action_lists is not None and steps[e] >= len(action_lists[slot_ep[e]])):
                reason = "truncated"
            if reason:
                arr = bufs[e].arrays()
                meta[e].update(steps=steps[e], end_reason=reason,
                               goals_reached=int(arr["cmd"][-1][2]),
                               goal_wraps=(goal_state["wraps"][e] if goal_state else 0))
                episodes.append({"meta": meta[e], "arrays": arr})
                done_ids.append(e)
        # 已无回合可领的空闲槽位仍在步进；它们结束时也必须 reset，否则 mjlab 拒绝下一步
        ended = (terminated | time_out).detach().cpu().numpy()
        idle_done = [e for e in range(E) if slot_ep[e] is None and bool(ended[e])]
        if idle_done:
            env.reset(env_ids=torch.as_tensor(idle_done, device=env.device, dtype=torch.long))
            obs = env.obs_buf
        if done_ids:
            ids = torch.as_tensor(done_ids, device=env.device, dtype=torch.long)
            # 按槽位顺序给接下来的回合编号；begin() 以同一顺序领取编号，目标序列与回合一一对应
            for j, e in enumerate(done_ids):
                nxt_idx = started + j
                if nxt_idx < n_episodes and goal_state is not None and goal_lists is not None:
                    reset_goal_queue(goal_state, e, goal_lists[nxt_idx])
            obs, _ = env.reset(env_ids=ids)
            for e in done_ids:
                if started < n_episodes:
                    begin(e, obs["policy"][e])
                else:
                    slot_ep[e] = None
        if log_every and total_steps % log_every == 0:
            print(f"[source] step {total_steps} episodes {len(episodes)}/{n_episodes} "
                  f"{(time.time() - t0) / total_steps * 1000:.1f} ms/step", flush=True)
    episodes.sort(key=lambda r: r["meta"]["episode"])
    return episodes


def host_info(device: str) -> dict:
    info = {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(),
            "device": device}
    try:
        import torch
        info["torch"] = torch.__version__
        if device.startswith("cuda") and torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
            info["cuda"] = torch.version.cuda
    except Exception:  # noqa: BLE001
        pass
    for mod in ("mujoco", "mujoco_warp", "warp", "mjlab"):
        try:
            info[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001
            info[mod] = None
    return info


def dump_json(path: str | Path, obj) -> None:
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2))
