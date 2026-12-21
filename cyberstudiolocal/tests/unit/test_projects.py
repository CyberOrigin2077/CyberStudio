"""研究项目（M1-7）：始终可选；修订与关联只追加；一个会话建的，另一个会话能接着做；归属不进运行规格、缓存键与对照。"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import get_args

import pytest

from cyberstudio import projects, runner
from cyberstudio.agent.tools import MAX_RESULT_CHARS, ProjectUpdateArgs, call_tool
from cyberstudio.cli import main
from cyberstudio.config import ROLES, Principal
from cyberstudio.ids import canon_json, digest, utcnow
from cyberstudio.ops.external import PROTOCOL_KINDS
from cyberstudio.schemas import RECORD_SCHEMAS, SCHEMAS, ResearchProject
from cyberstudio.security import PermissionDenied, allowed
from cyberstudio.service import Cyber
from cyberstudio.store import Store, migrations
from tests.conftest import fixture_b

EVAL = Path(__file__).resolve().parents[2] / "fixtures/manifests/builtin_fake_eval.json"
TABLES = ("research_projects", "research_project_revisions", "research_links")


def quick(seed=0, **config):
    """几毫秒就跑完的运行。"""
    return {"schema_version": "RunSpec.v1", "title": f"探测集 {seed}", "seed": seed, "nodes": [
        {"id": "probes", "op": "builtin.probe.design", "config": {"template": "fixture-linear-v1"} | config}]}


def rejected():
    return quick(set="没有这一种")


def experiment():
    """2 个 arm × 2 个种子，展开 4 次运行。"""
    return {"schema_version": "ExperimentSpec.v1", "title": "换一套探测", "kind": "physics", "hypothesis": "x", "base": quick(),
            "arms": [{"name": "a", "role": "control"}, {"name": "b", "overrides": {"probes.config.set": "holdout"}}],
            "interventions": ["probes.config.set"], "seeds": [0, 1]}


def count(env, *tables):
    return [env.store.q1(f"SELECT COUNT(*) n FROM {t}")["n"] for t in tables]


def ids(rows):
    return {r["run_id"] for r in rows}


@pytest.fixture()
def pid(env):
    return env.svc(session="a").create_project("低预算辨识", "3 次探测以内把留出误差降到 0.01 以下")["project_id"]


# ---------------------------------------------------------------------- 内容与修订
def test_projects_are_optional_and_start_at_revision_one(env):
    a = env.svc(session="a")
    assert a.projects() == []
    p = a.create_project("  低预算\n辨识 ", "把留出误差降下来\n", "先试主动探测")
    assert (p["title"], p["goal"], p["notes"], p["revision"]) == ("低预算 辨识", "把留出误差降下来", "先试主动探测", 1)
    assert count(env, *TABLES) == [1, 1, 0]
    row, rev = env.store.q1("SELECT * FROM research_projects"), env.store.q1("SELECT * FROM research_project_revisions")
    assert (row["project_id"], row["created_by"], row["session"]) == (p["project_id"], "researcher@a", "a")
    assert (rev["by"], rev["session"], rev["reason"]) == ("researcher@a", "a", "新建")
    doc = json.loads(rev["doc_json"])
    assert ResearchProject.model_validate(doc).model_dump(mode="json") == doc and rev["doc_sha"] == digest(doc)
    got = a.projects()
    assert [(x["project_id"], x["title"], x["created_by"], x["runs"], x["memory"]) for x in got] == [
        (p["project_id"], "低预算 辨识", "researcher@a", 0, 0)]


@pytest.mark.parametrize("title, goal, notes, word", [("", "g", "", "title"), ("t", " \n", "", "goal"), (None, None, None, "title"),
                                                      ("t" * 121, "g", "", "title"), ("t", "g" * 1001, "", "goal"),
                                                      ("t", "g", "n" * 3001, "notes")])
def test_bad_content_is_refused(env, title, goal, notes, word):
    with pytest.raises(ValueError, match=word):
        env.svc().create_project(title, goal, notes)
    assert count(env, *TABLES) == [0, 0, 0]


def test_a_revision_changes_only_what_is_given_and_keeps_the_old_one(env, pid):
    a = env.svc(session="a")
    p = a.revise_project(pid, base_revision=1, reason=" 目标定得太松 ", goal="降到 0.005 以下")
    assert (p["revision"], p["goal"], p["title"], p["reason"]) == (2, "降到 0.005 以下", "低预算辨识", "目标定得太松")
    a.revise_project(pid, base_revision=2, reason="写下约束", notes="只用 3 次探测")
    a.revise_project(pid, base_revision=3, reason="约束取消了", notes="", title="辨识")
    old = a.project(pid, revision=1)
    assert (old["goal"], old["notes"], old["revision"], old["latest_revision"]) == ("3 次探测以内把留出误差降到 0.01 以下", "", 1, 4)
    assert "runs" not in old, "点名看旧版，只给那一版的内容"
    assert a.project(pid, revision=3)["notes"] == "只用 3 次探测"
    now = a.project(pid)
    assert (now["title"], now["goal"], now["notes"], now["revision"]) == ("辨识", "降到 0.005 以下", "", 4)
    h = now["revisions"]
    assert h["total"] == 4 and [(x["revision"], x["reason"], x.get("changed")) for x in h["items"]] == [
        (4, "约束取消了", ["title", "notes"]), (3, "写下约束", ["notes"]), (2, "目标定得太松", ["goal"]), (1, "新建", None)]
    for bad in (0, -1, 5):
        with pytest.raises(KeyError, match="最新的是第 4 版"):
            a.project(pid, revision=bad)


@pytest.mark.parametrize("base, reason, word", [(1, "改", "第 1 版上改的"), (3, "改", "第 3 版上改的"), (None, "改", "没有说明"),
                                                (2, "", "理由"), (2, "  \n", "理由"), (2, None, "理由")])
def test_bad_revisions_are_refused_and_told_which_is_latest(env, pid, base, reason, word):
    env.svc(session="b").revise_project(pid, base_revision=1, reason="先改一次", notes="b 写的")
    with pytest.raises(ValueError) as e:
        env.svc(session="a").revise_project(pid, base_revision=base, reason=reason, notes="a 写的")
    assert word in str(e.value) and "最新的是第 2 版" in str(e.value)
    assert count(env, "research_project_revisions") == [2] and env.svc().project(pid)["notes"] == "b 写的"


def test_a_revision_without_changes_is_refused(env, pid):
    with pytest.raises(ValueError, match="没有要改的"):
        env.svc().revise_project(pid, base_revision=1, reason="改", title="低预算辨识 ")
    with pytest.raises(ValueError, match="goal"):
        env.svc().revise_project(pid, base_revision=1, reason="改", goal="")
    assert count(env, "research_project_revisions") == [1]


def race(env, do, n=6):
    """n 个会话各开自己的连接，同时做一件事；返回各自的结果或异常。"""
    gate, got = threading.Barrier(n, timeout=60), []

    def one(i):
        svc = Cyber(home=env.home, role="researcher", session=f"s{i}")
        try:
            gate.wait()
            got.append(do(svc))
        except Exception as e:  # noqa: BLE001
            got.append(e)
        finally:
            svc.close()
    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return got


@pytest.fixture()
def slow(monkeypatch):
    """核对完、写进去之前停一会儿：核对与写不在一个事务里的话，几个会话都会以为自己是头一个。"""
    real = projects.utcnow
    monkeypatch.setattr(projects, "utcnow", lambda: (time.sleep(0.1), real())[1])


def test_only_one_of_many_simultaneous_revisions_wins(env, pid, slow):
    got = race(env, lambda s: s.revise_project(pid, base_revision=1, reason="改", goal=f"{s.principal.session} 的目标"))
    won = [x for x in got if isinstance(x, dict)]
    lost = [x for x in got if not isinstance(x, dict)]
    assert len(won) == 1 and len(lost) == 5 and all(isinstance(x, projects.ProjectConflict) and "第 2 版" in str(x) for x in lost), got
    assert count(env, "research_project_revisions") == [2] and env.svc().project(pid)["goal"] == won[0]["goal"]


def test_linking_the_same_thing_at_once_leaves_one_row(env, pid, slow):
    rid = env.svc().run(quick())["run_id"]
    got = race(env, lambda s: s.link_project(pid, "run", rid)["changed"])
    assert sorted(got) == [False] * 5 + [True] and count(env, "research_links") == [1]


# ---------------------------------------------------------------------- 跨会话
def test_another_session_picks_up_where_the_first_left(env, pid):
    a, b = env.svc(session="a"), env.svc(session="b")
    first = a.run(quick(1), project_id=pid)["run_id"]
    hyp = a.memory_add("hypothesis", "主动探测更省", claim={"metric": "model.holdout_rmse_rad", "direction": "decrease"}, project_id=pid)
    # 另一个会话只知道有实验库：找到项目，看清楚，改，接着跑
    found = b.projects()
    assert [(x["project_id"], x["runs"], x["memory"]) for x in found] == [(pid, 1, 1)]
    seen = b.project(pid)
    assert seen["goal"].startswith("3 次探测") and [(r["run_id"], r["by"]) for r in seen["runs"]["items"]] == [(first, "researcher@a")]
    assert seen["memory"]["items"] == [{"item_id": hyp["item_id"], "kind": "hypothesis", "status": "hypothesis", "title": "主动探测更省",
                                        "by": "researcher@a", "claim": "model.holdout_rmse_rad:decrease"}]
    b.revise_project(pid, base_revision=seen["revision"], reason="换人接着做", notes="下一步：跑留出集")
    second = b.run(quick(2), project_id=pid)["run_id"]
    b.link_project(pid, "run", first, unlink=True, reason="种子设错了")
    # 回到第一个会话：看得到对方做的
    now = a.project(pid)
    assert now["notes"] == "下一步：跑留出集" and [x["by"] for x in now["revisions"]["items"]] == ["researcher@b", "researcher@a"]
    assert ids(a.runs(project_id=pid)) == {second}
    assert [(x["ref_id"], x["by"], x["reason"]) for x in now["unlinked"]["items"]] == [(first, "researcher@b", "种子设错了")]


# ---------------------------------------------------------------------- 关联
def test_only_things_that_exist_can_be_linked(env, pid):
    s = env.svc()
    rid = s.run(quick())["run_id"]
    for kind in projects.KINDS:
        with pytest.raises(KeyError, match="没有这个"):
            s.link_project(pid, kind, "没有的")
    with pytest.raises(KeyError, match="没有这个实验"):
        s.link_project(pid, "experiment", rid)
    with pytest.raises(ValueError, match="comparison"):
        s.link_project(pid, "artifact", rid)
    with pytest.raises(KeyError, match="没有这个研究项目"):
        s.link_project("proj-没有", "run", rid)
    assert count(env, "research_links") == [0]


def test_links_are_never_duplicated_or_deleted(env, pid):
    a, b = env.svc(session="a"), env.svc(session="b")
    rid, other = a.run(quick())["run_id"], a.run(quick(1))["run_id"]
    assert a.link_project(pid, "run", rid) == {"project_id": pid, "ref_kind": "run", "ref_id": rid, "linked": True, "changed": True}
    a.revise_project(pid, base_revision=1, reason="改", notes="x")
    assert b.link_project(pid, "run", rid)["changed"] is False and count(env, "research_links") == [1]
    with pytest.raises(ValueError, match="理由"):
        b.link_project(pid, "run", rid, unlink=True, reason=" ")
    with pytest.raises(ValueError, match="没有挂在"):
        b.link_project(pid, "run", other, unlink=True, reason="x")
    assert ids(a.runs(project_id=pid)) == {rid}
    got = b.link_project(pid, "run", rid, unlink=True, reason="跑错了")
    assert (got["linked"], got["changed"]) == (False, True) and a.runs(project_id=pid) == []
    assert b.link_project(pid, "run", rid, unlink=True, reason="再来一次")["changed"] is False
    a.link_project(pid, "run", rid, reason="没有错")
    assert ids(a.runs(project_id=pid)) == {rid} and "unlinked" not in a.project(pid)
    log = env.store.q("SELECT * FROM research_links ORDER BY id")
    assert [(r["op"], r["reason"], r["by"], r["session"], r["project_revision"]) for r in log] == [
        ("link", "", "researcher@a", "a", 1), ("unlink", "跑错了", "researcher@b", "b", 2), ("link", "没有错", "researcher@a", "a", 2)]


def test_one_run_can_belong_to_several_projects(env, pid):
    s = env.svc()
    rid = s.run(quick(), project_id=pid)["run_id"]
    other = s.create_project("另一个", "别的问题")["project_id"]
    s.link_project(other, "run", rid)
    assert ids(s.runs(project_id=pid)) == ids(s.runs(project_id=other)) == {rid}
    time.sleep(0.005)
    s.link_project(pid, "run", rid, unlink=True, reason="只属于另一个")
    assert s.runs(project_id=pid) == [] and ids(s.runs(project_id=other)) == {rid}
    assert [p["project_id"] for p in s.projects()] == [pid, other], "最近有动静的在前"


# ---------------------------------------------------------------------- 做事时带上项目
OPS = {"run": lambda s, r, p: s.run(quick(9), project_id=p), "experiment": lambda s, r, p: s.experiment(experiment(), project_id=p),
       "compare": lambda s, r, p: s.compare(*r, project_id=p), "memory_add": lambda s, r, p: s.memory_add("note", "x", project_id=p)}


@pytest.mark.parametrize("op", OPS)
def test_nothing_is_done_when_the_project_cannot_take_it(env, pid, op):
    """项目不存在、或没有权限往里挂：事情一开始就不做，不是做完了才发现挂不上。"""
    s = env.svc()
    runs = [s.run(quick())["run_id"] for _ in range(2)]
    tables = ("runs", "experiments", "comparisons", "memory_items", "artifacts", "research_links")
    before = count(env, *tables)
    with pytest.raises(KeyError, match="没有这个研究项目"):
        OPS[op](s, runs, "proj-没有")
    with pytest.raises(PermissionDenied) as e:           # 审计角色能提交运行、能写记录，但不能往项目里挂
        OPS[op](env.svc("auditor"), runs, pid)
    assert e.value.action == "project.link" and count(env, *tables) == before


def test_a_run_is_linked_once_submitted(env, pid, monkeypatch):
    s = env.svc()
    rid = s.run(quick(), project_id=pid)["run_id"]
    assert ids(s.runs(project_id=pid)) == {rid}
    # 登记之后、跑起来之前就挂上：执行中途出事也不会漏
    monkeypatch.setattr(runner, "execute", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("断电")))
    with pytest.raises(RuntimeError, match="断电"):
        s.run(quick(1), project_id=pid)
    assert len(s.runs(project_id=pid)) == 2


def test_a_rejected_run_is_not_linked(env, pid):
    s = env.svc()
    out = s.run(rejected(), project_id=pid)
    assert out["status"] == "rejected" and out["run_id"] is None and count(env, "research_links", "runs") == [0, 0]


def test_a_duplicate_links_the_original_run(env, pid):
    s = env.svc()
    first = s.run(quick(), idempotency_key="k")["run_id"]
    again = s.run(quick(), idempotency_key="k", project_id=pid)
    assert again["duplicate"] and again["run_id"] == first and ids(s.runs(project_id=pid)) == {first}
    s.run(quick(), idempotency_key="k", project_id=pid)
    assert count(env, "research_links", "runs") == [1, 1]


def test_an_experiment_brings_its_runs(env, pid):
    s = env.svc()
    eid = s.experiment(experiment(), project_id=pid)["experiment_id"]
    rows = env.store.q("SELECT ref_kind, ref_id FROM research_links")
    assert [tuple(r) for r in rows] == [("experiment", eid)], "展开的运行不逐个写关联行"
    runs = s.runs(project_id=pid)
    assert len(runs) == 4 and {r["experiment_id"] for r in runs} == {eid}
    assert s.runs(status="failed", project_id=pid) == [] and len(s.runs(status="succeeded", project_id=pid)) == 4
    p = s.project(pid)
    assert p["runs"]["total"] == 4 and s.projects()[0]["runs"] == 4
    x = p["experiments"]["items"][0]
    assert (x["experiment_id"], x["status"], x["runs"], x["valid_pairs"]) == (eid, "complete", {"succeeded": 4}, {"b": 2})
    assert env.store.artifact(x["report_artifact"])["kind"] == "ExperimentReport"
    # 随实验算进来的运行不能单独取消：取消那个实验，单独挂过的留下
    one = runs[0]["run_id"]
    with pytest.raises(ValueError, match=eid):
        s.link_project(pid, "run", one, unlink=True, reason="不要这一个")
    s.link_project(pid, "run", one)
    assert len(s.runs(project_id=pid)) == 4, "不重复算"
    s.link_project(pid, "experiment", eid, unlink=True, reason="换了做法")
    assert ids(s.runs(project_id=pid)) == {one}


def test_an_experiment_is_linked_before_its_runs_start(env, pid, monkeypatch):
    monkeypatch.setattr(runner, "execute", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("断电")))
    with pytest.raises(RuntimeError, match="断电"):
        env.svc().experiment(experiment(), project_id=pid)
    assert env.svc().project(pid)["experiments"]["total"] == 1 and len(env.svc().runs(project_id=pid)) == 4


def test_experiments_are_linked_without_running_but_not_when_rejected(env, pid):
    s = env.svc()
    s.experiment(experiment(), run=False, project_id=pid)
    assert s.project(pid)["runs"]["by_status"] == {"submitted": 4}
    out = s.experiment(experiment() | {"base": rejected()}, project_id=pid)
    assert out["status"] == "rejected" and s.project(pid)["experiments"]["total"] == 1


def test_comparisons_and_memory_are_linked(env, pid):
    s = env.svc()
    a, b = (s.run(quick(n))["run_id"] for n in (0, 1))
    good = s.compare(a, b, interventions=["seed"], project_id=pid)
    bad = s.compare(a, b, project_id=pid)
    assert s.compare(a, b, record=False, project_id=pid)["valid"] is False, "不登记的对照没有编号，不用挂"
    note = s.memory_add("finding", "挂上的", project_id=pid)
    s.memory_add("finding", "没挂的")
    p = s.project(pid)
    assert p["comparisons"]["by_status"] == {"invalid": 1, "valid": 1}
    assert [(x["comparison_id"], x["valid"], x["runs"]) for x in p["comparisons"]["items"]] == [
        (bad["comparison_id"], False, [a, b]), (good["comparison_id"], True, [a, b])]
    assert p["runs"]["total"] == 0, "比较过的运行不会自己算进项目"
    assert [m["item_id"] for m in s.memory(project_id=pid)] == [note["item_id"]] and s.memory(kind="note", project_id=pid) == []
    assert len(s.memory()) == 2


def test_listing_by_project_is_not_cut_off_by_newer_unrelated_records(env, pid):
    s = env.svc()
    rid = s.run(quick(), project_id=pid)["run_id"]
    s.run(quick(1))
    assert ids(s.runs(limit=1, project_id=pid)) == {rid} and s.runs(status="failed", project_id=pid) == []
    old = s.memory_add("note", "早先记的", project_id=pid)
    for i in range(330):           # 研究记忆一次最多列 300 条
        s.memory_add("note", f"后来的 {i}")
    assert [m["item_id"] for m in s.memory(project_id=pid)] == [old["item_id"]]
    for listed in (s.runs, s.memory):
        with pytest.raises(KeyError, match="没有这个研究项目"):
            listed(project_id="proj-没有")


# ---------------------------------------------------------------------- 归属只在关联表里
def test_membership_stays_out_of_specs_locks_cache_keys_and_comparisons(env, pid):
    s, spec = env.svc(), fixture_b(control_eval=False)
    plain = s.run(spec)["run_id"]
    other = s.create_project("另一个", "别的问题")["project_id"]
    with_project = s.run(spec, project_id=pid)["run_id"]
    s.link_project(other, "run", with_project)
    a, b = (env.store.run(r) for r in (plain, with_project))
    assert a["spec_sha"] == b["spec_sha"] and a["spec"] == b["spec"] and a["lock"] == b["lock"]
    na, nb = ({n["node"]: n for n in env.store.node_runs(r)} for r in (plain, with_project))
    assert "probes" in {n for n, x in nb.items() if x["cache_hit"]}, "带了项目，照样命中不带项目时的缓存"
    keys = {n: (x["cache_key"], nb[n]["cache_key"]) for n, x in na.items() if nb[n]["cache_hit"]}
    assert keys and all(x == y for x, y in keys.values())
    plans = [{n["id"]: n.get("cache_key") for n in r["plan"]["nodes"]} for r in (a, b)]
    assert plans[0] == plans[1]
    rep = s.compare(plain, with_project, project_id=pid)
    assert rep["valid"] and rep["diffs"] == [] and rep["condition_mismatch"] == []
    # 除了研究项目自己的表，实验库里哪儿都没有项目的编号
    for (table,) in env.store.q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        if table not in TABLES:
            assert not [r for r in env.store.q(f'SELECT * FROM "{table}"') if pid in repr(tuple(r))], table
    files = [f for d in ("runs", "assets") for f in (env.home / d).rglob("*") if f.is_file()]
    assert len(files) > 20 and not [f for f in files if pid.encode() in f.read_bytes()]


# ---------------------------------------------------------------------- 权限
def test_viewers_can_look_but_not_touch(env, pid):
    v = env.svc("viewer")
    assert v.projects()[0]["project_id"] == pid and v.project(pid)["title"] == "低预算辨识"
    before = count(env, *TABLES)
    for action, do in (("project.create", lambda: v.create_project("t", "g")),
                       ("project.revise", lambda: v.revise_project(pid, base_revision=1, reason="改", goal="g")),
                       ("project.link", lambda: v.link_project(pid, "run", "x"))):
        with pytest.raises(PermissionDenied) as e:
            do()
        row = env.store.access_log(limit=1, denied_only=True)[0]
        assert e.value.action == row["action"] == action and row["role"] == "viewer"
    assert count(env, *TABLES) == before


def test_who_may_write(env, pid):
    for action in ("project.create", "project.revise", "project.link"):
        assert {r for r in ROLES if allowed(Principal(role=r, authenticated=True), action)} == {"researcher", "platform", "owner"}
    plat = env.svc("platform")
    assert plat.revise_project(pid, base_revision=1, reason="定了预算", notes="3 次")["by"] == "platform@test"
    assert plat.create_project("平台的", "x")["revision"] == 1


# ---------------------------------------------------------------------- 看一个项目
@pytest.fixture()
def studied(env, pid):
    """做过一轮的项目：两次评测、一份有效的对照、得出结论的假设与还没有结论的假设、一次失败的运行。"""
    plat, s = env.svc("platform"), env.svc(session="a")
    assert plat.register(json.loads(EVAL.read_text()), base_dir=EVAL.parent)["ok"]
    plat.set_runtime_env("testenv", sys.executable)

    def evaluate(**config):
        return s.run({"schema_version": "RunSpec.v1", "title": f"评测 {config}", "nodes": [
            {"id": "eval", "op": "builtin.test.fake-eval", "config": config}]}, project_id=pid)["run_id"]
    base, better = evaluate(), evaluate(effect=3.0, spread=0.5)
    c = s.compare(base, better, interventions=["eval.config.effect", "eval.config.spread"], project_id=pid)
    h = s.memory_add("hypothesis", "改动有用", claim={"metric": "control.score_mean", "direction": "increase"}, project_id=pid)
    s.memory_status(h["item_id"], "supported", evidence={"comparison_id": c["comparison_id"]})
    s.memory_add("note", "随手记的", project_id=pid)
    pending = s.memory_add("hypothesis", "还没验", claim={"metric": "control.score_mean", "direction": "decrease"}, project_id=pid)
    failed = evaluate(mode="no_schema")
    return {"base": base, "better": better, "failed": failed, "comparison": c, "supported": h["item_id"], "pending": pending["item_id"]}


def test_the_summary_is_enough_to_go_on(env, pid, studied):
    p = env.svc(session="b").project(pid)
    assert p["runs"]["total"] == 3 and p["runs"]["by_status"] == {"failed": 1, "succeeded": 2}
    runs = {r["run_id"]: r for r in p["runs"]["items"]}
    assert [r["run_id"] for r in p["runs"]["items"]] == [studied["failed"], studied["better"], studied["base"]]
    assert runs[studied["better"]]["metrics"] == {"control.score_mean": 14.75} and runs[studied["better"]]["evidence_kind"] == "sim"
    assert runs[studied["better"]]["title"].startswith("评测") and runs[studied["better"]]["by"] == "researcher@a"
    assert "schema_version" in runs[studied["failed"]]["failure"] and "metrics" not in runs[studied["failed"]]
    c = p["comparisons"]["items"][0]
    assert c["valid"] is True and "invalidated" not in c and c["report_artifact"] == studied["comparison"]["artifact_id"]
    mem = {m["item_id"]: m for m in p["memory"]["items"]}
    assert p["memory"]["by_status"] == {"hypothesis": 1, "observed": 1, "supported": 1}
    assert [m["kind"] for m in p["memory"]["items"]] == ["hypothesis", "hypothesis", "note"], "假设排在前面"
    done, todo = mem[studied["supported"]], mem[studied["pending"]]
    assert (done["status"], done["evidence"], done["claim"]) == ("supported", studied["comparison"]["comparison_id"],
                                                                 "control.score_mean:increase")
    assert todo["status"] == "hypothesis" and "evidence" not in todo
    assert not any("evidence_status" in m for m in mem.values()) and "untraceable" not in c, "依据都好好的就不多说"
    assert p["experiments"] == {"total": 0, "by_status": {}, "items": []} and "unlinked" not in p


def test_evidence_that_was_invalidated_later_is_marked(env, pid, studied):
    out = env.store.run(studied["base"])["result"]["outputs"]["eval.evaluation"]
    env.svc("platform").invalidate(out, "评测写错了")
    p = env.svc(session="b").project(pid)
    c = p["comparisons"]["items"][0]
    assert c["valid"] is True and c["invalidated"] is True
    m = next(m for m in p["memory"]["items"] if m["item_id"] == studied["supported"])
    assert m["status"] == "supported" and m["evidence_status"] == {"status": "needs_review", "label": "待复核"}, "结论不改，另外标明"


def test_old_evidence_that_cannot_be_traced_is_marked(env, pid, studied):
    """报告没有登记上游（M1 之前的）：对照与结论都标不可追溯。"""
    with env.store.tx() as c:
        c.execute("DELETE FROM lineage WHERE child=?", (studied["comparison"]["artifact_id"],))
    p = env.svc(session="b").project(pid)
    assert p["comparisons"]["items"][0]["untraceable"] is True
    m = next(m for m in p["memory"]["items"] if m["item_id"] == studied["supported"])
    assert m["status"] == "supported" and m["evidence_status"]["label"] == "不可追溯"


def test_runs_that_have_not_finished_come_first(env, pid):
    s = env.svc()
    waiting = s.experiment(experiment(), run=False)["runs"][0]["run_id"]
    s.link_project(pid, "run", waiting)
    for n in range(3):
        s.run(quick(n), project_id=pid)
    p = s.project(pid, limit=1)
    assert [r["run_id"] for r in p["runs"]["items"]] == [waiting] and p["runs"]["total"] == 4


def test_key_metrics_put_the_claimed_ones_first():
    m = {"eval/control.success_rate": 1.0, "score/control.success_rate": 0.5, "score/control.lag_ms": 3.0, "control.lag_ms": 3.0,
         "model.rmse": 0.123456789, "cost.hidden_probes": 5, "x.ok": True, "control.zeta": 1.0}
    assert list(projects._key_metrics(m, set(), n=9)) == ["control.lag_ms", "control.zeta", "eval/control.success_rate",
                                                          "score/control.success_rate", "model.rmse", "cost.hidden_probes", "x.ok"]
    got = projects._key_metrics(m, {"model.rmse", "control.success_rate"}, n=3)
    assert got == {"eval/control.success_rate": 1.0, "score/control.success_rate": 0.5, "model.rmse": 0.12346}


def test_the_summary_always_fits_one_tool_result(env):
    """挂得再多、写得再长，也是摘要加总数，不会长到被工具截断成半截。"""
    s = env.svc(session="claude-code")
    who = s.principal
    pid = s.create_project("题" * 120, "目" * 1000, "备" * 3000)["project_id"]
    for i in range(1, 12):
        s.revise_project(pid, base_revision=i, reason="理由" * 100, title=f"{i}" + "题" * 110)

    def insert(table, **row):
        with env.store.tx() as c:
            c.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
    for i in range(12):
        now, name = utcnow(), {k: f"{k}-20261210-000000-{i:06d}" for k in projects.KINDS}
        insert("runs", run_id=name["run"], title="运行" * 100, status="failed", spec_json="{}", spec_sha="x", principal=who.name,
               created_at=now, experiment_id=name["experiment"], evidence_kind="sim+fixture", result_json=canon_json(
                   {"metrics": {f"control.some_long_metric_name_{j}": 0.1234567890123 for j in range(9)},
                    "failure": {"category": "op_error", "message": "错误" * 300}}))
        insert("experiments", experiment_id=name["experiment"], title="实验" * 100, status="complete", created_at=now,
               summary_json=canon_json({"arms": [{"arm": f"arm-{k}", "valid_pairs": 3} for k in range(4)]}))
        insert("comparisons", comparison_id=name["comparison"], runs_json=canon_json([name["run"]] * 2), valid=0, created_at=now,
               summary_json=canon_json({"verdict": "无效" * 200}))
        insert("memory_items", item_id=name["memory"], kind="hypothesis", title="假设" * 100, status="supported", principal=who.name,
               created_at=now, updated_at=now, tags_json="[]", links_json=canon_json(
                   {"claim": {"metric": "control.some_long_metric_name_3", "direction": "increase"},
                    "evidence": [{"comparison_id": name["comparison"]}]}))
        for kind, ref in name.items():
            s.link_project(pid, kind, ref)
        if i % 3 == 0:
            s.link_project(pid, "memory", name["memory"], unlink=True, reason="理由" * 100)
    assert len(json.dumps(s.project(pid), ensure_ascii=False)) > MAX_RESULT_CHARS, "这个项目确实太长，才测得出来"
    out = call_tool(s, "project_describe", {"project_id": pid})["result"]
    assert "truncated" not in out and len(json.dumps(out, ensure_ascii=False)) <= MAX_RESULT_CHARS
    assert (out["goal"], out["notes"]) == ("目" * 1000, "备" * 3000), "目标与备注给全"
    assert {k: out[k]["total"] for k in ("revisions", "runs", "experiments", "comparisons", "memory", "unlinked")} == {
        "revisions": 12, "runs": 12, "experiments": 12, "comparisons": 12, "memory": 8, "unlinked": 4}
    assert all(out[k]["items"] for k in ("revisions", "runs", "experiments", "comparisons", "memory", "unlinked"))


# ---------------------------------------------------------------------- 工具、命令行与结构定义
def test_tools_explain_what_is_missing(env, pid):
    s = env.svc()

    def fail(word, **args):
        out = call_tool(s, "project_update", args)
        assert not out["ok"] and word in json.dumps(out["error"], ensure_ascii=False), out
    fail("goal", action="create", title="t")
    fail("project_id", action="revise", base_revision=1, reason="改", goal="g")
    fail("最新的是第 1 版", action="revise", project_id=pid, reason="改", goal="g")
    fail("理由", action="revise", project_id=pid, base_revision=1, goal="g")
    fail("ref_kind", action="link", project_id=pid, ref_kind="run")
    fail("没有这个运行", action="link", project_id=pid, ref_kind="run", ref_id="run-没有")
    fail("action", action="delete", project_id=pid)
    assert call_tool(s, "project_describe", {"project_id": "proj-没有"})["error"]["type"] == "invalid"
    assert call_tool(s, "run_list", {"project_id": "proj-没有"})["error"]["type"] == "invalid"
    assert count(env, *TABLES) == [1, 1, 0]
    kinds = get_args(get_args(ProjectUpdateArgs.model_fields["ref_kind"].annotation)[0])
    assert kinds == tuple(projects.KINDS), "工具认得的类别与平台的一致"


def test_command_line_from_start_to_finish(env, tmp_path, capsys):
    def cyber(*argv, rc=0, session="cli", raw=False):
        capsys.readouterr()
        try:
            main(["--home", str(env.home), "--session", session, *([] if raw else ["--json"]), *argv])
            got = 0
        except SystemExit as e:
            got = e.code
        out = capsys.readouterr()
        assert got == rc, (argv, out.err)
        return out.err if rc else (out.out if raw else json.loads(out.out))

    def spec(name, doc):
        f = tmp_path / f"{name}.json"
        f.write_text(json.dumps(doc))
        return str(f)
    assert cyber("project", "list") == []
    pid = cyber("project", "create", "命令行的项目", "--goal", "走一遍")["project_id"]
    a = cyber("run", spec("a", quick()), "--project", pid)["run_id"]
    b = cyber("run", spec("b", quick(1)), "--project", pid)["run_id"]
    loose = cyber("run", spec("c", quick(2)))["run_id"]
    eid = cyber("experiment", "run", spec("e", experiment()), "--project", pid)["experiment_id"]
    cid = cyber("compare", a, b, "--interventions", "seed", "--project", pid)["comparison_id"]
    mid = cyber("memory", "add", "finding", "记一条", "--project", pid)["item_id"]
    cyber("memory", "add", "finding", "没挂的")
    # 换一个会话，按项目列出
    other = {"session": "next"}
    runs = cyber("runs", "--project", pid, **other)
    assert len(runs) == 6 and {a, b} <= ids(runs) and loose not in ids(runs) and len(cyber("runs")) == 7
    assert [m["item_id"] for m in cyber("memory", "list", "--project", pid, **other)] == [mid]
    p = cyber("project", "show", pid, **other)
    assert (p["experiments"]["items"][0]["experiment_id"], p["comparisons"]["items"][0]["comparison_id"]) == (eid, cid)
    assert [len(p[k]["items"]) for k in ("runs", "revisions")] == [6, 1]
    assert len(cyber("project", "show", pid, "--limit", "2")["runs"]["items"]) == 2
    # 修订：要在最新的一版上改，要写理由
    cyber("project", "revise", pid, "--base-revision", "1", "--reason", "补上备注", "--notes", "跑过一轮了", **other)
    for args in (["--base-revision", "1", "--reason", "x"], ["--reason", "x"], ["--base-revision", "2"]):
        assert "最新的是第 2 版" in cyber("project", "revise", pid, *args, "--goal", "g", rc=2)
    assert cyber("project", "show", pid, "--revision", "1")["notes"] == "" and cyber("project", "show", pid)["notes"] == "跑过一轮了"
    # 事后补挂与取消
    assert cyber("project", "link", pid, "run", loose)["changed"] is True
    assert cyber("project", "link", pid, "run", loose, "--unlink", "--reason", "挂错了")["linked"] is False
    # 给人看的写法
    text = cyber("project", "show", pid, raw=True)
    assert all(x in text for x in ("第 2 版", "跑过一轮了", a, eid, cid, mid, loose, "挂错了", "有效")), text
    assert pid in cyber("project", "list", raw=True) and "走一遍" in cyber("project", "show", pid, "--revision", "1", raw=True)
    for args in (["revise"], ["link", pid], ["link", pid, "run"], ["show"], ["show", "proj-没有"], ["link", pid, "run", "run-没有"]):
        cyber("project", *args, rc=2)
    assert "--project" in cyber("experiment", "list", "--project", pid, rc=2), "不支持的用法说清楚，不悄悄列出全部"
    cyber("run", spec("a", quick()), "--project", "proj-没有", rc=2)
    assert "project.create" in cyber("--as", "viewer", "project", "create", "x", "--goal", "y", rc=3)


def test_the_schema_is_exported_but_is_not_an_adapter_protocol(tmp_path, capsys):
    main(["schema", "export", "--out", str(tmp_path)])
    doc = json.loads((tmp_path / "ResearchProject.v1.json").read_text())
    assert set(doc["properties"]) == {"schema_version", "title", "goal", "notes"} and doc["additionalProperties"] is False
    assert {f.stem for f in tmp_path.iterdir()} == set(SCHEMAS) | set(RECORD_SCHEMAS) and str(len(SCHEMAS) + len(RECORD_SCHEMAS)) in capsys.readouterr().out
    assert not set(RECORD_SCHEMAS) & set(SCHEMAS) and "ResearchProject" not in PROTOCOL_KINDS


# ---------------------------------------------------------------------- 迁移
def test_the_migration_only_adds_its_tables(tmp_path, monkeypatch):
    every = list(migrations.MIGRATIONS)
    at = [m.name for m in every].index("research_projects")
    assert every[at].compat == 3
    monkeypatch.setattr(migrations, "MIGRATIONS", every[:at])
    Store(tmp_path).close()
    monkeypatch.setattr(migrations, "MIGRATIONS", every[:at + 1])
    rep = migrations.rehearse(tmp_path / "cyber.db")
    assert rep["problems"] == [] and rep["changed_tables"] == {t: [None, 0] for t in TABLES} | {"schema_migrations": [at, at + 1]}
