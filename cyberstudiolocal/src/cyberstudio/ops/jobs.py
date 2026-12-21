"""子进程作业的启动、轮询与回收。本机前台、本机后台与远程主机用同一套约定。

机器人研发里的工具大多不是几秒钟返回的（一次训练几小时）。所以子进程不再是“调用后阻塞到结束”，而是：
启动 → 定期查看状态与进度 → 响应取消与超时 → 回收输出。远程主机上的作业与启动它的本机进程无关：
本机进程中断后，恢复运行时会接回还在跑（或已经跑完）的那个作业，而不是重新提交。
作业停没停说不准时不另起一个，抛 JobUnconfirmed，运行停在失联（连不上主机）或状态未知（连得上，认不出进程），等 cyber recover 再核对；
整个进程组都退出了才算停了，这时才释放显卡。

作业目录里的文件（本机前台作业的作业目录，就是运行目录里的 work/<节点>-a<尝试>）：
  input.json            平台写的输入（AdapterInput.v1）
  command.sh            实际执行的命令（远程 / 后台作业）；环境变量由启动脚本给，只列名字（见 jobenv.py）
  stdout.log stderr.log 标准输出与错误
  started/ stopping/    启动标记：作业的第一步是占住它，所以一个作业目录只会启动一次；停止标记：已经发过中断信号
  ident pid             作业是谁：主机的启动标识与进程的启动时刻；进程号，也是进程组号。作业自己写
  exit_code gpu         退出码、选中的显卡（远程 / 后台作业，由启动脚本写）
  out/                  适配器的输出：outputs.json 与产物文件
  out/progress.jsonl    适配器可以逐行追加 {"fraction": 0~1, "message": "..."}，平台转成进度事件
作业的句柄（在哪台主机、哪个目录、到哪一步）在运行目录的 work/<节点>-a<尝试> 里：remote.json，本机前台作业的是 job.json。
"""
from __future__ import annotations

import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from . import mask as masking
from .common import Cancelled, JobUnconfirmed, OpContext, OpFailure, Superseded
from .jobenv import GPU_VAR, JobEnv
from .mask import Mask

LOCAL_HOSTS = ("localhost", "local")     # 这两个名字表示“本机后台作业”：不经 ssh，其余流程与远程主机相同
REMOTE, LOCAL = "remote.json", "job.json"        # 作业的句柄：主机上的作业、本机前台的作业
OPEN = ("preparing", "launched")         # 句柄的 phase：就要启动、启动了。之后是 done（成功结束）或 ended（失败、停了、没启动成）
PROGRESS = "progress.jsonl"
KILL_GRACE_S = 20.0                      # 取消或超时：先发中断信号（训练会借此保存检查点），到时仍未退出再强制结束
JOB_FILES = ("stdout.log", "stderr.log", "exit_code", "pid", "gpu", "gpu_lock")   # 取回本机留档的作业文件
# 复用同一条 ssh 连接：轮询每几秒一次，逐次新建连接既慢，经隧道访问的主机上还经常被中途断开
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30",
            "-o", "ControlMaster=auto", "-o", "ControlPath=~/.ssh/cyber-%C", "-o", "ControlPersist=300"]
LOST_LOG_AFTER = 4                       # 连续这么多次轮询失败才记一条日志（偶发的断开不值得记）
LOST_AFTER_S = 1800.0                    # 连不上主机多久算失联，不再等下去（执行环境登记的 lost_after_s 优先）
RETRIES, RETRY_WAIT_S = 5, 3.0           # 连接中断时的重试次数与基础等待
RSYNC_TRANSIENT = (10, 12, 30, 35, 255)  # rsync：套接字错误、数据流错误、超时、ssh 断开
NOT_SEEN, UNSURE = 76, 77                # 平台脚本的退出码：没等到作业报出进程号；那个进程说不清是不是这个作业


class JobError(Exception):
    def __init__(self, message: str, code: int | None = None):
        self.code = code                 # 平台脚本的退出码
        super().__init__(message)


