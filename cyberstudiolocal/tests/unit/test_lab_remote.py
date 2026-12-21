"""./remote against a local stand-in for the server: same scripts, run by bash on this machine.

setsid, timeout and nvidia-smi are small shims on PATH (macOS has none of them); everything else, rsync
included, is the real thing. No ssh, no model, no GPU.
"""
import json
import os
from pathlib import Path
import sys
import time

import pytest

from studio_session import attempts as A, env as E, lab_remote as L, lab_workspace as W

SID = "studio-1221-000000-abcdef"
KIT = "ab12" * 16


def _shims(folder):
    folder.mkdir()
    (folder / "setsid").write_text('#!/bin/sh\n[ "$1" = "-f" ] && shift\n"$@" &\n')
    (folder / "timeout").write_text("#!" + sys.executable + "\n"
        "import os,sys\nargs=[a for a in sys.argv[1:] if not a.startswith('--')][1:]\n"
        "os.setpgid(0,0)\nos.execvp(args[0],args)\n")
    (folder / "nvidia-smi").write_text('#!/bin/sh\ncase "$*" in\n'
        '  *compute-apps*) echo "GPU-b" ;;\n'
        '  *index,uuid,memory.used*) printf "0, GPU-a, 1\\n1, GPU-b, 3000\\n2, GPU-c, 2\\n" ;;\n'
        '  *) printf "0\\n1\\n2\\n" ;;\nesac\n')
    for f in folder.iterdir():
        f.chmod(0o755)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    from cyberstudio.ops.jobs import Remote
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    _shims(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    server = tmp_path / "srv"
    inputs = server / "openlab-v1" / ("inputs-" + KIT[:12])
    inputs.mkdir(parents=True)
    (inputs / "kit.json").write_text("{}")
    (inputs / "scene.xml").write_text("<mujoco/>")
    ws = tmp_path / "ws"
    (ws / "inputs").mkdir(parents=True)
    (ws / "inputs" / "02_chair-ego.mp4").write_bytes(b"video")
    (ws / "results").mkdir()
    (ws / "results" / "big.npz").write_bytes(b"x")
    (ws / "job.py").write_text(
        "import os,sys,json\nfrom pathlib import Path\n"
        "print('cpus',os.cpu_count(),'gpu',repr(os.environ.get('CUDA_VISIBLE_DEVICES')),'where',os.environ.get('CYBERSTUDIO_WHERE'))\n"
        "assert Path('inputs/scene.xml').is_file()\n"
        "Path('out/score.json').write_text(json.dumps({'score':1.5}))\n"
        "Path('curve.jsonl').write_text('{\"iteration\":0,\"best\":1.5}\\n')\n"
        "from studio_session import attempts\n"
        "attempts.start(where='server',method='policy-search',title='inner',curves=[dict(kind='search',path='curve.jsonl')])\n"
        "sys.exit(int(sys.argv[1]) if len(sys.argv)>1 else 0)\n")
    setup = dict(id=SID, fresh=True, kit=KIT, task="02_chair", gpu_seconds=3 * 3600)
    cfg = dict(host="localhost", work=str(server / "jobs"), python=sys.executable, root="/unused", gpu="7")
    return L.Lab(SID, setup=setup, cfg=cfg, ws=ws, remote=Remote("localhost"))


def _wait(lab, name, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rec = next(r for r in lab.refresh() if r["name"] == name)
        if rec["status"] in L.DONE:return rec
        time.sleep(.2)
    raise AssertionError("运行没有结束")


def test_run_records_pulls_and_adopts(lab):
    rec = lab.run(["--", "python", "job.py"], name="probe", method="policy-search", reason="冒烟")
    assert rec["gpus"] == [] and rec["status"] == "running"
    mirror = Path(lab.mirror)
    assert (mirror / "job.py").is_file() and (mirror / "inputs" / "scene.xml").is_symlink()
    assert not (mirror / "results").exists() and not (mirror / "inputs" / "02_chair-ego.mp4").exists()
    assert (mirror / ".studio" / "studio_session" / "attempts.py").is_file()
    done = _wait(lab, "probe")
    assert done["status"] == "finished" and done["exit_code"] == 0 and done["pulled"] == "remote-runs/probe"
    local = lab.ws / "remote-runs" / "probe"
    log = (local / "run.log").read_text()
    assert "where server" in log and "gpu ''" in log and "Is a directory" not in log
    assert (local / "started").read_text().strip().isdigit() and "pid" not in A.get(rec["attempt"])["artifacts"]["files"]
    assert json.loads((local / "out" / "score.json").read_text()) == {"score": 1.5}
    assert not any(p.is_symlink() for p in local.rglob("*")) and not (local / "job.py").exists()
    rows = {a["id"]: a for a in A.load()}
    att = rows[rec["attempt"]]
    assert att["where"] == "server" and att["method"] == "policy-search" and att["status"] == "finished"
    assert att["exit_code"] == 0 and att["cost"]["gpu_seconds"] == 0 and att["scripts"]["entry"] == "job.py"
    assert "out/score.json" in att["artifacts"]["files"] and att["remote_run"]["dir"].endswith("runs-" + SID + "/probe")
    inner = [a for a in rows.values() if a.get("title") == "inner"]
    assert len(inner) == 1 and inner[0]["parent"] == rec["attempt"] and inner[0]["status"] == "finished"
    assert inner[0]["curves"][0]["path"] == "remote-runs/probe/curve.jsonl"
    assert lab.news()[0]["name"] == "probe" and not lab.waiting()
    lab.mark_notified(["probe"])
    assert not lab.news()
    # The agent attaches its own result and a pulled curve; acceptance fields are not writable this way.
    (lab.ws / "result.json").write_text(json.dumps(dict(result=dict(funnel=[dict(name="双手同时受力", state="fail")]),
                                                         curves=[dict(kind="search", path="curve.jsonl")])))
    lab.report("probe", "result.json")
    att = A.get(rec["attempt"])
    assert att["result"]["funnel"][0]["state"] == "fail" and att["curves"][0]["path"] == "remote-runs/probe/curve.jsonl"
    (lab.ws / "bad.json").write_text(json.dumps(dict(result={}, verdict="pass")))
    with pytest.raises(ValueError):lab.report("probe", "bad.json")
    (lab.ws / "plain.json").write_text(json.dumps(dict(success_rate=.25)))
    lab.report(rec["attempt"], "plain.json")
    assert A.get(rec["attempt"])["result"] == {"success_rate": .25}


def test_failure_gpus_and_budget(lab):
    bad = lab.run(["python", "job.py", "3"], name="bad")
    assert _wait(lab, "bad")["status"] == "failed"
    assert A.get(bad["attempt"])["exit_code"] == 3 and A.get(bad["attempt"])["note"] == "未声明方法类别"
    first = lab.run(["sleep", "5"], name="g1", gpus="auto", method="rl-neural", hours=.5)
    second = lab.run(["sleep", "5"], name="g2", gpus="auto", method="rl-neural", hours=.5)
    assert first["gpus"] == ["0"] and second["gpus"] == ["2"]          # GPU 1 has a process: never taken
    with pytest.raises(Exception, match="空闲显卡不够"):
        lab.run(["sleep", "1"], name="g3", gpus="auto", hours=.1)
    with pytest.raises(Exception, match="显卡 1 不空闲"):
        lab.run(["sleep", "1"], name="g4", gpus="1", hours=.1)
    failed = [a for a in A.load() if a.get("title") in ("g3", "g4")]
    assert len(failed) == 2 and all(a["status"] == "failed" for a in failed)
    b = lab.budget()
    assert b["remote_s"] >= 3600 and b["remaining_s"] == 3 * 3600 - b["remote_s"]
    with pytest.raises(ValueError, match="extend"):
        lab.run(["sleep", "1"], name="huge", hours=3)
    L.extend(SID, 4 * 3600)
    assert lab.budget()["remaining_s"] > 3 * 3600
    assert lab.stop("g1") in ("STOPPED", "KILLED")
    assert lab.record("g1")["status"] == "stopped" and A.get(first["attempt"])["status"] == "stopped"
    # The released lock lets the next request take GPU 0 again.
    third = lab.run(["true"], name="g5", gpus="auto", hours=.1)
    assert third["gpus"] == ["0"]
    assert lab.stop_all().keys() >= {"g2"}
    assert {r["status"] for r in lab.records()} <= set(L.DONE) | {"running"}


def test_one_ledger_with_platform_jobs(lab, monkeypatch):
    jobs = [dict(reserved_seconds=3 * 3600 - 90)]
    monkeypatch.setattr(lab, "platform_jobs", lambda:jobs)
    assert lab.budget() == dict(authorized_s=3 * 3600, granted_s=3 * 3600, extended_s=0, platform_s=3 * 3600 - 90,
                                remote_s=0, remaining_s=90)
    tail = lab.run(["true"], name="tail")                 # without --hours: what is left, when under the default
    assert tail["reserved_s"] == 90
    with pytest.raises(ValueError, match="平台作业 10710，./remote 运行 90"):
        lab.run(["true"], name="more")
    assert not lab._file("more").exists() and [a for a in A.load() if a.get("title") == "more"] == []
    # The platform job settles at 10 minutes and the run at its wall time: the rest is free again at once.
    jobs[0]["seconds"] = 600
    done = _wait(lab, "tail")
    assert lab.budget()["remaining_s"] == 3 * 3600 - 600 - done["wall_s"]
    L.extend(SID, 1800)
    b = lab.budget()
    assert b["extended_s"] == 1800 and b["remaining_s"] == 3 * 3600 + 1800 - 600 - done["wall_s"]
    assert "其中终端延长 1800" in L.describe(lab)


def test_ledger_reads_the_session_platform_jobs(tmp_path, monkeypatch):
    from studio_session import selection as S
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    rid = "1221-000000-aaaaaa"
    E.write(S._path(SID), dict(id=SID, active_run=rid))
    E.write(E.run_path(rid) / "run.json", dict(gpu=dict(jobs=[dict(reserved_seconds=900), dict(reserved_seconds=600, seconds=40)])))
    lab = L.Lab(SID, setup=dict(id=SID, fresh=True, kit=KIT, task="02_chair", gpu_seconds=3600),
                cfg=dict(host="localhost", work=str(tmp_path / "jobs"), python=sys.executable), ws=tmp_path / "ws", remote=object())
    E.write(lab._file("r1"), dict(name="r1", status="running", reserved_s=300))
    E.write(lab._file("r2"), dict(name="r2", status="stopped", reserved_s=7200, wall_s=25))
    assert lab.budget() == L.ledger(SID, 3600, lab.platform_jobs()) == dict(
        authorized_s=3600, granted_s=3600, extended_s=0, platform_s=940, remote_s=325, remaining_s=3600 - 940 - 325)
    with pytest.raises(ValueError, match="不够这次申请的 7200 秒"):lab._fit(2)
    assert lab._fit(None) == 3600 - 940 - 325


def test_push_media_and_names(lab):
    lab.ensure_inputs()
    lab.push()
    assert lab.push_media() == ["02_chair-ego.mp4"]
    assert (Path(lab.mirror) / "inputs" / "02_chair-ego.mp4").read_bytes() == b"video"
    with pytest.raises(ValueError):lab.push_media(["job.py"])
    with pytest.raises(ValueError):lab.run(["true"], name="../x")
    with pytest.raises(ValueError):lab.run(["true"], gpus="all")
    with pytest.raises(ValueError):lab.run(["true"], method="magic")
    assert "还没有运行" in L.describe(lab, [])


def test_workspace_launchers(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    ws = tmp_path / "ws"
    ws.mkdir()
    W.launchers(ws, SID)
    remote, research = (ws / "remote").read_text(), (ws / "research").read_text()
    assert "studio_session.lab_remote --session " + SID in remote and "studio_session.research_run" in research
    assert str(E.home()) in remote and os.access(ws / "remote", os.X_OK)
    (ws / "research").write_text("#!/bin/sh\nexec python \"$@\"\n")
    W.launchers(ws, SID)
    assert (ws / "research").read_text() == research


def test_cli_run_status_and_errors(lab, monkeypatch, capsys):
    monkeypatch.setattr(L.Lab, "load", classmethod(lambda cls, sid, remote=None: lab))
    assert L.main(["--session", SID, "run", "--name", "cli", "--method", "analysis", "--reason", "核数",
                   "--", "python", "job.py"]) == 0
    assert "已启动 cli · CPU" in capsys.readouterr().out
    _wait(lab, "cli")
    assert L.main(["--session", SID, "status"]) == 0
    out = capsys.readouterr().out
    assert "cli" in out and "finished" in out and "授权剩" in out and lab.record("cli")["seen"]
    assert not lab.news()                       # the agent already looked at it: no wake-up for this one
    assert L.main(["--session", SID, "logs", "cli"]) == 0 and "where server" in capsys.readouterr().out
    assert L.main(["--session", SID, "run", "--gpus", "everything", "--", "true"]) == 2
    assert "--gpus" in capsys.readouterr().err


def test_cli_run_route_fields_and_report_funnel_hint(lab, monkeypatch, capsys):
    from studio_session import playbook as P
    monkeypatch.setattr(L.Lab, "load", classmethod(lambda cls, sid, remote=None: lab))
    assert L.main(["--session", SID, "run", "--name", "st", "--method", "analysis", "--step", "S3", "--segment", "椅",
                   "--phenomenon", "扶手没受力", "--", "python", "job.py"]) == 0
    out = capsys.readouterr().out
    rec = lab.record("st")
    att = A.get(rec["attempt"])
    assert (att["step"], att["segment"], att["phenomenon"]) == ("S3", "椅", "扶手没受力")
    assert out.index("已启动 st") < out.index("── 流程 ──") or not P.steps()
    _wait(lab, "st")
    capsys.readouterr()
    assert L.main(["--session", SID, "run", "--name", "nostep", "--", "python", "job.py"]) == 0
    assert ("没写 --step" in capsys.readouterr().out) == bool(P.steps())
    _wait(lab, "nostep")
    assert L.main(["--session", SID, "run", "--name", "longtag", "--step", "第三步：修参考（运动学）", "--phenomenon", "x" * 400,
                   "--", "python", "job.py"]) == 0
    assert "没写进记录" in capsys.readouterr().out
    att = A.get(lab.record("longtag")["attempt"])
    assert "step" not in att and len(att["phenomenon"]) == 300
    _wait(lab, "longtag")
    monkeypatch.chdir(lab.ws)
    (lab.ws / "ff.json").write_text(json.dumps(dict(result=dict(first_failure="chair_moved"))))
    assert L.main(["--session", SID, "report", "st", "ff.json"]) == 0
    out = capsys.readouterr().out
    if P.steps():
        assert "chair_moved" in out and "这一段的要点" in out and P.pushed(E.home())[-1]["why"] == "funnel:chair_moved"
    (lab.ws / "plain.json").write_text(json.dumps(dict(result=dict(score=1))))
    assert L.main(["--session", SID, "report", "st", "plain.json"]) == 0
    assert "── 流程 ──" not in capsys.readouterr().out
