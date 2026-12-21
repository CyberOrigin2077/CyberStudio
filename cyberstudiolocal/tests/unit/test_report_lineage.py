"""对照报告与实验报告带上游血缘：作废一个产物，引用它的报告跟着失效。"""
from __future__ import annotations

import sys

import pytest

from tests.conftest import fixture_b
from tests.unit.test_formal_provider import MAN, _man, _spec


def _edges(env, aid):
    return {r["role"]: r["parent"] for r in env.store.q("SELECT parent, role FROM lineage WHERE child=?", (aid,))}


def _stale(env, aid):
    return {r["artifact_id"] for r in env.store.staleness(aid) if r["type"] == "invalidated"}


@pytest.fixture()
def formal(env):
    plat = env.svc("platform")
    assert plat.register(_man(), base_dir=MAN.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)
    return plat, env.svc()


def test_comparison_report_knows_its_upstream(env, formal):
    plat, res = formal
    a, b = res.run(_spec())["result"], res.run(_spec(effect=3.0))["result"]
    cmp = res.compare(a["run_id"], b["run_id"], interventions=["eval.config.effect"])
    edges = _edges(env, cmp["artifact_id"])
    assert edges == {f"{side}:{k}": aid for side, r in (("a", a), ("b", b)) for k, aid in r["outputs"].items()}
    assert "a:eval.evaluation" in edges and "b:eval.evaluation" in edges
    prov = env.store.artifact(cmp["artifact_id"])["provenance"]
    assert prov["evidence_kind"] == "sim" == env.store.artifact(cmp["artifact_id"])["evidence_kind"]
    assert prov["fixture_lineage"] is False
    assert _stale(env, cmp["artifact_id"]) == set()
    out = plat.invalidate(a["outputs"]["eval.evaluation"], "评测有误")
    assert cmp["artifact_id"] in out["affected_descendants"]
    assert _stale(env, cmp["artifact_id"]) == {a["outputs"]["eval.evaluation"]}
    assert res.artifact(cmp["artifact_id"])["stale"], "产物接口显示过期"


def test_reports_on_synthetic_inputs_say_so(env):
    """合成输入的运行做出的对照，来源记录要带上合成血缘，证据类型是实际的最弱值。"""
    res = env.svc()
    a, b = (res.run(fixture_b(control_eval=False, max_nfev=n))["run_id"] for n in (25, 15))
    cmp = res.compare(a, b, interventions=["fit.config.max_nfev"])
    art = env.store.artifact(cmp["artifact_id"])
    assert art["provenance"]["fixture_lineage"] is True
    assert art["provenance"]["evidence_kind"] == art["evidence_kind"] == cmp["metric_evidence_kind"] == "fixture"


def test_experiment_report_knows_its_upstream(env, formal):
    plat, res = formal
    exp = res.experiment({"title": "x", "kind": "custom", "hypothesis": "x", "base": _spec(),
                          "arms": [{"name": "a", "role": "control"}, {"name": "b", "overrides": {"eval.config.effect": 3.0}}],
                          "interventions": ["eval.config.effect"], "seeds": [0, 1]})
    rep = exp["report"]["artifact_id"]
    edges = _edges(env, rep)
    runs = {r["run_id"]: env.store.run(r["run_id"])["result"]["outputs"] for r in exp["runs"]}
    assert len(runs) == 4
    assert edges == {f"{rid}:{k}": aid for rid, outs in runs.items() for k, aid in outs.items()}
    art = env.store.artifact(rep)
    assert art["provenance"]["evidence_kind"] == art["evidence_kind"] == "sim" and art["provenance"]["fixture_lineage"] is False
    victim = runs[exp["runs"][-1]["run_id"]]["eval.evaluation"]
    plat.invalidate(victim, "第二个种子的评测有误")
    assert _stale(env, rep) == {victim}


def test_runs_that_did_not_pair_are_not_upstream(env, formal):
    """缺了一边的种子配不成对，它的产物不是这份报告的依据。"""
    plat, res = formal
    exp = res.experiment({"title": "x", "kind": "custom", "hypothesis": "x", "base": _spec(),
                          "arms": [{"name": "a", "role": "control"}, {"name": "b", "overrides": {"eval.config.effect": 3.0}}],
                          "interventions": ["eval.config.effect"], "seeds": [0, 1]})
    lone = next(r["run_id"] for r in exp["runs"] if (r["arm"], r["seed"]) == ("a", 1))
    with env.store.tx() as c:
        c.execute("UPDATE runs SET experiment_id='' WHERE experiment_id=? AND arm='b' AND seed=1", (exp["experiment_id"],))
    rep = res.experiment_report(exp["experiment_id"])
    assert {p["seed"]: p.get("status") for p in rep["arms"][0]["pairs"]}[1] == "missing"
    assert not [role for role in _edges(env, rep["artifact_id"]) if role.startswith(lone)]
