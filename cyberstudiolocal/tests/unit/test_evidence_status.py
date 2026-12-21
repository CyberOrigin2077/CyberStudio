"""过期与证据有效性：作废一个产物，引用它的对照、实验与研究记忆的结论都看得出来；历史证据只认确定的那一份报告。"""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from cyberstudio import cli, memory, runner
from cyberstudio.agent.mcp_server import Gateway
from cyberstudio.config import resolve_principal
from cyberstudio.memory import MemoryError as MemErr
from cyberstudio.server import Api
from tests.unit.test_formal_provider import MAN, _man, _spec
from tests.unit.test_server import _json, server  # noqa: F401  （夹具）

CLAIM = {"metric": "control.score_mean", "direction": "increase"}
EXPERIMENT = {"title": "x", "kind": "custom", "hypothesis": "x", "base": _spec(), "interventions": ["eval.config.effect"],
              "arms": [{"name": "a", "role": "control"}, {"name": "b", "overrides": {"eval.config.effect": 3.0}}], "seeds": [0, 1]}


def _strip(o, key):
    if isinstance(o, dict):
        return {k: _strip(v, key) for k, v in o.items() if k != key}
    return [_strip(x, key) for x in o] if isinstance(o, list) else o


class Lab:
    """能跑正式评测的实验库（分数由 effect 决定），加上下结论、造旧数据的手段。"""

    def __init__(self, env):
        self.env, self.store, self.plat, self.res = env, env.store, env.svc("platform"), env.svc()
        assert self.plat.register(_man(), base_dir=MAN.parent)["ok"]
        self.plat.set_runtime_env("testenv", sys.executable)

    def compare(self, effect=3.0):
        a, b = (self.res.run(_spec(effect=x))["result"] for x in (0.0, effect))
        c = self.res.compare(a["run_id"], b["run_id"], interventions=["eval.config.effect"])
        return SimpleNamespace(id=c["comparison_id"], report=c["artifact_id"], a=a["outputs"]["eval.evaluation"],
                               b=b["outputs"]["eval.evaluation"])

    def half_failed(self):
        """一个实验只有种子 0 配成：种子 1 的执行环境没登记，运行失败。返回（实验编号, 各次运行, 报告）。"""
        sub = self.res.experiment(EXPERIMENT, run=False)
        eid, runs = sub["experiment_id"], {(r["arm"], r["seed"]): r["run_id"] for r in sub["runs"]}
        for arm in "ab":
            runner.execute(self.store, self.res.principal, runs[arm, 0])
        with self.store.tx() as c:
            c.execute("DELETE FROM meta WHERE key='runtime_env:testenv'")
        for arm in "ab":
            runner.execute(self.store, self.res.principal, runs[arm, 1])
        self.plat.set_runtime_env("testenv", sys.executable)
        return eid, runs, self.res.experiment_report(eid)

    def two_reports(self):
        """一个实验先后两份报告：先只有种子 0 配成，重试之后两个种子都配成。结论依据的是第一份。"""
        eid, runs, first = self.half_failed()
        item = self.conclude(experiment_id=eid)
        for arm in "ab":
            self.res.retry(runs[arm, 1])
        second = self.res.experiment_report(eid)
        assert [a["valid_pairs"] for a in first["arms"] + second["arms"]] == [1, 2]
        out = {k: self.store.run(v)["result"]["outputs"]["eval.evaluation"] for k, v in runs.items()}
        return SimpleNamespace(id=eid, item=item, first=first["artifact_id"], second=second["artifact_id"], out=out)

    def hypothesis(self):
        return self.res.memory_add("hypothesis", "改动提高分数", "当时的原话", claim=CLAIM)["item_id"]

    def conclude(self, item=None, status="supported", **evidence):
        item = item or self.hypothesis()
        self.res.memory_status(item, status, evidence)
        return item

    def look(self, item):
        return memory.evidence_status(self.store, self.store.memory_item(item))

    def rows(self):
        return [tuple(r) for t in ("memory_items", "memory_log") for r in self.store.q(f"SELECT * FROM {t} ORDER BY rowid")]

    # 造旧数据：T05 之前的报告没有上游血缘，T06 之前的依据没有记下用的是哪一份报告
    def drop_lineage(self, aid):
        with self.store.tx() as c:
            assert c.execute("DELETE FROM lineage WHERE child=?", (aid,)).rowcount

    def forget_report(self, item, key="report_artifact"):
        with self.store.tx() as c:
            for table, col in (("memory_items", "links_json"), ("memory_log", "change_json")):
                for r in c.execute(f"SELECT rowid, {col} FROM {table} WHERE item_id=?", (item,)).fetchall():
                    c.execute(f"UPDATE {table} SET {col}=? WHERE rowid=?", (json.dumps(_strip(json.loads(r[1]), key)), r[0]))

    def advance(self, aid, ref="eval/latest"):
        """aid 是命名版本的第 1 版，然后这个名字指向了别的产物。"""
        self.store.set_ref(ref, aid, "platform")
        newer = self.store.put_artifact(kind="Note", payload={"ref": ref}, run_id="", attempt=0, node="t", output_name=ref,
                                        evidence_kind="sim", provenance={}, emit_event=False)["artifact_id"]
        self.store.set_ref(ref, newer, "platform")

    def file(self, aid):
        return self.store.cas.path_for(self.store.artifact(aid)["sha256"])

    def panel(self):
        return Api(self.store, resolve_principal("viewer", "dashboard", store=self.store))


