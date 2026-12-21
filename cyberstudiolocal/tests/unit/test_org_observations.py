"""组织观测（M1-8）：有值、没有、未知分得开；核对严格，正文进不来；父级链停在哪里如实说；观测不影响任何权限。"""
from __future__ import annotations

import inspect
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from cyberstudio import cli
from cyberstudio.agent.mcp_server import Gateway
from cyberstudio.agent.tools import TOOLS
from cyberstudio.config import Principal, resolve_principal
from cyberstudio.ops import CORE_DEPS
from cyberstudio.org import observations as org
from cyberstudio.security import PERMISSIONS, PermissionDenied, allowed
from cyberstudio.service import Cyber
from cyberstudio.store import Store, migrations
from tests.unit import org_writers as W

SRC = Path(__file__).resolve().parents[2] / "src"
SECRET = "hunter2 是密码"


@pytest.fixture()
def lib(tmp_path):
    s = Store(tmp_path / "var")
    yield s
    s.close()


def svc(store, role="researcher", session="s1"):
    return Cyber(store=store, principal=Principal(role, session, authenticated=True))


def put(store, *obs, **one):
    return svc(store).observe(list(obs) or one)


def count(store):
    return store.q1("SELECT COUNT(*) n FROM org_observations")["n"]


def statuses(o):
    return {d: o[f"{d}_status"] for d in org.DIMENSIONS}