class Remote:
    """一台执行主机：在上面跑一段脚本、推送与取回目录。host 是 ssh 配置里的主机别名，或 localhost。"""

    def __init__(self, host: str):
        self.host = host
        self.local = host in LOCAL_HOSTS
        self.mask = Mask()               # 给作业的密钥：脚本出错时，带回来的标准错误里可能有

    def _shell(self) -> list[str]:
        if self.local:
            return ["bash", "-s"]
        return ["ssh", *SSH_OPTS, self.host, "bash", "-s"]

    def _loc(self, path: str) -> str:
        return path if self.local else f"{self.host}:{path}"

    def sh(self, script: str, *, timeout: float = 120.0) -> subprocess.CompletedProcess:
        return subprocess.run(self._shell(), input=script, text=True, capture_output=True, timeout=timeout)

    def must(self, script: str, *, timeout: float = 120.0, what: str = "远程命令") -> str:
        """执行脚本，非零退出即报错。连接层面的失败（ssh 退出码 255）会重试，所以脚本必须可以重复执行。"""
        for attempt in range(RETRIES):
            p = self.sh(script, timeout=timeout)
            if p.returncode != 255 or self.local or attempt == RETRIES - 1:
                break
            time.sleep(RETRY_WAIT_S * (attempt + 1))
        if p.returncode != 0:
            lost = p.returncode == 255 and not self.local
            raise JobError(f"{what}失败（{'连不上 ' if lost else ''}{self.host}，退出码 {p.returncode}）："
                           f"{self.mask.text(p.stderr or p.stdout).strip()[-600:]}", p.returncode)
        return p.stdout

    def _rsync(self, args: list[str], timeout: float) -> None:
        """同步是可续传、可重复的：连接中断（经隧道访问的主机上常见）时重试几次。"""
        cmd = ["rsync", "-a", "--partial", "--timeout=120"] + \
            ([] if self.local else ["-e", "ssh " + " ".join(SSH_OPTS)]) + args
        for attempt in range(RETRIES):
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            if p.returncode not in RSYNC_TRANSIENT or self.local or attempt == RETRIES - 1:
                break
            time.sleep(RETRY_WAIT_S * (attempt + 1))
        if p.returncode != 0:
            raise JobError(f"同步失败（{self.host}，退出码 {p.returncode}）：{self.mask.text(p.stderr).strip()[-600:]}")

    def push_dir(self, src: Path, dst: str, *, delete: bool = False, excludes: tuple[str, ...] = (),
                 timeout: float = 1800.0) -> None:
        """把本机目录 src 的内容同步成主机上的目录 dst。被排除的路径在主机上不会被删除。"""
        args = (["--delete"] if delete else []) + [f"--exclude={e}" for e in excludes]
        self._rsync(args + [str(src).rstrip("/") + "/", self._loc(dst.rstrip("/") + "/")], timeout)

    def push_file(self, src: Path, dst: str, *, timeout: float = 1800.0) -> None:
        self._rsync([str(src), self._loc(dst)], timeout)

    def pull_dir(self, src: str, dst: Path, *, excludes: tuple[str, ...] = (), timeout: float = 3600.0) -> None:
        dst.mkdir(parents=True, exist_ok=True)
        self._rsync([f"--exclude={e}" for e in excludes] + [self._loc(src.rstrip("/") + "/"), str(dst) + "/"], timeout)

    def pull_files(self, src: str, dst: Path, names: tuple[str, ...], *, timeout: float = 600.0) -> None:
        """只取回目录 src 顶层的这几个文件（不存在的跳过）。作业目录里可能有很大的中间文件，不能整目录取回。"""
        dst.mkdir(parents=True, exist_ok=True)
        self._rsync([f"--include={n}" for n in names] + ["--exclude=*", self._loc(src.rstrip("/") + "/"), str(dst) + "/"],
                    timeout)


def _q(s: str) -> str:
    return shlex.quote(str(s))


def _emit_progress(ctx: OpContext, text: str, mask: Mask) -> None:
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and isinstance(d.get("fraction"), (int, float)):
            ctx.progress(float(d["fraction"]), mask.text(str(d.get("message") or "")))


# ---------------------------------------------------------------------------------------------- 作业是谁，还在不在
# 主机的启动标识、进程的启动时刻：Linux 看 /proc，macOS 看 sysctl 与 ps
_IDS = r"""
boot() { cat /proc/sys/kernel/random/boot_id 2>/dev/null || /usr/sbin/sysctl -n kern.bootsessionuuid; }
born() { if [ -r "/proc/$1/stat" ]; then sed 's/.*) //' "/proc/$1/stat" | cut -d' ' -f20; else LC_ALL=C TZ=UTC ps -o lstart= -p "$1" | awk '{$1=$1; print}'; fi; }
"""
# begin 作业目录：作业的第一步。占住启动标记，写下自己是谁；占不住（启动过了，或者恢复时不让它再启动了）就不往下走
_BEGIN = _IDS + """begin() { (cd "$1" && mkdir started && { boot; born $$; } > ident && echo $$ > pid); }
"""
# alive 作业目录：那里的作业还在不在，0 在，1 不在，2 说不准。看整个进程组（僵尸不算），再核对身份：
#   主机重启过，不在（主机名也变了的，可能根本是在另一台机器上起的，说不准：那时 ELSEWHERE=2）。
#   组长还在、启动时刻一致，是它；不一致，进程号已经给了别的进程，而系统只在原来的组空了之后才会再用这个号，所以不在——可是命令行
#   或工作目录又像是它，就说不准。组长退出了、组里还有成员的，每个成员都像是它才算
_ALIVE = _IDS + r"""
members() { ps -A -o pgid= -o pid= -o stat= | awk -v g="$1" '$1 == g && $3 !~ /^Z/ {print $2} END {if (!NR) print "unknown"}'; }
looks() { { ps -ww -o command= -p "$1"; readlink "/proc/$1/cwd" || /usr/sbin/lsof -a -p "$1" -d cwd -Fn; } 2>/dev/null |
  awk -v a="$2" -v b="$(cd "$2" && pwd -P)" 'index($0 "/", a "/") || index($0 "/", b "/") {f = 1} END {exit !f}'; }
alive() {
  local g left was since now m
  g=$(cat "$1/pid" 2>/dev/null); [ -n "$g" ] || return 1
  { read -r was; read -r since; } 2>/dev/null < "$1/ident"
  now=$(boot)
  [ -n "$was" ] && [ -n "$now" ] && [ "$now" != "$was" ] && return ${ELSEWHERE:-1}
  left=$(members "$g"); [ -n "$left" ] || return 1
  [ -n "$was" ] && [ -n "$since" ] && [ -n "$now" ] || return 2
  if echo "$left" | grep -qx "$g"; then
    [ "$(born "$g")" = "$since" ] && return 0
    looks "$g" "$1" && return 2 || return 1
  fi
  for m in $left; do looks "$m" "$1" || return 2; done
}
"""
# 还没启动的（启动脚本没执行过，或者正在路上），占住启动标记：以后也启动不了，就算停了
_FORBID = "[ -s pid ] || [ -s exit_code ] || { mkdir started 2>/dev/null && echo 137 > exit_code; }"