@pytest.fixture()
def lab(env):
    return Lab(env)


def _types(st):
    return sorted({r["type"] for d in st["details"] for r in d["reasons"]})


# ---------------------------------------------------------------------- 各种情形下看到什么；结论的原文与状态一律不变
def _rot(lab, c):
    lab.file(c.report).write_bytes(b"{}")


CASES = {
    "没有变化": (lambda lab, c: None, "valid", []),
    "上游作废": (lambda lab, c: lab.plat.invalidate(c.a, "评测有误"), "needs_review", ["invalidated"]),
    "报告本身作废": (lambda lab, c: lab.plat.invalidate(c.report, "算错了"), "needs_review", ["invalidated"]),
    "命名版本前移": (lambda lab, c: lab.advance(c.a), "newer_version", ["ref_advanced"]),
    "作废又前移": (lambda lab, c: (lab.advance(c.a), lab.plat.invalidate(c.b, "评测有误")), "needs_review",
              ["invalidated", "ref_advanced"]),
    "报告没有血缘": (lambda lab, c: lab.drop_lineage(c.report), "untraceable", ["untraceable"]),
    "没有血缘又作废": (lambda lab, c: (lab.drop_lineage(c.report), lab.plat.invalidate(c.report, "算错了")), "needs_review",
                ["invalidated", "untraceable"]),
    "报告文件没了": (lambda lab, c: lab.file(c.report).unlink(), "untraceable", ["untraceable"]),
    "报告文件坏了": (_rot, "untraceable", ["untraceable"]),
    "文件没了又前移": (lambda lab, c: (lab.file(c.report).unlink(), lab.advance(c.a)), "untraceable", ["ref_advanced", "untraceable"]),
}


