"""研究项目（可选）：一项要接着做一段时间的研究，目标与做过的事放在一起，换会话、换宿主都能接着做。

- 内容（ResearchProject.v1）只有标题、目标与备注。假设与结论不另存一份：假设是挂在项目下的研究记忆（带预先登记的主张），
  结论是这些条目的状态。
- 三张表都只追加：项目；内容的修订，编号最大的一行是现在的内容；关联，挂上与取消各记一行，一样东西以最后一行为准。
- 归属只在关联表里：运行规格、运行锁、缓存键与对照里都没有项目。一次运行可以属于几个项目，也可以事后再挂。
- 挂上一个实验，它展开的运行就都算在项目里，不逐个记。
"""
from __future__ import annotations

import json
from typing import Callable, NamedTuple

from .config import Principal
from .ids import canon_json, digest, new_id, utcnow
from .memory import EVIDENCE_REQUIRED, evidence_status
from .schemas import ResearchProject
from .security import check
from .store import check_record

FIELDS = ("title", "goal", "notes")
SHOWN = 8               # 看一个项目时，每一类最多列几条


class Kind(NamedTuple):
    """能挂到项目下的一类东西。"""
    name: str
    table: str
    id: str             # 编号在哪一列
    status: str         # 按什么归类计数
    order: str          # 列出来的次序


KINDS = {
    "run": Kind("运行", "runs", "run_id", "status", "status IN ('submitted', 'running') DESC, created_at DESC"),   # 没跑完的在前
    "experiment": Kind("实验", "experiments", "experiment_id", "status", "created_at DESC"),
    "comparison": Kind("对照", "comparisons", "comparison_id", "CASE WHEN valid THEN 'valid' ELSE 'invalid' END",
                       "created_at DESC"),
    "memory": Kind("研究记忆", "memory_items", "item_id", "status", "kind='hypothesis' DESC, updated_at DESC"),    # 假设在前
}

# 每样东西的最后一行；前面两个参数是项目与类别
_LAST = ("FROM research_links l WHERE project_id=? AND ref_kind=? AND NOT EXISTS (SELECT 1 FROM research_links x WHERE "
         "x.project_id=l.project_id AND x.ref_kind=l.ref_kind AND x.ref_id=l.ref_id AND x.id>l.id)")
_LINKED = f"SELECT ref_id {_LAST} AND op='link'"


class ProjectConflict(ValueError):
    """不是在最新的一版上改的。"""


# ---------------------------------------------------------------------- 内容与修订
def _revisions(store, pid: str) -> list:
    rows = store.q("SELECT * FROM research_project_revisions WHERE project_id=? ORDER BY revision", (pid,))
    if not rows:
        raise KeyError(f"没有这个研究项目：{pid}")
    return rows


def _doc(title: str, goal: str, notes: str) -> dict:
    doc = {"schema_version": "ResearchProject.v1", "title": " ".join((title or "").split()), "goal": (goal or "").strip(),
           "notes": (notes or "").strip()}
    check_record(ResearchProject, doc, "研究项目")
    return doc


def _add_revision(c, principal: Principal, pid: str, number: int, doc: dict, reason: str) -> None:
    c.execute("INSERT INTO research_project_revisions(project_id,revision,doc_json,doc_sha,reason,by,session,at) "
              "VALUES(?,?,?,?,?,?,?,?)", (pid, number, canon_json(doc), digest(doc), reason, principal.name,
                                          principal.session, utcnow()))


def create(store, principal: Principal, title: str, goal: str, notes: str = "") -> dict:
    check(store, principal, "project.create")
    doc, pid = _doc(title, goal, notes), new_id("proj")
    with store.tx() as c:
        c.execute("INSERT INTO research_projects(project_id,created_at,created_by,session) VALUES(?,?,?,?)",
                  (pid, utcnow(), principal.name, principal.session))
        _add_revision(c, principal, pid, 1, doc, "新建")
    return get(store, pid)


