"""The Claude desktop app as the research host.

``prepare-app`` does everything ``fresh.execute`` does before it starts a host and stops there. A new
conversation in the Claude app whose working directory is the workspace then finds the project MCP server
(.mcp.json), the subagent observation hooks and the few pre-approved commands (.claude/settings.json), the
roles in .claude/agents/ and CLAUDE.md; BRIEF.md carries what the command-line host would have been told.

``watch`` runs beside that conversation. It finds the app's ``claude`` process by its working directory, puts
the host guard on its process tree and, every 10 s, refreshes the dashboard, closes ./remote runs that ended
(their attempts are written back) and polls platform jobs in flight. When the process is gone or the
research no longer runs, it cleans up what the host left running, hands the research back and exits.
No permission mode, sandbox or other host setting is changed.
"""
from __future__ import annotations

from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from . import env as E, fresh as F, gpu_remote as G, host_guard, launcher, lab_workspace as W, recipes, selection as S

HOST = "claude-code"
TASKS = ("ignite", "chair")
INTERVAL = 10.                 # seconds between two rounds beside the host
REMOTE_EVERY = 10.             # ./remote status asks the server only while runs are open, over the reused ssh connection
WAIT_S = 3600.                 # how long watch looks for the app conversation before giving up
OPENING = ("你是本次研究的宿主：在 Claude 桌面 app 这个对话里运行的 Claude Code，工作目录就是本研究的工作区。"
           "cyberstudio MCP、./research、./remote 和角色子代理已为这个目录配置好；本机内存守护、看板刷新和作业收尾由旁边的 watch 进程负责。"
           "app 里没有终端在作业结束时唤醒你：下文说“终端会唤醒你”的地方，改为自己用 ./remote status 和 studio_status 查看，或结束本轮等用户接续。"
           "下面是 CyberStudio 交给宿主的完整说明和首轮请求。")


# ---------------------------------------------------------------- prepare-app
def settings(sid):
    """Project settings for the app conversation: observation hooks only.

    No permission rules and no automatic approval of the project MCP server are written: approving the
    CyberStudio server and commands stays with the user in the app, under the user's own permission mode."""
    return {"hooks": launcher._hooks(sid, E.home())}


def brief(s):
    """What a new conversation is handed: the command-line host's system guide plus its first request."""
    return OPENING + "\n\n" + launcher._guide(s) + "\n\n## 首轮请求\n\n" + recipes.mission(s) + "\n"


def _dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_files(path, s):
    _dump(path / ".mcp.json", {"mcpServers": {"cyberstudio": {"type": "stdio", **launcher._mcp(HOST, s["id"])}}})
    _dump(path / ".claude" / "settings.json", settings(s["id"]))
    (path / "BRIEF.md").write_text(brief(s), encoding="utf-8")
    return path / "BRIEF.md"


def prepare(profile, task, minutes):
    """Create and approve a session for the app host, prepare it like ``execute`` and do not start a host."""
    if task not in TASKS or type(minutes) is not int or minutes <= 0:
        raise ValueError("请选择 ignite 或 chair，并给出正数分钟")
    with redirect_stdout(sys.stderr):           # stdout carries only the JSON answer
        s = F.create(profile, launcher.HOSTS[HOST], "full-" + task, minutes * 60)
        s = S.approve(s["id"])
        with G._exclusive(E.home() / "controller.json"):
            try:
                s, _, folder, _, path = F._ready(s)
                F.refresh(s, E.read(folder / "run.json"))
            except BaseException:
                S.update(s["id"], state="returned")
                raise
    file = write_files(path, s)
    return dict(session=s["id"], workspace=str(path), brief=str(file), dashboard=str(E.home() / "index.html"),
                room=str(E.home()))


# ---------------------------------------------------------------- watch
def _lsof():
    out = subprocess.run(["lsof", "-a", "-u", str(os.getuid()), "-d", "cwd", "-c", "claude", "-F", "pcn"],
                         capture_output=True, text=True, timeout=30)
    return out.stdout


def command_of(pid):
    """The process's command line, '' once it is gone, None when ps itself could not answer."""
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def find_host(path, listing=None):
    """This user's ``claude`` processes whose working directory is the workspace and whose command line has
    stream-json (the app's conversation process, not a terminal ``claude``)."""
    want = Path(path).resolve()
    text = _lsof() if listing is None else listing
    found, pid, name = [], None, None
    for line in text.splitlines():
        tag, value = line[:1], line[1:]
        if tag == "p":
            pid, name = (int(value) if value.isdigit() else None), None
        elif tag == "c":
            name = value
        elif tag == "n" and pid and name == "claude" and Path(value).resolve() == want and pid not in found:
            found.append(pid)
    return [p for p in found if "stream-json" in (command_of(p) or "")]


