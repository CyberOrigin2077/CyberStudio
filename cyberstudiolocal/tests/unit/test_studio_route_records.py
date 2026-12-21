"""Attempts carry the recommended-route step; entry points push colleagues' experience at the right moment.

./research, studio.record / studio.review / studio.experience and studio_lab route / experience / experience_add.
The route is a recommendation: a missing or unknown step, or a broken playbook, never changes a run's exit code or
refuses a record. Uses the real playbook content where it is installed; no server, no simulation.
"""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

import pytest

from studio_session import attempts as A, env as E, lab_tools as L, playbook as P, research_run as R

HERE = Path(A.__file__).resolve().parent
SID = "studio-1221-000000-abcdef"
RID = "1221-000000-aaaaaa"
NAMES = ("studio", "lab_physics", "lab_program", "lab_gait", "lab_scan", "lab_pyctrl", "lab_search")
ROUTE = bool(P.steps())
needs_route = pytest.mark.skipif(not ROUTE, reason="这个安装没有随包的推荐路线")


@pytest.fixture(autouse=True)
def _own_room(tmp_path, monkeypatch):
    """Every test writes into its own temporary data directory, never the real one (env.home() default)."""
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    (tmp_path / "room").mkdir()
    for k in ("CYBERSTUDIO_WHERE", "CYBERSTUDIO_SEARCH_WORKERS"):monkeypatch.delenv(k, raising=False)
    return tmp_path


@pytest.fixture
def ws(room):
    ws = room / "ws"
    ws.mkdir()
    (ws / "one.py").write_text("print('脚本自己的输出')\n")
    (ws / "task.json").write_text(json.dumps(dict(task="01_ignite")))
    return ws


@pytest.fixture
def no_route(monkeypatch):
    for name, value in (("workflow", None), ("steps", ()), ("segments", ()), ("step_card", None), ("settled", []),
                        ("lookup", []), ("route_text", ""), ("render_step", ""), ("render_rows", "")):
        monkeypatch.setattr(P, name, lambda *a, _v=value, **k: _v)
    monkeypatch.setattr(P, "index_text", lambda **k: "", raising=False)
    monkeypatch.setattr(P, "for_funnel", lambda task, ff: {"event": ff, "segments": [], "settled": []})


def block(out):
    """Lines of the route block printed after the script's own output."""
    assert out.count(R.HEAD) <= 1
    return out.partition(R.HEAD)[2].strip().splitlines() if R.HEAD in out else []


# ---------------------------------------------------------------- attempts
def test_attempt_route_fields_are_checked(room):
    review = dict(checks=[dict(name="枪平放停稳", state="pass"), dict(name="手离开", state="fail", note="带偏 3 cm")],
                  images=["out/a.png"])
    aid = A.start(where="local", method="analysis", step="S3", segment="推", phenomenon="松手时把枪带偏", review=review)
    att = A.get(aid)
    assert att["step"] == "S3" and att["segment"] == "推" and att["review"]["checks"][1]["note"] == "带偏 3 cm"
    A.update(aid, review=dict(checks=[]))                      # images may be left out
    for bad in (dict(step=3), dict(step="S3456789X"), dict(segment="段" * 17), dict(phenomenon="x" * 301),
                dict(review=[]), dict(review=dict(checks="pass")), dict(review=dict(checks=[dict(state="pass")])),
                dict(review=dict(checks=[dict(name="a", state="ok")])), dict(review=dict(checks=[], images="a.png")),
                dict(review=dict(checks=[], images=[1]))):
        with pytest.raises(ValueError):A.start(where="local", method="analysis", **bad)
        with pytest.raises(ValueError):A.update(aid, **bad)


def test_clean_route_cuts_or_drops_instead_of_refusing():
    fields, notes = A.clean_route(dict(where="local", step="第三步：修参考（运动学）", segment=3, phenomenon="x" * 301))
    assert fields == dict(where="local", phenomenon="x" * 300) and len(notes) == 3
    assert A.clean_route(dict(step="S3", segment="推", phenomenon="ok")) == (dict(step="S3", segment="推", phenomenon="ok"), [])


