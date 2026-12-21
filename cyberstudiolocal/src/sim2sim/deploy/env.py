"""Deploy 环境：在 CPU MuJoCo 上按 Source（mjlab）的同一步内时序复现“观测 → 策略 → 控制器 → 物理 → 任务判定”。

移植说明：观测项、偏移 + EMA 动作、目标状态机与笼式掉落判定的逻辑移植自 Dex-SuperMimic
``src/dex_supermimic/tasks/dex_reorient``（Apache-2.0，Copyright 2026 Wuji Technology Co., Ltd.；许可与 NOTICE 见
third_party/dex_supermimic/）。改动：由 torch 批量实现改写为 numpy 单环境实现，参数改由环境画像提供，
增加观测/执行延迟与扰动注入。数值一致性由 S03 运动学逐项比较核对。

一步内的顺序（与 mjlab ManagerBasedRlEnv.step 一致，见环境画像 step_semantics）：
  1. 处理动作：raw = clip(default + clip(a,-1,1)·scale, soft_lo, soft_hi)；c = α·raw + (1-α)·c_prev；
     预热期（episode 步数 < warmup_steps）c = default；执行器目标 u = c - encoder_bias（可选执行延迟 k 步）
  2. decimation 次：写 ctrl → mj_step
  3. 步数 +1；判定结束：超时 / 掉落（用上一步的笼计数）/ 非有限值
  4. 更新笼计数（用 mj_step 留下的派生量，滞后一个物理子步，与 Source 相同）
  5. mj_forward；目标状态机更新；读接触传感器；计算观测并压入历史（可选观测延迟 k 步）

重置：先记下当前（重置前）标签姿态用于目标抽样（与上游 command reset 时序一致），mj_resetData → 写入初态 →
mj_forward → 目标状态机更新一次（dt=0）→ 观测（首帧填满历史）。
"""
from __future__ import annotations

import re
from collections import deque

import mujoco
import numpy as np

from .. import rot
from ..controllers import effective as controller_effective
from .model import apply_perturbation, load_model, name2id

OBS_FUNCS = {"joint_pos_limit_normalized", "joint_pos_target_error", "cube_pos_in_tag", "goal_rot_err_6d",
             "previous_raw_action"}
SENSOR_TERMS = {"joint_pos_limit_normalized", "joint_pos_target_error", "cube_pos_in_tag", "goal_rot_err_6d"}
BAD_WARNINGS = (mujoco.mjtWarning.mjWARN_BADQACC, mujoco.mjtWarning.mjWARN_BADQPOS, mujoco.mjtWarning.mjWARN_BADQVEL)
CMD_FIELDS = ["hold_counter", "goal_timer", "goal_reach_count", "in_success_window", "window_timer",
              "success_achieved", "goal_switched", "within_threshold"]


