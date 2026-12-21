"""旧报告补血缘：只补能可靠还原的，有一条对不上就一条也不补；默认只演练，要平台身份。"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta

import pytest

from cyberstudio import backfill, cli, memory
from cyberstudio.security import PermissionDenied
from cyberstudio.service import Cyber
from cyberstudio.store import Store, migrations
from tests.unit.test_asset_migration import BEFORE_M1, Program, _program
from tests.unit.test_evidence_status import CLAIM, EXPERIMENT, lab  # noqa: F401  （夹具）
from tests.unit.test_formal_provider import MAN, _man, _spec


def _edges(lab, aid):
    return {(r["role"], r["parent"]) for r in lab.store.q("SELECT role, parent FROM lineage WHERE child=?", (aid,))}


def _fill(lab, apply=True):
    return {r["artifact_id"]: r for r in lab.plat.lineage_backfill(apply=apply)["reports"]}


def _logged(lab):
    return [r for r in lab.store.access_log(1000) if r["action"] == "lineage.backfill"]


def _experiment(lab):
    eid = lab.res.experiment(EXPERIMENT)["experiment_id"]
    return eid, lab.store.experiment(eid)["report_artifact"]


def test_rehearsal_writes_nothing_and_apply_restores_what_new_reports_record(lab):
    c, (_, rep), keep = lab.compare(), _experiment(lab), lab.compare(4.0)
    want = {aid: _edges(lab, aid) for aid in (c.report, rep)}
    for aid in want:
        lab.drop_lineage(aid)
    kept = _edges(lab, keep.report)

    def state():
        return lab.store.q("SELECT COUNT(*) n FROM lineage")[0]["n"], len(lab.store.access_log(1000))
    before = state()
    tried = {r["artifact_id"]: r for r in lab.plat.lineage_backfill()["reports"]}            # 默认就是演练
    assert {aid: (r["edges"], r["problem"]) for aid, r in tried.items()} == {aid: (len(w), "") for aid, w in want.items()}
    assert state() == before and not _edges(lab, c.report), "演练不写"

    done = _fill(lab)
    assert done == tried and {aid: _edges(lab, aid) for aid in want} == want, "写法与新报告登记的一样"
    logs = {r["resource"]: r for r in _logged(lab)}
    assert set(logs) == set(want) and all(r["principal"] == "platform@test" and r["allowed"] for r in logs.values())
    for aid, r in done.items():
        assert all(rid in logs[aid]["reason"] for rid in r["runs"]) and f"{r['edges']} 条" in logs[aid]["reason"]
    assert len(done[c.report]["runs"]) == 2 and len(done[rep]["runs"]) == 4

    after = state()
    assert _fill(lab) == {} and state() == after, "再执行一次什么也不做"
    assert _edges(lab, keep.report) == kept, "已经有血缘的不碰"


def test_a_restored_report_is_traceable_again(lab):
    c = lab.compare()
    item = lab.conclude(comparison_id=c.id)
    lab.forget_report(item)
    lab.drop_lineage(c.report)
    assert lab.look(item)["status"] == "untraceable"
    before = lab.rows()
    _fill(lab, apply=False)
    assert lab.look(item)["status"] == "untraceable"
    _fill(lab)
    assert lab.look(item)["status"] == "valid"
    fresh = lab.conclude(comparison_id=c.id)
    assert lab.plat.invalidate(c.a, "评测有误")["affected_memory"] == [fresh, item]
    assert lab.look(item)["status"] == "needs_review"
    assert [r for r in lab.rows() if item in r] == [r for r in before if item in r], "条目本身一个字不改"


# ---------------------------------------------------------------------- 不满足的，一条也不补
def _sql(lab, sql, *args):
    with lab.store.tx() as c:
        assert c.execute(sql, args).rowcount == 1


def _result(lab, rid, change):
    doc = lab.store.run(rid)["result"]
    change(doc)
    _sql(lab, "UPDATE runs SET result_json=? WHERE run_id=?", json.dumps(doc), rid)


def _later(lab, aid, ms=1):
    t = datetime.fromisoformat(lab.store.artifact(aid)["created_at"]) + timedelta(milliseconds=ms)
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


DAMAGE = {
    "运行没了": (lambda lab, rid, out, rep: _sql(lab, "DELETE FROM runs WHERE run_id=?", rid), "不在了"),
    "运行没结束": (lambda lab, rid, out, rep: _sql(lab, "UPDATE runs SET status='running' WHERE run_id=?", rid), "还没有结束"),
    "没记结束时间": (lambda lab, rid, out, rep: _sql(lab, "UPDATE runs SET ended_at=NULL WHERE run_id=?", rid), "没有记下结束时间"),
    "结束时间认不出": (lambda lab, rid, out, rep: _sql(lab, "UPDATE runs SET ended_at='昨天' WHERE run_id=?", rid), "没有记下结束时间"),
    "报告之后又跑过": (lambda lab, rid, out, rep: _sql(lab, "UPDATE runs SET ended_at=? WHERE run_id=?", _later(lab, rep), rid), "之后才结束"),
    "指标值变了": (lambda lab, rid, out, rep: _result(lab, rid, lambda d: d["metrics"].update({k: 99.0 for k in d["metrics"]})), "现在是 99.0"),
    "指标没了": (lambda lab, rid, out, rep: _result(lab, rid, lambda d: d["metrics"].clear()), "现在是 None"),
    "产物登记没了": (lambda lab, rid, out, rep: _sql(lab, "DELETE FROM artifacts WHERE artifact_id=?", out), "索引缺失"),
    "产物文件没了": (lambda lab, rid, out, rep: lab.file(out).unlink(), "文件缺失"),
    "产物文件坏了": (lambda lab, rid, out, rep: lab.file(out).write_bytes(b"{}"), "大小不符"),
    "没登记输出": (lambda lab, rid, out, rep: _result(lab, rid, lambda d: d["outputs"].clear()), "没有登记输出产物"),
    "报告文件没了": (lambda lab, rid, out, rep: lab.file(rep).unlink(), "文件缺失"),
}


@pytest.mark.parametrize("kind", ["对照", "实验"])
@pytest.mark.parametrize("case", DAMAGE)
def test_one_mismatch_means_nothing_is_restored(lab, case, kind):
    if kind == "对照":
        c = lab.compare()
        report, out = c.report, c.b
    else:
        eid, report = _experiment(lab)
        out = next(r for r in lab.store.runs(experiment_id=eid) if (r["arm"], r["seed"]) == ("b", 1))["result"]["outputs"]["eval.evaluation"]
    fine = lab.compare(4.0)
    for aid in (report, fine.report):
        lab.drop_lineage(aid)
    rid = lab.store.artifact(out)["run_id"]
    change, why = DAMAGE[case]
    change(lab, rid, out, report)
    for apply in (False, True):
        got = _fill(lab, apply)
        assert why in got[report]["problem"] and got[report]["edges"] == 0 and not _edges(lab, report), got[report]
    assert got[fine.report]["problem"] == "" and _edges(lab, fine.report), "别的报告照常补"
    assert [r["resource"] for r in _logged(lab)] == [fine.report]
    assert list(_fill(lab)) == [report], "补不了的下次仍然列出来"


def test_reports_made_before_a_retry_are_left_alone(lab):
    """报告生成之后运行又重试过：现在的结果不是当时那一份，不补，也不拿之后那份报告顶替。"""
    x = lab.two_reports()
    lab.forget_report(x.item)
    for aid in (x.first, x.second):
        lab.drop_lineage(aid)
    got = _fill(lab)
    assert "之后才结束" in got[x.first]["problem"] and not _edges(lab, x.first)
    assert got[x.second]["problem"] == "" and _edges(lab, x.second)
    assert lab.look(x.item)["status"] == "untraceable"


def test_pairs_that_failed_for_good_do_not_stand_in_the_way(lab):
    """没有声明指标的实验，失败的配对在报告的数值里不占位：照样逐项核对得上。"""
    _, _, first = lab.half_failed()
    rep = lab.store.read_json(first["artifact_id"])
    assert len(rep["arms"][0]["pairs"]) == 2 and all(len(m["a"]) == 1 for m in rep["arms"][0]["metrics"])
    want = _edges(lab, first["artifact_id"])
    lab.drop_lineage(first["artifact_id"])
    assert _fill(lab)[first["artifact_id"]]["problem"] == "" and _edges(lab, first["artifact_id"]) == want


def _rewrite(lab, aid, change):
    doc = lab.store.read_json(aid)
    change(doc)
    sha, size, _ = lab.store.cas.put(json.dumps(doc).encode())
    _sql(lab, "UPDATE artifacts SET sha256=?, byte_length=? WHERE artifact_id=?", sha, size, aid)


@pytest.mark.parametrize("kind, change, why", [
    ("对照", lambda d: d.pop("sections"), "认不出来"), ("实验", lambda d: d["arms"][0].pop("pairs"), "认不出来"),
    ("对照", lambda d: d["evidence"].update(b="fixture"), "证据类型"),
    ("对照", lambda d: d["sections"]["control"][0]["evidence"]["a"].update(kind="real"), "的证据"),
    ("实验", lambda d: d["runs"][0].update(status="failed"), "状态"),
    ("实验", lambda d: d["arms"][0]["metrics"][0]["a"].append(1.0), "对不上"),
    ("实验", lambda d: d["runs"].append({"run_id": "run-x", "arm": "b", "seed": 9, "status": "failed"}), "run-x 不在了")])
def test_reports_that_disagree_with_the_runs_are_left_alone(lab, kind, change, why):
    aid = lab.compare().report if kind == "对照" else _experiment(lab)[1]
    lab.drop_lineage(aid)
    _rewrite(lab, aid, change)
    assert why in _fill(lab)[aid]["problem"] and not _edges(lab, aid)


def test_a_run_that_ended_just_as_the_report_was_made_is_fine(lab):
    c = lab.compare()
    lab.drop_lineage(c.report)
    _sql(lab, "UPDATE runs SET ended_at=? WHERE run_id=?", _later(lab, c.report, 0), lab.store.artifact(c.b)["run_id"])
    assert _fill(lab)[c.report]["problem"] == "" and _edges(lab, c.report)


def test_two_backfills_at_once_write_only_once(lab, monkeypatch):
    c = lab.compare()
    want = _edges(lab, c.report)
    lab.drop_lineage(c.report)
    real = backfill.upstream_of

    def beaten(store, art, intact):
        runs, parents = real(store, art, intact)
        backfill._write(store, lab.plat.principal, {"artifact_id": art["artifact_id"], "runs": runs}, parents)      # 别的进程抢先补了
        return runs, parents
    monkeypatch.setattr(backfill, "upstream_of", beaten)
    _fill(lab)
    assert _edges(lab, c.report) == want and len(_logged(lab)) == 1


def test_odd_artifacts_do_not_get_in_the_way(lab):
    c = lab.compare()
    lab.drop_lineage(c.report)
    odd = lab.store.put_artifact(kind="ExperimentReport", payload=b"\x00", run_id="", attempt=0, node="x", output_name="x",
                                 evidence_kind="sim", provenance={}, emit_event=False)["artifact_id"]
    got = _fill(lab)
    assert "认不出来" in got[odd]["problem"] and got[c.report]["problem"] == "" and _edges(lab, c.report)


def test_reports_made_inside_a_run_are_not_touched(lab):
    """算法在自己的运行里产出的同类型产物，不是平台的报告。"""
    c = lab.compare()
    rep = lab.store.read_json(c.report)
    other = lab.store.put_artifact(kind="ComparisonReport", payload=rep, run_id="run-x", attempt=1, node="n", output_name="cmp-x",
                                   evidence_kind="sim", provenance={}, emit_event=False)["artifact_id"]
    assert _fill(lab) == {} and not _edges(lab, other)


# ---------------------------------------------------------------------- 真正的旧库
def test_a_library_written_by_the_program_before_m1(tmp_path, monkeypatch):
    """M1 之前的程序真的写出来的库：报告没有血缘，结论没有记下用的是哪份报告，之后实验又换过一份。迁移之后如实标不可追溯；
    补上血缘，就按血缘算。"""
    prog = Program(_program(BEFORE_M1, tmp_path / "old"), tmp_path / "var", tmp_path / "vault")
    old = prog.run(f"""
