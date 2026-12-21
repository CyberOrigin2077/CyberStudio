"""Python SDK（外部科研 CC 的稳定接口）。

    from cyberstudio import sdk
    cs = sdk.connect()                    # 身份来自 CYBER_ROLE / CYBER_SESSION（默认 researcher）
    cs.targets()                          # 目标能力与预算
    r = cs.probe("hidden/finger-h1", sdk.probe("my-step", "step", ["mcp"], amplitude=0.2))
    obs = cs.observation(r["observations"])
    run = cs.run(sdk.pipelines.pipeline_b(probe_ids=[...]))
    cs.compare(run_a, run_b, interventions=["fit.config.params"])
    cs.memory_add("hypothesis", "…", links={"runs": [run_id]})

所有调用经过同一服务层：权限、预算、事件与证据规则与 CLI 一致。正式算法、评测与隐藏参数不可从此修改。
"""
from __future__ import annotations

from . import content
from .physics import TEMPLATES
from .schemas import ExperimentSpec, ProbeSpec, RunSpec  # noqa: F401
from .service import Cyber

content.ensure_loaded()
globals().update(content.SDK)        # 内容带来的名字，例如 pipelines（sdk.pipelines.pipeline_a / pipeline_b / e15_experiment …）


def connect(home=None, role=None, session=None, token=None) -> Cyber:
    return Cyber(home=home, role=role, session=session, token=token)


def probe(probe_id: str, kind: str, channels: list[str], *, q0: dict | None = None, duration_s: float = 3.0,
          seed: int = 0, purpose: str = "explore", **params) -> dict:
    """构造 ProbeSpec（安全校验在目标侧执行）。不写初始姿态 q0，就用第一个有这些通道的孪生模板的默认值。"""
    q0 = q0 or next((dict(t.q0) for t in TEMPLATES.values() if set(channels) <= set(t.actuators)), {})
    return ProbeSpec(probe_id=probe_id, kind=kind, channels=channels, q0=q0, params=params,
                     duration_s=duration_s, seed=seed, purpose=purpose).model_dump(mode="json")


__all__ = ["connect", "probe", "Cyber", "RunSpec", "ExperimentSpec", "ProbeSpec", *content.SDK]