# ---------------------------------------------------------------------- 表
def test_the_migration_only_adds_a_table(tmp_path, monkeypatch):
    """只新增一张表，别的不动；只认到前一版的程序照样打得开。"""
    step = next(m for m in migrations.MIGRATIONS if m.name == "org_observations")
    before = [m for m in migrations.MIGRATIONS if m.number < step.number]

    def shape(s):
        return {r["name"]: r["sql"] for r in s.q("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    monkeypatch.setattr(migrations, "MIGRATIONS", before)
    s = Store(tmp_path)
    old = shape(s)
    s.close()
    monkeypatch.setattr(migrations, "MIGRATIONS", before + [step])
    with pytest.raises(migrations.StoreMigrationRequired):
        Store(tmp_path)
    s = Store(tmp_path, migrate=True)
    new = shape(s)
    assert s.migrated == [step.number] and {k: new[k] for k in old} == old
    assert {k for k in new if not k.startswith("org_observations_")} - set(old) == {"org_observations"}
    s.close()
    monkeypatch.setattr(migrations, "MIGRATIONS", before)
    Store(tmp_path).close()


@pytest.mark.parametrize("value, status", [(None, "known"), ("codex", "absent"), ("codex", "unknown"), (None, "大概"), ("codex", None)])
def test_the_table_refuses_a_value_that_does_not_match_its_status(lib, value, status):
    row = {"recorded_at": "t", "writer": "w", "trust": "observed", "kind": "call.started", "payload_json": "{}",
           **{f"{d}_status": "unknown" for d in org.DIMENSIONS}}

    def insert(**over):
        r = row | over
        lib.conn.execute(f"INSERT INTO org_observations({','.join(r)}) VALUES({','.join('?' * len(r))})", list(r.values()))
    insert()
    for d in org.DIMENSIONS:
        with pytest.raises(sqlite3.IntegrityError):
            insert(**{d: value, f"{d}_status": status})
    with pytest.raises(sqlite3.IntegrityError):
        insert(trust="我说了算")
    assert count(lib) == 1


def test_observations_are_only_ever_added():
    text = "\n".join(p.read_text() for p in SRC.rglob("*.py"))
    assert "INSERT INTO org_observations" in text
    assert not re.search(r"(UPDATE|DELETE FROM|REPLACE INTO)\s+org_observations", text, re.I)


# ---------------------------------------------------------------------- 有值、没有、未知
def test_what_nobody_said_is_unknown(lib):
    """不推测，也不拿平台自己的会话名、身份去顶替宿主的会话与代理。"""
    svc(lib, session="codex").observe({"kind": "call.started", "tool": "run_list"})
    o, = svc(lib).observations()
    assert set(statuses(o).values()) == {"unknown"} and [o[d] for d in org.DIMENSIONS] == [None] * 6
    assert (o["writer"], o["trust"], o["tool"], o["run_id"], o["observed_at"]) == ("researcher@codex", "observed", "run_list", None, None)


def test_one_dimension_does_not_stand_in_for_another(lib):
    """每个维度各自单独给：给了一个，别的仍是未知。"""
    for d in org.DIMENSIONS:
        put(lib, kind="call.started", **{d: "x"})
        assert statuses(svc(lib).observations()[-1]) == {k: "known" if k == d else "unknown" for k in org.DIMENSIONS}


def test_absent_is_not_unknown(lib):
    put(lib, kind="agent.started", host="codex", agent_type="worker", agent_type_status="known", parent_instance_status="absent",
        call_id_status="unknown", host_session=None, agent_instance_status=None)
    o, = svc(lib).observations()
    assert statuses(o) == {"host": "known", "agent_type": "known", "parent_instance": "absent", "call_id": "unknown",
                           "host_session": "unknown", "agent_instance": "unknown"}
    assert [org.label(o, d) for d in ("agent_type", "parent_instance", "call_id")] == ["worker", "（没有）", "（未知）"]


@pytest.mark.parametrize("bad, why", [
    ({"host_status": "known"}, "host 标了 known 却没有值"), ({"host": None, "host_status": "known"}, "host 标了 known 却没有值"),
    ({"call_id": "x", "call_id_status": "absent"}, "call_id 标了 absent"),
    ({"call_id": "x", "call_id_status": "unknown"}, "call_id 标了 unknown"),
    ({"host_status": "maybe"}, "host_status 只能是"), ({"host_status": ["known"]}, "host_status 只能是"),
    ({"host": ""}, "host 要是一行文字"), ({"host": " codex"}, "host 要是一行文字"), ({"host": "a\nb"}, "host 要是一行文字"),
    ({"host": "\x1b[31mred"}, "host 要是一行文字"), ({"host": 3}, "host 要是一行文字"), ({"host": True}, "host 要是一行文字"),
    ({"host": ["codex"]}, "host 要是一行文字"), ({"host": "x" * 201}, "host 太长"),
    ({"host": "unknown"}, "host 的值是个状态词"), ({"host": "Absent"}, "host 的值是个状态词"), ({"host": "（未知）"}, "host 的值是个状态词"),
    ({"kind": None}, "缺 kind"), ({"kind": "run.finished"}, "kind 只能是"), ({"kind": {}}, "kind 只能是"),
    ({"outcome": "ok"}, "outcome 只有"), ({"kind": "call.finished", "outcome": "fine"}, "outcome 只能是"),
    ({"observed_at": "昨天"}, "observed_at 要是带时区"), ({"observed_at": "2026-12-10T01:02:03"}, "observed_at 要是带时区"),
    ({"observed_at": 1796825118}, "observed_at 要是带时区"), ({"observed_at": "0001-01-01T00:00:00+23:00"}, "observed_at 要是带时区"),
    ({"tool": "x" * 201}, "tool 太长"), ({"dedupe_key": 1}, "dedupe_key 要是一行文字"), ({"run_id": ""}, "run_id 要是一行文字"),
    ({"session": "s"}, "session 不是允许的字段"), ({"role": "platform"}, "role 不是允许的字段")])
def test_bad_fields_are_refused(lib, bad, why):
    with pytest.raises(org.ObservationError, match=f"第 1 条：{why}"):
        svc(lib).observe({"kind": "call.started"} | bad)
    assert count(lib) == 0


def test_the_longest_text_still_fits(lib):
    put(lib, kind="call.started", host="x" * 200, tool="x" * 200, payload={"model": "x" * 200, "input_sha256": "0" * 64})
    assert count(lib) == 1


def test_only_an_ending_has_an_outcome(lib):
    put(lib, *({"kind": k} for k in org.KINDS))
    assert {o["kind"]: o["outcome"] for o in svc(lib).observations()} == {k: "unknown" if k in org.ENDINGS else None for k in org.KINDS}
    assert set(org.ENDINGS) == {"session.ended", "agent.stopped", "call.finished"}


def test_times_are_kept_in_utc(lib):
    put(lib, kind="call.started", observed_at="2026-12-09T22:05:17.830+08:00", payload={"started_at": "2026-12-09T14:05:17Z"})
    o, = svc(lib).observations()
    assert (o["observed_at"], o["payload"]) == ("2026-12-09T14:05:17.830Z", {"started_at": "2026-12-09T14:05:17.000Z"})
    assert o["recorded_at"].endswith("Z") and o["recorded_at"] != o["observed_at"], "什么时候写进来的，由平台记"


# ---------------------------------------------------------------------- 谁写的；与授权无关
@pytest.mark.parametrize("role", ["researcher", "platform", "owner"])
def test_whoever_writes_from_outside_is_only_observed(lib, role):
    svc(lib, role).observe({"kind": "call.started", "host": "platform"})
    o, = svc(lib).observations()
    assert (o["trust"], o["writer"]) == ("observed", f"{role}@s1")
    for field in ("trust", "writer", "obs_id", "recorded_at"):
        for value in ("platform", "observed"):
            with pytest.raises(org.ObservationError, match=f"{field} 由平台记"):
                svc(lib, role).observe({"kind": "call.started", field: value})
    assert count(lib) == 1


def test_only_the_platforms_own_process_can_say_platform(lib):
    """网关（M3）在进程里直接写，才记成 platform；身份照样是平台认得的那个。"""
    org.record(lib, Principal("researcher", "codex", authenticated=True), {"kind": "call.started"}, trust="platform")
    o, = svc(lib).observations()
    assert (o["trust"], o["writer"]) == ("platform", "researcher@codex")


@pytest.mark.parametrize("role", ["viewer", "auditor"])
def test_others_may_not_write(lib, role):
    with pytest.raises(PermissionDenied):
        svc(lib, role).observe({"kind": "call.started"})
    assert count(lib) == 0 and lib.access_log(limit=1, denied_only=True)[0]["action"] == "org.observe"
    assert svc(lib, role).observations() == [] and svc(lib, role).org_agents() == [], "看可以"


def test_observations_never_change_what_anyone_may_do(env):
    """观测里写着自己是平台、审计员、别的会话、只读的看客：能做的一样不多，也一样不少。"""
    me = env.svc("researcher", "s1")
    sealed = env.store.put_artifact(kind="Note", payload={"x": 1}, run_id="", attempt=0, node="t", output_name="o",
                                    visibility="auditor", evidence_kind="sim", provenance={}, emit_event=False)["artifact_id"]
    doors = [lambda c: c.grant("target:hidden/fixture-h1/research:hidden_probes", 1), lambda c: c.freeze_task("T0"),
             lambda c: c.init(), lambda c: c.set_runtime_env("e", "/bin/sh"), lambda c: c.invalidate(sealed, "x"),
             lambda c: c.artifact(sealed)]

    def powers():
        return {(w.name, a): allowed(w, a) for w in (me.principal, env.svc("viewer").principal) for a in PERMISSIONS}
    before = powers()
    for name in ("platform", "auditor", "owner:mimic", "viewer", "s2", "researcher@s2"):
        me.observe([dict.fromkeys([*org.DIMENSIONS, "host_client", "tool", "run_id"], name) | {"kind": k} for k in org.KINDS])
    again = Cyber(store=env.store, principal=resolve_principal(None, "s1", store=env.store))
    assert powers() == before and again.whoami() == me.whoami() == {"role": "researcher", "session": "s1", "team": "",
                                                                    "authenticated": True, "name": "researcher@s1"}
    for c in (me, again):
        for door in doors:
            with pytest.raises(PermissionDenied):
                door(c)
        assert c.memory_add("note", "自己的照常")["status"] == "observed"


def test_nothing_that_decides_permissions_reads_observations():
    """碰得到观测的只有这几处：MCP 网关（agent/mcp_server.py 经 org/calls.py）只写不读，面板（server.py、onboard.py 经 org/process.py）只拿来显示。
    再加一处，先想清楚它拿观测做什么：只能记录与显示，不能用来判断权限。"""
    touch = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
             if re.search(r"org_observations|(from|import) [.\w]*\borg\b", p.read_text())}
    assert touch == {"cyberstudio/org/observations.py", "cyberstudio/store/migrations.py", "cyberstudio/service.py", "cyberstudio/cli.py",
                     "cyberstudio/agent/mcp_server.py", "cyberstudio/server.py", "cyberstudio/onboard.py", "cyberstudio/org/process.py"}
    assert re.findall(r"\borg\.(record|query|agents|chain)\(", (SRC / "cyberstudio/org/calls.py").read_text()) == ["record"]
    assert sorted(re.findall(r"\borg\.(\w+)\(", inspect.getsource(Cyber))) == ["agents", "chain", "query", "record"], "服务层里也只有这四处"


def test_models_cannot_see_it():
    """不开 MCP 工具：模型看得见就能伪造观测。"""
    calls = r"\.(observe|observations|org_agents|agent_chain)\b|org_observations"
    assert not [t.name for t in TOOLS.values() if re.search(r"(^|_)org(_|$)|observ", t.name) or re.search(calls, inspect.getsource(t.fn))]
    assert not [s["name"] for s in Gateway().tool_specs() if {*org.DIMENSIONS} & {*s["input_schema"].get("properties", {})}]


def test_it_is_off_the_execution_path():
    assert not [p for p in CORE_DEPS if p.startswith("org/")], "改观测不应让正式算法的代码摘要变化"


# ---------------------------------------------------------------------- 内容
GOOD = {"turn_id": "019-turn", "model": "gpt-6.2-astra", "input_sha256": "0f" * 32, "output_bytes": 0, "duration_ms": 37,
        "ended_at": "2026-12-09T14:05:17.000Z"}


def test_payload_keeps_what_is_allowed(lib):
    put(lib, {"kind": "call.finished", "payload": GOOD}, {"kind": "call.started", "payload": {}}, {"kind": "call.started"})
    assert [o["payload"] for o in svc(lib).observations()] == [GOOD, {}, {}]
    assert not {"prompt", "input", "output", "arguments", "message", "text", "summary", "content", "error", "cwd"} & set(org.PAYLOAD)


@pytest.mark.parametrize("key", ["prompt", "tool_input", "tool_response", "arguments", "message", "content", "summary", "error",
                                 "last_assistant_message", "transcript_path", "cwd", "env", "Model", "model "])
def test_other_payload_is_refused_not_dropped(lib, key):
    with pytest.raises(org.ObservationError, match="不是允许的字段"):
        put(lib, kind="call.started", payload=GOOD | {key: "x"})
    with pytest.raises(org.ObservationError, match="不是允许的字段"):
        put(lib, kind="call.started", **{key: None})
    assert count(lib) == 0


@pytest.mark.parametrize("bad", [{"model": {"name": "x"}}, {"model": ["x"]}, {"model": 1}, {"model": ""}, {"model": "x" * 201},
                                 {"model": "两\n行"}, {"depth": True}, {"depth": -1}, {"depth": 1.5}, {"depth": "1"}, {"depth": 2 ** 53},
                                 {"duration_ms": float("nan")}, {"input_sha256": "不是摘要"}, {"input_sha256": "0f" * 33},
                                 {"input_sha256": "abc"}, {"started_at": "刚才"}, {"started_at": "2026-12-10T01:02:03"}, "正文", ["正文"]])
def test_payload_values_are_short_and_plain(lib, bad):
    where = f"payload.{next(iter(bad))} " if isinstance(bad, dict) else "payload 要是一个 JSON 对象"
    with pytest.raises(org.ObservationError, match=where):
        put(lib, kind="call.started", payload=bad)
    assert count(lib) == 0


@pytest.mark.parametrize("bad", [
    {"prompt": SECRET}, {SECRET: 1}, {"payload": {"prompt": SECRET}}, {"payload": {SECRET: 1}}, {"payload": SECRET},
    {"payload": [SECRET]}, {"payload": {"model": SECRET + "\n"}}, {"payload": {"model": SECRET * 50}}, {"payload": {"depth": SECRET}},
    {"payload": {"input_sha256": SECRET}}, {"payload": {"started_at": SECRET}}, {"kind": SECRET}, {"outcome": SECRET},
    {"observed_at": SECRET}, {"host": SECRET + "\n"}, {"host": [SECRET]}, {"host_status": SECRET}, {"tool": SECRET * 50},
    {"trust": SECRET}, {"dedupe_key": {"k": SECRET}}])
def test_errors_do_not_repeat_what_was_refused(lib, bad):
    with pytest.raises(org.ObservationError) as e:
        svc(lib).observe({"kind": "call.finished"} | bad)
    assert "hunter2" not in str(e.value) and str(e.value).count("第 1 条") == 1
    assert count(lib) == 0


# ---------------------------------------------------------------------- 一批
def test_one_bad_observation_stops_the_whole_batch(lib):
    with pytest.raises(org.ObservationError) as e:
        svc(lib).observe([{"kind": "call.started"}, {"kind": "call.started", "payload": {"prompt": "x"}}, "不是对象",
                          {"kind": "call.finished"}, {"host": "codex"}])
    assert "5 条观测里有 3 条不合格，一条也没有写入" in str(e.value)
    for said in ("第 2 条：payload.prompt 不是允许的字段", "第 3 条：要是一个 JSON 对象", "第 5 条：缺 kind"):
        assert said in str(e.value)
    assert count(lib) == 0


def test_a_failure_while_writing_leaves_nothing_behind(lib, monkeypatch):
    monkeypatch.setattr(org, "_row", lambda doc, real=org._row: real(doc) | ({"trust_me": 1} if doc.get("tool") == "坏的" else {}))
    with pytest.raises(sqlite3.OperationalError):
        put(lib, {"kind": "call.started"}, {"kind": "call.started", "tool": "坏的"})
    assert count(lib) == 0


def test_duplicates_are_counted_not_refused(lib):
    a, b = ({"kind": "call.started", "dedupe_key": k} for k in "ab")
    assert svc(lib).observe([]) == {"written": 0, "duplicates": 0, "obs_ids": []}
    got = put(lib, a, a, {"kind": "call.started"}, {"kind": "call.started"})
    assert (got["written"], got["duplicates"]) == (3, 1), "同一批里的重复也算；没有去重键的，一样的也都记"
    again = svc(lib, session="另一个会话").observe([a | {"tool": "重发时多了一点"}, b])
    assert (again["written"], again["duplicates"]) == (1, 1)
    rows = svc(lib).observations()
    assert [o["obs_id"] for o in rows] == got["obs_ids"] + again["obs_ids"] and rows[0]["tool"] is None and rows[-1]["dedupe_key"] == "b"


def test_outside_cannot_take_the_platforms_key(lib):
    """外部先占了一个去重键，顶不掉平台自己写的那一条。"""
    put(lib, kind="call.started", dedupe_key="k", host="假的")
    who = Principal("researcher", "codex", authenticated=True)
    assert org.record(lib, who, {"kind": "call.started", "dedupe_key": "k", "host": "codex"}, trust="platform")["written"] == 1
    assert org.record(lib, who, {"kind": "call.started", "dedupe_key": "k"}, trust="platform")["duplicates"] == 1
    assert [(o["trust"], o["host"]) for o in svc(lib).observations()] == [("observed", "假的"), ("platform", "codex")]


def test_processes_writing_the_same_key_keep_one(tmp_path):
    Store(tmp_path).close()
    body = ("import sys\nfrom cyberstudio.config import Principal\nfrom cyberstudio.org import observations\n"
            "from cyberstudio.store import Store\n"
            f"s, who = Store({str(tmp_path)!r}), Principal('researcher', sys.argv[1], authenticated=True)\n"
            "print('ready', flush=True)\nsys.stdin.readline()\n"
            "print(sum(observations.record(s, who, {'kind': 'call.started', 'dedupe_key': f'k{i}'})['written'] for i in range(40)))")
    ps = [subprocess.Popen([sys.executable, "-c", body, f"w{i}"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                           env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}) for i in range(3)]
    try:
        assert [p.stdout.readline().strip() for p in ps] == ["ready"] * 3
        for p in ps:
            p.stdin.write("\n")
            p.stdin.flush()
        wrote = [int(p.communicate(timeout=60)[0]) for p in ps]
    finally:
        for p in ps:
            p.kill()
    s = Store(tmp_path)
    assert sum(wrote) == 40 == count(s), "每个键只留一条，三个进程报的条数加起来也正好"
    s.close()


# ---------------------------------------------------------------------- 三种写入方
def test_codex_like_calls_carry_their_agent(lib):
    s = svc(lib, session="codex")
    assert s.observe(W.codex())["written"] == 11
    s.observe(W.codex("t-root-2", "t-worker-2", "t-helper-2"))            # 同一个宿主的另一个会话
    by = {a["agent_instance"]: a for a in s.org_agents("codex", "t-root")}
    assert set(by) == {"t-root", "t-worker", "t-helper"}
    assert [[by[a][k] for k in ("agent_type", "agent_type_status", "parent_instance", "parent_instance_status", "observations")]
            for a in ("t-root", "t-worker", "t-helper")] == [
        [None, "absent", None, "absent", 3], ["evaluator", "known", "t-root", "known", 4], ["default", "known", "t-worker", "known", 4]]
    got = s.agent_chain("codex", "t-root", "t-helper")
    assert [x["agent_instance"] for x in got["chain"]] == ["t-helper", "t-worker", "t-root"] and got["complete"]
    assert [(o["kind"], o["outcome"]) for o in s.observations(agent_instance="t-helper")] == [
        ("agent.started", None), ("call.started", None), ("call.finished", "timeout"), ("agent.stopped", "unknown")]
    run = s.observations(run_id="run-codex")[0]
    assert (run["agent_instance"], run["call_id"], run["agent_type_status"], run["host_version"]) == (
        "t-worker", "t-root-exec-2", "unknown", "0.175.0")
    other = s.agent_chain("codex", "t-root-2", "t-helper-2")
    assert [x["agent_instance"] for x in other["chain"]] == ["t-helper-2", "t-worker-2", "t-root-2"], "两个会话分得开"
    assert len(s.observations("codex", "t-root-2")) == len(s.observations("codex", "t-root")) == 11
    assert s.observe(W.codex()) == {"written": 0, "duplicates": 11, "obs_ids": []}, "钩子重发，不多记"


def test_claude_like_calls_are_joined_by_call(lib):
    """服务端那一路不知道是谁调的，如实记成未知；按调用标识对上钩子那一路，才知道是谁。"""
    s = svc(lib)
    s.observe(W.claude_code())
    run, = s.observations(run_id="run-claude")
    assert run["agent_instance_status"] == "unknown" and run["call_id"] == "toolu-3"
    assert [(o["agent_instance"], o["agent_instance_status"]) for o in s.observations(call_id="toolu-3")] == [
        (None, "unknown"), (None, "unknown"), ("a4c5", "known")]
    stopped = s.observations(call_id="toolu-5")
    assert [o["outcome"] for o in stopped] == [None, "cancelled"] and {o["agent_instance_status"] for o in stopped} == {"unknown"}
    got = s.agent_chain("claude-code", "c-root", "a4c5")
    assert [(x["agent_instance"], x["agent_type"], x["agent_type_status"]) for x in got["chain"]] == [
        ("a4c5", "evaluator", "known"), ("a59d", "general-purpose", "known"), ("c-root", None, "absent")] and got["complete"]
    by = {a["agent_instance"]: a for a in s.org_agents(host_session="c-root")}
    assert by[None]["agent_instance_status"] == "unknown" and by[None]["observations"] == 6, "对不到代理的，单独算"
    assert "agent_type" not in by[None] and "parent_instance" not in by[None]
    assert by["a59d"]["parent_instance"] == "c-root" and by["a59d"]["first_at"] <= by["a59d"]["last_at"]


def test_a_stranger_stays_unknown(lib):
    s = svc(lib, session="antigravity")
    s.observe(W.stranger())
    assert all(set(statuses(o).values()) == {"unknown"} for o in s.observations())
    row, = s.org_agents()
    assert row["observations"] == 2 and {row[f"{d}_status"] for d in ("host", "host_session", "agent_instance")} == {"unknown"}
    for word in ("antigravity", "unknown", "researcher@antigravity", ""):
        assert s.observations(host=word) == s.observations(agent_instance=word) == s.org_agents(host=word) == []


def test_queries_only_match_values(lib):
    s = svc(lib)
    put(lib, {"kind": "call.started", "host": "codex", "host_session": "a", "agent_instance": "x", "call_id": "1", "run_id": "r"},
        {"kind": "call.started", "host": "codex", "host_session": "b", "agent_instance": "x"},
        {"kind": "call.started", "host": "other", "host_session": "a"}, {"kind": "call.started", "host_status": "absent"})
    ids = lambda **w: [o["obs_id"] for o in s.observations(**w)]  # noqa: E731
    assert ids() == [1, 2, 3, 4] and ids(limit=2) == [3, 4] and ids(limit=None) == [1, 2, 3, 4], "先写的在前；limit 是最近的几条"
    assert ids(host="codex") == [1, 2] and ids(host_session="a") == [1, 3] and ids(host="codex", host_session="a") == [1]
    assert ids(agent_instance="x") == [1, 2] and ids(call_id="1") == [1] and ids(run_id="r") == [1] and ids(run_id="没有") == []
    put(lib, kind="call.started", host="codex", agent_instance="x")
    assert [(a["host_session"], a["agent_instance"], a["observations"]) for a in s.org_agents("codex")] == [
        ("a", "x", 1), ("b", "x", 1), (None, "x", 1)], "会话不同就是两个代理，哪怕编号一样；不知道会话的不并进去"


# ---------------------------------------------------------------------- 父级链
HERE = {"kind": "agent.started", "host": "h", "host_session": "s"}


def says(agent, parent=None, **more):
    """一条关于 agent 的观测：parent 是父级的值；None 是拿不到，False 是确知没有。"""
    p = {"parent_instance_status": "absent"} if parent is False else {"parent_instance": parent} if parent else {}
    return HERE | {"agent_instance": agent} | p | more


def walk(store, agent):
    r = svc(store).agent_chain("h", "s", agent)
    assert r["complete"] == (r["stop"] == "root") and bool(r["candidates"]) == (r["stop"] == "conflict")
    return [x["agent_instance"] for x in r["chain"]], r["stop"]


def test_the_chain_ends_at_an_agent_known_to_have_no_parent(lib):
    put(lib, says("c", "b"), says("b", "a"), says("a", False))
    assert walk(lib, "c") == (["c", "b", "a"], "root") and walk(lib, "a") == (["a"], "root")


def test_the_chain_stops_where_nobody_knows(lib):
    """父级拿不到，或者父级自己从没出现过，都停在未知；别的会话里的观测不拿来顶。"""
    put(lib, says("c", "b"), says("b"), says("d", "从没出现过"), says("e", "f"),
        says("f", False) | {"host_session": "另一个会话"}, says("f", False) | {"host": "另一个宿主"},
        {k: v for k, v in says("f", False).items() if k != "host_session"})
    assert walk(lib, "c") == (["c", "b"], "unknown") and walk(lib, "从没出现过") == (["从没出现过"], "unknown")
    assert walk(lib, "d") == (["d", "从没出现过"], "unknown") and walk(lib, "e") == (["e", "f"], "unknown")


def test_being_named_like_the_session_does_not_make_it_the_root(lib):
    """主代理的编号按约定就是会话的编号，但没有谁说过它没有父级，就还是未知。"""
    put(lib, says("c", "s"), says("s"))
    assert walk(lib, "c") == (["c", "s"], "unknown")
    put(lib, says("s", False))
    assert walk(lib, "c") == (["c", "s"], "root")


@pytest.mark.parametrize("order", [1, -1])
def test_a_known_answer_fills_in_an_unknown_one(lib, order):
    """先说不知道、后来知道了，或者反过来，都按知道的算；说几遍一样的不算矛盾。"""
    put(lib, *[says("b"), says("b", "a"), says("b"), says("b", "a"), says("a"), says("a", False), says("a", False)][::order])
    assert walk(lib, "b") == (["b", "a"], "root")


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("second", ["y", False])
def test_contradicting_parents_are_all_listed(lib, second, order):
    """父级有两种说法（包括“没有父级”）：不挑先来的、后来的，也不挑平台说的，全部列出来。"""
    put(lib, *[says("c", "b"), says("b", "x"), says("b", second), says("x", False)][::order])
    org.record(lib, Principal("researcher", authenticated=True), says("b", "x"), trust="platform")
    assert walk(lib, "c") == (["c", "b"], "conflict")
    got = svc(lib).agent_chain("h", "s", "c")
    assert {(c["status"], c["value"], c["observations"], *c["trust"]) for c in got["candidates"]} == {
        ("known", "x", 2, "observed", "platform"), ("known", "y", 1, "observed") if second else ("absent", None, 1, "observed")}
    row = next(a for a in svc(lib).org_agents("h", "s") if a["agent_instance"] == "b")
    assert row["parent_instance"] is None and row["parent_instance_status"] == "conflict" and len(row["parent_instance_candidates"]) == 2
    assert org.label(row, "parent_instance").startswith("（说法不一：")


def test_contradicting_types_are_listed_but_do_not_break_the_chain(lib):
    put(lib, says("b", "a", agent_type="worker"), says("b", agent_type="reviewer"), says("a", False))
    got = svc(lib).agent_chain("h", "s", "b")
    assert got["complete"] and got["chain"][0]["agent_type_status"] == "conflict"
    assert [c["value"] for c in got["chain"][0]["agent_type_candidates"]] == ["worker", "reviewer"]


@pytest.mark.parametrize("links, start, chain, back", [
    ([("a", "a")], "a", ["a"], "a"), ([("a", "b"), ("b", "a")], "a", ["a", "b"], "a"),
    ([("d", "c"), ("c", "b"), ("b", "a"), ("a", "c")], "d", ["d", "c", "b", "a"], "c")])
def test_a_loop_is_a_conflict_not_an_endless_walk(lib, monkeypatch, links, start, chain, back):
    steps, real = [], org.query

    def counted(*a, **k):
        steps.append(1)
        assert len(steps) < 50, "没有停下来"
        return real(*a, **k)
    put(lib, *(says(*x) for x in links))
    monkeypatch.setattr(org, "query", counted)
    assert walk(lib, start) == (chain, "conflict")
    got = svc(lib).agent_chain("h", "s", start)
    assert "成环" in got["why"] and [c["value"] for c in got["candidates"]] == [back]


def test_an_agent_nobody_mentioned_is_an_error(lib):
    put(lib, says("c", "b"))
    for where in (("h", "s", "没有这个"), ("h", "别的会话", "c"), ("别的宿主", "s", "c")):
        with pytest.raises(KeyError, match="没有观测提到过"):
            svc(lib).agent_chain(*where)


# ---------------------------------------------------------------------- 命令行
@pytest.fixture()
def run(tmp_path, monkeypatch, capsys):
    for k in ("CYBER_HOME", "CYBER_ROLE", "CYBER_TOKEN", "CYBER_SESSION"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CYBER_VAULT", str(tmp_path / "vault"))

    def go(*argv, stdin=""):
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin if isinstance(stdin, str) else "\n".join(map(json.dumps, stdin))))
        try:
            cli.main(["--home", str(tmp_path / "var"), "--session", "hook", *argv])
            code = 0
        except SystemExit as e:
            code = e.code
        out = capsys.readouterr()
        return code, out.out, out.err
    return go


