"""The workspace ``./research`` entry: run the agent's Python locally and record it as one attempt.

``./research [--method M] [--reason R] [--source S] [--name N] [--step S3] [--segment 推] [--phenomenon 一句话]
[--] <python 参数…>`` runs
``python -B <python 参数…>`` exactly as before (same interpreter, cwd, stdin and stdout) and writes one
``where='local'`` attempt: command, script digests, start and end, exit code, CPU time and the peak memory
of the largest child. There is no concurrency or memory limit here; the launcher's host guard watches the
whole process tree. Heavy work belongs on the user's server through ``./remote``.

``--step`` / ``--segment`` / ``--phenomenon`` place the attempt on the recommended route (playbook.py). After the
script's own output a short block shows the step's exit checks and next step, and colleagues' similar phenomena
for ``--phenomenon``. The route is a recommendation: an unknown or missing step only adds a hint line, and
nothing in that block can change the exit code.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import resource
import shlex
import signal
import socket
import subprocess
import sys
import time

from . import attempts as A, env as E

OPTIONS = ("--method", "--reason", "--source", "--name", "--evidence", "--step", "--segment", "--phenomenon")
HEAD = "── 流程 ──"
TAKE = "取全文：studio_lab(action='experience', row_id='编号')，脚本里是 studio.experience(row_id='编号')"
MISS = "表里没有找到类似的现象；解决后可以用 studio_lab(action='experience_add') 记回来"


def index_lines(P, task, step, segment, shown):
    """The rest of the segment's (or the step's general) phenomena as a short index, so rows that match in meaning
    but not in wording are still in sight. [] when there is none."""
    fn = getattr(P, "index_text", None)
    text = fn(task=task, step=step, segment=segment, exclude=list(shown)) if fn else ""
    if not text:return []
    return [text, TAKE]
SKIP = {"inputs", "results", "remote-runs", ".claude", ".codex", "role-config", "__pycache__", "tmp", ".git"}
SIM = {"rl-neural", "policy-search", "feedback-controller", "trajectory-optimization", "other"}


def split(argv):
    """Leading platform options, then the unchanged interpreter arguments."""
    opts, rest = {}, list(argv)
    while rest and rest[0].split("=", 1)[0] in OPTIONS:
        key, eq, value = rest.pop(0).partition("=")
        if not eq:
            if not rest:raise ValueError(key + " 缺少取值")
            value = rest.pop(0)
        opts[key[2:]] = value
    if rest[:1] == ["--"]:
        rest = rest[1:]
    return opts, rest


def entry(args, cwd):
    """The script a command runs: the first ``*.py`` argument, or ``-m module`` resolved in the workspace."""
    words = [w for a in args for w in (a.split() if " " in a else [a])]
    for i, a in enumerate(words):
        if a == "-m" and i + 1 < len(words):
            p = Path(cwd) / (words[i + 1].replace(".", "/") + ".py")
            return str(p.relative_to(cwd)) if p.is_file() else None
        if a.endswith(".py"):
            return a
    return None


def digests(root, main=None, limit=400):
    """sha256 of the entry script and of every workspace ``.py`` file (inputs and pulled runs excluded)."""
    root = Path(root)
    out = {}
    for f in sorted(root.rglob("*.py")):
        rel = f.relative_to(root)
        if SKIP & set(rel.parts[:-1]) or not f.is_file() or f.is_symlink():continue
        out[str(rel)] = hashlib.sha256(f.read_bytes()).hexdigest()
        if len(out) >= limit:break
    doc = dict(files=out)
    if main:
        p = (root / main) if not Path(main).is_absolute() else Path(main)
        doc["entry"] = main
        doc["entry_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    return doc


def evidence(method, where):
    if method == "kinematic":return "kinematic"
    return ("sim-local" if where == "local" else "sim-server") if method in SIM else None


def _peak_mb(usage):
    # ru_maxrss is bytes on macOS and kilobytes on Linux.
    return round(usage.ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1 << 10), 1)


def run(argv, cwd=None, root=None):
    opts, args = split(argv)
    cwd = Path(cwd or os.getcwd())
    method = opts.get("method", "other")
    main = entry(args, cwd)
    fields = dict(where="local", method=method, command=shlex.join(["python", *args]), scripts=digests(cwd, main),
                  title=opts.get("name") or (Path(main).stem if main else "python"),
                  reason=opts.get("reason"), evidence=opts.get("evidence") or evidence(method, "local"),
                  extra=dict(pid=os.getpid(), host=socket.gethostname(), cwd=str(cwd)))
    if opts.get("source"):fields["control_source"] = opts["source"]
    for key in ("step", "segment", "phenomenon"):
        if opts.get(key):fields[key] = opts[key]
    if method == "other" and "method" not in opts:fields["note"] = "未声明方法类别"
    fields, notes = A.clean_route(fields)
    aid = A.start(root, **{k: v for k, v in fields.items() if v is not None})
    began = time.monotonic()
    child = subprocess.Popen([sys.executable, "-B", *args], cwd=cwd)
    stopped = []

    def forward(sig, _frame):
        stopped.append(sig)
        if child.poll() is None:child.send_signal(sig)
    for sig in (signal.SIGTERM, signal.SIGHUP):signal.signal(sig, forward)
    while True:
        try:
            rc = child.wait()
            break
        except KeyboardInterrupt:
            stopped.append(signal.SIGINT)
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    code = rc if rc >= 0 else 128 - rc
    cost = dict(wall_s=round(time.monotonic() - began, 2), cpu_s=round(usage.ru_utime + usage.ru_stime, 2),
                peak_child_rss_mb=_peak_mb(usage))
    status = "finished" if rc == 0 else "stopped" if stopped else "failed"
    note = {signal.SIGTERM: "收到终止信号（可能是本机守护或用户）", signal.SIGINT: "用户中断",
            signal.SIGHUP: "终端关闭"}.get(stopped[0]) if stopped else None
    A.update(aid, root, status=status, exit_code=code, cost=cost, **({"note": note} if note else {}))
    flow(aid, task_of(cwd), fields.get("step"), fields.get("segment"), fields.get("phenomenon"), root=root, notes=notes)
    return code


def task_of(ws):
    """The workspace's task id (task.json written when the workspace was made), or None."""
    try:
        task = json.loads((Path(ws) / "task.json").read_text(encoding="utf-8")).get("task")
    except (OSError, ValueError, AttributeError):
        return None
    return task if isinstance(task, str) and task else None


