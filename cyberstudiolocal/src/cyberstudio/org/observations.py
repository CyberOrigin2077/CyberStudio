"""组织观测：宿主里有哪些代理、谁生出谁、谁发起了哪次调用。与具体的宿主无关；平台的网关记每次工具调用（calls.py），
宿主的钩子可以补上代理的类型与生灭。

只用于记录与显示，不用于授权：宿主、会话、代理都是对方自己报的。是谁写进来的，另用平台认得的身份记在 writer；
外部写的一律是 trust=observed，platform 只留给平台自己的进程。只追加，这里没有改与删。

六个维度（DIMENSIONS）各有一个值与一个状态 <维度>_status：
  known    有值
  absent   确知没有，例如主代理没有父级
  unknown  拿不到。没写的都是它：不推测，也不拿别的字段顶替

写法（每条一个 JSON 对象，能写的字段见 FIELDS 与 PAYLOAD）：
  {"kind": "call.finished", "host": "codex", "host_session": "…", "agent_instance": "…", "parent_instance_status": "absent",
   "call_id": "…", "tool": "run_submit", "run_id": "run-…", "outcome": "ok", "dedupe_key": "…", "payload": {"duration_ms": 37}}
- 一条观测说的是 agent_instance 这一个代理，parent_instance 是它的父级。agent.spawned 说的是新生出来的那个代理，
  call_id 是生出它的那次调用。
- 主代理的 agent_instance 就是宿主会话，父级写 absent。
- outcome 只有结束类的（ENDINGS）才有，没写就是 unknown。其余字段没写就是空。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from ..config import Principal
from ..ids import canon_json, utcnow

DIMENSIONS = {"host": "宿主", "host_session": "会话", "agent_instance": "代理", "agent_type": "类型",
              "parent_instance": "父级", "call_id": "调用"}
STATUSES = {"known": "有值", "absent": "没有", "unknown": "未知"}
KINDS = ("session.started", "session.ended", "agent.started", "agent.stopped", "agent.spawned",
         "call.started", "call.finished")
ENDINGS = ("session.ended", "agent.stopped", "call.finished")
OUTCOMES = ("ok", "error", "timeout", "cancelled", "unknown")
MAX_TEXT = 200           # 一个值最多多少个字符：标识与类型用不了更多，正文放不进来


class ObservationError(ValueError):
    """观测不合格。只说哪个字段、为什么，不带出被拒的内容：它可能就是不该留下的东西。"""


# ---------------------------------------------------------------------- 一个值合不合格
def _text(v) -> str:
    if not isinstance(v, str) or not v or v != v.strip() or not v.isprintable():
        raise ObservationError("要是一行文字：不能是空的，前后不带空白，没有换行与控制字符")
    if len(v) > MAX_TEXT:
        raise ObservationError(f"太长，最多 {MAX_TEXT} 个字符")
    return v


def _value(v) -> str:
    """维度的值。状态词不算值：免得“拿不到”被记成一个名叫 unknown 的代理。"""
    if _text(v).strip("（）").lower() in {*STATUSES, *STATUSES.values()}:
        raise ObservationError("的值是个状态词：状态写在 <维度>_status 里")
    return v


def _digest(v) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{16,64}", v):
        raise ObservationError("要是十六进制的摘要")
    return v


def _count(v) -> int:
    if type(v) is not int or not 0 <= v < 2 ** 53:           # True 也是 int，这里不算
        raise ObservationError("要是不小于 0 的整数")
    return v


def _time(v) -> str:
    try:
        t = datetime.fromisoformat(v)
        if t.tzinfo is None:
            raise ValueError
        return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError):
        raise ObservationError("要是带时区的 ISO 8601 时间") from None


def _object(v) -> dict:
    if not isinstance(v, dict):
        raise ObservationError("要是一个 JSON 对象")
    return v


def _one_of(choices):
    def check(v):
        if v not in tuple(choices):
            raise ObservationError(f"只能是 {'、'.join(choices)}")
        return v
    return check


def _ours(v):
    raise ObservationError("由平台记，不能自己写")


# 一条观测可以写的字段
FIELDS = {"kind": _one_of(KINDS), "outcome": _one_of(OUTCOMES), "observed_at": _time, "payload": _object,
          **dict.fromkeys(DIMENSIONS, _value), **{f"{d}_status": _one_of(STATUSES) for d in DIMENSIONS},
          **dict.fromkeys(("host_client", "host_version", "tool", "run_id", "dedupe_key"), _text),
          **dict.fromkeys(("obs_id", "recorded_at", "writer", "trust"), _ours)}

# payload 里可以写的键：标识与类型、摘要（哈希，不是文字概括）、计数、时间。提示词、工具的输入输出没有对应的键，写不进来
PAYLOAD = {key: check for check, keys in {
    _text: "turn_id prompt_id request_id receipt_id artifact_id experiment_id comparison_id memory_id project_id ref "
           "delegation_id report_id team_instance "
           "model effort mcp_server permission_mode sandbox_mode spawn_kind trigger error_type",
    _digest: "input_sha256 output_sha256 task_sha256",
    _count: "input_bytes output_bytes input_tokens output_tokens tool_calls attempt depth duration_ms",
    _time: "started_at ended_at"}.items() for key in keys.split()}


# ---------------------------------------------------------------------- 写
def _checked(doc: dict, allowed: dict, prefix: str = "") -> dict:
    """逐个字段核对。不认识的字段拒绝，不悄悄丢掉；null 等于没写。"""
    out = {}
    for k, v in doc.items():
        if k not in allowed:
            name = k if isinstance(k, str) and re.fullmatch(r"[A-Za-z_]\w{0,39}", k, re.ASCII) else "（名字不像字段名的键）"
            raise ObservationError(f"{prefix}{name} 不是允许的字段")
        if v is not None:
            try:
                out[k] = allowed[k](v)
            except ObservationError as e:
                raise ObservationError(f"{prefix}{k} {e}") from None
    return out


def _row(doc) -> dict:
    """核对一条观测，补上没写的状态，返回要写进表里的列。"""
    row = _checked(_object(doc), FIELDS)
    payload = _checked(row.pop("payload", {}), PAYLOAD, "payload.")
    if "kind" not in row:
        raise ObservationError("缺 kind")
    if row["kind"] in ENDINGS:
        row.setdefault("outcome", "unknown")
    elif "outcome" in row:
        raise ObservationError(f"outcome 只有 {'、'.join(ENDINGS)} 才有")
    for d in DIMENSIONS:
        status = row.setdefault(f"{d}_status", "known" if d in row else "unknown")
        if status == "known" and d not in row:
            raise ObservationError(f"{d} 标了 known 却没有值")
        if status != "known" and d in row:
            raise ObservationError(f"{d} 标了 {status}，就不能带值")
    return row | {"payload_json": canon_json(payload)}


def record(store, principal: Principal, obs: dict | list[dict], *, trust: str = "observed") -> dict:
    """写入一条或一批观测。先整批核对，有一条不合格就一条也不写；dedupe_key 写过的不再写，不算错（钩子会重发）。

    trust=platform 只给平台自己的进程；服务层交进来的一律是 observed。"""
    docs = [obs] if isinstance(obs, dict) else list(obs)
    rows, bad = [], []
    for i, doc in enumerate(docs, 1):
        try:
            rows.append(_row(doc))
        except ObservationError as e:
            bad.append(f"第 {i} 条：{e}")
    if bad:
        raise ObservationError(f"{len(docs)} 条观测里有 {len(bad)} 条不合格，一条也没有写入。" + "；".join(bad[:5]))
    ours, ids = {"recorded_at": utcnow(), "writer": principal.name, "trust": trust}, []
    with store.tx() as c:
        for row in rows:
            row = row | ours
            done = c.execute(f"INSERT INTO org_observations({','.join(row)}) VALUES({','.join('?' * len(row))}) "
                             "ON CONFLICT(trust, dedupe_key) DO NOTHING", list(row.values()))
            if done.rowcount:
                ids.append(done.lastrowid)
    return {"written": len(ids), "duplicates": len(rows) - len(ids), "obs_ids": ids}


# ---------------------------------------------------------------------- 查
def query(store, *, limit: int | None = None, **where: str | None) -> list[dict]:
    """查观测，先写的在前；limit 只要最近的几条。按一个维度查，只查得到它有值的：没有的、拿不到的，不归在任何值下面。"""
    where = {k: v for k, v in where.items() if v is not None}
    rows = store.q("SELECT * FROM org_observations" + (" WHERE " + " AND ".join(f"{k}=?" for k in where) if where else "")
                   + " ORDER BY obs_id DESC LIMIT ?", [*where.values(), -1 if limit is None else limit])
    return [{k: v for k, v in dict(r).items() if k != "payload_json"} | {"payload": json.loads(r["payload_json"])}
            for r in reversed(rows)]


def _said(obs: list[dict], dim: str) -> list[dict]:
    """关于一个维度有哪几种说法，各有几条观测。拿不到（unknown）不算一种说法，所以别的观测里的 known、absent 补得上它。"""
    by: dict[tuple, list[dict]] = {}
    for o in obs:
        if o[f"{dim}_status"] != "unknown":
            by.setdefault((o[f"{dim}_status"], o[dim]), []).append(o)
    return [{"status": status, "value": value, "observations": len(rows), "trust": sorted({o["trust"] for o in rows})}
            for (status, value), rows in by.items()]


def _merged(obs: list[dict], dim: str) -> dict:
    """几条观测合起来怎么说一个维度。说法不止一种就是 conflict：全部列出来，不挑。"""
    said = _said(obs, dim)
    if len(said) > 1:
        return {dim: None, f"{dim}_status": "conflict", f"{dim}_candidates": said}
    return {dim: said[0]["value"], f"{dim}_status": said[0]["status"]} if said else {dim: None, f"{dim}_status": "unknown"}


def agents(store, host: str | None = None, host_session: str | None = None) -> list[dict]:
    """每个代理实例一行：类型与父级（几条观测合起来的说法）、有几条观测。对不到代理的观测也成一行，它的
    agent_instance_status 不是 known，不算到哪个代理头上，也没有类型与父级。"""
    who = [c for d in ("host", "host_session", "agent_instance") for c in (d, f"{d}_status")]
    groups: dict[tuple, list[dict]] = {}
    for o in query(store, host=host, host_session=host_session):
        groups.setdefault(tuple(o[c] for c in who), []).append(o)
    out = []
    for key, obs in groups.items():
        a = dict(zip(who, key)) | {"observations": len(obs), "first_at": obs[0]["recorded_at"], "last_at": obs[-1]["recorded_at"]}
        if a["agent_instance_status"] == "known":
            a |= _merged(obs, "agent_type") | _merged(obs, "parent_instance")
        out.append(a)
    return out


def chain(store, host: str, host_session: str, agent_instance: str) -> dict:
    """从一个代理沿父级往上找，停在三种地方之一：
      root      到了确知没有父级的代理，只有这时链条才完整
      unknown   没有观测说过它的父级
      conflict  父级的说法互相矛盾，或者父级成环。候选全部列出来，不替人挑"""
    here = {"host": host, "host_session": host_session}
    links, at = [], agent_instance
    while True:
        obs = query(store, **here, agent_instance=at)
        if not (links or obs or query(store, **here, parent_instance=at, limit=1)):
            raise KeyError(f"这个会话里没有观测提到过代理 {at}")
        links.append({"agent_instance": at} | _merged(obs, "agent_type"))
        said = _said(obs, "parent_instance")
        if not said:
            stop, why = "unknown", f"没有观测说过 {at} 的父级"
        elif len(said) > 1:
            stop, why = "conflict", f"{at} 的父级有 {len(said)} 种说法"
        elif said[0]["status"] == "absent":
            stop, why = "root", f"{at} 没有父级"
        elif any(said[0]["value"] == x["agent_instance"] for x in links):
            stop, why = "conflict", f"父级成环：{at} 的父级又是链上的 {said[0]['value']}"
        else:
            at = said[0]["value"]
            continue
        return here | {"agent_instance": agent_instance, "chain": links, "stop": stop, "complete": stop == "root", "why": why,
                       "candidates": said if stop == "conflict" else []}


def label(row: dict, dim: str) -> str:
    """一个维度给人看的写法：有值、没有、未知、说法不一，一眼分得开。"""
    status = row[f"{dim}_status"]
    if status == "conflict":
        return "（说法不一：" + "、".join(c["value"] or "没有" for c in row[f"{dim}_candidates"]) + "）"
    return row[dim] if status == "known" else f"（{STATUSES[status]}）"
