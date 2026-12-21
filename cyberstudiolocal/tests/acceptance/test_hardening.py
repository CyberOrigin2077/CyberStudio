"""对抗式审查确认的漏洞回归测试：每个用例对应一个已复现的攻击路径，修复后必须被拒绝。"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from cyberstudio.config import AuthenticationError, resolve_principal
from tests.conftest import fixture_a, fixture_b

ROOT = Path(__file__).resolve().parents[2]


def test_forged_vault_cannot_authenticate_or_feed_hidden_data(env, tmp_path, monkeypatch):
    """CORE-3：调用方改 CYBER_VAULT 指向自建 vault，不能认证为 platform；被篡改的隐藏秘密拒绝使用。"""
    fake = tmp_path / "fakevault" / "tokens"
    fake.mkdir(parents=True)
    (fake / "platform.token").write_text("forged")
    monkeypatch.setenv("CYBER_VAULT", str(fake.parent))
    monkeypatch.setenv("CYBER_TOKEN", "forged")
    with pytest.raises(AuthenticationError):
        resolve_principal("platform", "x", store=env.store)
    monkeypatch.delenv("CYBER_TOKEN")
    # 篡改登记 vault 中的隐藏参数 → 承诺摘要不符 → 探测拒绝（不会把伪造响应写进实验库）
    vault = Path(env.store.meta("vault_path"))
    sec = vault / "targets" / "hidden__fixture-h1.json"
    d = json.loads(sec.read_text())
    d["params"]["delay"] = 0.0
    sec.write_text(json.dumps(d))
    out = env.svc("researcher", "r").probe("hidden/fixture-h1", {
        "probe_id": "p", "kind": "step", "channels": ["mcp"], "q0": {"mcp": 0.55, "pip": 0.6},
        "params": {"amplitude": 0.2}, "duration_s": 2.0}, template="fixture-linear-v1")
    assert out["status"] == "failed" and out["failure"]["category"] == "integrity"


def test_research_op_cannot_forge_reserved_kinds(env, tmp_path):
    """SEC-1/SEC-6/CORE-2：非正式算法不能声明/产出保留类型、不能包装平台实现、不能自称真机证据。"""
    res = env.svc("researcher", "s1")
    base = {"schema_version": "AlgorithmManifest.v1", "version": "0.1.0", "owner": "research:s1",
            "entrypoint": "research_forge:run", "inputs": {}, "outputs": {"note": "Note"}}
    r = res.register(base | {"algorithm_id": "research.s1.forge", "outputs": {"rep": "AuditReport"}})
    assert not r["ok"] and r["errors"][0]["field"] == "outputs"
    for where in ("cyberstudio.targets:probe_hidden", "cyberstudio:run", "singlefinger.ops.sysid:bench_evaluate"):     # 核心与自带的内容
        r = res.register(base | {"algorithm_id": "research.s1.wrap", "entrypoint": where})
        assert not r["ok"] and r["errors"][0]["field"] == "entrypoint" and "包装平台内部实现" in r["errors"][0]["message"], where
    r = res.register(base | {"algorithm_id": "research.s1.real", "evidence_kind": "real"})
    assert not r["ok"]
    # 声明为 Note、实际产出 AuditReport 的算子：执行时被拒
    mod = tmp_path / "research_forge.py"
    mod.write_text("def run(ctx):\n    ctx.put('note', 'AuditReport', {'x': 1}, summary={'candidate_id': 'c'})\n")
    import sys
    sys.path.insert(0, str(tmp_path))
    try:
        assert res.register(base | {"algorithm_id": "research.s1.sneak"}, base_dir=tmp_path)["ok"]
        out = res.run({"schema_version": "RunSpec.v1", "nodes": [{"id": "n", "op": "research.s1.sneak"}]})["result"]
        assert out["status"] == "failed" and out["failure"]["category"] == "denied"
        assert not env.store.artifacts(kind="AuditReport")
    finally:
        sys.path.remove(str(tmp_path))
    # 特权进程不在进程内执行非正式 Python 算法
    out = env.svc("platform").run({"schema_version": "RunSpec.v1", "nodes": [{"id": "n", "op": "research.s1.sneak"}]})
    assert out["result"]["failure"]["category"] == "denied"


def test_audit_seeds_never_appear_in_public_events(env):
    """SEC-3：审计种子不得出现在任何事件里。"""
    plat, aud = env.svc("platform"), env.svc("auditor")
    plat.freeze_task("T0")
    tune = {"schema_version": "RunSpec.v1", "nodes": [
        {"id": "ctrl", "op": "builtin.controller.tune", "inputs": {"twin": "ref:twin/fixture-linear-v1"},
         "config": {"max_nfev": 5}},
        {"id": "freeze", "op": "builtin.candidate.freeze", "inputs": {"controller": "ctrl.controller",
                                                                       "twin": "ref:twin/fixture-linear-v1"}}]}
    cand = plat.run(tune)["result"]["outputs"]["freeze.candidate"]
    out = aud.audit(cand, audit_target="audit/fixture-a1", episodes_per_seed=1)["result"]
    assert out["status"] == "succeeded", out.get("failure")
    seeds = json.loads((Path(env.store.meta("vault_path")) / "targets" / "audit__fixture-a1.json").read_text())["eval_seeds"]
    blob = json.dumps(env.store.events(limit=100000), ensure_ascii=False)
    assert not any(f"seed {s}" in blob or f'"seed": {s}' in blob for s in seeds)
    # 不同审计条件（未见参考族）不复用旧报告
    out2 = aud.audit(cand, audit_target="audit/fixture-a1", split="heldout_unseen", episodes_per_seed=1)["result"]
    assert out2["outputs"]["audit.audit_report"] != out["outputs"]["audit.audit_report"]


def test_recover_researcher_run_by_platform_runs_as_submitter(env):
    """SEC-2/CORE-9：平台代为恢复科研运行时，在独立 worker 中以提交者身份执行，探测记科研额度。"""
    res = env.svc("researcher", "rec")
    from cyberstudio import runner
    sub = runner.submit(env.store, res.principal, fixture_b(control_eval=False))
    rid = sub["run_id"]
    env.store.update_run(rid, status="running")
    env.store.upsert_attempt(rid, 1, status="running", worker_pid=999999, host="nowhere")
    out = env.svc("platform").recover()
    row = next(x for x in out if x["run_id"] == rid)
    assert row["action"] == "resumed_in_worker" and row["as"].startswith("researcher")
    for _ in range(240):
        if env.store.run(rid)["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.5)
    assert env.store.run(rid)["status"] == "succeeded", env.store.run(rid).get("result")
    debits = [e for e in env.store.ledger_entries(run_id=rid) if e["kind"] == "debit" and e["ledger_id"].startswith("target:")]
    assert debits and all("/research:" in e["ledger_id"] for e in debits)
    # 科研身份不能重试/恢复他人的运行
    other = env.svc("researcher", "intruder")
    from cyberstudio.security import PermissionDenied
    with pytest.raises(PermissionDenied):
        other.retry(rid)


def test_holdout_must_be_separate_and_perturbed_target_shares_budget(env):
    """PHYS-3：留出观测不能来自拟合激励；SEC-9：扰动目标与基目标共用额度。"""
    res = env.svc("researcher", "ho")
    b = res.run(fixture_b(control_eval=False))["result"]
    spec = {"schema_version": "RunSpec.v1", "budget": {}, "nodes": [
        {"id": "h", "op": "builtin.sysid.holdout",
         "inputs": {"twin_base": "ref:twin/fixture-linear-v1", "twin_candidate": f"artifact:{b['outputs']['fit.twin_candidate']}",
                    "holdout_obs": f"artifact:{b['outputs']['hidden_obs.observations']}"}}]}
    r = res.run(spec)["result"]
    assert r["status"] == "failed" and "留出" in r["failure"]["message"]
    probe = {"probe_id": "pp", "kind": "step", "channels": ["mcp"], "q0": {"mcp": 0.55, "pip": 0.6},
             "params": {"amplitude": 0.2}, "duration_s": 2.0}
    before = env.store.ledger("target:hidden/finger-h1/research:hidden_probes")["used"]
    assert res.probe("hidden/finger-h1-perturbed", probe)["status"] == "succeeded"
    assert env.store.ledger("target:hidden/finger-h1/research:hidden_probes")["used"] == before + 1
    assert env.store.ledger("target:hidden/finger-h1-perturbed/research:hidden_probes") is None


def test_compare_replay_with_base_is_valid_and_pinned_change_is_declared(env):
    """CORE-12/REQ-3：重放与基线可配对；换固定参考时差异出现在 reference.outputs 路径上，可声明为干预。"""
    svc = env.svc("platform")
    base = svc.run(fixture_a())["result"]
    rp = svc.replay(base["run_id"])["result"]
    rep = svc.compare(base["run_id"], rp["run_id"], interventions=[])
    assert rep["valid"], rep["undeclared_diffs"]
    alt = fixture_a()
    for n in alt["nodes"]:
        if n["id"] == "reference":
            n["config"]["smooth_weight"] = 0.9
    new_ref = svc.run(alt, mode="partial", nodes=["reference"], base_run=base["run_id"])["result"]["outputs"]["reference.reference"]
    rp2 = svc.replay(base["run_id"], pins={"reference.reference": new_ref})["result"]
    bad = svc.compare(base["run_id"], rp2["run_id"], interventions=[])
    assert not bad["valid"] and any(d["path"].startswith("reference.outputs") for d in bad["undeclared_diffs"])
    good = svc.compare(base["run_id"], rp2["run_id"], interventions=["reference.outputs"])
    assert good["valid"], good["undeclared_diffs"]


def test_experiment_submission_is_all_or_nothing(env):
    """部分 arm 被拒时整个实验拒绝，不留下永远停在 submitted 的孤儿运行。"""
    res = env.svc("researcher", "aon")
    base = fixture_a()
    spec = {"schema_version": "ExperimentSpec.v1", "title": "aon", "kind": "retarget", "hypothesis": "h", "base": base,
            "arms": [{"name": "ok", "role": "control"},
                     {"name": "bad", "overrides": {"evaluate.config.episodes_per_seed": 1}}],   # 科研身份不可改
            "interventions": ["evaluate.config.episodes_per_seed"], "seeds": [0]}
    out = res.experiment(spec)
    assert out["status"] == "rejected"
    assert env.store.runs(experiment_id=out["experiment_id"]) == []
