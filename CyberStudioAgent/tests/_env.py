"""Test setup shared by every test module. Import it before `cyberstudio`: the package reads its home folder at import."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(tempfile.mkdtemp(prefix="cyberstudio-test-"))
os.environ["CYBERSTUDIO_HOME"] = str(HOME)
os.environ.pop("CYBERSTUDIO_FEISHU_USER_ID", None)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def child_env(home: Path = HOME, **extra) -> dict:
    env = dict(os.environ, CYBERSTUDIO_HOME=str(home), PYTHONPATH=str(ROOT))
    env.pop("CYBERSTUDIO_FEISHU_USER_ID", None)
    env.update(extra)
    return env


def cli(*args, home: Path = HOME, **extra) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "cyberstudio", *args], cwd=ROOT, env=child_env(home, **extra),
                          capture_output=True, text=True, timeout=180)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_json(url: str, payload=None, data: bytes = None, content_type: str = "application/json"):
    body = data if data is not None else (json.dumps(payload).encode() if payload is not None else None)
    req = urllib.request.Request(url, data=body, headers={"Content-Type": content_type} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        with exc:
            text = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(text)
        except json.JSONDecodeError:
            return exc.code, {"raw": text}


def wait_http(url: str, seconds: float = 20.0) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f"{url} did not come up")


def find_key(obj, key):
    """First value stored under `key` anywhere in a nested JSON value."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        obj = list(obj.values())
    if isinstance(obj, list):
        for item in obj:
            found = find_key(item, key)
            if found is not None:
                return found
    return None
