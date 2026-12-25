"""
A challenge: one cell of a physics level as something a person can open, change and hand on.

A level scores a grid of cells. A challenge names one of them (how slippery the fingertips are and where the piece
starts), says what counts as success, which rollouts of it can be watched, and what a visitor may change. The first
screen (/try) and the play screen (/play) read the same description, so a link opens the same task on both.

A reference to a challenge is `<level>-<rung>-<start>`, with `@<version>` after it when it was made with one
version of the level. A reference this copy cannot resolve is refused with the reason. It is never replaced by
another task.

Standard library only: nothing here simulates. The rollouts a challenge lists were made when the level was made.
"""

import json
import re
from typing import Any, Dict, List, Optional

from ..paths import WEB_ROOT
from .level import DEFAULT_LEVEL, EVIDENCE, Level, PlayError, list_levels, load_level

SCHEMA = "cyberstudio.challenge/v1"
LIST_SCHEMA = "cyberstudio.challenges/v1"
VERSION_DIGITS = 12
# The copy of the screens that anyone can open. A link handed to another person points there, never at this machine.
PUBLIC_COPY = "https://cyberorigin2077.github.io/CyberStudio"
_REF = re.compile(r"^([a-z0-9]+(?:-[a-z0-9]+)*?)-(\d{1,3})-(\d{1,3})(?:@([0-9a-f]{8,64}))?$")

# The one thing a visitor may change without a new rollout: how large the circle is that the piece has to come to
# rest in. It is a standard, not an action, so the same motion is judged again and nothing is simulated.
CIRCLE_MM = {"min": 5.0, "steps": [40.0, 20.0, 10.0, 5.0]}


class Unresolved(PlayError):
    """A reference that does not name a challenge of this copy. `reason` is one of format, level, cell, version."""

    def __init__(self, message: str, reason: str, ref: str = "") -> None:
        super().__init__(message)
        self.reason, self.ref = reason, ref


def version(level: Level) -> str:
    """The version of a level a challenge belongs to: the start of the hash a certificate of that level carries."""
    return level.fingerprint()[:VERSION_DIGITS]


def kept(level: Level) -> List[Dict[str, Any]]:
    """The rollouts that were made with the level and ship with the screens."""
    try:
        return list(json.loads((WEB_ROOT / "assets" / "play" / f"{level.id}.json").read_text(encoding="utf-8"))["replays"])
    except (OSError, ValueError, KeyError):
        return []


def _runs(level: Level) -> Dict[str, Dict[str, str]]:
    runs = {"reference": {"label": "The person's grasp, copied as it is", "what": level.doc["baseline"]["what"]}}
    for example in level.doc.get("examples") or []:
        runs[example["id"]] = {"label": "The same grasp with one correction", "what": example["what"]}
    return runs


def _frames(level: Level, ref: str) -> Optional[str]:
    """Pictures of the rollouts of a challenge, for a browser that cannot draw in 3D. They are offered only when
    they were made from this version of the level."""
    target = WEB_ROOT / "assets" / "play" / "frames" / f"{ref}.json"
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return f"/assets/play/frames/{ref}.json" if doc.get("level_sha256") == level.fingerprint() else None


def judge(cell: Dict[str, Any], checks: Dict[str, Any], circle_mm: Optional[float] = None) -> Dict[str, bool]:
    """The verdict of one rollout from what was measured in it, with the circle of the level or one of your own.

    Lifting and carrying were decided by the rollout and are read as they are. Only the last check depends on the
    circle: the piece has to come to rest inside it."""
    limit = checks["placed"]["final_xy_max_m"] * 1000.0 if circle_mm is None else float(circle_mm)
    placed = cell["final_xy_mm"] <= limit and cell["final_speed_mm_s"] <= checks["placed"]["final_speed_max_m_s"] * 1000.0
    lifted, carried = bool(cell["lifted"]), bool(cell["carried"])
    return {"lifted": lifted, "carried": carried, "placed": bool(placed), "ok": bool(lifted and carried and placed)}