def _look(job: str, first: str = "") -> str:
    """脚本：作业现在怎么样（STATE 一行）、选中的显卡（GPU 一行）。退出码放在后面看：先看的话，刚好在两步之间结束的会被当成
    没有留下退出码。"""
    return f"""{_ALIVE}
cd {_q(job)} 2>/dev/null || {{ echo "STATE missing"; exit 0; }}
{first}
alive "$PWD" && a=0 || a=$?
if [ -s exit_code ]; then echo "STATE done $(cat exit_code)"
elif [ -s pid ]; then case $a in 0) echo "STATE running" ;; 1) echo "STATE dead" ;; *) echo "STATE unsure $(cat pid)" ;; esac
elif [ -n "$(find started -maxdepth 0 -mmin +2 2>/dev/null)" ]; then echo "STATE dead"
else echo "STATE starting"; fi
echo "GPU $(cat gpu 2>/dev/null)"
"""


def _seen(out: bytes) -> tuple[str, int | None, str, bytes]:
    """_look 的输出 → 状态、退出码（说不准的是进程号）、选中的显卡，与后面剩下的内容。"""
    head, _, rest = out.partition(b"\n")
    gpu_line, _, body = rest.partition(b"\n")
    parts = head.decode().split()
    state = parts[1] if len(parts) > 1 and parts[0] == "STATE" else "missing"
    code = int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else None
    return state, code, gpu_line.decode()[4:].strip(), body


def _mark(path: Path, **fields) -> None:
    """改写句柄。先写临时文件再换名，写到一半被杀也不会留下半份。"""
    doc = (json.loads(path.read_text()) if path.exists() else {}) | fields
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def handles(run_dir: Path) -> dict[str, dict]:
    """一个运行的每个节点最近起的那个作业：节点 → 句柄，另带句柄文件的位置 path 与第几次尝试起的 attempt。"""
    out: dict[str, dict] = {}
    for p in [p for name in (REMOTE, LOCAL) for p in run_dir.glob(f"work/*-a*/{name}")]:
        node, _, n = p.parent.name.rpartition("-a")
        with suppress(OSError, ValueError):
            if int(n) > out.get(node, {}).get("attempt", 0):
                out[node] = json.loads(p.read_text()) | {"path": p, "attempt": int(n)}
    return out


def _ask(h: dict, script: str, *, what: str, timeout: float = 60.0) -> str:
    """到作业所在的主机上执行脚本，返回输出。连不上、或者脚本说不准，抛 JobUnconfirmed。"""
    remote = Remote(h["host"])
    if remote.local and h.get("machine") != socket.gethostname():
        script = "ELSEWHERE=2\n" + script
    try:
        return remote.must(script, timeout=timeout, what=what)
    except (JobError, subprocess.TimeoutExpired) as e:
        raise _unconfirmed(e, h["host"], h["job"]) from e


def _unconfirmed(e: JobError | subprocess.TimeoutExpired, host: str, job: str, say: str = "") -> JobUnconfirmed:
    if isinstance(e, subprocess.TimeoutExpired):
        return JobUnconfirmed(f"{say}{host} 没有回应", host, job, unreachable=True)
    return JobUnconfirmed(f"{say}{e}", host, job, again=e.code != UNSURE, unreachable=e.code == 255 and host not in LOCAL_HOSTS)


def reconcile(h: dict) -> str:
    """一个作业现在怎么样：running 还在跑；succeeded 成功结束，结果等着取；stopped 确认停了。说不准就抛 JobUnconfirmed。"""
    state, code, _, _ = _seen(_ask(h, _look(h["job"], _FORBID), what="查询作业").encode())
    if state in ("unsure", "starting"):
        why = f"进程 {code} 说不清是不是这个作业" if state == "unsure" else "作业刚启动，还没报出进程号"
        raise JobUnconfirmed(f"{h['host']} 上的{why}", h["host"], h["job"], again=state == "starting")
    if state == "running":
        return state
    return "succeeded" if code == 0 else "stopped"