def revise(store, principal: Principal, pid: str, *, base_revision: int | None, reason: str, title: str | None = None,
           goal: str | None = None, notes: str | None = None) -> dict:
    """改项目的内容，存成新的一版；没给的字段不变。要写理由，要在最新的一版上改：别的会话先改过就拒绝，不互相覆盖。"""
    check(store, principal, "project.revise", pid)
    reason = (reason or "").strip()
    with store.tx() as c:
        cur = _revisions(store, pid)[-1]
        n, old = cur["revision"], json.loads(cur["doc_json"])
        if base_revision != n:
            on = "没有说明是在第几版上改的" if base_revision is None else f"你是在第 {base_revision} 版上改的"
            raise ProjectConflict(f"项目 {pid} 现在最新的是第 {n} 版（{cur['by']}：{cur['reason']}），{on}。先看最新的内容，再改")
        if not reason:
            raise ValueError(f"改研究项目要写明理由（项目 {pid} 现在最新的是第 {n} 版）")
        doc = _doc(*(old[k] if v is None else v for k, v in zip(FIELDS, (title, goal, notes))))
        if doc == old:
            raise ValueError(f"内容和第 {n} 版一样，没有要改的")
        _add_revision(c, principal, pid, n + 1, doc, reason)
    return get(store, pid)


def get(store, pid: str, revision: int | None = None) -> dict:
    """项目的内容：现在的一版，或点名的旧版。"""
    rows = _revisions(store, pid)
    number = len(rows) if revision is None else revision
    if not 1 <= number <= len(rows):
        raise KeyError(f"项目 {pid} 没有第 {number} 版，最新的是第 {len(rows)} 版")
    r = rows[number - 1]
    doc = json.loads(r["doc_json"])
    return {"project_id": pid} | {k: doc[k] for k in FIELDS} | {"revision": number, "latest_revision": len(rows),
                                                                "at": r["at"], "by": r["by"], "reason": r["reason"]}


# ---------------------------------------------------------------------- 关联
def check_linkable(store, principal: Principal, pid: str) -> None:
    """带着项目编号做别的事之前先核对：有权往项目里挂、项目存在。不然事情做完了才发现挂不上。"""
    check(store, principal, "project.link", pid)
    _revisions(store, pid)


def link(store, principal: Principal, pid: str, ref_kind: str, ref_id: str, *, reason: str = "", unlink: bool = False) -> dict:
    """把一样已经存在的东西挂到项目下，或者取消（要写理由）。都只追加一行；已经挂着的再挂、取消过的再取消，什么也不记。"""
    check(store, principal, "project.link", pid)
    kind, reason = KINDS.get(ref_kind), (reason or "").strip()
    if kind is None:
        raise ValueError(f"能挂到项目下的是 {'、'.join(KINDS)}，没有 {ref_kind!r}")
    with store.tx() as c:
        number = _revisions(store, pid)[-1]["revision"]
        row = store.q1(f"SELECT * FROM {kind.table} WHERE {kind.id}=?", (ref_id,))
        if row is None:
            raise KeyError(f"没有这个{kind.name}：{ref_id}")
        last = store.q1("SELECT op FROM research_links WHERE project_id=? AND ref_kind=? AND ref_id=? ORDER BY id DESC LIMIT 1",
                        (pid, ref_kind, ref_id))
        if unlink:
            if ref_kind == "run" and store.q1(f"{_LINKED} AND ref_id=?", (pid, "experiment", row["experiment_id"])):
                raise ValueError(f"运行 {ref_id} 是随实验 {row['experiment_id']} 算在项目里的，不能单独取消：要取消就取消那个实验")
            if last is None:
                raise ValueError(f"{kind.name} {ref_id} 没有挂在项目 {pid} 下")
            if not reason:
                raise ValueError("取消关联要写明理由")
        op = "unlink" if unlink else "link"
        changed = op != (last["op"] if last else "unlink")
        if changed:
            c.execute("INSERT INTO research_links(project_id,ref_kind,ref_id,op,reason,project_revision,by,session,at) "
                      "VALUES(?,?,?,?,?,?,?,?,?)", (pid, ref_kind, ref_id, op, reason, number, principal.name,
                                                    principal.session, utcnow()))
    return {"project_id": pid, "ref_kind": ref_kind, "ref_id": ref_id, "linked": not unlink, "changed": changed}


