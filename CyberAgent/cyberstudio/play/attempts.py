"""
The index of one task: every attempt at a physics level on this machine, and which version is kept.

The page, an agent over MCP, the command line and a task with a budget all score policies with the same code. Each
score is written here as one attempt, so that any of them can find it again: where it came from, under which
conditions, with which policy, what the report says, how to watch it, and which body it belongs to, if any. An
attempt needs no body and no account.

A challenge also has one kept version: the policy a person decided to go on with. Keeping a new one never deletes
the old one, so the step can be taken back.

The index is one file of lines that is only ever added to. Standard library only: nothing here simulates.
"""

import json
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..certs import agent_block
from ..paths import HOME
from . import challenge as challenges
from .level import Level, PlayError

SCHEMA = "cyberstudio.attempts/v1"
FILE = "attempts.jsonl"
ROLES = ("single", "baseline", "recheck")
# The version a challenge has before anyone keeps another: the person's grasp, copied as it is.
ORIGINAL = "reference"
_BODY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")
_RUN = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
_ID = re.compile(r"^a-[0-9a-f]{10}$")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def path(level_id: str) -> Path:
    return HOME / "play" / level_id / FILE


def body_name(body: Any) -> Optional[str]:
    """The body an attempt belongs to, or None for an attempt that belongs to none. The name is kept as text: no
    body is made or changed for it."""
    text = str(body or "").strip()
    if not text:
        return None
    if not _BODY.match(text):
        raise PlayError("A body name is up to 40 letters, digits, spaces, dots, dashes or underscores.")
    return text


def where(level: Level, ref: Any) -> Dict[str, Any]:
    """The cell of the level a challenge reference names. Unlike `challenge.resolve` this takes any cell of the
    level, also one that ships with no rollout: a cell with nothing to watch can still be played."""
    text = str(ref or "").strip()
    m = challenges._REF.match(text)
    if not m or m.group(1) != level.id:
        raise challenges.Unresolved(f"{text[:80]!r} is not a challenge of the level {level.id}. One looks like {level.id}-2-1.", "format", text[:80])
    rung, start, made_with = int(m.group(2)), int(m.group(3)), m.group(4)
    if made_with and not level.fingerprint().startswith(made_with):
        raise challenges.Unresolved(f"The reference was made with version {made_with[:challenges.VERSION_DIGITS]} of the level {level.id}. This copy has version "
                                    f"{challenges.version(level)}, so the conditions and the scores may differ.", "version", text)
    spec = level.doc["score"]
    if not 0 <= rung < len(spec["pad_friction"]) or not 0 <= start < len(spec["starts_mm"]):
        raise challenges.Unresolved(f"The level {level.id} has no cell with rung {rung} and start {start}.", "cell", text)
    cid = f"{level.id}-{rung}-{start}"
    return {"id": cid, "ref": f"{cid}@{challenges.version(level)}", "rung": rung, "start": start,
            "pad_friction": spec["pad_friction"][rung], "start_mm": spec["starts_mm"][start]}


def cell_of(score: Dict[str, Any], at: Dict[str, Any]) -> Dict[str, Any]:
    """What one cell of a score measured."""
    return next(c for c in score["cells"] if c["pad_friction"] == at["pad_friction"] and c["start"] == at["start"])


def run_id(level: Level, name: Any) -> str:
    """The id a score of this version gets: the start of the hash of its policy. `name` is what `run.policy_of`
    takes. Nothing is simulated."""
    from . import policy as policies
    from . import run as play_run
    doc = play_run.policy_of(level, name)
    return policies.sha256(play_run.normalize(level, doc if doc is not None else policies.zero(level.doc["control"]["joints"])))[:12]


