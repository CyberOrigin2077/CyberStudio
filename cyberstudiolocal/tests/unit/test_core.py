"""存储、协议、规划的单元测试。"""
from __future__ import annotations

import numpy as np
import pytest

from cyberstudio.experiments import apply_overrides
from cyberstudio.schemas import AlgorithmManifest, ExperimentSpec, RunSpec
from cyberstudio.security import PermissionDenied
from cyberstudio.store.cas import npz_bytes
from tests.conftest import fixture_a


def test_cas_atomic_and_deterministic_npz(env):
    s = env.store
    arr = {"a": np.arange(10.0), "b": np.eye(3)}
    assert npz_bytes(arr) == npz_bytes(arr), "NPZ 必须确定性写出，缓存键依赖内容摘要"
    a = s.put_artifact(kind="X", payload=arr, run_id="r", attempt=1, node="n", output_name="o", evidence_kind="sim",
                       provenance={}, media_type="application/x-npz", emit_event=False)
    ok, _ = s.verify_artifact(a["artifact_id"])
    assert ok
    p = s.cas.path_for(a["sha256"])
    p.write_bytes(b"corrupted")
    ok, why = s.verify_artifact(a["artifact_id"])
    assert not ok and "摘要" in why or "大小" in why


def test_event_dedupe_and_ledger(env):
    s = env.store
    e1 = s.add_event("r1", 1, "log", "n", {"x": 1}, dedupe_key="ext-1")
    e2 = s.add_event("r1", 1, "log", "n", {"x": 1}, dedupe_key="ext-1")
    assert e1 and e2 is None and len(s.events("r1")) == 1
    s.ensure_ledger("L1", "test", "probes", 2, "t")
    s.ensure_ledger("L2", "test", "probes", 10, "t")
    for i in range(2):
        ok, short, _ = s.debit_many([("L1", 1), ("L2", 1)], run_id="r1", node="n", principal="p", reason="x", idem=f"k{i}")
        assert ok
    ok, short, _ = s.debit_many([("L1", 1), ("L2", 1)], run_id="r1", node="n", principal="p", reason="x", idem="k2")
    assert not ok and short == "L1"
    assert s.ledger("L2")["used"] == 2, "不足时不能部分扣减"
    ok, short, _ = s.debit_many([("L1", 1), ("L2", 1)], run_id="r1", node="n", principal="p", reason="x", idem="k0")
    assert not ok and short == "__duplicate__" and s.ledger("L1")["used"] == 2, "同一幂等键只扣一次且不得重新采样"
    # 精确匹配：含下划线的键不会被 LIKE 通配误判为重复
    s.ensure_ledger("L3", "test", "probes", 5, "t")
    assert s.debit_many([("L3", 1)], run_id="r1", node="a_b", principal="p", reason="x", idem="r1:1:a_b:probe0")[0]
    assert s.debit_many([("L3", 1)], run_id="r1", node="a1b", principal="p", reason="x", idem="r1:1:a1b:probe0")[0]
    assert s.ledger("L3")["used"] == 2
    assert [e["kind"] for e in s.ledger_entries("L1")] == ["debit", "debit", "rejected"]


def test_manifest_validation_field_errors_and_html_sample(env):
    sample = {"schema_version": "AlgorithmManifest.v1", "algorithm_id": "ext.retarget", "version": "0.1.0",
              "revision": "fixture-r1", "owner": "retarget", "entrypoint": "fixtures.retarget:generate_reference",
              "inputs": ["HumanEpisode.v1"], "outputs": ["RobotReference.v1"],
              "supports": {"robots": ["fixture-hand-v1"], "channels": ["joint_pos"]},
              "config": {"smooth_weight": {"type": "number", "range": [0, 1], "default": 0.5,
                                           "stage": "generate_reference", "impact": ["reference", "execute", "evaluation"]}},
              "environment_lock": "fixture-env-v1", "changelog": "增加关节目标样例"}
    m = AlgorithmManifest.model_validate(sample)
    assert m.inputs == {"humanepisode": "HumanEpisode"}
    r = env.svc().validate_manifest(sample | {"version": "v1", "config": {"w": {"type": "number", "range": [0, 1],
                                                                                "default": 3}}})
    fields = {e["field"] for e in r["errors"]}
    assert "version" in fields


def test_experiment_spec_rejects_undeclared_override():
    base = RunSpec.model_validate(fixture_a())
    with pytest.raises(Exception):
        ExperimentSpec.model_validate({"title": "x", "kind": "retarget", "hypothesis": "h", "base": base.model_dump(),
                                       "arms": [{"name": "a", "role": "control"},
                                                {"name": "b", "overrides": {"reference.config.smooth_weight": 0.9}}],
                                       "interventions": ["train.config.max_nfev"]})
    rs = apply_overrides(base, {"reference.config.smooth_weight": 0.9}, seed=3)
    assert rs.node("reference").config["smooth_weight"] == 0.9 and rs.seed == 3


