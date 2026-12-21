"""假远程主机上的 ssh 与 setsid。tests/fake_remote.py 把它们装进 bin/、排在 PATH 最前，平台当真的用。

每次调用是一个独立的进程，与测试进程只靠根目录下的文件来往：
  login.json     主机的登录环境
  faults/*.json  故障标记：有就生效，删掉就恢复
  ssh.jsonl      每次 ssh 一行
  setsid.jsonl   每次 setsid 一行（主机上起了一个作业）
  refused        拒绝执行的原因，夹具退出时据此让测试失败
以 python -I -S 启动：快，也不受平台进程的环境变量影响；所以只用标准库。
"""
from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

WITH_ARG = "BbcDEeFIiJLlmOoPpQRSWw"     # 真 ssh 里后面跟一个参数的选项
REFUSED = 97                            # 不用 255：平台会当成断线去重试


def _log(path: Path, row: dict) -> None:
    """追加一行；一次写完，几个进程同时写也不会混在一起。"""
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    os.write(fd, (json.dumps(row) + "\n").encode())
    os.close(fd)


def _hit(root: Path, kind: str, text: str) -> bool:
    """这次调用有没有命中这种故障。限次数的先到先得：在文件锁里计数，几个 ssh 同时来也不会多算。"""
    for path in sorted(root.glob(f"faults/{kind}-*.json")):
        try:
            f = open(path, "r+")
        except FileNotFoundError:       # 刚被测试清掉
            continue
        with f:
            fcntl.flock(f, fcntl.LOCK_EX)
            d = json.load(f)
            matched = not d["match"] or any(m in text for m in d["match"])
            if matched and (d["times"] is None or d["hits"] < d["times"]):
                d["hits"] += 1
                f.seek(0)
                json.dump(d, f)
                f.truncate()
                return True
    return False


def _refusal(root: Path, host: str, caller: int, faults: list[str]) -> str:
    """这次调用不能照办的原因；可以照办就是空的。"""
    if not host.endswith(".invalid"):
        return f"{host!r} 不是虚构的主机名，假 ssh 没装好时会真的连出去"
    if "kill" in faults:                # 杀错了会把跑测试的 pytest 带走
        cmd = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(caller)], capture_output=True, text=True).stdout.strip()
        if caller == int((root / "pytest.pid").read_text()) or "cyberstudio.cli" not in cmd:
            return f"要杀的进程 {caller} 不是平台的 worker（{cmd}），启动作业的要是 detach=True 起的 worker"
    return ""


def _run(root: Path, command: list[str], script: bytes | None, quiet: bool) -> int:
    """像 sshd 那样执行：参数用空格拼起来交给 shell，只给登录环境，从主目录开始，不在调用者的会话里。"""
    out = subprocess.DEVNULL if quiet else None
    p = subprocess.Popen(["/bin/sh", "-c", " ".join(command)], cwd=root / "home",
                         env=json.loads((root / "login.json").read_text()), start_new_session=True,
                         stdin=None if script is None else subprocess.PIPE, stdout=out, stderr=out)
    p.communicate(script)
    return p.returncode if p.returncode >= 0 else 255


def ssh(root: Path, argv: list[str]) -> int:
    t0, caller = time.time(), os.getppid()
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if len(argv[i]) == 2 and argv[i][1] in WITH_ARG else 1
    host, command = "".join(argv[i:i + 1]), argv[i + 1:]
    # 脚本从标准输入来；别的命令（rsync）的标准输入是它自己的数据流，不能读
    script = sys.stdin.buffer.read() if command[-2:] == ["bash", "-s"] else None
    text = " ".join(command) if script is None else script.decode("utf-8", "replace")

    faults = ["fail"] if _hit(root, "fail", text) else [k for k in ("drop", "kill") if _hit(root, k, text)]
    if refused := _refusal(root, host, caller, faults):
        with open(root / "refused", "a") as f:
            f.write(refused + "\n")
        rc, said = REFUSED, f"假 ssh 拒绝执行：{refused}"
    elif "fail" in faults:
        rc, said = 255, f"假 ssh：连不上 {host}（注入的故障）"
    else:
        rc, said = _run(root, command, script, quiet="drop" in faults and script is not None), ""
        if "drop" in faults:
            rc, said = 255, f"假 ssh：与 {host} 的连接断了，没收到回执（注入的故障）"
    _log(root / "ssh.jsonl", {"at": t0, "seconds": round(time.time() - t0, 3), "caller": caller, "argv": argv,
                              "script": None if script is None else text, "exit": rc, "faults": faults})
    if said:
        print(said, file=sys.stderr)
    if "kill" in faults and not refused:
        os.kill(caller, signal.SIGKILL)
    return rc


def setsid(root: Path, argv: list[str]) -> int:
    """macOS 没有这个命令。只支持平台用到的 setsid -f：派生，在新会话里执行命令，自己立刻返回。"""
    if argv[:1] != ["-f"] or len(argv) < 2:
        print(f"setsid 垫片只支持 setsid -f 命令…，收到 {argv}", file=sys.stderr)
        return 2
    pid = os.fork()
    if pid:
        _log(root / "setsid.jsonl", {"at": time.time(), "pid": pid, "cwd": os.getcwd(), "argv": argv[1:]})
        return 0
    os.setsid()
    for s in signal.valid_signals() - {signal.SIGKILL, signal.SIGSTOP}:
        signal.signal(s, signal.SIG_DFL)        # sshd 起的进程都是默认处置；测试在后台跑时，继承来的会是忽略中断信号
    os.execvp(argv[1], argv[1:])


if __name__ == "__main__":
    sys.exit({"ssh": ssh, "setsid": setsid}[sys.argv[1]](Path(sys.argv[2]), sys.argv[3:]))
