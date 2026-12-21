"""Execution layer of a fresh research session: ./research records, the host memory guard, host
conversation continuation and the guide text. No model, server or multi-process simulation."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest

from studio_session import attempts as A, conversation as C, env as E, fresh as F, host_guard as H
from studio_session import research_run as R, selection as S

SID = "studio-1221-000000-abcdef"


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM", str(tmp_path / "room"))
    (tmp_path / "room").mkdir()
    return tmp_path


# ---------------------------------------------------------------- ./research
def test_research_records_each_local_run(room):
    ws = room / "ws"
    (ws / "experiments").mkdir(parents=True)
    (ws / "check.py").write_text("import sys\nprint('ok')\nsys.exit(int(sys.argv[1]))\n")
    (ws / "experiments" / "ctrl.py").write_text("def control(ctx): return {}\n")
    (ws / "inputs").mkdir()
    (ws / "inputs" / "skip.py").write_text("")
    assert R.run(["--method", "analysis", "--reason", "看数据", "--", "check.py", "0"], cwd=ws) == 0
    assert R.run(["check.py", "4"], cwd=ws) == 4
    with pytest.raises(ValueError):R.run(["--method", "magic", "check.py", "0"], cwd=ws)
    ok, bad = A.load()[:2]
    assert ok["where"] == "local" and ok["method"] == "analysis" and ok["status"] == "finished" and ok["exit_code"] == 0
    assert ok["command"] == "python check.py 0" and ok["reason"] == "看数据" and "evidence" not in ok
    assert set(ok["scripts"]["files"]) == {"check.py", "experiments/ctrl.py"} and ok["scripts"]["entry_sha256"]
    assert ok["cost"]["wall_s"] >= 0 and ok["cost"]["peak_child_rss_mb"] > 0
    assert bad["status"] == "failed" and bad["exit_code"] == 4 and bad["method"] == "other" and bad["note"] == "未声明方法类别"
    assert R.split(["--name=x", "-m", "pdb", "a.py"]) == ({"name": "x"}, ["-m", "pdb", "a.py"])
    assert R.entry(["-c", "print(1)"], ws) is None and R.entry(["bash", "-c", "python check.py 1"], ws) == "check.py"


def test_reconcile_closes_dead_local_wrappers(room):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    import socket
    aid = A.start(where="local", method="other", extra=dict(pid=dead.pid, host=socket.gethostname()))
    live = A.start(where="local", method="other", extra=dict(pid=os.getpid(), host=socket.gethostname()))
    assert R.reconcile() == [aid]
    assert A.get(aid)["status"] == "failed" and A.get(live)["status"] == "running"


# ---------------------------------------------------------------- host guard
ROWS = """  100     1   100  90000 /Users/u/.local/bin/claude --print
  101   100   100  60000 /venv/bin/python -B -m studio_session.launcher mcp --host claude-code --session s
  105   101   100 900000 /venv/bin/python -B -m studio_session.lab_worker
  102   100   100  20000 /Users/u/.local/bin/codex-helper
  103   100   103   3000 /bin/zsh -c ./research search.py
  104   103   103 2100000 /venv/bin/python -B search.py
  106   104   103 2200000 /venv/bin/python -B search.py
  107   100   100   9000 rg pattern
  200     1   200 3000000 /venv/bin/python orphan.py
  300     1   300 5000000 /Applications/Browser