def _ended(folder):
    """Why the research no longer runs (stopped, or concluded), or None while it runs."""
    try:
        status = E.read(folder / "run.json")["status"]
    except (OSError, ValueError, KeyError):
        return None
    return None if status == "running" else "research-" + status


def _over(pid, command, folder):
    """Why watching ends, or None. A ps that could not answer is not taken as the host being gone."""
    now = command_of(pid)
    return "host-exited" if now is not None and now != command else _ended(folder)


def tick(c, s, folder, lab, seen, renderer, clock, remote_every=REMOTE_EVERY):
    """One round beside the host. A failed query is reported and retried next round."""
    from . import fresh_view
    from .lab_remote import DONE
    from .research_run import reconcile
    try:
        _, ended = F._poll(c, s, folder, seen, renderer)       # poll closes the attempt of a job that ended
        if ended:
            W.sync(s)
    except Exception as exc:
        print("  平台作业查询暂时失败，下一轮重试 · " + str(exc)[-160:], flush=True)
    if lab and time.monotonic() - clock[0] >= remote_every:
        clock[0] = time.monotonic()
        try:
            open_runs = {r["name"] for r in lab.records() if r["status"] not in DONE}
            closed = [r for r in lab.refresh(pull=True)      # closes ended runs and writes their attempts back
                      if r["name"] in open_runs and r["status"] in DONE]
            for r in closed:
                print(f"  ./remote {r['name']} · {r['status']}"
                      + (f" · 退出码 {r['exit_code']}" if r.get("exit_code") is not None else ""), flush=True)
            if closed:
                W.sync(s)                                    # ledger.json shows the time the run settled at
        except Exception as exc:
            print("  ./remote 查询暂时失败，稍后重试 · " + str(exc)[-160:], flush=True)
    try:
        reconcile()
        if fresh_view.changed(seen):
            F.refresh(s, E.read(folder / "run.json"))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print("  看板暂未刷新 · " + str(exc)[:160], flush=True)


def _log(**row):
    with (E.home() / "watch.log").open("a", encoding="utf-8") as f:
        f.write(json.dumps(dict(time=E.stamp(), **row), ensure_ascii=False) + "\n")


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def watch(sid, host_pid=None, guard_mb=None, *, interval=INTERVAL, wait_s=WAIT_S, remote_every=REMOTE_EVERY):
    s = S.read(sid)
    if not s or not s.get("fresh") or not s.get("approved") or not s.get("active_run"):
        raise ValueError("这次研究还没有准备好，先运行 prepare-app")
    S.validate(s)
    path = W.area(sid)
    folder = E.run_path(s["active_run"])
    began, pid = time.monotonic(), host_pid
    while pid is None:
        if why := _ended(folder):
            _log(session=sid, pid=None, reason=why, cleaned=[])
            return 0
        found = find_host(path)
        if len(found) > 1:
            raise ValueError(f"工作区有 {len(found)} 个 app 会话进程（{'、'.join(map(str, found))}），用 --host-pid 指定一个")
        if found:
            pid = found[0]
        elif time.monotonic() - began > wait_s:
            raise ValueError("没有找到工作目录为 " + str(path) + " 的 Claude app 会话进程。在 app 里开好新对话后再运行 watch")
        else:
            time.sleep(interval)
    command = command_of(pid)
    if not command:
        raise ValueError(f"进程 {pid} 不存在")
    previous = signal.signal(signal.SIGTERM, _interrupt)
    reason, cleaned, guard = "error", [], None
    try:
        with G._exclusive(E.home() / "controller.json"):
            s = S.update(sid, state="active")              # rerunning watch is how the app host resumes
            c, lab = F.client_for(s), F._remote(s)
            guard = host_guard.attach(pid, E.home() / "guard.jsonl", limit=guard_mb, echo=True)
            print(f"  看守 app 会话 · 进程 {pid} · 本机计算上限 {guard.limit:.0f} MB · 看板 {(E.home() / 'index.html').as_uri()}",
                  flush=True)
            renderer, seen, clock = [None], {}, [0.]
            with guard:
                try:
                    while not (why := _over(pid, command, folder)):
                        tick(c, s, folder, lab, seen, renderer, clock, remote_every)
                        time.sleep(interval)
                    reason = why
                except KeyboardInterrupt:
                    reason = "interrupted"     # only the watcher stops; the host and its commands keep running
                finally:
                    if reason not in ("interrupted", "error"):
                        cleaned = guard.cleanup()
            if reason not in ("interrupted", "error"):
                F._finish(sid, renderer)
    finally:
        signal.signal(signal.SIGTERM, previous)
        _log(session=sid, pid=pid, reason=reason, cleaned=cleaned, guard_mb=round(guard.limit) if guard else guard_mb)
    print(f"  看守结束 · {reason}", flush=True)
    return 130 if reason == "interrupted" else 0
