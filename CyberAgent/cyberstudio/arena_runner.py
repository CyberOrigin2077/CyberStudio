"""Run one Arena policy in a fresh macOS Seatbelt process, with a fixed-size numeric reply."""
from __future__ import annotations

import ast
import ctypes
import importlib.util
import json
import math
import os
from pathlib import Path
import select
import signal
import struct
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

MAX_BYTES = 32 * 1024
_MAX_INPUT = 512 * 1024
_MAX_OUTPUT = 200 * 26 * 8
_MAX_RSS = 192 * 1024 * 1024
_TIMEOUT = 4.0
_SLOT = threading.BoundedSemaphore(1)
_SANDBOX = "/usr/bin/sandbox-exec"

# No imports from the project, site initialization, user profile, IPC, network, writes or fork.
# The NumPy loader uses the package directory directly, not the whole site-packages directory.
_PROFILE = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "EXE")))
(allow file-read* file-map-executable
    (literal (param "EXE"))
    (subpath (param "LIB"))
    (subpath (param "NUMPY"))
    (subpath "/usr/lib")
    (subpath "/System/Library"))
(allow file-read* (literal (param "BOOT")) (literal "/dev/null")
    (literal "/dev/urandom") (literal "/dev/random"))
(allow sysctl-read)
(allow process-info* (target self))
(allow file-read-metadata (path-ancestors (param "LIB"))
    (path-ancestors (param "NUMPY")) (path-ancestors (param "BOOT")))
