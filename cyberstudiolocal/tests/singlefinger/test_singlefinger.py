"""单指系统辨识这份内容：判定器、探测的安全校验、Mock 演练与模型。端到端的在 tests/acceptance，数值回归在 tests/regression。"""
from __future__ import annotations

import json

import numpy as np

from cyberstudio.bench import aggregate
from cyberstudio.physics import get_template
from cyberstudio.physics.controllers import package
from cyberstudio.physics.inspect import inspect_model
from cyberstudio.physics.probes import SafetyFilter, validate_probe
from cyberstudio.schemas import ProbeSpec
from cyberstudio.sysid.compare import lag_seconds
from singlefinger.bench import score_t0, score_t1, score_t3, t0_reference
from singlefinger.hardware import mock_rehearsal
from singlefinger.physics.finger import mjcf, nominal
from tests.conftest import fixture_a


def test_hidden_targets_keep_their_seeds(env):
    """隐藏参数的种子是 init 的种子 × 100 + 各自写死的编号，不随清单的顺序变。抽完参数才抽噪声种子，所以抽的顺序变了也看得出来。"""
    got = {d["target_id"]: d["noise_seed"] for d in (json.loads(p.read_text()) for p in (env.vault / "targets").glob("*.json"))}
    assert got == {"hidden/finger-h1": 2039131546, "hidden/finger-h1-perturbed": 166469445, "audit/finger-a1": 1414512383,
                   "hidden/fixture-h1": 1728761260, "audit/fixture-a1": 1358286969}


def test_t0_scorer_and_success_rate_rules():
    ref = t0_reference("dev", 11, 0)
    vals = np.asarray(ref["values"])
    t = np.arange(ref["n"]) * ref["dt"]
    spec = {"thresholds": [{"metric": "rmse_rad", "op": "<", "value": 0.035},
                           {"metric": "lag_ms", "op": "<", "value": 20},
                           {"metric": "max_err_rad", "op": "<", "value": 0.12},
                           {"metric": "limit_violations", "op": "==", "value": 0}], "scoring_window_s": [0.5, 4.0]}
    good = score_t0({"t": t, "reference": vals, "q_obs": np.c_[vals, vals[:, 1] * 0.7]}, spec)
    assert good["result"] == "success"
    lagged = np.vstack([np.repeat(vals[:1], 5, 0), vals[:-5]])     # 50 ms 滞后
    bad = score_t0({"t": t, "reference": vals, "q_obs": np.c_[lagged, lagged[:, 1]]}, spec)
    assert bad["result"] == "failure" and bad["terminal_reason"] in ("lag_exceeded", "tracking_rmse_exceeded")
    agg = aggregate([{"result": "success", "metrics": {}}, {"result": "failure", "metrics": {}},
                     {"result": "infra_failure", "metrics": {}}])
    assert agg["n_valid"] == 2 and agg["success_rate"] == 0.5 and agg["n_infra_failures"] == 1
    assert aggregate([])["success_rate"] is None, "无有效样本显示未评测"


def test_t1_t3_scorers_on_synthetic_cases():
    t = np.arange(0, 10, 0.01)
    spec3 = {"thresholds": [{"metric": "rotation_deg", "op": ">=", "value": 170}, {"metric": "off_axis_deg", "op": "<", "value": 10},
                            {"metric": "hold_s", "op": ">=", "value": 1.0}, {"metric": "drop", "op": "==", "value": 0}]}
    ang = np.clip(t / 8, 0, 1) * np.pi
    ok = score_t3({"t": t, "axis_angle": np.angle(np.exp(1j * ang)), "off_axis": np.zeros_like(t)}, spec3)
    assert ok["result"] == "success", ok
    dropped = score_t3({"t": t, "axis_angle": ang, "off_axis": np.zeros_like(t), "dropped": [0, 1]}, spec3)
    assert dropped["terminal_reason"] == "dropped"
    spec1 = {"thresholds": [{"metric": "hold_s", "op": ">=", "value": 2.0}, {"metric": "slip_mm", "op": "<", "value": 5}]}
    c = (t > 1) & (t < 4)
    r1 = score_t1({"t": t, "contact_thumb": c, "contact_index": c, "object_pos": np.zeros((len(t), 3))}, spec1)
    assert r1["result"] == "success"


