"""
One dedicated session of Codex, over `codex app-server` on stdio.

The program is started from a fixed list of arguments, with no shell, in an empty folder made for it. The MCP
servers of the person's own configuration, the shell, plugins, apps, memories, skills search and web search are
switched off for this one process; the configuration itself is read and never written. A thread is started
read-only, with no network, and is not kept. Every turn carries the schema of a decision.

What the session is allowed to send back is one final message that is one decision. A request for a tool, an
item that is not a message, a message of another turn, text that is not the object: none of these is acted on,
and the first two end the turn.

Nothing here knows about tasks or budgets: see `controller.py`.
"""

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ID, NAME = "codex", "Codex"
# The versions of the command line this adapter was run against. Another one is not started automatically.
TESTED = ("0.146.0",)
# What a session may not have. Each is a feature of the command line that gives the model something to act with.
OFF = ("shell_tool", "unified_exec", "apps", "plugins", "remote_plugin", "plugin_sharing", "memories", "multi_agent", "browser_use", "browser_use_external",
       "browser_use_full_cdp_access", "computer_use", "image_generation", "hooks", "goals", "in_app_browser", "skill_search", "skill_mcp_dependency_install",
       "tool_suggest", "tool_call_mcp_elicitation", "workspace_dependencies", "personality", "shell_snapshot", "auth_elicitation", "guardian_approval",
       "code_mode_host", "mentions_v2", "in_app_updates", "fast_mode")
# The one instruction of a session. It is part of the program: a page, a task or a request cannot change it.
INSTRUCTIONS = (
    "You choose the next batch of candidates for one Pinch simulation. Decide from the measurements in the message and from nothing else. "
    "The grasp and the carry stay as they are: only the translation of the wrist around the release may change. "
    "Choose only an allowed parent, direction, step_scale and number of candidates. With nothing known about the direction, use axis or local. "
    "A task runs at most 4 rounds of at most 40 candidates each, and candidates not asked for in a round are not carried over to a later one. "
    "axis tries shifts along each wrist axis, both ways, out to the step; local tries points inside a disc of that radius around the parent. "
    "A small step reaches 0.08 and a medium step 0.20 of the range of a joint target. "
    "If what is asked needs a change outside this scope, ask the user. If the goal is met or the budget is too small, finish. "
    "Do not change the conditions of the measurement and do not use any tool. Answer with one object that fits the given schema, and nothing else.")
DECISION = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "action": {"type": "string", "enum": ["run_round", "finish", "ask_user"]},
        "parent": {"type": "string", "enum": ["baseline", "best"]},
        "phase": {"type": "string", "enum": ["release"]},
        "group": {"type": "string", "enum": ["wrist_xy"]},
        "direction": {"type": "string", "enum": ["axis", "local"]},
        "step_scale": {"type": "string", "enum": ["small", "medium"]},
        "candidates": {"type": "integer"},
        "reason": {"type": "string", "enum": ["placement_offset", "target_reached", "plateau", "scope_limit", "budget_limit"]},
    },
    "required": ["action", "parent", "phase", "group", "direction", "step_scale", "candidates", "reason"],
}
_ENV = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "CODEX_HOME", "SSL_CERT_FILE", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")
_BARE = re.compile(r"[A-Za-z0-9_-]+")
# What a turn may hold besides the message that is the decision.
_QUIET = ("userMessage", "agentMessage", "reasoning")


class AdapterError(Exception):
    """A session that could not be started, or a turn that gave no decision. `code` says which, in one word.
    `asked` says whether the model was asked: None when that cannot be known."""

    def __init__(self, code: str, say: str, asked: Optional[bool] = False) -> None:
        super().__init__(say)
        self.code, self.say, self.asked = code, say, asked


# -- what is on this machine -----------------------------------------------------------------------------------------
def binary() -> Optional[str]:
    """The program a session is started from: the one `codex` names for this user, as a full path."""
    found = shutil.which("codex")
    return str(Path(found).resolve()) if found else None


def version(path: str) -> Optional[str]:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    got = re.search(r"\b(\d+\.\d+\.\d+)\b", out.stdout or "")
    return got.group(1) if got else None