class DeployEnv:
    def __init__(self, model_path, profile: dict, *, perturb: dict | None = None, obs_delay: int = 0,
                 act_delay: int = 0, seed: int = 0, controller: dict | None = None):
        self.p = profile
        self.m = load_model(model_path)
        self.perturbation = apply_perturbation(self.m, profile, perturb)
        self.d = mujoco.MjData(self.m)
        mujoco.mj_forward(self.m, self.d)
        r, c, tl = profile["robot"], profile["controller"], profile["task_logic"]
        self.q_adr = np.asarray(r["qpos_adr"], dtype=int)
        self.v_adr = np.asarray(r["dof_adr"], dtype=int)
        self.ctrl_ids = np.asarray(r["ctrl_ids"], dtype=int)
        self.nj = len(self.q_adr)
        self.default_q = np.asarray(r["default_joint_pos"], dtype=np.float64)
        soft = np.asarray(r["soft_joint_pos_limits"], dtype=np.float64)
        self.lo, self.hi = soft[:, 0], soft[:, 1]
        self.center, self.half = 0.5 * (self.lo + self.hi), 0.5 * (self.hi - self.lo)
        self.mocap_id = int(r["mocap_id"])
        # 控制执行层：基线参数来自画像，候选版本（controllers.ControllerCandidate.v1 的 params）覆盖其中几项
        self.controller = controller_effective(c, controller)
        self.scale, self.alpha = self.controller["action_scale"], self.controller["ema_alpha"]
        self.warmup = self.controller["warmup_steps"]
        self.rate_limit = self.controller["rate_limit"]
        self.extrap = int(self.controller["obs_extrapolate_steps"])
        self.bias = np.asarray(c.get("encoder_bias") or np.zeros(self.nj), dtype=np.float64)
        self.decimation = int(profile["timing"]["decimation"])
        self.max_steps = int(profile["timing"]["max_episode_steps"])
        self.tag = name2id(self.m, mujoco.mjtObj.mjOBJ_SITE, tl["tag_site"])
        self.cube = name2id(self.m, mujoco.mjtObj.mjOBJ_BODY, profile["object"]["body"])
        cage = tl["cage"]
        self.cage_bodies = np.array([name2id(self.m, mujoco.mjtObj.mjOBJ_BODY, b) for b in cage["bodies"]])
        self.palm = int(self.cage_bodies[0])
        self.cage_cfg = cage
        self.thr = float(tl["success_threshold"])
        self.hold_steps = int(tl["success_hold_steps"])
        self.switch_delay = int(tl["goal_switch_delay"])
        self.min_goal_steps = int(tl.get("min_goal_steps", 0))
        self.terms = profile["observation"]["terms"]
        for t in self.terms:
            if t["func"] not in OBS_FUNCS:
                raise NotImplementedError(f"Deploy 尚未实现观测项 {t['func']}（{t['name']}）")
        self.H = max(int(t["history"]) for t in self.terms)
        self.sens_adr = np.asarray([s["adr"] for s in profile["contact_sensors"]], dtype=int)
        self.obs_delay, self.act_delay = int(obs_delay), int(act_delay)
        self.rng = np.random.default_rng(seed)
        self.goals: np.ndarray | None = None
        self.goal_ptr = 0
        self.goal_wraps = 0
        self.goal = np.array([1.0, 0, 0, 0])

    # ------------------------------------------------------------------ 状态
    def _cmd_reset(self):
        self.hold = 0
        self.goal_timer = 0
        self.reach = 0
        self.in_window = False
        self.window_timer = 0
        self.reward_hold = 0
        self.success = False
        self.switched = False
        self.within = False

    def cmd_array(self) -> np.ndarray:
        return np.array([self.hold, self.goal_timer, self.reach, int(self.in_window), self.window_timer,
                         int(self.success), int(self.switched), int(self.within)], dtype=np.int32)

    def _bad(self) -> int:
        return int(sum(self.d.warning[w].number for w in BAD_WARNINGS))

    def physics(self, u: np.ndarray) -> bool:
        """decimation 次物理子步。返回是否数值发散：MuJoCo 发散时会自动 mj_resetData 并只留警告，
        这里用“坏值警告计数变化或仿真时间倒退”识别，避免把被重置的状态当成真实轨迹。"""
        unstable = False
        for _ in range(self.decimation):
            n0, t0 = self._bad(), self.d.time
            self.d.ctrl[self.ctrl_ids] = u
            mujoco.mj_step(self.m, self.d)
            if self._bad() != n0 or self.d.time < t0:
                unstable = True
                break
        return unstable

    def tag_quat(self) -> np.ndarray:
        return rot.quat_from_matrix(self.d.site_xmat[self.tag].reshape(3, 3))

    def _next_goal(self, tag_quat: np.ndarray) -> np.ndarray:
        if self.goals is not None:
            if self.goal_ptr >= len(self.goals):
                self.goal_wraps += 1
                self.goal_ptr = 0
            g = self.goals[self.goal_ptr]
            self.goal_ptr += 1
            return np.asarray(g, dtype=np.float64)
        return rot.quat_mul(tag_quat, rot.random_quat_uniform(self.rng, 1)[0])

    # ------------------------------------------------------------------ 重置
    def sample_initial_state(self) -> dict:
        """按画像里的上游重置事件自行抽样初态（配对实验不用它，直接用 Source 记录的初态）。"""
        ev = {e["func"]: e["params"] for e in self.p["reset"]["events"]}
        r = self.p["robot"]
        root_pos = np.asarray(r["default_root_pos"], dtype=np.float64)
        root_quat = np.asarray(r["default_root_quat"], dtype=np.float64)
        pr = ev.get("reset_root_pose_about_world_axes")
        if pr is not None:
            keys = ("x", "y", "z", "roll", "pitch", "yaw")
            rng_ = np.array([pr["pose_range"].get(k, (0.0, 0.0)) for k in keys], dtype=np.float64)
            s = self.rng.random(6) * (rng_[:, 1] - rng_[:, 0]) + rng_[:, 0]
            delta = rot.quat_from_euler_xyz(s[3], s[4], s[5])
            pivot = np.asarray(pr.get("pivot_in_root", (0.0, 0.0, 0.0)), dtype=np.float64)
            center = root_pos + rot.quat_apply(root_quat, pivot)
            mpos = center + rot.quat_apply(delta, root_pos - center) + s[:3]
            mquat = rot.quat_mul(delta, root_quat)
        else:
            mpos, mquat = root_pos, root_quat
        q = self.default_q.copy()
        low = np.asarray(self.p["reset"]["joint_offset_low"])
        high = np.asarray(self.p["reset"]["joint_offset_high"])
        q = np.clip(q + low + self.rng.random(self.nj) * (high - low), self.lo, self.hi)
        o = self.p["object"]
        noise = float(ev.get("reset_object_orientation", {}).get("pos_noise", 0.0))
        opos = np.asarray(o["default_pos"], dtype=np.float64) + (self.rng.random(3) * 2 - 1) * noise
        oquat = rot.random_quat_uniform(self.rng, 1)[0]
        qpos = np.array(self.m.qpos0, dtype=np.float64)
        qpos[self.q_adr] = q
        qpos[o["qpos_adr"]:o["qpos_adr"] + 3] = opos
        qpos[o["qpos_adr"] + 3:o["qpos_adr"] + 7] = oquat
        return {"qpos": qpos, "qvel": np.zeros(self.m.nv), "mocap_pos": mpos, "mocap_quat": mquat}

    def reset(self, init: dict | None = None, goals: np.ndarray | None = None) -> np.ndarray:
        tag_old = self.tag_quat()
        mujoco.mj_resetData(self.m, self.d)
        init = init or self.sample_initial_state()
        self.d.qpos[:] = np.asarray(init["qpos"], dtype=np.float64)
        self.d.qvel[:] = np.asarray(init["qvel"], dtype=np.float64)
        self.d.mocap_pos[self.mocap_id] = np.asarray(init["mocap_pos"], dtype=np.float64)
        self.d.mocap_quat[self.mocap_id] = np.asarray(init["mocap_quat"], dtype=np.float64)
        self.goals = None if goals is None else np.asarray(goals, dtype=np.float64)
        self.goal_ptr, self.goal_wraps = 0, 0
        self._cmd_reset()
        self.goal = self._next_goal(tag_old)
        self.cage = 0.0
        self.ep_len = 0
        self.action = np.zeros(self.nj)
        self.prev_action = np.zeros(self.nj)
        self.prev_target = self.default_q.copy()
        self.target = self.default_q.copy()
        self.ctrl_fifo = deque([self.default_q - self.bias] * (self.act_delay + 1), maxlen=self.act_delay + 1)
        self.sens_fifo: deque = deque(maxlen=self.obs_delay + 1)
        self.deliv: deque = deque(maxlen=2)          # 最近两帧“送达策略”的传感快照（时延补偿外推用）
        self.hist = {t["name"]: deque(maxlen=max(int(t["history"]), 1)) for t in self.terms}
        mujoco.mj_forward(self.m, self.d)
        self._update_command()
        return self._observe()

    # ------------------------------------------------------------------ 一步
    def step(self, a: np.ndarray) -> tuple[np.ndarray, dict]:
        a = np.asarray(a, dtype=np.float64).reshape(self.nj)
        self.prev_action, self.action = self.action, a.copy()
        raw = np.clip(self.default_q + np.clip(a, -1.0, 1.0) * self.scale, self.lo, self.hi)
        smoothed = self.alpha * raw + (1.0 - self.alpha) * self.prev_target
        if self.rate_limit is not None:              # 候选：每控制步执行器目标变化限幅（EMA 之后）
            smoothed = self.prev_target + np.clip(smoothed - self.prev_target, -self.rate_limit, self.rate_limit)
        self.target = self.default_q.copy() if self.ep_len < self.warmup else smoothed
        self.prev_target = self.target.copy()
        self.ctrl_fifo.append(self.target - self.bias)
        u = self.ctrl_fifo[0]
        unstable = self.physics(u)
        self.ep_len += 1
        finite = not unstable and bool(np.all(np.isfinite(self.d.qpos)) and np.all(np.isfinite(self.d.qvel)))
        time_out = self.ep_len >= self.max_steps
        drop = self.cage >= self.cage_cfg["max_outside_steps"]
        outside = finite and self._cage_escape() > 0
        if outside:
            self.cage = min(self.cage + 1.0, self.cage_cfg["max_count"])
        else:
            self.cage = min(max(self.cage - self.cage_cfg["decay"], 0.0), self.cage_cfg["max_count"])
        reason = "drop" if drop else ("unstable" if not finite else ("timeout" if time_out else None))
        if finite:
            mujoco.mj_forward(self.m, self.d)
            self._update_command()
        obs = self._observe() if finite else np.full(self.obs_dim, np.nan, dtype=np.float32)
        return obs, {"done": reason is not None, "reason": reason, "ctrl": u.copy(), "outside": outside}

    @property
    def obs_dim(self) -> int:
        return int(self.p["observation"]["dim"])

    # ------------------------------------------------------------------ 任务逻辑
    def _cage_escape(self) -> float:
        """笼式包围盒越界距离（掌心系，读 mj_step 留下的派生量，与 Source 同样滞后一个物理子步）。"""
        d = self.d
        palm_pos, palm_quat = d.xpos[self.palm], d.xquat[self.palm]
        hand = rot.quat_apply_inverse(np.broadcast_to(palm_quat, (len(self.cage_bodies), 4)),
                                      d.xpos[self.cage_bodies] - palm_pos)
        cube = rot.quat_apply_inverse(palm_quat, d.xpos[self.cube] - palm_pos)
        c = self.cage_cfg
        lo = hand.min(axis=0) - c["margin"]
        hi = hand.max(axis=0) + c["margin"]
        hi[c["up_axis"]] = hand[:, c["up_axis"]].max() + c["up_margin"]
        return float(np.sum(np.maximum(lo - cube, 0) + np.maximum(cube - hi, 0)))

    def ori_error(self) -> float:
        return float(rot.quat_error_magnitude(self.d.xquat[self.cube], self.goal))

    def _update_command(self) -> None:
        goal_timer = self.goal_timer + 1
        within = self.ori_error() < self.thr
        approaching = not self.in_window
        hold = (self.hold + 1 if within else 0) if approaching else self.hold
        just = approaching and hold >= self.hold_steps
        in_window = self.in_window or just
        window_timer = 0 if just else self.window_timer
        hold = 0 if just else hold
        self.reach += int(just)
        self.success = just
        if in_window:
            window_timer += 1
        reward_hold = self.reward_hold + 1 if (in_window and within) else self.reward_hold
        reward_hold = 0 if just else reward_hold
        switch = in_window and window_timer >= self.switch_delay and goal_timer >= self.min_goal_steps
        if switch:
            self.goal = self._next_goal(self.tag_quat())
            in_window, window_timer, hold, goal_timer, reward_hold = False, 0, 0, 0, 0
        self.switched = switch
        self.within = within
        self.hold, self.goal_timer, self.in_window = hold, goal_timer, in_window
        self.window_timer, self.reward_hold = window_timer, reward_hold

    # ------------------------------------------------------------------ 观测
    def _sensors(self) -> dict:
        d = self.d
        return {"q": d.qpos[self.q_adr].copy(), "tag_pos": d.site_xpos[self.tag].copy(), "tag_quat": self.tag_quat(),
                "cube_pos": d.xpos[self.cube].copy(), "cube_quat": d.xquat[self.cube].copy()}

    def _term(self, func: str, s: dict) -> np.ndarray:
        if func == "joint_pos_limit_normalized":
            return np.clip((s["q"] - self.center) / (self.half + 1e-6), -1.0, 1.0)
        if func == "joint_pos_target_error":
            nq = np.clip((s["q"] - self.center) / (self.half + 1e-6), -1.0, 1.0)
            nt = np.clip((self.target - self.center) / (self.half + 1e-6), -1.0, 1.0)
            return nq - nt
        if func == "cube_pos_in_tag":
            return rot.quat_apply_inverse(s["tag_quat"], s["cube_pos"] - s["tag_pos"])
        if func == "goal_rot_err_6d":
            tinv = rot.quat_inv(s["tag_quat"])
            cube_t = rot.quat_mul(tinv, s["cube_quat"])
            goal_t = rot.quat_mul(tinv, self.goal)
            return rot.rot6d_last_rows(rot.quat_mul(cube_t, rot.quat_inv(goal_t)))
        if func == "previous_raw_action":
            return self.prev_action.copy()
        raise NotImplementedError(func)

    def frame(self) -> dict:
        """当前单帧各观测项（考虑观测延迟：传感量取 k 步前的快照，内部量取当前值）。"""
        self.sens_fifo.append(self._sensors())
        s = self.sens_fifo[0]
        now = self.sens_fifo[-1]
        self.deliv.append(s)
        if self.extrap and len(self.deliv) == 2:     # 候选：观测时延补偿（按最近两帧送达值线性外推 k 步）
            s = _extrapolate(self.deliv[-1], self.deliv[-2], self.extrap)
        return {t["name"]: self._term(t["func"], s if t["func"] in SENSOR_TERMS else now) for t in self.terms}

    def _observe(self) -> np.ndarray:
        fr = self.frame()
        parts = []
        for t in self.terms:
            h = self.hist[t["name"]]
            v = np.asarray(fr[t["name"]], dtype=np.float64)
            if not h:
                h.extend([v] * h.maxlen)
            else:
                h.append(v)
            parts.append(np.concatenate(list(h)))
        return np.concatenate(parts).astype(np.float32)

    # ------------------------------------------------------------------ 记录
    def snapshot(self) -> dict:
        return {"qpos": self.d.qpos.copy(), "qvel": self.d.qvel.copy(), "goal": self.goal.copy(),
                "cmd": self.cmd_array(), "cage": np.float32(self.cage),
                "contact": self.d.sensordata[self.sens_adr].astype(np.float32)}