@pytest.mark.parametrize("old", [False, True], ids=["新条目", "旧条目"])
@pytest.mark.parametrize("case", CASES)
def test_a_conclusion_stays_as_written_and_its_evidence_is_judged_on_reading(lab, capsys, case, old):
    change, want, why = CASES[case]
    c = lab.compare()
    item = lab.conclude(comparison_id=c.id)
    if old:
        lab.forget_report(item)
    change(lab, c)
    before = lab.rows()

    st = lab.look(item)
    assert (st["status"], st["label"], _types(st)) == (want, memory.EVIDENCE_STATUS[want], why)
    assert [(d["comparison_id"], d["report_artifact"], d["status"]) for d in st["details"]] == [(c.id, c.report, want)]

    seen = [next(m for m in lab.res.memory() if m["item_id"] == item)]
    gw = Gateway(home=str(lab.env.home), session="ext").call("memory_search", {"query": "改动提高"})["result"]
    seen += [m for m in gw if m["item_id"] == item]
    panel = lab.panel()
    seen += [m for th in panel.research()["threads"] for m in th["memory"]]
    seen += [x["memory"] for x in panel.summary()["activity"] if x["kind"] == "memory"]
    assert len(seen) == 4
    for m in seen:
        assert m["status"] == "supported" and m["title"] == "改动提高分数" and m["evidence_status"]["status"] == want
    cli.main(["--home", str(lab.env.home), "memory", "list"])
    line = next(x for x in capsys.readouterr().out.splitlines() if item in x)
    assert "supported" in line and (st["label"] in line) == (want != "valid")

    assert lab.rows() == before, "读的时候什么也不改"
    kept = lab.store.memory_item(item)
    assert (kept["title"], kept["body"], kept["status"]) == ("改动提高分数", "当时的原话", "supported")


def test_items_without_evidence_do_not_carry_the_field(lab):
    item = lab.hypothesis()
    lab.res.memory_add("note", "随手记", links={"runs": ["run-x"], "experiments": ["exp-x"]})
    assert lab.look(item) is None
    assert not any("evidence_status" in m for m in lab.res.memory())
    assert not any("evidence_status" in m for th in lab.panel().research()["threads"] for m in th["memory"])


def test_artifacts_linked_directly_count_too(lab):
    c = lab.compare()
    item = lab.res.memory_add("finding", "看这份评测", links={"artifacts": [c.a, c.b]})["item_id"]
    st = lab.look(item)
    assert st["status"] == "valid" and [d["artifact_id"] for d in st["details"]] == [c.a, c.b]
    assert lab.plat.invalidate(c.b, "评测有误")["affected_memory"] == [item]
    assert [d["status"] for d in lab.look(item)["details"]] == ["valid", "needs_review"] and lab.look(item)["status"] == "needs_review"
    lab.file(c.a).unlink()
    assert [d["status"] for d in lab.look(item)["details"]] == ["untraceable", "needs_review"]
    other = lab.res.memory_add("finding", "挂错了", links={"artifacts": ["a-0000000000000000"]})["item_id"]
    assert lab.look(other)["status"] == "untraceable"


def test_several_pieces_of_evidence_take_the_worst(lab):
    """待复核 > 不可追溯 > 依据有新版本 > 有效；细节每份都列。"""
    cs = [lab.compare(effect) for effect in (2.0, 3.0, 4.0, 5.0)]
    item = lab.hypothesis()
    for c in cs:
        lab.conclude(item, comparison_id=c.id)
    assert lab.look(item)["status"] == "valid"
    seen = []
    for step in (lambda: lab.advance(cs[1].b), lambda: lab.drop_lineage(cs[2].report), lambda: lab.plat.invalidate(cs[3].b, "评测有误")):
        step()
        seen.append((lab.look(item)["status"], [d["status"] for d in lab.look(item)["details"]]))
    assert seen == [("newer_version", ["valid", "newer_version", "valid", "valid"]),
                    ("untraceable", ["valid", "newer_version", "untraceable", "valid"]),
                    ("needs_review", ["valid", "newer_version", "untraceable", "needs_review"])]
    assert [d["report_artifact"] for d in lab.look(item)["details"]] == [c.report for c in cs]


@pytest.mark.parametrize("links", [{"evidence": ["cmp-1"]}, {"evidence": "cmp-1"}, {"evidence": [{"comparison_id": ["cmp-1"]}]},
                                   {"evidence": [{"replaces": 3, "experiment_id": 5}]}, {"evidence": [{"note": "看上去更好"}]},
                                   {"evidence": [{"experiment_id": "exp-1", "replaces": [0, 7, "x"]}], "claim": "更好"}])
def test_evidence_that_names_no_report_is_untraceable(lab, links):
    """登记时可以随便写 links：写得认不出的，只说不可追溯，不能让整个列表读不出来。"""
    item = lab.res.memory_add("finding", "x", links=links)["item_id"]
    assert lab.look(item)["status"] == "untraceable"


