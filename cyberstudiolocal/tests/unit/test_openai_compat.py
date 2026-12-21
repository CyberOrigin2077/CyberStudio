"""OpenAI 兼容适配器、模型配置、作业完成后恢复会话。模型服务用本机的假服务端代替，不访问外网。"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from cyberstudio.agent import session as S
from cyberstudio.agent.loop import follow, pending_runs, run_turn
from cyberstudio.agent.models import ModelError, ModelTurn, ScriptedModel, ToolCall, get_model, last_tool_result
from cyberstudio.agent.openai_compat import OpenAICompatModel
from cyberstudio.agent.tools import _no_local_paths, tool_specs

ROOT = Path(__file__).resolve().parents[2]
KEY = "sk-test-0123456789abcdef"


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        status, payload = self.server.script.pop(0)
        data = json.dumps(payload(body) if callable(payload) else payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture()
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.requests, srv.script = [], []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


def _reply(content="", calls=(), finish=None, reasoning=None):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = [{"id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}}
                             for i, (n, a) in enumerate(calls)]
    if reasoning:
        msg["reasoning_content"] = reasoning
    return 200, {"choices": [{"message": msg, "finish_reason": finish or ("tool_calls" if calls else "stop")}],
                 "usage": {"prompt_tokens": 100, "completion_tokens": 20, "completion_tokens_details": {"reasoning_tokens": 7}}}


def test_messages_and_tools_are_translated_both_ways(server):
    srv, url = server
    m = OpenAICompatModel("some-model", base_url=url, api_key=KEY)
    history = [{"role": "user", "content": "看看有什么能力"},
               {"role": "assistant", "text": "先查一下。", "tool_calls": [{"id": "c1", "name": "capability_search", "arguments": {"stage": "s2s"}}],
                "raw": {"reasoning_content": "（上一步的思考）"}},
               {"role": "tool", "tool_call_id": "c1", "name": "capability_search", "content": "[]", "is_error": False},
               {"role": "assistant", "text": "", "tool_calls": [], "raw": None}]
    srv.script.append(_reply("", [("run_list", {"limit": 3}), ("skill_list", {})], reasoning="想了一下"))
    turn = m.complete(system="规矩", messages=history, tools=tool_specs())
    assert turn.stop == "tool_use" and [(c.name, c.arguments) for c in turn.tool_calls] == [("run_list", {"limit": 3}), ("skill_list", {})]
    assert turn.raw == {"reasoning_content": "想了一下"}
    assert turn.usage == {"input_tokens": 100, "output_tokens": 20, "reasoning_tokens": 7, "cached_tokens": 0, "model_calls": 1}
    req = srv.requests[0]
    assert req["path"] == "/v1/chat/completions" and req["auth"] == f"Bearer {KEY}" and req["body"]["model"] == "some-model"
    sent = req["body"]["messages"]
    assert [x["role"] for x in sent] == ["system", "user", "assistant", "tool"], "空的助手回合不回传"
    assert sent[2]["tool_calls"][0] == {"id": "c1", "type": "function",
                                        "function": {"name": "capability_search", "arguments": '{"stage": "s2s"}'}}
    assert "reasoning_content" not in sent[2], "默认不回传思考内容"
    assert sent[3] == {"role": "tool", "tool_call_id": "c1", "content": "[]"}
    fn = req["body"]["tools"][0]
    assert fn["type"] == "function" and fn["function"]["name"] == tool_specs()[0]["name"] and "parameters" in fn["function"]

    srv.script.append(_reply("好了"))
    m2 = OpenAICompatModel("some-model", base_url=url, api_key=KEY, replay_reasoning=True)
    assert m2.complete(system="", messages=history, tools=[]).text == "好了"
    body = srv.requests[1]["body"]
    assert body["messages"][1]["reasoning_content"] == "（上一步的思考）" and "tools" not in body and body["messages"][0]["role"] == "user"
    assert KEY not in repr(m)


def test_retries_transient_errors_and_never_leaks_the_key(server, monkeypatch):
    srv, url = server
    monkeypatch.setattr("cyberstudio.agent.openai_compat.time.sleep", lambda s: None)
    m = OpenAICompatModel("some-model", base_url=url, api_key=KEY, max_retries=2)
    srv.script += [(429, {"error": "忙"}), (503, {"error": "忙"}), _reply("第三次成功")]
    assert m.complete(system="", messages=[{"role": "user", "content": "在吗"}], tools=[]).text == "第三次成功"
    assert len(srv.requests) == 3
    srv.script.append((401, {"error": {"message": f"invalid key {KEY}"}}))
    with pytest.raises(ModelError) as e:
        m.complete(system="", messages=[{"role": "user", "content": "在吗"}], tools=[])
    assert KEY not in str(e.value) and "<密钥>" in str(e.value) and "401" in str(e.value) and len(srv.requests) == 4, "被拒绝的请求不重试"
    srv.script += [(500, {"error": "坏了"})] * 3
    with pytest.raises(ModelError, match="重试 2 次"):
        m.complete(system="", messages=[{"role": "user", "content": "在吗"}], tools=[])
    with pytest.raises(ValueError):
        OpenAICompatModel("m", base_url="api.example.com/v1", api_key=KEY)


def test_unparseable_tool_arguments_become_a_correctable_error(server, env):
    srv, url = server
    m = OpenAICompatModel("some-model", base_url=url, api_key=KEY)
    srv.script += [_reply("", [("run_wait", '{"run_id": "x", ')]), _reply("参数写坏了，我改一下。")]
    out = run_turn(env.svc("researcher"), m, "等一个运行")
    msgs = S.messages(env.store, out["session_id"])
    assert msgs[1]["tool_calls"][0]["arguments"] == {"_unparsed": '{"run_id": "x", '}
    assert msgs[2]["is_error"] and "invalid_arguments" in msgs[2]["content"] and out["text"].startswith("参数写坏了")
    assert S.get(env.store, out["session_id"])["usage"]["model_calls"] == 2


def test_model_profiles_store_only_the_name_of_the_key_variable(env, server, monkeypatch):
    _, url = server
    res = env.svc("researcher")
    for bad in (KEY, "sk_live_abc", "has space", ""):
        if bad:
            with pytest.raises(ValueError, match="环境变量的名字"):
                res.set_model_profile("m1", provider="openai-compatible", model="some-model", base_url=url, api_key_env=bad)
    with pytest.raises(ValueError, match="适配器"):
        res.set_model_profile("m1", provider="没有这家", model="x", base_url=url)
    with pytest.raises(ValueError):
        res.set_model_profile("m1", provider="openai-compatible", model="x", base_url="example.com")
    p = res.set_model_profile("m1", provider="openai-compatible", model="some-model", base_url=url + "/", api_key_env="UNIT_TEST_MODEL_KEY")
    assert p["base_url"] == url and p["api_key_env"] == "UNIT_TEST_MODEL_KEY"
    monkeypatch.delenv("UNIT_TEST_MODEL_KEY", raising=False)
    assert res.model_profiles()[0]["key_present"] is False
    with pytest.raises(ValueError, match="UNIT_TEST_MODEL_KEY"):
        get_model("m1", env.store)
    monkeypatch.setenv("UNIT_TEST_MODEL_KEY", KEY)
    assert res.model_profiles()[0]["key_present"] is True
    m = get_model("m1", env.store)
    assert m.name == "m1" and m.model == "some-model" and m.secret_env == "UNIT_TEST_MODEL_KEY"
    env.store.conn.execute("PRAGMA wal_checkpoint(FULL)")
    blob = b"".join(f.read_bytes() for f in Path(env.store.home).glob("cyber.db*"))
    assert KEY.encode() not in blob, "密钥不进实验库"


def test_model_failure_ends_the_turn_cleanly(server, env, monkeypatch):
    srv, url = server
    monkeypatch.setattr("cyberstudio.agent.openai_compat.time.sleep", lambda s: None)
    m = OpenAICompatModel("some-model", base_url=url, api_key=KEY, max_retries=0)
    srv.script += [_reply("", [("skill_list", {})]), (500, {"error": "坏了"})]
    out = run_turn(env.svc("researcher"), m, "列出技能")
    assert out["stop"] == "error" and "模型服务调用失败" in out["text"] and KEY not in out["text"]
    sess = S.get(env.store, out["session_id"])
    assert sess["status"] == "idle" and sess["n_messages"] == 4
    srv.script.append(_reply("现在好了。"))            # 同一个会话可以接着来
    assert run_turn(env.svc("researcher"), m, "再试一次", session_id=out["session_id"])["text"] == "现在好了。"


def test_follow_resumes_the_session_when_submitted_runs_finish(env):
    """长作业：提交的那一轮先结束；作业跑完后平台带着通知恢复会话，代理根据真实结果接着做。"""
    plat, res = env.svc("platform"), env.svc("researcher")
    man = json.loads((ROOT / "fixtures/manifests/ext_slow_job.json").read_text())
    assert plat.register(man, base_dir=ROOT / "fixtures/manifests")["ok"]
    plat.set_runtime_env("jobenv", sys.executable)
    spec = {"schema_version": "RunSpec.v1", "title": "慢作业", "nodes": [{"id": "job", "op": "ext.test.slow-job",
                                                                       "config": {"steps": 15, "step_s": 0.1}}]}
    first = ScriptedModel([ModelTurn(stop="tool_use", tool_calls=[ToolCall("s1", "run_submit", {"spec": spec})]),
                           lambda m: ModelTurn(text=f"已提交 {last_tool_result(m, 'run_submit')['run_id']}，跑完再看结果。")])
    out = run_turn(res, first, "跑一个慢作业，跑完告诉我步数")
    rid = out["runs"][0]
    assert env.store.run(rid)["status"] != "succeeded", "提交的那一轮结束时作业还没跑完"
    assert pending_runs(env.store, out["session_id"]) == [rid]

    def check(messages):
        assert messages[-1]["role"] == "user" and messages[-1]["content"].startswith("【平台通知，不是用户输入】") and rid in messages[-1]["content"]
        return ModelTurn(stop="tool_use", tool_calls=[ToolCall("q1", "run_status", {"run_id": rid})])

    second = ScriptedModel([check, lambda m: ModelTurn(text=f"作业结束：{last_tool_result(m, 'run_status')['metrics']['cost.steps']} 步。")])
    seen = []
    done = follow(res, second, out["session_id"], poll_s=0.1, timeout_s=60, on_event=seen.append)
    assert done["rounds"] == 1 and not done["timed_out"] and done["text"] == "作业结束：15 步。" and done["pending"] == []
    assert seen[0] == {"type": "waiting", "runs": [rid]}
    assert S.get(env.store, out["session_id"])["meta"]["notified_runs"] == [rid]
    again = follow(res, ScriptedModel([]), out["session_id"], poll_s=0.1)
    assert again["rounds"] == 0, "没有新结束的运行就不打扰模型"
    with pytest.raises(KeyError):
        follow(res, ScriptedModel([]), "ags-没有")


def test_tool_results_do_not_carry_local_absolute_paths():
    from cyberstudio.config import SOURCE_ROOT as PROJECT_ROOT
    text = _no_local_paths(json.dumps({"dir": f"{PROJECT_ROOT}/var/sim2sim/runs/x", "home": f"{Path.home()}/data"}))
    assert str(PROJECT_ROOT) not in text and str(Path.home()) not in text and "<项目目录>/var/sim2sim/runs/x" in text