from cyberstudio.seed import ensure_tokens
ensure_tokens()
plat = svc('platform'); plat.init(seed=7)
assert plat.register({_man()!r}, base_dir={str(MAN.parent)!r})['ok']
plat.set_runtime_env('testenv', {sys.executable!r})
s = svc()
a, b = (s.run(x)['run_id'] for x in ({_spec()!r}, {_spec(effect=3.0)!r}))
out['used'] = s.store.run(b)['result']['outputs']['eval.evaluation']
cmp = s.compare(a, b, interventions=['eval.config.effect'])['comparison_id']
exp = s.experiment({EXPERIMENT!r})['experiment_id']
out['reports'] = [s.store.comparisons()[0]['report_artifact'], s.store.experiment(exp)['report_artifact']]
out['items'] = [s.memory_add('hypothesis', '旧结论', claim={CLAIM!r})['item_id'] for _ in range(2)]
out['evidence'] = [s.memory_status(i, 'supported', ev)['links']['evidence'] for i, ev in
                   zip(out['items'], ({{'comparison_id': cmp}}, {{'experiment_id': exp}}))]
s.experiment_report(exp)
out['edges'] = [s.store.parents(r) for r in out['reports']]
""")
    assert old["edges"] == [[], []] and not any("report_artifact" in ev for evs in old["evidence"] for ev in evs)
    lib = Store(prog.home, check_schema=False)
    migrations.upgrade(lib)
    lib.close()
    for k in ("CYBER_TOKEN", "CYBER_STRICT_TOKENS"):
        monkeypatch.delenv(k, raising=False)
    plat = Cyber(home=prog.home, role="platform", session="now")

    def look():
        return [memory.evidence_status(plat.store, plat.store.memory_item(i)) for i in old["items"]]
    try:
        assert [(x["status"], x["details"][0]["report_artifact"]) for x in look()] == [("untraceable", r) for r in old["reports"]]
        got = plat.lineage_backfill(apply=True)["reports"]
        assert len(got) == 3 and not any(r["problem"] for r in got), got
        assert [x["status"] for x in look()] == ["valid", "valid"]
        assert set(plat.invalidate(old["used"], "评测有误")["affected_memory"]) == set(old["items"])
        assert [x["status"] for x in look()] == ["needs_review", "needs_review"]
        assert [plat.store.memory_item(i)["status"] for i in old["items"]] == ["supported", "supported"]
    finally:
        plat.close()


# ---------------------------------------------------------------------- 身份与命令行
@pytest.mark.parametrize("role", ["researcher", "owner:mimic", "auditor", "viewer"])
@pytest.mark.parametrize("apply", [False, True])
def test_only_the_platform_may_restore(lab, role, apply):
    c = lab.compare()
    lab.drop_lineage(c.report)
    with pytest.raises(PermissionDenied):
        lab.env.svc(role).lineage_backfill(apply=apply)
    row = lab.store.access_log(limit=1, denied_only=True)[0]
    assert (row["action"], row["role"]) == ("lineage.backfill", role.split(":")[0]) and not _edges(lab, c.report)


def test_cli_rehearses_by_default(lab, capsys):
    good, bad = lab.compare(), lab.compare(4.0)
    for c in (good, bad):
        lab.drop_lineage(c.report)
    lab.file(bad.b).unlink()

    def run(*argv):
        cli.main(["--home", str(lab.env.home), "--as", "platform", *argv])
        return capsys.readouterr().out
    out = run("lineage-backfill")
    assert "演练" in out and "能补 1 份" in out and good.id in out and "文件缺失" in out and "--apply" in out
    assert not _edges(lab, good.report)
    doc = json.loads(run("--json", "lineage-backfill"))
    assert doc["applied"] is False and {r["output_name"]: bool(r["problem"]) for r in doc["reports"]} == {good.id: False, bad.id: True}
    assert "已补 1 份" in run("lineage-backfill", "--apply") and _edges(lab, good.report) and not _edges(lab, bad.report)
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(lab.env.home), "lineage-backfill", "--apply"])
    assert e.value.code == 3