# ---------------------------------------------------------------------- 作废：对照、实验、研究记忆都看得出来
def test_invalidation_shows_on_the_comparison_and_blocks_new_conclusions(lab, server):  # noqa: F811
    c = lab.compare()
    item, fresh = lab.conclude(comparison_id=c.id), lab.hypothesis()
    untouched = lab.conclude(comparison_id=lab.compare(4.0).id)
    out = lab.plat.invalidate(c.b, "评测有误")
    assert c.report in out["affected_descendants"]
    assert (out["affected_comparisons"], out["affected_experiments"], out["affected_memory"]) == ([c.id], [], [item])
    assert lab.look(untouched)["status"] == "valid", "没用到它的不受影响"

    rows = {x["comparison_id"]: x for x in _json(server, "/api/comparisons")["comparisons"]}
    assert [len(rows[x]["staleness"]) for x in rows] == [0, 1] and rows[c.id]["staleness"][0]["reason"] == "评测有误"
    assert _json(server, f"/api/comparisons/{c.id}")["comparison"]["staleness"] == rows[c.id]["staleness"]
    assert {x["comparison_id"]: x["staleness"] for x in lab.res.comparisons()}[c.id] == rows[c.id]["staleness"]
    shown = [m for th in _json(server, "/api/research")["threads"] for m in th["memory"] if m["item_id"] == item]
    assert [(m["status"], m["evidence_status"]["label"]) for m in shown] == [("supported", "待复核")]

    before = lab.rows()
    for x in (item, fresh):
        for status in ("supported", "refuted"):
            with pytest.raises(MemErr, match="作废.*评测有误"):
                lab.conclude(x, status, comparison_id=c.id)
    assert lab.rows() == before, "被拒的结论不留下记录"


def test_invalidation_shows_on_the_experiment_and_blocks_new_conclusions(lab):
    eid = lab.res.experiment(EXPERIMENT)["experiment_id"]
    item, fresh = lab.conclude(experiment_id=eid), lab.hypothesis()
    run = lab.store.runs(experiment_id=eid)[0]
    out = lab.plat.invalidate(run["result"]["outputs"]["eval.evaluation"], "评测有误")
    assert (out["affected_comparisons"], out["affected_experiments"], out["affected_memory"]) == ([], [eid], [item])
    panel = lab.panel()
    detail = panel.experiment(eid)["experiment"]
    assert detail["report_stale"] is False, "那个名字说的是报告不完整，与过期是两回事"
    for x in (detail, panel.experiments()["experiments"][0], lab.res.experiments()[0], panel.evolution()["experiments"][0]):
        assert [r["type"] for r in x["staleness"]] == ["invalidated"] and x["untraceable"] is False
    claim = next(x for x in panel.evolution()["experiments"][0]["claims"] if x["item_id"] == item)
    assert claim["status"] == "supported" and claim["evidence_status"]["status"] == "needs_review"
    with pytest.raises(MemErr, match="作废"):
        lab.conclude(fresh, experiment_id=eid)


def test_a_newer_named_version_is_not_an_invalidation(lab):
    """命名版本前移：说法与作废分开，照常可以下结论。"""
    c = lab.compare()
    lab.advance(c.a)
    row = lab.panel().comparison(c.id)["comparison"]
    assert [(r["type"], r["ref"], r["used_version"], r["head_version"]) for r in row["staleness"]] == [("ref_advanced", "eval/latest", 1, 2)]
    item = lab.conclude(comparison_id=c.id)
    assert lab.look(item)["status"] == "newer_version"


