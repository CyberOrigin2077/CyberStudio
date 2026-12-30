#!/usr/bin/env python3
"""End-to-end check of the packages in dist/, the way a new user meets them.

    python3 packaging/build.py && python3 tests/e2e_package.py

Every step runs with HOME pointing at a new empty folder and PATH=/usr/bin:/bin, so nothing comes from this checkout
or from the developer's own settings, and the Python is the one the system ships. It checks that:

  the archives match SHA256SUMS
  install.sh from the installer archive installs with no network, and the installed files equal the source tree
  the installed command practices, serves every page and asset, and answers MCP over HTTP at /mcp
  `connect claude` and `connect chatgpt` write entries that start a working MCP server, keep what was in the
  files, and `--remove` takes only their own entry out again
  the real `claude` and `codex` commands, when they are on this machine, read those entries (skipped otherwise)
  installing again keeps the bodies, and --uninstall removes the program and keeps them too
  the .mcpb bundle starts exactly as its manifest says and keeps its bodies outside the bundle folder
  "Install CyberStudio.command" finishes without a terminal

It does not click through the install dialog of the Claude desktop app, and it does not reach ChatGPT on the web.
Exit status 0 means every check passed.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cyberstudio import __version__   # noqa: E402
from cyberstudio.mcp_server import TOOLS_SCHEMA   # noqa: E402

TOOL_NAMES = [t["name"] for t in TOOLS_SCHEMA]
CLEAN_PATH = "/usr/bin:/bin"
failures = 0
skipped = 0
WORK = Path(".")   # every command starts in the temporary folder, never in this checkout


def check(name: str, ok: bool, detail: Any = "") -> bool:
    global failures
    if not ok:
        failures += 1
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" and (not ok or len(str(detail)) < 110) else ""), flush=True)
    return bool(ok)


def skip(name: str, why: str) -> None:
    global skipped
    skipped += 1
    print(f"SKIP  {name}  [{why}]", flush=True)


def clean_env(home: Path, **extra: str) -> Dict[str, str]:
    env = {"HOME": str(home), "PATH": CLEAN_PATH, "LANG": "en_US.UTF-8", "NO_COLOR": "1"}
    env.update(extra)
    return env


def run(cmd: List[str], env: Dict[str, str], timeout: int = 180, **kw: Any) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], env=env, cwd=kw.pop("cwd", WORK), capture_output=True, text=True, timeout=timeout, **kw)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree(folder: Path) -> Dict[str, str]:
    """Every file under `folder` that belongs to the package, with its hash."""
    return {p.relative_to(folder).as_posix(): sha256(p) for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc" and p.name != ".DS_Store"}


def unpack(archive: Path, target: Path) -> None:
    """Unpack the way a person does: with the system's unzip, which keeps the executable bit."""
    target.mkdir(parents=True, exist_ok=True)
    if shutil.which("unzip", path=CLEAN_PATH):
        subprocess.run(["unzip", "-q", str(archive), "-d", str(target)], check=True, env={"PATH": CLEAN_PATH})
        return
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            out = Path(z.extract(info, target))
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                out.chmod(mode)


class StdioServer:
    """An MCP server started the way an app starts it: a command, its arguments, an environment, pipes."""

    def __init__(self, command: str, args: List[str], env: Dict[str, str], cwd: Path):
        self.proc = subprocess.Popen([command, *args], env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.next_id = 0

    def rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self.next_id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"the server closed its output. stderr: {self.proc.stderr.read()[-400:]}")
        reply = json.loads(line)
        if reply.get("id") != self.next_id:
            raise RuntimeError(f"reply to another request: {line[:200]}")
        return reply

    def notify(self, method: str) -> None:
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proc.stdin.flush()

    def call(self, tool: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments or {}})["result"]
        return {"isError": bool(result.get("isError")), "text": result["content"][0]["text"]}

    def close(self) -> int:
        self.proc.stdin.close()
        try:
            return self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return -9


