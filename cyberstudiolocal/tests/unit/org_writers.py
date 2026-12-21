"""三种写入方会写出来的观测，给 test_org_observations 用：哪些字段拿得到，照目标架构附录 C.5 的实测写。
只是测试夹具，不是宿主适配（适配是 M3 的事）。每个函数返回一串观测，按到达的先后排。"""
from __future__ import annotations


def codex(session="t-root", worker="t-worker", helper="t-helper") -> list[dict]:
    """Codex 那样：每次调用的元数据里就有会话、线程与父线程，只缺代理类型；类型在钩子里，钩子里又没有父级。
    主线程的编号就是会话的编号。会话 → worker → helper。"""
    here = {"host": "codex", "host_client": "cli", "host_version": "0.175.0", "host_session": session}

    def call(n, thread, parent, tool, outcome, **more):
        call_id = f"{session}-exec-{n}"
        who = here | {"agent_instance": thread, "call_id": call_id, "tool": tool}
        who |= {"parent_instance": parent} if parent else {"parent_instance_status": "absent"}
        return [who | {"kind": "call.started", "dedupe_key": f"{call_id}:started", "payload": {"turn_id": "turn-1"}},
                who | {"kind": "call.finished", "dedupe_key": f"{call_id}:finished", "outcome": outcome} | more]

    def hook(kind, thread, type_):
        return here | {"kind": kind, "agent_instance": thread, "agent_type": type_, "dedupe_key": f"{thread}:{kind}"}

    return [here | {"kind": "session.started", "agent_instance": session, "agent_type_status": "absent",
                    "parent_instance_status": "absent", "call_id_status": "absent", "dedupe_key": f"{session}:started"},
            *call(1, session, None, "capability_search", "ok"),
            hook("agent.started", worker, "evaluator"),
            *call(2, worker, session, "run_submit", "ok", run_id="run-codex"),
            hook("agent.started", helper, "default"),
            *call(3, helper, worker, "run_wait", "timeout"),
            hook("agent.stopped", helper, "default"),
            hook("agent.stopped", worker, "evaluator")]


def claude_code(session="c-root", child="a59d", grandchild="a4c5") -> list[dict]:
    """Claude Code 那样，两路观测靠调用标识拼接：服务端只知道会话与调用标识；钩子才知道是哪个代理。父子关系由生成子代理的
    那次调用拼出来，子代理开始的钩子里没有。会话 → child → grandchild。"""
    here = {"host": "claude-code", "host_client": "desktop-app", "host_version": "2.1.335", "host_session": session}
    main = here | {"agent_instance": session, "agent_type_status": "absent", "parent_instance_status": "absent"}
    a1 = here | {"agent_instance": child, "agent_type": "general-purpose"}
    a2 = here | {"agent_instance": grandchild, "agent_type": "evaluator"}

    def server(n, tool, outcome, **more):
        call = here | {"call_id": f"toolu-{n}", "tool": tool}
        return [call | {"kind": "call.started"}, call | {"kind": "call.finished", "outcome": outcome} | more]

    def hook(n, who, tool):
        return who | {"kind": "call.finished", "call_id": f"toolu-{n}", "tool": tool, "outcome": "ok", "payload": {"duration_ms": 37}}

    return [main | {"kind": "session.started"},
            *server(1, "capability_search", "ok"), hook(1, main, "capability_search"),
            a1 | {"kind": "agent.started"},
            a1 | {"kind": "agent.spawned", "parent_instance": session, "call_id": "toolu-2", "tool": "Agent"},
            a2 | {"kind": "agent.started"},
            *server(3, "run_submit", "ok", run_id="run-claude"), hook(3, a2, "run_submit"),
            a2 | {"kind": "agent.stopped", "outcome": "ok"},
            a2 | {"kind": "agent.spawned", "parent_instance": child, "call_id": "toolu-4", "tool": "Agent"},   # 同步生成：跑完才返回
            *server(5, "run_wait", "cancelled")]                           # 使用者按了停止：没有钩子，不知道是哪个代理


def stranger() -> list[dict]:
    """不认识的宿主：只看得到调了哪个工具，别的都拿不到。"""
    return [{"kind": "call.started", "tool": "run_list"}, {"kind": "call.finished", "tool": "run_list", "outcome": "ok"}]
