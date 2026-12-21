"""研究团队的协作契约（org/team.py、org/roles.py）与结构化的研究经验（lessons.py）。

要守住的：委派只能往下收紧（预算、权限、深度），不变条件下级去不掉；引用要在实验库里；现场角色当场能用，晋升要人批准；
经验重复导入不出第二条，改了内容要升版本；用过的经验带着“管不管用”的记录被查到；这些只是宿主报的协作，不是授权。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cyberstudio import lessons
from cyberstudio.agent.tools import call_tool
from cyberstudio.org import roles, team
from cyberstudio.security import PermissionDenied

LEAD = {"role": "lead", "title": "主代理", "summary": "组织研究", "responsibilities": ["拆任务"], "parent_roles": ["user"],
        "expected_outputs": ["结论"], "success_criteria": ["回答了问题"], "termination_conditions": ["预算用完"],
        "permissions": {"may": ["run.cpu", "memory.write", "team.delegate"], "must_not": ["改评测协议"]},
        "resource_budget": {"runs": 10, "gpu_hours": 0, "tool_calls": 200},
        "delegation_policy": {"may_delegate_to": ["diag"], "may_define_temporary": True, "max_depth": 2}, "lesson_tags": ["grasp"]}
DIAG = {"role": "diag", "title": "诊断", "summary": "找最早的失败事件", "responsibilities": ["分析失败轨迹"], "parent_roles": ["lead"],
        "expected_outputs": ["诊断"], "success_criteria": ["找到最早事件"], "termination_conditions": ["找到或证据不足"],
        "permissions": {"may": ["run.cpu"], "must_not": ["改参考"]}, "resource_budget": {"runs": 4},
        "delegation_policy": {"may_delegate_to": [], "may_define_temporary": True, "max_depth": 1}, "lesson_tags": ["grasp"]}
CARD = {"lesson_id": "grasp-before-lift", "version": 1, "title": "先承重离桌，再伸食指入孔", "layer": "case",
        "source": {"experiment": "f501-new-apollo", "who": "同事 + Codex", "evidence": ["tasks/01_ignite/task.json"],
                   "evidence_kind": "human", "result_type": "人工确认的动作顺序"},
        "applies_to": {"tasks": ["igniter"], "robots": ["apollo-cyberhand"], "scenes": ["F501"]},
        "trigger": "点火枪拿起来了却点不着", "cause_hypothesis": "食指在承重建立前入孔，只碰到护圈",
        "human_judgment": "先用拇指和三指承重", "checks": [{"name": "事件顺序", "how": "承重→离桌→净空→食指入孔", "op": None}],
        "recommended_fix": "只改取枪窗口，保留走近", "boundary": "Apollo + CyberHand、F501 新场景", "validity": "人确认过的顺序，没有策略验证",
        "tags": ["grasp", "igniter"]}


@pytest.fixture()
def lab(env, tmp_path):
    d = tmp_path / "roles"
    d.mkdir()
    for r in (LEAD, DIAG):
        (d / f"{r['role']}.json").write_text(json.dumps(r, ensure_ascii=False))
    (d / "broken.json").write_text("{\"role\": \"broken\"}")
    env.svc("platform").register_roles_dir("test", d)
    svc = env.svc()
    pid = svc.create_project("点火", "点火枪拿起来了为什么点不着")["project_id"]
    return env, svc, pid


def _dlg(role, objective="看一下", **kw):
    return {"role": role, "objective": objective, "why": "需要专门的人"} | kw


def test_roster_lists_templates_and_broken_files(lab):
    env, svc, _ = lab
    rows = {r["role"]: r for r in svc.team_roles()}
    assert rows["lead"]["status"] == rows["diag"]["status"] == "registered"
    assert rows["broken"]["status"] == "broken" and "不合格" in rows["broken"]["error"], "写坏了的定义列出来，不悄悄跳过"
    with pytest.raises(roles.RoleError):
        roles.get(env.store, "broken")


def test_delegation_tightens_budget_permissions_and_inherits_invariants(lab):
    env, svc, pid = lab
    root = svc.team_delegate(pid, _dlg("lead", budget={"runs": 6, "tool_calls": 50}, invariants=["评测协议不变"]))
    assert root["budget"]["runs"] == 6 and root["budget"]["depth"] == 2
    a = svc.team_delegate(pid, _dlg("diag", budget={"runs": 4}, invariants=["已认可的走近阶段不改"],
                                    permissions={"may": ["run.cpu", "run.gpu"], "must_not": []}),
                          from_instance=root["instance_id"])
    assert a["invariants"] == ["评测协议不变", "已认可的走近阶段不改"], "上级的不变条件自动带上"
    b = svc.team_delegate(pid, _dlg("diag", budget={"runs": 4}), from_instance=root["instance_id"])
    assert b["budget"]["runs"] == 2 and any("只剩 2" in n for n in b["notes"]), "超了按剩下的给，并且说出来"
    brief = svc.team_brief(a["delegation_id"])
    perm = brief["delegation"]["permissions"]
    assert perm["may"] == ["run.cpu"] and "改评测协议" in perm["must_not"], "may 只减不加，must_not 只加不减"
    with pytest.raises(team.TeamError, match="不合格"):
        svc.team_delegate(pid, _dlg("diag", permissions={"may": ["提交 CPU 运行"], "must_not": []}), from_instance=root["instance_id"])
    c = svc.team_delegate(pid, _dlg("diag", budget={"runs": 4}, replaces=[b["delegation_id"]]), from_instance=root["instance_id"])
    assert c["budget"]["runs"] == 2, "替代了 b：b 的 2 次还回来，a 的 4 次仍占着"
    more = svc.team_delegate(pid, _dlg("lead", budget={"runs": 3}), to_instance=root["instance_id"])
    d = svc.team_delegate(pid, _dlg("diag", budget={"runs": 3}), from_instance=root["instance_id"])
    assert more["budget"]["runs"] == 3 and d["budget"]["runs"] == 3, "接着派给同一个主代理的任务带来的预算要算上（12/20 研究团队查出）"
    with pytest.raises(team.TeamError, match="同一个上级"):
        svc.team_delegate(pid, _dlg("diag", replaces=[root["delegation_id"]]), from_instance=root["instance_id"])
    assert brief["report_to"] == root["instance_id"] and brief["chain_above"][0]["role"] == "lead"
    assert a["budget"]["depth"] == 1


def test_delegation_policy_depth_and_parent_roles(lab):
    env, svc, pid = lab
    with pytest.raises(team.TeamError, match="只接受"):
        svc.team_delegate(pid, _dlg("diag"))                       # diag 只接受 lead 的委派
    root = svc.team_delegate(pid, _dlg("lead", budget={"depth": 1}))
    d = svc.team_delegate(pid, _dlg("diag"), from_instance=root["instance_id"])
    with pytest.raises(team.TeamError, match="不许委派给|深度"):
        svc.team_delegate(pid, _dlg("lead"), from_instance=d["instance_id"])
    with pytest.raises(team.TeamError, match="找不到"):
        svc.team_delegate(pid, _dlg("diag", based_on=["rpt-nope"]), from_instance=root["instance_id"])
    other = svc.create_project("别的", "别的")["project_id"]
    with pytest.raises(team.TeamError, match="属于项目"):
        svc.team_delegate(other, _dlg("diag"), from_instance=root["instance_id"])


def test_report_checks_refs_hashes_files_and_flags_budget(lab, tmp_path):
    env, svc, pid = lab
    root = svc.team_delegate(pid, _dlg("lead"))
    d = svc.team_delegate(pid, _dlg("diag", budget={"runs": 1}), from_instance=root["instance_id"])
    with pytest.raises(team.TeamError, match="找不到"):
        svc.team_report(d["delegation_id"], {"status": "done", "work_done": "x", "evidence": {"runs": ["run-nope"]}})
    f = tmp_path / "plot.txt"
    f.write_text("曲线")
    item = svc.lesson_record(CARD)["item_id"]
    rep = svc.team_report(d["delegation_id"], {"status": "done", "work_done": "找到了", "results": ["F512 食指先碰护圈"],
                                               "evidence": {"files": [str(f), str(tmp_path / "gone.txt")], "memory": [item]},
                                               "compute": {"runs": 3}, "hand_back": "lead",
                                               "lessons_used": [{"item_id": item, "verdict": "helped", "note": "顺序对上了"}]})
    assert rep["over_budget"] and rep["missing_files"] == [str(tmp_path / "gone.txt")] and rep["report_to"] == root["instance_id"]
    row = env.store.q1("SELECT files_json FROM team_reports WHERE report_id=?", (rep["report_id"],))
    assert json.loads(row["files_json"])[0]["sha256"], "平台外的文件记摘要"
    assert lessons.uses(env.store, item)["counts"] == {"helped": 1}
    view = svc.team_view(pid, detail=True)
    states = {a["role"]: a["state"] for a in view["agents"]}
    assert states == {"lead": "还没回报", "diag": "done"} and view["lesson_uses"] == {"helped": 1}
    events = svc.team_timeline(pid)
    assert [e["type"] for e in events] == ["delegation", "delegation", "report"]


def test_temporary_role_needs_policy_becomes_candidate_and_promotion_needs_a_person(lab):
    env, svc, pid = lab
    tmp = {"role": "trigger-analyst", "title": "扳机分析", "summary": "只看食指与扳机", "responsibilities": ["看接触"],
           "expected_outputs": ["事件表"], "success_criteria": ["给出入孔时刻"], "termination_conditions": ["给出或证据不足"]}
    for title in ("点火 A", "点火 B"):
        p = svc.create_project(title, "x")["project_id"]
        root = svc.team_delegate(p, _dlg("lead"))
        d = svc.team_delegate(p, _dlg("trigger-analyst"), from_instance=root["instance_id"], define_role=tmp)
        assert d["role_status"] == "temporary"
        svc.team_report(d["delegation_id"], {"status": "done", "work_done": "给了"})
    assert {r["role"]: r["status"] for r in svc.team_roles()}["trigger-analyst"] == "candidate"
    with pytest.raises(PermissionDenied):
        svc.team_set_role_status("trigger-analyst", "registered", "两个项目都有效")
    out = env.svc("platform").team_set_role_status("trigger-analyst", "registered", "两个项目都有效：rpt…")
    assert out["status"] == "registered"
    with pytest.raises(roles.RoleError, match="同名|已经有"):
        roles.define(env.store, svc.principal, LEAD | {"status": "temporary"}, project_id=pid)
    # diag 的策略允许现场定义；内容改了同一个版本号不行
    with pytest.raises(roles.RoleError, match="升版本号"):
        roles.define(env.store, svc.principal, tmp | {"summary": "改了"}, project_id=pid)


def test_lessons_dedupe_version_and_search(lab):
    env, svc, pid = lab
    a = svc.lesson_record(CARD)
    again = svc.lesson_record(json.loads(json.dumps(CARD)))
    assert again == {"item_id": a["item_id"], "duplicate": True, "superseded": []}, "同一份经验重复导入不出第二条"
    with pytest.raises(lessons.LessonError, match="升 version"):
        svc.lesson_record(CARD | {"title": "改了标题"})
    v2 = svc.lesson_record(CARD | {"version": 2, "boundary": "只在 F501 新场景验证过的顺序"})
    assert v2["superseded"] == [a["item_id"]] and env.store.memory_item(a["item_id"])["status"] == "superseded"
    svc.lesson_record(CARD | {"lesson_id": "jump", "version": 3})
    with pytest.raises(lessons.LessonError, match="更新的版本"):
        svc.lesson_record(CARD | {"lesson_id": "jump", "version": 2})
    other = svc.lesson_record(CARD | {"lesson_id": "box-grip", "title": "搬盒的握法", "applies_to": {"robots": ["cyberdex"], "tasks": ["box-carry"]},
                                      "tags": ["grasp", "reference-repair"], "trigger": "盒子没托住"})
    assert [c["lesson_id"] for c in svc.lesson_search("点不着")] == ["jump", "grasp-before-lift"] or \
        {c["lesson_id"] for c in svc.lesson_search("点不着")} == {"jump", "grasp-before-lift"}
    assert [c["item_id"] for c in svc.lesson_search(robot="cyberdex")] == [other["item_id"]]
    assert {c["lesson_id"] for c in svc.lesson_search(tags=["grasp"])} == {"grasp-before-lift", "jump", "box-grip"}
    assert svc.lesson_search("完全无关的词") == []
    full = svc.memory_read(a["item_id"])
    assert full["status"] == "superseded" and full["latest_version"] == v2["item_id"]
    assert full["lesson"]["checks"][0]["how"].startswith("承重")
    with pytest.raises(Exception):
        svc.memory_status(v2["item_id"], "supported", None, "导入的经验不是结论")


def test_tools_end_to_end(lab, tmp_path):
    env, svc, pid = lab
    call = lambda name, **a: call_tool(svc, name, a)  # noqa: E731
    roster = call("team_view", roles=True)
    assert roster["ok"] and {r["role"] for r in roster["result"]} >= {"lead", "diag"}
    assert call("team_view", role="diag")["result"]["role"]["responsibilities"] == ["分析失败轨迹"]
    added = call("memory_add", kind="lesson", lesson=CARD)
    assert added["ok"] and added["result"]["duplicate"] is False
    root = call("team_delegate", project_id=pid, delegation=_dlg("lead"))["result"]
    sub = call("team_delegate", project_id=pid, from_instance=root["instance_id"],
               delegation=_dlg("diag", lessons_considered=[added["result"]["item_id"]]))["result"]
    brief = call("team_view", delegation_id=sub["delegation_id"])["result"]
    assert brief["lessons"][0]["lesson_id"] == "grasp-before-lift"
    found = call("memory_search", task="igniter")["result"]
    assert found[0]["kind"] == "lesson" and "checks" in found[0]
    full = call("memory_search", item_id=found[0]["item_id"])["result"]
    assert full["lesson"]["source"]["evidence"] == ["tasks/01_ignite/task.json"]
    bad = call("team_report", delegation_id=sub["delegation_id"], report={"status": "done"})
    assert not bad["ok"] and "work_done" in bad["error"]["message"]
    ok = call("team_report", delegation_id=sub["delegation_id"], report={"status": "done", "work_done": "完成"})
    assert ok["ok"]
    assert call("team_view", project_id=pid, timeline=True)["result"]["events"][-1]["type"] == "report"


def test_export_claude_code_agents(lab, tmp_path):
    env, svc, _ = lab
    files = svc.team_export("claude-code", tmp_path / "agents")
    names = sorted(Path(f).name for f in files)
    assert names == ["diag.md", "lead.md"], "只导出长期的、定义合格的角色"
    text = (tmp_path / "agents" / "diag.md").read_text()
    assert text.startswith("---\nname: diag\n") and "team_view" in text and "team_report" in text and "改参考" in text
    toml = svc.team_export("codex", tmp_path / "codex")
    import tomllib
    doc = tomllib.loads(Path([f for f in toml if f.endswith("diag.toml")][0]).read_text())
    assert doc["name"] == "diag" and "team_report" in doc["developer_instructions"]
    with pytest.raises(roles.RoleError):
        svc.team_export("antigravity", tmp_path / "x")