def run_episode(env: DeployEnv, policy, *, init: dict | None = None, goals: np.ndarray | None = None,
                max_steps: int | None = None, actions: np.ndarray | None = None, ctrls: np.ndarray | None = None,
                record_obs: bool = False) -> dict:
    """闭环（policy）、动作回放（actions：原始动作序列）或执行器目标回放（ctrls：开环）。返回与 Source 同构的数组。"""
    obs = env.reset(init=init, goals=goals)
    rows: dict[str, list] = {}

    def add(**kw):
        for k, v in kw.items():
            rows.setdefault(k, []).append(np.asarray(v))

    add(**env.snapshot())
    if record_obs:
        add(obs=obs)
    T = int(max_steps or env.max_steps)
    if actions is not None:
        T = min(T, len(actions))
    if ctrls is not None:
        T = min(T, len(ctrls))
    reason = "truncated"
    steps = 0
    for t in range(T):
        if ctrls is not None:
            a = np.full(env.nj, np.nan)
            obs, info = _step_with_fixed_ctrl(env, np.asarray(ctrls[t], dtype=np.float64))
        else:
            a = actions[t] if actions is not None else policy(obs)
            obs, info = env.step(a)
        add(action=np.asarray(a, dtype=np.float32), target=env.target.copy(), ctrl=info["ctrl"], **env.snapshot())
        if record_obs:
            add(obs=obs)
        steps += 1
        if info["done"]:
            reason = info["reason"]
            break
    arrays = {k: np.stack(v) for k, v in rows.items()}
    return {"meta": {"steps": steps, "end_reason": reason, "goals_reached": int(env.reach),
                     "goal_wraps": env.goal_wraps}, "arrays": arrays}


