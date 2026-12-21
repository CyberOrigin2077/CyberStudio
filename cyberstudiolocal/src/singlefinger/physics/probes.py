"""单指的激励：拟合用的候选库，与留出集。波形的生成与安全校验在核心（cyberstudio/physics/probes.py）。"""
from __future__ import annotations

from cyberstudio.schemas import ProbeSpec


def standard_probe_library(q0: dict | None = None) -> list[ProbeSpec]:
    """主动探测的候选激励库与固定基线共用的模板。"""
    q0 = q0 or {"mcp": 0.55, "pip": 0.6}
    L = []

    def P(pid, kind, ch, params, dur=3.0, purpose="fit", seed=0, q=None):
        L.append(ProbeSpec(probe_id=pid, kind=kind, channels=ch, q0=q or q0, params=params, duration_s=dur,
                           purpose=purpose, seed=seed))

    P("step-mcp-s", "step", ["mcp"], {"amplitude": 0.25})
    P("step-pip-s", "step", ["pip"], {"amplitude": 0.25})
    P("step-both-l", "step", ["mcp", "pip"], {"amplitude": 0.45, "stagger": 0.3})
    P("chirp-low", "chirp", ["mcp", "pip"], {"amplitude": 0.22, "f0": 0.3, "f1": 2.5})
    P("chirp-high", "chirp", ["mcp", "pip"], {"amplitude": 0.10, "f0": 2.0, "f1": 9.0})
    P("multisine", "multisine", ["mcp", "pip"], {"amplitude": 0.2, "freqs": [0.7, 1.9, 4.1, 7.3]}, seed=3)
    P("prbs", "prbs", ["mcp", "pip"], {"amplitude": 0.15, "min_hold_s": 0.12}, seed=5)
    P("ramp-slow", "ramp", ["mcp", "pip"], {"amplitude": 0.35, "rise_s": 1.5})
    P("step-low-pose", "step", ["mcp", "pip"], {"amplitude": 0.3}, q={"mcp": 0.15, "pip": 0.25})
    P("step-high-pose", "step", ["mcp", "pip"], {"amplitude": -0.3}, q={"mcp": 1.1, "pip": 1.2})
    return L


def holdout_probe_set() -> list[ProbeSpec]:
    """留出激励：频带、幅值、姿态与拟合库不同，从不参与拟合。"""
    q0 = {"mcp": 0.7, "pip": 0.8}
    return [
        ProbeSpec(probe_id="ho-multisine", kind="multisine", channels=["mcp", "pip"], q0=q0,
                  params={"amplitude": 0.25, "freqs": [0.4, 1.1, 2.3, 3.7, 6.1]}, duration_s=3.0, seed=11,
                  purpose="holdout"),
        ProbeSpec(probe_id="ho-step-mid", kind="step", channels=["mcp", "pip"], q0={"mcp": 0.4, "pip": 0.5},
                  params={"amplitude": 0.38, "stagger": 0.2}, duration_s=3.0, purpose="holdout"),
        ProbeSpec(probe_id="ho-chirp", kind="chirp", channels=["mcp", "pip"], q0=q0,
                  params={"amplitude": 0.15, "f0": 1.0, "f1": 6.0}, duration_s=3.0, purpose="holdout"),
    ]
