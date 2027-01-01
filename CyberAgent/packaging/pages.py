#!/usr/bin/env python3
"""Build a copy of the Studio screens that a static host can serve, for example GitHub Pages.

    python3 packaging/pages.py                                    # from CyberAgent/, writes dist/pages
    python3 packaging/pages.py --base /CyberStudio --serve 8800   # the same under a path, then served for a look
    python3 packaging/pages.py --events https://events.example    # the first screen sends its events there

The screens are written for the local app, which answers some addresses with a program. A static host only hands
out files, so this script

  - starts the app on an empty home, asks those addresses once and writes the answers as files,
  - writes every screen of the flow as <route>/index.html,
  - puts `--base` in front of every address a screen names, because a project site is served under a path,
  - adds a few lines to each screen (pages_static.js) that send the remaining addresses of the app to those files,
  - leaves out what the repository keeps in Git LFS, which a static host has no room for, and sends the links to
    those files to the address that hands them out (`--media`),
  - builds the manual (docs/manual/build.py) into the folder manual/, so that the Docs links of the screens stay in the copy.

The bench, the teacher replay and the arena change a body on disk, so they stay with the local app. The physics
level is in the copy with the rollouts that were made with it: scoring a policy needs the local app.

The first screen counts a few clicks. A copy sends them only when it is built with the address of a receiver
(`--events`, or CYBERSTUDIO_EVENTS_URL): see packaging/events-worker. Without one the copy sends nothing.
"""

import argparse
import fnmatch
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from cyberstudio.paths import WEB_ROOT   # noqa: E402
from cyberstudio.server import PAGES   # noqa: E402

# The script that writes the manual. It is in a checkout of the repository, next to this package.
MANUAL = ROOT.parent / "docs" / "manual" / "build.py"

# Screens that write to a body on disk. They need the local app.
LOCAL_ONLY = {"index.html", "replay.html", "arena.html"}
# The local server renders the persistent Physics shell at these addresses.
# Only a private, same-origin pane route serves the underlying viewer.
PHYSICS_PANES = ("/pinch", "/cyberphysics", "/play", "/fit", "/attributes",
                 "/physics", "/physics/recordings", "/hardware", "/objects/challenge", "/slide")
from cyberstudio.attributes.library import ITEMS  # noqa: E402
OBJECTS = tuple(ITEMS)
# What the app answers with a program and a screen of the flow asks for.
ANSWERS = ["/api/flow", "/api/memory", "/api/media", "/api/play/level", "/api/play/challenge", "/api/attributes/pick"]
# What an answer says about the machine that built the copy. A reader of the copy has no use for it.
MACHINE = {"/api/play/level": ("cli", "physics_available", "physics_missing", "physics_install"),
           "/api/attributes/pick": ("cli", "physics_available", "physics_missing", "physics_install", "same_code")}
