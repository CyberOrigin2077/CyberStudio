"""URDF/MJCF 到件检查。"""
from __future__ import annotations

from pathlib import Path

from cyberstudio.physics.inspect import inspect_model

ROOT = Path(__file__).resolve().parents[2]


def test_inspect_urdf_flags_missing_actuation(tmp_path):
    rep = inspect_model(ROOT / "fixtures/assets/two_link_finger.urdf")
    assert rep["ok"] and rep["counts"]["njnt"] == 2
    items = {c["item"] for c in rep["checks"]}
    assert "actuators" in items and "tendons" in items and "joint.pip" in items   # 无执行器、无绳驱、pip 无限位