def within(store, pid: str, ref_kind: str) -> tuple[str, list]:
    """“挂在这个项目下”写成 SQL 条件与参数，给 store.runs、store.memory 用。没有这个项目就报错，不当成什么都没挂。"""
    _revisions(store, pid)
    col = KINDS[ref_kind].id
    if ref_kind == "run":            # 挂着的实验展开的运行也算
        return f"{col} IN ({_LINKED}) OR experiment_id IN ({_LINKED})", [pid, "run", pid, "experiment"]
    return f"{col} IN ({_LINKED})", [pid, ref_kind]


# ---------------------------------------------------------------------- 看
def listing(store) -> list[dict]:
    """全部项目，最近有动静的在前。"""
    rows = store.q("SELECT p.*, MAX(a.at) active_at FROM research_projects p JOIN (SELECT project_id, at FROM "
                   "research_project_revisions UNION ALL SELECT project_id, at FROM research_links) a USING(project_id) "
                   "GROUP BY project_id ORDER BY active_at DESC, p.rowid DESC")
    out = []
    for r in rows:
        p = get(store, r["project_id"])
        counts = {name: _section(store, r["project_id"], k, 0)["total"]
                  for name, k in zip(("runs", "experiments", "comparisons", "memory"), KINDS)}
        out.append({k: p[k] for k in ("project_id", "title", "goal", "revision")}
                   | {k: r[k] for k in ("created_by", "created_at", "active_at")} | counts)
    return out


def describe(store, pid: str, limit: int = SHOWN) -> dict:
    """一个项目现在的样子，够新的会话接着做：目标与备注、改过几版，挂着的运行、实验、对照与研究记忆各有多少、最要紧的几条。
    只给摘要（指标取 5 位有效数字），细节用编号去查。"""
    p = get(store, pid)
    cond, args = within(store, pid, "memory")
    claimed = {_short(r["m"]) for r in store.q(
        f"SELECT json_extract(links_json, '$.claim.metric') m FROM memory_items WHERE {cond}", args) if r["m"]}
    gone = [dict(r) for k in KINDS for r in store.q(
        f"SELECT ref_kind, ref_id, reason, by, at {_LAST} AND op='unlink'", (pid, k))]
    out = {k: p[k] for k in ("project_id", *FIELDS, "revision")} | {
        "revisions": _history(store, pid, limit),
        "runs": _section(store, pid, "run", limit, lambda r: _run(r, claimed)),
        "experiments": _section(store, pid, "experiment", limit, lambda r: _experiment(store, r)),
        "comparisons": _section(store, pid, "comparison", limit, lambda r: _comparison(store, r)),
        "memory": _section(store, pid, "memory", limit, lambda r: _item(store, r))}
    if gone:
        gone.sort(key=lambda r: r["at"], reverse=True)
        out["unlinked"] = {"total": len(gone), "items": [r | {"reason": _cut(r["reason"])} for r in gone[:limit]]}
    return out


def _cut(text, n: int = 80) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[:n - 1] + "…"


def _short(metric: str) -> str:
    """指标名去掉节点前缀：score/control.rmse_rad → control.rmse_rad。"""
    return metric.split("/", 1)[-1]


def _history(store, pid: str, limit: int) -> dict:
    rows, items, old = _revisions(store, pid), [], None
    for r in rows:
        doc = json.loads(r["doc_json"])
        items.append({"revision": r["revision"], "at": r["at"], "by": r["by"], "reason": _cut(r["reason"])}
                     | ({"changed": [k for k in FIELDS if doc[k] != old[k]]} if old else {}))
        old = doc
    return {"total": len(rows), "items": items[::-1][:limit]}


