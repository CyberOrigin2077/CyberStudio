"""cyberstudio connect: add this copy's MCP server to the AI apps on this machine, and say exactly what was written.

Three apps keep a list of local MCP servers that a program may edit:
  claude        the Claude desktop app      claude_desktop_config.json
  chatgpt       the ChatGPT desktop app     ~/.codex/config.toml, which Codex reads too
  claude-code   Claude Code                 through its own `claude mcp` command
ChatGPT on the web cannot start a local program. `chatgpt-web` prints how to reach the /mcp address instead.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .paths import HOME, PACKAGE_ROOT

SERVER_NAME = "cyberstudio"
CLIENTS = ("claude", "chatgpt", "claude-code", "chatgpt-web")
ALIASES = {"claude-desktop": "claude", "codex": "chatgpt"}
LABELS = {
    "claude": "Claude desktop app",
    "chatgpt": "ChatGPT desktop app and Codex",
    "claude-code": "Claude Code",
    "chatgpt-web": "ChatGPT on the web",
}


def _installed_script() -> Optional[Path]:
    """The `cyberstudio` command an install put next to this Python, if there is one."""
    names = ("cyberstudio.exe", "cyberstudio") if sys.platform == "win32" else ("cyberstudio",)
    folders = [Path(sys.executable).parent] if sys.executable else []
    for scheme in (None, f"{os.name}_user"):   # where pip puts commands for this Python, and for `pip install --user`
        try:
            folders.append(Path(sysconfig.get_path("scripts", scheme) if scheme else sysconfig.get_path("scripts")))
        except KeyError:
            pass
    for folder in folders:
        for name in names:
            if (folder / name).is_file():
                return folder / name
    return None


def launch_command() -> List[str]:
    """How to start this copy's command line from anywhere. The paths are absolute because a desktop app does not
    start with the shell's PATH, and because the server it starts has to be this copy, not another one found first.
    An install is started through its own command, not `python -m cyberstudio`: -m looks in the folder the app
    happens to start it in before anywhere else, and would load a folder there named cyberstudio instead."""
    python = sys.executable or shutil.which("python3") or "python3"
    launcher = PACKAGE_ROOT.parent / "run.py"
    if launcher.exists():
        return [python, str(launcher)]
    script = _installed_script()
    return [str(script)] if script else [python, "-m", "cyberstudio"]


def launch_entry() -> Dict[str, Any]:
    """The MCP server entry for this copy. It carries the home folder when one was chosen, so the app's server and
    the workspace page work on the same bodies."""
    command = launch_command()
    entry: Dict[str, Any] = {"command": command[0], "args": command[1:] + ["mcp"]}
    if os.environ.get("CYBERSTUDIO_HOME"):
        entry["env"] = {"CYBERSTUDIO_HOME": str(HOME)}
    elif os.environ.get("CYBERSTUDIO_PLUGIN"):
        entry["env"] = {"CYBERSTUDIO_PLUGIN": "1"}
    return entry


def mcp_config() -> Dict[str, Any]:
    """The block any MCP client takes, for however this copy was installed."""
    return {"mcpServers": {SERVER_NAME: launch_entry()}}


def cli_name() -> str:
    """What to type to reach this copy: `cyberstudio` when that name on the PATH is this copy, else the full command."""
    command = launch_command()
    found = shutil.which("cyberstudio")
    if len(command) == 1 and found and Path(found).resolve() == Path(command[0]).resolve():
        return "cyberstudio"
    return shlex.join(command)


def entry_text(entry: Dict[str, Any]) -> str:
    env = " ".join(f"{k}={shlex.quote(v)}" for k, v in (entry.get("env") or {}).items())
    return (env + " " if env else "") + shlex.join([entry["command"], *entry["args"]])


def claude_desktop_config_path() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Claude" / "claude_desktop_config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Claude" / "claude_desktop_config.json"


def codex_config_path() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser() / "config.toml"


def claude_code_config_path() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home()).expanduser() / ".claude.json"


def _result(client: str, ok: bool, changed: bool, lines: List[str], path: Optional[Path] = None, backup: Optional[Path] = None) -> Dict[str, Any]:
    return {"client": client, "label": LABELS[client], "ok": ok, "changed": changed,
            "path": str(path) if path else None, "backup": str(backup) if backup else None, "lines": lines}


def _write_with_backup(path: Path, text: str) -> Optional[Path]:
    """Replace `path` in one step and keep the file as it was next to it."""
    backup = None
    tmp = path.with_name(path.name + ".cyberstudio-tmp")
    tmp.write_text(text, encoding="utf-8")
    if path.exists():
        backup = path.with_name(path.name + ".before-cyberstudio")
        shutil.copy2(path, backup)
        shutil.copymode(path, tmp)
    os.replace(tmp, path)
    return backup


def _apply(client: str, path: Path, text: str, entry: Dict[str, Any], remove: bool, dry_run: bool, then: str) -> Dict[str, Any]:
    where = f"{'removed from' if remove else 'added to'} {path}"
    starts = [] if remove else [f"It starts: {entry_text(entry)}"]
    if dry_run:
        return _result(client, True, False, [f"Dry run: the cyberstudio server would be {where}. Nothing was written."] + starts, path)
    backup = _write_with_backup(path, text)
    lines = [f"The cyberstudio server was {where}."] + starts
    if backup:
        lines.append(f"The file as it was before: {backup}")
    return _result(client, True, True, lines + [then], path, backup)


def _read_json_object(path: Path) -> Dict[str, Any]:
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON ({exc}). It was left untouched.") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{path} does not hold a JSON object. It was left untouched.")
    return doc


def _connect_claude(remove: bool, dry_run: bool) -> Dict[str, Any]:
    path = claude_desktop_config_path()
    if not path.parent.is_dir():
        return _result("claude", False, False, [
            f"The Claude desktop app was not found: there is no folder {path.parent}.",
            "Install it and open it once, then run this again.",
        ], path)
    doc = _read_json_object(path)
    servers = doc.get("mcpServers") if isinstance(doc.get("mcpServers"), dict) else {}
    entry = launch_entry()
    if remove:
        if SERVER_NAME not in servers:
            return _result("claude", True, False, [f"Nothing to remove: {path} has no cyberstudio server."], path)
        del servers[SERVER_NAME]
    elif servers.get(SERVER_NAME) == entry:
        return _result("claude", True, False, [f"Already connected: {path} starts this copy. Nothing was changed."], path)
    else:
        servers[SERVER_NAME] = entry
    doc["mcpServers"] = servers
    return _apply("claude", path, json.dumps(doc, indent=2, ensure_ascii=False) + "\n", entry, remove, dry_run,
                  "Quit the Claude desktop app and open it again to load the change.")


# A table header for this server or one of its sub-tables, however the name is quoted.
_OUR_TABLE = re.compile(r"""^\s*\[\s*mcp_servers\s*\.\s*(?:"cyberstudio"|'cyberstudio'|cyberstudio)\s*(?:\.[^\]]*)?\]\s*(?:#.*)?$""")
_ANY_TABLE = re.compile(r"^\s*\[\[?[^\[\]=]+\]\]?\s*(?:#.*)?$")


def _without_codex_block(text: str) -> Tuple[str, bool]:
    """`text` without the tables of this server, and whether there were any."""
    kept, skipping, found = [], False, False
    for line in text.splitlines(keepends=True):
        if _OUR_TABLE.match(line):
            skipping = found = True
            continue
        if skipping and _ANY_TABLE.match(line):
            skipping = False
        if not skipping:
            kept.append(line)
    return "".join(kept), found


def _codex_block(entry: Dict[str, Any]) -> str:
    quote = lambda value: json.dumps(value, ensure_ascii=False)   # a JSON string is a valid TOML basic string
    lines = [f"[mcp_servers.{SERVER_NAME}]", f"command = {quote(entry['command'])}",
             "args = [" + ", ".join(quote(a) for a in entry["args"]) + "]"]
    if entry.get("env"):
        lines += ["", f"[mcp_servers.{SERVER_NAME}.env]"] + [f"{k} = {quote(v)}" for k, v in entry["env"].items()]
    return "\n".join(lines) + "\n"


def _codex_entry(text: str) -> Optional[Dict[str, Any]]:
    """The server entry `text` defines, read with a real TOML parser. Raises ValueError when the text is not TOML.
    Python 3.9 and 3.10 have no parser in the standard library; there the answer is None and nothing is checked."""
    try:
        import tomllib
    except ImportError:
        return None
    try:
        got = (tomllib.loads(text).get("mcp_servers") or {}).get(SERVER_NAME)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(str(exc)) from exc
    return got if isinstance(got, dict) else {}


def _connect_chatgpt(remove: bool, dry_run: bool) -> Dict[str, Any]:
    path = codex_config_path()
    if not path.parent.is_dir():
        return _result("chatgpt", False, False, [
            f"The ChatGPT desktop app and Codex were not found: there is no folder {path.parent}.",
            "Install the ChatGPT desktop app or Codex and open it once, then run this again.",
        ], path)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    rest, had = _without_codex_block(old)
    entry = launch_entry()
    if remove:
        if not had:
            return _result("chatgpt", True, False, [f"Nothing to remove: {path} has no cyberstudio server."], path)
        new = rest.rstrip("\n") + "\n" if rest.strip() else ""
    else:
        new = (rest.rstrip("\n") + "\n\n" if rest.strip() else "") + _codex_block(entry)
        if new == old:
            return _result("chatgpt", True, False, [f"Already connected: {path} starts this copy. Nothing was changed."], path)
    try:
        written = _codex_entry(new)
    except ValueError as exc:
        raise ValueError(f"{path} would not be valid TOML after the edit ({exc}). It was left untouched. "
                         f"Add the server in the app instead: Settings, MCP servers, Add server, STDIO, with the command {entry_text(entry)}") from exc
    if written is not None and written != ({} if remove else entry):
        raise ValueError(f"{path} defines the cyberstudio server in a form this command cannot edit. It was left untouched. "
                         "Change it in the app: Settings, MCP servers.")
    return _apply("chatgpt", path, new, entry, remove, dry_run,
                  "Quit the ChatGPT desktop app and open it again to load the change. A new Codex session picks it up by itself.")


def _connect_claude_code(remove: bool, dry_run: bool) -> Dict[str, Any]:
    exe = shutil.which("claude")
    entry = launch_entry()
    payload = json.dumps({"type": "stdio", **entry}, ensure_ascii=False)
    by_hand = f"claude mcp add-json --scope user {SERVER_NAME} {shlex.quote(payload)}"
    if not exe:
        return _result("claude-code", False, False, ["The `claude` command was not found on the PATH.", f"With Claude Code installed, run: {by_hand}"])
    if dry_run:
        action = f"claude mcp remove --scope user {SERVER_NAME}" if remove else by_hand
        return _result("claude-code", True, False, [f"Dry run: this would run `{action}`. Nothing was written."])
    # Claude Code keeps its own settings file, so the change goes through its own command. An entry that is already
    # there has to go first: `add-json` refuses to overwrite one.
    removed = subprocess.run([exe, "mcp", "remove", "--scope", "user", SERVER_NAME], capture_output=True, text=True, timeout=120)
    if remove:
        if removed.returncode != 0:
            return _result("claude-code", True, False, ["Nothing to remove: Claude Code has no user-level cyberstudio server."])
        return _result("claude-code", True, True, ["The cyberstudio server was removed from Claude Code (user level)."], claude_code_config_path())
    added = subprocess.run([exe, "mcp", "add-json", "--scope", "user", SERVER_NAME, payload], capture_output=True, text=True, timeout=120)
    if added.returncode != 0:
        detail = (added.stderr or added.stdout).strip().splitlines()
        return _result("claude-code", False, False, [f"`claude mcp add-json` failed: {detail[-1] if detail else 'no message'}", f"Run it by hand: {by_hand}"])
    return _result("claude-code", True, True, [
        f"The cyberstudio server was added to Claude Code for every project (user level, {claude_code_config_path()}).",
        f"It starts: {entry_text(entry)}",
        "A new Claude Code session picks it up. `claude mcp list` shows whether it connects.",
    ], claude_code_config_path())


def chatgpt_web_steps(port: int = 8791) -> List[str]:
    url = f"http://127.0.0.1:{port}/mcp"
    return [
        "ChatGPT in a browser cannot start a program on your computer. It needs an address it can reach.",
        f"1. Start the workspace page: `{cli_name()} run --port {port}`. It serves the same tools at {url}",
        "2. Give that address to ChatGPT in one of two ways:",
        "   a. OpenAI's Secure MCP Tunnel: run OpenAI's tunnel-client on this machine and point it at the address above.",
        "      It needs a tunnel ID and an API key from your own OpenAI account.",
        "   b. An HTTPS tunnel of your own that forwards to the address above.",
        "3. In ChatGPT: Plugins, +, Add custom MCP server. Pick the tunnel or paste the public URL ending in /mcp. Authentication: none.",
        "The /mcp address has no password. With a public URL, anyone who has it can drive these hands and read the files of",
        "these bodies, and an HTTPS tunnel of your own also publishes the workspace page. Close the tunnel when you are done.",
        "This route was not run end to end by CyberStudio's own checks: it needs your OpenAI account.",
    ]


def connect(client: str, remove: bool = False, dry_run: bool = False, port: int = 8791) -> Dict[str, Any]:
    client = ALIASES.get(client, client)
    if client == "claude":
        return _connect_claude(remove, dry_run)
    if client == "chatgpt":
        return _connect_chatgpt(remove, dry_run)
    if client == "claude-code":
        return _connect_claude_code(remove, dry_run)
    if client == "chatgpt-web":
        return _result("chatgpt-web", True, False, chatgpt_web_steps(port))
    raise ValueError(f"Unknown app '{client}'. Available: {', '.join(CLIENTS)}.")


def status() -> List[Dict[str, Any]]:
    """Which apps are on this machine and whether each one starts this copy. Read-only."""
    entry = launch_entry()
    rows: List[Dict[str, Any]] = []

    def row(client: str, found: bool, entry_there: Any, path: Optional[Path]) -> None:
        state = "not found" if not found else "unknown" if entry_there is None else "not connected" if entry_there is False \
            else "connected" if entry_there == entry else "connected to another copy"
        rows.append({"client": client, "label": LABELS[client], "found": found, "state": state, "path": str(path) if path else None})

    path = claude_desktop_config_path()
    try:
        servers = _read_json_object(path).get("mcpServers") or {}
        there: Any = servers.get(SERVER_NAME, False) if isinstance(servers, dict) else False
    except (OSError, ValueError):
        there = None
    row("claude", path.parent.is_dir(), there, path)

    path = codex_config_path()
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        parsed = _codex_entry(text)
        if parsed is not None:
            there = parsed or False
        elif not _without_codex_block(text)[1]:
            there = False
        else:   # no TOML parser on this Python: compare with the text this command would have written
            there = entry if _codex_block(entry) in text else {}
    except (OSError, ValueError):
        there = None
    row("chatgpt", path.parent.is_dir(), there, path)

    path = claude_code_config_path()
    try:
        servers = _read_json_object(path).get("mcpServers") or {}
        there = {k: v for k, v in servers[SERVER_NAME].items() if k != "type"} if isinstance(servers, dict) and isinstance(servers.get(SERVER_NAME), dict) else False
    except (OSError, ValueError):
        there = None
    row("claude-code", bool(shutil.which("claude")), there, path)

    rows.append({"client": "chatgpt-web", "label": LABELS["chatgpt-web"], "found": True, "state": "needs a public URL", "path": None})
    return rows
