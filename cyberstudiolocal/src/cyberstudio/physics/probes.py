"""探测激励：阶跃 / 扫频 / 多正弦 / PRBS / 斜坡 / 保持，以及执行前的安全校验。

安全约束在目标侧执行（Hidden/Real 适配器调用 validate_probe），客户端不能绕过。
"""
from __future__ import annotations

import numpy as np

from ..schemas import ProbeSpec

MAX_STEP = 0.6          # rad：单次阶跃幅值上限
MAX_SLEW = 12.0         # rad/s：连续波形的最大指令变化率
MARGIN = 0.03           # rad：距指令限位的安全裕量
MAX_DURATION = 8.0      # s
MAX_SETTLE = 2.0        # s：探测前保持时长上限（否则一次探测可跑任意久且无法取消）


def _amp(params: dict, ch: str, default: float) -> float:
    a = params.get("amplitude", default)
    if isinstance(a, dict):
        return float(a.get(ch, default))
    return float(a)


def generate(probe: ProbeSpec, actuators: list[str] | tuple[str, ...]) -> np.ndarray:
    """返回 (n, nu) 设定值序列（控制频率）。未参与通道保持 q0。"""
    rate = probe.rate_hz
    n = int(round(probe.duration_s * rate))
    t = np.arange(n) / rate
    T = probe.duration_s
    rng = np.random.default_rng(probe.seed)
    out = np.zeros((n, len(actuators)))
    pr = probe.params
    for j, ch in enumerate(actuators):
        q0 = float(probe.q0.get(ch, 0.0))
        out[:, j] = q0
        if ch not in probe.channels:
            continue
        A = _amp(pr, ch, 0.2)
        k = probe.kind
        if k == "step":
            t_step = float(pr.get("t_step", 0.25 * T))
            # 多通道阶跃可错开，便于区分耦合
            t_step += float(pr.get("stagger", 0.0)) * probe.channels.index(ch)
            out[t >= t_step, j] = q0 + A
            if pr.get("return", True):
                t_back = float(pr.get("t_return", 0.65 * T)) + float(pr.get("stagger", 0.0)) * probe.channels.index(ch)
                out[t >= t_back, j] = q0
        elif k == "chirp":
            f0, f1 = float(pr.get("f0", 0.5)), float(pr.get("f1", 4.0))
            phase = 2 * np.pi * (f0 * t + (f1 - f0) * t ** 2 / (2 * T))
            env = np.clip(t / 0.15, 0, 1)  # 软起步，避免初始指令突变
            out[:, j] = q0 + A * env * np.sin(phase)
        elif k == "multisine":
            freqs = np.asarray(pr.get("freqs", [0.5, 1.3, 2.9, 5.3]), dtype=float)
            ph = -np.pi * np.arange(len(freqs)) * (np.arange(len(freqs)) + 1) / len(freqs)  # Schroeder 相位
            ph = ph + rng.uniform(0, 2 * np.pi) * (j + 1)
            sig = np.sum(np.sin(2 * np.pi * freqs[None, :] * t[:, None] + ph[None, :]), axis=1)
            env = np.clip(t / 0.15, 0, 1)
            out[:, j] = q0 + A * env * sig / max(np.max(np.abs(sig)), 1e-9)
        elif k == "prbs":
            hold = max(float(pr.get("min_hold_s", 0.15)), 1.0 / rate)
            nh = int(round(hold * rate))
            levels = rng.choice([-1.0, 1.0], size=n // nh + 2)
            sig = np.repeat(levels, nh)[:n]
            out[:, j] = q0 + A * sig
        elif k == "ramp":
            rise = float(pr.get("rise_s", T / 2))
            tri = np.where(t < rise, t / rise, np.clip(2 - t / rise, 0, 1))
            out[:, j] = q0 + A * tri
        elif k == "hold":
            pass
    return out


def validate_probe(probe: ProbeSpec, actuators, command_limits: dict, max_duration: float = MAX_DURATION) -> list[dict]:
    """返回字段级违规；空列表表示通过。"""
    errs = []
    if not (0 < probe.duration_s <= max_duration):
        errs.append({"field": "duration_s", "message": f"时长需在 (0, {max_duration}] s", "got": probe.duration_s})
    if not (0 <= probe.settle_s <= MAX_SETTLE):
        errs.append({"field": "settle_s", "message": f"保持时长需在 [0, {MAX_SETTLE}] s", "got": probe.settle_s})
    unknown = [c for c in probe.channels if c not in actuators]
    if unknown:
        errs.append({"field": "channels", "message": f"未知指令通道，可用 {list(actuators)}", "got": unknown})
    missing = [a for a in actuators if a not in probe.q0]
    if missing:
        errs.append({"field": "q0", "message": f"初始设定值缺少执行器 {missing}", "got": sorted(probe.q0)})
    if any(not np.isfinite(float(v)) for v in probe.q0.values()):
        errs.append({"field": "q0", "message": "初始设定值必须是有限数", "got": probe.q0})
    if abs(probe.rate_hz - 100.0) > 1e-9:
        errs.append({"field": "rate_hz", "message": "目标控制频率为 100 Hz", "got": probe.rate_hz})
    if errs:
        return errs
    cmd = generate(probe, actuators)
    if not np.all(np.isfinite(cmd)):
        return [{"field": "params", "message": "生成的设定值含 NaN/Inf", "got": probe.params}]
    q0 = np.array([float(probe.q0[a]) for a in actuators])
    for j, ch in enumerate(actuators):
        lo, hi = command_limits[ch]
        if not (lo + MARGIN <= q0[j] <= hi - MARGIN):
            errs.append({"field": f"q0.{ch}", "message": f"初始设定值越出安全区间 [{lo + MARGIN:.2f}, {hi - MARGIN:.2f}]",
                         "got": q0[j]})
        # 从保持的 q0 到第一条指令也是一次跳变，必须纳入阶跃/变化率检查
        first_jump = abs(cmd[0, j] - q0[j])
        if probe.kind in ("step", "prbs"):
            if first_jump > MAX_STEP + 1e-9:
                errs.append({"field": f"params.{ch}", "message": f"起始跳变超过 {MAX_STEP} rad", "got": round(float(first_jump), 3)})
        elif first_jump * probe.rate_hz > MAX_SLEW:
            errs.append({"field": f"slew.{ch}", "message": f"起始指令变化率超过 {MAX_SLEW} rad/s",
                         "got": round(float(first_jump * probe.rate_hz), 2)})
        if cmd[:, j].min() < lo + MARGIN or cmd[:, j].max() > hi - MARGIN:
            errs.append({"field": f"command.{ch}", "message": f"设定值越出安全区间 [{lo + MARGIN:.2f}, {hi - MARGIN:.2f}]",
                         "got": [round(float(cmd[:, j].min()), 3), round(float(cmd[:, j].max()), 3)]})
        d = np.abs(np.diff(cmd[:, j])) * probe.rate_hz
        if probe.kind in ("step", "prbs"):
            jumps = np.abs(np.diff(cmd[:, j]))
            if jumps.size and jumps.max() > MAX_STEP + 1e-9:
                errs.append({"field": f"params.amplitude.{ch}", "message": f"阶跃幅值超过 {MAX_STEP} rad",
                             "got": round(float(jumps.max()), 3)})
        elif d.size and d.max() > MAX_SLEW:
            errs.append({"field": f"slew.{ch}", "message": f"指令变化率超过 {MAX_SLEW} rad/s",
                         "got": round(float(d.max()), 2)})
    return errs


class SafetyFilter:
    """目标侧指令安全滤波（隐藏目标 / 真机评测 episode 用）：非有限值保持上一条，限幅到安全区间，限制变化率。"""

    def __init__(self, actuators, command_limits: dict, rate_hz: float, q0):
        self.lo = np.array([command_limits[a][0] + MARGIN for a in actuators])
        self.hi = np.array([command_limits[a][1] - MARGIN for a in actuators])
        self.dmax = MAX_SLEW / rate_hz
        self.prev = np.clip(np.asarray(q0, dtype=float), self.lo, self.hi)
        self.interventions = 0

    def __call__(self, sp):
        sp = np.asarray(sp, dtype=float)
        out = np.where(np.isfinite(sp), sp, self.prev)
        out = np.clip(out, self.lo, self.hi)
        out = np.clip(out, self.prev - self.dmax, self.prev + self.dmax)
        if not np.allclose(out, sp, atol=1e-12, equal_nan=False):
            self.interventions += 1
        self.prev = out
        return out
