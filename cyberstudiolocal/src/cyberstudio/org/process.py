"""科研过程：代理的调用、运行、对照、研究记忆，按时间排到一起给人看。全部取自已有的记录，只读。

一“段”是同一个身份（researcher@<会话名>）前后相隔不到 GAP 的一串事。没有记下来的不补：例如直接在命令行里做的事没有调用记录，
只看得到它产生的运行；调用是哪个子代理发起的，宿主没有报就是未知。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache

from .. import catalog
from . import observations as org

GAP = timedelta(minutes=40)
LIVE = timedelta(minutes=2)
DONE = ("succeeded", "failed", "cancelled")


def _t(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts) if ts else None


def _marks(store) -> dict[str, list[str]]:
    """身份 → 它留下过记录的时刻，从早到晚。"""
    out: dict[str, list[str]] = {}
    for sql in ("SELECT writer w, recorded_at t FROM org_observations WHERE trust='platform'",
                "SELECT principal w, created_at t FROM runs", "SELECT principal w, ended_at t FROM runs",
                "SELECT created_by w, created_at t FROM comparisons", "SELECT by w, at t FROM memory_log"):
        for r in store.q(sql):
            if r["w"] and r["t"]:
                out.setdefault(r["w"], []).append(r["t"])
    return {w: sorted(ts) for w, ts in out.items()}


def segments(store) -> list[dict]:
    """全部的段，最近的在前。"""
    out, now = [], datetime.now(timezone.utc)
    for who, times in _marks(store).items():
        first = last = times[0]
        spans = []
        for t in times[1:]:
            if _t(t) - _t(last) > GAP:
                spans.append((first, last))
                first = t
            last = t
        for a, b in [*spans, (first, last)]:
            out.append({"id": f"{who}~{a}", "who": who, "first": a, "last": b, "live": now - _t(b) < LIVE}
                       | {k: len(v) for k, v in _records(store, who, a, b).items()})
    return sorted(out, key=lambda s: s["last"], reverse=True)


def _records(store, who: str, a: str, b: str) -> dict[str, list]:
    """一段时间里这个身份的各类记录（原始的行）。"""
    span = (who, a, b)
    return {
        "calls": store.q("SELECT obs_id FROM org_observations WHERE trust='platform' AND kind='call.started' AND writer=? "
                         "AND recorded_at BETWEEN ? AND ? ORDER BY obs_id", span),
        "runs": store.q("SELECT run_id FROM runs WHERE principal=? AND created_at BETWEEN ? AND ? ORDER BY created_at", span),
        "comparisons": store.q("SELECT comparison_id FROM comparisons WHERE created_by=? AND created_at BETWEEN ? AND ? ORDER BY created_at", span),
        "memory": store.q("SELECT DISTINCT item_id FROM memory_log WHERE by=? AND at BETWEEN ? AND ? ORDER BY item_id", span)}


def segment(store, seg_id: str) -> dict:
    """一段的全部细节。"""
    seg = next((s for s in segments(store) if s["id"] == seg_id), None)
    if seg is None:
        raise KeyError(f"没有这一段：{seg_id}")
    rec = _records(store, seg["who"], seg["first"], seg["last"])
    calls = _calls(store, seg["who"], {c["obs_id"] for c in rec["calls"]})
    runs = [_run(store, r["run_id"]) for r in rec["runs"]]
    for c in calls:                                          # 一次提交可能是几次运行：按时间认
        c["runs"] = [r["run_id"] for r in runs if c["tool"] == "run_submit" and c["at"] <= r["created_at"] <= (c["ended_at"] or r["created_at"])]
    busy = any(r["status"] not in DONE for r in runs) or any(c["open"] for c in calls[-3:])
    return seg | {"live": seg["live"] or busy and datetime.now(timezone.utc) - _t(seg["last"]) < GAP,
                  "agents": _agents(store, calls), "calls": calls, "runs": runs,
                  "comparisons": [_comparison(store, r["comparison_id"]) for r in rec["comparisons"]],
                  "memory": sorted((_memory(store, r["item_id"]) for r in rec["memory"]), key=lambda m: m["created_at"])}


# ---------------------------------------------------------------------- 调用与代理
def _calls(store, who: str, started: set[int]) -> list[dict]:
    ours = org.query(store, writer=who, trust="platform")
    ends = {o["payload"].get("receipt_id"): o for o in ours if o["kind"] == "call.finished"}
    begun = [o for o in ours if o["obs_id"] in started]
    # 宿主的钩子另报的同一次调用：补上是哪个代理
    told = {(o["host"], o["call_id"]): o for s in {o["host_session"] for o in begun if o["host_session"]}
            for o in org.query(store, trust="observed", host_session=s) if o["call_id"] and o["agent_instance"]}
    out = []
    for o in begun:
        end = ends.get(o["payload"].get("receipt_id"))
        who = told.get((o["host"], o["call_id"])) if not o["agent_instance"] else o
        p = o["payload"] | (end["payload"] if end else {})
        out.append({"at": p.get("started_at") or o["recorded_at"], "ended_at": p.get("ended_at"), "ms": p.get("duration_ms"),
                    "tool": o["tool"], "outcome": end["outcome"] if end else None, "open": end is None,
                    "run_id": (end or o)["run_id"], "host": o["host"], "client": o["host_client"], "version": o["host_version"],
                    "host_session": o["host_session"], "agent": who["agent_instance"] if who else None}
                   | {k: p.get(k) for k in ("ref", "comparison_id", "memory_id", "project_id", "artifact_id", "error_type", "model")})
    return out


def _agents(store, calls: list[dict]) -> list[dict]:
    """这一段里的代理：有调用的，加上同一个宿主会话里观测到、没有调用过平台的。宿主没有报的合成一行“未知”。"""
    rows: dict = {}
    for c in calls:
        key = (c["host"], c["host_session"], c["agent"])
        r = rows.setdefault(key, {"host": c["host"], "client": c["client"], "version": c["version"], "host_session": c["host_session"],
                                  "agent": c["agent"], "type": None, "parent": None, "parent_status": "unknown", "calls": 0, "model": c["model"]})
        r["calls"] += 1
    for host, session in {(c["host"], c["host_session"]) for c in calls if c["host"] and c["host_session"]}:
        for a in org.agents(store, host, session):
            if a["agent_instance_status"] != "known":
                continue
            r = rows.setdefault((host, session, a["agent_instance"]), {
                "host": host, "client": None, "version": None, "host_session": session, "agent": a["agent_instance"], "calls": 0, "model": None})
            r |= {"type": a["agent_type"], "parent": a["parent_instance"], "parent_status": a["parent_instance_status"]}
    return list(rows.values())


# ---------------------------------------------------------------------- 运行、对照、研究记忆
@lru_cache(maxsize=1)
def _capabilities() -> dict[str, str]:
    return {c["id"]: c["name_zh"] for s in catalog.taxonomy()["stages"] for c in s["capabilities"]}


def _run(store, run_id: str) -> dict:
    r, names = store.run(run_id), _capabilities()
    result = r.get("result") or {}
    latest = {n["node"]: n for n in store.node_runs(run_id)}
    nodes = []
    for n in (r.get("spec") or {}).get("nodes") or []:
        algo = store.algorithm(n["op"].partition("@")[0]) or {}
        capability = (algo.get("manifest") or {}).get("capability") or ""
        done = latest.get(n["id"]) or {}
        nodes.append({"id": n["id"], "op": n["op"].partition("@")[0], "name": names.get(capability, ""), "capability": capability,
                      "config": n.get("config") or {}, "status": done.get("status"), "cached": bool(done.get("cache_hit")),
                      "started_at": done.get("started_at"), "ended_at": done.get("ended_at")})
    media, protocol = [], None
    for name, aid in (result.get("outputs") or {}).items():
        a = store.artifact(aid)
        if a and a["kind"] == "EvaluationReport":
            protocol = (a.get("summary") or {}).get("task_status") or protocol       # 评测协议定了没有：draft 或 frozen
        if a and a["visibility"] == "public" and (a["media_type"] or "").startswith(("video/", "image/")):
            media.append({"artifact_id": aid, "name": name, "media_type": a["media_type"]})
    return {k: r.get(k) for k in ("run_id", "title", "status", "created_at", "started_at", "ended_at", "progress", "current_node")} | {
        "nodes": nodes, "media": media, "protocol": protocol, "evidence_kind": r.get("evidence_kind"),
        "failure": (result.get("failure") or {}).get("message"),
        "metrics": {k: v for k, v in (result.get("metrics") or {}).items() if "/" not in k and isinstance(v, (int, float))},
        "units": {k: v for k, v in (result.get("metric_units") or {}).items() if "/" not in k}}


def _comparison(store, cid: str) -> dict:
    c = store.comparison(cid)
    rep = store.read_json(c["report_artifact"]) if store.verify_artifact(c["report_artifact"])[0] else {}
    return {"comparison_id": cid, "created_at": c["created_at"], "valid": bool(c["valid"]), "verdict": c["summary"].get("verdict"),
            "run_a": c["runs"][0], "run_b": c["runs"][1], "interventions": rep.get("interventions") or [],
            "diffs": [d | {f"{x}_name": n for x in "ab" if (n := _asset_name(store, d[x]))}
                      for d in rep.get("diffs") or [] if d["path"] in (rep.get("interventions") or [])],
            "undeclared": [d["path"] for d in rep.get("undeclared_diffs") or []],
            "metrics": [{k: m.get(k) for k in ("metric", "a", "b", "delta", "unit")}
                        | {k: m["paired"][k] for k in ("n", "ci95", "sample", "strength", "scope") if k in (m.get("paired") or {})}
                        for rows in (rep.get("sections") or {}).values() for m in rows]}


def _asset_name(store, value) -> str | None:
    """差异里的产物编号，是登记进来的资产（机器人手、录像）时换成它的名字。"""
    a = store.artifact(value) if isinstance(value, str) else None
    return a["output_name"] if a and a["node"] == "import" else None


def _memory(store, item_id: str) -> dict:
    m = store.memory_item(item_id)
    return {k: m[k] for k in ("item_id", "kind", "title", "body", "status", "created_at")} | {
        "claim": m["links"].get("claim"),
        "history": [{"at": h["at"], "by": h["by"]} | {k: h["change"].get(k) for k in ("op", "from", "to", "note")}
                    | {"comparison_id": (h["change"].get("evidence") or {}).get("comparison_id")} for h in m["history"]]}
