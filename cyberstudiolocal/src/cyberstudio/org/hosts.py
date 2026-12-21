"""宿主的钩子 → 组织观测。每家一小段：只取标识，不取提示词、工具的输入输出。

Claude Code 的 MCP 调用元数据里没有代理的身份，是哪个子代理发起的、谁生出谁，要靠它的钩子补。按 2.1.335 的实测写（目标架构附录 C.5）。
"""
from __future__ import annotations

from .observations import ObservationError

SERVER = "mcp__cyberstudio__"           # 平台的工具在 Claude Code 里的名字前缀：cyber mcp config 给出的服务名


def claude_code(hook: dict) -> list[dict]:
    """一条钩子输入 → 零条或一条观测。没有 agent_id 的是主代理：它的标识就是会话，确知没有父级。"""
    event, session = hook.get("hook_event_name"), hook.get("session_id")
    if not session:
        raise ObservationError("钩子的输入里没有 session_id")
    here = {"host": "claude-code", "host_session": session}
    agent = hook.get("agent_id")
    me = here | ({"agent_instance": agent, "agent_type": hook.get("agent_type") or None} if agent
                 else {"agent_instance": session, "parent_instance_status": "absent"})
    kind = {"SessionStart": "session.started", "SessionEnd": "session.ended", "SubagentStart": "agent.started",
            "SubagentStop": "agent.stopped"}.get(event)
    if kind:
        return [me | {"kind": kind}]
    tool, call = hook.get("tool_name") or "", hook.get("tool_use_id")
    if tool.startswith(SERVER) and event in ("PostToolUse", "PostToolUseFailure"):
        return [me | {"kind": "call.finished", "call_id": call, "tool": tool.removeprefix(SERVER),
                      "outcome": "ok" if event == "PostToolUse" else "error", "dedupe_key": f"claude-code:{call}"}]
    made = hook.get("tool_response") if tool in ("Agent", "Task") and event == "PostToolUse" else None
    if isinstance(made, dict) and made.get("agentId"):              # 生出了一个子代理：这里才看得到谁生的它
        return [here | {"kind": "agent.spawned", "agent_instance": made["agentId"], "parent_instance": agent or session, "call_id": call,
                        "dedupe_key": f"claude-code:{call}"}]
    return []


ADAPTERS = {"claude-code": claude_code}


def claude_code_settings(command: str) -> dict:
    """给使用者贴进 .claude/settings.json 的钩子配置。"""
    run = [{"type": "command", "command": command, "async": True}]
    return {"hooks": {**{e: [{"hooks": run}] for e in ("SessionStart", "SubagentStart", "SubagentStop", "SessionEnd")},
                      "PostToolUse": [{"matcher": f"{SERVER}.*|Agent|Task", "hooks": run}],
                      "PostToolUseFailure": [{"matcher": f"{SERVER}.*", "hooks": run}]}}
