"""The Claude desktop app as research host: prepare-app writes the workspace files a new app conversation needs
and starts no host; watch finds that conversation's process, guards it, keeps the dashboard, ./remote runs and
platform jobs current, and ends with the host or the research. No model, server or real host process."""
import json
from pathlib import Path
import shlex
import subprocess
import sys

import pytest

from studio_session import app_mode as M, env as E, fresh as F, host_guard as H, launcher, lab_workspace as W
from studio_session import recipes, selection as S
from tests.unit.test_studio_fresh_research import lab  # noqa: F401  (real-kit fixture, skips without a kit)

SID = "studio-1221-000000-abcdef"
RUN = "1221-000000-aaaaaa"
JOB = "1221-000001-bbbbbb"
APP = "/Users/u/Library/Application Support/Claude/claude.app/Contents/MacOS/claude --output-format stream-json --verbose"
CORE = {"f501-new-chair-armrest": "mem-0001", "f501-compute-parallel-search": "mem-0002"}


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    (tmp_path / "room").mkdir()
    return tmp_path / "room"


def _setup(**kw):
    return dict(id=SID, fresh=True, host="Claude Code", recipe="full-chair", task=E.B, title="双手拉出椅子", scene="F501",
                server="fuwuqi", gpu="7", gpu_seconds=1800, mission=dict(goal="把椅子拉出来"), active_run=None,
                project_id=None, approved=False, state="ready", scope="gpu", core=CORE) | kw


# ---------------------------------------------------------------- prepare-app
@pytest.fixture
def prepared(room, monkeypatch):
    calls = {}

    def create(profile, host, key, seconds):
        calls["create"] = (host, key, seconds)
        print("  独立空库已核对")                   # preparation chatter must not reach stdout
        E.write(S._path(SID), _setup())
        return _setup()

    def ready(s):
        s = S.update(s["id"], state="active", active_run=RUN, project_id="proj-1")
        E.write(E.run_path(RUN) / "run.json", dict(id=RUN, status="running", gpu=dict(jobs=[])))
        path = W.area(SID)
        path.mkdir(parents=True)
        return s, None, E.run_path(RUN), None, path
    monkeypatch.setattr(F, "create", create)
    def approve(sid):
        E.write(S._path(sid), S.read(sid) | dict(approved=True))
        return S.read(sid)
    monkeypatch.setattr(S, "approve", approve)
    monkeypatch.setattr(F, "_ready", ready)
    monkeypatch.setattr(F, "refresh", lambda s, state: calls.setdefault("refresh", s["id"]))
    E.write(room / "first-use.json", dict(kit="/kit", digest="d" * 64, server={}, runs=str(room.parent / "runs"), active=True))
    return calls


