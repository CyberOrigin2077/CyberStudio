"""平台登记到 builtin.* 的子进程实现（正式实现）：能力标识、执行环境、保留产物类型、逐回合配对与记忆门槛。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from cyberstudio.memory import MemoryError as MemErr
from cyberstudio.registry import validate_manifest
from cyberstudio.security import PermissionDenied

ROOT = Path(__file__).resolve().parents[2]
MAN = ROOT / "fixtures/manifests/builtin_fake_eval.json"


def _man(**over):
    return json.loads(MAN.read_text()) | over


def _spec(**config):
    return {"schema_version": "RunSpec.v1", "title": "正式评测实现", "pipeline": "test",
            "nodes": [{"id": "eval", "op": "builtin.test.fake-eval", "config": config}]}


def _ready(env):
    plat = env.svc("platform")
    assert plat.register(_man(), base_dir=MAN.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)
    return plat, env.svc("researcher")


def test_manifest_capability_and_runtime_fields():
    m, errs = validate_manifest(_man())
    assert not errs and m.capability == "s2s/policy-evaluation" and m.runtime.env == "testenv"
    for bad in ({"capability": "s2s"}, {"capability": "sim/eval"}, {"capability": "S2S/Eval"},
                {"runtime": {"env": "Bad Env"}}, {"runtime": {"env": "x", "location": "ssh:host"}}):
        assert validate_manifest(_man(**bad))[1], bad
    # 旧清单不写这两个字段也有效：能力未归类、用平台自己的解释器
    old = {k: v for k, v in _man().items() if k not in ("capability", "runtime")}
    m, errs = validate_manifest(old)
    assert not errs and m.capability == "" and m.runtime.env == ""


def test_only_platform_registers_formal_external_and_only_as_subprocess(env):
    with pytest.raises(PermissionDenied):
        env.svc("researcher").register(_man(), base_dir=MAN.parent)
    plat = env.svc("platform")
    bad = plat.register(_man(entrypoint="fixtures.adapters.fake_eval_cli:main"), base_dir=MAN.parent)
    assert not bad["ok"] and bad["errors"][0]["field"] == "entrypoint"
    bad = plat.register(_man(code_paths=[]), base_dir=MAN.parent)
    assert not bad["ok"] and bad["errors"][0]["field"] == "code_paths"
    bad = plat.register(_man(code_paths=["../adapters/没有这个文件.py"]), base_dir=MAN.parent)
    assert not bad["ok"] and bad["errors"][0]["field"] == "code_paths"
    reg = plat.register(_man(), base_dir=MAN.parent)
    assert reg["ok"] and reg["code_digest"]
    row = next(a for a in plat.algorithms() if a["algorithm_id"] == "builtin.test.fake-eval")
    assert row["capability"] == "s2s/policy-evaluation" and row["runtime"]["env"] == "testenv"


def test_runtime_env_must_be_registered_by_platform(env):
    plat = env.svc("platform")
    assert plat.register(_man(), base_dir=MAN.parent)["ok"]
    res = env.svc("researcher")
    r = res.run(_spec())["result"]
    assert r["status"] == "failed" and r["failure"]["category"] == "invalid_input"
    assert "testenv" in r["failure"]["message"] and r["failure"]["return_to"] == "platform"
    with pytest.raises(PermissionDenied):
        res.set_runtime_env("testenv", sys.executable)
    with pytest.raises(ValueError):
        plat.set_runtime_env("testenv", "/没有/这个/解释器")
    plat.set_runtime_env("testenv", sys.executable)
    assert [e["name"] for e in plat.runtime_envs()] == ["testenv"] and plat.runtime_envs()[0]["available"]
    r = res.run(_spec())["result"]
    assert r["status"] == "succeeded", r.get("failure")


def test_formal_subprocess_produces_reserved_kind_with_formal_evidence(env):
    _, res = _ready(env)
    r = res.run(_spec())["result"]
    assert r["status"] == "succeeded", r.get("failure")
    ev = env.store.artifact(r["outputs"]["eval.evaluation"])
    assert ev["kind"] == "EvaluationReport" and ev["content_schema"] == "EvaluationReport.v1"
    assert ev["evidence_kind"] == "sim" and not ev["provenance"]["fixture_lineage"]
    me = r["metric_evidence"]["control.score_mean"]
    assert me["algorithm"].startswith("builtin.test.fake-eval@") and me["kind"] == "sim"
    assert r["metric_units"]["eval/control.score_mean"] == "分"
    # 实现方自己的产物类型：平台没有它的协议，按不透明内容登记，只记下它声明的 schema_version
    raw = env.store.artifact(r["outputs"]["eval.raw"])
    assert raw["kind"] == "FakeRaw" and raw["content_schema"] == "FakeRaw.v9"


def test_protocol_kind_output_must_carry_schema_version(env):
    _, res = _ready(env)
    r = res.run(_spec(mode="no_schema"))["result"]
    assert r["status"] == "failed" and r["failure"]["category"] == "invalid_input"
    assert "schema_version" in r["failure"]["message"]


def test_code_change_requires_a_new_version(env, tmp_path):
    # 正式实现的代码变了：运行前的完整性检查拒绝执行；同一个版本号不能重新登记，升了版本号才恢复
    script = tmp_path / "eval_cli.py"
    script.write_text((ROOT / "fixtures/adapters/fake_eval_cli.py").read_text())
    man = _man(entrypoint=f"cmd:python {script}", code_paths=[str(script)])
    plat, res = env.svc("platform"), env.svc("researcher")
    assert plat.register(man, base_dir=MAN.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)
    assert res.run(_spec())["result"]["status"] == "succeeded"
    script.write_text(script.read_text() + "\n# 改动\n")
    r = res.run(_spec(effect=1.0))["result"]
    assert r["status"] == "failed" and r["failure"]["category"] == "integrity"
    bad = plat.register(man, base_dir=MAN.parent)
    assert not bad["ok"] and "请升级版本号" in bad["errors"][0]["message"]
    assert res.run(_spec(effect=1.0))["result"]["failure"]["category"] == "integrity", "登记没有变，还是不能跑"
    assert plat.register(man | {"version": "0.1.1"}, base_dir=MAN.parent)["ok"]
    r = res.run(_spec(effect=1.0))
    assert r["result"]["status"] == "succeeded" and env.store.run(r["run_id"])["lock"]["eval"]["op"] == "builtin.test.fake-eval@0.1.1"


def test_paired_episode_interval_gates_memory_conclusions(env):
    _, res = _ready(env)
    base = res.run(_spec())["result"]["run_id"]
    noisy = res.run(_spec(effect=0.2, spread=2.0))["result"]["run_id"]      # 均值差 +0.2，但各回合有正有负
    clear = res.run(_spec(effect=3.0, spread=0.5))["result"]["run_id"]      # 每个回合都更高
    iv = ["eval.config.effect", "eval.config.spread"]

    c1 = res.compare(base, noisy, interventions=iv)
    row = next(r for r in c1["sections"]["control"] if r["metric"] == "control.score_mean")
    assert c1["valid"] and row["delta"] == pytest.approx(0.2)
    p = row["paired"]
    assert p["n"] == 12 and p["episode_metric"] == "score" and p["mean_delta"] == pytest.approx(0.2)
    assert p["ci95"][0] < 0 < p["ci95"][1] and p["b_higher"] == 6 and p["a_higher"] == 6
    assert c1["paired_episodes"]["metrics"]["score"]["n"] == 12
    h1 = res.memory_add("hypothesis", "小改动提高分数", claim={"metric": "control.score_mean", "direction": "increase"})
    with pytest.raises(MemErr, match="95% 区间"):
        res.memory_status(h1["item_id"], "supported", evidence={"comparison_id": c1["comparison_id"]})
    with pytest.raises(MemErr):
        res.memory_status(h1["item_id"], "refuted", evidence={"comparison_id": c1["comparison_id"]})
    assert res.memory_status(h1["item_id"], "inconclusive")["status"] == "inconclusive"

    c2 = res.compare(base, clear, interventions=iv)
    p2 = next(r for r in c2["sections"]["control"] if r["metric"] == "control.score_mean")["paired"]
    assert p2["ci95"][0] > 0 and p2["b_higher"] == 12
    h2 = res.memory_add("hypothesis", "大改动提高分数", claim={"metric": "control.score_mean", "direction": "increase"})
    done = res.memory_status(h2["item_id"], "supported", evidence={"comparison_id": c2["comparison_id"]})
    assert done["status"] == "supported" and done["links"]["evidence"][-1]["paired"]["n"] == 12
    # 反方向的主张：同一份证据只能用来反驳它
    h3 = res.memory_add("hypothesis", "大改动降低分数", claim={"metric": "control.score_mean", "direction": "decrease"})
    with pytest.raises(MemErr):
        res.memory_status(h3["item_id"], "supported", evidence={"comparison_id": c2["comparison_id"]})
    assert res.memory_status(h3["item_id"], "refuted", evidence={"comparison_id": c2["comparison_id"]})["status"] == "refuted"

    # 对照无效（有未声明的差异）时不给配对统计
    c3 = res.compare(base, clear, interventions=["eval.config.effect"])
    assert not c3["valid"] and all("paired" not in r for r in c3["sections"]["control"])