"""


def test_guard_groups_compute_and_protects_host():
    rows = H.parse(ROWS)
    assert rows[104]["rss_mb"] == pytest.approx(2050.8, abs=.1)
    view = H.plan(rows, 100, keep={1})
    keys = [u["key"] for u in view["units"]]
    assert keys == [103]                            # MCP subtree, host helpers, rg and unrelated processes left out
    unit = view["units"][0]
    assert sorted(unit["pids"]) == [103, 104, 106] and unit["groups"] == [103]
    assert view["total_mb"] == pytest.approx((3000 + 2100000 + 2200000) / 1024, abs=.2)
    node = H.parse(ROWS + "  400   100   400 1500000 node /opt/mcp/browser-server.js\n  401   400   400 900000 /bin/sh -c chrome\n")
    assert [u["key"] for u in H.plan(node, 100)["units"]] == [103]        # a server the host started is left alone
    # A detached process stays counted while the same command lives.
    view = H.plan(rows, 100, tracked={200: ("/venv/bin/python orphan.py", 103)})
    assert 200 in next(u for u in view["units"] if u["key"] == 103)["pids"]
    assert H.limit_mb(16384, {}) == 8192 and H.limit_mb(8192, {}) == 2048 and H.limit_mb(1, {"CYBERSTUDIO_GUARD_MB": "300"}) == 300
    big, why = H.choose(H.plan(rows, 100), 4000)
    assert big["key"] == 103 and "超过本机上限" in why
    assert H.choose(H.plan(rows, 100), 9000, available=50) == (None, None)
    assert H.choose(H.plan(rows, 100), 9000, available=5)[0]["key"] == 103


def test_guard_terms_then_kills_and_logs(room, monkeypatch):
    sent = []
    monkeypatch.setattr(H.os, "kill", lambda p, s: sent.append(("pid", p, s)))
    monkeypatch.setattr(H.os, "killpg", lambda g, s: sent.append(("group", g, s)))
    log = room / "room" / "guard.jsonl"
    g = H.Guard(100, log, env={"CYBERSTUDIO_GUARD_MB": "4000"})
    rows = H.parse(ROWS)
    unit = g.tick(rows, available=60)
    assert unit["key"] == 103 and ("group", 103, signal.SIGTERM) in sent and ("pid", 104, signal.SIGTERM) in sent
    assert not any(p in (100, 101, 102, 105, 300) for _, p, _ in sent)
    assert g.tick(rows, available=60) is None       # waiting for the first signal to land
    g.pending[103] = (0, g.pending[103][1])
    sent.clear()
    g.tick(rows, available=60)
    assert ("pid", 106, signal.SIGKILL) in sent
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    assert [x["action"] for x in lines] == ["term", "kill"] and set(lines[0]) == {"at", "pid", "pgid", "rss_mb", "command", "action", "note"}
    assert lines[0]["pid"] == 103 and "./remote" in lines[0]["note"]
    # The end of a turn stops what the turn left behind, and only that.
    g2 = H.Guard(100, log, env={"CYBERSTUDIO_GUARD_MB": "99999"})
    g2.tick(rows, available=60)
    sent.clear()
    gone = H.parse("  300     1   300 5000000 /Applications/Browser\n")
    leftovers = H.parse("  104     1   103 2100000 /venv/bin/python -B search.py\n")
    monkeypatch.setattr(H, "snapshot", lambda: gone)
    assert g2.cleanup(leftovers) == [104] and ("pid", 104, signal.SIGTERM) in sent


def test_guard_stops_a_real_memory_hog(room, monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_GUARD_MB", "60")
    log = room / "room" / "guard.jsonl"
    host = [sys.executable, "-c", "import subprocess,sys;"
            "r=subprocess.run([sys.executable,'-c',\"import os,time;x=os.urandom(160<<20);time.sleep(30)\"]);print('child',r.returncode)"]
    out = subprocess.run([sys.executable, "-c", "import sys;from studio_session import host_guard as H;"
                          f"sys.exit(H.supervise({host!r},cwd='.',env=None,log={str(log)!r}))"],
                         capture_output=True, text=True, timeout=40, env=os.environ)
    assert "child -15" in out.stdout or "child -9" in out.stdout, out.stdout + out.stderr
    rows = [json.loads(x) for x in log.read_text().splitlines()]
    assert rows[0]["action"] == "term" and rows[0]["rss_mb"] > 100


# ---------------------------------------------------------------- host conversation
STUB = r"""
import json,os,sys
log=os.environ["STUB_LOG"]
prompt=sys.stdin.read()
with open(log,"a") as f:f.write(json.dumps(dict(argv=sys.argv[1:],prompt=prompt))+"\n")
if "dead-thread-1" in sys.argv:sys.exit(1)
if "--print" in sys.argv:
    sid=sys.argv[sys.argv.index("--session-id")+1] if "--session-id" in sys.argv else sys.argv[sys.argv.index("--resume")+1]
    print(json.dumps(dict(result="回答",session_id=sid)))