def test_prepare_app_writes_mcp_settings_and_brief_without_a_host(prepared, room, capsys, monkeypatch):
    monkeypatch.setattr(launcher, "_command", lambda *a, **kw: pytest.fail("prepare-app starts no host"))
    assert F.main(["prepare-app", "--task", "chair", "--minutes", "30"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert prepared["create"] == ("Claude Code", "full-chair", 1800) and prepared["refresh"] == SID
    ws = W.area(SID)
    assert out == dict(session=SID, workspace=str(ws), brief=str(ws / "BRIEF.md"), dashboard=str(room / "index.html"),
                       room=str(room))
    server = json.loads((ws / ".mcp.json").read_text())["mcpServers"]["cyberstudio"]
    assert server == {"type": "stdio", **launcher._mcp("claude-code", SID)}
    assert server["command"] == sys.executable and server["args"][-4:] == ["--host", "claude-code", "--session", SID]
    assert server["env"]["CYBERSTUDIO_ROOM"] == str(room)
    cfg = json.loads((ws / ".claude" / "settings.json").read_text())
    assert set(cfg) == {"hooks"}                                          # no permission rules, no auto-approved MCP
    assert set(cfg["hooks"]) == {"SubagentStart", "SubagentStop"}
    for rows in cfg["hooks"].values():
        hook = rows[0]["hooks"][0]
        assert hook["type"] == "command" and hook["async"] is True
        assert shlex.split(hook["command"]) == ["env", "CYBERSTUDIO_ROOM=" + str(room), sys.executable, "-B", "-m",
                                                "studio_session.observe", SID]
    # The terminal host inherits the room, so its hook stays as it was.
    assert shlex.split(launcher._hooks(SID)["SubagentStart"][0]["hooks"][0]["command"]) == [
        sys.executable, "-B", "-m", "studio_session.observe", SID]
    text = (ws / "BRIEF.md").read_text()
    s = S.read(SID)
    assert text.startswith("你是本次研究的宿主") and launcher._guide(s) in text and recipes.mission(s) in text
    assert "memory_search(item_id=" in text and all(f"{k}（item_id {v}）" in text for k, v in CORE.items())
    assert s["approved"] and s["state"] == "active" and s["active_run"] == RUN


def test_prepare_app_hands_back_a_failed_preparation(prepared, room, monkeypatch):
    def broken(s):
        S.update(s["id"], state="active")
        raise ValueError("服务器不可达")
    monkeypatch.setattr(F, "_ready", broken)
    with pytest.raises(ValueError):M.prepare({}, "chair", 30)
    assert S.read(SID)["state"] == "returned" and not (W.area(SID) / "BRIEF.md").exists()
    for task, minutes in (("walk", 30), ("chair", 0), ("chair", 1.5)):
        with pytest.raises(ValueError):M.prepare({}, task, minutes)


def test_guide_lists_the_must_read_cards_by_number(room):
    with_ids = F.guide(_setup(id=SID))
    assert "f501-compute-parallel-search（item_id mem-0002）" in with_ids and "limit=3" not in with_ids
    assert "tags=['dynamics'] 或 ['locomotion'] 或 ['compute']" in with_ids and "query=" in with_ids
    bare = F.guide(dict(recipe="full-ignite", server="host", gpu="0", gpu_seconds=100))
    assert all(k in bare for k in F.CORE[E.A]) and "memory_search(item_id=" in bare


# ---------------------------------------------------------------- watch: finding the app conversation
def _listing(ws, *rows):
    return "".join(f"p{pid}\nc{name}\nfcwd\nn{cwd}\n" for pid, name, cwd in rows)


def test_find_host_takes_the_app_process_in_this_workspace(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "link").symlink_to(ws)
    commands = {100: APP, 101: "/usr/local/bin/claude --print", 102: APP, 103: APP, 104: "node x stream-json"}
    monkeypatch.setattr(M, "command_of", lambda pid: commands.get(pid, ""))
    text = _listing(ws, (100, "claude", ws), (101, "claude", ws), (102, "claude", tmp_path), (103, "claude-helper", ws),
                    (104, "node", ws))
    assert M.find_host(ws, text) == [100] and M.find_host(tmp_path / "link", text) == [100]
    assert M.find_host(ws, "") == []


# ---------------------------------------------------------------- watch: the loop beside the host
class Guard:
    def __init__(self, pid, log, limit=None, echo=False):
        self.pid, self.log, self.limit, self.entered, self.cleaned = pid, log, limit or 8192., 0, 0

    def __enter__(self):
        self.entered += 1
        return self

    def __exit__(self, *exc):
        pass

    def cleanup(self):
        self.cleaned += 1
        return [555]


class Client:
    def __init__(self):
        self.polls = 0

    def call(self, tool, args):
        assert tool == "studio_lab" and args == dict(action="poll", job_id=JOB)
        self.polls += 1
        status = "running" if self.polls == 1 else "completed"
        if status == "completed":                      # the platform's poll closes the job and its attempt
            state = E.read(E.run_path(RUN) / "run.json")
            state["gpu"]["jobs"][0]["status"] = "completed"
            E.write(E.run_path(RUN) / "run.json", state)
        return dict(ok=True, result=dict(id=JOB, action="train", status=status, steps=64, memory_id="mem-9"))


class Lab:
    def __init__(self):
        self.runs = [dict(name="r01", status="running", attempt="att-1")]
        self.calls = 0

    def records(self):
        return [dict(r) for r in self.runs]

    def refresh(self, pull=True):
        self.calls += 1
        if self.calls == 2:
            self.runs[0].update(status="finished", exit_code=0)
        return self.records()


@pytest.fixture
def beside(room, monkeypatch):
    E.write(S._path(SID), _setup(active_run=RUN, project_id="proj-1", approved=True, state="returned"))
    job = dict(id=JOB, action="train", status="running", mode="new", planned_steps=128)
    E.write(E.run_path(RUN) / "run.json", dict(id=RUN, status="running", gpu=dict(jobs=[job])))
    W.area(SID).mkdir(parents=True)
    seen = dict(guards=[], refresh=0, sync=0, materialize=0, popen=0, client=Client(), lab=Lab(), alive=3)

    def attach(pid, log, *, limit=None, echo=False):
        seen["guards"].append(Guard(pid, log, limit))
        return seen["guards"][-1]

    def command_of(pid):
        if pid != 4242 or seen["alive"] <= 0:return ""
        seen["alive"] -= 1
        return APP

    class Popen:
        def __init__(self, *a, **kw):
            seen["popen"] += 1

        def poll(self):
            return 0
    monkeypatch.setattr(S, "validate", lambda s: None)
    monkeypatch.setattr(H, "attach", attach)
    monkeypatch.setattr(M, "command_of", command_of)
    monkeypatch.setattr(F, "client_for", lambda s: seen["client"])
    monkeypatch.setattr(F, "_remote", lambda s: seen["lab"])
    monkeypatch.setattr(F, "refresh", lambda s, state: seen.update(refresh=seen["refresh"] + 1))
    monkeypatch.setattr(subprocess, "Popen", Popen)
    monkeypatch.setattr(W, "sync", lambda s: seen.update(sync=seen["sync"] + 1))
    from studio_session import lab_render
    monkeypatch.setattr(lab_render, "materialize", lambda *a: seen.update(materialize=seen["materialize"] + 1))
    monkeypatch.setattr(M.time, "sleep", lambda t: None)
    return seen


def _log():
    return [json.loads(x) for x in (E.home() / "watch.log").read_text().splitlines()]


def test_watch_follows_the_host_and_ends_with_it(beside, room, capsys):
    assert M.watch(SID, 4242, 2048, remote_every=0) == 0
    guard, = beside["guards"]
    assert guard.pid == 4242 and guard.limit == 2048 and guard.log == room / "guard.jsonl"
    assert guard.entered == 1 and guard.cleaned == 1
    assert beside["client"].polls == 2 and beside["popen"] == 1          # the job ended: one renderer for its replay
    assert beside["sync"] == 3                                           # its results, the settled ./remote run, the final view
    assert beside["lab"].calls == 2 and beside["refresh"] >= 2 and beside["materialize"] == 1
    out = capsys.readouterr().out
    assert "./remote r01 · finished · 退出码 0" in out and "train · 已完成" in out and "看守结束 · host-exited" in out
    row, = _log()
    assert row["reason"] == "host-exited" and row["pid"] == 4242 and row["cleaned"] == [555] and row["guard_mb"] == 2048
    assert S.read(SID)["state"] == "returned"


def test_watch_ends_when_the_research_is_stopped(beside, room):
    beside["alive"] = 99

    def refresh(pull=True):
        state = E.read(E.run_path(RUN) / "run.json")
        state["status"] = "stopped"
        E.write(E.run_path(RUN) / "run.json", state)
        return []
    beside["lab"].refresh = refresh
    assert M.watch(SID, 4242, remote_every=0) == 0
    assert beside["guards"][0].cleaned == 1 and _log()[0]["reason"] == "research-stopped"
    assert S.read(SID)["state"] == "returned"


def test_interrupting_the_watcher_leaves_the_host_alone(beside, room, monkeypatch):
    beside["alive"] = 99

    def stop(t):
        raise KeyboardInterrupt
    monkeypatch.setattr(M.time, "sleep", stop)
    assert M.watch(SID, 4242) == 130
    assert beside["guards"][0].cleaned == 0 and _log()[0]["reason"] == "interrupted"
    assert S.read(SID)["state"] == "active" and beside["materialize"] == 0


def test_watch_waits_for_the_app_conversation(beside, room, monkeypatch):
    ws = W.area(SID)
    answers = iter(["", _listing(ws, (4242, "claude", ws))])
    monkeypatch.setattr(M, "_lsof", lambda: next(answers))
    beside["alive"] = 2
    assert M.watch(SID, remote_every=0) == 0
    assert beside["guards"][0].pid == 4242 and _log()[0]["reason"] == "host-exited"
    # Two app conversations in one workspace: the user names the one to guard.
    monkeypatch.setattr(M, "_lsof", lambda: _listing(ws, (4242, "claude", ws), (4243, "claude", ws)))
    monkeypatch.setattr(M, "command_of", lambda pid: APP)
    with pytest.raises(ValueError, match="--host-pid"):M.watch(SID)
    # A research already ended needs no watcher.
    state = E.read(E.run_path(RUN) / "run.json")
    E.write(E.run_path(RUN) / "run.json", state | dict(status="stopped"))
    assert M.watch(SID) == 0 and _log()[-1]["reason"] == "research-stopped"


def test_guard_attach_takes_the_given_limit(tmp_path):
    assert H.attach(1, tmp_path / "g.jsonl", limit=300).limit == 300
    assert H.attach(1, tmp_path / "g.jsonl", env={"CYBERSTUDIO_GUARD_MB": "700"}).limit == 700
    with pytest.raises(ValueError):H.attach(1, tmp_path / "g.jsonl", limit=0)


# ---------------------------------------------------------------- the real kit (skips without one)
def test_prepare_app_on_the_real_kit(lab, monkeypatch):
    monkeypatch.setattr(F, "_remote", lambda s: None)
    out = M.prepare(lab, "chair", 2)
    ws, s = Path(out["workspace"]), S.read(out["session"])
    assert s["approved"] and s["state"] == "active" and s["active_run"] and s["host"] == "Claude Code"
    audit = E.read(E.home() / "audit.json")
    assert set(audit["researcher_visible"]) == set(F.CORE[E.B]) and list(s["core"]) == list(F.CORE[E.B])
    assert s["core"] == audit["core"][E.B]
    text = Path(out["brief"]).read_text()
    assert all(f"{k}（item_id {v}）" in text for k, v in s["core"].items())
    assert (ws / "CLAUDE.md").is_file() and (ws / "research").is_file() and (ws / "remote").is_file()
    assert {f.stem for f in (ws / ".claude" / "agents").glob("*.md")} >= set(E.ROLES)
    assert json.loads((ws / ".mcp.json").read_text())["mcpServers"]["cyberstudio"]["env"]["CYBERSTUDIO_ROOM"] == out["room"]
    assert Path(out["dashboard"]).is_file()


def test_watch_command_line(room, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)       # main binds the room for this process
    for k in ("CYBER_ROOT", "CYBER_HOME", "CYBER_VAULT", "OPENBLAS_NUM_THREADS", *E.temporary_environment()):
        monkeypatch.delenv(k, raising=False)
    runs = room.parent / "runs"
    (runs / SID).mkdir(parents=True)
    E.write(runs / SID / "room.json", dict(session=SID, fresh=True))
    E.write(room / "first-use.json", dict(kit="/kit", digest="d" * 64, server={}, runs=str(runs), active=True))
    got = []
    monkeypatch.setattr(M, "watch", lambda *a: got.append(a) or 0)
    assert F.main(["watch", SID, "--host-pid", "4242", "--guard-mb", "2048"]) == 0
    assert got == [(SID, 4242, 2048.)] and E.home() == runs / SID


def test_a_ps_without_answer_is_not_a_gone_host(room, monkeypatch):
    E.write(E.run_path(RUN) / "run.json", dict(id=RUN, status="running", gpu=dict(jobs=[])))
    monkeypatch.setattr(M, "command_of", lambda pid: None)
    assert M._over(4242, APP, E.run_path(RUN)) is None
    monkeypatch.setattr(M, "command_of", lambda pid: "")
    assert M._over(4242, APP, E.run_path(RUN)) == "host-exited"
    assert M.find_host(room, _listing(room, (4242, "claude", room))) == []
