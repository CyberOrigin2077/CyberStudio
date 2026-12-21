"""统计口径、产物包协议、分层导入约束。"""
from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pytest

from sim2sim.analysis import metrics as M
from sim2sim.analysis import traj as TR
from sim2sim.bundle import Bundle, BundleWriter


def _episode(T=100, succ_at=(20, 60), end="timeout"):
    cmd = np.zeros((T + 1, 8), np.int32)
    for k in succ_at:
        cmd[k, 5] = 1
        cmd[k:, 2] += 1
    qpos = np.zeros((T + 1, 9))
    qpos[:, 5] = 1.0
    goal = np.tile([1.0, 0, 0, 0], (T + 1, 1))
    return {"cmd": cmd, "qpos": qpos, "goal": goal}, {"steps": T, "end_reason": end}


PROF = {"timing": {"control_dt": 0.02}, "object": {"qpos_adr": 2}, "robot": {"qpos_adr": [0, 1]},
        "contact_sensors": []}


def test_wilson_and_bootstrap():
    lo, hi = M.wilson(0, 10)
    assert lo == 0.0 and 0.25 < hi < 0.35
    lo, hi = M.wilson(5, 10)
    assert lo < 0.5 < hi
    assert M.bootstrap_mean([1.0]) == (None, None)
    a = M.bootstrap_mean(np.arange(100.0), seed=1)
    assert a == M.bootstrap_mean(np.arange(100.0), seed=1)


def test_episode_stats_two_metrics_are_separate():
    arr, meta = _episode(T=1500, succ_at=(1100,), end="drop")
    s = M.episode_stats(arr, meta, PROF)
    assert s["goals"] == 1 and s["drop"] and s["drop_time_s"] == 30.0
    assert s["first_goal_s"] == 22.0 and not s["first_goal_success"]   # 首个目标晚于 20 s，独立回合口径不算成功
    arr, meta = _episode(T=100, succ_at=(20, 60))
    s2 = M.episode_stats(arr, meta, PROF)
    assert s2["goals"] == 2 and s2["first_goal_success"] and not s2["drop"]
    agg = M.aggregate([s, s2])
    assert agg["n"] == 2 and agg["drop_n"] == 1 and agg["first_goal_success_n"] == 1
    pr = M.paired([s, s2], [s2, s])
    assert pr["goals_diff_mean"] == 0.0 and pr["b_more"] == 1 and pr["a_more"] == 1


def test_divergence_first_exceed():
    a, _ = _episode(T=50, succ_at=())
    b = {k: v.copy() for k, v in a.items()}
    ang = np.radians(np.linspace(0, 20, 51))
    b["qpos"][:, 5] = np.cos(ang / 2)
    b["qpos"][:, 8] = np.sin(ang / 2)
    d = TR.divergence(a, b, PROF)
    assert d["first_exceed_s"]["1deg"] == pytest.approx(0.06)
    assert d["first_exceed_s"]["45deg"] is None
    s = TR.summarize_divergences([d, d])
    assert s["first_exceed_s"]["10deg"]["n_exceeded"] == 2


def test_bundle_roundtrip_and_tamper(tmp_path):
    w = BundleWriter(tmp_path, experiment="S04", title="t", question="q", config={"seed": 1}, lineage={"x": 1})
    w.put_json("profile.json", PROF)
    w.add_arm("deploy", env="deploy")
    arr, meta = _episode()
    w.add_episode("deploy", 0, arr, meta)
    out = w.finish()
    b = Bundle(out)
    assert b.verify() == []
    assert b.manifest["lineage"]["sim2sim_code"] and b.manifest["evidence_kind"] == "sim"
    row = b.episodes("deploy")[0]
    np.testing.assert_array_equal(b.arrays(row)["cmd"], arr["cmd"])
    (out / "profile.json").write_text(json.dumps({"tampered": True}))
    assert any("摘要不符" in p for p in Bundle(out).verify())


def test_layering_no_heavy_or_platform_imports():
    code = ("import sys; import sim2sim.deploy.env, sim2sim.deploy.policy, sim2sim.analysis.metrics, "
            "sim2sim.analysis.contacts, sim2sim.analysis.report, sim2sim.bundle, sim2sim.experiments.common; "
            "bad = [m for m in ('torch', 'mjlab', 'mujoco_warp', 'warp', 'cyberstudio', 'onnxruntime') if m in sys.modules]; "
            "print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