def home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def servers() -> List[str]:
    """The MCP servers the person's configuration names. Read only. Raises AdapterError when the file cannot be
    read as it is, or names a server that cannot be switched off from the command line: then nothing is proven."""
    target = home() / "config.toml"
    if not target.is_file():
        return []
    try:
        import tomllib
    except ImportError:
        raise AdapterError("config_unread", "This Python cannot read the Codex configuration (Python 3.11 or newer can), so what a session would load is not known.") from None
    try:
        with open(target, "rb") as fh:
            names = sorted((tomllib.load(fh).get("mcp_servers") or {}).keys())
    except (OSError, ValueError) as exc:
        raise AdapterError("config_unread", f"The Codex configuration could not be read ({type(exc).__name__}), so what a session would load is not known.") from None
    odd = [n for n in names if not _BARE.fullmatch(n)]
    if odd:
        raise AdapterError("not_isolated", f"The Codex configuration names an MCP server that cannot be switched off for one session ({len(odd)} of {len(names)}).")
    return names


def argv(path: str, names: List[str]) -> List[str]:
    """The fixed list a session is started from. Nothing a page or a task sends is part of it."""
    out = [path, "app-server", "--listen", "stdio://"]
    for feature in OFF:
        out += ["--disable", feature]
    for name in names:
        out += ["-c", f"mcp_servers.{name}.enabled=false"]
    return out + ["-c", "project_doc_max_bytes=0", "-c", 'web_search="disabled"', "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="untrusted"', "-c", "notify=[]"]


# -- the pipe to the program -----------------------------------------------------------------------------------------
class Pipe:
    """The started program: one JSON object on a line, each way."""

    def __init__(self, args: List[str], cwd: str) -> None:
        env = {k: os.environ[k] for k in _ENV if k in os.environ}
        self.proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                     start_new_session=True)
        self.lines: "queue.Queue[Optional[str]]" = queue.Queue()
        threading.Thread(target=self._read, name="cyberstudio-codex-pipe", daemon=True).start()

    def _read(self) -> None:
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def send(self, message: Dict[str, Any]) -> None:
        try:
            self.proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise AdapterError("session_lost", "The Codex session ended.", None) from None

    def recv(self, timeout: float) -> Optional[Dict[str, Any]]:
        """The next message, None when none came in time. Raises AdapterError when the program ended."""
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            return None
        if line is None:
            self.lines.put(None)
            raise AdapterError("session_lost", "The Codex session ended.", None)
        try:
            got = json.loads(line)
        except ValueError:
            return {}
        return got if isinstance(got, dict) else {}

    def close(self) -> None:
        """End the program of this session, and only that one."""
        for step in (lambda: self.proc.stdin.close(), lambda: self.proc.wait(3), self.proc.terminate, lambda: self.proc.wait(3), self.proc.kill):
            try:
                step()
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
            if self.proc.poll() is not None:
                break
        for end in (self.proc.stdin, self.proc.stdout):
            try:
                end.close()
            except (OSError, ValueError):
                pass