def describe(level: Level, rung: int, start: int) -> Dict[str, Any]:
    """One cell of the level as a challenge."""
    spec = level.doc["score"]
    if not 0 <= rung < len(spec["pad_friction"]) or not 0 <= start < len(spec["starts_mm"]):
        raise Unresolved(f"The level {level.id} has no cell with rung {rung} and start {start}: it has {len(spec['pad_friction'])} rungs and {len(spec['starts_mm'])} starts.", "cell")
    known, runs = _runs(level), []
    for item in kept(level):
        if (item["rung"], item["start"]) != (rung, start) or item["run"] not in known:
            continue
        try:
            doc = json.loads((WEB_ROOT / "assets" / "play" / item["file"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue   # a rollout that is not there is not offered
        if doc.get("pad_friction") != spec["pad_friction"][rung] or doc.get("start") != start:
            continue   # made under other conditions than the cell it is filed under
        from . import explain   # it reads this module, so it is loaded here and not at the top
        runs.append({"id": item["run"], **known[item["run"]], "replay": "/assets/play/" + item["file"], "kind": "recorded simulation",
                     "cell": doc["cell"], "verdict": judge(doc["cell"], spec["checks"]),
                     # For each check: the step at which this rollout breaks it, and what may be behind it, marked as a guess.
                     "explain": explain.by_check(level, doc["cell"], explain.series_of(doc))})
    ref = f"{level.id}-{rung}-{start}"
    full = f"{ref}@{version(level)}"
    failing = next((r["id"] for r in runs if not r["verdict"]["ok"]), None)
    passing = next((r["id"] for r in runs if r["verdict"]["ok"]), None)
    official = spec["checks"]["placed"]["final_xy_max_m"] * 1000.0
    return {
        "schema": SCHEMA, "id": ref, "version": version(level), "ref": full, "level": level.id, "level_sha256": level.fingerprint(), "parent": None,
        "question": "Can you get this piece inside the circle?", "task": level.doc["task"],
        "condition": {"rung": rung, "pad_friction": spec["pad_friction"][rung], "start": start, "start_mm": spec["starts_mm"][start],
                      "object": level.doc["object"], "recording": level.doc["recording"]},
        "success": spec["checks"],
        "adjustable": [{"id": "placed.final_xy_max_mm", "label": "Target circle", "unit": "mm", "official": official, "min": CIRCLE_MM["min"], "max": official,
                        "steps": [s for s in CIRCLE_MM["steps"] if s <= official], "kind": "standard",
                        "what": "How close to where the recording sets the piece down it has to come to rest. Changing it judges the same motion again. "
                                "Nothing is simulated again, and the score of the level does not change."}],
        "runs": runs,
        "pair": {"first": failing, "other": passing, "same": ["start", "fingertip friction", "checks", "level version"], "differs": "the policy"} if failing and passing else None,
        "gap": None if failing and passing else "This cell has no two rollouts that end differently under the same conditions, so there is no comparison to show.",
        "evidence": EVIDENCE, "evidence_meaning": level.doc["evidence_meaning"],
        "source": "Rollouts made when the level was made, on one machine. They are replayed here, not computed.",
        "frames": _frames(level, ref),
        # `public` is where the copy that anyone can open has this challenge. `public_list` is what that copy holds:
        # a page asks it before it hands out a public link, because the copy may be of another version.
        "links": {"try": f"/try?c={full}", "play": f"/play?c={full}", "workspace": f"/workspace?c={full}",
                  "public": f"{PUBLIC_COPY}/try/?c={full}", "public_list": f"{PUBLIC_COPY}/api/play/challenge.json"},
    }


def builtin(level_id: Optional[str] = None) -> Dict[str, Any]:
    """Every challenge this copy can show: the cells that ship with at least one rollout. The default is the first
    one with two rollouts that end differently."""
    level = load_level(level_id)
    cells = sorted({(item["rung"], item["start"]) for item in kept(level)})
    challenges = [c for c in (describe(level, rung, start) for rung, start in cells) if c["runs"]]
    default = next((c["id"] for c in challenges if c["pair"]), challenges[0]["id"] if challenges else None)
    return {"schema": LIST_SCHEMA, "level": level.id, "version": version(level), "level_sha256": level.fingerprint(), "default": default, "challenges": challenges,
            "note": "A challenge is one cell of the level. A link carries the version of the level; a version this copy does not have is refused, not replaced."}


def resolve(ref: str) -> Dict[str, Any]:
    """The challenge a reference names, or the reason it cannot be opened here."""
    text = str(ref or "").strip()
    m = _REF.match(text)
    if not m:
        raise Unresolved(f"{text[:80]!r} is not a challenge reference. One looks like {DEFAULT_LEVEL}-2-1 or {DEFAULT_LEVEL}-2-1@0123456789ab.", "format", text[:80])
    level_id, rung, start, made_with = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
    if level_id not in list_levels():
        raise Unresolved(f"This copy has no level named {level_id}. It has: {', '.join(list_levels())}.", "level", text)
    level = load_level(level_id)
    here = level.fingerprint()
    if made_with and not here.startswith(made_with):
        raise Unresolved(f"The link was made with version {made_with[:VERSION_DIGITS]} of the level {level_id}. This copy has version {version(level)}, "
                         "so the conditions and the scores may differ.", "version", text)
    try:
        out = describe(level, rung, start)
    except Unresolved as exc:
        raise Unresolved(str(exc), exc.reason, text)
    if not out["runs"]:
        raise Unresolved(f"The cell {out['id']} exists, and this copy holds no rollout of it. On your own machine every cell can be played: cyberstudio play.", "cell", text)
    return out
