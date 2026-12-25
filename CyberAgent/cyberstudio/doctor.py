"""cyberstudio doctor: a read-only look at this machine. It creates nothing and changes nothing."""

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .paths import HOME, PACKAGE_ROOT, WORKSPACES_ROOT
from .term import Style, table

MIN_PYTHON = (3, 9)
CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
CHROME_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")


def _check(name: str, status: str, detail: str, hint: str = "") -> Dict[str, str]:
    """`status` is ok, warn, missing (an optional tool is absent) or fail (the CLI itself cannot work)."""
    return {"name": name, "status": status, "detail": detail, "hint": hint}


def _home_check() -> Dict[str, str]:
    if os.environ.get("CYBERSTUDIO_HOME"):
        origin = "from CYBERSTUDIO_HOME"
    elif HOME == PACKAGE_ROOT.parent:
        origin = "this source checkout"
    else:
        origin = "the default for an installed copy"
    if HOME.is_dir():
        if os.access(HOME, os.W_OK):
            return _check("Home", "ok", f"{HOME} ({origin})", "" if os.environ.get("CYBERSTUDIO_HOME") else "Set CYBERSTUDIO_HOME to keep bodies elsewhere.")
        return _check("Home", "fail", f"{HOME} ({origin}) is not writable", "Point CYBERSTUDIO_HOME at a folder you can write to.")
    parent = next((p for p in HOME.parents if p.exists()), None)
    if parent is not None and os.access(parent, os.W_OK):
        return _check("Home", "warn", f"{HOME} ({origin}) does not exist yet", "It is created the first time a body is used.")
    return _check("Home", "fail", f"{HOME} ({origin}) cannot be created", "Point CYBERSTUDIO_HOME at a folder you can write to.")


def _bodies_check() -> Dict[str, str]:
    names = sorted(p.name for p in WORKSPACES_ROOT.iterdir() if p.is_dir() and (p / "state.json").exists()) if WORKSPACES_ROOT.is_dir() else []
    if names:
        return _check("Bodies", "ok", f"{len(names)} in {WORKSPACES_ROOT}: {', '.join(names)}")
    return _check("Bodies", "warn", f"none in {WORKSPACES_ROOT}", "`cyberstudio init` creates the body Adam.")


def _hub_check() -> Dict[str, str]:
    from .skillpack import HUB_ROOT, SkillPackage, SkillPackageError
    folders = [p.parent for p in sorted(HUB_ROOT.glob("*/skill.json"))]
    bad: List[str] = []
    for folder in folders:
        try:
            problems = SkillPackage(folder).validate(deep=True)
        except (SkillPackageError, OSError, ValueError) as exc:
            problems = [str(exc)]
        if problems:
            bad.append(f"{folder.name}: {problems[0]}")
    if not folders:
        return _check("Skill hub", "fail", f"no skill packages in {HUB_ROOT}", "Reinstall the package.")
    if bad:
        return _check("Skill hub", "fail", f"{len(bad)} of {len(folders)} packages do not validate ({bad[0]})", "`cyberstudio skill validate` lists every problem.")
    return _check("Skill hub", "ok", f"{len(folders)} bundled skill packages validate")


def _engine_check() -> Dict[str, str]:
    try:
        from .engine import POLICY_ORDER, STAGES
    except Exception as exc:   # anything that stops the practice model from loading stops every other command too
        return _check("Practice model", "fail", f"does not load: {exc}", "Fix the skill hub first.")
    return _check("Practice model", "ok", f"loads: {len(STAGES)} stages, {len(POLICY_ORDER)} policies. Its numbers are surrogate, not physics")


