"""单指的两个孪生模板：finger-v1（MuJoCo），fixture-linear-v1（解析替身，只用来验证流程）。"""
from __future__ import annotations

from cyberstudio.physics import TwinTemplate

from ..bench import run_t0_episode
from . import analytic, finger

Q0 = {"mcp": 0.55, "pip": 0.6}

TEMPLATES = (
    TwinTemplate(
        template_id=finger.TEMPLATE_ID, backend="mujoco", evidence_kind="sim",
        actuators=tuple(finger.ACTUATORS), joints=tuple(finger.JOINTS), command_limits=finger.COMMAND_LIMITS,
        param_specs=tuple(finger.PARAM_SPECS), make_plant=finger.FingerPlant, joint_init=finger.joint_init,
        description="MuJoCo 参数化单指（MCP/PIP 位置伺服 + DIP 绳驱耦合），CyberHand 到位前的参考模型",
        q0=Q0, run_episode=run_t0_episode, sample_hidden=finger.sample_hidden,
        kinematics={"links_m": [finger.GEOMETRY["L1"], finger.GEOMETRY["L2"], finger.GEOMETRY["L3"]],
                    "joints": list(finger.JOINTS), "joint_ranges_rad": {k: list(v) for k, v in finger.JOINT_RANGES.items()},
                    "flexion": "positive angle bends toward the palm side (downward in the side camera)"}),
    TwinTemplate(
        template_id=analytic.TEMPLATE_ID, backend="analytic", evidence_kind="fixture",
        actuators=tuple(analytic.ACTUATORS), joints=tuple(analytic.JOINTS), command_limits=analytic.COMMAND_LIMITS,
        param_specs=tuple(analytic.PARAM_SPECS), make_plant=analytic.AnalyticPlant,
        joint_init=analytic.joint_init,
        description="解析二阶响应替身，仅用于 Mock 阶段验证软件流程（fixture 证据）",
        q0=Q0, run_episode=run_t0_episode),
)
