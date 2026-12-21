"""与后端无关的仿真回路：指令零阶保持、物理步时延缓冲、传感器模型、开环/闭环 rollout。

时间约定：控制与传感 100 Hz；物理步 1 kHz。第 k 个控制周期先采样观测 q(t_k)，再发出指令；
指令在物理步分辨率上延迟 `delay` 秒后作用到执行器。探测前以初始指令保持 settle_s 秒。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

import numpy as np


@dataclass
class SensorModel:
    noise_std: float = 0.0
    quantization: float = 0.0
    bias: tuple[float, ...] = ()

    def apply(self, q: np.ndarray, rng: np.random.Generator | None) -> np.ndarray:
        out = np.array(q, dtype=float)
        if self.bias:
            out = out + np.asarray(self.bias[: len(out)])
        if self.noise_std > 0 and rng is not None:
            out = out + rng.normal(0.0, self.noise_std, size=out.shape)
        if self.quantization > 0:
            out = np.round(out / self.quantization) * self.quantization
        return out

    def to_dict(self) -> dict:
        return {"noise_std": self.noise_std, "quantization": self.quantization, "bias": list(self.bias)}


class Plant(Protocol):
    dt: float
    joints: list[str]
    actuators: list[str]

    def reset(self, q_init: np.ndarray) -> None: ...
    def step(self, u: np.ndarray, n: int = 1) -> None: ...
    def q(self) -> np.ndarray: ...
    def qd(self) -> np.ndarray: ...
    def act_force(self) -> np.ndarray: ...
    def tip(self) -> np.ndarray: ...
    def qpos_full(self) -> np.ndarray: ...


@dataclass
class SimResult:
    t: np.ndarray                    # (n,)
    cmd: np.ndarray                  # (n, nu) 发出的设定值
    applied: np.ndarray              # (n, nu) 控制周期起点实际作用的（延迟后）指令
    q_obs: np.ndarray                # (n, nj) 传感器读数（含噪声/量化）
    q_true: np.ndarray               # (n, nj) 特权：真实关节角
    qd: np.ndarray                   # (n, nj) 特权
    act_force: np.ndarray            # (n, nu) 特权
    tip: np.ndarray                  # (n, 3) 特权
    qpos_full: np.ndarray            # (n, nq) 回放用
    reference: np.ndarray | None = None
    meta: dict = field(default_factory=dict)

    def arrays(self, privileged: bool = True) -> dict[str, np.ndarray]:
        out = {"t": self.t, "cmd": self.cmd, "q_obs": self.q_obs}
        if self.reference is not None:
            out["reference"] = self.reference
        if privileged:
            out.update(applied=self.applied, q_true=self.q_true, qd=self.qd, act_force=self.act_force, tip=self.tip,
                       qpos_full=self.qpos_full)
        return out


Controller = Callable[[float, np.ndarray], np.ndarray]


def rollout(plant: Plant, *, rate_hz: float, duration_s: float, q_init: np.ndarray, u_init: np.ndarray,
            delay_s: float, settle_s: float, cmd: np.ndarray | None = None, controller: Controller | None = None,
            command_limits: np.ndarray | None = None, sensor: SensorModel | None = None,
            rng: np.random.Generator | None = None, cancel: Callable[[], None] | None = None) -> SimResult:
    """开环（cmd 给定）或闭环（controller(t, q_obs) -> 设定值）rollout。"""
    dt = plant.dt
    decim = max(1, int(round(1.0 / (rate_hz * dt))))
    if abs(1.0 / (rate_hz * dt) - decim) > 1e-6:
        raise ValueError(f"控制频率 {rate_hz} Hz 不能整除物理频率 {1.0 / dt:g} Hz（会造成时间伸缩）")
    # 分数时延：物理步 j 作用 (1-f)·S(j-d) + f·S(j-d-1)，使响应对时延连续可微（便于联合辨识）
    d_float = max(delay_s, 0.0) / dt
    d = int(np.floor(d_float + 1e-9))
    frac = float(d_float - d) if d_float - d > 1e-9 else 0.0
    n = int(round(duration_s * rate_hz))
    nu, nj = len(plant.actuators), len(plant.joints)
    sensor = sensor or SensorModel()
    u_init = np.asarray(u_init, dtype=float)

    plant.reset(np.asarray(q_init, dtype=float))
    n_settle = int(round(settle_s / dt))
    if n_settle:
        plant.step(u_init, n_settle)

    t = np.arange(n) / rate_hz
    cmd_out = np.zeros((n, nu))
    applied = np.zeros((n, nu))
    q_obs = np.zeros((n, nj))
    q_true = np.zeros((n, nj))
    qd = np.zeros((n, nj))
    force = np.zeros((n, nu))
    tip = np.zeros((n, 3))
    qfull0 = plant.qpos_full()
    qfull = np.zeros((n, qfull0.shape[0]))
    sps = np.empty((n, nu))   # 每个控制周期发出的设定值（零阶保持）
    lo = hi = None
    if command_limits is not None:
        lo, hi = command_limits[:, 0], command_limits[:, 1]

    for k in range(n):
        if cancel is not None and k % 50 == 0:
            cancel()
        qt = plant.q()
        q_true[k] = qt
        qd[k] = plant.qd()
        force[k] = plant.act_force()
        tip[k] = plant.tip()
        qfull[k] = plant.qpos_full()
        obs = sensor.apply(qt, rng)
        q_obs[k] = obs
        sp = np.asarray(cmd[k] if cmd is not None else controller(t[k], obs), dtype=float)  # type: ignore[misc]
        if lo is not None:
            sp = np.clip(sp, lo, hi)
        cmd_out[k] = sp
        sps[k] = sp
        base = k * decim
        # 一个控制周期内作用值最多变化两次：按相同值分段整块推进（mj_step nstep）
        i = 0
        prev_u = None
        run = 0
        for i in range(decim):
            src = base + i - d
            ua = sps[src // decim] if src >= 0 else u_init
            if frac:
                sb = src - 1
                ub = sps[sb // decim] if sb >= 0 else u_init
                u = (1.0 - frac) * ua + frac * ub
            else:
                u = ua
            if i == 0:
                applied[k] = u
            if prev_u is None or np.array_equal(u, prev_u):
                run += 1
            else:
                plant.step(prev_u, run)
                run = 1
            prev_u = u
        plant.step(prev_u, run)
    return SimResult(t=t, cmd=cmd_out, applied=applied, q_obs=q_obs, q_true=q_true, qd=qd, act_force=force,
                     tip=tip, qpos_full=qfull, meta={"decimation": decim, "delay_steps": d_float, "physics_dt": dt,
                                                    "rate_hz": rate_hz, "settle_s": settle_s,
                                                    "sensor": sensor.to_dict()})