"""

_ERRORS = {
    "source": ("请提供非空的 UTF-8 Python 程序。", "Provide a nonempty UTF-8 Python program."),
    "size": ("程序不能超过 32 KiB。", "The program must fit within 32 KiB."),
    "sandbox": ("无法启动隔离环境，请检查本机的 Python 和 NumPy。",
                "Isolation unavailable. Check local Python and NumPy."),
    "timeout": ("程序超时，请减少计算量。", "Execution timed out. Reduce the amount of computation."),
    "memory": ("内存不足，请缩小数组或减少计算量。", "Memory limit reached. Try smaller arrays."),
    "syntax": ("请检查 Python 语法。", "Check the Python syntax."),
    "permission": ("请只使用数学运算、列表和 NumPy，移除外部访问。",
                   "Use arithmetic, lists and supported NumPy operations only."),
    "entry": ("请定义 plan(obs) 函数。", "Define a plan(obs) function."),
    "shape": ("请返回 200 帧动作，每帧 26 个有限实数。", "Return 200 frames of 26 finite real numbers."),
    "failed": ("程序运行失败，请检查计算和数组下标。", "Check the calculations and array indices."),
    "busy": ("已有程序运行中，请稍后重试。", "Another program is running. Try again shortly."),
}


class RunnerError(ValueError):
    def __init__(self, kind: str, line: int = 0):
        self.kind = kind
        self.line = line
        self.zh, self.en = _ERRORS[kind]
        if line:
            self.zh = f"第 {line} 行，" + self.zh
            self.en = f"Line {line}. " + self.en
        super().__init__(self.en)


def code_bytes(source: str) -> int:
    """Raw UTF-8 byte count, including comments, constants, whitespace and line endings."""
    try:
        if type(source) is not str or not source.strip() or "\x00" in source:
            raise RunnerError("source")
        size = len(source.encode("utf-8"))
    except UnicodeError:
        raise RunnerError("source") from None
    if size > MAX_BYTES:
        raise RunnerError("size")
    return size


def _sandbox():
    if sys.platform != "darwin" or not os.access(_SANDBOX, os.X_OK):
        raise RunnerError("sandbox")
    exe = Path(sys.executable).resolve()
    boot = Path(__file__).resolve()
    lib = Path(sys.base_prefix).resolve() / "lib"
    numpy = importlib.util.find_spec("numpy")
    if not lib.is_dir() or not numpy or not numpy.origin:
        raise RunnerError("sandbox")
    package = Path(numpy.origin).resolve().parent
    if package.name != "numpy":
        raise RunnerError("sandbox")
    return [_SANDBOX, "-D", f"EXE={exe}", "-D", f"BOOT={boot}",
            "-D", f"LIB={lib}", "-D", f"NUMPY={package}", "-p", _PROFILE,
            str(exe), "-I", "-S", "-B", str(boot), str(package)]


def _exchange(process, payload, memory_info):
    """Drain bounded pipes while policing RSS. Darwin does not provide a hard RLIMIT_AS."""
    deadline = time.monotonic() + _TIMEOUT
    info = (ctypes.c_uint64 * 128)()
    incoming = process.stdout.fileno()
    outgoing = process.stdin.fileno()
    os.set_blocking(incoming, False)
    os.set_blocking(outgoing, False)
    result = bytearray()
    data = memoryview(payload)
    missed_samples = 0
    while True:
        if time.monotonic() > deadline:
            raise RunnerError("timeout")
        if process.poll() is None:
            # PROC_PIDTASKINFO begins with two uint64s, virtual and resident bytes.
            if memory_info(process.pid, 4, 0, info, ctypes.sizeof(info)) < 16:
                # exec and exit transitions can transiently make the task invisible.
                missed_samples += 1
                if missed_samples > 3 and process.poll() is None:
                    raise RunnerError("sandbox")
                time.sleep(.002)
                continue
            missed_samples = 0
            if info[1] > _MAX_RSS:
                raise RunnerError("memory")
        read, write, _ = select.select([incoming], [outgoing] if data else [], [], .005)
        if read:
            chunk = os.read(incoming, _MAX_OUTPUT + 1 - len(result))
            if not chunk:
                break
            result.extend(chunk)
            if len(result) > _MAX_OUTPUT:
                raise RunnerError("shape")
        if write:
            try:
                data = data[os.write(outgoing, data[:4096]):]
            except BrokenPipeError:
                data = b""
            if not data:
                process.stdin.close()
    status = process.wait(timeout=max(.01, deadline-time.monotonic()))
    if status:
        if status in (-signal.SIGXCPU, -signal.SIGKILL):
            raise RunnerError("timeout")
        raise RunnerError("sandbox")
    if len(result) != _MAX_OUTPUT:
        kind, _, line = result.partition(b" ")
        name = kind.decode("ascii", errors="ignore")
        if name in _ERRORS and line.isdigit() and len(line) < 7:
            raise RunnerError(name, int(line))
        raise RunnerError("failed")
    rows = [list(r) for r in struct.iter_unpack("<26d", result)]
    if not all(math.isfinite(x) for r in rows for x in r):
        raise RunnerError("shape")
    return rows


def run_policy(source: str, obs: dict) -> list[list[float]]:
    """Produce one open-loop trajectory. The caller checks physical limits and scores it."""
    code_bytes(source)
    if type(obs) is not dict:
        raise RunnerError("failed")
    try:
        payload = json.dumps([source, obs], ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError):
        raise RunnerError("failed") from None
    if len(payload) > _MAX_INPUT:
        raise RunnerError("failed")
    if not _SLOT.acquire(timeout=1):
        raise RunnerError("busy")
    try:
        command = _sandbox()
        mem = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo
        env = {k:"1" for k in ("VECLIB_MAXIMUM_THREADS","OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS")}
        env.update(LANG="en_US.UTF-8", HOME="/nonexistent", TMPDIR="/nonexistent")
        with subprocess.Popen(command, cwd="/", env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True, bufsize=0, close_fds=True) as process:
            try:
                return _exchange(process, payload, mem)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
    except subprocess.TimeoutExpired:
        raise RunnerError("timeout") from None
    except (OSError, AttributeError, subprocess.SubprocessError):
        raise RunnerError("sandbox") from None
    finally:
        _SLOT.release()


# Everything below runs only in the sandbox. The AST checks restrict the programming
# surface. The OS profile, not a Python namespace, enforces the resource boundary.
_NUMERIC = """
abs absolute all allclose any arange arccos arcsin arctan arctan2 argmax argmin argsort
array asarray atleast_1d atleast_2d average bool_ ceil clip column_stack concatenate
copy cos cosh cross cumprod cumsum deg2rad degrees diag diagonal diff divide dot e einsum
exp eye float32 float64 floor full full_like hstack hypot identity int32 int64 interp
isclose isfinite isinf isnan linspace log log10 matmul max maximum mean median min minimum
multiply nan_to_num newaxis ones ones_like outer pi power prod ptp r_ c_ rad2deg radians
ravel repeat reshape roll round sign sin sinh sort split sqrt square squeeze stack std
sum tan tanh tile transpose unique vstack where zeros zeros_like
""".split()
_LINALG = "norm solve det inv pinv lstsq svd".split()
_METHODS = set(_NUMERIC + _LINALG + """
linalg append extend insert count index reverse get items keys values pop copy
astype flatten T shape size ndim tolist item real imag conjugate bit_length
""".split()) | {k for k in dir(math) if not k.startswith("_")}
_BUILTINS = """
abs all any bool complex dict enumerate filter float int len list map max min ord pow
range reversed round set slice sorted sum tuple zip
""".split()


def _checked_code(source):
    tree = ast.parse(source, filename="policy.py")
    blocked = (ast.ClassDef, ast.With, ast.AsyncWith, ast.AsyncFor, ast.AsyncFunctionDef,
               ast.Await, ast.Global, ast.Nonlocal, ast.Try, ast.Raise, ast.Delete, ast.Match,
               ast.Yield, ast.YieldFrom, ast.JoinedStr)
    for node in ast.walk(tree):
        invalid = isinstance(node, blocked)
        if isinstance(node, ast.Attribute):
            invalid = node.attr not in _METHODS or not isinstance(node.ctx, ast.Load)
        elif isinstance(node, ast.Name):
            invalid = node.id.startswith("__") or node.id in {
                "open", "input", "getattr", "setattr", "delattr", "eval", "exec", "compile",
                "globals", "locals", "vars", "breakpoint", "help", "dir", "type", "memoryview"}
        elif isinstance(node, ast.FunctionDef):
            invalid = node.name.startswith("__") or bool(node.decorator_list)
        elif isinstance(node, ast.Import):
            invalid = any(a.name not in ("numpy","math") for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            invalid = node.level or node.module not in ("numpy","math","numpy.linalg") or any(
                a.name not in _METHODS for a in node.names)
        if invalid:
            raise RunnerError("permission", node.lineno)
    return compile(tree, "policy.py", "exec", dont_inherit=True)


def _evaluate(np, source, obs):
    import builtins

    safe_np = SimpleNamespace(**{k:getattr(np,k) for k in _NUMERIC})
    safe_np.linalg = SimpleNamespace(**{k:getattr(np.linalg,k) for k in _LINALG})
    modules = {"numpy":safe_np, "math":math, "numpy.linalg":safe_np.linalg}
    def only_math(name, *args):
        return modules[name]
    allowed = {k:getattr(builtins,k) for k in _BUILTINS}
    allowed["__import__"] = only_math
    scope = {"__builtins__":allowed, "np":safe_np, "math":math}
    exec(_checked_code(source), scope)
    if not callable(scope.get("plan")):
        raise RunnerError("entry")
    targets = np.asarray(scope["plan"](obs))
    if targets.shape != (200,26) or targets.dtype.kind not in "ifu" or not np.isfinite(targets).all():
        raise RunnerError("shape")
    result = targets.astype("<f8").tobytes()
    if len(result) != _MAX_OUTPUT:
        raise RunnerError("shape")
    return result


def _worker():
    import resource
    check = ctypes.CDLL("/usr/lib/libsandbox.1.dylib").sandbox_check
    for capability in (b"file-write-data", b"network-outbound", b"process-fork"):
        if check(os.getpid(), capability, 0) != 1:
            raise SystemExit(1)
    for key, value in ((resource.RLIMIT_CPU, 2), (resource.RLIMIT_NOFILE,32),
                       (resource.RLIMIT_CORE,0), (resource.RLIMIT_FSIZE,0)):
        resource.setrlimit(key,(value,value))
    spec = importlib.util.spec_from_file_location("numpy", Path(sys.argv[1]) / "__init__.py")
    sys.modules["numpy"] = np = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(np)
    source, obs = json.loads(sys.stdin.buffer.read(_MAX_INPUT+1))
    try:
        output = _evaluate(np, source, obs)
    except RunnerError as exc:
        return f"{exc.kind} {exc.line}".encode()
    except SyntaxError as exc:
        return f"syntax {exc.lineno or 0}".encode()
    except MemoryError:
        return b"memory 0"
    except Exception as exc:
        line = 0
        tb = exc.__traceback__
        while tb:
            if tb.tb_frame.f_code.co_filename == "policy.py":
                line = tb.tb_lineno
            tb = tb.tb_next
        return f"failed {line}".encode()
    return output


if __name__ == "__main__":
    sys.stdout.buffer.write(_worker())
