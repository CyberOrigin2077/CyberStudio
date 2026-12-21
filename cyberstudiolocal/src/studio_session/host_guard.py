"""Keep the user's computer usable while Claude Code or Codex runs research commands on it.

The launcher watches the whole process tree of the host (pipe mode and the native terminal mode alike):
every 1-2 s it reads ``ps -axo pid,ppid,pgid,rss,command``. The host itself, its own helper binaries and the
CyberStudio MCP server are never touched, nor other long-lived children such as the user's own MCP servers.
Commands the host runs through a shell (and Python it starts directly) are compute; each such top-level
command with all its children is one unit. When the units together use more than the limit
(default ``min(50% of RAM, RAM - 6 GB)``, ``CYBERSTUDIO_GUARD_MB`` overrides) or the system reports memory
pressure (``kern.memorystatus_level`` below ``CYBERSTUDIO_GUARD_LEVEL``, default 15), the largest unit gets
SIGTERM, and SIGKILL 5 s later if it is still there. Each action is one line of ``guard.jsonl``.
Processes seen once are remembered, so a command that detached itself (nohup, setsid) is still counted, and
whatever of them is left when the host's turn ends is cleaned up.

This is not a sandbox and changes no host permission. macOS ignores RLIMIT memory limits, so polling is the
mechanism; a spike between two polls can still get through. RSS of forked workers counts shared pages twice,
which errs on the safe side; macOS leaves compressed pages out of RSS, which is why the pressure level is
watched as well. ``CYBERSTUDIO_GUARD=0`` turns it off.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

HOST_NAMES = ("claude", "codex")
# Both hosts run research commands through a shell; other direct children (the user's own MCP servers,
# a browser they drive, search helpers) are left alone. Python started directly also counts.
COMMANDS = ("sh", "bash", "zsh", "dash", "fish", "ksh", "tcsh", "csh", "sandbox-exec", "research", "remote")
PROTECT = re.compile(r"studio_session[.](launcher|gateway)\b.*\bmcp\b|studio_session[.]lab_render|studio_session[.]server")
GRACE_S = 5.0
SECRET = re.compile(r"sk-[A-Za-z0-9_-]{8,}|Bearer\s+\S+|(?i:(token|password|secret|key)=)\S+")


def parse(text):
    rows = {}
    for line in text.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4 or not all(p.isdigit() for p in parts[:4]):continue
        pid, ppid, pgid, rss = map(int, parts[:4])
        rows[pid] = dict(pid=pid, ppid=ppid, pgid=pgid, rss_mb=rss / 1024, command=parts[4] if len(parts) > 4 else "")
    return rows


def snapshot():
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,pgid=,rss=,command="], capture_output=True, text=True, timeout=10)
    return parse(out.stdout)


def physical_mb():
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1 << 20)
    except (ValueError, OSError, AttributeError):
        out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True)
        return int(out.stdout.strip()) / (1 << 20)


def limit_mb(phys=None, env=None):
    env = os.environ if env is None else env
    if env.get("CYBERSTUDIO_GUARD_MB", "").strip():
        return float(env["CYBERSTUDIO_GUARD_MB"])
    phys = physical_mb() if phys is None else phys
    return max(1024., min(phys * .5, phys - 6144))


def level():
    """Percent of memory still available (macOS memorystatus level, or MemAvailable on Linux)."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "kern.memorystatus_level"], capture_output=True, text=True, timeout=5)
            return int(out.stdout.strip())
        info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        return int(100 * int(info["MemAvailable"].split()[0]) / int(info["MemTotal"].split()[0]))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


def _exe(command):
    return os.path.basename(command.split(" ", 1)[0]).lstrip("-") if command else ""


def _children(rows):
    kids = {}
    for r in rows.values():
        kids.setdefault(r["ppid"], []).append(r["pid"])
    return kids


def _subtree(kids, root):
    out, stack = [], [root]
    while stack:
        p = stack.pop()
        out.append(p)
        stack.extend(kids.get(p, ()))
    return out