def mcp_session(label: str, command: str, args: List[str], env: Dict[str, str], body: str, home: Path) -> None:
    """Handshake, tool list and tool calls that write a body, against a server started from `command`.
    An app starts its servers in a folder of its own choosing. Here that folder holds another `cyberstudio` package,
    which must not be the one that answers."""
    decoy = WORK / "started-here"
    (decoy / "cyberstudio").mkdir(parents=True, exist_ok=True)
    (decoy / "cyberstudio" / "__init__.py").write_text("raise SystemExit('the wrong cyberstudio was loaded')\n", encoding="utf-8")
    (decoy / "cyberstudio" / "__main__.py").write_text("", encoding="utf-8")
    try:
        server = StdioServer(command, args, env, decoy)
    except OSError as exc:
        check(f"{label}: the server starts", False, exc)
        return
    try:
        hello = server.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e-package", "version": "0"}})["result"]
        check(f"{label}: handshake answers as cyberstudio {__version__}",
              (hello["serverInfo"]["name"], hello["serverInfo"]["version"], hello["protocolVersion"]) == ("cyberstudio", __version__, "2025-06-18"), hello["serverInfo"])
        check(f"{label}: the handshake carries the honesty rules", "simulation" in hello.get("instructions", "").lower())
        server.notify("notifications/initialized")
        names = [t["name"] for t in server.rpc("tools/list")["result"]["tools"]]
        check(f"{label}: lists the {len(TOOL_NAMES)} tools", names == TOOL_NAMES, names)
        adopted = server.call("adopt_body", {"name": body})
        check(f"{label}: adopt_body creates the body under the home folder",
              not adopted["isError"] and (home / ".cyberstudio" / "workspaces" / body.lower() / "BODY.yaml").is_file(), adopted["text"][:160])
        practiced = server.call("practice_skill", {"body": body, "seed": 7})
        check(f"{label}: practice_skill returns a surrogate result", not practiced["isError"] and "surrogate" in practiced["text"], practiced["text"][:160])
    except (RuntimeError, KeyError, ValueError, OSError) as exc:
        check(f"{label}: the session completes", False, exc)
    finally:
        check(f"{label}: the server exits when its input closes", server.close() == 0)