def test_reports_without_lineage_cannot_support_new_conclusions(lab):
    c, item = lab.compare(), lab.hypothesis()
    lab.drop_lineage(c.report)
    panel = lab.panel()
    assert panel.comparison(c.id)["comparison"]["untraceable"] is True and panel.comparisons()["comparisons"][0]["untraceable"] is True
    with pytest.raises(MemErr, match="不可追溯.*重新做一次对照.*补录血缘"):
        lab.conclude(item, comparison_id=c.id)
    eid = lab.res.experiment(EXPERIMENT)["experiment_id"]
    lab.drop_lineage(lab.store.experiment(eid)["report_artifact"])
    assert lab.panel().experiments()["experiments"][0]["untraceable"] is True
    with pytest.raises(MemErr, match="不可追溯"):
        lab.conclude(item, experiment_id=eid)
    lab.file(lab.compare(4.0).report).unlink()
    with pytest.raises(MemErr, match="不可追溯.*文件缺失"):
        lab.conclude(item, comparison_id=lab.store.comparisons()[0]["comparison_id"])
    assert lab.store.memory_item(item)["status"] == "hypothesis"


def test_concluding_again_on_new_evidence_settles_the_review(lab):
    """依据作废之后重新做一次对照、重新下结论：就不再待复核；原来的依据仍然留着。"""
    c = lab.compare()
    item = lab.conclude(comparison_id=c.id)
    original = lab.store.memory_item(item)["links"]["evidence"][0]
    lab.plat.invalidate(c.a, "评测有误")
    assert lab.look(item)["status"] == "needs_review"
    again = lab.compare()
    assert again.a != c.a, "作废的产物不复用，重新算了一份"
    lab.conclude(item, comparison_id=again.id)
    st = lab.look(item)
    assert st["status"] == "valid" and [(d["report_artifact"], d.get("replaced")) for d in st["details"]] == [(c.report, True), (again.report, None)]
    assert lab.store.memory_item(item)["links"]["evidence"][0] == original, "原来的依据一个字不改"
    lab.plat.invalidate(again.b, "又错了")
    assert lab.look(item)["status"] == "needs_review"


def test_unknown_artifacts_cannot_be_invalidated(lab, capsys):
    with pytest.raises(KeyError, match="a-没有"):
        lab.plat.invalidate("a-没有", "x")
    assert not lab.store.q("SELECT 1 FROM invalidations")
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(lab.env.home), "--as", "platform", "invalidate", "a-没有", "--reason", "x"])
    assert e.value.code == 2 and "a-没有" in capsys.readouterr().err


def test_cli_and_tools_say_invalidated_and_superseded_differently(lab, capsys):
    from cyberstudio.agent.tools import call_tool
    c, moved = lab.compare(), lab.compare(4.0)
    lab.advance(moved.b)
    lab.plat.invalidate(c.b, "评测有误")

    def run(*argv):
        cli.main(["--home", str(lab.env.home), *argv])
        return capsys.readouterr().out
    head = [x for x in run("comparisons").splitlines() if x.startswith("cmp-")]
    assert ("[命名版本前移]" in head[0], "[已作废]" in head[0]) == (True, False) and moved.id in head[0]
    assert ("[命名版本前移]" in head[1], "[已作废]" in head[1]) == (False, True) and c.id in head[1]
    arts = run("artifacts", lab.store.artifact(c.b)["run_id"]), run("artifacts", lab.store.artifact(moved.b)["run_id"])
    assert "[已作废]" in arts[0] and "[命名版本前移]" not in arts[0] and "[命名版本前移]" in arts[1] and "[已作废]" not in arts[1]
    assert "评测有误" in run("compare", lab.store.artifact(c.a)["run_id"], lab.store.artifact(c.b)["run_id"]), "新做的对照也当场说"
    eid = lab.res.experiment(EXPERIMENT)["experiment_id"]
    used = lab.store.runs(experiment_id=eid)[0]["result"]["outputs"]["eval.evaluation"]
    assert json.loads(run("experiment", "list"))[0]["staleness"] == [] and "已作废" not in run("experiment", "report", eid)
    lab.plat.invalidate(used, "初态不对")
    assert json.loads(run("experiment", "list"))[0]["staleness"][0]["reason"] == "初态不对"
    assert "已作废：初态不对" in run("experiment", "report", eid)

    again = call_tool(lab.res, "compare_runs", {"run_a": lab.store.artifact(c.a)["run_id"], "run_b": lab.store.artifact(c.b)["run_id"],
                                               "interventions": ["eval.config.effect"]})["result"]
    assert again["valid"] and "已作废：评测有误" in again["stale_reasons"][0]
    got = {x["artifact_id"]: x for x in call_tool(lab.res, "artifact_search", {"kind": "ComparisonReport"})["result"]}
    assert "已作废：评测有误" in got[c.report]["stale_reasons"][0] and "前移到 v2（没有作废）" in got[moved.report]["stale_reasons"][0]
    assert call_tool(lab.res, "artifact_describe", {"artifact_id": moved.report})["result"]["stale_reasons"] == got[moved.report]["stale_reasons"]