# -- one session -----------------------------------------------------------------------------------------------------
class Session:
    """One thread of Codex that belongs to one task. `open` starts it and checks what it has; `decide` asks for
    one decision; `close` ends it. A test hands in its own `pipe`."""

    def __init__(self, pipe: Any = None, path: Optional[str] = None) -> None:
        self.pipe, self.path = pipe, path
        self.work: Optional[str] = None
        self.thread: Optional[str] = None
        self.turn: Optional[str] = None
        self.info: Dict[str, Any] = {}
        self.refused: List[str] = []
        self._id = 0
        self._lock = threading.Lock()

    # .. messages ..
    def _take(self, timeout: float) -> Optional[Dict[str, Any]]:
        m = self.pipe.recv(timeout)
        if m and "id" in m and "method" in m:
            # The program asks this side for something: an approval, a tool, a file. None is given.
            self.refused.append(str(m["method"]))
            self.pipe.send({"id": m["id"], "error": {"code": -32601, "message": "Not available in this session."}})
        return m

    def _call(self, method: str, params: Dict[str, Any], timeout: float = 30.0, keep: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        self._id += 1
        me, end = self._id, time.monotonic() + timeout
        self.pipe.send({"id": me, "method": method, "params": params})
        while time.monotonic() < end:
            m = self._take(0.2)
            if not m:
                continue
            if m.get("id") == me and "method" not in m:
                if "error" in m:
                    err = m["error"] if isinstance(m["error"], dict) else {}
                    raise AdapterError("refused", f"Codex refused {method}: {str(err.get('message') or 'no reason given')[:200]}")
                return m.get("result") if isinstance(m.get("result"), dict) else {}
            if keep is not None and "method" in m:
                keep.append(m)
        raise AdapterError("timeout", f"Codex did not answer {method} in {timeout:.0f} s.", None)

    # Session settings are fixed by the local integration, never supplied by the browser.
    approval = "untrusted"
    instructions = INSTRUCTIONS
    schema = DECISION

    def command(self, path):
        return argv(path, servers())

    def check_sources(self, sources):
        return not sources

    # .. start ..
    def open(self) -> Dict[str, Any]:
        """Start the session and check, on what the program itself reports, that it is the one asked for: logged
        in, no MCP tool, no instruction file, read-only, no network, in its own empty folder, not kept."""
        if self.pipe is None:
            path = self.path or binary()
            if not path:
                raise AdapterError("not_installed", "Codex is not installed on this machine.")
            self.work = tempfile.mkdtemp(prefix="cyberstudio-codex-")
            try:
                self.pipe = Pipe(self.command(path), self.work)
            except OSError as exc:
                raise AdapterError("not_started", f"Codex could not be started ({type(exc).__name__}).") from None
        work = self.work or tempfile.gettempdir()
        init = self._call("initialize", {"clientInfo": {"name": "cyberstudio", "title": "CyberStudio", "version": "1"}})
        self.pipe.send({"method": "initialized"})
        acc = self._call("account/read", {"refreshToken": False})
        account = acc.get("account") if isinstance(acc.get("account"), dict) else None
        if not account:
            raise AdapterError("not_logged_in", "Codex is not logged in on this machine. Log in with `codex login`, then ask again.")
        status = self._call("mcpServerStatus/list", {}, 40.0)
        tools = sum(len(s.get("tools") or {}) for s in status.get("data") or [] if isinstance(s, dict))
        if tools:
            raise AdapterError("not_isolated", f"The session would hold {tools} tools of MCP servers, so it is not started.")
        th = self._call("thread/start", {"cwd": work, "sandbox": "read-only", "approvalPolicy": self.approval, "ephemeral": True,
                                         "baseInstructions": self.instructions, "developerInstructions": ""}, 40.0)
        thread = th.get("thread") if isinstance(th.get("thread"), dict) else {}
        box = th.get("sandbox") if isinstance(th.get("sandbox"), dict) else {}
        sources = th.get("instructionSources") or []
        held = {"read_only": box.get("type") == "readOnly", "no_network": box.get("networkAccess") is False, "no_instruction_files": not sources,
                "own_folder": bool(self.work) and os.path.realpath(str(th.get("cwd") or "")) == os.path.realpath(work) or not self.work,
                "asks_before_acting": th.get("approvalPolicy") == self.approval, "not_kept": thread.get("ephemeral") is True, "no_mcp_tools": tools == 0}
        if sources and self.check_sources(sources):
            held.pop("no_instruction_files")
            held["user_preferences_only"] = True
        failed = [k for k, ok in held.items() if not ok]
        if failed or not thread.get("id"):
            raise AdapterError("not_isolated", "The session Codex started is not the one asked for (" + ", ".join(failed or ["no thread"]) + "), so it is not used.")
        self.thread = str(thread["id"])
        email = str(account.get("email") or "")
        self.info = {"account": {"type": account.get("type"), "plan": account.get("planType"),
                                 "id": hashlib.sha256((str(account.get("type")) + "|" + email).encode("utf-8")).hexdigest()[:16]},
                     "model": th.get("model"), "provider": th.get("modelProvider"), "agent": str(init.get("userAgent") or "")[:80], "isolation": held}
        return self.info

    # .. one decision ..
    def decide(self, text: str, stop: Callable[[], bool] = lambda: False, timeout: float = 120.0) -> Tuple[Any, Dict[str, Any]]:
        """Ask for one decision and return what the final message of this turn holds, parsed, with what the turn
        cost. Raises AdapterError when the turn gave none: `stopped`, `timeout`, `tool_request`, `turn_failed`,
        `malformed`, `session_lost`."""
        if not self.thread:
            raise AdapterError("not_started", "The session was not started.")
        t0, notes = time.monotonic(), []   # type: Tuple[float, List[Dict[str, Any]]]
        before = len(self.refused)
        started = self._call("turn/start", {"threadId": self.thread, "input": [{"type": "text", "text": text}], "outputSchema": self.schema, "effort": "low"}, 30.0, keep=notes)
        turn = str((started.get("turn") or {}).get("id") or "")
        if not turn:
            raise AdapterError("turn_failed", "Codex started no turn.", None)
        self.turn = turn
        items, usage, end, why = [], None, None, None   # type: Tuple[List[Dict[str, Any]], Any, Any, Optional[str]]

        def read(m: Dict[str, Any]) -> None:
            nonlocal usage, end
            p = m.get("params") if isinstance(m.get("params"), dict) else {}
            if p.get("threadId") != self.thread:
                return   # of another thread
            if m.get("method") == "item/completed" and p.get("turnId") == turn and isinstance(p.get("item"), dict):
                items.append(p["item"])
            elif m.get("method") == "thread/tokenUsage/updated" and p.get("turnId", turn) == turn:
                usage = (p.get("tokenUsage") or {}).get("last")
            elif m.get("method") == "turn/completed" and (p.get("turn") or {}).get("id") == turn:
                end = p["turn"]

        for m in notes:
            read(m)
        while end is None:
            if why is None:
                if stop():
                    why = "stopped"
                elif time.monotonic() - t0 > timeout:
                    why = "timeout"
                elif len(self.refused) > before or any(i.get("type") not in _QUIET for i in items):
                    why = "tool_request"
                if why:
                    # The turn is ended here. What it still sends is read and thrown away.
                    try:
                        self._call("turn/interrupt", {"threadId": self.thread, "turnId": turn}, 10.0, keep=notes)
                    except AdapterError:
                        break
                    for m in notes:
                        read(m)
                    t_end = time.monotonic() + 10.0
                    while end is None and time.monotonic() < t_end:
                        m = self._take(0.2)
                        if m and "method" in m and "id" not in m:
                            read(m)
                    break
            m = self._take(0.2)
            if m and "method" in m and "id" not in m:
                read(m)
        self.turn = None
        cost = {"seconds": round(time.monotonic() - t0, 2), "usage": usage if isinstance(usage, dict) else None, "turn": turn}
        if why == "stopped":
            raise AdapterError("stopped", "The turn was stopped before Codex decided.", None)
        if why == "timeout":
            raise AdapterError("timeout", f"Codex did not decide in {timeout:.0f} s.", None)
        if why == "tool_request" or len(self.refused) > before or any(i.get("type") not in _QUIET for i in items):
            raise AdapterError("tool_request", "Codex asked for a tool or a file. A session has none, so the turn was ended and nothing it said is used.", True)
        if end is None or end.get("status") != "completed":
            err = (end or {}).get("error") if isinstance((end or {}).get("error"), dict) else {}
            raise AdapterError("turn_failed", "Codex ended the turn without a decision" + (f": {str(err.get('message'))[:200]}" if err.get("message") else "."), None)
        finals = [i for i in items if i.get("type") == "agentMessage" and i.get("phase") in (None, "final_answer")]
        if len(finals) != 1:
            raise AdapterError("malformed", f"The turn ended with {len(finals)} final messages where one is a decision.", True)
        try:
            return json.loads(str(finals[0].get("text") or "")), cost
        except ValueError:
            raise AdapterError("malformed", "The final message is not one object.", True) from None

    def close(self) -> None:
        with self._lock:
            pipe, work, self.pipe, self.work, self.thread = self.pipe, self.work, None, None, None
        if pipe is not None:
            pipe.close()
        if work:
            shutil.rmtree(work, ignore_errors=True)


def probe() -> Dict[str, Any]:
    """Whether a session can be started here, said without asking the model anything: the program, its version,
    the login, and what a started session holds. Never raises."""
    out: Dict[str, Any] = {"id": ID, "alias": NAME, "available": False, "reason_code": None, "reason": None, "version": None, "tested_versions": list(TESTED),
                           "account": None, "model": None, "isolation": None}
    path = binary()
    if not path:
        return {**out, "reason_code": "not_installed", "reason": "Codex is not installed on this machine."}
    out["version"] = version(path)
    if out["version"] not in TESTED:
        return {**out, "reason_code": "version", "reason": f"This adapter was run against Codex {', '.join(TESTED)}. This machine has {out['version'] or 'a version that could not be read'}."}
    session = Session(path=path)
    try:
        info = session.open()
    except AdapterError as exc:
        return {**out, "reason_code": exc.code, "reason": exc.say}
    except Exception as exc:   # whatever the program does, a probe says so and starts nothing
        return {**out, "reason_code": "probe_failed", "reason": f"Codex could not be checked ({type(exc).__name__})."}
    finally:
        session.close()
    return {**out, "available": True, "account": info["account"], "model": info["model"], "isolation": info["isolation"]}
