"""主动探测基线：在当前参数估计处，按 Fisher 信息 log-det 增益（D-optimal）选择下一条激励。

这是 E15 的“Agent 主动实验”对照组的最小工具实现；外部科研 CC 可以提出更好的策略
（作为 research.* 候选算法登记），与本基线在同预算、同留出集上比较。
"""
from __future__ import annotations

import numpy as np

from ..physics import TwinTemplate
from ..physics.probes import generate
from ..schemas import ProbeSpec
from .fit import Codec


def sensitivity(template: TwinTemplate, params: dict, names: list[str], probe: ProbeSpec, channels,
                eps: float = 2e-3) -> np.ndarray:
    """归一化坐标下的输出灵敏度矩阵 J (m × p)，前向差分。"""
    codec = Codec(template, names)
    x0 = codec.encode(params)
    cmd = generate(probe, template.actuators)
    q0 = np.array([probe.q0[a] for a in template.actuators])

    def sim(p):
        r = template.simulate(p, q0_cmd=q0, duration_s=probe.duration_s, rate_hz=probe.rate_hz,
                              settle_s=probe.settle_s, cmd=cmd)
        return r.q_true[:, channels].ravel()

    y0 = sim(params)
    J = np.zeros((y0.size, len(names)))
    for i in range(len(names)):
        x = x0.copy()
        step = eps if x[i] + eps <= 1 else -eps
        x[i] += step
        J[:, i] = (sim(params | codec.decode(x)) - y0) / step
    return J


def logdet(M: np.ndarray) -> float:
    sign, val = np.linalg.slogdet(M)
    return float(val) if sign > 0 else -np.inf


def select(template: TwinTemplate, params: dict, names: list[str], candidates: list[ProbeSpec], fim: np.ndarray | None,
           channels=(0, 1, 2), sigma: float = 0.003, ridge: float = 1e-6, exclude: set[str] | None = None) -> dict:
    p = len(names)
    F0 = fim if fim is not None else np.zeros((p, p))
    base = logdet(F0 + ridge * np.eye(p))
    scores = []
    jac = {}
    for c in candidates:
        if exclude and c.probe_id in exclude:
            continue
        J = sensitivity(template, params, names, c, list(channels)) / sigma
        Fc = J.T @ J
        jac[c.probe_id] = Fc
        scores.append({"probe_id": c.probe_id, "gain": logdet(F0 + Fc + ridge * np.eye(p)) - base,
                       "trace": float(np.trace(Fc))})
    scores.sort(key=lambda s: -s["gain"])
    best = scores[0]["probe_id"] if scores else None
    return {"selected": best, "scores": scores, "fim_increment": jac.get(best)}
