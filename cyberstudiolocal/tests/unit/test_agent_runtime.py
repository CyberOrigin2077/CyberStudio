"""代理运行时里不依赖具体模型的部分：能力发现、工具运行时、会话、循环。模型用脚本化的替身，工具调用是真的。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from cyberstudio.agent import session as S
from cyberstudio.agent.loop import run_turn
from cyberstudio.agent.models import ModelTurn, ScriptedModel, ToolCall, get_model, last_tool_result
from cyberstudio.agent.tools import TOOLS, call_tool, tool_specs

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "fixtures/manifests/builtin_fake_eval.json"
SLOW = ROOT / "fixtures/manifests/ext_slow_job.json"


@pytest.fixture()
def ready(env):
    plat = env.svc("platform")
    assert plat.register(json.loads(EVAL.read_text()), base_dir=EVAL.parent)["ok"]
    assert plat.register(json.loads(SLOW.read_text()), base_dir=SLOW.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)
    return plat, env.svc("researcher")


def _spec(**config):
    return {"schema_version": "RunSpec.v1", "title": "代理提交的评测",
            "nodes": [{"id": "eval", "op": "builtin.test.fake-eval", "config": config}]}


def _call(name, **arguments):
    return ModelTurn(tool_calls=[ToolCall(id=f"c-{name}", name=name, arguments=arguments)], stop="tool_use",
                     usage={"input_tokens": 10, "output_tokens": 5})


# ------------------------------------------------------------------ 能力发现
def test_capabilities_group_providers_and_describe_inputs(ready):
    _, res = ready
    by = {g["capability"]: g for g in res.capabilities()}
    ev = by["s2s/policy-evaluation"]["providers"][0]
    assert ev["algorithm_id"] == "builtin.test.fake-eval" and ev["formal"] and ev["runtime"] == {
        "env": "testenv", "registered": True, "host": ""}
    job = by["shared/test-job"]["providers"][0]
    assert not job["formal"] and job["runtime"]["registered"] is False, "执行环境没登记要说出来"
    assert by[""]["providers"], "没写能力标识的算法归在未归类下，仍然能被发现"
    assert [g["capability"] for g in res.capabilities("evaluation")] == ["s2s/policy-evaluation"]
    assert [g["capability"] for g in res.capabilities(stage="shared")] == ["shared/test-job"]
    assert res.capabilities("没有这个词") == []

    d = res.capability("s2s/policy-evaluation")
    p = d["providers"][0]
    assert p["config"]["effect"]["range"] == [-10, 10] and p["config"]["episodes"]["default"] == 12
    assert p["node_template"]["op"].startswith("builtin.test.fake-eval@")
    assert res.capability("builtin.test.fake-eval")["capability"] == "s2s/policy-evaluation"
    with pytest.raises(KeyError):
        res.capability("s2s/没有")
    # 输入的可用产物：先跑出一个产物，再看它是否被列为候选
    r = res.run({"schema_version": "RunSpec.v1", "nodes": [{"id": "job", "op": "ext.test.slow-job", "config": {"steps": 1}}]})
    assert r["result"]["status"] == "failed", "执行环境 jobenv 还没登记"
    ready[0].set_runtime_env("jobenv", sys.executable)
    r = res.run({"schema_version": "RunSpec.v1", "nodes": [{"id": "job", "op": "ext.test.slow-job", "config": {"steps": 1}}]})
    assert r["result"]["status"] == "succeeded"
    note = res.capability("ext.test.slow-job")["providers"][0]["inputs"]["note"]
    assert note["optional"] and note["kind"] == "HumanEpisode"


# ------------------------------------------------------------------ 工具运行时
def test_tool_definitions_are_stable_and_errors_are_structured(ready):
    _, res = ready
    specs = tool_specs()
    assert [t["name"] for t in specs] == list(TOOLS), "顺序固定"
    assert {"capability_search", "capability_describe", "run_plan", "run_submit", "run_wait", "compare_runs",
            "artifact_describe", "memory_add", "skill_read"} <= set(TOOLS)
    # 22 是提醒线，不是永久的约束：一个工具对应一项稳定的领域操作，不随算法数量增长。要超过它，先想清楚是不是该合并。
    # 19 → 22（2026-12-20）：研究团队的协作契约是新的一类领域操作，只加了三个动词（看、委派、回报）；名册并进 team_view，
    # 读一条记忆的全文并进 memory_search
    assert len(TOOLS) <= 22, "少量稳定的动词，不随算法数量增长"
    for t in specs:
        assert t["input_schema"]["type"] == "object" and t["description"]
    assert "title" in next(t for t in specs if t["name"] == "memory_add")["input_schema"]["properties"]
    assert TOOLS["run_submit"].effect == "spend" and TOOLS["capability_search"].effect == "read"

    assert call_tool(res, "没有这个工具", {})["error"]["type"] == "unknown_tool"
    bad = call_tool(res, "run_wait", {"run_id": "x", "timeout_s": 99999, "extra": 1})
    assert not bad["ok"] and bad["error"]["type"] == "invalid_arguments" and len(bad["error"]["fields"]) == 2
    assert call_tool(res, "capability_describe", {"ref": "s2s/没有"})["error"]["type"] == "invalid"
    assert call_tool(res, "run_status", {"run_id": "run-没有"})["error"]["type"] == "invalid"
    plan = call_tool(res, "run_plan", {"spec": _spec(effect=99)})
    assert plan["ok"] and plan["result"]["ok"] is False and "越界" in plan["result"]["errors"][0]["message"]
    found = call_tool(res, "capability_search", {"query": "evaluation"})["result"]
    assert found[0]["providers"][0]["algo_ref"].startswith("builtin.test.fake-eval@")


def test_run_tools_submit_in_background_and_wait(ready, env):
    _, res = ready
    sub = call_tool(res, "run_submit", {"spec": _spec(effect=1.0)})["result"]
    assert sub["submitted"] and sub["status"] == "submitted"
    done = call_tool(res, "run_wait", {"run_id": sub["run_id"], "timeout_s": 60})["result"]
    assert done["status"] == "succeeded" and not done["timed_out"] and done["evidence_kind"] == "sim"
    assert done["metrics"]["control.score_mean"] == pytest.approx(12.75)
    assert done["outputs"]["eval.evaluation"]["kind"] == "EvaluationReport"
    aid = done["outputs"]["eval.evaluation"]["artifact_id"]
    art = call_tool(res, "artifact_describe", {"artifact_id": aid})["result"]
    assert art["algorithm"].startswith("builtin.test.fake-eval@") and art["integrity_ok"] and art["kind"] == "EvaluationReport"
    found = call_tool(res, "artifact_search", {"kind": "EvaluationReport"})["result"]
    assert found[0]["artifact_id"] == aid
    rej = call_tool(res, "run_submit", {"spec": _spec(effect=99)})["result"]
    assert rej["submitted"] is False and rej["errors"]
    assert call_tool(res, "run_list", {"limit": 5})["result"][0]["run_id"] == sub["run_id"]


def test_skills_are_discovered_from_registered_directories(ready, tmp_path):
    plat, res = ready
    d = tmp_path / "skills" / "demo-skill"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: demo-skill\ndescription: 演示用的做法说明\n---\n\n# 怎么做\n先发现能力，再预演。\n")
    from cyberstudio.security import PermissionDenied
    with pytest.raises(PermissionDenied):
        res.register_skills_dir("demo", tmp_path / "skills")
    plat.register_skills_dir("demo", tmp_path / "skills")
    assert call_tool(res, "skill_list", {})["result"] == [{"name": "demo-skill", "description": "演示用的做法说明", "source": "demo"}]
    got = call_tool(res, "skill_read", {"name": "demo-skill"})["result"]
    assert "先发现能力" in got["content"] and got["truncated"] is False
    assert call_tool(res, "skill_read", {"name": "没有"})["error"]["type"] == "invalid"


# ------------------------------------------------------------------ 循环与会话
def test_agent_loop_completes_a_task_with_real_tool_calls(ready, env):
    """脚本化的模型走完：发现能力 → 看说明 → 预演（第一次写错）→ 提交两次评测 → 等结果 → 对照 → 答复。"""
    _, res = ready

    def describe(messages):
        ref = last_tool_result(messages, "capability_search")[0]["providers"][0]["algo_ref"]
        return _call("capability_describe", ref=ref)

    def submit_both(messages):
        assert last_tool_result(messages, "run_plan")["ok"] is False, "模型能看到预演的错误"
        return ModelTurn(text="配置越界了，改成允许范围内的值。", stop="tool_use", usage={"input_tokens": 20}, tool_calls=[
            ToolCall("c-a", "run_submit", {"spec": _spec()}),
            ToolCall("c-b", "run_submit", {"spec": _spec(effect=3.0, spread=0.5)})])

    def runs_of(messages):
        return [json.loads(m["content"])["run_id"] for m in messages if m["role"] == "tool" and m["name"] == "run_submit"]

    def wait_both(messages):
        a, b = runs_of(messages)
        return ModelTurn(stop="tool_use", tool_calls=[ToolCall("w-a", "run_wait", {"run_id": a, "timeout_s": 60}),
                                                      ToolCall("w-b", "run_wait", {"run_id": b, "timeout_s": 60})])

    def compare(messages):
        a, b = runs_of(messages)
        return _call("compare_runs", run_a=a, run_b=b, interventions=["eval.config.effect", "eval.config.spread"])

    def answer(messages):
        c = last_tool_result(messages, "compare_runs")
        row = next(m for m in c["metrics"] if m["metric"] == "control.score_mean")
        a, b = runs_of(messages)
        return ModelTurn(text=f"{b} 比 {a} 高 {row['delta']:.1f} 分，逐回合配对区间 {row['paired']['ci95']}（仿真证据）。")

    model = ScriptedModel([_call("capability_search", query="evaluation"), describe,
                           _call("run_plan", spec=_spec(effect=99)), submit_both, wait_both, compare, answer])
    seen = []
    out = run_turn(res, model, "比较两种设置的评测分数", on_event=seen.append)
    assert out["stop"] == "end" and out["steps"] == 7 and out["tool_calls"] == 8 and len(out["runs"]) == 2
    assert all(env.store.run(r)["status"] == "succeeded" for r in out["runs"])
    assert out["runs"][1] in out["text"] and "仿真证据" in out["text"]
    assert [e["name"] for e in seen if e["type"] == "tool"][:3] == ["capability_search", "capability_describe", "run_plan"]

    sess = S.get(env.store, out["session_id"])
    assert sess["status"] == "idle" and sess["model"] == "scripted" and sess["title"] == "比较两种设置的评测分数"
    assert sess["usage"]["input_tokens"] == 10 * 4 + 20 and sess["meta"]["last_turn"]["runs"] == out["runs"]
    msgs = S.messages(env.store, out["session_id"])
    assert [m["role"] for m in msgs][:3] == ["user", "assistant", "tool"] and len(msgs) == 1 + 7 + 8
    assert "system" in model.calls[0] and "如实" in model.calls[0]["system"], "规矩写在系统提示里"
    assert model.calls[0]["tools"] == list(TOOLS)

    # 同一个会话接着问：历史都在
    model2 = ScriptedModel([lambda messages: ModelTurn(text=f"前面一共有 {len(messages)} 条消息。")])
    out2 = run_turn(res, model2, "刚才做了什么？", session_id=out["session_id"])
    assert out2["text"] == f"前面一共有 {len(msgs) + 1} 条消息。" and out2["session_id"] == out["session_id"]
    with pytest.raises(KeyError):
        run_turn(res, ScriptedModel([]), "x", session_id="ags-没有")


def test_agent_loop_limits_and_tool_errors(ready, env):
    _, res = ready
    # 工具出错不会中断循环：错误回给模型，由它改正
    model = ScriptedModel([_call("capability_describe", ref="s2s/没有"),
                           lambda m: ModelTurn(text="没有这项能力：" + json.loads(m[-1]["content"])["message"][:8])])
    out = run_turn(res, model, "用一项不存在的能力")
    msgs = S.messages(env.store, out["session_id"])
    assert msgs[2]["is_error"] is True and out["text"].startswith("没有这项能力")

    # 一轮里提交运行的次数有上限
    three = ModelTurn(stop="tool_use", tool_calls=[ToolCall(f"s{i}", "run_submit", {"spec": _spec(effect=float(i))})
                                                   for i in range(3)])
    out = run_turn(res, ScriptedModel([three, ModelTurn(text="只提交了一次。")]), "提交三次", max_submits=1)
    assert len(out["runs"]) == 1
    tools = [m for m in S.messages(env.store, out["session_id"]) if m["role"] == "tool"]
    assert [m["is_error"] for m in tools] == [False, True, True] and "上限" in tools[1]["content"]
    call_tool(res, "run_wait", {"run_id": out["runs"][0], "timeout_s": 60})

    # 模型一直调工具：到步数上限就停，并说明没有做完
    forever = ScriptedModel([_call("run_list")] * 10)
    out = run_turn(res, forever, "一直查", max_steps=3)
    assert out["stop"] == "max_steps" and out["steps"] == 3 and "没有做完" in out["text"]
    assert S.get(env.store, out["session_id"])["status"] == "idle"


def test_model_adapters_are_pluggable_and_agent_is_off_the_execution_path():
    with pytest.raises(ValueError, match="适配器"):
        get_model("nobody:some-model")
    from cyberstudio.agent.models import ADAPTERS, register_adapter
    register_adapter("unit-test", lambda name: ScriptedModel([ModelTurn(text=name)], name=f"unit-test:{name}"))
    try:
        assert get_model("unit-test:m1").name == "unit-test:m1"
    finally:
        ADAPTERS.pop("unit-test", None)
    from cyberstudio.ops import CORE_DEPS
    assert not [p for p in CORE_DEPS if p.startswith("agent")], "改代理运行时不应让正式算法的代码摘要变化"
    assert "ops/jobs.py" in CORE_DEPS
