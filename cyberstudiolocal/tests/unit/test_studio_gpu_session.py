"""Isolated T2a session transport tests. No subprocess, server, model or GPU."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile

import pytest

from studio_session import env as E, gpu_remote as G, gpu_job as J, selection as S


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    root = tmp_path / "fixture"
    for rel in ("assets/scene.xml", "reference/robot_seed.npz"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"test-only")
    E.write(root / "manifest.json", {"scene_id": "F501", "robot": "Apollo + CyberHand"})
    E.write(E.home() / "room.json", dict(package=str(root), assets={}, scene_sha256=E.sha(root / "assets/scene.xml"),
                                        seed_sha256=E.sha(root / "reference/robot_seed.npz")))
    cfg = G.validate("fixture-only", "/fixture/training", "/fixture/jobs", "/fixture/python", "7")
    E.write(G._profile_path(), cfg)
    stub = {str(p): "a" * 64 for p in J.WEIGHTS.values()}
    monkeypatch.setattr(J, "BUNDLE", G._digest(stub))
    runner = (Path(J.__file__).read_text().partition("# END_PORTABLE_RUNNER")[0]
              + '\nif __name__ == "__main__":\n    sys.exit(main())\n').encode()
    digest = hashlib.sha256(runner).hexdigest()
    with zipfile.ZipFile(E.home() / "t2a.zip", "x") as archive:
        archive.writestr("run_t2a.py", runner)
        archive.writestr("manifest.json", J._compact(dict(
            runner_sha256=digest, assets=stub, bundle=J.BUNDLE, evaluation=J.EVAL, training=J.TRAIN)))
    def denied(*args, **kwargs):
        pytest.fail("Unexpected process or network call")
    monkeypatch.setattr(G, "_ssh", denied)
    monkeypatch.setattr(G.subprocess, "run", denied)
    # No network, staging, subprocess or wait. Only check the generated command and job metadata.
    monkeypatch.setattr(G.time, "sleep", lambda _: None)
    s = S.create("Codex", "Apollo", "CyberHand", "server", S.REMOTE[0], cfg)
    return s["id"]


class Stub:
    """Emulate only the transport boundary. All files and identifiers are real local fixtures."""
    def __init__(self, sid):
        self.sid = sid
        self.checks = 0
        self.launches = []
        self.polls = []
        self.progress = False
        self.on_launch = None
        self.block = False
        self.bad_initial = False

    def __call__(self, cfg, script):
        assert cfg == G.profile()
        key = re.search(r"/cyberstudio-(\d{4}-\d{6}-[a-f0-9]{6})", script)[1]
        runner, meta = G._package()
        hashes = json.loads(meta)["assets"]
        if "run_t2a.py check" in script:
            assert "--execute" not in script
            self.checks += 1
            return json.dumps(dict(status="dry_run", action="check", executed=False, bundle=J.BUNDLE,
                                   assets=len(hashes), ready=not self.block, blockers=["fixture"] if self.block else []))
        record = G._read(key, cfg)
        assert record["session"] == self.sid and record["study"] == G.session_study(self.sid)["id"]
        stage = record["stage"]
        if "nohup" in script:
            assert self.checks and "--authorized --execute" in script and "--gpu 7" in script
            assert E.read(G._queue(self.sid))["jobs"][stage] == key
            assert G.session_study(self.sid)["status"] == "running"
            self.launches.append(stage)
            if self.on_launch:
                self.on_launch(key)
            return "123456"
        self.polls.append(stage)
        if not self.progress:
            self.progress = True
            return json.dumps(dict(iteration=25, sim_steps=3333))
        doc = dict(schema="T2aJob.v1", status="completed", action=record["job"], bundle=J.BUNDLE,
                   task_success=None, environment={"cuda_verified": True},
                   input_checkpoints={name:hashes[str(p)] for name,p in J.WEIGHTS.items()},
                   runner_sha256=hashlib.sha256(runner).hexdigest())
        if record["job"] in J.TRAINERS:
            doc.update(training=J.TRAIN, checkpoint_sha256=G._digest(stage), logged_sim_steps=5100)
        else:
            parent = G._read(record["parent"], cfg)
            ids = [1, 3] if stage == "base_check" else [2, 3, 4]
            initial = "b" if self.bad_initial and stage == "contact_check" else "a"
            doc.update(parent_receipt_sha256=parent["receipt_sha256"], protocol=J.EVAL,
                       metrics={"trained": dict(checkpoint_sha256=parent["summary"]["checkpoint_sha256"],
                           n=32, completed=6, held=5, index_press_while_held=5,
                           original_success=5, combined=len(ids), combined_ids=ids, initial_sha256=initial * 64)})
        return json.dumps(doc)


def test_session_preview_never_uses_global_history(configured, capsys):
    sid = configured
    E.write(E.home()/"rl-study"/"last.json", {"id": "different", "status": "completed"})
    assert G.main(["compare", "--session", sid]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not plan["executed"] and plan["study"] is None
    assert plan["command"].endswith(f"compare --session {sid} --execute")
    assert not G._queue(sid).exists()
    assert all(G.session_study(x) is None for x in (None, "", sid, "../untrusted", "studio-0101-010000-abcdef"))
    with pytest.raises(ValueError):
        G.compare(execute=True, session="../untrusted")
    with pytest.raises(ValueError):
        G.compare(execute=True, session=sid, resume=E.make_id())


@pytest.mark.parametrize("change", ["profile", "gpu", "host", "device", "scope", "scene", "reference", "archive"])
def test_binding_checks_before_transport(configured, change):
    sid = configured
    if change == "profile":
        E.write(G._profile_path(), G.profile() | {"work": "/different"})
    elif change in ("scene", "reference"):
        (E.package() / ("assets/scene.xml" if change == "scene" else "reference/robot_seed.npz")).write_bytes(b"changed")
    elif change == "archive":
        (E.home()/"t2a.zip").write_bytes(b"bad")
    else:
        s = S.read(sid)
        s[change] = "other"
        E.write(S._path(sid), s)
    with pytest.raises(ValueError):
        G.compare(execute=True, session=sid)


def test_preflight_and_idempotency(configured, monkeypatch):
    sid = configured
    stub = Stub(sid)
    monkeypatch.setattr(G, "_ssh", stub)
    stub.block = True
    with pytest.raises(ValueError, match="预检"):
        G.compare(execute=True, session=sid)
    assert not stub.launches and G.session_study(sid)["status"] == "failed"
    stub.block = False
    seen = []
    def progress(_):
        seen.append(G.session_study(sid))
    monkeypatch.setattr(G.time, "sleep", progress)
    def duplicate(_):
        with pytest.raises(ValueError, match="已有终端"):
            G.compare(execute=True, session=sid)
    stub.on_launch = duplicate
    result = G.compare(execute=True, session=sid)
    assert result["status"] == "completed"
    assert stub.checks == 2 and stub.launches == list(dict(G.STEPS))
    assert seen[0]["iteration"] == 25 and seen[0]["sim_steps"] == 3333
    public = G.session_study(sid)
    assert set(public) == {"id", "stage", "status", "iteration", "sim_steps", "result"}
    assert public["result"] == dict(base=dict(combined=2,n=32), contact=dict(combined=3,n=32), delta_pp=3.125)
    assert not (E.home()/"rl-study"/"last.json").exists()
    monkeypatch.setattr(G, "_ssh", lambda *a: pytest.fail("Already complete"))
    assert G.compare(execute=True, session=sid) == result
    other = S.create("Claude Code", "Apollo", "CyberHand", "server", S.REMOTE[0], G.profile())
    assert G.session_study(other["id"]) is None
    E.write(G._queue(other["id"]), E.read(G._queue(sid)))
    assert G.session_study(other["id"]) is None
    with pytest.raises(ValueError):
        G.compare(execute=True, session=other["id"])
    E.write(G._profile_path(), G.profile() | {"gpu": "3"})
    assert G.session_study(sid) is None


def test_disconnect_after_launch_recovers_existing_job(configured, monkeypatch):
    sid = configured
    stub = Stub(sid)
    def timeout(_):
        if len(stub.launches) == 3:
            raise subprocess.TimeoutExpired("fixture", 5)
    stub.on_launch = timeout
    monkeypatch.setattr(G, "_ssh", stub)
    with pytest.raises(subprocess.TimeoutExpired):
        G.compare(execute=True, session=sid)
    held = G.session_study(sid)
    assert held["stage"] == "contact" and held["status"] == "interrupted"
    with pytest.raises(ValueError, match="恢复编号"):
        G.compare(execute=True, session=sid, resume=E.make_id())
    before = E.read(G._queue(sid))
    E.write(G._queue(sid), before | {"status": "running"})
    assert G.session_study(sid)["status"] == "interrupted"
    done = G.compare(execute=True, session=sid)
    assert done["id"] == held["id"] and done["status"] == "completed"
    assert stub.launches == list(dict(G.STEPS)) and stub.checks == 2
    assert stub.polls.count("base") == 2
    assert stub.polls.count("base_check") == 1


def test_incompatible_evaluations_have_no_result(configured, monkeypatch):
    stub = Stub(configured)
    stub.bad_initial = True
    monkeypatch.setattr(G, "_ssh", stub)
    with pytest.raises(ValueError, match="初态"):
        G.compare(execute=True, session=configured)
    status = G.session_study(configured)
    assert status["status"] == "failed" and "result" not in status


def test_reconfigured_between_plan_and_preflight(configured):
    before = G.profile()
    E.write(G._profile_path(), before | {"host": "other-fixture"})
    with pytest.raises(ValueError, match="服务器配置"):
        G.submit("check", expected_profile=before)
    assert not (E.home() / "remote-jobs").exists()


def test_wrong_result_hidden(configured, monkeypatch):
    monkeypatch.setattr(G, "_ssh", Stub(configured))
    G.compare(execute=True, session=configured)
    path = G._queue(configured)
    doc = E.read(path)
    doc["result"]["id"] = E.make_id()
    E.write(path, doc)
    assert G.session_study(configured) is None