# ---------------------------------------------------------------- ./research
@needs_route
def test_research_records_step_and_prints_the_flow_after_the_script(ws, capfd):
    assert R.run(["--step", "S3", "--segment", "推", "--phenomenon", "松手时把枪带偏", "--", "one.py"], cwd=ws) == 0
    out = capfd.readouterr().out
    att = A.load()[-1]
    assert (att["step"], att["segment"], att["phenomenon"], att["status"]) == ("S3", "推", "松手时把枪带偏", "finished")
    assert out.index("脚本自己的输出") < out.index(R.HEAD)
    lines = block(out)
    assert any("出口检查" in x for x in lines) and any("下一步" in x for x in lines)
    assert "同事遇到过的类似现象：" in lines or any("表里没有找到类似的现象" in x for x in lines)
    pushes = P.pushed(E.home())
    if "同事遇到过的类似现象：" in lines:
        assert pushes[-1]["attempt"] == att["id"] and pushes[-1]["why"] == "phenomenon" and pushes[-1]["rows"]


@needs_route
def test_research_never_refuses_for_the_route(ws, capfd, monkeypatch):
    assert R.run(["--step", "S99", "one.py"], cwd=ws) == 0
    lines = block(capfd.readouterr().out)
    assert len(lines) == 1 and "不在推荐路线里" in lines[0] and "S1" in lines[0] and A.load()[-1]["step"] == "S99"
    assert R.run(["one.py"], cwd=ws) == 0
    lines = block(capfd.readouterr().out)
    assert len(lines) == 1 and "没写 --step" in lines[0] and "step" not in A.load()[-1]
    # Nothing in the route block can change the exit code, also for a failing script.
    steps = P.steps
    monkeypatch.setattr(P, "steps", lambda: 1 / 0)
    assert R.run(["--step", "S3", "one.py"], cwd=ws) == 0
    lines = block(capfd.readouterr().out)
    assert len(lines) == 1 and "流程提示没能生成" in lines[0]
    (ws / "bad.py").write_text("raise SystemExit(5)\n")
    assert R.run(["--step", "S3", "bad.py"], cwd=ws) == 5
    capfd.readouterr()
    # A malformed tag is tidied, not refused: a long step is left out, a long phenomenon is cut.
    monkeypatch.setattr(P, "steps", steps)      # not monkeypatch.undo(): that also drops CYBERSTUDIO_ROOM
    assert R.run(["--step", "第三步：修参考（运动学）", "--phenomenon", "x" * 400, "one.py"], cwd=ws) == 0
    lines = block(capfd.readouterr().out)
    att = A.load()[-1]
    assert "step" not in att and len(att["phenomenon"]) == 300 and att["status"] == "finished"
    assert any("没写进记录" in x for x in lines) and any("只留前 300 个" in x for x in lines)
    assert not any("没写 --step" in x for x in lines)


def test_research_pushes_rows_for_a_phenomenon(ws, capfd, monkeypatch):
    calls = []
    monkeypatch.setattr(P, "steps", lambda: ("S1", "S2", "S3"))
    monkeypatch.setattr(P, "render_step", lambda step, task=None: f"{step} 的出口检查")
    monkeypatch.setattr(P, "lookup", lambda **k: calls.append(k) or [dict(id="推-29", phenomenon="松手带偏")])
    monkeypatch.setattr(P, "render_rows", lambda rows, **k: "[推-29] 现象：松手带偏")
    monkeypatch.setattr(P, "index_text", lambda **k: "", raising=False)
    assert R.run(["--step", "S3", "--segment", "推", "--phenomenon", "松手时把枪带偏", "one.py"], cwd=ws) == 0
    assert calls == [dict(task="01_ignite", step="S3", segment="推", query="松手时把枪带偏", limit=4)]
    assert block(capfd.readouterr().out) == ["S3 的出口检查", "同事遇到过的类似现象：", "[推-29] 现象：松手带偏"]
    push = P.pushed(E.home())[-1]
    assert push["rows"] == ["推-29"] and push["why"] == "phenomenon" and push["attempt"] == A.load()[-1]["id"]
    monkeypatch.setattr(P, "lookup", lambda **k: [])
    assert R.run(["--step", "S3", "--phenomenon", "从没见过", "one.py"], cwd=ws) == 0
    assert "表里没有找到类似的现象" in block(capfd.readouterr().out)[-1]