# ---------------------------------------------------------------------- 精确引用：一个实验先后有几份报告
def test_new_conclusions_record_the_report_they_used(lab):
    c = lab.compare()
    item = lab.conclude(comparison_id=c.id)
    assert lab.store.memory_item(item)["links"]["evidence"][0]["report_artifact"] == c.report
    x = lab.two_reports()
    assert lab.store.memory_item(x.item)["links"]["evidence"][0]["report_artifact"] == x.first
    other = lab.conclude(status="inconclusive", experiment_id=x.id)
    assert lab.store.memory_item(other)["links"]["evidence"] == [{"experiment_id": x.id, "report_artifact": x.second}]


def test_callers_cannot_name_the_report_themselves(lab):
    c, wrong = lab.compare(), lab.compare(4.0)
    for status in ("supported", "inconclusive"):
        item = lab.conclude(status=status, comparison_id=c.id, report_artifact=wrong.report, replaces=[0])
        ev = lab.store.memory_item(item)["links"]["evidence"][0]
        assert ev["report_artifact"] == c.report and "replaces" not in ev
    item = lab.conclude(status="inconclusive", note="看着差不多", report_artifact=wrong.report)
    assert lab.store.memory_item(item)["links"]["evidence"] == [{"note": "看着差不多"}]


def test_the_recorded_report_needs_no_searching(lab):
    """记下了用的是哪一份，就用它：不靠变更日志、时间与差值去找。"""
    x = lab.two_reports()
    _unlog(lab, x)
    assert [(d["report_artifact"], d["status"]) for d in lab.look(x.item)["details"]] == [(x.first, "valid")]


@pytest.mark.parametrize("old", [False, True], ids=["新条目", "旧条目"])
def test_only_the_report_used_back_then_counts(lab, old):
    """结论依据第一份报告：第二份写了什么、第二份用到的产物作废了，都不影响它；第一份用到的作废了，才待复核。"""
    x = lab.two_reports()
    if old:
        lab.forget_report(x.item)
    assert lab.store.experiment(x.id)["report_artifact"] == x.second, "实验记录里只剩第二份"
    st = lab.look(x.item)
    assert st["status"] == "valid" and [d["report_artifact"] for d in st["details"]] == [x.first]

    out = lab.plat.invalidate(x.out["b", 1], "重试出来的有误")
    assert (out["affected_experiments"], out["affected_memory"]) == ([x.id], []), "只有第二份报告用到它"
    assert lab.look(x.item)["status"] == "valid"
    with lab.store.tx() as c:
        c.execute("UPDATE artifacts SET sha256=? WHERE artifact_id=?", ("0" * 64, x.second))
    assert lab.look(x.item)["status"] == "valid", "第二份读不出来也不相干"

    assert lab.plat.invalidate(x.out["b", 0], "原来的有误")["affected_memory"] == [x.item]
    st = lab.look(x.item)
    assert st["status"] == "needs_review" and [d["report_artifact"] for d in st["details"]] == [x.first]


def _unlog(lab, x):
    with lab.store.tx() as c:
        c.execute("DELETE FROM memory_log WHERE item_id=?", (x.item,))


def _drop(lab, x):
    with lab.store.tx() as c:
        c.execute("DELETE FROM artifacts WHERE artifact_id=?", (x.first,))