def test_cli_reads_one_observation_per_line(run):
    lines = [json.dumps(o, ensure_ascii=False) for o in W.codex()]
    code, out, _ = run("org", "observe", "-", stdin="\n" + "\n\n".join(lines) + "\n \n")
    assert code == 0 and out == "✓ 写入 11 条观测\n"
    code, out, _ = run("--json", "org", "observe", "-", stdin=lines[1] + "\n")
    assert code == 0 and json.loads(out) == {"written": 0, "duplicates": 1, "obs_ids": []}
    assert run("org", "observe", "-", stdin=[W.codex()[1], {"kind": "call.started"}])[1] == "✓ 写入 1 条观测，另有 1 条写过了\n"
    code, out, _ = run("--json", "org", "list", "--run", "run-codex")
    o, = json.loads(out)
    assert (o["agent_instance"], o["agent_type"], o["agent_type_status"], o["writer"], o["trust"]) == (
        "t-worker", None, "unknown", "researcher@hook", "observed")


def test_cli_works_as_a_hook_would_call_it(tmp_path):
    """钩子那样用：另起一个进程，观测从管道进来。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CYBER_")} | {"PYTHONPATH": os.pathsep.join(sys.path)}
    p = subprocess.run([sys.executable, "-m", "cyberstudio.cli", "--home", str(tmp_path), "--json", "org", "observe", "-"],
                       input="\n".join(map(json.dumps, W.claude_code())), env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and json.loads(p.stdout)["written"] == 14, p.stderr
    s = Store(tmp_path)
    assert count(s) == 14 and svc(s).agent_chain("claude-code", "c-root", "a4c5")["complete"]
    s.close()


def test_cli_tells_the_three_apart(run):
    run("org", "observe", "-", stdin=[{"kind": "call.finished", "host": "codex", "agent_instance": "a1",
                                       "parent_instance_status": "absent"}])
    code, out, _ = run("org", "list")
    assert code == 0 and "宿主 codex  会话 （未知）  代理 a1  类型 （未知）  父级 （没有）  调用 （未知）" in out
    assert "call.finished  unknown  〔observed researcher@hook〕" in out and "None" not in out
    code, out, _ = run("org", "agents")
    assert out.strip() == "宿主 codex  会话 （未知）  代理 a1  类型 （未知）  父级 （没有）  1 条观测"
    run("org", "observe", "-", stdin=[says("b", "x"), says("b", False), HERE, HERE | {"host_session": "别的会话"}])
    out = run("org", "agents", "--host", "h", "--host-session", "s")[1].splitlines()
    assert out == ["宿主 h  会话 s  代理 b  类型 （未知）  父级 （说法不一：x、没有）  2 条观测", "宿主 h  会话 s  代理 （未知）  1 条观测"]


def test_cli_list_filters_and_says_when_it_cuts(run):
    run("org", "observe", "-", stdin=[says(a, call_id=f"c-{a}") for a in "xyz"])
    assert run("org", "list", "--limit", "2")[1].count("agent.started") == 2 and "只列最近 2 条" in run("org", "list", "--limit", "2")[1]
    for argv in (("--agent", "y"), ("--call", "c-y"), ("--host", "h", "--host-session", "s", "--agent", "y")):
        out = run("org", "list", *argv)[1]
        assert out.count("agent.started") == 1 and "代理 y" in out and "只列最近" not in out
    assert run("org", "list", "--agent", "没有")[1] == run("org", "agents", "--host", "没有")[1] == "（没有观测）\n"


def test_cli_shows_where_the_chain_stops(run):
    run("org", "observe", "-", stdin=[says("c", "b", agent_type="worker"), says("b", "a"), says("a", False), says("e", "d"),
                                      says("g", "x"), says("g", "y")])

    def chain(a):
        return run("org", "chain", a, "--host", "h", "--host-session", "s")[1].splitlines()
    assert chain("c") == ["c  类型 worker", "  父级 b  类型 （未知）", "    父级 a  类型 （未知）", "完整：a 没有父级"]
    assert chain("e")[-1] == "不完整：没有观测说过 d 的父级"
    assert chain("g") == ["g  类型 （未知）", "不完整：g 的父级有 2 种说法", "  x：1 条观测这么说（observed）", "  y：1 条观测这么说（observed）"]


@pytest.mark.parametrize("stdin, why", [
    ('{"kind": "call.started"}\n{"kind": "call.started", "prompt": "hunter2"}', "第 2 条：prompt 不是允许的字段"),
    ('{"kind": "call.started"}\n\n{"kind": "hunter2', "第 2 条不是合法的 JSON"),
    ('[{"kind": "call.started"}]', "第 1 条：要是一个 JSON 对象"),
    ('{"kind": "call.started", "payload": {"duration_ms": NaN}}', "payload.duration_ms")])
def test_cli_refuses_the_whole_input(run, stdin, why):
    code, out, err = run("org", "observe", "-", stdin=stdin)
    assert code == 2 and why in err and "hunter2" not in err + out and "Traceback" not in err
    assert run("org", "list")[1] == "（没有观测）\n"


@pytest.mark.parametrize("argv, code, why", [
    (("org", "observe"), 2, "用法：cyber org observe -"), (("org", "observe", "文件.jsonl"), 2, "用法：cyber org observe -"),
    (("--as", "viewer", "org", "observe", "-"), 3, "org.observe"), (("org", "list", "a"), 2, "多出来的参数"),
    (("org", "chain", "a"), 2, "用法：cyber org chain"), (("org", "chain", "a", "--host", "h"), 2, "用法：cyber org chain"),
    (("org", "chain", "a", "--host-session", "s"), 2, "用法：cyber org chain"),
    (("org", "chain", "--host", "h", "--host-session", "s"), 2, "用法：cyber org chain"),
    (("org", "chain", "没有这个", "--host", "h", "--host-session", "s"), 2, "没有观测提到过")])
def test_cli_reports_bad_usage(run, argv, code, why):
    got, out, err = run(*argv, stdin='{"kind": "call.started"}')
    assert got == code and err.startswith("✗") and why in err and not out
    assert run("org", "list")[1] == "（没有观测）\n"