def plan(rows, host, keep=(), tracked=None):
    """Group the host's compute descendants into units. ``keep`` are pids never to signal (the launcher)."""
    kids = _children(rows)
    tracked = tracked or {}
    protected, compute, top = set(keep) | {host}, {}, {}
    stack = [(host, None)]
    while stack:
        pid, unit = stack.pop()
        r = rows.get(pid)
        if r is None:continue
        if pid != host:
            if unit is None and PROTECT.search(r["command"]):
                protected.update(_subtree(kids, pid))
                continue
            exe = _exe(r["command"])
            if unit is None and not exe.startswith(HOST_NAMES) and not (exe in COMMANDS or exe.startswith("python")):
                protected.update(_subtree(kids, pid))   # long-lived servers the host started, with all they run
                continue
            if unit is None and exe.startswith(HOST_NAMES):
                protected.add(pid)          # the host's own helper binaries; what they run is still looked at
            else:
                unit = unit or pid
                compute[pid] = r
                top[pid] = unit
        stack.extend((c, unit) for c in kids.get(pid, ()))
    # Detached commands keep being counted while the same process is alive.
    for pid, (cmd, unit) in tracked.items():
        r = rows.get(pid)
        if r is not None and pid not in compute and pid not in protected and r["command"] == cmd:
            compute[pid] = r
            top[pid] = unit if unit in tracked or unit in compute else pid
    units = {}
    for pid, r in compute.items():
        u = units.setdefault(top[pid], dict(key=top[pid], pids=[], rss_mb=0., pgids=set()))
        u["pids"].append(pid)
        u["rss_mb"] += r["rss_mb"]
        u["pgids"].add(r["pgid"])
    shared = {rows[p]["pgid"] for p in protected if p in rows}
    for u in units.values():
        head = compute.get(u["key"]) or compute[u["pids"][0]]
        # A process group may be signalled as a whole only if nothing protected belongs to it.
        u["groups"] = sorted(g for g in u["pgids"] - shared
                             if all(r["pid"] in u["pids"] for r in rows.values() if r["pgid"] == g))
        u.update(pgid=head["pgid"], command=head["command"], rss_mb=round(u.pop("rss_mb"), 1))
        u.pop("pgids")
    return dict(units=sorted(units.values(), key=lambda u: -u["rss_mb"]),
                total_mb=round(sum(r["rss_mb"] for r in compute.values()), 1), compute=compute, top=top)


def choose(view, limit, available=None, low=15, minimum=1024):
    """The unit to stop and why, or (None, None)."""
    if not view["units"]:return None, None
    big = view["units"][0]
    if view["total_mb"] > limit:
        return big, f"子孙计算进程共 {view['total_mb']:.0f} MB，超过本机上限 {limit:.0f} MB"
    if available is not None and available < low and big["rss_mb"] >= minimum:
        return big, f"系统可用内存只剩约 {available}%，占用最多的计算命令有 {big['rss_mb']:.0f} MB"
    return None, None


def _clean(text):
    return SECRET.sub("[redacted]", text)[:300]