def _mimic_check() -> Dict[str, str]:
    try:
        from .backends.mimic import mimic_root
        root = mimic_root()
    except Exception:
        root = None
    if root is None:
        return _check("CyberMimic", "missing", "not found", "Optional. Set CYBERSTUDIO_MIMIC_ROOT so `cyberstudio plan` can compare the hub reference with it.")
    hint = "" if platform.system() == "Linux" and shutil.which("nvidia-smi") else "Physics training itself needs Linux and an NVIDIA GPU, not this machine."
    return _check("CyberMimic", "ok", str(root), hint)


def _physics_check() -> Dict[str, str]:
    from .play.level import install_command, physics_ready
    ok, _ = physics_ready()
    if not ok:
        return _check("Physics level", "missing", "numpy and mujoco are not both installed for this Python",
                      f"Optional. `{install_command()}` lets `cyberstudio play` run a policy of your own in CPU simulation.")
    from importlib.metadata import PackageNotFoundError, version
    found = []
    for name in ("numpy", "mujoco"):
        try:
            found.append(f"{name} {version(name)}")
        except PackageNotFoundError:
            found.append(name)
    from .play import software
    other = software.other_release()
    if other:
        # Scores are repeatable on one MuJoCo release. On another one they may not match the runs that ship.
        return _check("Physics level", "warn", f"{', '.join(found)}: `cyberstudio play` runs here, and the runs that ship were recorded with MuJoCo {other['recorded']}",
                      f"Another release can resolve a contact differently, and an older one may not read the model. `{other['install']}` installs the same one.")
    return _check("Physics level", "ok", f"{', '.join(found)}: `cyberstudio play` runs here. Its numbers are simulation results")


def _clip_check() -> Dict[str, str]:
    from .play.level import physics_ready
    if not physics_ready()[0]:
        return _check("Clips", "missing", "need the physics level", "Optional. `cyberstudio play clip` records a rollout as a short video you can send.")
    # In a process of its own: a broken graphics driver can take the process that asks down with it.
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in (str(Path(__file__).resolve().parent.parent), os.environ.get("PYTHONPATH", "")) if p)}
    try:
        drawn = subprocess.run([sys.executable, "-c", "from cyberstudio.play.clip import _open_gl; _open_gl(64, 64).free()"],
                               env=env, capture_output=True, timeout=40).returncode == 0
    except (OSError, subprocess.SubprocessError):
        drawn = False
    if not drawn:
        if sys.platform == "darwin":
            return _check("Clips", "missing", "no OpenGL context opens from where this command runs",
                          "Optional. On a Mac that is a sandbox keeping the command away from the display. `cyberstudio play clip` works outside it, "
                          "and so does `record_physics_clip` of a `cyberstudio` MCP server your client started. Scores do not need it.")
        return _check("Clips", "missing", "no OpenGL context opens without a window on this machine",
                      "Optional. On Linux without a screen install EGL or OSMesa, for example `apt install libegl1 libosmesa6`. Scores do not need it.")
    if shutil.which("ffmpeg"):
        return _check("Clips", "ok", "OpenGL opens without a window, ffmpeg writes mp4 and gif: `cyberstudio play clip` records a rollout here")
    return _check("Clips", "ok", "OpenGL opens without a window: `cyberstudio play clip` writes an animated PNG here", "Install ffmpeg for mp4 and gif.")


def _tool_check(name: str, command: str, hint: str) -> Dict[str, str]:
    path = shutil.which(command)
    return _check(name, "ok", path) if path else _check(name, "missing", "not on the PATH", hint)


def chrome_binary() -> Optional[str]:
    env = os.environ.get("CHROME")
    candidates = ([env] if env else []) + [str(Path(p).expanduser()) for p in CHROME_PATHS]
    for path in candidates:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return next((p for p in (shutil.which(n) for n in CHROME_NAMES) if p), None)


def _chrome_check() -> Dict[str, str]:
    path = chrome_binary()
    hint = "Optional. Only the browser test tests/e2e_ui.js drives Chrome; set CHROME to its binary."
    return _check("Chrome", "ok", path) if path else _check("Chrome", "missing", "no Chrome or Chromium binary found", hint)


