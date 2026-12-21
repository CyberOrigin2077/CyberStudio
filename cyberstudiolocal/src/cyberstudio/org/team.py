"""研究团队的协作记录：委派与回报（docs/TARGET_ARCHITECTURE.md 第 6 节“边界上的约定”）。

宿主（Claude Code、Codex）生成与运行代理，平台不运行代理。主代理在生成一个专业子代理之前调用 team_delegate，把返回的委派编号
写进给子代理的指令；子代理用 team_view 读自己的委派，做完用 team_report 回报。平台在这两个边界上核对：

- 引用要真实：依据、证据里的运行、对照、产物、研究记忆、回报，实验库里都要有；平台外的文件由平台算摘要，找不到的如实标“缺失”。
- 往下只能收紧：预算每一项不超过上级还没分出去的（超了就按剩下的给，并在返回里说明）；may 只减不加，must_not 只加不减；
  不变条件（invariants）自动继承，下级去不掉；委派深度按预算的 depth 逐层减。
- 角色要在名册里：模板、或这次现场定义的临时角色；上级的委派策略允许才行。

只追加，没有改与删。这里记的是宿主报的协作，不是授权：调用平台工具时的身份仍是会话级的研究者（mcp_server.py）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import ValidationError

from ..config import Principal
from ..ids import canon_json, digest, new_id, utcnow
from ..schemas import AgentReport, Delegation, field_errors
from ..security import check
from . import roles as roster

USER = "user"
BUDGET_KEYS = ("runs", "cpu_minutes", "gpu_hours", "tool_calls", "tokens", "wall_minutes")
LESSONS_IN_BRIEF = 6                 # 委派说明里附几条经验卡片：多了就是在替子代理读材料
DEFAULT_DEPTH = 2


class TeamError(ValueError):
    pass


def _parse(model, doc: dict, what: str):
    try:
        return model.model_validate(doc).model_dump(mode="json")
    except ValidationError as e:
        bad = "；".join(f"{x['field']}：{x['message']}" for x in field_errors(e)[:8])
        raise TeamError(f"{what}不合格：{bad}") from None


def _project(store, pid: str) -> None:
    if not pid or not store.q1("SELECT 1 FROM research_projects WHERE project_id=?", (pid,)):
        raise TeamError(f"没有这个研究项目：{pid}。团队的委派与回报挂在研究项目下：先用 project_update 建一个")


# ---------------------------------------------------------------------- 引用核对
def _exists(store, ref: str) -> bool:
    if ref.startswith("dlg-"):
        return bool(store.q1("SELECT 1 FROM team_delegations WHERE delegation_id=?", (ref,)))
    if ref.startswith("rpt-"):
        return bool(store.q1("SELECT 1 FROM team_reports WHERE report_id=?", (ref,)))
    if ref.startswith("agt-"):
        return bool(store.q1("SELECT 1 FROM team_agents WHERE instance_id=?", (ref,)))
    if ref.startswith("run-"):
        return store.run(ref) is not None
    if ref.startswith("cmp-"):
        return store.comparison(ref) is not None
    if ref.startswith("mem-"):
        return store.memory_item(ref) is not None
    if ref.startswith("exp-"):
        return store.experiment(ref) is not None
    return store.artifact(ref) is not None


def _check_refs(store, refs, what: str) -> None:
    bad = [r for r in refs if not _exists(store, r)]
    if bad:
        raise TeamError(f"{what}里有实验库里找不到的编号：{'、'.join(bad[:8])}。只引用工具返回过的编号")


def _files(paths: list[str]) -> list[dict]:
    """平台外的文件：登记时算摘要与大小，以后内容变了看得出来；找不到的记“缺失”，不拒绝。"""
    out = []
    for p in paths:
        f = Path(p).expanduser()
        if f.is_file():
            h = hashlib.sha256()
            with f.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            out.append({"path": p, "sha256": h.hexdigest(), "bytes": f.stat().st_size})
        elif f.is_dir():
            out.append({"path": p, "kind": "dir", "files": sum(1 for x in f.rglob("*") if x.is_file())})
        else:
            out.append({"path": p, "missing": True})
    return out


# ---------------------------------------------------------------------- 实例与委派的现状
def _agent(store, iid: str) -> dict:
    r = store.q1("SELECT * FROM team_agents WHERE instance_id=?", (iid,))
    if not r:
        raise TeamError(f"没有这个代理实例：{iid}")
    return dict(r)


def _delegations_to(store, iid: str) -> list[dict]:
    return [dict(r) | {"doc": json.loads(r["doc_json"])}
            for r in store.q("SELECT * FROM team_delegations WHERE to_instance=? ORDER BY at, rowid", (iid,))]


def _first(store, iid: str) -> dict:
    """生出这个实例的那次委派：它的预算、权限与不变条件。"""
    rows = _delegations_to(store, iid)
    if not rows:
        raise TeamError(f"代理实例 {iid} 没有委派记录")
    return rows[0]


def _given(store, iid: str, exclude=()) -> list[dict]:
    """一个实例委派出去、还占着预算的：被后来的委派声明替代了的不算。"""
    docs = {r["delegation_id"]: json.loads(r["doc_json"]) for r in store.q("SELECT delegation_id, doc_json FROM team_delegations WHERE from_instance=?", (iid,))}
    gone = {x for d in docs.values() for x in d.get("replaces") or []} | set(exclude)
    return [d for k, d in docs.items() if k not in gone]


def _remaining(store, iid: str, exclude=()) -> dict:
    """一个实例还没分给下级的预算：自己的减去已经委派出去的（exclude：这次要替代掉的委派，不算）。"""
    got = [d["doc"]["budget"] for d in _delegations_to(store, iid)]      # 接着给同一个实例派的任务，预算累加（不只算第一次的）
    if not got:
        raise TeamError(f"代理实例 {iid} 没有委派记录")
    mine = {k: (None if all(b.get(k) is None for b in got) else sum(b.get(k) or 0 for b in got)) for k in BUDGET_KEYS}
    mine["depth"] = got[-1].get("depth")
    out = {}
    for k in BUDGET_KEYS:
        if mine.get(k) is None:
            out[k] = None
        else:
            out[k] = mine[k] - sum((d["budget"].get(k) or 0) for d in _given(store, iid, exclude))
    out["depth"] = mine.get("depth")
    return out


def _last_report(store, iid: str) -> dict | None:
    r = store.q1("SELECT * FROM team_reports WHERE instance_id=? ORDER BY at DESC, rowid DESC LIMIT 1", (iid,))
    return dict(r) | {"doc": json.loads(r["doc_json"])} if r else None


# ---------------------------------------------------------------------- 委派
def delegate(store, principal: Principal, project_id: str, doc: dict, *, from_instance: str = USER,
             define_role: dict | None = None, to_instance: str | None = None) -> dict:
    """记一次委派，需要时生出新的代理实例。返回委派编号与实例编号：主代理把委派编号写进给子代理的指令。"""
    check(store, principal, "team.write", f"project:{project_id}")
    _project(store, project_id)
    d = _parse(Delegation, doc, "委派")
    notes: list[str] = []
    parent = None if from_instance == USER else _agent(store, from_instance)
    if parent and parent["project_id"] != project_id:
        raise TeamError(f"{from_instance} 属于项目 {parent['project_id']}，不能在 {project_id} 里委派")
    p_role = roster.get(store, parent["role_id"])["doc"] if parent else None
    if define_role is not None:
        if p_role and not p_role["delegation_policy"]["may_define_temporary"]:
            raise TeamError(f"{p_role['role']} 的委派策略不许现场定义临时角色：交回委派它的代理，或用名册里的角色")
        dr = dict(define_role)
        if dr.get("role") != d["role"]:
            raise TeamError("define_role.role 要和委派的 role 一样")
        dr.setdefault("parent_roles", [p_role["role"]] if p_role else [USER])
        roster.define(store, principal, dr, project_id=project_id)
        notes.append(f"现场定义了临时角色 {d['role']}")
    role = roster.get(store, d["role"])
    rdoc = role["doc"]
    if role["status"] == "retired":
        raise TeamError(f"角色 {d['role']} 已经停用")
    if p_role:                                                   # 上级的委派策略
        pol = p_role["delegation_policy"]
        ok = "*" in pol["may_delegate_to"] or d["role"] in pol["may_delegate_to"] or (
            role["status"] in ("temporary", "candidate") and pol["may_define_temporary"])
        if not ok:
            raise TeamError(f"{p_role['role']} 的委派策略不许委派给 {d['role']}（允许：{'、'.join(pol['may_delegate_to']) or '无'}）")
    want = rdoc.get("parent_roles") or []
    who = p_role["role"] if p_role else USER
    if want and who not in want and "*" not in want:
        raise TeamError(f"角色 {d['role']} 只接受 {'、'.join(want)} 的委派，{who} 不在其中")
    for old in d["replaces"]:
        r = store.q1("SELECT from_instance FROM team_delegations WHERE delegation_id=?", (old,))
        if not r or r["from_instance"] != from_instance:
            raise TeamError(f"replaces 只能写同一个上级（{from_instance}）发过的委派：{old}")
    _check_refs(store, d["based_on"], "依据（based_on）")
    _check_refs(store, d["lessons_considered"], "查过的经验（lessons_considered）")
    for x in d["lessons_considered"]:
        if not x.startswith("mem-"):
            raise TeamError(f"lessons_considered 只写研究记忆的编号：{x}")

    # 预算：没写的取角色的默认值；超过上级剩下的，按剩下的给
    budget = {k: (d["budget"].get(k) if d["budget"].get(k) is not None else rdoc["resource_budget"].get(k)) for k in BUDGET_KEYS}
    if parent:
        left = _remaining(store, parent["instance_id"], d["replaces"])
        for k in BUDGET_KEYS:
            if budget[k] is None:
                continue
            if left[k] is None:
                notes.append(f"上级没有 {k} 的预算，这一项不给")
                budget[k] = None
            elif budget[k] > left[k]:
                notes.append(f"{k} 要 {budget[k]:g}，上级只剩 {max(left[k], 0):g}，按剩下的给")
                budget[k] = max(left[k], 0)
        p_depth = left["depth"] if left["depth"] is not None else DEFAULT_DEPTH
        if p_depth <= 0:
            raise TeamError(f"{from_instance} 的委派深度已经用完，不能再往下委派：自己做，或交回上级")
        depth = min(d["budget"].get("depth") if d["budget"].get("depth") is not None else rdoc["delegation_policy"]["max_depth"],
                    p_depth - 1)
    else:
        depth = d["budget"].get("depth") if d["budget"].get("depth") is not None else max(rdoc["delegation_policy"]["max_depth"], 0)
    budget["depth"] = depth

    # 权限与不变条件：往下只能收紧
    perm = d["permissions"] or rdoc["permissions"]
    if parent:
        p_first = _first(store, parent["instance_id"])["doc"]
        p_perm = p_first["permissions"] or p_role["permissions"]
        if p_perm["may"]:
            extra = [x for x in perm["may"] if x not in p_perm["may"]]
            if extra:
                notes.append(f"上级没有的权限不往下给：{'、'.join(extra)}")
            perm = {"may": [x for x in perm["may"] if x in p_perm["may"]], "must_not": perm["must_not"]}
        perm["must_not"] = list(dict.fromkeys([*p_perm["must_not"], *perm["must_not"]]))
        inherited = p_first["invariants"]
    else:
        inherited = []
    invariants = list(dict.fromkeys([*inherited, *d["invariants"]]))
    d |= {"budget": budget, "permissions": perm, "invariants": invariants}

    now = utcnow()
    with store.tx() as c:
        if to_instance:
            a = _agent(store, to_instance)
            if a["role_id"] != d["role"] or a["parent_instance"] != from_instance:
                raise TeamError(f"{to_instance} 是 {a['parent_instance']} 委派的 {a['role_id']}：只能由它的上级接着给它委派同一个角色的任务")
            iid = to_instance
        else:
            iid = new_id("agt")
            c.execute("INSERT INTO team_agents(instance_id,project_id,role_id,role_version,role_sha,role_status,parent_instance,depth,"
                      "created_at,created_by,session) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (iid, project_id, d["role"], role["version"], role["sha"], role["status"], from_instance,
                       (parent["depth"] + 1) if parent else 0, now, principal.name, principal.session))
        did = new_id("dlg")
        c.execute("INSERT INTO team_delegations(delegation_id,project_id,from_instance,to_instance,doc_json,doc_sha,at,by,session) "
                  "VALUES(?,?,?,?,?,?,?,?,?)", (did, project_id, from_instance, iid, canon_json(d), digest(d), now, principal.name,
                                                principal.session))
    return {"delegation_id": did, "instance_id": iid, "role": d["role"], "role_status": role["status"],
            "budget": {k: v for k, v in budget.items() if v is not None}, "invariants": invariants, "notes": notes,
            "next": f"把委派编号 {did} 写进给子代理的指令：它先用 team_view 读委派，做完用 team_report 回报"}


# ---------------------------------------------------------------------- 回报
def report(store, principal: Principal, delegation_id: str, doc: dict) -> dict:
    check(store, principal, "team.write", f"delegation:{delegation_id}")
    dl = store.q1("SELECT * FROM team_delegations WHERE delegation_id=?", (delegation_id,))
    if not dl:
        raise TeamError(f"没有这次委派：{delegation_id}")
    r = _parse(AgentReport, doc, "回报")
    ev = r["evidence"]
    for k in ("runs", "comparisons", "artifacts", "memory", "reports"):
        _check_refs(store, ev[k], f"证据 evidence.{k}")
    _check_refs(store, r["new_lessons"], "new_lessons")
    used = [u["item_id"] for u in r["lessons_used"]]
    _check_refs(store, used, "lessons_used")
    if r["hand_back"]:
        roster.get(store, r["hand_back"])
    files = _files(ev["files"])
    budget = json.loads(dl["doc_json"])["budget"]
    over = [f"{k}：用了 {r['compute'][k]:g}，委派给的是 {budget[k]:g}" for k, b in (("runs", "runs"), ("gpu_hours", "gpu_hours"),
                                                                            ("tool_calls", "tool_calls"), ("tokens", "tokens"))
            if r["compute"].get(k) is not None and budget.get(b) is not None and r["compute"][k] > budget[b]]
    rid, now = new_id("rpt"), utcnow()
    with store.tx() as c:
        c.execute("INSERT INTO team_reports(report_id,delegation_id,instance_id,project_id,status,doc_json,doc_sha,files_json,at,by,session) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (rid, delegation_id, dl["to_instance"], dl["project_id"], r["status"], canon_json(r),
                                                    digest(r), canon_json(files), now, principal.name, principal.session))
        for u in r["lessons_used"]:
            c.execute("INSERT INTO lesson_uses(item_id,report_id,project_id,instance_id,verdict,note,at,by) VALUES(?,?,?,?,?,?,?,?)",
                      (u["item_id"], rid, dl["project_id"], dl["to_instance"], u["verdict"], u["note"], now, principal.name))
    out = {"report_id": rid, "delegation_id": delegation_id, "instance_id": dl["to_instance"], "status": r["status"],
           "report_to": dl["from_instance"]}
    if over:
        out["over_budget"] = over
    if missing := [f["path"] for f in files if f.get("missing")]:
        out["missing_files"] = missing
    return out


# ---------------------------------------------------------------------- 给人和代理看
def _short(text: str, n: int = 240) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _role_card(doc: dict) -> dict:
    return {k: doc.get(k) for k in ("role", "title", "summary", "responsibilities", "boundaries", "expected_outputs", "success_criteria",
                                    "failure_conditions", "termination_conditions", "hands_back", "context_policy", "available_skills",
                                    "available_capabilities", "lesson_tags")}


def brief(store, delegation_id: str) -> dict:
    """子代理接手时读的东西：角色、这次的目标与依据、能用的、不许变的、预算、向谁回报、何时算完；附几条相关的经验卡片。"""
    from .. import lessons
    r = store.q1("SELECT * FROM team_delegations WHERE delegation_id=?", (delegation_id,))
    if not r:
        raise TeamError(f"没有这次委派：{delegation_id}")
    d, a = json.loads(r["doc_json"]), _agent(store, r["to_instance"])
    role = roster.get(store, a["role_id"])["doc"]
    chain, at = [], a
    while at["parent_instance"] != USER:
        at = _agent(store, at["parent_instance"])
        chain.append({"instance_id": at["instance_id"], "role": at["role_id"]})
    picked = list(d.get("lessons_considered") or [])
    cards = [lessons.card(store, i) for i in picked[:LESSONS_IN_BRIEF]]
    if len(cards) < LESSONS_IN_BRIEF and role.get("lesson_tags"):
        for m in lessons.search(store, tags=role["lesson_tags"], limit=LESSONS_IN_BRIEF):
            if m["item_id"] not in picked and len(cards) < LESSONS_IN_BRIEF:
                cards.append(m)
    earlier = [{"report_id": x["report_id"], "status": x["status"], "at": x["at"],
                "results": [_short(t, 160) for t in json.loads(x["doc_json"])["results"][:4]]}
               for x in store.q("SELECT * FROM team_reports WHERE instance_id=? ORDER BY at", (a["instance_id"],))]
    return {"delegation_id": delegation_id, "project_id": r["project_id"], "instance_id": a["instance_id"],
            "report_to": r["from_instance"], "chain_above": chain, "role": _role_card(role), "delegation": d,
            "lessons": cards, "your_earlier_reports": earlier,
            "how": "做完调用 team_report（delegation_id 用这一个）。经验卡片只是摘要：要用哪一条，先 memory_search 带 item_id 读全文、核对适用范围"}


def instance(store, iid: str) -> dict:
    a = _agent(store, iid)
    return a | {"delegations": [{"delegation_id": x["delegation_id"], "from": x["from_instance"], "at": x["at"],
                                 "objective": _short(x["doc"]["objective"])} for x in _delegations_to(store, iid)],
                "reports": [{"report_id": x["report_id"], "status": x["status"], "at": x["at"]}
                            for x in store.q("SELECT * FROM team_reports WHERE instance_id=? ORDER BY at", (iid,))],
                "remaining_budget": {k: v for k, v in _remaining(store, iid).items() if v is not None}}


def project_view(store, project_id: str, *, detail: bool = False) -> dict:
    """一个研究项目里的团队：每个实例的角色、上级、深度、最后一次回报；没有回报的标“还没回报”。detail 时带上每次委派与回报的要点。"""
    _project(store, project_id)
    agents = [dict(r) for r in store.q("SELECT * FROM team_agents WHERE project_id=? ORDER BY created_at, rowid", (project_id,))]
    rows = []
    for a in agents:
        last = _last_report(store, a["instance_id"])
        row = {"instance_id": a["instance_id"], "role": a["role_id"], "role_status": a["role_status"], "parent": a["parent_instance"],
               "depth": a["depth"], "created_at": a["created_at"],
               "state": last["status"] if last else "还没回报"}
        if detail:
            row["delegations"] = [{"delegation_id": x["delegation_id"], "from": x["from_instance"], "at": x["at"],
                                   "objective": _short(x["doc"]["objective"], 300), "why": _short(x["doc"]["why"], 200),
                                   "based_on": x["doc"]["based_on"], "rationale": _short(x["doc"]["rationale"], 300),
                                   "invariants": x["doc"]["invariants"][:8], "budget": {k: v for k, v in x["doc"]["budget"].items() if v is not None}}
                                  for x in _delegations_to(store, a["instance_id"])]
            row["reports"] = [_report_row(x) for x in store.q("SELECT * FROM team_reports WHERE instance_id=? ORDER BY at", (a["instance_id"],))]
        rows.append(row)
    uses = [dict(r) for r in store.q("SELECT verdict, COUNT(*) n FROM lesson_uses WHERE project_id=? GROUP BY verdict", (project_id,))]
    return {"project_id": project_id, "agents": rows, "roles_used": sorted({a["role_id"] for a in agents}),
            "lesson_uses": {u["verdict"]: u["n"] for u in uses},
            "note": "这是宿主报来的协作记录：代理由宿主生成与运行，平台核对引用、预算与不变条件；调用工具时的身份仍是会话级的研究者"}


def _report_row(x) -> dict:
    doc = json.loads(x["doc_json"])
    ev = doc["evidence"]
    return {"report_id": x["report_id"], "delegation_id": x["delegation_id"], "status": x["status"], "at": x["at"],
            "work_done": _short(doc["work_done"], 300), "results": [_short(t, 200) for t in doc["results"][:6]],
            "evidence": {k: v for k, v in ev.items() if v}, "compute": {k: v for k, v in doc["compute"].items() if v is not None},
            "uncertainty": [_short(t, 160) for t in doc["uncertainty"][:4]], "next_steps": [_short(t, 160) for t in doc["next_steps"][:4]],
            "hand_back": doc["hand_back"], "lessons_used": doc["lessons_used"], "files": json.loads(x["files_json"])}


def timeline(store, project_id: str) -> list[dict]:
    """按时间排的委派与回报：给人回放一次研究是怎样组织起来的（谁为什么委派了谁、谁回报了什么、下一步依据了哪份回报）。"""
    _project(store, project_id)
    role = {r["instance_id"]: r["role_id"] for r in store.q("SELECT instance_id, role_id FROM team_agents WHERE project_id=?", (project_id,))}
    out = []
    for r in store.q("SELECT * FROM team_delegations WHERE project_id=?", (project_id,)):
        d = json.loads(r["doc_json"])
        out.append({"at": r["at"], "type": "delegation", "id": r["delegation_id"], "from": r["from_instance"],
                    "from_role": role.get(r["from_instance"], USER), "to": r["to_instance"], "to_role": d["role"],
                    "objective": _short(d["objective"], 200), "why": _short(d["why"], 200), "based_on": d["based_on"],
                    "rationale": _short(d["rationale"], 240), "lessons_considered": d["lessons_considered"]})
    for r in store.q("SELECT * FROM team_reports WHERE project_id=?", (project_id,)):
        out.append({"type": "report", "id": r["report_id"], "by": r["instance_id"], "by_role": role.get(r["instance_id"])}
                   | _report_row(r))
    return sorted(out, key=lambda e: (e["at"], e["type"] != "delegation"))