def _step_with_fixed_ctrl(env: DeployEnv, u: np.ndarray) -> tuple[np.ndarray, dict]:
    """开环：直接给执行器目标（跳过策略与 EMA），其余时序同 step()。"""
    unstable = env.physics(u)
    env.ep_len += 1
    finite = not unstable and bool(np.all(np.isfinite(env.d.qpos)) and np.all(np.isfinite(env.d.qvel)))
    drop = env.cage >= env.cage_cfg["max_outside_steps"]
    outside = finite and env._cage_escape() > 0
    env.cage = min(env.cage + 1.0, env.cage_cfg["max_count"]) if outside else max(env.cage - env.cage_cfg["decay"], 0.0)
    reason = "drop" if drop else ("unstable" if not finite else ("timeout" if env.ep_len >= env.max_steps else None))
    if finite:
        mujoco.mj_forward(env.m, env.d)
        env._update_command()
    obs = env._observe() if finite else np.full(env.obs_dim, np.nan, dtype=np.float32)
    return obs, {"done": reason is not None, "reason": reason, "ctrl": u.copy(), "outside": outside}


def _extrapolate(s: dict, sp: dict, k: int) -> dict:
    """传感快照 s 按与上一帧 sp 的差线性外推 k 步（位置线性、姿态按相对旋转角缩放）。"""
    return {"q": s["q"] + k * (s["q"] - sp["q"]),
            "tag_pos": s["tag_pos"] + k * (s["tag_pos"] - sp["tag_pos"]),
            "cube_pos": s["cube_pos"] + k * (s["cube_pos"] - sp["cube_pos"]),
            "tag_quat": rot.quat_extrapolate(sp["tag_quat"], s["tag_quat"], k),
            "cube_quat": rot.quat_extrapolate(sp["cube_quat"], s["cube_quat"], k)}


def match_names(names: list[str], patterns) -> list[int]:
    return [i for i, n in enumerate(names) if any(re.fullmatch(p, n) for p in patterns)]
