"""假远程主机（M1-11）：测试不连真实主机，也走平台的 ssh 与 rsync 路径跑远程作业，并能注入故障。

    from tests.fake_remote import kill_worker, wait_for

    def test_x(env, fake_remote):
        fake_remote.register()                      # 把执行环境 jobenv 登记到假主机；清单与运行照常经平台登记、提交
        sub = env.svc().run(spec, detach=True)      # worker 子进程继承 PATH，同样走假主机
        wait_for(fake_remote.live_jobs, "作业起来")
        with fake_remote.down():                    # 断线；出了 with（或 clear()、heal()）就恢复
            kill_worker(sub["detached_pid"])
            ...
        assert len(fake_remote.started()) == 1      # 主机上只起过一个作业

“主机”是测试临时目录下的 fake-remote/：bin/ 排在 PATH 最前，里面的 ssh 与 setsid 见 fake_remote_host.py；home/ 是登录用户的
主目录；work/ 是登记给平台的工作根目录。脚本就在本机执行，但只拿得到主机自己的登录环境，看不到平台进程的环境变量。
"""
from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

HOST = "fake-host.invalid"      # .invalid 是保留的顶级域名，解析不到：万一假 ssh 没拦住，也连不到任何主机
HOST_SIDE = Path(__file__).with_name("fake_remote_host.py")


@pytest.fixture()
def fake_remote(env, tmp_path, monkeypatch):
    fr = FakeRemote(tmp_path / "fake-remote", env)
    fr.install(monkeypatch)
    yield fr
    fr.close()


# ---------------------------------------------------------------------------------------------- 进程
def wait_for(pred, what: str = "条件成立", timeout: float = 60.0):
    """等 pred() 成立并返回它的值。时限只是兜底：机器忙，慢一点不算错。"""
    end = time.monotonic() + timeout
    while not (v := pred()):
        if time.monotonic() > end:
            raise AssertionError(f"等了 {timeout:g} 秒，没等到{what}")
        time.sleep(0.05)
    return v


def reap(pid: int, timeout: float = 60.0) -> int | None:
    """等 worker 退出并收尸，不留下僵尸进程。返回退出码，被信号结束的是负的信号号；
    subprocess 模块会顺手收掉不再引用的子进程，已经被它收走的返回 None。"""
    end = time.monotonic() + timeout
    while True:
        try:
            got, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return None
        if got:
            return os.waitstatus_to_exitcode(status)
        if time.monotonic() > end:
            raise AssertionError(f"进程 {pid} 等了 {timeout:g} 秒还没退出")
        time.sleep(0.05)


def kill_worker(pid: int) -> None:
    """杀掉一个 worker 并收尸。"""
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)
    reap(pid)


def _procs() -> list[tuple[int, int, str]]:
    """这台机器上的进程：进程号、进程组号、命令行。僵尸不算。"""
    out = subprocess.run(["ps", "-Aww", "-o", "pid=", "-o", "pgid=", "-o", "stat=", "-o", "command="], check=True,
                         capture_output=True, text=True, errors="replace").stdout
    rows = [r for r in (ln.split(None, 3) for ln in out.splitlines()) if len(r) == 4]
    return [(int(pid), int(pgid), cmd) for pid, pgid, stat, cmd in rows if not stat.startswith("Z")]


