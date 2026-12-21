"""Local-only preview with byte-range support for seeking in MP4 files."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import argparse
import re
import webbrowser
from build import build, DIST


class Preview(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".mp4": "video/mp4"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def list_directory(self, path):
        self.send_error(404)

    def send_head(self):
        self.remaining = None
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if not match:
            return super().send_head()
        from pathlib import Path
        path = Path(self.translate_path(self.path))
        if not path.is_file():
            return super().send_head()
        size = path.stat().st_size
        start = int(match[1])
        end = min(size - 1, int(match[2] or size - 1))
        if start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None
        f = path.open("rb")
        f.seek(start)
        self.remaining = end - start + 1
        self.send_response(206)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(self.remaining))
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.end_headers()
        return f

    def copyfile(self, source, sink):
        try:
            if self.remaining is None:
                return super().copyfile(source, sink)
            while self.remaining:
                block = source.read(min(self.remaining, 262144))
                if not block:
                    return
                sink.write(block)
                self.remaining -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    build()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Preview) as http:
        url = f"http://127.0.0.1:{http.server_port}/"
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        http.serve_forever()
