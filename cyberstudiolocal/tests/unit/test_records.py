"""运行时记录按结构定义校验：产物信封、事件、运行结果；适配器不能冒充平台的事件。"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from cyberstudio.schemas import ArtifactEnvelope, RunResult, event_type_ok
from cyberstudio.schemas.core import EVENT_TYPES, PLATFORM_EVENT_PREFIXES
from cyberstudio.store import RecordError
from tests.conftest import fixture_b

SRC = Path(__file__).resolve().parents[2] / "src"


def _put(env, **over):
    return env.store.put_artifact(**{"kind": "Note", "payload": {"x": 1}, "run_id": "", "attempt": 0, "node": "t",
                                     "output_name": "o", "evidence_kind": "sim", "provenance": {}, "emit_event": False} | over)


def _count(env, table):
    return env.store.q1(f"SELECT COUNT(*) n FROM {table}")["n"]


# ---------------------------------------------------------------------- 产物
@pytest.mark.parametrize("bad, word", [({"evidence_kind": "simulated"}, "evidence_kind"), ({"evidence_kind": ""}, "evidence_kind"),
                                       ({"visibility": "secret"}, "visibility"), ({"attempt": "第一次"}, "attempt"),
                                       ({"provenance": {"evidence_kind": "很真"}}, "provenance.evidence_kind"),
                                       ({"provenance": {"seed": "abc"}}, "provenance.seed")])
def test_bad_artifacts_are_refused(env, bad, word):
    before = _count(env, "artifacts"), _count(env, "lineage")
    parent = _put(env, output_name="parent")["artifact_id"]
    with pytest.raises(RecordError, match=word):
        _put(env, parents=[parent], **bad)
    assert (_count(env, "artifacts"), _count(env, "lineage")) == (before[0] + 1, before[1]), "不留下半条记录"


def test_provider_details_go_to_extra(env):
    """内容提供方自己的来源信息原样留着，归到 extra；平台认得的键不动。"""
    aid = _put(env, provenance={"bundle": "s2s-1", "host": {"platform": "x"}, "seed": 3, "algorithm": "ext.x@1.0.0"})["artifact_id"]
    prov = env.store.artifact(aid)["provenance"]
    assert prov == {"seed": 3, "algorithm": "ext.x@1.0.0", "extra": {"bundle": "s2s-1", "host": {"platform": "x"}}}
    aid = _put(env, output_name="o2", provenance={"extra": {"a": 1}, "b": 2})["artifact_id"]
    assert env.store.artifact(aid)["provenance"] == {"extra": {"a": 1, "b": 2}}


def test_everything_a_run_writes_fits_the_schemas(env):
    run = env.svc("platform").run(fixture_b())
    res = env.store.run(run["run_id"])["result"]
    RunResult.model_validate(res)
    assert res["metric_evidence"] and res["evidence_kinds"]
    for a in env.store.artifacts(run_id=run["run_id"]):
        ArtifactEnvelope.model_validate({k: a[k] for k in ArtifactEnvelope.model_fields if k in a})
    assert all(event_type_ok(e["type"]) for e in env.store.events(run["run_id"]))


# ---------------------------------------------------------------------- 事件
@pytest.mark.parametrize("type_", ["", "随便", "run", "run.hacked", "node.finished", "job.done", "Run.finished", "x.", "a b.c"])
def test_unknown_event_types_are_refused(env, type_):
    with pytest.raises(RecordError, match="事件类型"):
        env.store.add_event("r1", 1, type_)
    assert not env.store.events("r1")


def test_namespaced_extension_events_are_fine(env):
    for t in ("vendor.imported", "vendor-x.step.done", "train.checkpoint"):
        assert env.store.add_event("r1", 1, t)["type"] == t


def test_every_event_the_platform_writes_is_listed():
    """src 里写死的事件类型都合法；平台自己的都在类型表里。"""
    found = set()
    for p in SRC.rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("add_event", "emit", "platform_event"):
                found |= {a.value for arg in n.args[:3] for a in ast.walk(arg)
                          if isinstance(a, ast.Constant) and isinstance(a.value, str) and ("." in a.value or a.value == "log")}
    assert {"run.finished", "job.killed", "job.launched"} <= found, "扫描规则失效了"
    assert not [t for t in found if not event_type_ok(t)]
    assert not [t for t in found if t.startswith(PLATFORM_EVENT_PREFIXES) and t not in EVENT_TYPES]


ADAPTER = '''
import json, pathlib, sys
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
out = pathlib.Path(spec["output_dir"])
(out / "note.json").write_text("{}")
(out / "outputs.json").write_text(json.dumps({"evidence_kind": "sim", "outputs": {"note": {"path": "note.json"}}, "events": [
    {"seq": 1, "type": "run.finished", "payload": {"status": "succeeded", "forged": True}},
    {"seq": 2, "type": "budget.debit", "payload": {"amount": -5}},
    {"seq": 3, "type": "不是类型"},
    {"seq": 4, "type": "vendor.note", "payload": {"x": 1}},
    {"seq": 5, "payload": {"message": "普通日志"}}]}))
'''


def _events(env, rid, type_):
    return [e["payload"] for e in env.store.events(rid) if e["type"] == type_]


@pytest.mark.parametrize("aid", ["ext.test.forge", "builtin.test.forge"])
def test_adapters_cannot_forge_platform_events(env, tmp_path, aid):
    """登记成正式实现的适配器也一样：事件是它自己写的，不是平台写的。"""
    (tmp_path / "forge.py").write_text(ADAPTER)
    plat = env.svc("platform")
    assert plat.register({"algorithm_id": aid, "version": "0.1.0", "owner": "t", "entrypoint": "cmd:python forge.py",
                          "outputs": {"note": "Note"}, "code_paths": ["forge.py"]}, base_dir=tmp_path)["ok"]
    run = env.svc().run({"nodes": [{"id": "n", "op": aid}]})
    rid = run["run_id"]
    assert run["result"]["status"] == "succeeded", run["result"].get("failure")
    done = _events(env, rid, "run.finished")
    assert len(done) == 1 and "forged" not in done[0], "只有平台写的那一条"
    assert not _events(env, rid, "budget.debit")
    logs = {p.get("type"): p for p in _events(env, rid, "log")}
    assert logs["run.finished"]["payload"] == {"status": "succeeded", "forged": True}, "原来的类型与内容留在日志里"
    assert logs["budget.debit"]["payload"] == {"amount": -5} and "不是类型" in logs
    assert _events(env, rid, "vendor.note") == [{"x": 1}] and {"message": "普通日志"} in _events(env, rid, "log")


# ---------------------------------------------------------------------- 在进程里跑的科研算法
def _research(env, tmp_path, body):
    (tmp_path / "records_op.py").write_text("from cyberstudio.ops.common import OpFailure\ndef run(ctx):\n"
                                            + "".join(f"    {x}\n" for x in body.splitlines()))
    svc = env.svc("researcher", "rec")
    assert svc.register({"algorithm_id": "research.rec.op", "version": "0.1.0", "owner": "t", "entrypoint": "records_op:run",
                         "outputs": {"note": "Note"}}, base_dir=tmp_path)["ok"]
    return svc.run({"nodes": [{"id": "n", "op": "research.rec.op"}]})


def test_research_operators_cannot_forge_platform_events(env, tmp_path):
    run = _research(env, tmp_path, "ctx.emit('run.finished', {'forged': True})\nctx.emit('my.step', {'i': 1})\nctx.put('note', 'Note', {})")
    assert run["result"]["status"] == "succeeded", run["result"].get("failure")
    assert len(_events(env, run["run_id"], "run.finished")) == 1 and _events(env, run["run_id"], "my.step") == [{"i": 1}]
    assert any(p.get("type") == "run.finished" for p in _events(env, run["run_id"], "log"))


def test_unknown_failure_category_becomes_op_error(env, tmp_path):
    run = _research(env, tmp_path, "raise OpFailure('没听说过', '坏了', ['一条说明'])")
    f = run["result"]["failure"]
    assert run["result"]["status"] == "failed" and f["category"] == "op_error" and f["message"] == "[没听说过] 坏了"
    assert f["fields"] == [{"message": "一条说明"}]
    assert env.store.run(run["run_id"])["status"] == "failed"


def test_a_result_that_does_not_fit_ends_the_run_as_failed(env, tmp_path):
    """算子交来的内容让运行结果不合结构定义：记成失败并说明，不能让运行一直停在 running。"""
    run = _research(env, tmp_path, "ctx.metric('control.x', 1.0)\nctx.metric_units['control.x'] = 5\nctx.put('note', 'Note', {})")
    row = env.store.run(run["run_id"])
    assert row["status"] == run["result"]["status"] == "failed"
    assert row["result"]["failure"]["category"] == "integrity" and "metric_units" in row["result"]["failure"]["message"]
    assert row["result"]["outputs"]["n.note"], "已经产出的产物仍列在结果里"
    assert _events(env, run["run_id"], "run.finished")[0]["status"] == "failed"
    assert json.loads((env.store.run_dir(run["run_id"]) / "result.json").read_text())["status"] == "failed"


@pytest.mark.parametrize("bad", [{"status": "done"}, {"outputs": ["a"]}, {"evidence_kind": "很真"}, {"多出来的": 1}])
def test_bad_results_are_refused(env, bad):
    run = env.svc().run(fixture_b(control_eval=False))
    before = env.store.run(run["run_id"])
    with pytest.raises(RecordError):
        env.store.update_run(run["run_id"], status="failed", result_json=before["result"] | bad)
    assert env.store.run(run["run_id"]) == before


@pytest.mark.parametrize("cancel, status", [(True, "cancelled"), (False, "failed")])
def test_results_written_by_recover_fit_the_schema(env, cancel, status):
    svc = env.svc()
    rid = svc.run(fixture_b(control_eval=False))["run_id"]
    with env.store.tx() as c:                         # 改成“worker 已经不在”的样子
        c.execute("UPDATE runs SET status='running', result_json=NULL, cancel_requested=? WHERE run_id=?", (int(cancel), rid))
        c.execute("UPDATE attempts SET status='running', worker_pid=0 WHERE run_id=?", (rid,))
    svc.recover(resume=False)
    row = env.store.run(rid)
    assert row["status"] == status
    RunResult.model_validate(row["result"])
    assert row["result"]["attempt"] == row["current_attempt"]
