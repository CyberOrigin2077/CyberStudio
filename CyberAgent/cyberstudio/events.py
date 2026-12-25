"""
What a visitor did on the first screen, kept as a short list of named events.

Five things are counted: the first choice a visitor makes, a result they saw, another try, a link they copied, and
a link someone else opened and changed. The local app also counts a task with a budget: started, stopped, ended, kept. An event is a name and a few values from fixed lists: which challenge, which
run, which circle. It never holds what a person typed, an address, a path on disk or a prompt, and a field this
module does not know is dropped before anything is written.

The local app writes the events to one file in its home folder and sends them nowhere. `GET /api/events` reads the
file back as counts. The static copy has no program behind it: it keeps events in the page, unless it was built
with the address of a receiver (see packaging/events-worker).

Standard library only.
"""

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .paths import home

SCHEMA = "cyberstudio.events/v1"
FILE = "events.jsonl"
MAX_BYTES = 2 << 20

# The names, in the order a visit goes through them.
NAMES = ("first_choice", "result_viewed", "retry", "share", "relay_open", "relay_change", "resume", "restart",
         "task_start", "task_stop", "task_result", "task_keep")
WHAT = {
    "first_choice": "The first thing a visitor changed: another grip, or the circle.",
    "result_viewed": "A verdict was on the page. `after` says what led to it; `auto` is the run that plays by itself.",
    "retry": "A change after the first one.",
    "share": "A link to the challenge was copied.",
    "relay_open": "The page was opened from a copied link.",
    "relay_change": "A visitor who came from a link changed something: the challenge was taken up.",
    "resume": "A returning visitor went on from the last state kept in the browser.",
    "restart": "A returning visitor started over.",
    "task_start": "A task with a budget was allowed and started from the page.",
    "task_stop": "A task ended because it was stopped by hand.",
    "task_result": "A task ended by itself. `exit` says how: the goal was met, the candidates or the budget ran out, or it failed to run.",
    "task_keep": "The version a task found was kept.",
}
_ONE_OF = {
    "name": NAMES,
    "page": ("try", "play", "workspace"),
    "verdict": ("pass", "fail", "pending"),
    "after": ("auto", "grip", "standard", "link", "resume"),
    "source": ("recorded", "computed", "pictures"),
    "mode": ("static", "local"),
    "exit": ("goal_reached", "already_met", "candidates_tried", "budget_reached", "stopped", "error"),
}
_LIKE = {
    "challenge": re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*-\d{1,3}-\d{1,3}$"),
    "version": re.compile(r"^[0-9a-f]{8,64}$"),
    "run": re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"),
    "session": re.compile(r"^[0-9a-f]{16}$"),
    "visitor": re.compile(r"^[0-9a-f]{16}$"),
}
FIELDS = tuple(_ONE_OF) + tuple(_LIKE) + ("circle_mm", "relay")


def clean(payload: Any) -> Dict[str, Any]:
    """The event in `payload` with only the fields and the values this module knows. Anything else is dropped.

    Raises ValueError when the payload names no known event."""
    if not isinstance(payload, dict) or payload.get("name") not in NAMES:
        raise ValueError("An event needs a name, one of: " + ", ".join(NAMES) + ".")
    out: Dict[str, Any] = {}
    for key, allowed in _ONE_OF.items():
        if payload.get(key) in allowed:
            out[key] = payload[key]
    for key, shape in _LIKE.items():
        value = payload.get(key)
        if isinstance(value, str) and shape.match(value):
            out[key] = value
    circle = payload.get("circle_mm")
    if isinstance(circle, (int, float)) and not isinstance(circle, bool) and 0 < circle <= 1000:
        out["circle_mm"] = round(float(circle), 1)
    if isinstance(payload.get("relay"), bool):
        out["relay"] = payload["relay"]
    return out


def path(root: Optional[Path] = None) -> Path:
    return (root or home()) / FILE


def record(payload: Any, root: Optional[Path] = None) -> Dict[str, Any]:
    """Write one event to the file of this machine and return it as it was written."""
    event = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **clean(payload)}
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > MAX_BYTES:   # the file stays small: the older half goes
        lines = target.read_text(encoding="utf-8").splitlines()
        target.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, sort_keys=True) + "\n")
    return event


def read(root: Optional[Path] = None) -> List[Dict[str, Any]]:
    try:
        lines = path(root).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("name") in NAMES:
            out.append(doc)
    return out


def _rate(part: int, whole: int) -> Optional[float]:
    return round(part / whole, 3) if whole else None


def summary(root: Optional[Path] = None, last: int = 40) -> Dict[str, Any]:
    """The events of this machine as counts, with the three rates the first screen is judged by.

    A rate counts sessions (one tab, from opening to closing), not people: nothing here identifies a person."""
    events = read(root)
    by: Dict[str, List[Dict[str, Any]]] = {}
    for event in events:
        by.setdefault(event.get("session") or "", []).append(event)
    has = lambda items, name, **want: any(e["name"] == name and all(e.get(k) == v for k, v in want.items()) for e in items)
    acted = lambda items: any(e["name"] == "result_viewed" and e.get("after") in ("grip", "standard") for e in items)
    watched = [s for s in by.values() if has(s, "result_viewed")]
    opened = [s for s in by.values() if has(s, "relay_open")]
    return {
        "schema": SCHEMA, "file": str(path(root)), "events": len(events), "sessions": len(by),
        "counts": {name: sum(1 for e in events if e["name"] == name) for name in NAMES},
        "rates": {
            "first_choice": {"value": _rate(sum(1 for s in by.values() if has(s, "first_choice") and acted(s)), len(by)),
                             "what": "Sessions with a change of their own and its result on the page, out of all sessions. The run that plays by itself does not count."},
            "retry": {"value": _rate(sum(1 for s in watched if has(s, "retry")), len(watched)),
                      "what": "Sessions with a second change, out of the sessions that saw a result."},
            "relay": {"value": _rate(sum(1 for s in opened if has(s, "relay_change")), len(opened)),
                      "what": "Sessions that came from a copied link and changed something, out of the sessions that came from a link."},
        },
        "names": WHAT, "fields": list(FIELDS), "last": events[-last:],
        "note": "Kept in a file on this machine and sent nowhere. An event holds no text a person typed, no address and no path.",
    }
