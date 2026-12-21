"""基础控制器（冻结策略的最小实现）与兼容性检查。

- servo：设定值 = 参考（执行器内部 PD 即基础控制器）。
- preview_ff：预瞄前馈补偿器 sp_j = g_j·r_j(t+τ) + b_j + kᵢ∫(r_j − q_j)。参数在某个 Twin 版本上整定，
  因而辨识得到的 Twin 会直接改变控制器质量——这是“模型改善 → 控制改善”的可检验链条。
控制器只使用可部署观测（关节编码器读数），不读取仿真特权信息。
"""
from __future__ import annotations

import numpy as np

from ..schemas import ActionSpec, ControllerPackage, ObservationSpec


class Reference:
    def __init__(self, values: np.ndarray, dt: float):
        self.v = np.asarray(values, dtype=float)
        self.dt = float(dt)
        self.t = np.arange(len(self.v)) * self.dt

    def __call__(self, t: float) -> np.ndarray:
        if t <= 0:
            return self.v[0]
        if t >= self.t[-1]:
            return self.v[-1]
        i = int(t / self.dt)
        a = (t - self.t[i]) / self.dt
        return (1 - a) * self.v[i] + a * self.v[min(i + 1, len(self.v) - 1)]


def make_controller(pkg: dict, ref: Reference):
    kind = pkg["kind"]
    p = pkg.get("params", {})
    if kind == "servo":
        return lambda t, obs: ref(t)
    if kind == "preview_ff":
        lead = float(p.get("lead_s", 0.0))
        gain = np.asarray(p.get("gain", [1.0, 1.0]), dtype=float)
        bias = np.asarray(p.get("bias", [0.0, 0.0]), dtype=float)
        ki = float(p.get("ki", 0.0))
        rate = float(pkg.get("rate_hz", 100.0))
        integ = np.zeros(2)

        def ctl(t, obs):
            nonlocal integ
            r_now = ref(t)
            integ = np.clip(integ + (r_now - obs[:2]) / rate, -0.5, 0.5)
            return gain * ref(t + lead) + bias + ki * integ
        return ctl
    raise ValueError(f"不支持的控制器类型 {kind}（外部策略需经适配器执行）")


def package(controller_id: str, version: str, kind: str, params: dict, robot: str = "finger-v1",
            trained_on: dict | None = None, owner: str = "mimic", limits: list[str] | None = None) -> dict:
    pkg = ControllerPackage(
        controller_id=controller_id, version=version, kind=kind, robot=robot,
        action=ActionSpec(dim=2, names=["mcp", "pip"], units="rad", type="position_setpoint"),
        observation=ObservationSpec(names=["q_mcp", "q_pip", "q_dip"], set="deployable", history=1),
        reference_channels=["joint_pos:mcp", "joint_pos:pip"], rate_hz=100.0, params=params,
        trained_on=trained_on or {}, owner=owner, limits=limits or [])
    d = pkg.model_dump(mode="json")
    from ..ids import digest
    d["weights_digest"] = digest({"kind": kind, "params": params})
    return d


def compatibility(pkg: dict, *, robot: str, actuators, rate_hz: float, reference_channels: list[str],
                  available_obs_set: str = "deployable") -> list[dict]:
    """执行前检查；返回字段级差异与应交回的团队。"""
    errs = []
    owner = pkg.get("owner", "mimic")
    act = pkg.get("action", {})
    if pkg.get("robot") != robot and robot not in pkg.get("robot_compat", []):
        errs.append({"field": "robot", "expected": robot, "got": pkg.get("robot"), "return_to": owner})
    if act.get("dim") != len(actuators):
        errs.append({"field": "action.dim", "expected": len(actuators), "got": act.get("dim"), "return_to": owner})
    elif list(act.get("names", [])) != list(actuators):
        errs.append({"field": "action.names", "expected": list(actuators), "got": act.get("names"),
                     "return_to": owner})
    if abs(float(pkg.get("rate_hz", 0)) - rate_hz) > 1e-9:
        errs.append({"field": "rate_hz", "expected": rate_hz, "got": pkg.get("rate_hz"), "return_to": owner})
    obs = pkg.get("observation", {})
    if obs.get("set") == "privileged" and available_obs_set == "deployable":
        errs.append({"field": "observation.set", "expected": "deployable", "got": "privileged",
                     "return_to": owner, "note": "该域只提供真实机器人可观测量"})
    missing = [c for c in pkg.get("reference_channels", []) if c not in reference_channels]
    if missing:
        errs.append({"field": "reference_channels", "expected": reference_channels, "got": missing,
                     "return_to": "retarget", "note": "参考缺少策略所需通道"})
    if pkg.get("kind") not in ("servo", "preview_ff"):
        errs.append({"field": "kind", "expected": ["servo", "preview_ff"], "got": pkg.get("kind"),
                     "return_to": "platform", "note": "外部策略需提供执行适配器"})
    return errs