def test_index_follows_the_full_rows_and_shows_on_a_miss(ws, capfd, monkeypatch):
    asked = []
    monkeypatch.setattr(P, "steps", lambda: ("S1", "S5"))
    monkeypatch.setattr(P, "render_step", lambda step, task=None: "")
    monkeypatch.setattr(P, "lookup", lambda **k: [dict(id="托-15")])
    monkeypatch.setattr(P, "render_rows", lambda rows, **k: "[托-15] 全文")
    monkeypatch.setattr(P, "index_text", lambda **k: asked.append(k) or "托-18 小指始终没托上", raising=False)
    assert R.run(["--step", "S5", "--segment", "托", "--phenomenon", "小指没有力", "one.py"], cwd=ws) == 0
    assert block(capfd.readouterr().out) == ["同事遇到过的类似现象：", "[托-15] 全文", "托-18 小指始终没托上", R.TAKE]
    assert asked == [dict(task="01_ignite", step="S5", segment="托", exclude=["托-15"])]
    assert P.pushed(E.home())[-1]["rows"] == ["托-15"]          # the index is not counted as pushed
    monkeypatch.setattr(P, "lookup", lambda **k: [])
    n = len(P.pushed(E.home()))
    assert R.run(["--step", "S5", "--segment", "托", "--phenomenon", "完全不同的说法", "one.py"], cwd=ws) == 0
    assert block(capfd.readouterr().out)[-3:] == ["托-18 小指始终没托上", R.TAKE, R.MISS] and len(P.pushed(E.home())) == n


def test_research_without_a_route(ws, capfd, no_route):
    assert R.run(["one.py"], cwd=ws) == 0
    assert R.HEAD not in capfd.readouterr().out
    assert R.run(["--phenomenon", "松手时把枪带偏", "one.py"], cwd=ws) == 0
    assert R.HEAD not in capfd.readouterr().out and A.load()[-1]["phenomenon"] == "松手时把枪带偏"
    assert R.run(["--step", "S3", "--segment", "推", "one.py"], cwd=ws) == 0
    assert R.HEAD not in capfd.readouterr().out and A.load()[-1]["step"] == "S3"


def test_funnel_hint_names_segments_and_never_raises(room, capsys, monkeypatch):
    R.funnel("att-x", "01_ignite", dict(first_failure="left_lift"))
    out = capsys.readouterr().out
    if ROUTE:
        assert "left_lift" in out and "这一段的要点" in out and "segment='推'" in out
        assert P.pushed(E.home())[-1] == dict(P.pushed(E.home())[-1], attempt="att-x", rows=[], why="funnel:left_lift")
    for result in (None, {}, dict(first_failure=None), dict(first_failure="没有这个事件")):
        R.funnel("att-x", "01_ignite", result)
    monkeypatch.setattr(P, "for_funnel", lambda *a: 1 / 0)
    R.funnel("att-x", "01_ignite", dict(first_failure="left_lift"))
    assert "流程提示没能生成" in capsys.readouterr().out


