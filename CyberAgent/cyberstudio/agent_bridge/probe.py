"""
Which AI apps a session can be started of on this machine, asked without a model request.

The answer is read from the program itself: it is started the way a task would start it, up to an empty thread,
and what it reports is checked. It is kept for a short while, and asked again when the program, its login or its
configuration changed.

Standard library only.
"""

import os
import threading
import time
from typing import Any, Dict, List

from .adapters import codex

KEEP_S = 300.0
_LOCK = threading.Lock()
_KEPT: Dict[str, Any] = {}


def _stamp() -> tuple:
    """What a kept answer depends on: the program and the files of its login and its configuration."""
    out: List[Any] = [codex.binary()]
    for name in ("auth.json", "config.toml"):
        try:
            st = (codex.home() / name).stat()
            out += [st.st_mtime_ns, st.st_size]
        except OSError:
            out.append(None)
    return tuple(out)


def target(fresh: bool = False) -> Dict[str, Any]:
    """Whether a session of Codex can be started here, and why not when it cannot."""
    if os.environ.get("CYBERSTUDIO_AGENTS", "").strip().lower() in ("off", "0", "no"):
        return {"id": codex.ID, "alias": codex.NAME, "available": False, "reason_code": "off", "reason": "Starting AI apps is switched off for this program.",
                "version": None, "tested_versions": list(codex.TESTED), "account": None, "model": None, "isolation": None}
    stamp, now = _stamp(), time.time()
    with _LOCK:
        kept = _KEPT.get(codex.ID)
        if not fresh and kept and kept["stamp"] == stamp and now - kept["at"] < KEEP_S:
            return dict(kept["doc"])
        doc = codex.probe()
        _KEPT[codex.ID] = {"stamp": stamp, "at": now, "doc": doc}
        return dict(doc)


def forget() -> None:
    with _LOCK:
        _KEPT.clear()
