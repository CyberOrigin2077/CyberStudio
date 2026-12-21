"""外部代理的入口（MCP）：与自带代理共用同一套工具运行时，协议用官方 SDK。

前半部分不起服务，直接测连接背后的状态（Gateway）；后半部分起真正的服务子进程，用官方 SDK 的客户端走完整的协议。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import anyio
import pytest

from cyberstudio.agent import mcp_server as M
from cyberstudio.agent import tools as T
from cyberstudio.agent.loop import SYSTEM
from cyberstudio.agent.tools import GUIDE, TOOLS, tool_specs

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "fixtures/manifests/builtin_fake_eval.json"
SLOW = ROOT / "fixtures/manifests/ext_slow_job.json"


@pytest.fixture()
def ready(env):
    plat = env.svc("platform")
    assert plat.register(json.loads(EVAL.read_text()), base_dir=EVAL.parent)["ok"]
    assert plat.register(json.loads(SLOW.read_text()), base_dir=SLOW.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)
    plat.set_runtime_env("jobenv", sys.executable)
    return env


def _spec(**config):
    return {"schema_version": "RunSpec.v1", "title": "外部代理提交的评测",
            "nodes": [{"id": "eval", "op": "builtin.test.fake-eval", "config": config}]}


def _slow(**config):
    return {"schema_version": "RunSpec.v1", "title": "慢作业",
            "nodes": [{"id": "job", "op": "ext.test.slow-job", "config": config}]}


# ------------------------------------------------------------------ 连接背后的状态
def test_gateway_exposes_the_same_tools_as_the_native_agent(ready):
    gw = M.Gateway(home=str(ready.home), session="ext", max_wait_s=5)
    specs = gw.tool_specs()
    assert [s["name"] for s in specs] == [s["name"] for s in tool_specs()] == list(TOOLS), "两种入口是同一组工具"
    for s, native in zip(specs, tool_specs()):
        assert s["description"] == native["description"] and s["effect"] == TOOLS[s["name"]].effect
    wait = next(s for s in specs if s["name"] == "run_wait")["input_schema"]["properties"]["timeout_s"]
    assert wait["maximum"] == 5 and wait["default"] == 5, "等待的上限按这个连接收紧"
    native_wait = next(s for s in tool_specs() if s["name"] == "run_wait")["input_schema"]["properties"]["timeout_s"]
    assert native_wait["maximum"] == 300 and native_wait["default"] == 60, "收紧不能改到自带代理用的那一份"

    out = gw.call("capability_search", {"query": "evaluation"})
    assert out["ok"] and out["result"][0]["capability"] == "s2s/policy-evaluation"
    assert gw.call("没有这个工具", {})["error"]["type"] == "unknown_tool"
    assert gw.call("capability_search", {"stage": "不存在"})["error"]["type"] == "invalid_arguments"


def test_instructions_share_the_rules_and_lead_stands_alone():
    text = M.instructions(45)
    assert GUIDE in text and GUIDE in SYSTEM, "两种入口对模型讲的是同一套规则"
    assert text.startswith(M.LEAD) and len(M.LEAD) <= 512, "开头一段要能单独成立（有的客户端只看前 512 个字符）"
    for must in ("capability_search", "run_plan", "证据类型", "评测协议"):
        assert must in M.LEAD
    assert "45 秒" in text and "vault" in text


def test_gateway_is_always_a_researcher(ready, monkeypatch):
    monkeypatch.setenv("CYBER_ROLE", "platform")          # 环境里即使写了特权角色、vault 也读得到，外部代理仍然只是研究者
    gw = M.Gateway(home=str(ready.home), session="ext")
    svc = gw._svc()
    try:
        assert (svc.principal.role, svc.principal.session, svc.principal.name) == ("researcher", "ext", "researcher@ext")
    finally:
        svc.close()
    sub = gw.call("run_submit", {"spec": _spec(effect=1.0)})["result"]
    done = gw.call("run_wait", {"run_id": sub["run_id"], "timeout_s": 30})["result"]
    assert done["status"] == "succeeded"
    assert ready.store.run(sub["run_id"])["principal"] == "researcher@ext", "运行记在这个连接的会话名下"


def test_gateway_reports_an_uninitialized_store(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBER_VAULT", str(tmp_path / "vault"))
    out = M.Gateway(home=str(tmp_path / "empty")).call("capability_search", {})
    assert not out["ok"] and out["error"]["type"] == "not_initialized" and "cyber onboard" in out["error"]["message"]


def test_gateway_limits_remote_submits_and_clamps_waits(ready, tmp_path):
    plat = ready.svc("platform")
    plat.set_runtime_env("farenv", sys.executable, host="localhost", workdir=str(tmp_path / "host"))
    far = json.loads(SLOW.read_text()) | {"algorithm_id": "ext.test.far-job", "runtime": {"env": "farenv"},
                                          "entrypoint": f"cmd:python {ROOT / 'fixtures/adapters/slow_job_cli.py'}"}
    assert plat.register(far, base_dir=SLOW.parent)["ok"]

    def _slow(**config):
        return {"nodes": [{"id": "job", "op": "ext.test.far-job", "config": config}]}
    gw = M.Gateway(home=str(ready.home), session="ext", max_wait_s=1, max_submits=2)
    rej = gw.call("run_submit", {"spec": _slow(steps="不是数")})
    assert rej["ok"] and rej["result"]["submitted"] is False and gw.submits == 0, "被拒绝的提交不占名额"
    first = gw.call("run_submit", {"spec": _slow(steps=200, step_s=0.05), "idempotency_key": "k1"})["result"]
    again = gw.call("run_submit", {"spec": _slow(steps=200, step_s=0.05), "idempotency_key": "k1"})["result"]
    assert first["submitted"] and again["duplicate"] and gw.submits == 1, "幂等键重复的提交不占名额"
    waited = gw.call("run_wait", {"run_id": first["run_id"], "timeout_s": 300})
    assert waited["ok"] and waited["result"]["timed_out"] and waited["result"]["waited_s"] < 4, "请求等 300 秒，实际按上限 1 秒返回"
    assert gw.call("run_cancel", {"run_id": first["run_id"]})["ok"]
    assert not gw.call("run_submit", {"spec": _slow(steps=1), "variants": [{}, {}]})["ok"], "一次给几种写法，按几次算"
    assert gw.call("run_submit", {"spec": _slow(steps=1, step_s=0.01)})["result"]["submitted"] and gw.submits == 2
    over = gw.call("run_submit", {"spec": _slow(steps=1)})
    assert not over["ok"] and over["error"]["type"] == "limit"
    swapped = gw.call("run_submit", {"spec": _spec(), "variants": [{"eval.op": "ext.test.far-job"}]})
    assert swapped["error"]["type"] == "limit", "经 variants 换成要远程跑的实现，同样算"
    local = gw.call("run_submit", {"spec": _spec(effect=1.0), "variants": [{"eval.config.effect": x / 10} for x in range(15)]})["result"]
    assert local["submitted"] and len(local["runs"]) == 15 and gw.submits == 2, "本机上的不限次数"
    assert gw.call("run_list", {"limit": 3})["ok"], "到了提交上限，只读的工具照常可用"


CODEX = {"name": "codex-mcp-client", "version": "0.175.0"}


def _turn(thread, parent=None, call="exec-1"):
    return {"callId": call, "progressToken": 1, "x-codex-turn-metadata": {
        "session_id": "root", "thread_id": thread, "turn_id": "t1", "model": "some-model", "sandbox_mode": "read-only"}
        | ({"parent_thread_id": parent} if parent else {})}


def test_every_call_is_observed(ready, monkeypatch):
    """每次调用记一头一尾两条：什么时候、哪个工具、成没成、说的是哪次运行。谁发起的照宿主报的写，报了父级的子代理认得出来。"""
    gw, me = M.Gateway(home=str(ready.home), session="ext"), ready.svc()
    gw.client = CODEX
    run = gw.call("run_submit", {"spec": _spec(effect=1.0)}, _turn("root"))["result"]["run_id"]
    assert gw.call("run_wait", {"run_id": run, "timeout_s": 30}, _turn("sub-1", "root", "exec-2"))["ok"]
    assert not gw.call("run_status", {"run_id": "没有这次运行"}, _turn("sub-1", "root", "exec-3"))["ok"]
    rows = me.observations()
    assert [(o["kind"], o["tool"], o["outcome"], o["run_id"]) for o in rows] == [
        ("call.started", "run_submit", None, None), ("call.finished", "run_submit", "ok", run),
        ("call.started", "run_wait", None, run), ("call.finished", "run_wait", "ok", run),
        ("call.started", "run_status", None, "没有这次运行"), ("call.finished", "run_status", "error", "没有这次运行")]
    assert {(o["trust"], o["host"], o["writer"]) for o in rows} == {("platform", "codex", "researcher@ext")}
    for a, b in zip(rows[::2], rows[1::2]):
        assert a["payload"]["receipt_id"] == b["payload"]["receipt_id"] and a["call_id"] == b["call_id"]
        assert b["payload"]["duration_ms"] >= 0 and a["payload"]["started_at"] <= b["payload"]["ended_at"]
    assert {a["agent_instance"]: (a["parent_instance"], a["parent_instance_status"]) for a in me.org_agents()} == {
        "root": (None, "absent"), "sub-1": ("root", "known")}
    assert me.agent_chain("codex", "root", "sub-1")["complete"]
    assert rows[-1]["payload"]["error_type"] == "invalid"


def test_what_the_host_does_not_say_stays_unknown(ready, monkeypatch):
    gw, me = M.Gateway(home=str(ready.home), session="ext"), ready.svc()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cc-1")
    gw.call("capability_search", {})
    gw.client = {"name": "claude-code", "version": "2.1.335"}
    gw.call("skill_list", {}, {"claudecode/toolUseId": "toolu_1"})
    gw.client = CODEX
    gw.call("run_list", {}, {"x-codex-turn-metadata": "不是对象", "callId": ["怪"], "threadId": "x" * 300})
    plain, claude, odd = (next(o for o in me.observations() if o["tool"] == t) for t in ("capability_search", "skill_list", "run_list"))
    known = lambda o: {d: o[d] for d in ("host", "host_session", "agent_instance", "call_id") if o[d + "_status"] == "known"}  # noqa: E731
    assert known(plain) == {} and known(odd) == {"host": "codex"}
    assert known(claude) == {"host": "claude-code", "host_session": "cc-1", "call_id": "toolu_1"}, "会话编号只在确认是 Claude Code 时才取"


def test_observing_keeps_no_content_and_never_gets_in_the_way(ready, monkeypatch, capsys):
    gw, me = M.Gateway(home=str(ready.home), session="ext"), ready.svc()
    secret = "这是研究内容，不该进观测"
    assert gw.call("memory_add", {"kind": "note", "title": secret, "body": secret})["ok"]
    assert not gw.call("capability_describe", {"ref": secret})["ok"] and not gw.call(secret, {})["ok"]
    text = json.dumps(me.observations(), ensure_ascii=False)
    assert secret not in text and '"memory_id": "mem-' in text
    assert gw.call("capability_describe", {"ref": "s2s/policy-evaluation"})["ok"]
    assert me.observations()[-1]["payload"]["ref"] == "s2s/policy-evaluation"
    monkeypatch.setattr(M.calls.org, "record", lambda *a, **k: 1 / 0)
    before = len(me.observations())
    assert gw.call("run_list", {})["ok"] and len(me.observations()) == before
    assert "没有记进组织观测" in capsys.readouterr().err


def test_several_variants_in_one_call(ready, monkeypatch):
    """扫参数：一份规格给几种写法，一次提交、一次等完；有一种写法不对，就一个也不提交。列表放不下就按整条截。"""
    gw = M.Gateway(home=str(ready.home), session="ext")
    spec, some = _spec(effect=0.0), [{}, {"eval.config.effect": 1.0}, {"eval.config.effect": 5.0}]
    plan = gw.call("run_plan", {"spec": spec, "variants": some})["result"]
    assert plan["ok"] and [p["variant"] for p in plan["variants"]] == some
    sub = gw.call("run_submit", {"spec": spec, "variants": some})["result"]
    ids = [r["run_id"] for r in sub["runs"]]
    assert sub["submitted"] and len(set(ids)) == 3 and [r["variant"] for r in sub["runs"]] == some
    done = gw.call("run_wait", {"run_id": ids, "timeout_s": 45})["result"]
    assert not done["timed_out"] and [r["run_id"] for r in done["runs"]] == ids
    score = [r["metrics"]["control.score_mean"] for r in done["runs"]]
    assert score[0] < score[1] < score[2]
    assert [r["title"] for r in done["runs"]] == ["外部代理提交的评测", "外部代理提交的评测 · effect=1.0", "外部代理提交的评测 · effect=5.0"]
    many = gw.call("run_wait", {"run_id": ids * 7, "timeout_s": 5})["result"]
    assert len(many["runs"]) == 21 and "truncated" not in many, "一次等二十来个，结果装得下"
    rows = gw.call("run_list", {})["result"]
    assert [r["run_id"] for r in rows] == ids[::-1] and all("control.score_mean" in r["metrics"] for r in rows)
    monkeypatch.setattr(T, "MAX_RESULT_CHARS", len(json.dumps(rows[:2], ensure_ascii=False)) + 10)
    cut = gw.call("run_list", {})["result"]
    assert cut["truncated"] and cut["items"] == rows[:2], "给出来的每一条都完整"
    monkeypatch.undo()
    again = gw.call("run_submit", {"spec": spec | {"title": "同样的评测"}})["result"]["run_id"]
    out = gw.call("run_wait", {"run_id": again, "timeout_s": 45})["result"]["outputs"]
    assert out and not ready.store.artifacts(run_id=again), "结果取自缓存，这次运行没有新产物"
    assert {o["kind"] for o in out.values()} == {"EvaluationReport", "FakeRaw"}
    n = len(ready.store.runs())
    for wrong in ({"eval.config.effect": 99}, {"没有这个节点.config.x": 1}):
        out = gw.call("run_submit", {"spec": spec, "variants": [{}, wrong]})
        assert not (out["ok"] and out["result"]["submitted"]) and len(ready.store.runs()) == n
    assert not gw.call("run_wait", {"run_id": [ids[0], "没有这次运行"]})["ok"]


def test_a_hypothesis_can_be_concluded_over_mcp(ready):
    """登记假设、跑两次、做对照、下结论，全在 MCP 里做得完；别的会话登记的假设也能接着下结论，够不上门槛的照样拒绝。"""
    gw, other = (M.Gateway(home=str(ready.home), session=s) for s in ("one", "two"))
    h = gw.call("memory_add", {"kind": "hypothesis", "title": "效果更大", "claim_metric": "control.score_mean",
                               "claim_direction": "increase"})["result"]["item_id"]
    runs = []
    for effect in (0.0, 5.0):
        r = other.call("run_submit", {"spec": _spec(effect=effect)})["result"]["run_id"]
        assert other.call("run_wait", {"run_id": r, "timeout_s": 30})["result"]["status"] == "succeeded"
        runs.append(r)
    refused = other.call("memory_update", {"item_id": h, "status": "supported"})
    assert not refused["ok"] and "结论需经对照支持" in refused["error"]["message"]
    c = other.call("compare_runs", {"run_a": runs[0], "run_b": runs[1], "interventions": ["eval.config.effect"]})["result"]
    done = other.call("memory_update", {"item_id": h, "status": "supported", "comparison_id": c["comparison_id"], "note": "配对差值为正"})
    assert done["ok"] and done["result"]["status"] == "supported"
    row = next(x["paired"] for x in c["metrics"] if x.get("paired"))
    assert done["result"]["basis"] == {"n": row["n"], "strength": "interval"}, "凭多少样本，跟着结论一起记下"
    assert other.call("memory_search", {"kind": "hypothesis"})["result"][0]["basis"] == done["result"]["basis"]
    assert ready.store.memory_item(h)["history"][-1]["by"] == "researcher@two"


def test_local_paths_are_kept_by_default_and_can_be_redacted(ready):
    here = str(Path.home() / "some" / "log.txt")
    gw = M.Gateway(home=str(ready.home), session="ext")
    assert gw.call("memory_add", {"kind": "note", "title": "日志位置", "body": here})["ok"]
    assert gw.call("memory_search", {"query": "log.txt"})["result"][0]["body"] == here, "对方就在本机，给它能直接用的路径"
    red = M.Gateway(home=str(ready.home), session="ext", redact_paths=True)
    body = red.call("memory_search", {"query": "log.txt"})["result"][0]["body"]
    assert str(Path.home()) not in body and body.endswith("some/log.txt")


def test_a_research_project_carries_over_between_clients(ready):
    """一家客户端建的研究项目，另一家客户端接着做：看、改、挂新的运行。"""
    a = M.Gateway(home=str(ready.home), session="claude-code")
    b = M.Gateway(home=str(ready.home), session="codex")

    def call(gw, tool, **args):
        out = gw.call(tool, args)
        assert out["ok"], out
        return out["result"]

    def submit(gw, **config):
        rid = call(gw, "run_submit", spec=_spec(**config), project_id=pid)["run_id"]
        assert call(gw, "run_wait", run_id=rid, timeout_s=45)["status"] == "succeeded"
        return rid
    assert call(a, "project_describe") == {"total": 0, "projects": []}, "项目是可选的"
    pid = call(a, "project_update", action="create", title="改动有没有用", goal="看 effect 能不能提高分数")["project_id"]
    base = submit(a)
    hyp = call(a, "memory_add", kind="hypothesis", title="有用", claim_metric="control.score_mean", claim_direction="increase",
               project_id=pid)["item_id"]
    call(a, "memory_add", kind="note", title="和项目无关的")

    assert [p["project_id"] for p in call(b, "project_describe")["projects"]] == [pid]
    seen = call(b, "project_describe", project_id=pid)
    assert seen["goal"] == "看 effect 能不能提高分数" and [m["item_id"] for m in seen["memory"]["items"]] == [hyp]
    assert [(r["run_id"], r["status"], r["by"]) for r in seen["runs"]["items"]] == [(base, "succeeded", "researcher@claude-code")]
    done = call(b, "project_update", action="revise", project_id=pid, base_revision=seen["revision"], reason="接着做", notes="再评一次")
    assert done == {"project_id": pid, "title": "改动有没有用", "revision": 2}
    better = submit(b, effect=3.0, spread=0.5)
    cmp = call(b, "compare_runs", run_a=base, run_b=better, interventions=["eval.config.effect", "eval.config.spread"], project_id=pid)
    loose = call(b, "run_submit", spec=_spec(effect=1.0))["run_id"]
    call(b, "run_wait", run_id=loose, timeout_s=45)

    late = a.call("project_update", {"action": "revise", "project_id": pid, "base_revision": 1, "reason": "我也改", "notes": "x"})
    assert late["error"]["type"] == "invalid" and "最新的是第 2 版" in late["error"]["message"], "两边同时改，不互相覆盖"
    now = call(a, "project_describe", project_id=pid)
    assert now["notes"] == "再评一次" and [x["comparison_id"] for x in now["comparisons"]["items"]] == [cmp["comparison_id"]]
    assert call(a, "project_describe", project_id=pid, revision=1)["notes"] == ""
    assert {r["run_id"] for r in call(a, "run_list", project_id=pid)} == {base, better}
    assert loose in {r["run_id"] for r in call(a, "run_list")}
    assert [m["item_id"] for m in call(a, "memory_search", project_id=pid)] == [hyp]
    assert call(a, "project_update", action="link", project_id=pid, ref_kind="run", ref_id=loose)["changed"]
    assert not call(a, "project_update", action="unlink", project_id=pid, ref_kind="run", ref_id=loose, reason="挂错了")["linked"]
    assert {r["run_id"] for r in call(b, "run_list", project_id=pid)} == {base, better}

    before, n = len(ready.store.runs()), a.submits
    gone = a.call("run_submit", {"spec": _spec(), "project_id": "proj-没有"})
    assert gone["error"]["type"] == "invalid" and len(ready.store.runs()) == before and a.submits == n, "没有这个项目，就不提交"


def test_client_configs_are_text_only_and_use_documented_shapes(tmp_path):
    cc = M.client_config("claude-code", command="/opt/x/cyber")
    assert cc["add_command"] == "claude mcp add cyberstudio -- /opt/x/cyber --session claude-code mcp serve"
    assert json.loads(cc["snippet"]) == {"mcpServers": {"cyberstudio": {
        "command": "/opt/x/cyber", "args": ["--session", "claude-code", "mcp", "serve"]}}}
    cx = M.client_config("codex", command="/opt/x/cyber", home="/data/var", env={"CYBER_ROOT": "/data"})
    assert cx["add_command"] == ("codex mcp add cyberstudio --env CYBER_ROOT=/data -- "
                                 "/opt/x/cyber --session codex --home /data/var mcp serve")
    import tomllib
    parsed = tomllib.loads(cx["snippet"])["mcp_servers"]["cyberstudio"]
    assert parsed == {"command": "/opt/x/cyber", "args": ["--session", "codex", "--home", "/data/var", "mcp", "serve"],
                      "env": {"CYBER_ROOT": "/data"}}
    ag = M.client_config("antigravity", command="/opt/x/cyber", session="lab")
    assert ag["add_command"] is None and "mcp_config.json" in ag["file"]
    assert json.loads(ag["snippet"])["mcpServers"]["cyberstudio"]["args"] == ["--session", "lab", "mcp", "serve"]
    assert Path(M.client_config("generic")["launch"][0]).is_absolute(), "默认写绝对路径：客户端启动子进程时 PATH 往往不全"
    with pytest.raises(ValueError):
        M.client_config("没有这个客户端")


# ------------------------------------------------------------------ 完整的协议：官方 SDK 的客户端 ↔ 真正的服务子进程
def _params(env, *extra, session="proto", skills: Path | None = None):
    from mcp import StdioServerParameters
    child = dict(os.environ) | {"CYBER_HOME": str(env.home), "CYBER_VAULT": str(env.vault)}
    if skills is not None:
        child["CYBER_SKILLS_PATH"] = str(skills)
    return StdioServerParameters(command=sys.executable, env=child, args=[
        "-m", "cyberstudio.cli", "--home", str(env.home), "--session", session, "mcp", "serve", *extra])


def _body(result):
    assert len(result.content) == 1 and result.content[0].type == "text"
    return json.loads(result.content[0].text)


def test_protocol_end_to_end_with_the_official_client(ready, tmp_path):
    from mcp import Client

    d = tmp_path / "skills" / "demo-skill"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: demo-skill\ndescription: 演示用的做法说明\n---\n\n# 怎么做\n先发现能力，再预演。\n")

    async def go():
        async with Client(_params(ready, "--max-wait", "20", skills=tmp_path / "skills")) as c:
            assert c.server_info.name == "cyberstudio" and c.server_info.version
            assert c.instructions.startswith(M.LEAD) and "20 秒" in c.instructions

            tools = {t.name: t for t in (await c.list_tools()).tools}
            assert list(tools) == list(TOOLS)
            assert tools["capability_search"].annotations.read_only_hint is True
            assert tools["run_submit"].annotations.read_only_hint is False
            assert tools["project_describe"].annotations.read_only_hint is True
            assert tools["project_update"].annotations.read_only_hint is False
            assert "可选" in tools["project_describe"].description and "可选" in tools["project_update"].description
            assert tools["run_wait"].input_schema["properties"]["timeout_s"]["maximum"] == 20
            assert tools["run_plan"].input_schema["required"] == ["spec"]

            found = await c.call_tool("capability_search", {"query": "evaluation"})
            assert not found.is_error and _body(found)[0]["capability"] == "s2s/policy-evaluation"
            desc = _body(await c.call_tool("capability_describe", {"ref": "s2s/policy-evaluation"}))
            assert desc["providers"][0]["node_template"]["op"].startswith("builtin.test.fake-eval@")

            # 出错不是协议层的异常，而是带原因的结果：模型读了可以自己改
            missing = await c.call_tool("run_status", {"run_id": "没有这次运行"})
            assert missing.is_error and _body(missing)["type"] == "invalid"
            bad = await c.call_tool("capability_search", {"stage": "不存在"})
            assert bad.is_error and _body(bad)["type"] == "invalid_arguments"

            # 真正的一次运行：预演 → 提交（后台）→ 等结束 → 看产物
            plan = _body(await c.call_tool("run_plan", {"spec": _spec(effect=1.0)}))
            assert plan["ok"] and plan["order"] == ["eval"]
            sub = _body(await c.call_tool("run_submit", {"spec": _spec(effect=1.0)}))
            assert sub["submitted"]
            done = _body(await c.call_tool("run_wait", {"run_id": sub["run_id"], "timeout_s": 20}))
            assert done["status"] == "succeeded" and done["evidence_kind"] == "sim"
            assert done["metrics"]["control.score_mean"] == pytest.approx(12.75)
            art = _body(await c.call_tool("artifact_describe", {"artifact_id": done["outputs"]["eval.evaluation"]["artifact_id"]}))
            assert art["kind"] == "EvaluationReport" and art["integrity_ok"]

            # 研究项目：建一个，提交时带上它，按项目列得出来
            pid = _body(await c.call_tool("project_update", {"action": "create", "title": "走一遍", "goal": "看协议通不通"}))["project_id"]
            mine = _body(await c.call_tool("run_submit", {"spec": _spec(effect=2.0), "project_id": pid}))["run_id"]
            assert [r["run_id"] for r in _body(await c.call_tool("run_list", {"project_id": pid}))] == [mine]
            assert _body(await c.call_tool("project_describe", {"project_id": pid}))["runs"]["total"] == 1
            stale = await c.call_tool("project_update", {"action": "revise", "project_id": pid, "base_revision": 5, "reason": "x", "goal": "y"})
            assert stale.is_error and "最新的是第 1 版" in _body(stale)["message"]
            await c.call_tool("run_wait", {"run_id": mine, "timeout_s": 20})

            # 技能：既是提示（用户点选），也是资源（全文）
            prompts = (await c.list_prompts()).prompts
            assert [(p.name, p.description) for p in prompts] == [("demo-skill", "演示用的做法说明")]
            got = await c.get_prompt("demo-skill", {"task": "评测一次"})
            assert "评测一次" in got.messages[0].content.text and "先发现能力" in got.messages[0].content.text
            uris = [str(r.uri) for r in (await c.list_resources()).resources]
            assert uris == [M.CATALOG_URI, M.SKILL_URI + "demo-skill"]
            skill = await c.read_resource(M.SKILL_URI + "demo-skill")
            assert "先发现能力" in skill.contents[0].text
            catalog = await c.read_resource(M.CATALOG_URI)
            assert "s2s" in catalog.contents[0].text.lower()
            return sub["run_id"]

    run_id = anyio.run(go)
    seen = ready.svc().observations()
    assert len(seen) >= 20 and {o["host"] for o in seen} == {"mcp"}, "客户端握手时报的名字（官方 SDK 的客户端叫 mcp）"
    assert ready.store.run(run_id)["principal"] == "researcher@proto"


def test_config_command_carries_data_dir_overrides(ready, capsys):
    from cyberstudio.cli import main
    main(["--json", "mcp", "config", "--client", "codex", "--command", "/opt/x/cyber"])
    row = json.loads(capsys.readouterr().out)[0]
    assert row["env"] == {"CYBER_HOME": str(ready.home), "CYBER_VAULT": str(ready.vault)}, "客户端启动服务时不带这个终端的环境变量"
    assert f"--env CYBER_HOME={ready.home}" in row["add_command"]
    main(["mcp", "config"])
    text = capsys.readouterr().out
    assert all(name in text for name in ("Claude Code", "Codex", "Antigravity")) and "不改任何文件" in text


def test_serve_refuses_privileged_roles(ready, capsys):
    from cyberstudio.cli import main
    with pytest.raises(SystemExit) as e:
        main(["--home", str(ready.home), "--as", "platform", "mcp", "serve"])
    assert e.value.code == 2 and "研究者身份" in capsys.readouterr().err