class Guard:
    """Watch one host process from a background thread of the launcher."""

    def __init__(self, host_pid, log, *, echo=False, interval=1.5, env=None, keep=(), limit=None):
        env = os.environ if env is None else env
        self.host, self.log, self.echo, self.interval = host_pid, Path(log), echo, interval
        self.limit = limit_mb(env=env) if limit is None else float(limit)
        self.low = int(env.get("CYBERSTUDIO_GUARD_LEVEL") or 15)
        self.minimum = float(env.get("CYBERSTUDIO_GUARD_MIN_MB") or 1024)
        self.enabled = env.get("CYBERSTUDIO_GUARD", "1") != "0"
        self.keep = {os.getpid(), *keep}
        self.tracked, self.pending, self.warned = {}, {}, 0.
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._loop, name="cyberstudio-host-guard", daemon=True)

    def __enter__(self):
        if self.enabled:self.thread.start()
        return self

    def __exit__(self, *exc):
        self.close()

    def _write(self, action, unit, note, rows=None):
        row = dict(at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), pid=unit["key"], pgid=unit.get("pgid"),
                   rss_mb=unit.get("rss_mb"), command=_clean(unit.get("command", "")), action=action, note=note)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if self.echo and action != "warn":
            print(f"  本机守护 · {'终止' if action == 'term' else '强制结束'}占内存最多的计算命令（{unit.get('rss_mb') or 0:.0f} MB）· {note}", flush=True)

    def _signal(self, unit, sig):
        for g in unit.get("groups", ()):
            try:os.killpg(g, sig)
            except (ProcessLookupError, PermissionError):pass
        for p in unit["pids"]:
            if p in self.keep or p == self.host:continue
            try:os.kill(p, sig)
            except (ProcessLookupError, PermissionError):pass

    def _alive(self, unit, rows):
        return [p for p in unit["pids"] if p in rows and rows[p]["command"] == unit["commands"].get(p)]

    def tick(self, rows=None, available=None):
        rows = snapshot() if rows is None else rows
        view = plan(rows, self.host, self.keep, self.tracked)
        for pid in [p for p in self.tracked if p not in rows]:
            self.tracked.pop(pid)
        for pid, r in view["compute"].items():
            self.tracked.setdefault(pid, (r["command"], view["top"][pid]))
        now = time.monotonic()
        acted = False
        for key, (deadline, unit) in list(self.pending.items()):
            alive = self._alive(unit, rows)
            if not alive:
                self.pending.pop(key)
            elif now >= deadline:
                self._signal(dict(unit, pids=alive), signal.SIGKILL)
                self._write("kill", unit, f"SIGTERM 后 {GRACE_S:.0f} 秒仍有 {len(alive)} 个进程，强制结束")
                self.pending.pop(key)
                acted = True
        if self.pending or acted:return None      # judge again once the signals have landed
        if available is None:available = level()
        unit, why = choose(view, self.limit, available, self.low, self.minimum)
        if unit is None:
            if view["total_mb"] > .8 * self.limit and now - self.warned > 60:
                self.warned = now
                self._write("warn", view["units"][0], f"子孙计算进程共 {view['total_mb']:.0f} MB，接近上限 {self.limit:.0f} MB")
            return None
        unit["commands"] = {p: rows[p]["command"] for p in unit["pids"]}
        self._signal(unit, signal.SIGTERM)
        self._write("term", unit, why + "；重计算请用 ./remote 放到服务器")
        self.pending[unit["key"]] = (now + GRACE_S, unit)
        return unit

    def _loop(self):
        while not self.stop_event.wait(self.interval):
            try:self.tick()
            except (OSError, ValueError, subprocess.SubprocessError):continue

    def close(self):
        if self.thread.is_alive():
            self.stop_event.set()
            self.thread.join(timeout=10)

    def cleanup(self, rows=None, wait=GRACE_S):
        """End of a host turn: stop what this turn started and left running."""
        self.close()
        if not self.enabled:return []
        rows = snapshot() if rows is None else rows
        left = {p: rows[p] for p, (cmd, _) in self.tracked.items()
                if p in rows and rows[p]["command"] == cmd and p not in self.keep and p != self.host}
        if not left:return []
        unit = dict(key=min(left), pids=sorted(left), pgid=left[min(left)]["pgid"], command=left[min(left)]["command"],
                    rss_mb=round(sum(r["rss_mb"] for r in left.values()), 1), groups=[],
                    commands={p: r["command"] for p, r in left.items()})
        self._signal(unit, signal.SIGTERM)
        self._write("term", unit, f"回合结束，清理遗留的 {len(left)} 个计算进程")
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(.2)
            alive = self._alive(unit, snapshot())
            if not alive:return sorted(left)
        self._signal(dict(unit, pids=alive), signal.SIGKILL)
        self._write("kill", unit, f"清理时 {len(alive)} 个进程未响应 SIGTERM，强制结束")
        return sorted(left)


def attach(host_pid, log, *, limit=None, echo=False, env=None):
    """A guard for a host this process did not start (the Claude desktop app's conversation process).
    Same judgement as ``supervise``; ``limit`` (MB) replaces the default upper bound. Enter it to start
    watching and call ``cleanup`` once the host is gone or the research was stopped."""
    if limit is not None and not float(limit) > 0:
        raise ValueError("内存上限要是正数（MB）")
    return Guard(host_pid, log, echo=echo, env=env, limit=limit)


def supervise(cmd, *, cwd, env, log, echo=False, **popen):
    """``subprocess.run`` for a host in the foreground, with the guard attached and cleanup at the end."""
    with subprocess.Popen(cmd, cwd=cwd, env=env, **popen) as child:
        guard = Guard(child.pid, log, echo=echo)
        with guard:
            try:
                child.wait()
            except BaseException:
                child.kill()
                raise
            finally:
                guard.cleanup()
    return child.returncode
