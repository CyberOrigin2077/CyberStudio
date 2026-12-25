"""The manual, served by the local app under /manual/.

The manual is a static site that docs/manual/build.py writes from the files of the repository. A checkout has that
script, so the app builds the manual the first time a page of it is asked for, and again when a source file is newer
than the last build. An installed package has no script: set CYBERSTUDIO_MANUAL to a built manual, or read the notice.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from cyberstudio.paths import PACKAGE_ROOT

REPO = PACKAGE_ROOT.parent.parent
SCRIPT = REPO / "docs" / "manual" / "build.py"
# The manual of the published static copy, for an install that carries none.
ONLINE = "https://cyberorigin2077.github.io/CyberStudio/manual/"
# How often a request looks whether a source file changed.
LOOK_EVERY_S = 3.0
NOTICE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CyberStudio · The manual is not in this install</title>
<style>
body {margin:0;min-height:100vh;display:grid;place-items:center;background:#070c0a;color:#f3f2ec;font:15px/1.6 system-ui,sans-serif}
main {max-width:520px;padding:32px}
h1 {margin:0 0 10px;font-size:22px;font-weight:600;letter-spacing:-.02em}
p {margin:0 0 14px;color:#a9b3ad}
code {padding:1px 5px;border-radius:5px;background:rgb(243 242 236 / .09);color:#f3f2ec}
a {color:#69edac}
</style>
</head>
<body>
<main>
<h1>The manual is not in this install</h1>
<p>__WHY__</p>
<p>The manual is built from a checkout of the repository: <code>python3 docs/manual/build.py --app ../</code>. Point <code>CYBERSTUDIO_MANUAL</code> at the folder it writes and the app serves it here.</p>
<p><a href="__ONLINE__">Read this page online →</a> &nbsp; <a href="https://github.com/CyberOrigin2077/CyberStudio#readme">README on GitHub →</a> &nbsp; <a href="/">Back to the Studio →</a></p>
</main>
</body>
</html>
"""

_lock = threading.Lock()
_state = {"folder": None, "looked": 0.0, "error": ""}


def _newest() -> float:
    """The time of the newest file the manual is written from."""
    files = [*REPO.glob("*.md"), *(REPO / "docs").glob("*.md"), *(PACKAGE_ROOT.parent).glob("*.md"), *PACKAGE_ROOT.rglob("*.py")]
    files += [p for p in (REPO / "docs" / "manual").rglob("*") if p.is_file() and "_site" not in p.parts and "__pycache__" not in p.parts]
    newest = 0.0
    for path in files:
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            pass
    return newest


def _build(out: Path) -> str:
    """Write the manual next to `out`, then put it in place in one step. Returns what went wrong, or nothing."""
    mark, started = f"{os.getpid()}", time.time()
    fresh, old = out.with_name(f"{out.name}.new-{mark}"), out.with_name(f"{out.name}.old-{mark}")
    try:
        done = subprocess.run([sys.executable, str(SCRIPT), "--out", str(fresh), "--app", "../"], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if done.returncode != 0 or not (fresh / "index.html").is_file():
        shutil.rmtree(fresh, ignore_errors=True)
        return (done.stderr or done.stdout).strip()[-600:] or "the build wrote no first page"
    stamp = fresh / ".built"
    stamp.write_text("", encoding="utf-8")
    os.utime(stamp, (started, started))   # a file saved while the build ran is newer than this build
    try:
        if out.exists():
            out.rename(old)
        fresh.rename(out)
    except OSError:
        pass   # another app of the same checkout put its build there first, and that one is as new
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(fresh, ignore_errors=True)
    return ""


def folder() -> Optional[Path]:
    """The folder of the built manual, or None when this install has none. Builds it when a checkout is newer."""
    named = os.environ.get("CYBERSTUDIO_MANUAL")
    if named:
        path = Path(named).expanduser().resolve()
        return path if (path / "index.html").is_file() else None
    if not SCRIPT.is_file():
        return None
    with _lock:
        if _state["folder"] is not None and time.monotonic() - _state["looked"] < LOOK_EVERY_S:
            return _state["folder"]
        out = Path(tempfile.gettempdir()).resolve() / ("cyberstudio-manual-" + hashlib.sha256(str(REPO).encode("utf-8")).hexdigest()[:12])
        stamp = out / ".built"
        if not stamp.is_file() or stamp.stat().st_mtime < _newest():
            _state["error"] = _build(out)
        _state["looked"] = time.monotonic()
        _state["folder"] = out if (out / "index.html").is_file() else None   # a failed build keeps the last good one
        return _state["folder"]


def target(path: str) -> Optional[Path]:
    """The file of the manual behind an address under /manual/. None when there is no such file, or no manual."""
    root = folder()
    if root is None:
        return None
    there = (root / path.lstrip("/")).resolve()
    if there != root and root not in there.parents:
        return None
    if there.is_dir():
        there = there / "index.html"
    return there if there.is_file() and not there.name.startswith(".") else None


def notice(path: str = "") -> str:
    """The page shown in place of the manual when this install has none. It links to the page asked for, online."""
    page = path.strip("/")
    online = ONLINE + (page + "/" if re.fullmatch(r"[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)*", page) else "")
    if os.environ.get("CYBERSTUDIO_MANUAL"):
        why = "<code>CYBERSTUDIO_MANUAL</code> names a folder that has no <code>index.html</code>."
    elif _state["error"]:
        why = "The build of the manual stopped. Run <code>python3 docs/manual/build.py --check</code> in the checkout to see why."
    else:
        why = "This copy of CyberStudio was installed as a package, and a package does not carry the manual."
    return NOTICE.replace("__WHY__", why).replace("__ONLINE__", online)