def stop(h: dict) -> None:
    """停掉一个作业：中断整个进程组，宽限期后强制。组里一个不剩了才写退出码、释放显卡预留；没能确认就抛 JobUnconfirmed。
    可以重复执行（断线重试、再一次 recover）：中断信号只发一次，免得打断它正在保存的检查点。"""
    _ask(h, f"""{_ALIVE}
cd {_q(h["job"])} 2>/dev/null || exit 0
{_FORBID}
for i in 1 2 3 4 5; do [ -s pid ] || [ -s exit_code ] && break; sleep 1; done
g=$(cat pid 2>/dev/null)
gone() {{ for i in $(seq 1 "$1"); do [ -n "$(members "$g")" ] || return 0; sleep 0.5; done; return 1; }}
alive "$PWD" && a=0 || a=$?
if [ $a = 2 ]; then echo "进程组 $g 说不清是不是这个作业，没有动它" >&2; exit {UNSURE}
elif [ $a = 0 ]; then
  mkdir stopping 2>/dev/null && kill -INT -- -"$g"
  gone {int(2 * KILL_GRACE_S)} || {{ kill -KILL -- -"$g"; gone 10; }} || {{ echo "进程组 $g 没有停下来" >&2; exit 1; }}
elif [ -z "$g" ] && [ ! -s exit_code ] && [ -z "$(find started -maxdepth 0 -mmin +2)" ]; then
  echo "作业刚启动，还没报出进程号" >&2; exit {NOT_SEEN}
fi
{_release(h["job"])}
""", what="停止作业", timeout=KILL_GRACE_S + 60)


def _release(job: str) -> str:
    """脚本：作业停了，写下退出码，释放它预留的显卡（预留标记可能已经是别的作业的了）。"""
    return f"""[ -s exit_code ] || echo 137 > exit_code
L=$(cat gpu_lock 2>/dev/null); [ -n "$L" ] && [ "$(cat "$L/job" 2>/dev/null)" = {_q(job)} ] && rm -rf "$L"
exit 0"""


def write_off(h: dict) -> None:
    """人说这个作业停了（recover --confirm-stopped）：照停了处理，不动进程。主机连不上也算数：那里的显卡预留，下次挑卡时会清掉。"""
    with suppress(subprocess.TimeoutExpired):
        Remote(h["host"]).sh(f"cd {_q(h['job'])} 2>/dev/null || exit 0\nmkdir started 2>/dev/null\n{_release(h['job'])}", timeout=60)
    _mark(h["path"], phase="ended")


def settle(h: dict, *, keep: bool = True) -> bool:
    """弄清一个作业的下落：接得回来（在主机上，还在跑或已经成功结束）返回 True，确认停了返回 False，说不准就抛 JobUnconfirmed。
    不留它（keep=False）的，与接不回来的（本机前台的），还在跑就停掉。"""
    if h.get("phase") not in (*OPEN, "done"):
        return False
    if keep and h["path"].name == REMOTE and reconcile(h) != "stopped":
        return True
    stop(h)                                      # 已经停了的也走一遍：组里可能还有成员，显卡预留可能还没释放
    _mark(h["path"], phase="ended")
    return False


# ---------------------------------------------------------------------------------------------- 本机前台
@contextmanager
def _log_files(work: Path, mask: Mask):
    """作业的标准输出与错误。没有给密钥就直接写进文件；给了就先过一遍打码，落到磁盘上的已经没有密钥。
    打码的是单独的小进程（mask.py），不在本进程里：本进程没了，作业照样打印得出去，日志也照样打码。"""
    with open(work / "stdout.log", "wb") as so, open(work / "stderr.log", "wb") as se:
        if not mask:
            yield so, se
            return
        pumps = [subprocess.Popen([sys.executable, "-I", "-S", masking.__file__], stdin=subprocess.PIPE, stdout=f,
                                  env={masking.VALUES: json.dumps(mask.values)}, start_new_session=True) for f in (so, se)]
        try:
            yield [p.stdin for p in pumps]
        finally:
            for p in pumps:
                p.stdin.close()
            for p in pumps:              # 作业留下的后台进程还占着输出时，不等它
                with suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=5.0)


