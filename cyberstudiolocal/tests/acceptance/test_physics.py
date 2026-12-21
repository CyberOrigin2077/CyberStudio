"""阶段 2：MuJoCo 简化单指上的真实 Source / Hidden 探测、轨迹比较、参数拟合与留出验证（独立于 R/M 插件）。"""
from __future__ import annotations

import numpy as np
import pytest

from cyberstudio.physics import get_template
from cyberstudio.physics.probes import generate
from singlefinger import pipelines
from singlefinger.physics.probes import standard_probe_library

pytestmark = pytest.mark.physics


def test_fractional_delay_is_continuous():
    tpl = get_template("finger-v1")
    p = standard_probe_library()[0]
    cmd = generate(p, tpl.actuators)
    q0 = np.array([p.q0["mcp"], p.q0["pip"]])
    ys = [tpl.simulate({"delay": d}, q0_cmd=q0, duration_s=p.duration_s, cmd=cmd).q_true[:, 0]
          for d in (0.010, 0.0105, 0.011)]
    e1, e2 = np.abs(ys[1] - ys[0]).max(), np.abs(ys[2] - ys[0]).max()
    assert 0 < e1 < e2, "分数时延应使响应随时延连续变化"


def test_identification_on_mujoco_finger(env):
    plat = env.svc("platform")
    for a in ("fixture.human_episode", "mock.interaction", "mock.retarget", "mock.mimic.train"):
        plat.set_algorithm_status(a, "disabled")
    res = env.svc("researcher", "phys")
    spec = pipelines.pipeline_b(probe_ids=["step-mcp-s", "chirp-low", "multisine"], max_nfev=40, multistart=1,
                                tune_nfev=8)   # 科研身份不能缩减评测 episode 数（平台冻结口径）
    r = res.run(spec)["result"]
    assert r["status"] == "succeeded", r.get("failure")
    m, ev = r["metrics"], r["metric_evidence"]
    assert ev["model.holdout_rmse_rad"]["kind"] == "sim" and not ev["model.holdout_rmse_rad"]["fixture_lineage"]
    assert m["model.holdout_improvement"] > 0.5, m
    assert m["model.residual_scale"] < 3.0
    assert ev["eval_fit/control.success_rate"]["kind"] == "sim"
    # 两支同输入观测与残差均为真实仿真产物；Hidden 只返回允许的观测
    out = r["outputs"]
    hid = env.store.read_npz(out["hidden_obs.observations"])
    assert not any(k.endswith("__q_true") or k.endswith("__qd") for k in hid), "Hidden 不得泄露特权观测"
    src = env.store.read_npz(out["source_obs.observations"])
    assert any(k.endswith("__q_true") for k in src)
    fit = env.store.read_json(out["fit.fit_report"])
    assert set(fit["fit_params"]) >= {"kp_mcp", "delay", "coupling"} and fit["identifiability"]["m"] > 0
    # Mock 演练只产生接口证据
    assert env.store.artifact(out["mock.mock_log"])["evidence_kind"] == "mock"
    assert ev["mock.interface_ok"]["kind"] == "mock"


def test_pipeline_a_on_finger_renders_source_frames(env):
    plat = env.svc("platform")
    r = plat.run(pipelines.pipeline_a(n_train_refs=1, max_nfev=6, eval_suite=False))["result"]
    assert r["status"] == "succeeded", r.get("failure")
    frames = r["outputs"].get("execute.frames")
    if frames:   # 渲染依赖本机 OpenGL；不可用时应留日志而非失败
        f = env.store.read_npz(frames)
        assert f["frames"].ndim == 4 and f["frames"].shape[-1] == 3
    tr = env.store.artifact(r["outputs"]["execute.trajectory"])
    assert tr["evidence_kind"] == "sim" and tr["provenance"]["fixture_lineage"] is True


def test_robustness_experiment_dynamics_and_unseen_reference(env):
    """Codex-3/4：Robustness 对照——同一冻结控制器，名义 vs 扰动动力学、已见 vs 未见参考族。"""
    from cyberstudio.physics.controllers import package
    plat = env.svc("platform")
    pkg = package("servo-frozen", "1.0.0", "servo", {}, robot="finger-v1")
    aid = env.store.put_artifact(kind="ControllerPackage", payload=pkg, run_id="", attempt=0, node="ext",
                                 output_name="servo", evidence_kind="sim", provenance={}, emit_event=False)["artifact_id"]
    reports = {}
    for dim in ("dynamics", "reference"):
        out = plat.experiment(pipelines.robustness_experiment(aid, dimension=dim))
        rep = out["report"]
        arm = rep["arms"][0]
        assert arm["valid_pairs"] == 1, arm["pairs"]
        ctl = {m["metric"]: m for m in arm["metrics"] if m["category"] == "control"}
        assert ctl["control.success_rate"]["evidence"] == "sim"
        assert ctl["control.mean_rmse_rad"]["n"] == 1
        reports[dim] = (out["experiment_id"], ctl["control.mean_rmse_rad"]["mean_delta"])
    # 研究记忆：预先声明的主张 + 正式评测器的 sim 证据 + 方向一致 → 可标 supported；方向相反的主张被拒
    from cyberstudio.memory import MemoryError
    eid, delta = reports["dynamics"]
    direction = "increase" if delta > 0 else "decrease"
    wrong = "decrease" if direction == "increase" else "increase"
    h = plat.memory_add("hypothesis", "动力学扰动改变跟踪误差",
                        claim={"metric": "control.mean_rmse_rad", "direction": direction})
    assert plat.memory_status(h["item_id"], "supported", {"experiment_id": eid})["status"] == "supported"
    h2 = plat.memory_add("hypothesis", "方向相反的主张", claim={"metric": "control.mean_rmse_rad", "direction": wrong})
    with pytest.raises(MemoryError, match="方向不一致"):
        plat.memory_status(h2["item_id"], "supported", {"experiment_id": eid})
    assert plat.memory_status(h2["item_id"], "refuted", {"experiment_id": eid})["status"] == "refuted"
