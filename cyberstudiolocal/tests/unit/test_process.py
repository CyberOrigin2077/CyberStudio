"""科研过程：代理的调用、运行、对照、研究记忆按时间排到一起给人看（org/process.py）；视频与图片产物能直接播放。"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from cyberstudio.agent.mcp_server import Gateway
from cyberstudio.org import process
from cyberstudio.server import make_server
from tests.conftest import fixture_b

EVAL = Path(__file__).resolve().parents[2] / "fixtures/manifests/builtin_fake_eval.json"


@pytest.fixture()
def lib(env):
    import sys
    plat = env.svc("platform")
    assert plat.register(json.loads(EVAL.read_text()), base_dir=EVAL.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)
    return env


@pytest.fixture()
def get(lib):
    srv = make_server(home=lib.home, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, **headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", headers=headers), timeout=30) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()
    yield call
    srv.shutdown()
    srv.server_close()


def _turn(thread, parent=None, call="c1"):
    return {"callId": call, "x-codex-turn-metadata": {"session_id": "root", "thread_id": thread, "model": "m"}
            | ({"parent_thread_id": parent} if parent else {})}


def _research(env):
    """一段真实的过程：看能力 → 记假设 → 一次提交两种写法 → 等 → 对照 → 下结论。中间一步由子代理做。"""
    gw = Gateway(home=str(env.home), session="codex")
    gw.client = {"name": "codex-mcp-client", "version": "0.175.0"}
    do = lambda tool, args, who=_turn("root"): gw.call(tool, args, who)["result"]  # noqa: E731
    do("capability_describe", {"ref": "s2s/policy-evaluation"})
    h = do("memory_add", {"kind": "hypothesis", "title": "效果更大", "claim_metric": "control.score_mean", "claim_direction": "increase"})["item_id"]
    spec = {"title": "评测", "nodes": [{"id": "eval", "op": "builtin.test.fake-eval", "config": {}}]}
    runs = [r["run_id"] for r in do("run_submit", {"spec": spec, "variants": [{"eval.config.effect": 0.0}, {"eval.config.effect": 5.0}]})["runs"]]
    assert not do("run_wait", {"run_id": runs, "timeout_s": 40}, _turn("sub", "root"))["timed_out"]
    c = do("compare_runs", {"run_a": runs[0], "run_b": runs[1], "interventions": ["eval.config.effect"]})["comparison_id"]
    do("memory_update", {"item_id": h, "status": "supported", "comparison_id": c, "note": "差值为正"})
    return h, runs, c


def test_one_piece_of_research_reads_from_question_to_conclusion(lib):
    assert process.segments(lib.store) == []
    h, runs, c = _research(lib)
    (seg,) = process.segments(lib.store)
    assert seg["who"] == "researcher@codex" and seg["live"]
    assert {k: seg[k] for k in ("calls", "runs", "comparisons", "memory")} == {"calls": 6, "runs": 2, "comparisons": 1, "memory": 1}
    d = process.segment(lib.store, seg["id"])
    assert [(x["tool"], x["outcome"]) for x in d["calls"]] == [(t, "ok") for t in (
        "capability_describe", "memory_add", "run_submit", "run_wait", "compare_runs", "memory_update")]
    assert d["calls"][0]["ref"] == "s2s/policy-evaluation" and d["calls"][2]["runs"] == runs, "一次提交的两次运行都认得出来"
    assert [x["agent"] for x in d["calls"]] == ["root"] * 3 + ["sub"] + ["root"] * 2
    assert {(a["agent"], a["parent"], a["parent_status"], a["calls"]) for a in d["agents"]} == {("root", None, "absent", 5), ("sub", "root", "known", 1)}
    assert [r["run_id"] for r in d["runs"]] == runs and all(r["status"] == "succeeded" for r in d["runs"])
    node = d["runs"][0]["nodes"][0]
    assert (node["name"], node["status"], node["config"]) == ("策略评测", "succeeded", {"effect": 0.0})
    (got,) = d["comparisons"]
    row = next(m for m in got["metrics"] if m["metric"] == "control.score_mean")
    assert got["valid"] and got["diffs"] == [{"path": "eval.config.effect", "a": 0.0, "b": 5.0}] and row["ci95"][0] > 0 and row["n"] > 0
    (m,) = d["memory"]
    assert m["claim"]["direction"] == "increase" and [(x["op"], x["to"], x["comparison_id"], x["note"]) for x in m["history"]] == [
        ("create", None, None, None), ("status", "supported", c, "差值为正")]


def test_unknown_stays_unknown_and_time_splits_the_segments(lib):
    """没有代理的调用，只有命令行跑的：一样成段，代理一栏是空的。隔得久了是两段；别的会话接着做，是它自己的一段。"""
    me, spec = lib.svc("researcher", "cli"), {"nodes": [{"id": "eval", "op": "builtin.test.fake-eval"}]}
    first = me.run(spec)["run_id"]
    for col in ("created_at", "ended_at"):
        with lib.store.tx() as c:
            c.execute(f"UPDATE runs SET {col}=REPLACE({col}, substr({col},1,4), '2025') WHERE run_id=?", (first,))
    second = me.run(spec | {"seed": 1})["run_id"]
    gw = Gateway(home=str(lib.home), session="other")
    gw.call("asset_register", {"kind": "没有这种", "path": "/x", "name": "my-hand"})
    segs = process.segments(lib.store)
    assert [(s["who"], s["runs"], s["calls"]) for s in segs] == [("researcher@other", 0, 1), ("researcher@cli", 1, 0), ("researcher@cli", 1, 0)]
    new, old = (process.segment(lib.store, s["id"]) for s in segs[1:])
    assert [r["run_id"] for r in new["runs"]] == [second] and [r["run_id"] for r in old["runs"]] == [first]
    assert new["agents"] == [] and not old["live"]
    (call,) = process.segment(lib.store, segs[0]["id"])["calls"]
    assert (call["tool"], call["ref"], call["outcome"]) == ("asset_register", "my-hand", "error"), "登记的是哪一份，看得到"
    (a,) = process.segment(lib.store, segs[0]["id"])["agents"]
    assert (a["host"], a["agent"], a["parent_status"], a["calls"]) == (None, None, "unknown", 1), "宿主没有报，就是未知"
    with pytest.raises(KeyError):
        process.segment(lib.store, "researcher@cli~没有")


def test_the_host_may_tell_which_agent_made_a_call(lib, monkeypatch):
    """Claude Code 的调用元数据里没有代理；它的钩子另报了同一次调用，就补得上。"""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cc")
    gw = Gateway(home=str(lib.home), session="claude-code")
    gw.client = {"name": "claude-code", "version": "2.1"}
    for n in ("1", "2"):
        gw.call("run_list", {}, {"claudecode/toolUseId": f"toolu_{n}"})
    lib.svc("researcher", "hook").observe({"kind": "call.started", "host": "claude-code", "host_session": "cc", "call_id": "toolu_2",
                                           "agent_instance": "a-1", "agent_type": "Explore"})
    seg = next(s for s in process.segments(lib.store) if s["who"] == "researcher@claude-code")
    d = process.segment(lib.store, seg["id"])
    assert [c["agent"] for c in d["calls"]] == [None, "a-1"]
    assert {(a["agent"], a["type"], a["calls"]) for a in d["agents"]} == {(None, None, 1), ("a-1", "Explore", 1)}


# Claude Code 桌面应用 2.1.335 的钩子实际给出的字段（宿主实验的脱敏记录），标识换成短的
HOOKS = [
    {"hook_event_name": "SessionStart", "session_id": "cc"},
    {"hook_event_name": "PreToolUse", "session_id": "cc", "tool_name": "Agent", "tool_use_id": "toolu_spawn", "tool_input": {"prompt": "不该记下的话"}},
    {"hook_event_name": "SubagentStart", "session_id": "cc", "agent_id": "a-1", "agent_type": "general-purpose"},
    {"hook_event_name": "PostToolUse", "session_id": "cc", "tool_name": "Agent", "tool_use_id": "toolu_spawn",
     "tool_input": {"prompt": "不该记下的话"}, "tool_response": {"isAsync": True, "status": "async_launched", "agentId": "a-1"}},
    {"hook_event_name": "PostToolUse", "session_id": "cc", "agent_id": "a-1", "agent_type": "general-purpose",
     "tool_name": "mcp__cyberstudio__run_list", "tool_use_id": "toolu_2", "tool_input": {"limit": 3}, "tool_response": [{"text": "不该记下的话"}]},
    {"hook_event_name": "PostToolUse", "session_id": "cc", "tool_name": "mcp__cyberstudio__run_list", "tool_use_id": "toolu_1"},
    {"hook_event_name": "PostToolUse", "session_id": "cc", "tool_name": "Bash", "tool_use_id": "toolu_9", "tool_input": {"command": "不该记下的话"}},
    {"hook_event_name": "SubagentStop", "session_id": "cc", "agent_id": "a-1", "agent_type": ""}]          # 真实的记录里就有空的


def test_claude_code_hooks_tell_the_subagents_apart(lib, monkeypatch, capsys):
    """钩子由 cyber org observe - --from claude-code 收：认出是哪个子代理、谁生的它；提示词与工具的内容不进库；出了错也不妨碍宿主。"""
    import io

    from cyberstudio.cli import main
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cc")
    gw = Gateway(home=str(lib.home), session="claude-code")
    gw.client = {"name": "claude-code", "version": "2.1.335"}
    for call in ("toolu_1", "toolu_2"):
        gw.call("run_list", {}, {"claudecode/toolUseId": call})

    def hook(text):
        monkeypatch.setattr("sys.stdin", io.StringIO(text))
        return main(["--session", "claude-code", "org", "observe", "-", "--from", "claude-code"])
    for h in HOOKS + HOOKS[-3:]:
        assert hook(json.dumps(h, ensure_ascii=False)) in (0, None)
    assert "不该记下的话" not in json.dumps(lib.svc().observations(), ensure_ascii=False)
    seg = next(s for s in process.segments(lib.store) if s["who"] == "researcher@claude-code")
    d = process.segment(lib.store, seg["id"])
    assert [c["agent"] for c in d["calls"]] == ["cc", "a-1"], "主代理的标识就是会话"
    assert {(a["agent"], a["type"], a["parent"], a["parent_status"], a["calls"]) for a in d["agents"]} == {
        ("cc", None, None, "absent", 1), ("a-1", "general-purpose", "cc", "known", 1)}
    n = len(lib.svc().observations())
    for bad in ("不是 JSON", "{}", json.dumps({"hook_event_name": "SessionStart", "session_id": "x" * 999})):
        assert hook(bad) in (0, None) and "没有记下这条观测" in capsys.readouterr().err
    assert len(lib.svc().observations()) == n


def test_the_panel_serves_it(lib, get):
    h, runs, _ = _research(lib)
    code, _, body = get("/api/process")
    (seg,) = json.loads(body)["segments"]
    code, _, body = get("/api/process/" + urllib.parse.quote(seg["id"], safe=""))
    assert code == 200 and [m["item_id"] for m in json.loads(body)["memory"]] == [h]
    assert get("/api/process/nothing")[0] == 404
    assert get("/js/pages/process.js")[0] == 200 and get("/css/process.css")[0] == 200


def test_video_artifacts_can_be_played(lib, get):
    """视频与图片按它的类型给出，能拖动进度条；别的类型不给，封存的、损坏的也不给。"""
    put = lambda data, mt, **k: lib.store.put_artifact(kind="Playback", payload=data, run_id="", attempt=0, node="t", output_name="o",  # noqa: E731
                                                       evidence_kind="sim", provenance={}, media_type=mt, emit_event=False, **k)["artifact_id"]
    clip = put(b"0123456789", "video/mp4")
    code, hd, body = get(f"/api/artifacts/{clip}/file")
    assert (code, hd["Content-Type"], body) == (200, "video/mp4", b"0123456789") and hd["X-Content-Type-Options"] == "nosniff"
    code, hd, body = get(f"/api/artifacts/{clip}/file", Range="bytes=2-4")
    assert (code, hd["Content-Range"], body) == (206, "bytes 2-4/10", b"234")
    assert get(f"/api/artifacts/{put(b'<script>', 'text/html')}/file")[0] == 400
    assert get(f"/api/artifacts/{put(b'sealed!', 'video/mp4', visibility='auditor')}/file")[0] == 403
    broken = put(b"abcdef", "video/webm")
    f = lib.store.cas.path_for(lib.store.artifact(broken)["sha256"])
    f.chmod(0o644)
    f.write_bytes(b"abcdeX")
    assert get(f"/api/artifacts/{broken}/file")[0] == 410


def test_a_new_user_starts_from_the_start_page(lib, get):
    """空的实验库：首页是“开始”，说清楚还缺什么、怎么接代理；单指那套看板是空的，不摆出来。做过事之后，这里看得到。"""
    assert json.loads(get("/api/health")[2])["dashboard"] is False
    d = json.loads(get("/api/start")[2])
    assert all(p["ready"] or all(t["hint"] for t in p["todo"]) for p in d["providers"]), "没就绪的，说清楚该执行哪条命令"
    commands = {c["client"]: c["add_command"] for c in d["clients"]}
    assert commands["claude-code"].startswith("claude mcp add cyberstudio") and str(lib.home) in commands["codex"]
    assert d["seen"] == [] and d["segments"] == [] and [s["id"] for s in d["stages"]] == ["r2s", "s2s", "s2r", "shared"]
    _research(lib)
    d = json.loads(get("/api/start")[2])
    assert [(x["host"], x["calls"]) for x in d["seen"]] == [("codex", 6)] and len(d["segments"]) == 1
    cap = next(c for s in d["stages"] for c in s["capabilities"] if c["id"] == "s2s/policy-evaluation")
    assert cap["name"] == "策略评测" and cap["providers"][0]["ready"]
    assert json.loads(get("/api/health")[2])["dashboard"] is False, "外部算法的运行不算"
    assert lib.svc("platform").run(fixture_b(control_eval=False))["result"]["status"] == "succeeded"
    assert json.loads(get("/api/health")[2])["dashboard"] is True