def port_state(port: int, host: str = "127.0.0.1") -> Dict[str, Any]:
    """Who answers on a local port: `free`, `ours` (a CyberStudio page for this home), `cyberstudio` (one for
    another home) or `other`. Only a GET of /api/meta is sent."""
    try:
        with socket.create_connection((host, port), timeout=1.0):
            pass
    except ConnectionRefusedError:
        return {"state": "free"}
    except OSError:
        return {"state": "other"}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{host}:{port}/api/meta", timeout=2.0) as res:
            meta = json.loads(res.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return {"state": "other"}
    if not isinstance(meta, dict) or "home_id" not in meta:
        return {"state": "other"}
    try:
        from .server import HOME_ID
    except Exception:
        HOME_ID = None
    return {"state": "ours" if meta["home_id"] == HOME_ID else "cyberstudio", "version": str(meta.get("version", "?"))}


def _port_check(port: int) -> Dict[str, str]:
    name, found = f"Port {port}", port_state(port)
    url = f"http://127.0.0.1:{port}"
    if found["state"] == "free":
        return _check(name, "ok", "free", f"`cyberstudio run --port {port}` can use it.")
    if found["state"] == "ours":
        return _check(name, "ok", f"already serving CyberStudio {found['version']} for this home at {url}", "Open that page; no second server is needed.")
    if found["state"] == "cyberstudio":
        return _check(name, "warn", f"serving CyberStudio {found['version']} for another home at {url}",
                      "Its bodies are not the ones in this home. Start yours with `cyberstudio run --port <other>`.")
    return _check(name, "warn", "in use by another program", "Start the page with `cyberstudio run --port <other>`.")


def _readline_check() -> Dict[str, str]:
    try:
        import readline
    except ImportError:
        return _check("Line editing", "warn", "this Python has no readline", "`cyberstudio shell` still works, without tab completion and history.")
    libedit = getattr(readline, "backend", "") == "editline" or "libedit" in (readline.__doc__ or "")
    return _check("Line editing", "ok", f"readline ({'libedit' if libedit else 'GNU'}): tab completion and history in `cyberstudio shell`")


def run_checks(port: int = 8791) -> List[Dict[str, str]]:
    version = ".".join(str(v) for v in sys.version_info[:3])
    needs = ".".join(str(v) for v in MIN_PYTHON)
    python = (_check("Python", "ok", f"{version} at {sys.executable}") if sys.version_info >= MIN_PYTHON
              else _check("Python", "fail", f"{version} at {sys.executable}", f"CyberStudio needs Python {needs} or newer."))
    return [
        python, _home_check(), _bodies_check(), _hub_check(), _engine_check(), _physics_check(), _clip_check(), _mimic_check(),
        _tool_check("lark-cli", "lark-cli", "Optional. Only `cyberstudio practice --feishu` sends through it."),
        _chrome_check(), _port_check(port), _readline_check(),
    ]


def broken(checks: List[Dict[str, str]]) -> bool:
    return any(c["status"] == "fail" for c in checks)


def doctor_view(st: Style, checks: List[Dict[str, str]]) -> List[str]:
    tone = {"ok": "green", "warn": "yellow", "missing": "yellow", "fail": "red"}
    rows = [[(c["status"], tone[c["status"]]), (c["name"], "bold"), c["detail"] + (f". {c['hint']}" if c["hint"] else "")] for c in checks]
    counts = {s: sum(1 for c in checks if c["status"] == s) for s in ("ok", "warn", "missing", "fail")}
    summary = ", ".join(f"{n} {s}" for s, n in counts.items() if n)
    verdict = st.bad("Something the CLI needs is broken.") if broken(checks) else st.ok("The CLI is ready.")
    return [st.bold(f"cyberstudio doctor {st.dot()} version {__version__}")] + table(st, [], rows) + ["", f"  {summary}. {verdict}"]
