"""Where CyberStudio keeps the files a user owns: workspaces, local tickets and local config."""

import json
import os
from pathlib import Path
from typing import Any, Dict

PACKAGE_ROOT = Path(__file__).resolve().parent
WEB_ROOT = PACKAGE_ROOT / "web"


def home() -> Path:
    """`CYBERSTUDIO_HOME`, else the source checkout this package runs from, else `~/.cyberstudio`.

    A copy installed as an agent plugin sets `CYBERSTUDIO_PLUGIN`. The client replaces that copy on every update,
    so a plugin keeps its bodies in `~/.cyberstudio`, where every client on the machine finds the same ones."""
    env = os.environ.get("CYBERSTUDIO_HOME")
    if env:
        return Path(env).expanduser().resolve()
    checkout = PACKAGE_ROOT.parent
    if not os.environ.get("CYBERSTUDIO_PLUGIN") and (checkout / "run.py").exists() and (checkout / "pyproject.toml").exists():
        return checkout
    return Path.home() / ".cyberstudio"


HOME = home()
WORKSPACES_ROOT = HOME / "workspaces"
REAL_QUEUE_ROOT = HOME / "real_eval_queue"
CONFIG_PATH = HOME / "config.json"


def load_config() -> Dict[str, Any]:
    """Local, untracked settings (for example a default report recipient). Missing file means no settings."""
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
