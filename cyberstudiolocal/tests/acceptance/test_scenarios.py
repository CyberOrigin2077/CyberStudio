"""HTML《首轮交付的验收场景》1–5 + Codex 补充要求的端到端验收。默认使用 fixture 后端（快）；
物理阶段在 test_physics.py 中用 MuJoCo 单指验证。"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from cyberstudio.physics.controllers import package
from cyberstudio.security import PermissionDenied
from tests.conftest import fixture_a, fixture_b


def test_s1_skill_pipeline_then_replay_has_zero_training(env):
    """场景 1：合成 episode 走技能管线；再用同一参考与已导出控制器重放——训练调用为零，版本可追溯。"""
    svc = env.svc("platform")
    r1 = svc.run(fixture_a())
    res1 = r1["result"]
    assert res1["status"] == "succeeded" and res1["train_calls"] == 1
    ref_id = res1["outputs"]["reference.reference"]
    ctrl_id = res1["outputs"]["train.controller"]
    traj_id = res1["outputs"]["execute.trajectory"]
    # 第一次结果可追到数据、R/M、物理与评测版本
    anc = set(env.store.ancestors(res1["outputs"]["score.evaluation"]))
    assert {traj_id, ref_id, ctrl_id, res1["outputs"]["episode.episode"]} <= anc
    twin_head = env.store.resolve_ref("twin/fixture-linear-v1")
    assert twin_head in anc, "评测结果的血缘应包含 Twin 版本"
    prov = env.store.artifact(traj_id)["provenance"]
    assert prov["algorithm"].startswith("builtin.policy.execute@") and prov["fixture_lineage"] is True
    r2 = svc.replay(r1["run_id"])
    res2 = r2["result"]
    assert res2["status"] == "succeeded" and res2["train_calls"] == 0
    assert res2["outputs"]["train.controller"] == ctrl_id and res2["outputs"]["reference.reference"] == ref_id
    types = [e["type"] for e in env.store.events(r2["run_id"])]
    assert "train.started" not in types and "node.skipped" in types
    assert "train.started" in [e["type"] for e in env.store.events(r1["run_id"])]


def test_s2_identification_without_rm_plugins_quota_and_audit_isolation(env):
    """场景 2：禁用 R/M 插件，迁移管线独立完成；配额用尽后下一次探测被拒并记账；科研身份读 Audit 明细被拒。"""
    plat = env.svc("platform")
    for a in ("fixture.human_episode", "mock.interaction", "mock.retarget", "mock.mimic.train"):
        plat.set_algorithm_status(a, "disabled")
    res = env.svc("researcher", "s2")
    spec = fixture_b(control_eval=False)
    r = res.run(spec)
    assert r["result"]["status"] == "succeeded", r["result"].get("failure")
    m = r["result"]["metrics"]
    assert m["model.holdout_rmse_rad"] < m["model.holdout_rmse_base_rad"]
    obs = r["result"]["outputs"]
    assert env.store.artifact(obs["compare.residuals"])["evidence_kind"] == "fixture"
    # 管线 A 此时不可运行（插件被禁用）
    pa = res.plan(fixture_a())
    assert not pa["ok"] and any("禁用" in e["message"] or "未登记" in e["message"] for e in pa["errors"])
    # 配额：把科研共享额度收紧到剩余 1 次
    led = "target:hidden/fixture-h1/research:hidden_probes"
    used = env.store.ledger(led)["used"]
    with env.store.tx() as c:
        c.execute("UPDATE ledgers SET granted=? WHERE ledger_id=?", (used + 1, led))
    probe = {"probe_id": "q1", "kind": "step", "channels": ["mcp"], "q0": {"mcp": 0.55, "pip": 0.6},
             "params": {"amplitude": 0.2}, "duration_s": 2.0}
    ok = res.probe("hidden/fixture-h1", probe, template="fixture-linear-v1")
    assert ok["status"] == "succeeded"
    rej = res.probe("hidden/fixture-h1", probe | {"probe_id": "q2"}, template="fixture-linear-v1")
    assert rej["status"] == "failed" and rej["failure"]["category"] == "budget_exhausted"
    kinds = [e["kind"] for e in env.store.ledger_entries(led)]
    assert kinds[-1] == "rejected", "被拒探测也必须记账"
    assert any(e["type"] == "budget.rejected" for e in env.store.events(rej["run_id"]))
    # Audit：auditor 执行；科研身份读取逐例明细被拒
    plat.freeze_task("T0")
    tune = {"schema_version": "RunSpec.v1", "title": "cand", "nodes": [
        {"id": "ctrl", "op": "builtin.controller.tune", "inputs": {"twin": "ref:twin/fixture-linear-v1"},
         "config": {"max_nfev": 5}},
        {"id": "freeze", "op": "builtin.candidate.freeze", "inputs": {"controller": "ctrl.controller",
                                                                       "twin": "ref:twin/fixture-linear-v1"}}]}
    cand = res.run(tune)["result"]["outputs"]["freeze.candidate"]
    # 科研身份：改审计目标在计划阶段被拒（不点名时按候选推出来的也是 audit/fixture-a1）；用算子的默认目标则在执行端被拒（denied）并留痕
    assert res.audit(cand, audit_target="audit/fixture-a1")["status"] == res.audit(cand)["status"] == "rejected"
    den = res.audit(cand, audit_target="audit/finger-a1")["result"]
    assert den["status"] == "failed" and den["failure"]["category"] == "denied"
    a = env.svc("auditor").audit(cand, audit_target="audit/fixture-a1", episodes_per_seed=1)
    assert a["result"]["status"] == "succeeded", a["result"].get("failure")
    detail = a["result"]["outputs"]["audit.audit_detail"]
    summary = a["result"]["outputs"]["audit.audit_report"]
    assert res.artifact(summary)["kind"] == "AuditReport"
    with pytest.raises(PermissionDenied):
        res.read_artifact(detail)
    assert env.svc("auditor").read_artifact(detail)["episodes"]
    assert any(d["action"].startswith("artifact.read") for d in env.store.access_log(denied_only=True))
    # 同一候选不重复审计（同批次一份报告）；不点名审计环境，就用候选那个机器人模板的
    again = env.svc("auditor").audit(cand, episodes_per_seed=1)
    assert again["result"]["outputs"]["audit.audit_report"] == summary


def test_s3_new_reference_reuses_compatible_policy_and_rejects_incompatible(env):
    """场景 3：换一版冻结参考，兼容策略直接重评并保留历史；动作维度/频率不兼容的策略在执行前报字段并指明回交团队。"""
    svc = env.svc("platform")
    base = svc.run(fixture_a())["result"]
    new = svc.run(fixture_a() | {"nodes": [n if n["id"] != "reference" else n | {"config": n["config"] | {"smooth_weight": 0.9}}
                                           for n in fixture_a()["nodes"]]}, mode="partial", nodes=["reference"],
                  base_run=base["run_id"])["result"]
    new_ref = new["outputs"]["reference.reference"]
    assert new_ref != base["outputs"]["reference.reference"]
    r = svc.replay(base["run_id"], pins={"reference.reference": new_ref})["result"]
    assert r["status"] == "succeeded" and r["train_calls"] == 0
    assert r["outputs"]["train.controller"] == base["outputs"]["train.controller"]
    assert env.store.artifact(base["outputs"]["execute.trajectory"]) is not None, "历史结果保留"
    # 不兼容策略：动作维度 3、频率 50 Hz
    bad = package("bad-policy", "0.0.1", "preview_ff", {"lead_s": 0.0}, robot="fixture-linear-v1", owner="mimic")
    bad["action"] = bad["action"] | {"dim": 3, "names": ["mcp", "pip", "dip"]}
    bad["rate_hz"] = 50.0
    aid = env.store.put_artifact(kind="ControllerPackage", payload=bad, run_id="", attempt=0, node="ext",
                                 output_name="bad", evidence_kind="fixture", provenance={}, emit_event=False)["artifact_id"]
    r3 = svc.replay(base["run_id"], pins={"train.controller": aid})["result"]
    assert r3["status"] == "failed" and r3["failure"]["category"] == "incompatible"
    fields = {f["field"] for f in r3["failure"]["fields"]}
    assert {"action.dim", "rate_hz"} <= fields and "mimic" in r3["failure"]["return_to"]
    nodes = {n["node"]: n for n in env.store.node_runs(r3["run_id"])}
    assert "trajectory" not in (nodes["execute"].get("outputs") or {}), "执行前拒绝，不产生轨迹"


def test_s4_duplicate_submission_crash_and_recovery(env, tmp_path):
    """场景 4：同一请求提交两次被识别；产物写入后进程中断，重启后从持久状态恢复；预算只扣一次。"""
    spec_path = tmp_path / "b.json"
    spec_path.write_text(json.dumps(fixture_b(control_eval=False)))
    envv = os.environ.copy() | {"CYBER_FAULT_INJECT": "crash_after:hidden_obs", "CYBER_ALLOW_FAULT_INJECT": "1",
                                "PYTHONPATH": os.pathsep.join(filter(None, [os.getcwd(), os.environ.get("PYTHONPATH")]))}
    proc = subprocess.run([sys.executable, "-m", "cyberstudio.cli", "--as", "platform", "run", str(spec_path),
                           "--key", "dup-1"], env=envv, capture_output=True, text=True)
    assert proc.returncode == 137, proc.stderr
    svc = env.svc("platform")
    run = env.store.run_by_key("dup-1")
    assert run["status"] == "running"
    led = "target:hidden/fixture-h1/platform:hidden_probes"
    debits_before = [e for e in env.store.ledger_entries(led) if e["kind"] == "debit"]
    assert len(debits_before) == 2
    dup = svc.run(json.loads(spec_path.read_text()), idempotency_key="dup-1")
    assert dup["duplicate"] and dup["run_id"] == run["run_id"]
    rec = svc.recover()
    assert rec and rec[0]["action"] == "resumed" and rec[0]["status"] == "succeeded"
    run = env.store.run(run["run_id"])
    assert run["status"] == "succeeded" and run["current_attempt"] == 2
    att = env.store.attempts(run["run_id"])
    assert [a["status"] for a in att] == ["interrupted", "succeeded"]
    hid = [n for n in env.store.node_runs(run["run_id"]) if n["node"] == "hidden_obs"]
    assert hid[-1]["reused_from"].endswith("#a1"), "已落盘节点不重复执行"
    debits_after = [e for e in env.store.ledger_entries(led) if e["kind"] == "debit" and e["run_id"] == run["run_id"]]
    assert len(debits_after) == 2 + 3, "拟合探测 2 次（只扣一次）+ 留出探测 3 次"
    for a in env.store.artifacts(run_id=run["run_id"]):
        assert env.store.verify_artifact(a["artifact_id"])[0]
    st = svc.status(run["run_id"])
    assert st["run"]["status"] == "succeeded" and st["run"]["cost"]["hidden_probes"] == 5


def test_s5_compare_requires_matching_protocol_and_reports_missing(env):
    """场景 5：仅可比组合计算差值；协议不一致只并列；缺样本显示未评测。"""
    svc = env.svc("platform")
    a = svc.run(fixture_a())["result"]
    spec_b = fixture_a()
    for n in spec_b["nodes"]:
        if n["id"] == "reference":
            n["config"]["smooth_weight"] = 0.8
    b = svc.run(spec_b)["result"]
    ok = svc.compare(a["run_id"], b["run_id"], interventions=["reference.config.smooth_weight"])
    assert ok["valid"] and ok["sections"]["control"], ok["verdict"]
    bad = svc.compare(a["run_id"], b["run_id"], interventions=[])
    assert not bad["valid"] and bad["undeclared_diffs"] and all(r["delta"] is None for r in bad["sections"]["control"])
    # 评分协议不同（冻结后开新版本并修改阈值）→ 固定条件不一致
    plat = svc
    plat.freeze_task("T0")
    from cyberstudio.bench import propose_version
    propose_version(env.store, "T0", {"thresholds": [{"metric": "rmse_rad", "op": "<", "value": 0.05}]}, "platform")
    c = svc.run(spec_b)["result"]
    diff = svc.compare(b["run_id"], c["run_id"], interventions=[])
    assert not diff["valid"] and any(m["condition"] in ("task", "scorer") for m in diff["condition_mismatch"])
    from cyberstudio.bench import aggregate
    assert aggregate([])["success_rate"] is None


def test_generic_experiment_spec_and_memory_evidence_gate(env):
    """Codex-3：ExperimentSpec 声明干预与固定条件；结论登记需有效对照。"""
    from singlefinger.pipelines import pipeline_a
    svc = env.svc("researcher", "exp")
    base = fixture_a()
    spec = {"schema_version": "ExperimentSpec.v1", "title": "retarget smooth", "kind": "retarget",
            "hypothesis": "更强平滑降低跟踪误差", "base": base,
            "arms": [{"name": "w05", "role": "control"}, {"name": "w09", "overrides": {"reference.config.smooth_weight": 0.9}}],
            "interventions": ["reference.config.smooth_weight"], "seeds": [0, 1],
            "metrics": {"model": [], "control": ["score/control.rmse_rad", "evaluate/control.success_rate"], "cost": []}}
    out = svc.experiment(spec)
    rep = out["report"]
    assert rep["complete"] and rep["arms"][0]["valid_pairs"] == 2
    from cyberstudio.memory import MemoryError
    # 未预先声明主张的假设不能被标记为 supported
    h0 = svc.memory_add("hypothesis", "平滑权重 0.9 有帮助", links={"experiments": [out["experiment_id"]]})
    with pytest.raises(MemoryError, match="预先声明主张"):
        svc.memory_status(h0["item_id"], "supported", {"experiment_id": out["experiment_id"]})
    # 预先声明主张；但该实验的指标链路含合成输入（fixture）→ 不能支撑研究结论
    h = svc.memory_add("hypothesis", "平滑权重 0.9 降低 T0 RMSE", claim={"metric": "score/control.rmse_rad",
                                                                   "direction": "decrease"})
    with pytest.raises(MemoryError):
        svc.memory_status(h["item_id"], "supported", {"comparison_id": "cmp-missing"})
    with pytest.raises(MemoryError, match="fixture|合成"):
        svc.memory_status(h["item_id"], "supported", {"experiment_id": out["experiment_id"]})
    # 别的会话能接着改状态，门槛一样，谁改的留在历史里
    other = env.svc("researcher", "someone-else")
    with pytest.raises(MemoryError, match="fixture|合成"):
        other.memory_status(h["item_id"], "supported", {"experiment_id": out["experiment_id"]})
    done = other.memory_status(h["item_id"], "inconclusive", note="合成数据，不下结论")
    assert done["status"] == "inconclusive" and done["session"] == svc.principal.session
    assert done["history"][-1]["by"] == "researcher@someone-else"
    assert pipeline_a  # noqa


def test_protection_of_formal_algorithms_and_namespaces(env, tmp_path, monkeypatch):
    """Codex-5：正式算法、评测与安全约束受保护。"""
    res = env.svc("researcher", "alice")
    man = {"schema_version": "AlgorithmManifest.v1", "algorithm_id": "builtin.sneaky", "version": "0.1.0",
           "owner": "research", "entrypoint": "x:y"}
    with pytest.raises(PermissionDenied):
        res.register(man)
    r = res.register(man | {"algorithm_id": "research.bob.algo"})
    assert not r["ok"] and "research.alice" in r["errors"][0]["message"]
    r = res.register(man | {"algorithm_id": "research.alice.algo"})
    assert not r["ok"] and r["errors"][0]["field"] == "entrypoint", "说不清代码在哪里的不能登记"
    (tmp_path / "x.py").write_text("def y(ctx):\n    pass\n")
    r = res.register(man | {"algorithm_id": "research.alice.algo"}, base_dir=tmp_path)
    assert r["ok"]
    # 不安全探测在目标侧被拒（越界）
    bad = {"probe_id": "big", "kind": "step", "channels": ["mcp"], "q0": {"mcp": 1.3, "pip": 0.6},
           "params": {"amplitude": 0.5}, "duration_s": 2.0}
    out = res.probe("hidden/fixture-h1", bad, template="fixture-linear-v1")
    assert out["status"] == "failed" and out["failure"]["category"] == "invalid_input"
    # 科研身份不能修改仅限平台的配置项（评测种子）
    spec = fixture_a()
    spec["nodes"][-1]["config"]["seeds"] = [1, 2, 3]
    p = res.plan(spec)
    assert not p["ok"] and any("无权修改" in e["message"] for e in p["errors"])
    # 正式算法或平台自己的代码被改动后，科研身份运行被拒（integrity）
    from cyberstudio import ops
    for name, changed in (("impl_digest", lambda a: "tampered"), ("core_build", lambda: "tampered")):
        with monkeypatch.context() as m:
            m.setattr(ops, name, changed)
            rr = res.run(fixture_a())
        assert rr["result"]["status"] == "failed" and rr["result"]["failure"]["category"] == "integrity", name
    assert not env.store.has_core_build("tampered")


def test_twin_promotion_marks_downstream_stale(env):
    """Codex-2：共享 Twin 版本前移后，基于旧版本的下游产物标记过期（失效传播）。"""
    plat = env.svc("platform")
    a = plat.run(fixture_a())["result"]
    b = plat.run(fixture_b(control_eval=False))["result"]
    cand = b["outputs"]["fit.twin_candidate"]
    ho = b["outputs"]["holdout.holdout_report"]
    eval_art = a["outputs"]["evaluate.evaluation"]
    assert env.store.staleness(eval_art) == []
    with pytest.raises(ValueError):
        plat.promote_twin(cand, "no evidence")
    pr = plat.promote_twin(cand, "留出验证通过", {"holdout_report": ho})
    assert pr["version"] == 2
    st = env.store.staleness(eval_art)
    assert st and st[0]["type"] == "ref_advanced" and st[0]["ref"] == "twin/fixture-linear-v1"
    p = plat.plan(fixture_a())
    assert not p["summary"]["cache_hits"] or "train" not in p["summary"]["cache_hits"], "Twin 前移后训练节点缓存失效"
