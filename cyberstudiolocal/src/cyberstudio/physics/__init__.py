"""CyberTwin 模板注册表与统一仿真入口。

模板 = 结构 + 参数规格 + 后端，由内容登记。sysid / targets 与各算子只依赖本模块的统一接口，
不关心背后是 MuJoCo 还是解析替身。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from ..schemas import ParamSpec
from .engine import SensorModel, SimResult, rollout


@dataclass(frozen=True)
class TwinTemplate:
    template_id: str
    backend: str               # mujoco | analytic
    evidence_kind: str         # sim | fixture
    actuators: tuple[str, ...]
    joints: tuple[str, ...]
    command_limits: dict
    param_specs: tuple[ParamSpec, ...]
    make_plant: Callable
    joint_init: Callable
    description: str
    q0: dict                                    # 默认的初始姿态：执行器 → 设定值，探测没有写明时用它
    run_episode: Callable | None = None         # 闭环跑一个回合：(模板, 参数, 控制器, 参考, *, sensor, rng, cancel, safety) → 轨迹
    sample_hidden: Callable | None = None       # 隐藏参数怎么抽：(rng) → 参数。没有就在先验范围里抽
    kinematics: dict | None = None              # 面板画骨架用：连杆长度、关节、活动范围

    def nominal(self) -> dict[str, float]:
        return {p.name: p.nominal for p in self.param_specs}

    def spec(self, name: str) -> ParamSpec:
        for p in self.param_specs:
            if p.name == name:
                return p
        raise KeyError(f"{self.template_id} 无参数 {name}")

    def limits_array(self) -> np.ndarray:
        return np.array([self.command_limits[a] for a in self.actuators], dtype=float)

    def validate_params(self, params: dict[str, float]) -> list[dict]:
        errs = []
        names = {p.name for p in self.param_specs}
        for k, v in params.items():
            if k not in names:
                errs.append({"field": f"params.{k}", "message": "模板中不存在该参数", "got": v})
                continue
            lo, hi = self.spec(k).range
            if not (lo - 1e-12 <= float(v) <= hi + 1e-12):
                errs.append({"field": f"params.{k}", "message": f"超出机械先验范围 [{lo}, {hi}]", "got": v})
        return errs

    def simulate(self, params: dict[str, float], *, q0_cmd: np.ndarray, duration_s: float, rate_hz: float = 100.0,
                 settle_s: float = 0.5, cmd: np.ndarray | None = None, controller=None,
                 sensor: SensorModel | None = None, rng: np.random.Generator | None = None,
                 cancel=None) -> SimResult:
        full = self.nominal() | {k: float(v) for k, v in params.items()}
        plant = self.make_plant(full)
        q0 = np.asarray(q0_cmd, dtype=float)
        return rollout(plant, rate_hz=rate_hz, duration_s=duration_s, q_init=self.joint_init(q0, full),
                       u_init=q0, delay_s=full.get("delay", 0.0), settle_s=settle_s, cmd=cmd,
                       controller=controller, command_limits=self.limits_array(), sensor=sensor, rng=rng,
                       cancel=cancel)


TEMPLATES: dict[str, TwinTemplate] = {}        # 由内容登记（content.py）


def get_template(template_id: str) -> TwinTemplate:
    from ..content import ensure_loaded
    ensure_loaded()
    try:
        return TEMPLATES[template_id]
    except KeyError:
        raise KeyError(f"未知数字孪生模板 {template_id}；可选 {sorted(TEMPLATES)}") from None


__all__ = ["TEMPLATES", "TwinTemplate", "get_template", "SensorModel", "SimResult"]