def test_lag_estimator_is_unbiased():
    """PHYS-2：已知时延的合成响应，估计误差 < 1 ms（原实现会把 30 ms 估成约 19 ms）。"""
    ref = np.asarray(t0_reference("dev", 11, 0)["values"])[:, 0]
    t = np.arange(len(ref)) * 0.01
    m = t >= 0.5
    for true_ms in (0, 10, 20, 30, 50):
        y = np.interp(t - true_ms / 1000, t, ref)
        assert abs(lag_seconds(ref[m], y[m], 0.01) * 1000 - true_ms) < 1.0


def test_probe_validation_and_safety_filter():
    """PHYS-4/5/10/13：起始跳变、非有限值、缺执行器、保持时长越界都在目标侧拒绝。"""
    tpl = get_template("finger-v1")
    ok = ProbeSpec(probe_id="ok", kind="step", channels=["mcp"], q0={"mcp": 0.55, "pip": 0.6},
                   params={"amplitude": 0.2}, duration_s=2.0)
    assert validate_probe(ok, tpl.actuators, tpl.command_limits) == []
    bad = [ok.model_copy(update={"settle_s": 60.0}), ok.model_copy(update={"q0": {"mcp": 0.55}}),
           ok.model_copy(update={"params": {"amplitude": 0.5, "t_step": 0.0}, "q0": {"mcp": 1.2, "pip": 0.6}}),
           ok.model_copy(update={"kind": "ramp", "params": {"amplitude": 0.3, "rise_s": -1.0}})]
    for b in bad:
        assert validate_probe(b, tpl.actuators, tpl.command_limits), b
    f = SafetyFilter(tpl.actuators, tpl.command_limits, 100.0, [0.5, 0.5])
    out = f(np.array([np.nan, 9.0]))
    assert np.all(np.isfinite(out)) and out[1] <= 0.5 + 0.12 + 1e-9 and f.interventions == 1


def test_privileged_policy_allowed_in_source_but_rejected_by_task_protocol(env):
    """仿真特权观测 vs 真实可观测：Source 执行允许特权策略；T0 评测协议要求 deployable。"""
    svc = env.svc("platform")
    base = svc.run(fixture_a(eval_suite=False))["result"]
    pkg = package("teacher", "0.0.1", "servo", {}, robot="fixture-linear-v1")
    pkg["observation"]["set"] = "privileged"
    aid = env.store.put_artifact(kind="ControllerPackage", payload=pkg, run_id="", attempt=0, node="ext",
                                 output_name="teacher", evidence_kind="fixture", provenance={},
                                 emit_event=False)["artifact_id"]
    r = svc.replay(base["run_id"], pins={"train.controller": aid})["result"]
    assert r["status"] == "succeeded", r.get("failure")
    spec = {"schema_version": "RunSpec.v1", "nodes": [
        {"id": "ev", "op": "builtin.bench.evaluate", "inputs": {"controller": f"artifact:{aid}",
                                                               "twin": "ref:twin/fixture-linear-v1"},
         "config": {"domain": "source"}}]}
    r2 = svc.run(spec)["result"]
    assert r2["status"] == "failed" and r2["failure"]["category"] == "incompatible"
    assert any(f["field"] == "observation.set" for f in r2["failure"]["fields"])


def test_mock_rehearsal_timestamps():
    """Mock 协议演练：默认无回退告警；注入时间戳乱序与超时时能检出。"""
    pkg = package("c", "1.0.0", "servo", {})
    for seed in range(20):
        assert mock_rehearsal(pkg, seed=seed)["interface_ok"], seed
    bad = mock_rehearsal(pkg, faults={"timestamp_disorder_at": 30})
    assert not bad["interface_ok"] and any(c["check"] == "timestamp_monotonic" for c in bad["checks"])
    assert mock_rehearsal(pkg, faults={"timeout_at": 10})["status"] == "aborted_timeout"


def test_inspect_finger_mjcf(tmp_path):
    p = tmp_path / "finger.xml"
    p.write_text(mjcf(nominal()))
    rep = inspect_model(p, png=tmp_path / "f.png")
    assert rep["counts"]["nu"] == 2 and rep["counts"]["neq"] == 1
    assert not any(c["item"] == "actuators" for c in rep["checks"])