def _section(store, pid: str, ref_kind: str, limit: int, brief: Callable | None = None) -> dict:
    """挂着的一类东西：总数、各状态的数目，与前几条。"""
    k = KINDS[ref_kind]
    cond, args = within(store, pid, ref_kind)
    counts = {r["s"]: r["n"] for r in store.q(
        f"SELECT {k.status} s, COUNT(*) n FROM {k.table} WHERE {cond} GROUP BY s ORDER BY s", args)}
    rows = store.q(f"SELECT * FROM {k.table} WHERE {cond} ORDER BY {k.order}, rowid DESC LIMIT ?", [*args, limit]) if limit else []
    return {"total": sum(counts.values()), "by_status": counts, "items": [brief(r) for r in rows]}


def _key_metrics(metrics: dict, claimed: set[str], n: int = 5) -> dict:
    """一次运行最要紧的几个指标：项目里的假设主张过的在前，其余按最终表现、模型、成本的次序。几个节点都有的同名指标，带节点前缀列出。"""
    order = ("control.", "model.", "cost.")
    plain = {k for k in metrics if "/" not in k}

    def rank(key):
        s = _short(key)
        return s not in claimed, next((i for i, p in enumerate(order) if s.startswith(p)), len(order)), key
    keys = sorted((k for k in metrics if k in plain or _short(k) not in plain), key=rank)[:n]
    return {k: float(f"{metrics[k]:.5g}") if isinstance(metrics[k], float) else metrics[k] for k in keys}


def _run(r, claimed: set[str]) -> dict:
    res = json.loads(r["result_json"] or "{}")
    out = {"run_id": r["run_id"], "title": _cut(r["title"], 60), "status": r["status"], "created_at": r["created_at"],
           "by": r["principal"]}
    if r["experiment_id"]:
        out["experiment_id"] = r["experiment_id"]
    if res.get("metrics"):
        out |= {"metrics": _key_metrics(res["metrics"], claimed), "evidence_kind": r["evidence_kind"]}
    if f := res.get("failure"):
        out["failure"] = _cut(f"{f.get('category')}：{f.get('message')}", 100)
    return out


def _experiment(store, r) -> dict:
    runs = store.q("SELECT status, COUNT(*) n FROM runs WHERE experiment_id=? GROUP BY status", (r["experiment_id"],))
    arms = json.loads(r["summary_json"] or "{}").get("arms") or []
    return {"experiment_id": r["experiment_id"], "title": _cut(r["title"], 60), "status": r["status"],
            "runs": {x["status"]: x["n"] for x in runs}, "valid_pairs": {a["arm"]: a["valid_pairs"] for a in arms}} | _report(store, r)


def _comparison(store, r) -> dict:
    verdict = json.loads(r["summary_json"] or "{}").get("verdict")
    return {"comparison_id": r["comparison_id"], "runs": json.loads(r["runs_json"] or "[]"), "valid": bool(r["valid"]),
            "verdict": _cut(verdict)} | _report(store, r)


def _report(store, r) -> dict:
    """报告产物的编号；它依据的产物后来被作废了，或者没有登记上游、作废了也传不到它，都要说出来。"""
    aid = r["report_artifact"]
    if not aid:
        return {}
    bad = any(x["type"] == "invalidated" for x in store.staleness(aid))
    return {"report_artifact": aid} | ({"invalidated": True} if bad else {}) | ({} if store.parents(aid) else {"untraceable": True})


def _item(store, r) -> dict:
    links = json.loads(r["links_json"] or "{}")
    out = {"item_id": r["item_id"], "kind": r["kind"], "status": r["status"], "title": _cut(r["title"]), "by": r["principal"]}
    if c := links.get("claim"):
        out["claim"] = f"{c['metric']}:{c['direction']}"
    if r["status"] in EVIDENCE_REQUIRED and links.get("evidence"):       # 结论依据的是最后记下的那一条
        last = links["evidence"][-1]
        out["evidence"] = last.get("comparison_id") or last.get("experiment_id")
    st = evidence_status(store, {"item_id": r["item_id"], "links": links})
    if st and st["status"] != "valid":            # 结论照旧，依据后来出了问题：接着做的会话要先看到
        out["evidence_status"] = {k: st[k] for k in ("status", "label")}
    return out
