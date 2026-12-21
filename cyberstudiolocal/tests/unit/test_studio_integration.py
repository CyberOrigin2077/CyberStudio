"""Rules that span the research-session modules (integration review, 12-21).

Every writer of attempts.jsonl keeps platform fields to the platform: studio.record, ./remote report and the
records ./remote adopts from the server cannot write a verdict or job id, claim a platform job, or edit one.
The guide names what the kit really carries (v2 keeps the colleague seed inside source.npz), and the
workspace copies the curve files platform jobs bring back. No server, no simulation.
"""
import importlib.util
import json
from pathlib import Path
import shutil
import sys

import pytest

from studio_session import attempts as A, env as E, fresh as F, lab_remote as R, lab_workspace as W

HERE = Path(A.__file__).resolve().parent
SID = "studio-1221-000000-abcdef"
NAMES = ("studio", "lab_physics", "lab_program", "lab_gait", "lab_scan", "lab_pyctrl", "lab_search")


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    for k in ("CYBERSTUDIO_WHERE", "CYBERSTUDIO_SEARCH_WORKERS"):monkeypatch.delenv(k, raising=False)
    return tmp_path


@pytest.fixture
def studio(room, monkeypatch):
    ws = room / "workspace"
    ws.mkdir()
    shutil.copyfile(HERE / "lab_sdk.py", ws / "studio.py")
    for name in ("lab_physics.py", "lab_program.py", "lab_gait.py", "lab_scan.py", "lab_pyctrl.py"):
        shutil.copyfile(HERE / name, ws / name)
    (ws / "task.json").write_text(json.dumps(dict(task="02_chair")))
    monkeypatch.chdir(ws)
    monkeypatch.syspath_prepend(str(ws))
    for n in NAMES:monkeypatch.delitem(sys.modules, n, raising=False)
    spec = importlib.util.spec_from_file_location("studio", ws / "studio.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["studio"] = module
    spec.loader.exec_module(module)
    yield module
    for n in NAMES:sys.modules.pop(n, None)


def test_studio_record_keeps_platform_fields_to_the_platform(studio):
    job = A.start(where="platform-job", method="rl-neural", control_source="platform", title="平台复验")
    for kw in (dict(verdict="通过"), dict(job_id="1221-000000-abcdef"), dict(id="att-1221-000000-000001"),
               dict(where="platform-job"), dict(source="platform"), dict(control_source="platform")):
        with pytest.raises(ValueError):studio.record("自报", "other", **kw)
    with pytest.raises(ValueError, match="平台"):studio.record(attempt=job, status="finished", result=dict(task_success=True))
    with pytest.raises(ValueError, match="没有这条"):studio.record(attempt="att-1221-000000-ffffff", status="finished")
    own = studio.record("自己的分析", "analysis", evidence="kinematic")
    studio.record(attempt=own, status="finished", result=dict(note="ok"))
    assert A.get(own)["status"] == "finished" and A.get(job)["status"] == "running" and "result" not in A.get(job)


def test_remote_report_and_adoption_leave_platform_records_alone(room):
    ws = room / "ws"
    ws.mkdir()
    lab = R.Lab(SID, setup=dict(id=SID, fresh=True, kit="ab" * 32, task="02_chair", gpu_seconds=60),
                cfg=dict(host="localhost", work=str(room / "srv" / "jobs"), python=sys.executable), ws=ws, remote=object())
    (ws / "r.json").write_text(json.dumps(dict(result=dict(task_success=True))))
    job = A.start(where="platform-job", method="rl-neural", control_source="platform")
    with pytest.raises(ValueError, match="平台"):lab.report(job, "r.json")
    own = A.start(where="server", method="other")
    lab.report(own, "r.json")
    assert A.get(own)["result"] == {"task_success": True} and "result" not in A.get(job)
    # A record the command wrote on the server joins as a child; platform-only fields are dropped on the way.
    inner = ws / "remote-runs" / "r01" / "out"
    inner.mkdir(parents=True)
    (inner / "attempt.json").write_text(json.dumps(dict(id="att-1221-000001-abcdef", where="server", method="policy-search",
                                                        status="finished", verdict="通过", job_id="1221-000000-abcdef")))
    assert lab.adopt(dict(name="r01", attempt=own, dir="/srv/runs/r01", status="finished", method="other")) == ["att-1221-000001-abcdef"]
    child = A.get("att-1221-000001-abcdef")
    assert child["parent"] == own and "verdict" not in child and "job_id" not in child


def test_guide_names_the_seed_where_the_kit_keeps_it(room, monkeypatch):
    kit = room / "kit"
    kit.mkdir()
    monkeypatch.setattr(E, "package", lambda:kit)
    files = {"source.npz": "a", "tasks.json": "b", "scene.xml": "c", "DATA.md": "d", "KIT.md": "e"}
    (kit / "kit.json").write_text(json.dumps(dict(schema="F501.Demonstration.v2", files=files, reference_default="robot_seed")))
    text = F._inputs(dict(task="02_chair"))
    assert "robot_seed" in text and "robot_seed.npz" not in text and "KIT.md" in text and "DATA.md" in text
    assert "参考动作用它" not in text
    (kit / "kit.json").write_text(json.dumps(dict(schema="F501.Demonstration.v1", files={"source.npz": "a"})))
    text = F._inputs(dict(task="02_chair"))
    assert "robot_seed" not in text and "参考动作用它" in text and "DATA.md" not in text


def test_workspace_sync_copies_platform_curves(room):
    rid, jid = "1221-000000-aaaaaa", "1221-000001-bbbbbb"
    folder = E.run_path(rid)
    (folder / jid).mkdir(parents=True)
    for name in ("receipt.json", "replay.npz", "nominal.npz", "train_log.jsonl"):
        (folder / jid / name).write_text("x")
    job = dict(id=jid, action="verify", status="completed", reason="复验", request=dict(config={}))
    job.update(seconds=600)
    E.write(folder / "run.json", dict(id=rid, gpu=dict(available_seconds=10, budget=dict(seconds=3600), jobs=[job])))
    R.extend(SID, 1800)                     # granted after run.json last moved: ledger.json still counts it
    W.sync(dict(id=SID, active_run=rid))
    got = {p.name for p in (W.area(SID) / "results" / jid).iterdir()}
    assert {"nominal.npz", "train_log.jsonl", "replay.npz", "receipt.json", "settings.json"} <= got
    money = E.read(W.area(SID) / "ledger.json")
    assert money["available_seconds"] == money["server_time"]["remaining_s"] == 3600 + 1800 - 600
