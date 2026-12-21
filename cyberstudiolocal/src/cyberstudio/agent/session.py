"""代理会话的持久化：会话与逐条消息都落在实验库里（表由本模块按需创建，不动实验库的核心表）。"""
from __future__ import annotations

import json

from ..ids import new_id, utcnow

DDL = """
CREATE TABLE IF NOT EXISTS agent_sessions (session_id TEXT PRIMARY KEY, title TEXT, status TEXT, model TEXT,
  principal TEXT, created_at TEXT, updated_at TEXT, usage_json TEXT, meta_json TEXT);
CREATE TABLE IF NOT EXISTS agent_messages (session_id TEXT NOT NULL, seq INTEGER NOT NULL, role TEXT, content_json TEXT,
  ts TEXT, PRIMARY KEY(session_id, seq));
"""


def ensure(store) -> None:
    with store.tx() as c:
        for stmt in DDL.split(";"):
            if stmt.strip():
                c.execute(stmt)


def create(store, principal, title: str, model: str) -> str:
    ensure(store)
    sid = new_id("ags")
    with store.tx() as c:
        c.execute("INSERT INTO agent_sessions(session_id,title,status,model,principal,created_at,updated_at,usage_json,meta_json) "
                  "VALUES(?,?,?,?,?,?,?,?,?)", (sid, title[:120], "idle", model, principal.name, utcnow(), utcnow(), "{}", "{}"))
    return sid


def get(store, sid: str) -> dict | None:
    ensure(store)
    r = store.q1("SELECT * FROM agent_sessions WHERE session_id=?", (sid,))
    if not r:
        return None
    d = dict(r)
    d["usage"], d["meta"] = json.loads(d.pop("usage_json") or "{}"), json.loads(d.pop("meta_json") or "{}")
    d["n_messages"] = store.q1("SELECT COUNT(*) n FROM agent_messages WHERE session_id=?", (sid,))["n"]
    return d


def sessions(store, limit: int = 50) -> list[dict]:
    ensure(store)
    return [get(store, r["session_id"]) for r in
            store.q("SELECT session_id FROM agent_sessions ORDER BY updated_at DESC LIMIT ?", (limit,))]


def messages(store, sid: str) -> list[dict]:
    ensure(store)
    return [json.loads(r["content_json"]) for r in
            store.q("SELECT content_json FROM agent_messages WHERE session_id=? ORDER BY seq", (sid,))]


def append(store, sid: str, message: dict) -> None:
    with store.tx() as c:
        n = c.execute("SELECT COALESCE(MAX(seq), 0) n FROM agent_messages WHERE session_id=?", (sid,)).fetchone()["n"]
        c.execute("INSERT INTO agent_messages(session_id,seq,role,content_json,ts) VALUES(?,?,?,?,?)",
                  (sid, n + 1, message.get("role", ""), json.dumps(message, ensure_ascii=False, default=str), utcnow()))
        c.execute("UPDATE agent_sessions SET updated_at=? WHERE session_id=?", (utcnow(), sid))


def update(store, sid: str, *, status: str | None = None, usage: dict | None = None, meta: dict | None = None) -> None:
    cur = get(store, sid)
    if cur is None:
        raise KeyError(sid)
    u = dict(cur["usage"])
    for k, v in (usage or {}).items():
        if isinstance(v, (int, float)):
            u[k] = u.get(k, 0) + v
    m = cur["meta"] | (meta or {})
    with store.tx() as c:
        c.execute("UPDATE agent_sessions SET status=COALESCE(?, status), usage_json=?, meta_json=?, updated_at=? "
                  "WHERE session_id=?", (status, json.dumps(u), json.dumps(m, ensure_ascii=False), utcnow(), sid))