def _cwd(pid: int) -> str:
    if sys.platform == "linux":
        with contextlib.suppress(OSError):
            return os.readlink(f"/proc/{pid}/cwd")
        return ""
    out = subprocess.run([shutil.which("lsof") or "/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                         capture_output=True, text=True, errors="replace").stdout
    return next((ln[1:] for ln in out.splitlines() if ln.startswith("n")), "")


# ---------------------------------------------------------------------------------------------- 故障与作业
class Fault:
    """一个故障标记。clear() 或退出 with 就恢复正常。"""

    def __init__(self, path: Path):
        self.path, self._hits = path, 0

    @property
    def hits(self) -> int:
        """已经命中几次。"""
        with contextlib.suppress(FileNotFoundError), open(self.path) as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            self._hits = json.load(f)["hits"]
        return self._hits

    def clear(self) -> None:
        _ = self.hits
        self.path.unlink(missing_ok=True)

    def __enter__(self) -> Fault:
        return self

    def __exit__(self, *exc) -> None:
        self.clear()


@dataclass(frozen=True)
class HostJob:
    dir: Path       # 主机上的作业目录
    pgid: int       # 进程组号，也是组长的进程号


class FakeRemote:
    host = HOST

    def __init__(self, root: Path, env):
        self.root, self.env = Path(os.path.realpath(root)), env
        self.bin, self.home, self.work, self._faults = (self.root / d for d in ("bin", "home", "work", "faults"))
        for d in (self.bin, self.home, self.work, self._faults):
            d.mkdir(parents=True)
        self._seq = itertools.count(1)
        (self.root / "pytest.pid").write_text(str(os.getpid()))
        for name in ("ssh", "setsid"):
            self.program(name, shlex.join([sys.executable, "-I", "-S", str(HOST_SIDE), name, str(self.root)]) + ' "$@"')
        rsync = os.path.dirname(shutil.which("rsync") or "/usr/bin/rsync")      # 两端用同一个 rsync
        self.login_env(HOME=str(self.home), USER="robot", LOGNAME="robot", SHELL="/bin/bash", LANG="en_US.UTF-8",
                       PATH=os.pathsep.join(dict.fromkeys([str(self.bin), rsync, "/usr/bin", "/bin", "/usr/sbin", "/sbin"])),
                       SSH_CONNECTION="192.0.2.1 50022 192.0.2.2 22", SSH_CLIENT="192.0.2.1 50022 22",
                       SSH_AUTH_SOCK=str(self.root / "agent.sock"), X_SERVICE_TOKEN="fake-host-login-secret")

    @staticmethod
    def _put(path: Path, text: str, mode: int = 0o644) -> None:
        """整个换掉：正在跑的 ssh 不会读到写了一半的文件。"""
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(text)
        tmp.chmod(mode)
        os.replace(tmp, path)

    # ------------------------------------------------------------------ 安装与登记
    def install(self, monkeypatch) -> None:
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        self.check()

    def check(self) -> None:
        """PATH 上的 ssh 必须是假的，不是就让测试失败：再往下会真的连出去。"""
        if (found := shutil.which("ssh")) != str(self.bin / "ssh"):
            pytest.fail(f"假 ssh 没有装好：PATH 上的是 {found}", pytrace=False)

    def register(self, name: str = "jobenv", python: str = sys.executable, **kw) -> dict:
        """平台身份把执行环境登记到这台主机。其余参数同 set_runtime_env（env、sync、max_gpus 等）。"""
        self.check()
        return self.env.svc("platform").set_runtime_env(
            name, python, **({"host": HOST, "workdir": str(self.work), "poll_s": 0.1} | kw))

    def login_env(self, **over) -> dict:
        """主机的登录环境。给了参数就先改，值为 None 的去掉。"""
        p = self.root / "login.json"
        env = (json.loads(p.read_text()) if p.exists() else {}) | over
        env = {k: v for k, v in env.items() if v is not None}
        self._put(p, json.dumps(env))
        return env

    def program(self, name: str, command: str) -> None:
        """在主机的 bin/ 里放一个程序，盖住同名的真程序。command 是一行 shell 命令，参数是 "$@"。"""
        self._put(self.bin / name, f"#!/bin/sh\nexec {command}\n", 0o755)

    def gpus(self, rows: str) -> None:
        """给主机装上假的 nvidia-smi，逐行回答“卡号, 已用显存”；再调一次就改写。"""
        self._put(self.root / "gpus.txt", rows)
        self.program("nvidia-smi", shlex.join(["cat", str(self.root / "gpus.txt")]))

    # ------------------------------------------------------------------ 故障注入
    # 字样在脚本全文里找；rsync 没有脚本，在它的远程命令行里找。现在各脚本独有的字样：启动作业 "setsid -f"、查状态 "STATE"、
    # 停止作业 "kill -INT"、挑卡 "nvidia-smi"、取回输出 "--sender"。给了 times 就只生效这么多次。
    # 平台遇到 255 会重试，越等越久；本进程里可以把 jobs.RETRY_WAIT_S 调成 0，worker 子进程里不行。
    def down(self, times: int | None = None) -> Fault:
        """断线：所有 ssh（连同 rsync）都返回 255，什么也不执行。"""
        return self._fault("fail", (), times)

    def fail_on(self, *texts: str, times: int | None = None) -> Fault:
        """脚本里含其中任何一个字样的，返回 255，不执行。"""
        return self._fault("fail", self._texts(texts), times)

    def drop_reply_on(self, *texts: str, times: int | None = None) -> Fault:
        """丢回执：命中的脚本照常执行完，但返回 255、没有输出。主机上做了，平台不知道。"""
        return self._fault("drop", self._texts(texts), times)

    def kill_platform_after(self, *texts: str, times: int | None = 1) -> Fault:
        """命中的脚本（默认是启动作业的那个）执行完之后，杀掉调用 ssh 的 worker，之后由测试用 reap 收尸。
        调用者不是 worker 时拒绝执行，测试会失败。"""
        return self._fault("kill", self._texts(texts or ("setsid -f",)), times)

    def heal(self) -> None:
        """清掉全部故障。"""
        for p in self._faults.glob("*.json"):
            p.unlink(missing_ok=True)

    @staticmethod
    def _texts(texts: tuple[str, ...]) -> tuple[str, ...]:
        if not texts or not all(texts):
            raise ValueError("要给出字样；要全部失败用 down()")
        return texts

    def _fault(self, kind: str, match: tuple[str, ...], times: int | None) -> Fault:
        path = self._faults / f"{kind}-{next(self._seq):03d}.json"
        self._put(path, json.dumps({"match": match, "times": times, "hits": 0}))
        return Fault(path)

    # ------------------------------------------------------------------ 观察
    def _rows(self, name: str) -> list[dict]:
        p = self.root / name
        if not p.exists():
            return []
        with open(p) as f:
            return [json.loads(ln) for ln in f]

    def calls(self, text: str = "") -> list[dict]:
        """ssh 的调用：at、seconds、caller（调用者的进程号）、argv、script、exit、faults。给了字样就只留命中的。"""
        return [c for c in self._rows("ssh.jsonl") if text in (c["script"] or " ".join(c["argv"]))]

    def started(self) -> list[dict]:
        """主机上起过的作业：at、pid、cwd、argv。断言“没有重新提交”就看这里有几条。"""
        return self._rows("setsid.jsonl")

    def live_jobs(self) -> list[HostJob]:
        """主机上还活着的作业。"""
        return self._scan()[0]

    def locks(self) -> list[str]:
        """主机上被占着的显卡锁。"""
        d = self.work / "locks"
        return sorted(p.name for p in d.iterdir()) if d.exists() else []

    def _ours(self, pid: int, cmd: str) -> bool:
        return f"{self.root}/" in cmd or _cwd(pid).startswith(f"{self.root}/")

    def _scan(self) -> tuple[list[HostJob], list[str]]:
        """还活着的作业，与收尾时说不清、要报错的东西。

        作业的进程组号取自作业目录里的 pid 文件。组长的命令行或工作目录在本测试的目录里，整组就都是本测试的（组员只能是它的后代）；
        组长已经不在，就要每个成员都是。"""
        procs, groups, jobs = _procs(), {}, {}
        for pid, pgid, cmd in procs:
            groups.setdefault(pgid, {})[pid] = cmd
        for f in self.work.glob("jobs/*/*/pid"):
            with contextlib.suppress(OSError, ValueError):
                jobs[int(f.read_text())] = f.parent
        mine, odd = [], []
        for pgid, d in jobs.items():
            members = groups.get(pgid)
            if not members:
                continue
            check = {pgid: members[pgid]} if pgid in members else members
            if all(self._ours(pid, cmd) for pid, cmd in check.items()):
                mine.append(HostJob(d, pgid))
            else:
                odd.append(f"{d / 'pid'} 记的进程组 {pgid} 不像是本测试的：{check}")
        odd += [f"作业 {s['pid']} 还活着，但没有 pid 文件记着它（{s['cwd']}）"
                for s in self.started() if s["pid"] in groups and s["pid"] not in jobs]
        # worker 死了，它发出去的脚本照样往下走，可能正要起一个作业
        odd += [f"ssh 还没执行完：{cmd}" for _, _, cmd in procs if f" {self.root}/bin/ssh " in cmd or f" ssh {self.root} " in cmd]
        return mine, odd

    # ------------------------------------------------------------------ 收尾
    def close(self, patience: float = 10.0) -> None:
        """停掉本测试留下的 worker，再结束主机上还活着的作业，最多等 patience 秒。确认不了是谁的进程不动，让测试失败、由人来看。"""
        worker = f"cyberstudio.cli --home {self.env.store.home} worker "
        for pid, _, cmd in _procs():        # 先停 worker：它还会往主机上起作业
            if worker in cmd:
                kill_worker(pid)
        end = time.monotonic() + patience
        while True:
            mine, odd = self._scan()
            for job in mine:
                with contextlib.suppress(ProcessLookupError, PermissionError):      # macOS：组里只剩僵尸时报没有权限
                    os.killpg(job.pgid, signal.SIGKILL)
            if not (mine or odd) or time.monotonic() > end:
                break
            time.sleep(0.05)
        refused = self.root / "refused"
        problems = [f"没能结束 {job}" for job in mine] + odd + (refused.read_text().splitlines() if refused.exists() else [])
        if problems:
            pytest.fail("假远程主机：" + "；".join(problems), pytrace=False)