def run_local(ctx: OpContext, cmd: list[str], *, cwd: Path, env: JobEnv, work: Path, out_dir: Path, timeout: float,
              poll_s: float = 0.2) -> int:
    """在本机启动子进程并等它结束；期间转发进度、响应取消与超时。返回退出码。
    不是自己结束的（取消、超时、出错、Ctrl-C），停掉整个进程组才返回，停不掉就抛 JobUnconfirmed。"""
    t0 = time.time()
    offset, last_cancel_check = 0, 0.0
    prog = out_dir / PROGRESS
    env.load()
    environ, proc = env.local(), None
    with _log_files(work, env.mask) as (so, se):
        def gone(wait: float) -> bool:
            """整个进程组都退出了没有，最多等 wait 秒。"""
            end = time.monotonic() + wait
            while True:
                proc.poll()              # 收尸：僵尸也还算在组里
                try:
                    os.killpg(proc.pid, 0)
                except (ProcessLookupError, PermissionError):      # macOS：组里只剩僵尸时报没有权限
                    return True
                if time.monotonic() > end:
                    return False
                time.sleep(0.05)

        def halt() -> None:
            for sig, wait in ((signal.SIGINT, KILL_GRACE_S), (signal.SIGKILL, 5.0)):
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, sig)
                if gone(wait):
                    return
            raise JobUnconfirmed(f"本机的作业没有停下来（进程组 {proc.pid}）", "localhost", str(work))

        # 先记下来再启动：启动之后、记下之前被杀，也找得到这个作业
        _mark(work / LOCAL, host="localhost", machine=socket.gethostname(), job=str(work), phase="launched")
        try:
            # 换成作业自己的命令时，去掉 shell 加进来的变量：作业看到的还是只有名单里的
            own = _BEGIN + 'begin "$0" && exec env -u PWD -u OLDPWD -u SHLVL -u _ "$@"'
            proc = subprocess.Popen(["sh", "-c", own, str(work), *cmd], cwd=cwd, env=environ, stdout=so, stderr=se,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
            while True:
                try:
                    rc = proc.wait(timeout=poll_s)
                except subprocess.TimeoutExpired:
                    rc = None
                if prog.exists():
                    with open(prog, "rb") as f:
                        f.seek(offset)
                        chunk = f.read()
                    cut = chunk.rfind(b"\n") + 1
                    if cut:
                        _emit_progress(ctx, chunk[:cut].decode("utf-8", "replace"), env.mask)
                        offset += cut
                if rc is not None:
                    break
                now = time.time()
                if now - last_cancel_check >= 1.0:
                    last_cancel_check = now
                    ctx.check_cancel()
                if now - t0 > timeout:
                    raise OpFailure("op_error", f"外部适配器超时（{timeout:g} s）", return_to=ctx.manifest.get("owner", ""))
        except BaseException:
            if proc:
                halt()
            _mark(work / LOCAL, phase="ended")
            raise
        _mark(work / LOCAL, phase="ended")
        return rc


# ---------------------------------------------------------------------------------------------- 远程 / 后台
def _state(remote: Remote, job: str, offset: int) -> tuple[str, int | None, str, bytes]:
    """一次往返取回：状态（running / starting / unsure / done / dead / missing）、退出码、选中的显卡、progress.jsonl 自 offset 起的新内容。"""
    script = f"""{_look(job)}
[ -f out/{PROGRESS} ] && tail -c +{offset + 1} out/{PROGRESS}
exit 0
"""
    p = subprocess.run(remote._shell(), input=script.encode(), capture_output=True, timeout=60)
    if p.returncode != 0:
        raise JobError(remote.mask.text(p.stderr.decode("utf-8", "replace")).strip()[-300:] or f"退出码 {p.returncode}")
    return _seen(p.stdout)


def _reserve_gpu(remote: Remote, root: str, job: str, pref: str, *, idle_mib: int, max_gpus: int) -> str:
    """为作业定下显卡，返回卡号（空字符串表示不指定）。

    pref 是具体卡号时照用。pref 为 auto 时只在空闲的卡里挑（显存占用低于 idle_mib），并在 <root>/locks/gpu<N> 留一个预留标记，
    这样本平台同时启动的两个作业不会挑到同一张卡；作业结束时标记随之删除，作业已经不在的标记在下次挑卡时清掉。
    这只是共用主机上的最小约定：别人的作业靠“只挑空闲的卡”避开，不是集群调度。可重复执行。"""
    out = remote.must(f"""{_ALIVE}
set -e
ROOT={_q(root)}; JOB={_q(job)}; PREF={_q(pref)}; IDLE={int(idle_mib)}; MAX={int(max_gpus)}
cd "$JOB"
if [ -f gpu ]; then cat gpu; exit 0; fi
: > gpu_lock
if [ "$PREF" != "auto" ]; then echo "$PREF" > gpu; echo "$PREF"; exit 0; fi
if ! command -v nvidia-smi >/dev/null 2>&1; then echo "" > gpu; echo ""; exit 0; fi
mkdir -p "$ROOT/locks"
now=$(date +%s); held=0
for L in "$ROOT"/locks/gpu*; do
  [ -d "$L" ] || continue
  j=$(cat "$L/job" 2>/dev/null || true); ts=$(cat "$L/ts" 2>/dev/null || echo 0)
  a=1; if [ -n "$j" ] && [ ! -f "$j/exit_code" ]; then a=0; alive "$j" || a=$?; fi
  if [ $a != 1 ]; then
    held=$((held+1))                       # 作业还在跑，或者说不准
  elif [ -n "$j" ] && [ ! -f "$j/exit_code" ] && [ ! -f "$j/pid" ] && [ $((now - ts)) -lt 120 ]; then
    held=$((held+1))                       # 刚预留、还没来得及启动
  else
    rm -rf "$L"                            # 作业已经不在：清掉失效的预留
  fi
done
if [ "$MAX" -gt 0 ] && [ "$held" -ge "$MAX" ]; then
  echo "本平台在这台主机上已占用 $held 张显卡，达到登记的上限 $MAX" >&2; exit 75
fi
for g in $(nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits | awk -F', *' -v idle="$IDLE" '$2+0 < idle {{print $1}}'); do
  if mkdir "$ROOT/locks/gpu$g" 2>/dev/null; then
    echo "$JOB" > "$ROOT/locks/gpu$g/job"; echo "$now" > "$ROOT/locks/gpu$g/ts"
    echo "$ROOT/locks/gpu$g" > gpu_lock
    echo "$g" > gpu; echo "$g"; exit 0
  fi
done
echo "没有空闲的显卡（显存占用低于 $IDLE MiB，且没有被本平台的其他作业预留）" >&2; exit 75
""", what="选择显卡")
    return out.strip().splitlines()[-1].strip() if out.strip() else ""


def _launch(remote: Remote, job: str, env: JobEnv) -> None:
    """启动作业并让它脱离启动者：自成一个会话与进程组（取消时整组结束），把进程号写进 pid，结束时把退出码写进 exit_code，
    并释放显卡预留。作业只拿到 env 给的环境。可以重复执行：一个作业目录只会启动一次。"""
    wrapper = (_BEGIN + 'begin . || exit 1; [ -n "$CYBER_GPU" ] && export CUDA_VISIBLE_DEVICES="$CYBER_GPU"; '
               'bash command.sh; echo $? > exit_code; L=$(cat gpu_lock 2>/dev/null); [ -n "$L" ] && rm -rf "$L"; true')
    if remote.local:        # 本机后台作业：macOS 没有 setsid 命令，用 start_new_session 达到同样的效果
        with open(Path(job, "stdout.log"), "wb") as so, open(Path(job, "stderr.log"), "wb") as se:
            subprocess.Popen(["bash", "-c", wrapper], cwd=job, env=env.local(), stdout=so, stderr=se,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        for _ in range(50):
            if Path(job, "pid").exists():
                return
            time.sleep(0.1)
        raise JobError("作业启动了，没等到它报出进程号", NOT_SEEN)
    # 不用 “命令 &”：非交互 shell 里这样启动的后台进程会忽略中断信号，取消时训练就来不及保存检查点。
    # setsid -f 自己派生出脱离终端的新会话，信号处置保持默认。
    start = f"setsid -f nohup bash -c {_q(wrapper)} > stdout.log 2> stderr.log < /dev/null"
    remote.must(f"""
set -e
cd {_q(job)}
if [ ! -d started ]; then
{env.remote_script(start)}
fi
for i in $(seq 1 50); do [ -s pid ] && exit 0; sleep 0.1; done
echo "作业启动了，没等到它报出进程号" >&2; exit {NOT_SEEN}
""", what="启动作业")


def list_jobs(remote: Remote, root: str) -> list[dict]:
    """主机上本平台的作业目录：状态、占用空间、最后改动时间、用的显卡、输出是否已取回。"""
    out = remote.must(f"""{_ALIVE}
cd {_q(root.rstrip("/") + "/jobs")} 2>/dev/null || exit 0
now=$(date +%s)
for d in */*/; do
  [ -d "$d" ] || continue
  d=${{d%/}}
  if [ -f "$d/exit_code" ]; then st="done:$(cat "$d/exit_code")"
  else alive "$PWD/$d"; case $? in 0) st=running ;; 1) st=dead ;; *) st=unsure ;; esac; fi
  kb=$(du -sk "$d" 2>/dev/null | cut -f1)
  mt=$(stat -c %Y "$d" 2>/dev/null || stat -f %m "$d")
  col=no; [ -f "$d/collected" ] && col=yes
  printf '%s\\t%s\\t%s\\t%s\\t%s\\t%s\\n' "$d" "$st" "${{kb:-0}}" "$((now - mt))" "$(cat "$d/gpu" 2>/dev/null)" "$col"
done
""", what="列出作业目录")
    rows = []
    for line in out.splitlines():
        f = line.split("\t")
        if len(f) != 6:
            continue
        state, _, code = f[1].partition(":")
        rows.append({"job": f[0], "run_id": f[0].split("/")[0], "state": state,
                     "exit_code": int(code) if code.lstrip("-").isdigit() else None, "kb": int(f[2] or 0),
                     "age_s": int(f[3] or 0), "gpu": f[4], "collected": f[5] == "yes"})
    return rows


def gc_jobs(remote: Remote, root: str, *, older_than_s: float, dry_run: bool = False) -> dict:
    """删除主机上已经结束（或进程已不在）且超过期限的作业目录，顺带清掉失效的显卡预留。正在运行的、说不准的作业不动；
    只动 <root>/jobs 与 <root>/locks 下的内容。"""
    root = root.rstrip("/")
    if not root.startswith("/") or root in ("", "/"):
        raise JobError(f"工作目录不合法：{root!r}")
    rows = list_jobs(remote, root)
    victims = [r for r in rows if r["state"] in ("done", "dead") and r["age_s"] >= older_than_s]
    if victims and not dry_run:
        paths = " ".join(_q(f"{root}/jobs/{r['job']}") for r in victims)
        remote.must(f"""
rm -rf {paths}
cd {_q(root + "/jobs")} && for d in */; do [ -d "$d" ] && rmdir "$d" 2>/dev/null; done
for L in {_q(root)}/locks/gpu*; do
  [ -d "$L" ] || continue
  j=$(cat "$L/job" 2>/dev/null || true)
  if [ -z "$j" ] || [ ! -d "$j" ] || [ -f "$j/exit_code" ]; then rm -rf "$L"; fi
done
exit 0
""", what="清理作业目录")
    return {"removed": [] if dry_run else victims, "would_remove": victims if dry_run else [],
            "kept": [r for r in rows if r not in victims],
            "freed_kb": 0 if dry_run else sum(r["kb"] for r in victims)}


def _pull_logs(remote: Remote, job: str, work: Path, env: JobEnv) -> None:
    """把日志与状态文件取回来。作业用到密钥的，先取到临时目录，打过码再放进来；没法打码的（JobEnv.reattach），日志不取。"""
    names = JOB_FILES if env.logs else tuple(n for n in JOB_FILES if not n.endswith(".log"))
    if not env.mask:
        remote.pull_files(job, work, names)
        return
    with tempfile.TemporaryDirectory(prefix="cyber-logs-") as td:
        remote.pull_files(job, Path(td), names)
        for p in Path(td).iterdir():
            with open(p, "rb") as src, open(work / p.name, "wb") as dst:
                env.mask.copy(src, dst)


def run_remote(ctx: OpContext, cmd: list[str], *, env_spec: dict, work: Path, out_dir: Path, spec: dict,
               timeout: float, env: JobEnv) -> int:
    """在执行主机上以后台作业的方式运行，轮询到结束后把 out/ 与日志取回本机。返回退出码。

    env_spec 是登记的执行环境：host、workdir（主机上的工作根目录）、
    sync（提交前要同步到主机的本机目录，保证主机上跑的就是本机登记摘要的那份代码）、poll_s（轮询间隔）、
    lost_after_s（连不上主机多久算失联）。env 是作业的环境变量。
    ctx.job 是以前的尝试起的作业（还在跑，或已经成功结束）：接回它，不重新提交，也不取密钥。"""
    old = ctx.job
    host, root = old["host"] if old else env_spec["host"], (env_spec.get("workdir") or "").rstrip("/")
    remote = Remote(host)
    poll_s, lost_after = float(env_spec.get("poll_s") or 5.0), float(env_spec.get("lost_after_s") or LOST_AFTER_S)
    owner = ctx.manifest.get("owner", "")
    job = old["job"] if old else f"{root}/jobs/{ctx.run_id}/{work.name}"
    if old:
        ctx.runtime_digest = old.get("runtime_digest", "")          # 来源记录写它当时的执行环境
    handle = {"host": host, "machine": socket.gethostname(), "job": job, "attached": bool(old), "runtime_digest": ctx.runtime_digest,
              "launched_at": float((old or {}).get("launched_at") or time.time())}
    if old:
        env.reattach()
    else:
        env.load()                       # 缺授权、缺密钥的，在主机上动手之前就报错
    remote.mask = env.mask

    try:
        if not old:
            # 主机上的日志是作业自己写的原文，没有打码：用到密钥的作业，目录只有自己能进
            private = f" && chmod 700 {_q(job)}" if env.secret_env else ""
            remote.must(f"mkdir -p {_q(job)}/out {_q(job)}/inputs{private}", what="创建作业目录")
            for s in env_spec.get("sync") or []:
                dst = s["dst"] if s["dst"].startswith("/") else f"{root}/{s['dst']}"
                remote.must(f"mkdir -p {_q(dst)}", what="创建代码目录")
                remote.push_dir(Path(s["src"]), dst, delete=True, excludes=("__pycache__/", ".DS_Store", "*.pyc"))
            rspec = json.loads(json.dumps(spec))
            rspec["output_dir"] = f"{job}/out"
            for name, inp in (rspec.get("inputs") or {}).items():
                remote.push_file(Path(inp["path"]), f"{job}/inputs/{name}")
                inp["path"] = f"{job}/inputs/{name}"
            (work / "input.remote.json").write_text(json.dumps(rspec, ensure_ascii=False, indent=2))
            remote.push_file(work / "input.remote.json", f"{job}/input.json")
            gpu_pref = env.give.pop(GPU_VAR, "")                  # 卡号定下来之后由启动脚本导出
            (work / "command.sh").write_text(f"# 启动时给的环境变量：{' '.join(sorted(env.give))}\n"
                                             f"cd {_q(job)}\nexec {shlex.join(cmd + ['--input', f'{job}/input.json'])}\n")
            remote.push_file(work / "command.sh", f"{job}/command.sh")
            gpu = _reserve_gpu(remote, root, job, gpu_pref, idle_mib=int(env_spec.get("gpu_idle_mib") or 1000),
                               max_gpus=int(env_spec.get("max_gpus") or 0))
            if gpu:
                env.give["CYBER_GPU"] = gpu
            # 先记下来再启动：启动之后、记下之前被杀，也找得到这个作业
            _mark(work / REMOTE, **handle, phase="preparing")
            ctx.platform_event("job.preparing", {"host": host, "job": job})
            try:
                _launch(remote, job, env)
            except (JobError, subprocess.TimeoutExpired) as e:
                if isinstance(e, subprocess.TimeoutExpired) or e.code in (255, NOT_SEEN):      # 没有回执：可能已经起来了
                    raise _unconfirmed(e, host, job, "没有收到启动作业的回执：") from e
                _mark(work / REMOTE, phase="ended")
                raise
    except (JobError, subprocess.TimeoutExpired) as e:
        raise OpFailure("op_error", f"无法在 {host} 上启动作业：{e}", return_to="platform")

    offset, failures, gpu_seen, lost_since = 0, 0, None, 0.0
    try:
        _mark(work / REMOTE, **handle, phase="launched")
        ctx.platform_event("job.attached" if old else "job.launched", {"host": host, "job": job})
        while True:
            try:
                st, code, gpu, body = _state(remote, job, offset)
                if failures >= LOST_LOG_AFTER:
                    ctx.log(f"与 {host} 的连接已恢复（失联 {time.monotonic() - lost_since:.0f} 秒，{failures} 次轮询）")
                failures = 0
            except (JobError, subprocess.TimeoutExpired) as e:
                failures += 1
                if failures == 1:
                    lost_since = time.monotonic()        # 不用 time.time()：这台机器睡了一觉，不算失联
                if failures == LOST_LOG_AFTER:
                    ctx.log(f"连不上 {host}（已连续 {failures} 次），作业可能还在主机上运行，继续重试：{str(e)[:160]}")
                if time.monotonic() - lost_since > lost_after:
                    raise JobUnconfirmed(f"连不上 {host} 超过 {lost_after:g} 秒（{str(e)[:160]}）", host, job, unreachable=True) from e
                st, code, gpu, body = "unknown", None, "", b""
            if gpu and gpu != gpu_seen:
                gpu_seen = gpu
                ctx.platform_event("job.gpu", {"host": host, "gpu": gpu})
            cut = body.rfind(b"\n") + 1
            if cut:
                _emit_progress(ctx, body[:cut].decode("utf-8", "replace"), env.mask)
                offset += cut
            if st in ("done", "dead", "missing"):
                _mark(work / REMOTE, phase="done" if code == 0 else "ended")
            if st == "done":
                break
            if st in ("dead", "missing"):
                raise OpFailure("op_error", f"{host} 上的作业进程已经不在，也没有留下退出码（{job}）", return_to=owner)
            ctx.check_cancel()
            if time.time() - handle["launched_at"] > timeout:
                stop(handle)
                _mark(work / REMOTE, phase="ended")
                raise OpFailure("op_error", f"外部适配器超时（{timeout:g} s），已结束 {host} 上的作业", return_to=owner)
            time.sleep(poll_s)
    except Cancelled:
        stop(handle)
        _mark(work / REMOTE, phase="ended")
        ctx.platform_event("job.killed", {"host": host, "job": job, "reason": "cancelled"})
        raise
    except (OpFailure, JobUnconfirmed, Superseded):
        raise
    except Exception as e:               # 平台自己出了错，作业多半还在跑：不能记成失败
        raise JobUnconfirmed(f"跟踪 {host} 上的作业时出错（{type(e).__name__}: {str(e)[:160]}）", host, job) from e
    finally:
        # 无论成功、失败还是取消，都把日志与状态文件取回来（失联的取不到，不去试）；输出目录只在作业结束后取
        if not isinstance(sys.exc_info()[1], JobUnconfirmed):
            with suppress(JobError, subprocess.TimeoutExpired):
                _pull_logs(remote, job, work, env)
    try:
        remote.pull_dir(f"{job}/out", out_dir)
        remote.sh(f"touch {_q(job)}/collected", timeout=60)        # 输出已取回：清理作业目录时据此区分
    except (JobError, subprocess.TimeoutExpired) as e:
        raise OpFailure("op_error", f"作业已结束，但没能从 {host} 取回输出：{e}", return_to="platform")
    return int(code if code is not None else 1)