def _rewrite(lab, x):
    """那一份报告里的差值与依据记下的不一样（例如它其实不是当时用的那一份）。"""
    rep = lab.store.read_json(x.first)
    m = next(m for m in rep["arms"][0]["metrics"] if m["metric"] == CLAIM["metric"])
    m["delta"] = [m["delta"][0] + 0.5]
    sha, size, _ = lab.store.cas.put(json.dumps(rep).encode())
    with lab.store.tx() as c:
        c.execute("UPDATE artifacts SET sha256=?, byte_length=? WHERE artifact_id=?", (sha, size, x.first))


OLD_CASES = {"变更日志里没有": (_unlog, "变更日志"), "之前没有生成过报告": (_drop, "找不到"), "差值对不上": (_rewrite, "对不上"),
             "报告文件没了": (lambda lab, x: lab.file(x.first).unlink(), "文件缺失"),
             "依据里没有差值": (lambda lab, x: lab.forget_report(x.item, "deltas"), "没有记下差值")}


@pytest.mark.parametrize("case", OLD_CASES)
def test_old_conclusions_never_fall_back_to_the_latest_report(lab, case):
    """旧条目找不准当时的那一份：如实说不可追溯。现在的最新报告好好的，也不拿它顶替。"""
    x = lab.two_reports()
    lab.forget_report(x.item)
    change, why = OLD_CASES[case]
    change(lab, x)
    before = lab.rows()
    st = lab.look(x.item)
    assert st["status"] == "untraceable" and why in st["details"][0]["reasons"][0]["reason"]
    assert st["details"][0]["report_artifact"] is None and st["details"][0]["experiment_id"] == x.id
    assert lab.rows() == before and lab.store.memory_item(x.item)["status"] == "supported"


def test_old_conclusions_on_reports_without_lineage_are_untraceable(lab):
    x = lab.two_reports()
    lab.forget_report(x.item)
    lab.drop_lineage(x.first)
    st = lab.look(x.item)
    assert st["status"] == "untraceable" and st["details"][0]["report_artifact"] == x.first, "知道是哪一份，只是失效传不到它"
    assert "上游血缘" in st["details"][0]["reasons"][0]["reason"]


def test_each_old_conclusion_finds_its_own_report(lab):
    """同一个实验，先后两份报告各下过一次结论：各自对应当时的那一份。"""
    x = lab.two_reports()
    later = lab.conclude(experiment_id=x.id)
    lab.conclude(x.item, experiment_id=x.id)               # 原来的条目也在第二份上再下一次
    for item in (x.item, later):
        lab.forget_report(item)
    assert [d["report_artifact"] for d in lab.look(x.item)["details"]] == [x.first, x.second]
    assert [d["report_artifact"] for d in lab.look(later)["details"]] == [x.second]
    # 两次记下的依据一模一样（差值没变），也按写下的先后对应
    third = lab.res.experiment_report(x.id)["artifact_id"]
    lab.conclude(later, experiment_id=x.id)
    lab.forget_report(later)
    evs = lab.store.memory_item(later)["links"]["evidence"]
    assert evs[0] == evs[1] and [d["report_artifact"] for d in lab.look(later)["details"]] == [x.second, third]


def test_reports_made_inside_a_run_are_not_mistaken_for_the_platforms(lab):
    """算法在自己的运行里也能产出同类型、起同样名字的产物：找报告时只认平台自己登记的。"""
    x = lab.two_reports()
    lab.forget_report(x.item)
    rep = lab.store.read_json(x.first)
    forged = lab.store.put_artifact(kind="ExperimentReport", payload=rep, run_id="run-x", attempt=1, node="n", output_name=x.id + ":z",
                                    evidence_kind="sim", provenance={}, parents=[x.out["a", 0]], emit_event=False)["artifact_id"]
    at = lab.store.q1("SELECT at FROM memory_log WHERE item_id=? ORDER BY id DESC", (x.item,))["at"]
    with lab.store.tx() as c:
        c.execute("UPDATE artifacts SET created_at=? WHERE artifact_id=?", (at, forged))
    assert [d["report_artifact"] for d in lab.look(x.item)["details"]] == [x.first]