def _emit(lines, out):
    if lines:print(HEAD, *lines, sep="\n", file=out or sys.stdout, flush=True)


def phenomenon_lines(P, aid, task, step, segment, phenomenon, root=None, once=False):
    """Colleagues' rows similar to a reported phenomenon: full text of the best few, an index of the rest of the
    segment (or step), and the miss line when the route exists but nothing matched. Logs the full-text rows as
    pushed for ``aid``; with ``once`` the same rows already pushed for this attempt and reason are not repeated."""
    rows = P.lookup(task=task, step=step, segment=segment, query=phenomenon, limit=4)
    shown = [r.get("id") for r in rows]
    root = root or E.home()
    if once and rows and any(p.get("attempt") == aid and p.get("why") == "phenomenon" and p.get("rows") == shown
                             for p in P.pushed(root)):
        return []
    lines = ["同事遇到过的类似现象：", P.render_rows(rows)] if rows else []
    lines += index_lines(P, task, step, segment, shown)
    if rows:P.log_push(root, aid, shown, "phenomenon")
    elif P.steps():lines.append(MISS)
    return lines


def flow(aid, task, step=None, segment=None, phenomenon=None, root=None, out=None, notes=()):
    """Route block printed after a run: the step's exit checks and next step, colleagues' similar phenomena.
    Never raises: a failure here is one line, the run's exit code is untouched."""
    try:
        from . import playbook as P
        known, lines = P.steps(), list(notes or ())
        if step and known and step not in known:
            lines.append(f"--step {step} 不在推荐路线里（可用的步骤：{'、'.join(known)}），这次照常记下了。")
        if not step and known and not notes:
            lines.append(f"这次没写 --step，不会出现在流程进度里；可以用 --step {known[0]}…{known[-1]} 标上在第几步。")
        if step and step in known:
            text = P.render_step(step, task)
            if text:lines.append(text)
        if phenomenon:
            lines += phenomenon_lines(P, aid, task, step, segment, phenomenon, root)
        _emit(lines, out)
    except Exception as exc:
        _emit([f"（流程提示没能生成：{type(exc).__name__} {str(exc)[:160]}；不影响这次运行）"], out)


def funnel(aid, task, result, root=None, out=None):
    """For a result with ``first_failure``: which action segments it belongs to and their key points. Never raises."""
    try:
        event = result.get("first_failure") if isinstance(result, dict) else None
        if not isinstance(event, str) or not event:return
        from . import playbook as P
        segs = P.for_funnel(task, event).get("segments") or []
        if not segs:return
        lines = [f"最早没过的检查 {event} 属于这些动作段："]
        for s in segs:
            lines.append(f"- {s.get('id')} {s.get('title', '')}")
            if s.get("key_points"):lines.append(f"  这一段的要点：{s['key_points']}")
        lines.append(f"查这一段的经验：studio_lab(action='experience', segment='{segs[0].get('id')}', query='几个关键词')")
        P.log_push(root or E.home(), aid, [], "funnel:" + event)
        _emit(lines, out)
    except Exception as exc:
        _emit([f"（流程提示没能生成：{type(exc).__name__} {str(exc)[:160]}）"], out)


def reconcile(root=None):
    """Close local attempts whose wrapper is gone (killed hard, e.g. SIGKILL from the host guard)."""
    closed = []
    me = socket.gethostname()
    for a in A.load(root):
        x = a.get("extra") or {}
        if a.get("where") != "local" or a.get("status") != "running" or x.get("host") != me or not x.get("pid"):continue
        try:
            os.kill(int(x["pid"]), 0)
            continue
        except ProcessLookupError:
            pass
        except PermissionError:
            continue
        A.update(a["id"], root, status="failed", note="本机进程已不在，没有写回退出码（可能被本机守护强制结束）")
        closed.append(a["id"])
    return closed


def main(argv=None):
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except ValueError as exc:
        print("./research · " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
