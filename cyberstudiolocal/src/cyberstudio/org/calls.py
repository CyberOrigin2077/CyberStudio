"""外部代理的每次工具调用记成组织观测（MCP 网关用，见 agent/mcp_server.py）。

调用发生过、成没成、产出了什么，是平台自己看到的，所以 trust=platform。是哪家宿主的哪个代理，只能照对方报的写：
宿主给的字段各家不同、随版本变，认不出来的就是未知。只记标识、计数与时间，不记参数与结果的内容。
"""
from __future__ import annotations

import os
import re
import sys

from . import observations as org

HOSTS = ("claude", "codex", "antigravity")           # 客户端自报的名字里有哪个词
_NAMES = {"claude": "claude-code"}


def _said(v) -> str | None:
    """对方报的一个标识：合格才用。"""
    try:
        return org._value(v)
    except org.ObservationError:
        return None


def identity(client: dict, meta: dict) -> dict:
    """六个维度与宿主的版本。实测过的：Codex 命令行 0.175（每次调用的元数据带会话、线程与父线程），
    Claude Code 桌面应用 2.1（元数据只带调用标识，会话在环境变量里，哪个子代理发起的要靠钩子另报）。"""
    name = _said(client.get("name"))
    word = next((h for h in HOSTS if h in (name or "").lower()), None)
    row = {"host": _NAMES.get(word, word) or name, "host_client": name, "host_version": _said(client.get("version"))}
    if word == "codex":
        turn = meta.get("x-codex-turn-metadata")
        turn = turn if isinstance(turn, dict) else {}
        thread, session = _said(turn.get("thread_id") or meta.get("threadId")), _said(turn.get("session_id") or meta.get("sessionId"))
        parent = _said(turn.get("parent_thread_id"))
        row |= {"host_session": session, "agent_instance": thread, "parent_instance": parent, "call_id": _said(meta.get("callId")),
                "payload": {"turn_id": _said(turn.get("turn_id")), "model": _said(turn.get("model")), "effort": _said(turn.get("reasoning_effort"))}}
        if thread and thread == session and not parent:
            row["parent_instance_status"] = "absent"                    # 主线程：确知没有父级
    elif word == "claude":
        row |= {"host_session": _said(os.environ.get("CLAUDE_CODE_SESSION_ID")), "call_id": _said(meta.get("claudecode/toolUseId"))}
    return {k: v for k, v in row.items() if v is not None}


def subjects(tool: str, args: dict, out: dict) -> tuple[str | None, dict]:
    """这次调用说的是哪次运行，以及别的标识：对照、研究记忆、项目、产物，看的是哪一项能力或技能、登记的是哪一份资产。"""
    res = out.get("result") if out.get("ok") and isinstance(out.get("result"), dict) else {}
    get = lambda *keys: next((v for src in (res, args) for k in keys if (v := _said(src.get(k)))), None)  # noqa: E731
    ref = args.get("ref") or (args.get("name") if tool in ("skill_read", "asset_register") else None) or (
        args.get("role") if tool == "team_view" else None)
    ids = {"comparison_id": get("comparison_id"), "memory_id": get("item_id"), "project_id": get("project_id"),
           "artifact_id": get("artifact_id"), "delegation_id": get("delegation_id"), "report_id": get("report_id"),
           "team_instance": get("instance_id"),
           "ref": ref if isinstance(ref, str) and re.fullmatch(r"[A-Za-z0-9][\w./@-]{0,119}", ref, re.ASCII) else None,
           "error_type": None if out.get("ok") else _said((out.get("error") or {}).get("type"))}
    return get("run_id"), {k: v for k, v in ids.items() if v is not None}


def note(svc, who: dict, *, payload: dict | None = None, **row) -> None:
    """记一条。记不下不影响调用本身，只在标准错误里说一句。"""
    try:
        doc = who | {k: v for k, v in row.items() if v is not None} | {"payload": who.get("payload", {}) | (payload or {})}
        org.record(svc.store, svc.principal, doc, trust="platform")
    except Exception as e:  # noqa: BLE001
        print(f"这次调用没有记进组织观测：{type(e).__name__}: {e}", file=sys.stderr)