def http(url: str, body: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return reply.status, dict(reply.headers), reply.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def app_config_dir(home: Path) -> Path:
    """Where the Claude desktop app keeps its settings on this system. The folder stands in for an installed app."""
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Claude"
    return home / ".config" / "Claude"


def check_sums(dist: Path) -> None:
    lines = (dist / "SHA256SUMS").read_text(encoding="utf-8").split("\n")
    listed = dict(reversed(line.split("  ", 1)) for line in lines if line)
    expected = {f"cyberstudio-{__version__}-py3-none-any.whl", f"cyberstudio-{__version__}.tar.gz",
                f"cyberstudio-{__version__}.mcpb", f"cyberstudio-{__version__}-installer.zip"}
    check("SHA256SUMS lists the four packages of this version", set(listed) == expected, sorted(listed))
    check("every package matches its checksum", all((dist / n).is_file() and sha256(dist / n) == h for n, h in listed.items()))


def check_install(dist: Path, work: Path) -> None:
    home = work / "home"
    home.mkdir()
    env = clean_env(home)
    unpack(dist / f"cyberstudio-{__version__}-installer.zip", work / "unzipped")
    folder = work / "unzipped" / f"cyberstudio-{__version__}"
    check("the installer archive unpacks to one folder", sorted(p.name for p in folder.iterdir()) == sorted([
        "install.sh", "Install CyberStudio.command", "README.md", f"cyberstudio-{__version__}-py3-none-any.whl", f"cyberstudio-{__version__}.mcpb"]))
    check("both scripts keep the executable bit", os.access(folder / "install.sh", os.X_OK) and os.access(folder / "Install CyberStudio.command", os.X_OK))
    check("the bundle inside is the one in dist", sha256(folder / f"cyberstudio-{__version__}.mcpb") == sha256(dist / f"cyberstudio-{__version__}.mcpb"))

    installed = run(["sh", folder / "install.sh"], env)
    check("install.sh installs with no network and the system Python", installed.returncode == 0 and f"cyberstudio {__version__} is installed." in installed.stdout,
          (installed.stdout + installed.stderr)[-300:])
    check("it says the command folder is not on the PATH", "is not on your PATH" in installed.stdout)
    link = home / ".local" / "bin" / "cyberstudio"
    venv = home / ".cyberstudio" / "venv"
    version = run([link, "--version"], env)
    check("the installed command starts", version.stdout.strip() == f"cyberstudio {__version__}", (version.stdout + version.stderr).strip())
    python = run([venv / "bin" / "python", "-c", "import sys, cyberstudio; print(sys.version.split()[0], cyberstudio.__file__)"], env).stdout.split()
    check("it runs from the install, on the system Python", len(python) == 2 and python[1].startswith(str(venv)), python)
    print(f"      Python {python[0] if python else '?'}")

    site = next(iter((venv / "lib").glob("python*/site-packages/cyberstudio")), None)
    source, got = tree(ROOT / "cyberstudio"), tree(site) if site else {}
    check(f"the installed package equals the source tree ({len(source)} files)", got == source,
          f"missing {sorted(set(source) - set(got))[:5]} extra {sorted(set(got) - set(source))[:5]} changed {[k for k in source if k in got and got[k] != source[k]][:5]}")

    doctor = json.loads(run([link, "doctor", "--json"], env).stdout or "{}")
    by_name = {c["name"]: c for c in doctor.get("checks", [])}
    check("doctor finds the hub and the practice model", by_name.get("Skill hub", {}).get("status") == "ok" and by_name.get("Practice model", {}).get("status") == "ok")
    check("doctor reports the home under the new HOME", str(home / ".cyberstudio") in by_name.get("Home", {}).get("detail", ""), by_name.get("Home", {}).get("detail"))

    level = run([link, "play"], env)
    check("the installed command describes the physics level and names the Python that needs the two packages",
          level.returncode == 0 and "6 of 63 points" in level.stdout and f"{venv / 'bin' / 'python'} -m pip install numpy mujoco" in " ".join(level.stdout.split()), level.stdout[-400:])
    practice = run([link, "practice", "--body", "Eve", "--seed", "7", "--json"], env)
    report = json.loads(practice.stdout) if practice.returncode == 0 else {}
    check("practice runs and labels its gate surrogate", "surrogate" in report.get("cyberphysics_fast_gate", ""), (practice.stderr or practice.stdout)[-200:])
    cert = home / ".cyberstudio" / "workspaces" / "eve" / "skills" / "assembling-christmas" / "eval_cert.json"
    check("the body and its certificate are in ~/.cyberstudio/workspaces", cert.is_file())
    verified = run([link, "verify", cert], env)
    check("verify re-runs the practice from its certificate", verified.returncode == 0, (verified.stdout + verified.stderr)[-200:])

    check_server(link, env)
    check_connect(link, venv, home, env)

    again = run(["sh", folder / "install.sh"], env)
    check("installing again succeeds and keeps the bodies", again.returncode == 0 and cert.is_file(), again.stderr[-200:])
    removed = run(["sh", folder / "install.sh", "--uninstall"], env)
    check("--uninstall removes the program and the command", removed.returncode == 0 and not venv.exists() and not os.path.lexists(link), removed.stdout[-200:])
    check("--uninstall keeps the bodies", cert.is_file())

    home2 = work / "home-command"
    home2.mkdir()
    clicked = run(["sh", folder / "Install CyberStudio.command"], clean_env(home2), stdin=subprocess.DEVNULL)
    check("Install CyberStudio.command finishes without a terminal and lists the apps",
          clicked.returncode == 0 and "is installed." in clicked.stdout and "Claude desktop app" in clicked.stdout, (clicked.stdout + clicked.stderr)[-300:])


def check_server(link: Path, env: Dict[str, str]) -> None:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([str(link), "run", "--port", str(port)], env=env, cwd=WORK, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        meta: Dict[str, Any] = {}
        for _ in range(100):
            try:
                meta = json.loads(http(base + "/api/meta")[2])
                break
            except (OSError, ValueError):
                time.sleep(0.1)
        check("the installed command serves the workspace", meta.get("version") == __version__, meta.get("version"))
        check("the page shows a command that reaches this install", str(meta.get("cli", "")).endswith("/venv/bin/cyberstudio"), meta.get("cli"))
        pages = ["/", "/workspace", "/data", "/scene", "/assets/scene/f501-room.json", "/assets/scene/f501-room.bin", "/scribe", "/mimic", "/measure", "/pinch", "/fit", "/slide", "/assets/physics/plate-slide.json", "/assets/physics/plate-slide.mp4", "/inhand", "/assets/physics/inhand.json", "/assets/physics/inhand-roll.mp4", "/assets/physics/inhand-roll.jpg", "/physics/recordings", "/attributes", "/api/attributes/pick", "/assets/attributes/pick.json", "/assets/attributes/obj-bottle.jpg", "/assets/attributes/cell-bottle-cap-tripod.top.narrow.centre.jpg", "/memory", "/arena", "/replay?skill=assembling-christmas", "/physics", "/assets/cyber.css",
                 "/assets/twin.js", "/try", "/play", "/api/play/challenge", "/assets/challenge.js", "/assets/events.js", "/api/events", "/assets/play/frames/pinch-2-1.json", "/assets/play/frames/pinch-2-1-reference-00.jpg", "/assets/scribe/scribe-fit.json", "/assets/scribe/scribe-twin.json", "/assets/scribe/scribe-twin.bin", "/assets/scribe/sim-L02761-fit.mp4", "/assets/physics/soft.json.gz",
                 "/assets/f501.js", "/assets/f501/steps.json", "/assets/f501/room.json", "/assets/f501/room.bin", "/assets/f501/motion-04.bin", "/assets/f501/person-04.mp4", "/assets/f501/robot-04.jpg", "/assets/f501/body-chair-person.mp4",
                 "/assets/f501/body.json", "/assets/f501/body.bin", "/assets/f501/body-chair-cyberdex.bin", "/assets/salon/salon.js", "/assets/salon/salon.glb", "/assets/salon/three.js", "/assets/salon/GLTFLoader.js",
                 "/assets/salon/RoomEnvironment.js", "/assets/salon/utils/BufferGeometryUtils.js",
                 "/assets/flow.js", "/assets/flow.css", "/assets/shell.css", "/assets/bench-preview.mp4", "/api/flow", "/assets/cyberdata.json", "/assets/scribe/panel.js", "/assets/scribe/clip-L02761.mp4", "/api/memory", "/assets/studio.js", "/assets/three.bundle.js",
                 "/assets/CyberDex.glb", "/assets/cyberorigin-logo.svg", "/assets/fonts/inter-latin-wght-normal.woff2",
                 "/assets/physics/live/closeup.js", "/assets/physics/live/closeup/src/mount.js", "/assets/physics/live/closeup/src/objects/gift.js", "/assets/physics/live/closeup/assets/hand.glb", "/assets/physics/live/closeup/assets/objects/gift.glb",
                 "/assets/physics/lab.json.gz", "/assets/physics/hand_right.bin", "/api/arena", "/api/state?body=Eve"]
        bad = [p for p in pages if (lambda r: r[0] != 200 or not r[2])(http(base + p))]
        check(f"all {len(pages)} pages, assets and data routes answer", not bad, bad)

        status, headers, raw = http(base + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                                     "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e-package", "version": "0"}}})
        session = {k.lower(): v for k, v in headers.items()}.get("mcp-session-id", "")
        hello = json.loads(raw).get("result", {})
        check("/mcp answers the handshake and opens a session", status == 200 and bool(session) and hello.get("serverInfo", {}).get("version") == __version__, status)
        with_session = {"Mcp-Session-Id": session, "MCP-Protocol-Version": "2025-06-18"}
        names = [t["name"] for t in json.loads(http(base + "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, with_session)[2])["result"]["tools"]]
        check(f"/mcp lists the {len(TOOL_NAMES)} tools", names == TOOL_NAMES)
        called = json.loads(http(base + "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                                 "params": {"name": "get_body_status", "arguments": {"body": "Eve"}}}, with_session)[2])["result"]
        check("/mcp reads the body the command line practiced", not called.get("isError") and "assembling-christmas" in called["content"][0]["text"])
        opened = json.loads(http(base + "/mcp", {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                                 "params": {"name": "open_workspace", "arguments": {}}}, with_session)[2])["result"]["content"][0]["text"]
        check("open_workspace over /mcp points at this page", base in opened, opened[:120])
        check("/mcp turns away a page from another site", http(base + "/mcp", {"jsonrpc": "2.0", "id": 5, "method": "tools/list"}, {"Origin": "https://example.com"})[0] == 403)
    finally:
        server.terminate()
        server.wait(timeout=20)


def check_connect(link: Path, venv: Path, home: Path, env: Dict[str, str]) -> None:
    # --- Claude desktop app -------------------------------------------------------------------------------------
    config = app_config_dir(home) / "claude_desktop_config.json"
    absent = run([link, "connect", "claude"], env)
    check("connect claude says so when the app is not installed, and writes nothing", absent.returncode != 0 and "was not found" in absent.stdout + absent.stderr and not config.exists())
    config.parent.mkdir(parents=True)
    before = {"preferences": {"sidebarMode": "chat"}, "mcpServers": {"other": {"command": "/bin/echo", "args": ["hi"]}}}
    config.write_text(json.dumps(before, indent=2), encoding="utf-8")
    connected = run([link, "connect", "claude"], env)
    doc = json.loads(config.read_text(encoding="utf-8"))
    entry = doc.get("mcpServers", {}).get("cyberstudio", {})
    check("connect claude adds its entry and keeps the rest of the file",
          connected.returncode == 0 and doc.get("preferences") == before["preferences"] and doc["mcpServers"].get("other") == before["mcpServers"]["other"] and bool(entry), connected.stdout[-200:])
    check("the entry starts the install by absolute path", entry.get("command") == str(venv / "bin" / "cyberstudio") and entry.get("args") == ["mcp"], entry)
    backup = config.with_name(config.name + ".before-cyberstudio")
    check("the file as it was is kept next to it", backup.is_file() and json.loads(backup.read_text(encoding="utf-8")) == before)
    # A desktop app starts its servers with its own short PATH and the entry's env, nothing from a shell.
    mcp_session("Claude entry", entry.get("command", ""), entry.get("args", []), clean_env(home, **entry.get("env", {})), "Claudia", home)
    listing = json.loads(run([link, "connect", "--json"], env).stdout or "{}")
    states = {a["client"]: a["state"] for a in listing.get("apps", [])}
    check("connect reports Claude as connected", states.get("claude") == "connected", states)
    twice = run([link, "connect", "claude"], env)
    check("connecting twice changes nothing", "Already connected" in twice.stdout and json.loads(config.read_text(encoding="utf-8")) == doc)

    # --- ChatGPT desktop app and Codex --------------------------------------------------------------------------
    codex_home = home / ".codex"
    codex_home.mkdir()
    toml = codex_home / "config.toml"
    old = 'model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "/bin/echo"\nargs = ["hi"]\n'
    toml.write_text(old, encoding="utf-8")
    connected = run([link, "connect", "chatgpt"], env)
    text = toml.read_text(encoding="utf-8")
    check("connect chatgpt appends its table and keeps the rest of the file", connected.returncode == 0 and text.startswith(old) and "[mcp_servers.cyberstudio]" in text, connected.stdout[-200:])
    block = text[text.index("[mcp_servers.cyberstudio]"):]
    command = json.loads(re.search(r"^command = (.+)$", block, re.M).group(1))
    args = json.loads(re.search(r"^args = (.+)$", block, re.M).group(1))
    check("the table starts the install by absolute path", command == str(venv / "bin" / "cyberstudio") and args == ["mcp"], [command, args])
    mcp_session("ChatGPT entry", command, args, clean_env(home), "Cody", home)

    codex = shutil.which("codex")
    if codex:
        # The real client reads the file: its own listing has to show the server this command wrote.
        shown = run([codex, "mcp", "get", "cyberstudio"], clean_env(home, PATH=f"{Path(codex).parent}:{os.environ.get('PATH', CLEAN_PATH)}", CODEX_HOME=str(codex_home)), timeout=120)
        check("the real `codex` command reads the entry", shown.returncode == 0 and command in shown.stdout and "cyberstudio" in shown.stdout, (shown.stdout + shown.stderr)[-300:])
    else:
        skip("the real `codex` command reads the entry", "codex is not on this machine")

    # --- Claude Code --------------------------------------------------------------------------------------------
    claude = shutil.which("claude")
    if claude:
        code_env = clean_env(home, PATH=f"{Path(claude).parent}:{os.environ.get('PATH', CLEAN_PATH)}")
        user_file = home / ".claude.json"
        # Claude Code only starts servers in a folder its user has trusted. In this empty home, say so for the temporary folder.
        user_file.write_text(json.dumps({"projects": {str(WORK): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
        added = run([link, "connect", "claude-code"], code_env, timeout=240)
        there = json.loads(user_file.read_text(encoding="utf-8")).get("mcpServers", {}).get("cyberstudio", {}) if user_file.is_file() else {}
        check("connect claude-code adds the server through the real `claude` command", added.returncode == 0 and there.get("command") == command and there.get("args") == args, (added.stdout + added.stderr)[-300:])
        listed = run([claude, "mcp", "list"], code_env, timeout=240)
        check("the real `claude` command starts the server and reports it connected", bool(re.search(r"cyberstudio:.*Connected", listed.stdout)), (listed.stdout + listed.stderr)[-300:])
        gone = run([link, "connect", "claude-code", "--remove"], code_env, timeout=240)
        check("connect claude-code --remove takes it out again", gone.returncode == 0 and "cyberstudio" not in json.loads(user_file.read_text(encoding="utf-8")).get("mcpServers", {}))
    else:
        skip("connect claude-code through the real `claude` command", "claude is not on this machine")

    # --- undo ---------------------------------------------------------------------------------------------------
    run([link, "connect", "claude", "--remove"], env)
    run([link, "connect", "chatgpt", "--remove"], env)
    check("--remove takes only its own entry out of the Claude file", json.loads(config.read_text(encoding="utf-8")) == before)
    check("--remove takes only its own table out of the ChatGPT file", toml.read_text(encoding="utf-8") == old)


def check_bundle(dist: Path, work: Path) -> None:
    home = work / "home-bundle"
    home.mkdir()
    bundle = work / "bundle"
    with zipfile.ZipFile(dist / f"cyberstudio-{__version__}.mcpb") as z:
        names = z.namelist()
        z.extractall(bundle)
    check("the bundle carries no caches, tests or stray files", not [n for n in names if "__pycache__" in n or ".DS_Store" in n or n.startswith("tests/") or n.endswith(".pyc")])
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    check("the bundle manifest is this version and lists every tool", manifest["version"] == __version__ and [t["name"] for t in manifest["tools"]] == TOOL_NAMES)
    check("the bundled package equals the source tree", tree(bundle / "server" / "cyberstudio") == tree(ROOT / "cyberstudio"))
    check("the bundle has its icon and entry point", (bundle / manifest["icon"]).read_bytes().startswith(b"\x89PNG") and (bundle / manifest["server"]["entry_point"]).is_file())
    config = manifest["server"]["mcp_config"]
    # What the app does with the manifest: replace ${__dirname} with the unpacked folder and start the command.
    args = [a.replace("${__dirname}", str(bundle)) for a in config["args"]]
    mcp_session("Bundle", config["command"], args, clean_env(home, **config.get("env", {})), "Bundy", home)
    written = [p.relative_to(bundle).as_posix() for p in bundle.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.relative_to(bundle).as_posix() not in names]
    check("the bundle writes nothing into its own folder", not written, written[:5])


def main() -> int:
    parser = argparse.ArgumentParser(description="Install the packages in dist/ into an empty home and exercise them.")
    parser.add_argument("--dist", default=str(ROOT / "dist"))
    parser.add_argument("--keep", action="store_true", help="Keep the temporary folder and print where it is")
    args = parser.parse_args()
    dist = Path(args.dist).resolve()
    if sys.platform == "win32":
        print("The installer is a POSIX shell script; this check runs on macOS and Linux.")
        return 2
    if not (dist / "SHA256SUMS").is_file():
        print(f"No packages in {dist}. Build them first: python3 packaging/build.py")
        return 2
    global WORK
    work = WORK = Path(tempfile.mkdtemp(prefix="cyberstudio-e2e-package-")).resolve()
    try:
        check_sums(dist)
        check_install(dist, work)
        check_bundle(dist, work)
    finally:
        if args.keep:
            print(f"Kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    print(f"\n{'ALL PASSED' if not failures else f'{failures} FAILED'}" + (f", {skipped} skipped" if skipped else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
