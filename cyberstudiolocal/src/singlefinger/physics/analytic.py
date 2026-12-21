"""fixture-linear-v1：解析二阶 + 时延的“响应替身”，用于 Mock 阶段验证软件框架。

它与 finger-v1 共用通道名（mcp/pip 指令，mcp/pip/dip 观测），所以同一条管线可切换后端。
其产物一律标记 evidence_kind=fixture：只能证明流程跑通，不能作为物理研究结论。
"""
from __future__ import annotations

import numpy as np

from cyberstudio.schemas import ParamSpec

TEMPLATE_ID = "fixture-linear-v1"
ACTUATORS = ["mcp", "pip"]
JOINTS = ["mcp", "pip", "dip"]
COMMAND_LIMITS = {"mcp": (-0.30, 1.55), "pip": (0.0, 1.70)}

PARAM_SPECS: list[ParamSpec] = [
    ParamSpec(name="wn_mcp", unit="rad/s", nominal=45.0, range=[10.0, 150.0], fit_default=True, group="response"),
    ParamSpec(name="zeta_mcp", unit="-", nominal=0.5, range=[0.05, 2.0], fit_default=True, group="response"),
    ParamSpec(name="wn_pip", unit="rad/s", nominal=40.0, range=[10.0, 150.0], fit_default=True, group="response"),
    ParamSpec(name="zeta_pip", unit="-", nominal=0.45, range=[0.05, 2.0], fit_default=True, group="response"),
    ParamSpec(name="gain", unit="-", nominal=1.0, range=[0.7, 1.3], scale="linear", fit_default=True,
              group="response"),
    ParamSpec(name="coupling", unit="-", nominal=0.75, range=[0.4, 1.0], scale="linear", fit_default=True,
              group="response"),
    ParamSpec(name="delay", unit="s", nominal=0.010, range=[0.0, 0.05], scale="linear", fit_default=True,
              group="response"),
]


def nominal() -> dict[str, float]:
    return {p.name: p.nominal for p in PARAM_SPECS}


class AnalyticPlant:
    joints = JOINTS
    actuators = ACTUATORS
    dt = 0.001

    def __init__(self, params: dict[str, float]):
        p = nominal() | dict(params)
        self.p = p
        self.wn = np.array([p["wn_mcp"], p["wn_pip"]])
        self.zeta = np.array([p["zeta_mcp"], p["zeta_pip"]])
        self.x = np.zeros(2)
        self.v = np.zeros(2)

    def reset(self, q_init: np.ndarray) -> None:
        self.x = np.asarray(q_init, dtype=float)[:2].copy()
        self.v = np.zeros(2)

    def step(self, u: np.ndarray, n: int = 1) -> None:
        # 半隐式欧拉：x'' = wn²(g·u − x) − 2ζ·wn·x'
        target = self.p["gain"] * np.asarray(u, dtype=float)
        w2, c = self.wn ** 2, 2 * self.zeta * self.wn
        x, v = self.x, self.v
        for _ in range(n):
            v = v + self.dt * (w2 * (target - x) - c * v)
            x = x + self.dt * v
        self.x, self.v = x, v

    def q(self) -> np.ndarray:
        return np.array([self.x[0], self.x[1], self.p["coupling"] * self.x[1]])

    def qd(self) -> np.ndarray:
        return np.array([self.v[0], self.v[1], self.p["coupling"] * self.v[1]])

    def act_force(self) -> np.ndarray:
        return np.zeros(2)

    def tip(self) -> np.ndarray:
        return np.zeros(3)

    def qpos_full(self) -> np.ndarray:
        return self.q()


def joint_init(q0_cmd: np.ndarray, params: dict[str, float]) -> np.ndarray:
    return np.array([q0_cmd[0], q0_cmd[1]])