else:
    print(json.dumps(dict(type="thread.started",thread_id="thr-0001-abcd")))
    print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text="回答"))))
"""


@pytest.mark.parametrize("host", ["codex", "claude-code"])
def test_host_conversation_continues_and_falls_back(room, host, monkeypatch, capsys):
    E.write(S._path(SID), dict(id=SID, active_run=None))
    stub = room / "host"
    stub.write_text("#!" + sys.executable + "\n" + STUB)
    stub.chmod(0o700)
    log = room / "calls.jsonl"
    env = dict(os.environ, STUB_LOG=str(log))
    setup = dict(id=SID, fresh=True, host=host, scope="gpu", recipe="full-chair", active_run=None)
    command = [str(stub), "-C", str(room)] if host == "codex" else [str(stub)]
    assert C.run(host, command, "第一轮", room, env, setup) == 0
    first = C.thread(host, setup)
    assert first and (first == "thr-0001-abcd" if host == "codex" else len(first) == 36)
    assert C.run(host, command, "第二轮", room, env, setup) == 0
    calls = [json.loads(x) for x in log.read_text().splitlines()]
    if host == "codex":
        assert calls[1]["argv"][:2] == ["exec", "resume"] and "-C" not in calls[1]["argv"] and calls[1]["argv"][-2:] == [first, "-"]
    else:
        assert calls[1]["argv"][-2:] == ["--resume", first] and "Bash(./remote:*)" in calls[1]["argv"][calls[1]["argv"].index("--allowedTools") + 1]
    E.write(E.home() / "host-thread.json", dict(session=SID, host=host, thread="dead-thread-1"))
    assert C.run(host, command, "第三轮", room, env, setup, recap=lambda: "进展摘要") == 0
    calls = [json.loads(x) for x in log.read_text().splitlines()]
    assert "dead-thread-1" in calls[2]["argv"] and "resume" not in calls[3]["argv"][:2] and "--resume" not in calls[3]["argv"]
    assert calls[3]["prompt"].startswith("进展摘要") and "第三轮" in calls[3]["prompt"]
    assert C.thread(host, setup) not in (None, "dead-thread-1")
    assert C.thread(host, dict(setup, id="studio-1221-000000-ffffff")) is None
    assert "未能接续" in capsys.readouterr().out


# ---------------------------------------------------------------- guide text
REMOVED = ("本地脚本可批量试验", "目标是在本次项目内真实训练全窗口策略", "budget.runs=1",
           "正式复验由 physics-eval 以 verify 重载所选训练策略", "随机初始化")


def test_guide_names_resources_not_a_method(room):
    text = F.guide(dict(id=SID, recipe="full-chair", task="02_chair", server="fuwuqi", gpu="7", gpu_seconds=10800))
    for phrase in REMOVED:
        assert phrase not in text
    for phrase in ("./remote", "--gpus auto", "./research", "robot_seed", "DATA.md", "02_chair-ego.mp4", "memory_search",
                   "studio.py", "record", "policy-search", "rl-neural", "feedback-controller", "trajectory-optimization",
                   "verify", "冻结的控制器", "不得改变验收条件或改用回放", "存档控制序列", "10800", "RESEARCH.md", "原生",
                   "只用空闲的卡", "单次轻量检查", "guard.jsonl", "team_delegate", "唤醒"):
        assert phrase in text, phrase
    E.write(E.home() / "remote" / SID / "server.json", dict(cores=96, mem_gb=755, gpus=8))
    assert "fuwuqi（96 核、755 GB 内存、8 张卡）" in F.guide(dict(id=SID, recipe="full-chair", task="02_chair", server="fuwuqi",
                                                              gpu="7", gpu_seconds=10800))
    here = Path(F.__file__).parent / "skills"
    for skill in ("native-research", "open-research"):
        doc = (here / skill / "SKILL.md").read_text()
        assert "./remote" in doc and not any(p in doc for p in REMOVED) and "本机可以重用解析好的模型" not in doc


# ---------------------------------------------------------------- waiting for server runs between host turns
class FakeLab:
    def __init__(self):
        self.runs, self.calls = [], 0

    def ensure_inputs(self):
        return dict(cores=96)

    def refresh(self, pull=True):
        self.calls += 1
        for r in self.runs:
            if r["status"] == "running" and self.calls >= 3:
                r.update(status="finished", exit_code=0, wall_s=42, pulled="remote-runs/" + r["name"])
        return self.runs

    def waiting(self):
        return [r for r in self.runs if r["status"] == "running"]

    def news(self):
        return [r for r in self.runs if r["status"] != "running" and not r.get("notified")]

    def mark_notified(self, names):
        for r in self.runs:
            if r["name"] in names:r["notified"] = True


def test_execute_waits_for_server_runs_and_wakes_the_host(room, monkeypatch):
    from studio_session import conversation, launcher, lab_workspace, lab_render
    run_id = "1221-000000-aaaaaa"
    setup = dict(id=SID, fresh=True, host="Codex", title="拉椅", server="fuwuqi", gpu="7", active_run=run_id,
                 recipe="full-chair", task="02_chair", mission=dict(goal="拉椅"), state="ready")
    E.write(S._path(SID), setup)
    E.write(E.run_path(run_id) / "run.json", dict(status="running", gpu=dict(jobs=[]), events=[dict(title="x")]))
    lab, prompts = FakeLab(), []

    def host(h, cmd, prompt, path, env, s, recap=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            lab.runs.append(dict(name="r01-search", status="running", attempt="att-1", wake="end"))
        return 0
    monkeypatch.setattr(F, "_remote", lambda s: lab)
    monkeypatch.setattr(F, "client_for", lambda s: None)
    monkeypatch.setattr(F, "refresh", lambda s, state: None)
    monkeypatch.setattr(F.time, "sleep", lambda t: None)
    monkeypatch.setattr(launcher, "_prepare", lambda sid, s: room)
    monkeypatch.setattr(launcher, "_command", lambda *a: ["host"])
    monkeypatch.setattr(conversation, "run", host)
    monkeypatch.setattr(conversation, "thread", lambda h, s: "thread-1")
    monkeypatch.setattr(lab_workspace, "sync", lambda s: None)
    monkeypatch.setattr(lab_render, "materialize", lambda *a: None)
    assert F.execute(setup) == 0
    assert len(prompts) == 2 and prompts[0].startswith("用户接续了这次研究")
    assert "服务器运行 r01-search 已结束：finished，退出码 0，用时 42 秒" in prompts[1] and "remote-runs/r01-search" in prompts[1]
    assert lab.runs[0]["notified"] and S.read(SID)["state"] == "returned"


def test_workspace_gets_launchers_tools_and_current_guide(room):
    from studio_session import lab_workspace as W
    ws = room / "ws"
    ws.mkdir()
    (ws / "task.json").write_text("{}")
    W.initialize(ws, dict(id=SID, task="02_chair"))
    for name in ("research", "remote", "studio.py", "lab_search.py", "lab_physics.py", "RESEARCH.md"):
        assert (ws / name).is_file(), name
    assert "./remote" in (ws / "RESEARCH.md").read_text()
    (ws / "RESEARCH.md").write_text("我的笔记")
    W.initialize(ws, dict(id=SID, task="02_chair"))
    assert (ws / "RESEARCH.md").read_text() == "我的笔记"