# ---------------------------------------------------------------- studio.py
@pytest.fixture
def studio(room, monkeypatch):
    ws = room / "workspace"
    ws.mkdir()
    shutil.copyfile(HERE / "lab_sdk.py", ws / "studio.py")
    for name in ("lab_physics.py", "lab_program.py", "lab_gait.py", "lab_scan.py", "lab_pyctrl.py"):
        shutil.copyfile(HERE / name, ws / name)
    (ws / "task.json").write_text(json.dumps(dict(task="01_ignite")))
    monkeypatch.chdir(ws)
    monkeypatch.syspath_prepend(str(ws))
    for n in NAMES:monkeypatch.delitem(sys.modules, n, raising=False)
    spec = importlib.util.spec_from_file_location("studio", ws / "studio.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["studio"] = module
    spec.loader.exec_module(module)
    yield module
    for n in NAMES:sys.modules.pop(n, None)


def test_studio_record_passes_route_fields(studio):
    aid = studio.record("步点", "analysis", step="S2", segment="站", phenomenon="脚下打滑")
    att = A.get(aid)
    assert (att["step"], att["segment"], att["phenomenon"]) == ("S2", "站", "脚下打滑")
    aid = studio.record("步点", "analysis", step=2, segment="段" * 20, phenomenon="y" * 500)
    att = A.get(aid)
    assert "step" not in att and "segment" not in att and len(att["phenomenon"]) == 300


def test_studio_record_pushes_a_phenomenon_once(studio, capsys, monkeypatch):
    monkeypatch.setattr(P, "steps", lambda: ("S1", "S5"))
    monkeypatch.setattr(P, "render_step", lambda *a, **k: "出口检查不该出现")
    monkeypatch.setattr(P, "lookup", lambda **k: [dict(id="托-18")])
    monkeypatch.setattr(P, "render_rows", lambda rows, **k: "[托-18] 全文")
    monkeypatch.setattr(P, "index_text", lambda **k: "托-19 目录", raising=False)
    aid = studio.record("抬枪", "analysis", step="S5", segment="托", phenomenon="小指没有力")
    out = capsys.readouterr().out
    assert "[托-18] 全文" in out and "托-19 目录" in out and "出口检查" not in out
    studio.record(attempt=aid, phenomenon="小指没有力")          # same attempt, same phenomenon: not again
    studio.record(attempt=aid, status="finished")
    assert capsys.readouterr().out == ""
    assert [(p["attempt"], p["rows"], p["why"]) for p in P.pushed(E.home())] == [(aid, ["托-18"], "phenomenon")]
    monkeypatch.setattr(P, "lookup", lambda **k: 1 / 0)
    assert studio.record("再来", "analysis", phenomenon="别的现象")
    assert "同事经验没能查到" in capsys.readouterr().out


def test_studio_review_all_pass(studio, capsys):
    out = studio.review("S3", [("参考不穿桌", "pass"), dict(name="接触顺序对", state="pass")], images=["out/f1.png"], segment="推")
    att = A.get(out["attempt"])
    assert out == dict(attempt=att["id"], review="pass", pushed=[])
    assert att["method"] == "analysis" and att["status"] == "finished" and att["title"].startswith("复看 S3")
    assert att["review"] == dict(checks=[dict(name="参考不穿桌", state="pass"), dict(name="接触顺序对", state="pass")],
                                 images=["out/f1.png"])
    assert att["result"]["funnel"] == [dict(event="参考不穿桌", state="pass"), dict(event="接触顺序对", state="pass")]
    text = capsys.readouterr().out
    assert ("出口检查" in text) == ROUTE and "同事遇到过" not in text


def test_studio_review_with_a_failed_check_pushes_experience(studio, capsys, monkeypatch):
    calls, pushes = [], []
    monkeypatch.setattr(P, "lookup", lambda **k: calls.append(k) or [dict(id="托-18"), dict(id="托-19")])
    monkeypatch.setattr(P, "render_rows", lambda rows, **k: "两行经验")
    monkeypatch.setattr(P, "log_push", lambda *a: pushes.append(a))
    monkeypatch.setattr(P, "index_text", lambda **k: "托-02 托握前外伸不够" if k["exclude"] == ["托-18", "托-19"] else "?",
                        raising=False)
    out = studio.review("S5", [("枪离桌", "pass"), ("小指承重", "fail", "小指没有力"), ("扣压", "not_reached")],
                        segment="托", note="第二次复看")
    assert out["review"] == "fail" and out["pushed"] == ["托-18", "托-19"]
    assert calls == [dict(task="01_ignite", step="S5", segment="托", query="小指承重 小指没有力", limit=4)]
    assert pushes == [(E.home(), out["attempt"], ["托-18", "托-19"], "review")]
    att = A.get(out["attempt"])
    assert att["note"] == "第二次复看" and att["segment"] == "托" and att["review"]["checks"][1]["note"] == "小指没有力"
    assert att["result"]["funnel"][1] == dict(event="小指承重", state="fail", note="小指没有力")
    assert "同事遇到过的类似现象：\n两行经验\n托-02 托握前外伸不够\n取全文" in capsys.readouterr().out
    # partial; updating an existing attempt keeps its own funnel; an unknown step is recorded with a hint.
    own = studio.record("跑一次", "analysis", funnel=[dict(name="pull", state="fail")])
    again = studio.review("S99", [("a", "pass"), ("b", "unknown")], attempt=own)
    assert again == dict(attempt=own, review="partial", pushed=[])
    att = A.get(own)
    assert att["step"] == "S99" and att["result"]["funnel"] == [dict(name="pull", state="fail")] and att["review"]["checks"]
    assert ("不在推荐路线里" in capsys.readouterr().out) == ROUTE
    with pytest.raises(ValueError):studio.review("S3", [("a", "ok")])
    with pytest.raises(ValueError):studio.review("S3", ["a"])


def test_studio_experience_and_route(studio, capsys, monkeypatch):
    rows = studio.experience(segment="托", query="小指 没有力")
    out = capsys.readouterr().out
    if ROUTE:
        assert rows and rows[0]["id"] in out and P.pushed(E.home())[-1]["why"] == "lookup"
        assert studio.route()["tasks"].keys() == {"01_ignite"}
    monkeypatch.setattr(P, "lookup", lambda **k: [])
    monkeypatch.setattr(P, "index_text", lambda **k: "托-18 小指始终没托上", raising=False)
    assert studio.experience(segment="托", query="完全无关") == []
    out = capsys.readouterr().out
    assert ("托-18 小指始终没托上" in out and out.index("托-18") < out.index("表里没有找到")) == ROUTE


def test_studio_without_a_route(studio, capsys, no_route):
    assert studio.route() is None
    assert studio.experience(query="小指") == [] and capsys.readouterr().out == ""
    aid = studio.record("步点", "analysis", step="S2", phenomenon="脚下打滑")
    assert capsys.readouterr().out == ""
    out = studio.review("S2", [("a", "fail")])
    assert A.get(aid)["step"] == "S2" and out["review"] == "fail" and out["pushed"] == []


# ---------------------------------------------------------------- studio_lab
@pytest.fixture
def lab(room, monkeypatch):
    setup = dict(id=SID, task="01_ignite", approved=True, state="active", active_run=RID, gpu_seconds=3600, project_id="proj-x")
    E.write(E.run_path(RID) / "run.json", dict(id=RID, host_session=SID, project_id="proj-x", started=0, events=[], reports={},
                                                 gpu=dict(jobs=[], budget=dict(seconds=3600), available_seconds=3600)))
    monkeypatch.setattr(L.selection, "validate", lambda setup: None)
    return setup


def call(setup, **args):
    return L.dispatch(None, setup, L.Lab.model_validate(args))


def test_lab_route_experience_and_add_need_no_delegation(lab):
    aid = A.start(where="local", method="analysis", step="S2")
    out = call(lab, action="route")
    if ROUTE:
        assert out["workflow"]["tasks"].keys() == {"01_ignite"} and out["progress"]["current"] == "S2"
        assert "推荐路线" in out["text"] and isinstance(out["settled"], list)
    exp = call(lab, action="experience", segment="托", query="小指 没有力")
    assert set(exp) >= {"rows", "text", "settled"} and all(x["segment"] == "托" for x in exp["settled"])
    if ROUTE:
        assert exp["rows"] and exp["rows"][0]["id"] in exp["text"]
        assert P.pushed(E.home())[-1] == dict(P.pushed(E.home())[-1], attempt=None, why="lookup",
                                              rows=[r["id"] for r in exp["rows"]])
    assert "settled" not in call(lab, action="experience", step="S3")
    none = call(lab, action="experience", query="zzzz qqqq")
    assert none["rows"] == [] and "换几个关键词" in none["note"]
    one = call(lab, action="experience", row_id="托-18")
    assert "index" not in one and "index" in exp
    row = dict(phenomenon="松手后枪滑出桌沿", judgment="后撤太快", adjustment="先松指再后撤", confirm="枪停稳",
               result="停稳了", attempt=aid)
    added = call(lab, action="experience_add", segment="推", row=row)
    assert added["task"] == "01_ignite" and added["segment"] == "推" and P.new_rows(E.home())[-1]["id"] == added["id"]
    for bad in (dict(action="experience_add"), dict(action="experience_add", row=dict(phenomenon="只有现象", step="S3"))):
        with pytest.raises(ValueError):call(lab, **bad)
    with pytest.raises(ValueError):L.Lab.model_validate(dict(action="experience", limit=13))
    assert "experience_add" in L.catalog(E.read(E.run_path(RID) / "run.json"))


def test_lab_errors_come_back_as_tool_errors(lab):
    from studio_session import gateway as G
    host = SimpleNamespace(dispatch=lambda svc, name, args: call(lab, **args))
    out = G.SessionGateway._call(host, None, "studio_lab", dict(action="experience_add", row=dict(phenomenon="x", step="S3")))
    assert out["ok"] is False and "缺少必填项" in out["error"]["message"]


def test_lab_without_a_route(lab, no_route):
    assert call(lab, action="route") == dict(workflow=None, note="这个安装没有随包的推荐路线")
    out = call(lab, action="experience", step="S3")
    assert out["rows"] == [] and out["note"]
    aid = call(lab, action="record", step="S3", attempt=dict(where="local", method="analysis"))["attempt_id"]
    assert A.get(aid)["step"] == "S3"
    out = call(lab, action="record", step="第三步：修参考（运动学）", phenomenon="z" * 400, attempt=dict(where="local", method="analysis"))
    att = A.get(out["attempt_id"])
    assert "step" not in att and len(att["phenomenon"]) == 300 and len(out["notes"]) == 2


def test_finished_job_reply_carries_the_flow_once_logged(lab):
    aid = A.start(where="platform-job", method="feedback-controller", step="S5", status="finished",
                  result=dict(funnel=[dict(event="left_lift", state="fail")], first_failure="left_lift"))
    j = dict(id="1221-000001-bbbbbb", action="probe", status="completed", attempt=aid)
    s = dict(gpu=dict(jobs=[j]))
    out = L.poll(None, s, lab, j["id"])
    again = L.poll(None, s, lab, j["id"])
    if not ROUTE:
        assert "flow" not in out
        return
    flow = out["flow"]
    assert {x["id"] for x in flow["segments"]} >= {"推", "托"} and "出口检查" in flow["step"] and "experience" in flow["hint"]
    assert again["flow"] == flow
    assert [p for p in P.pushed(E.home()) if p["why"] == "funnel:left_lift"] == [
        dict(P.pushed(E.home())[0], attempt=aid, rows=[], why="funnel:left_lift")]
    # No first failure, a busy job, or an event outside every segment: no flow key.
    A.update(aid, result=dict(first_failure=None))
    assert "flow" not in L.poll(None, s, lab, j["id"])
    A.update(aid, result=dict(first_failure="没有这个事件"))
    assert "flow" not in L.poll(None, s, lab, j["id"])
