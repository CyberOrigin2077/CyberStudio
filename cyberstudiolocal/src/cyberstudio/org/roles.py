"""研究团队的名册：角色模板从哪来、现场定义的角色怎么记、怎样晋升、怎样导出给宿主。

三样东西分开（docs/TARGET_ARCHITECTURE.md 第 6、9 节）：
  角色模板（registered）  长期存在的职业。内容提供方在安装步骤里登记一个目录（roles_dir:<名字>），每个角色一份 <角色>.json；
                          实验库目录下的 roles/ 与环境变量 CYBER_ROLES_PATH 列出的目录也读。经人批准晋升的现场角色也算。
  现场定义的角色（temporary）  某次研究里主代理按问题写出来的角色，记在实验库里（team_roles），当场就能委派。
  代理实例                  某次研究里按角色生成的一个代理（team.py），属于宿主，平台只记它被委派了什么、回报了什么。

现场角色在不同的研究项目里都做成过事（回报 done），才列为候选（candidate）；成为长期角色要人批准（team.promote）。
平台不运行代理：导出只是把模板写成宿主认得的代理文件（现在只有 Claude Code），智能与生命周期仍由宿主管。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import ValidationError

from ..config import Principal
from ..ids import canon_json, digest, utcnow
from ..schemas import RoleTemplate, field_errors
from ..security import check

CANDIDATE_MIN_PROJECTS = 2          # 现场角色在几个不同的研究项目里回报过 done，才算候选


class RoleError(ValueError):
    pass


def _dirs(store) -> list[tuple[str, Path]]:
    out = [(r["key"][len("roles_dir:"):], Path(r["value"]))
           for r in store.q("SELECT key, value FROM meta WHERE key LIKE 'roles_dir:%' ORDER BY key")]
    out.append(("local", Path(store.home) / "roles"))
    out += [("env", Path(p)) for p in (os.environ.get("CYBER_ROLES_PATH") or "").split(os.pathsep) if p]
    return [(src, p) for src, p in out if p.is_dir()]


def parse(doc: dict) -> RoleTemplate:
    try:
        return RoleTemplate.model_validate(doc)
    except ValidationError as e:
        bad = "；".join(f"{x['field']}：{x['message']}" for x in field_errors(e)[:6])
        raise RoleError(f"角色定义不合格：{bad}") from None


def _file_roles(store) -> dict[str, dict]:
    """目录里的角色模板：角色 → 记录。同名的先登记的目录优先；文件写坏了的列出来，不悄悄跳过。"""
    out: dict[str, dict] = {}
    for source, root in _dirs(store):
        for f in sorted(root.glob("*.json")):
            try:
                role = parse(json.loads(f.read_text()))
                rec = {"doc": role.model_dump(mode="json"), "error": None}
            except (RoleError, ValueError) as e:
                rec = {"doc": None, "error": str(e)}
            name = rec["doc"]["role"] if rec["doc"] else f.stem
            if name in out:
                continue
            if rec["doc"] and rec["doc"]["status"] != "registered":
                rec = {"doc": None, "error": "目录里的角色只能是 registered：现场角色记在实验库里"}
            out[name] = rec | {"source": source, "path": str(f)}
    return out


def _db_roles(store) -> dict[str, dict]:
    """实验库里的角色（现场定义的、晋升了的、停用的）：每个角色取最新的版本，状态以变更日志的最后一行为准。"""
    out: dict[str, dict] = {}
    for r in store.q("SELECT * FROM team_roles ORDER BY at, rowid"):
        out[r["role_id"]] = {"doc": json.loads(r["doc_json"]), "version": r["version"], "sha": r["doc_sha"],
                             "project_id": r["project_id"], "defined_by": r["defined_by"], "session": r["session"], "at": r["at"],
                             "status": r["status"], "source": "lab"}
    for r in store.q("SELECT role_id, version, to_status, at FROM team_role_log WHERE op='status' ORDER BY id"):
        if r["role_id"] in out and out[r["role_id"]]["version"] == r["version"]:
            out[r["role_id"]]["status"] = r["to_status"]
    return out


def _usage(store) -> dict[str, dict]:
    """每个角色被委派过几次、在几个项目里、回报 done 的有几个项目。"""
    rows = store.q("SELECT a.role_id, a.project_id, a.instance_id, "
                   "(SELECT status FROM team_reports r WHERE r.instance_id=a.instance_id ORDER BY r.at DESC, r.rowid DESC LIMIT 1) last "
                   "FROM team_agents a")
    out: dict[str, dict] = {}
    for r in rows:
        u = out.setdefault(r["role_id"], {"instances": 0, "projects": set(), "done_projects": set()})
        u["instances"] += 1
        u["projects"].add(r["project_id"])
        if r["last"] == "done":
            u["done_projects"].add(r["project_id"])
    return {k: {"instances": v["instances"], "projects": len(v["projects"]), "done_projects": len(v["done_projects"])}
            for k, v in out.items()}


def roster(store, *, include_retired: bool = False) -> list[dict]:
    """名册：模板与现场角色一起列，各带状态、来源与用过几次。现场角色够了候选条件的，状态显示 candidate。"""
    files, lab, used = _file_roles(store), _db_roles(store), _usage(store)
    rows = []
    for name, rec in files.items():
        if name in lab:                       # 实验库里同名的（晋升后又改过、或停用）以实验库为准
            continue
        if rec["doc"] is None:
            rows.append({"role": name, "status": "broken", "error": rec["error"], "source": rec["source"], "path": rec["path"]})
            continue
        d = rec["doc"]
        rows.append({"role": name, "title": d["title"], "summary": d["summary"], "version": d["version"], "status": "registered",
                     "source": rec["source"], "sha": digest(d), "usage": used.get(name, {"instances": 0, "projects": 0, "done_projects": 0})})
    for name, rec in lab.items():
        d, status = rec["doc"], rec["status"]
        u = used.get(name, {"instances": 0, "projects": 0, "done_projects": 0})
        if status == "temporary" and u["done_projects"] >= CANDIDATE_MIN_PROJECTS:
            status = "candidate"
        if status == "retired" and not include_retired:
            continue
        rows.append({"role": name, "title": d["title"], "summary": d["summary"], "version": rec["version"], "status": status,
                     "source": "lab", "sha": rec["sha"], "defined_in": rec["project_id"], "defined_by": rec["defined_by"], "usage": u})
    return sorted(rows, key=lambda r: (["registered", "candidate", "temporary", "retired", "broken"].index(r["status"]), r["role"]))


def get(store, role: str) -> dict:
    """一个角色的全文与状态：{doc, status, sha, source}。"""
    lab = _db_roles(store)
    if role in lab:
        rec = lab[role]
        status = rec["status"]
        if status == "temporary" and _usage(store).get(role, {}).get("done_projects", 0) >= CANDIDATE_MIN_PROJECTS:
            status = "candidate"
        return {"doc": rec["doc"], "status": status, "sha": rec["sha"], "source": "lab", "version": rec["version"]}
    rec = _file_roles(store).get(role)
    if rec is None:
        raise KeyError(f"名册里没有这个角色：{role}（用 team_view roles=true 查看；没有合适的，可以在委派时现场定义一个临时角色）")
    if rec["doc"] is None:
        raise RoleError(f"角色 {role} 的定义文件 {rec['path']} 不合格：{rec['error']}")
    return {"doc": rec["doc"], "status": "registered", "sha": digest(rec["doc"]), "source": rec["source"],
            "version": rec["doc"]["version"]}


def define(store, principal: Principal, doc: dict, *, project_id: str) -> dict:
    """现场定义一个临时角色，当场就能委派。和名册里已有的角色同名不行；同名同版本、内容一样的重复定义不算错。"""
    check(store, principal, "team.write", f"role:{doc.get('role')}")
    role = parse(doc | {"status": "temporary"}).model_dump(mode="json")
    name, sha = role["role"], digest(role)
    if name in _file_roles(store):
        raise RoleError(f"名册里已经有角色 {name}：直接委派它，或给新角色另起一个名字")
    old = store.q1("SELECT doc_sha FROM team_roles WHERE role_id=? AND version=?", (name, role["version"]))
    if old:
        if old["doc_sha"] != sha:
            raise RoleError(f"临时角色 {name} 的 {role['version']} 版已经有了，内容不同：改了定义就升版本号")
        return get(store, name)
    with store.tx() as c:
        c.execute("INSERT INTO team_roles(role_id,version,status,doc_json,doc_sha,project_id,defined_by,session,at) "
                  "VALUES(?,?,?,?,?,?,?,?,?)", (name, role["version"], "temporary", canon_json(role), sha, project_id,
                                                principal.name, principal.session, utcnow()))
        c.execute("INSERT INTO team_role_log(role_id,version,op,from_status,to_status,reason,by,at) VALUES(?,?,?,?,?,?,?,?)",
                  (name, role["version"], "define", None, "temporary", f"在项目 {project_id} 里现场定义", principal.name, utcnow()))
    return get(store, name)


def set_status(store, principal: Principal, role: str, status: str, reason: str) -> dict:
    """人批准晋升（registered）或停用（retired）一个实验库里的角色。晋升要它确实是候选；理由必填，留在变更日志里。"""
    check(store, principal, "team.promote", f"role:{role}")
    if status not in ("registered", "retired", "temporary"):
        raise RoleError("状态只能改成 registered（晋升）、retired（停用）或 temporary（退回）")
    if not (reason or "").strip():
        raise RoleError("要写理由：依据哪些研究、回报与证据")
    cur = get(store, role)
    if cur["source"] != "lab":
        raise RoleError(f"{role} 是内容提供方带来的模板：改它的文件、升版本号")
    if status == "registered" and cur["status"] != "candidate":
        raise RoleError(f"{role} 现在是 {cur['status']}，还不是候选：要在 {CANDIDATE_MIN_PROJECTS} 个不同的研究项目里回报过 done")
    with store.tx() as c:
        c.execute("INSERT INTO team_role_log(role_id,version,op,from_status,to_status,reason,by,at) VALUES(?,?,?,?,?,?,?,?)",
                  (role, cur["version"], "status", cur["status"], status, reason.strip(), principal.name, utcnow()))
    return get(store, role)


def history(store, role: str) -> list[dict]:
    return [dict(r) for r in store.q("SELECT * FROM team_role_log WHERE role_id=? ORDER BY id", (role,))]


# ---------------------------------------------------------------------- 导出给宿主
def _md_list(title: str, items) -> str:
    items = [x for x in (items or []) if x]
    return f"\n## {title}\n" + "".join(f"- {x}\n" for x in items) if items else ""


def claude_code_agent(doc: dict, *, mcp_server: str = "cyberstudio") -> str:
    """一个角色 → Claude Code 的子代理文件（.claude/agents/<角色>.md）。正文只放这个角色要的东西：协议怎么走写在最前面，
    经验不抄进来（接手时按标签去查，免得过时，也省 token）。"""
    b, p = doc.get("resource_budget") or {}, doc.get("permissions") or {}
    budget = "、".join(f"{k}={v}" for k, v in b.items() if v is not None) or "按委派给的"
    desc = f"{doc['title']}：{doc['summary']}".replace("\n", " ")
    front = "\n".join(["---", f"name: {doc['role']}", f"description: {json.dumps(desc, ensure_ascii=False)}", "---"])
    proto = (f"\n你是 CyberStudio 研究团队里的 **{doc['title']}**。平台的工具在 MCP 服务 `{mcp_server}` 里。\n\n"
             "## 协作协议（每次都照做）\n"
             "1. 委派你的消息里有一个委派编号（dlg-…）。先调用 `team_view`（delegation_id=它），读清楚目标、为什么找你、能用的资源、"
             "**不许改变的条件**、预算、向谁回报、什么时候算完/该停/该求助，以及推荐先看的经验。可按宿主原有权限使用编辑器、终端、编译器和原始实验数据。\n"
             "2. 按经验标签用 `memory_search` 查相关经验，带 item_id 读全文；用之前核对适用范围（任务、机器人、场景是否一致），"
             "旧项目的结论不直接套到新项目上。\n"
             "3. 用实测记录支持结论。可用原生工具开发新方法，也可通过 `capability_search` 找到可用的现有能力；共享计算使用相应授权入口。\n"
             "4. 遇到不归你管的问题，按下面“交回”一节写进回报的 hand_back，由委派你的代理决定，不要越界去改别人的环节。\n"
             "5. 结束前必须调用 `team_report`：做了什么、方法、结果（带数字）、证据（运行、产物、对照、记忆编号）、花费、不确定之处、"
             "下一步建议；用过的每条经验都在 lessons_used 里写明 helped / no_effect / not_applicable / contradicted。\n"
             "6. 你的最终回复给委派你的代理看：先写回报编号，再用几句话说结论与下一步，不要贴大段原始数据。\n")
    body = (front + proto
            + _md_list("职责", doc.get("responsibilities")) + _md_list("不归你管 / 不许做", doc.get("boundaries"))
            + _md_list("需要的输入", doc.get("required_inputs")) + _md_list("可用的能力", doc.get("available_capabilities"))
            + _md_list("可用的技能（skill_read）", doc.get("available_skills"))
            + _md_list("可以做", p.get("may")) + _md_list("不能做", p.get("must_not"))
            + f"\n## 默认预算\n- {budget}\n"
            + _md_list("交出的东西", doc.get("expected_outputs")) + _md_list("成功的标准", doc.get("success_criteria"))
            + _md_list("算失败的情况", doc.get("failure_conditions")) + _md_list("什么时候停", doc.get("termination_conditions"))
            + _md_list("交回", [f"{k} → {v}" for k, v in (doc.get("hands_back") or {}).items()])
            + _md_list("读什么、不读什么", doc.get("context_policy"))
            + _md_list("接手时先查的经验标签", doc.get("lesson_tags")))
    pol = doc.get("delegation_policy") or {}
    if pol.get("may_delegate_to") or pol.get("may_define_temporary"):
        body += ("\n## 往下委派\n"
                 f"- 可以委派给：{'、'.join(pol.get('may_delegate_to') or []) or '（无）'}；"
                 f"{'可以' if pol.get('may_define_temporary') else '不能'}现场定义临时角色；最多再往下 {pol.get('max_depth', 1)} 层。\n"
                 "- 委派之前先 `team_delegate`（from_instance 写你自己的实例编号），把返回的委派编号写进给子代理的消息；"
                 "给它的预算不超过你剩下的，你的不变条件会自动传下去。\n")
    return body


def codex_agent(doc: dict, *, mcp_server: str = "cyberstudio") -> str:
    """一个角色 → Codex 的代理类型文件（.codex/agents/<名>.toml，格式见 12/9 宿主实验）。名字里的 - 换成 _。"""
    body = claude_code_agent(doc, mcp_server=mcp_server).split("---", 2)[2].strip()
    desc = f"{doc['title']}：{doc['summary']}".replace("\n", " ")
    name = doc["role"].replace("-", "_")
    return (f"name = {json.dumps(name)}\ndescription = {json.dumps(desc, ensure_ascii=False)}\n"
            f"developer_instructions = {json.dumps(body, ensure_ascii=False)}\n")


HOSTS = {"claude-code": (".md", claude_code_agent, lambda r: r), "codex": (".toml", codex_agent, lambda r: r.replace("-", "_"))}


def export(store, host: str, out_dir: str | Path, *, roles: list[str] | None = None, mcp_server: str = "cyberstudio") -> list[str]:
    """把名册里的角色写成宿主的代理文件。只写 registered（与点名要的候选）；返回写了哪些文件。
    claude-code：.claude/agents/<角色>.md；codex：.codex/agents/<角色>.toml（角色名里的 - 换成 _）。"""
    if host not in HOSTS:
        raise RoleError(f"现在只能导出给 {'、'.join(HOSTS)}（其他宿主的代理格式没有验证过）：{host}")
    suffix, render, fname = HOSTS[host]
    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    wrote = []
    for r in roster(store):
        if roles is not None and r["role"] not in roles:
            continue
        if roles is None and r["status"] != "registered":
            continue
        if r["status"] == "broken":
            continue
        f = out / f"{fname(r['role'])}{suffix}"
        f.write_text(render(get(store, r["role"])["doc"], mcp_server=mcp_server))
        wrote.append(str(f))
    return wrote