def test_plan_modes_config_errors_and_cache(env):
    svc = env.svc("platform")
    spec = fixture_a()
    spec["nodes"][2]["config"]["smooth_weight"] = 1.7
    p = svc.plan(spec)
    assert not p["ok"] and any("越界" in e["message"] for e in p["errors"])
    spec = fixture_a()
    p = svc.plan(spec, mode="partial", nodes=["reference"])
    assert not p["ok"], "无基线时 partial 需要祖先输出"
    r = svc.run(fixture_a())
    assert r["result"]["status"] == "succeeded"
    p2 = svc.plan(fixture_a())
    assert p2["summary"]["cache_hits"], "相同规格再次计划应命中缓存（确定性节点）"
    p3 = svc.plan(fixture_a(), mode="partial", nodes=["reference"], base_run=r["run_id"])
    assert p3["ok"] and set(p3["summary"]["pinned"]) == {"episode", "interaction"}
    p4 = svc.plan(fixture_a(), mode="replay", base_run=r["run_id"])
    assert "train" in p4["summary"]["pinned"] and not p4["summary"]["train_nodes_executed"]


def test_task_freeze_versions(env):
    plat, res = env.svc("platform"), env.svc("researcher")
    from cyberstudio.security import PermissionDenied
    with pytest.raises(PermissionDenied):
        res.freeze_task("T0")
    t = plat.freeze_task("T0")
    assert t["status"] == "frozen" and t["version"] == 1
    assert any(d["action"] == "task.freeze" for d in env.store.access_log(denied_only=True))


# ---------------------------------------------------------------------- 失效沿血缘传播
def _art(env, name, parents=()):
    return env.store.put_artifact(kind="Note", payload={"name": name}, run_id="", attempt=0, node="t", output_name=name,
                                  evidence_kind="sim", provenance={}, parents=list(parents), emit_event=False)["artifact_id"]


def _invalidated(env, aid):
    return [(r["artifact_id"], r["self"]) for r in env.store.staleness(aid) if r["type"] == "invalidated"]


def test_invalidation_reaches_descendants_along_a_chain(env):
    a = _art(env, "a")
    b = _art(env, "b", [a])
    c = _art(env, "c", [b])
    other = _art(env, "other")
    out = env.svc("platform").invalidate(b, "算错了")
    assert out["artifact_id"] == b and out["affected_descendants"] == [c]
    assert _invalidated(env, a) == [] and _invalidated(env, other) == [], "上游与无关的产物不受影响"
    assert _invalidated(env, b) == [(b, True)], "本身作废"
    assert _invalidated(env, c) == [(b, False)], "祖先作废"
    assert env.store.staleness(c)[0]["reason"] == "算错了"


def test_invalidation_reaches_descendants_through_a_diamond(env):
    top = _art(env, "top")
    left, right = _art(env, "left", [top]), _art(env, "right", [top])
    bottom = _art(env, "bottom", [left, right])
    out = env.svc("platform").invalidate(top, "源头作废")
    assert sorted(out["affected_descendants"]) == sorted([left, right, bottom]), "每个后代只算一次"
    assert _invalidated(env, bottom) == [(top, False)]
    env.svc("platform").invalidate(left, "又一处")
    assert sorted(_invalidated(env, bottom)) == sorted([(top, False), (left, False)])
    assert _invalidated(env, right) == [(top, False)], "兄弟作废不影响它"


def test_invalidating_twice_keeps_the_latest_reason(env):
    a = _art(env, "a")
    plat = env.svc("platform")
    plat.invalidate(a, "第一次")
    plat.invalidate(a, "第二次")
    assert [r["reason"] for r in env.store.staleness(a)] == ["第二次"]
    assert env.store.q1("SELECT COUNT(*) n FROM invalidations")["n"] == 1


def test_invalidated_results_are_not_reused_from_cache(env):
    svc = env.svc()
    first = svc.run(fixture_a())["result"]
    again = svc.run(fixture_a())["run_id"]
    assert [n["node"] for n in env.store.node_runs(again) if n["cache_hit"]], "相同规格再跑会命中缓存"
    env.svc("platform").invalidate(first["outputs"]["reference.reference"], "重做")
    third = svc.run(fixture_a())["run_id"]
    hits = {n["node"] for n in env.store.node_runs(third) if n["cache_hit"]}
    assert "episode" in hits and not {"reference", "train"} & hits, "作废的产物与它的下游都要重新算"


def test_only_platform_or_owner_may_invalidate(env):
    a = _art(env, "a")
    with pytest.raises(PermissionDenied):
        env.svc().invalidate(a, "我觉得不对")
    assert env.store.staleness(a) == []
    row = env.store.access_log(limit=1, denied_only=True)[0]
    assert (row["action"], row["resource"], row["role"]) == ("invalidate", a, "researcher")