# An address of a receiver is written into every screen, so it is held to what an address is made of.
EVENTS_URL = re.compile(r"^https?://[A-Za-z0-9.-]+(?::\d+)?(?:/[A-Za-z0-9._/-]*)?$")
TEXT = {".html", ".js", ".mjs", ".css", ".svg", ".json"}
# Larger text files are recorded data. They name no address and are copied as they are.
MAX_TEXT = 4 << 20
# Where a copy reads the files that the repository keeps in Git LFS. They are not in the copy.
MEDIA = "https://media.githubusercontent.com/media/CyberOrigin2077/CyberStudio/main/CyberAgent/cyberstudio/web"
# How the note starts that a checkout without the large files holds in place of each of them.
LFS_NOTE = b"version https://git-lfs.github.com/spec/v1"
NOT_FOUND = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CyberStudio · Not in this copy</title>
<style>
body {margin:0;min-height:100vh;display:grid;place-items:center;background:#070d0c;color:#efe9da;font:15px/1.6 system-ui,sans-serif}
main {max-width:440px;padding:32px}
h1 {margin:0 0 10px;font-size:22px;font-weight:600;letter-spacing:-.02em}
p {margin:0 0 18px;color:#9fb0aa}
a {color:#6fe3a8}
</style>
</head>
<body>
<main>
<h1>This address is not in the static copy</h1>
<p>This copy holds the screens of the flow, from CyberData to CyberMemory. The bench, the teacher replay and the arena change a body on disk and open in the local app only.</p>
<a href="__BASE__/">Open the pipeline →</a>
</main>
</body>
</html>
"""


def routes() -> Dict[str, str]:
    """The screens of the flow: route of the local app -> file under web/."""
    return {route: name for route, name in PAGES.items() if name not in LOCAL_ONLY and not route.endswith(".html")}


def rewriter(base: str) -> Callable[[str], str]:
    """Rewrite the addresses in a text. A screen becomes a folder, so its address ends with a slash."""
    names = sorted((route.strip("/") for route in routes() if route != "/"), key=len, reverse=True)
    prefix = re.compile(r"""(?<=["'`(])/(assets|api|media|manual)/""")
    screen = re.compile(r"""(?<=["'`])/(%s)(?=["'`#?])""" % "|".join(map(re.escape, names)))
    home = re.compile(r"""(href\s*[:=]\s*["'])/(?=["'])""")

    def rewrite(text: str) -> str:
        text = prefix.sub(lambda m: f"{base}/{m.group(1)}/", text)
        text = screen.sub(lambda m: f"{base}/{m.group(1)}/", text)
        return home.sub(lambda m: f"{m.group(1)}{base}/", text)

    return rewrite


def stored_apart() -> List[str]:
    """The files under web/assets that the repository keeps in Git LFS, as addresses of the app.
    The rules are read from the .gitattributes files there, so a checkout with the large files and one without give the same list."""
    assets, found = WEB_ROOT / "assets", set()
    for rules in assets.rglob(".gitattributes"):
        patterns = [line.split()[0] for line in rules.read_text(encoding="utf-8").splitlines() if "filter=lfs" in line.split()[1:]]
        for src in rules.parent.rglob("*"):
            if src.is_file() and any(fnmatch.fnmatchcase(src.relative_to(rules.parent).as_posix() if "/" in p else src.name, p.lstrip("/")) for p in patterns):
                found.add(src)
    for src in assets.rglob("*"):   # and a note that a rule from higher up left here
        if src.is_file() and src not in found and src.stat().st_size < 1024:
            with src.open("rb") as fh:
                if fh.read(len(LFS_NOTE)) == LFS_NOTE:
                    found.add(src)
    return sorted("/" + src.relative_to(WEB_ROOT).as_posix() for src in found)


def static_lines(base: str, events: str = "", media: str = "", apart: List[str] = ()) -> str:
    """The lines every screen of the copy gets: where the copy is served, where the first screen sends its events,
    and which files are left out of the copy with the address that hands them out."""
    media = (media or MEDIA).strip().rstrip("/")
    if not EVENTS_URL.match(media):
        raise SystemExit(f"--media takes the address the large files are read from, for example {MEDIA}. Got: {media[:80]}")
    events = (events or "").strip()
    if events and not EVENTS_URL.match(events):
        raise SystemExit(f"--events takes the address of a receiver, for example https://events.example. Got: {events[:80]}")
    return ((HERE / "pages_static.js").read_text(encoding="utf-8").replace("__BASE__", base).replace("__EVENTS__", events)
            .replace("__MEDIA__", media).replace("__APART__", json.dumps(list(apart))))


def answers(paths: List[str]) -> Dict[str, str]:
    """Ask a server that runs on an empty home, so that no body of this machine ends up in the copy."""
    with tempfile.TemporaryDirectory() as home:
        if (ROOT / "media").is_dir():
            (Path(home) / "media").symlink_to(ROOT / "media")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        app = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", str(port)], cwd=ROOT,
                               env={**os.environ, "CYBERSTUDIO_HOME": home}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            got = {}
            for path in paths:
                for attempt in range(150):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as res:
                            got[path] = res.read().decode("utf-8")
                        break
                    except OSError:
                        if attempt == 149 or app.poll() is not None:
                            raise SystemExit(f"The app did not answer {path}.")
                        time.sleep(0.1)
            return got
        finally:
            app.terminate()
            try:
                app.wait(10)
            except subprocess.TimeoutExpired:
                app.kill()


def manual(out: Path, count: Dict[str, int]) -> None:
    """Write the manual into the folder manual/ of the copy, with its links to the screens the copy has."""
    absent = sorted(route for route, name in PAGES.items() if name in LOCAL_ONLY and not route.endswith(".html"))
    done = subprocess.run([sys.executable, str(MANUAL), "--out", str(out / "manual"), "--app", "../", "--static", "--without", ",".join(absent)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit("The manual did not build:\n" + (done.stderr or done.stdout)[-2000:])
    count["manual"] = sum(1 for _ in (out / "manual").rglob("index.html"))
    for path in (out / "manual").rglob("*"):
        if path.is_file():
            count["files"] += 1
            count["bytes"] += path.stat().st_size

def build(out: Path, base: str = "", link: bool = False, events: str = "", with_manual: bool = True, media: str = "") -> Dict[str, int]:
    """Write the static copy into `out`. `link` hard-links the files that need no change instead of copying them.
    `events` is the address the first screen sends its events to; empty, and the copy sends nothing.
    The manual is carried when the checkout has it. Without it the Docs links of the screens end at the page for a missing address.
    `media` is the address the files that Git LFS holds are read from; they are counted as `apart` and not written."""
    base = "/" + base.strip("/") if base.strip("/") else ""
    rewrite = rewriter(base)
    apart = stored_apart()
    lines = "<script>\n" + static_lines(base, events, media, apart) + "</script>"   # before anything is removed: a bad address stops here
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    place = (lambda src, dst: os.link(src, dst)) if link else shutil.copyfile
    count = {"screens": 0, "files": 0, "bytes": 0, "manual": 0, "apart": len(apart)}

    def put(target: Path, text: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        count["files"] += 1
        count["bytes"] += target.stat().st_size

    def carry(src: Path, target: Path) -> None:
        # Third-party code names no address of the app, and its own paths must stay: the simulator's file system has a /home.
        if src.suffix in TEXT and "vendor" not in src.parts and src.stat().st_size <= MAX_TEXT:
            return put(target, rewrite(src.read_text(encoding="utf-8")))
        target.parent.mkdir(parents=True, exist_ok=True)
        place(src, target)
        count["files"] += 1
        count["bytes"] += src.stat().st_size

    def screen(route: str, name: str) -> None:
        source = (WEB_ROOT / name).read_text(encoding="utf-8")
        if name == "home.html":
            # Bench media are supplied by the local service only.
            source = source.replace('/assets/hand-bench/A4.jpg', '/assets/bench-preview.jpg')
        if name == "free-grasp.html":
            # The kit is built on demand by the local free-grasp service.
            source = source.replace('download href="/api/free-grasp/kit"', 'hidden')
        if name == "try.html":
            # The template keeps the node for its script. The static copy has no workspace.
            source = source.replace('href="/workspace" id="to-workspace"', 'hidden id="to-workspace"')
        html, added = re.subn(r"<meta charset=[^>]*>", lambda m: m.group(0) + "\n" + lines, rewrite(source), count=1)
        if not added:
            raise SystemExit(f"{name} has no <meta charset> to put the static lines after.")
        put(out / route.strip("/") / "index.html", html)

    for route, name in routes().items():
        if route in PHYSICS_PANES:
            screen("/_physics" + route, name)
            name = PAGES["/try"]
        screen(route, name)
        count["screens"] += 1
    for src in sorted((WEB_ROOT / "assets").rglob("*")):
        if src.parent == WEB_ROOT / "assets/attributes" and (src.match("clip-*.mp4") or src.match("cell-*.jpg")):
            continue
        if src.is_file() and not src.name.startswith(".") and "/" + src.relative_to(WEB_ROOT).as_posix() not in apart:
            carry(src, out / "assets" / src.relative_to(WEB_ROOT / "assets"))
    if (ROOT / "media").is_dir():
        for src in sorted((ROOT / "media").iterdir()):
            if src.is_file() and not src.name.startswith("."):
                carry(src, out / "media" / src.name)
    # A static host strips query parameters when resolving files. Export the
    # public protocols in one file, indexed by object, never a local board.
    from cyberstudio import object_trial
    public = object_trial.inventory()["objects"]
    protocols = {o["slug"]:dict(o, object=o["slug"], rules=object_trial._rules(),
                                hand=object_trial.HAND, objects=public, library=True)
                 for o in public}
    for path, text in answers(ANSWERS).items():
        doc = json.loads(text)
        if path in MACHINE:
            text = json.dumps({k: v for k, v in doc.items() if k not in MACHINE[path]})
        if path == "/api/play/challenge":   # the workspace is a screen of the local app: the copy has none to carry a challenge to
            for item in doc["challenges"]:
                item["links"].pop("workspace", None)
            text = json.dumps(doc)
        put(out / (path.strip("/") + ".json"), rewrite(text))
    put(out / "api" / "object-trial.json", rewrite(json.dumps(protocols, ensure_ascii=False)))
    # The challenge list asks for the last local job. Published pages have none.
    put(out / "api" / "codex-play.json", '{"job":null}')
    if with_manual and MANUAL.is_file():
        manual(out, count)
    put(out / "404.html", NOT_FOUND.replace("__BASE__", base))
    put(out / ".nojekyll", "")
    return count


def serve(out: Path, base: str, port: int) -> None:
    """Serve the copy the way a static host does: folders open their index.html, .gz files arrive packed."""
    base = "/" + base.strip("/") if base.strip("/") else ""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            pass

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            inside = path == base or path.startswith(base + "/")
            target = (out / path[len(base):].lstrip("/")).resolve() if inside else None
            if target is None or (target != out.resolve() and out.resolve() not in target.parents):
                return self.miss()
            if target.is_dir():
                if not path.endswith("/"):
                    self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                    self.send_header("Location", path + "/" + ("?" + parsed.query if parsed.query else ""))
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                target = target / "index.html"
            if not target.is_file():
                return self.miss()
            self.send(target)

        def miss(self) -> None:
            self.send(out / "404.html", HTTPStatus.NOT_FOUND)

        def send(self, target: Path, status: int = 200) -> None:
            mime, packed = mimetypes.guess_type(str(target))
            size = target.stat().st_size
            start, end = 0, size - 1
            spec = self.headers.get("Range") or ""
            if status == 200 and spec.startswith("bytes=") and size:   # a video element seeks with byte ranges
                first, _, last = spec[6:].split(",")[0].strip().partition("-")
                try:
                    start, end = (int(first), min(int(last), size - 1) if last else size - 1) if first else (max(0, size - int(last)), size - 1)
                    status = 206 if start <= end else 200
                except ValueError:
                    pass
                if status != 206:
                    start, end = 0, size - 1
            with target.open("rb") as fh:
                fh.seek(start)
                data = fh.read(end - start + 1)
            self.send_response(status)
            self.send_header("Content-Type", "application/gzip" if packed else mime or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        do_HEAD = do_GET

    print(f"Serving {out} at http://127.0.0.1:{port}{base}/   (Ctrl-C stops it)", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a static copy of the Studio screens.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "pages", help="Where the copy is written. The folder is replaced")
    parser.add_argument("--base", default="", help="The path the host serves the copy under, for example /CyberStudio. Empty for the root of a host")
    parser.add_argument("--link", action="store_true", help="Hard-link the files that need no change instead of copying them")
    parser.add_argument("--serve", type=int, metavar="PORT", help="Serve the copy on this port after building it")
    parser.add_argument("--events", default=os.environ.get("CYBERSTUDIO_EVENTS_URL", ""), metavar="URL",
                        help="The address the first screen sends its events to (see packaging/events-worker). Empty: the copy sends nothing")
    parser.add_argument("--media", default=os.environ.get("CYBERSTUDIO_MEDIA_URL", ""), metavar="URL",
                        help=f"The address the files that Git LFS holds are read from. Empty: {MEDIA}")
    parser.add_argument("--no-manual", action="store_true", help="Leave the manual out of the copy")
    args = parser.parse_args()
    count = build(args.out, args.base, args.link, args.events, not args.no_manual, args.media)
    print(f"{count['screens']} screens, {count['manual']} pages of the manual and {count['files']} files, {count['bytes'] / 1e6:.0f} MB, in {args.out}"
          + (f"; {count['apart']} files that Git LFS holds are left out" if count["apart"] else ""))
    if args.serve:
        serve(args.out, args.base, args.serve)


if __name__ == "__main__":
    main()