def _append(level_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
    target = path(level_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:   # one short line per write: two programs can add to the file
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def _rows(level_id: str) -> List[Dict[str, Any]]:
    try:
        lines = path(level_id).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue   # a line cut short by a crash is skipped; the others stand
        if isinstance(row, dict) and row.get("type") in ("attempt", "keep", "undo"):
            out.append(row)
    return out


def record(level: Level, got: Dict[str, Any], source: Optional[Dict[str, Any]] = None, challenge: Any = None, body: Any = None,
           task: Optional[str] = None, role: str = "single", parent: Optional[str] = None) -> Dict[str, Any]:
    """Write one attempt to the index. `got` is what `run.play` returned for it."""
    score, cert = got["score"], got["certificate"]
    at = where(level, challenge) if challenge else None
    policy = cert["policy"]
    doc = policy.get("document") or {}
    run = got["run"]
    row = {
        "type": "attempt", "id": "a-" + secrets.token_hex(5), "t": _now(), "level": level.id, "level_sha256": cert["level_sha256"],
        "challenge": at["id"] if at else None,
        # The conditions: the whole grid of the level is always played; a challenge names the one cell that was asked about.
        "condition": {"grid": [len(score["pad_friction"]), len(score["starts_mm"])],
                      **({k: at[k] for k in ("rung", "start", "pad_friction", "start_mm")} if at else {})},
        "source": agent_block(source), "role": role if role in ROLES else "single", "task": task, "parent": parent, "body": body_name(body),
        "policy": {"run": run, "sha256": policy["sha256"], "form": policy.get("form", "data"), "kind": doc.get("kind") or "python",
                   "note": str(doc.get("note") or policy.get("file") or "")[:120]},
        "report": {"points": score["points"], "of": score["of"], "by_friction": score["by_friction"], "evidence": cert["evidence"],
                   "certificate": f"play/{level.id}/runs/{run}.json" if got.get("file") else None,
                   "cell": cell_of(score, at) if at else None},
        "replay": {"page": f"/play?run={run}" + (f"&c={at['ref']}" if at else ""),
                   "data": f"/api/play/replay?run={run}&rung={at['rung']}&start={at['start']}" if at else f"/api/play/replay?run={run}"},
    }
    return _append(level.id, row)


def attempts(level: Level, challenge: Any = None, body: Any = None, task: Optional[str] = None, limit: int = 40) -> List[Dict[str, Any]]:
    """The attempts kept for a level, newest first. `challenge`, `body` and `task` each narrow the list."""
    cid = where(level, challenge)["id"] if challenge else None
    who = body_name(body)
    out = [r for r in _rows(level.id) if r["type"] == "attempt" and (cid is None or r.get("challenge") == cid)
           and (who is None or r.get("body") == who) and (task is None or r.get("task") == task)]
    return out[::-1][:max(1, int(limit))]


def get(level: Level, attempt_id: str) -> Dict[str, Any]:
    if not _ID.match(str(attempt_id or "")):
        raise PlayError("An attempt id looks like a-0123456789.")
    found = next((r for r in _rows(level.id) if r["type"] == "attempt" and r["id"] == attempt_id), None)
    if not found:
        raise PlayError(f"No attempt {attempt_id} on this machine.")
    return found


# -- the version that is kept ----------------------------------------------------------------------------------------
def _history(level: Level, cid: str, who: Optional[str]) -> List[Dict[str, Any]]:
    """The versions kept for a challenge, oldest first, after every step back was taken."""
    stack: List[Dict[str, Any]] = []
    for row in _rows(level.id):
        if row.get("challenge") != cid or row.get("body") != who:
            continue
        if row["type"] == "keep":
            stack.append(row)
        elif row["type"] == "undo" and stack:
            stack.pop()
    return stack


def kept(level: Level, challenge: Any, body: Any = None) -> Dict[str, Any]:
    """The version of a challenge that is kept now, and the one a step back would return to."""
    at, who = where(level, challenge), body_name(body)
    stack = _history(level, at["id"], who)
    return {"challenge": at["id"], "body": who, "run": stack[-1]["run"] if stack else ORIGINAL, "since": stack[-1]["t"] if stack else None,
            "original": not stack, "previous": (stack[-2]["run"] if len(stack) > 1 else ORIGINAL) if stack else None, "depth": len(stack)}


def keep(level: Level, challenge: Any, run: str, body: Any = None, source: Optional[Dict[str, Any]] = None, task: Optional[str] = None) -> Dict[str, Any]:
    """Keep a run as the version of a challenge. The run has to be one this machine can play again."""
    from . import run as play_run
    at, who = where(level, challenge), body_name(body)
    run = str(run or "")
    if not _RUN.match(run):
        raise PlayError("A run is named by its id, or by the name of an entry that ships with the level.")
    play_run.policy_of(level, run)   # raises when this machine holds no such run
    if kept(level, at["id"], who)["run"] == run:
        return {**kept(level, at["id"], who), "changed": False}
    _append(level.id, {"type": "keep", "t": _now(), "level": level.id, "challenge": at["id"], "body": who, "run": run, "task": task, "source": agent_block(source)})
    return {**kept(level, at["id"], who), "changed": True}


def undo(level: Level, challenge: Any, body: Any = None, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Go back to the version that was kept before the current one. Nothing is deleted: the newer run stays in the
    index and can be kept again."""
    at, who = where(level, challenge), body_name(body)
    now = kept(level, at["id"], who)
    if now["original"]:
        return {**now, "changed": False, "left": None}
    _append(level.id, {"type": "undo", "t": _now(), "level": level.id, "challenge": at["id"], "body": who, "left": now["run"], "source": agent_block(source)})
    return {**kept(level, at["id"], who), "changed": True, "left": now["run"]}


def index(level: Level, challenge: Any = None, body: Any = None, limit: int = 40) -> Dict[str, Any]:
    """What the page and an agent read: the attempts, newest first, the best of them, and the kept version."""
    rows = attempts(level, challenge, body, limit=limit)
    here = level.fingerprint()
    for row in rows:
        row["same_level"] = row.get("level_sha256") == here
    best = max((r for r in rows if r["same_level"]), key=lambda r: r["report"]["points"], default=None)
    return {
        "schema": SCHEMA, "level": level.id, "level_sha256": here, "challenge": where(level, challenge)["id"] if challenge else None,
        "body": body_name(body), "attempts": rows, "best": best["id"] if best else None,
        "kept": kept(level, challenge, body) if challenge else None,
        "note": "Every score made on this machine, by the page, an agent or the command line. Kept in one file here and sent nowhere.",
    }


def scored(level: Level, policy: Any = None, source: Optional[Dict[str, Any]] = None, **about: Any) -> Dict[str, Any]:
    """Score one policy written as data, write its certificate, and write the attempt to the index."""
    from . import run as play_run
    if about.get("challenge"):
        where(level, about["challenge"])   # a reference that names no cell is refused before anything is simulated
    body_name(about.get("body"))
    got = play_run.play(level, policy, agent=source)
    got["attempt"] = record(level, got, source=source, **about)
    if (source or {}).get('via')!='codex-app-server':
        from .. import experiment_records
        experiment_records.refresh()
    return got
