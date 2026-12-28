"""Serve one sealed replay and the left camera on loopback, with MP4 seeking."""

import hashlib
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .cyberhand import review_model
from .paths import PACKAGE, checked


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def replay_paths(folder):
    """The only served trial files are explicitly listed, hash-bound display data."""
    if folder.is_symlink():
        raise ValueError("Expected a local review directory")
    folder = folder.resolve()
    ready = json.loads(checked("ready.json", folder).read_bytes())
    ledger = ready["files"]
    index_bytes = checked("index.json", folder).read_bytes()
    if hashlib.sha256(index_bytes).hexdigest() != ledger["index.json"]:
        raise ValueError("Changed review index")
    index = json.loads(index_bytes)
    model = index.get("handModel") or {}
    scenes = model.get("scenesSha256", "") if isinstance(model, dict) else ""
    if (
        not isinstance(scenes, str)
        or not re.fullmatch(r"[0-9a-f]{64}", scenes)
        or model != review_model(scenes, model.get("robotSha256"))
    ):
        raise ValueError("Expected an Apollo CyberHand replay")
    tracks = {entry["track"] for entry in index["entries"]}
    if not (
        index["schema"] == "f501_observed_review_v1"
        and index["receipt"] == ready["receipt"]
        and len(tracks) == len(index["entries"]) == index["counts"]["n"] == 22
        and all(re.fullmatch(r"[0-9]{2}_[a-zA-Z0-9_]+", name) for name in tracks)
    ):
        raise ValueError("Invalid F501 review index")
    names = {"index.json"} | {t + ext for t in tracks for ext in (".json", ".bin")}
    if names != ledger.keys():
        raise ValueError("Unexpected review files")
    return {"/replay/" + name: (checked(name, folder), ledger[name]) for name in names}


def byte_range(value, size):
    """Return inclusive endpoints of a single HTTP range."""
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or not any(match.groups()):
        raise ValueError("Invalid byte range")
    a, b = match.groups()
    first = int(a) if a else max(0, size - int(b))
    last = min(int(b), size - 1) if a and b else size - 1
    if first > last:
        raise ValueError("Unsatisfiable byte range")
    return first, last


MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".mp4": "video/mp4",
    ".json": "application/json",
    ".bin": "application/octet-stream",
}


def handler(routes, video):
    revision = routes["/replay/index.json"][1]

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_resource(head=True)

        def do_GET(self):
            try:
                self.send_resource(head=False)
            except (ConnectionResetError, BrokenPipeError):
                # A browser can cancel the previous byte range on seek.
                pass

        def send_resource(self, head):
            route = urlsplit(self.path).path
            if route == "/left.mp4":
                self.send_video(head)
                return
            if route not in routes:
                self.send_error(404)
                return
            path, expected = routes[route]
            if path.is_symlink() or not path.is_file():
                self.send_error(404)
                return
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                self.send_error(409, "Changed replay file")
                return
            self.send_response(200)
            self.send_header("Content-Type", MIME[path.suffix])
            self.send_header("X-F501-Index", revision)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
            )
            self.end_headers()
            if not head:
                self.wfile.write(data)

        def send_video(self, head):
            if video.is_symlink() or not video.is_file():
                self.send_error(404)
                return
            size = video.stat().st_size
            requested = self.headers.get("Range")
            if requested is not None:
                try:
                    first, last = byte_range(requested, size)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            else:
                first, last = 0, size - 1
                self.send_response(200)
            length = last + 1 - first
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", MIME[".mp4"])
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if head:
                return
            with video.open("rb") as stream:
                stream.seek(first)
                while length:
                    data = stream.read(min(262144, length))
                    if not data:
                        break
                    self.wfile.write(data)
                    length -= len(data)

    return Handler


def serve(folder, port):
    routes = replay_paths(folder)
    ui = PACKAGE / "web"
    # In a checkout tools/ sits next to cyberstudio/. In a wheel both
    # Python packages share the same parent directory.
    root = PACKAGE.parent
    if root.name == "tools":
        root = root.parent
    bundle = root / "cyberstudio/web/assets/three.bundle.js"
    for route, path in [
        ("/", ui / "index.html"),
        ("/view.css", ui / "view.css"),
        ("/view.js", ui / "view.js"),
        ("/three.js", bundle),
    ]:
        routes[route] = (path, digest(path))
    media = json.loads(checked("media/media.json").read_bytes())
    video = checked("media/left.mp4")
    if digest(video) != media["hashes"]["left.mp4"]:
        raise ValueError("Changed video")
    with ThreadingHTTPServer(("127.0.0.1", port), handler(routes, video)) as http:
        print(f"Replay http://127.0.0.1:{http.server_port}/", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
