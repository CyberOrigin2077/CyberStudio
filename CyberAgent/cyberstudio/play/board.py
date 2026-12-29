"""
The board of a physics level: policies as data, each scored again by this machine on starts nobody chose.

The mechanics are those of the arena (`arena.py`): the environment scores, the seed comes from the entry, the same
policy is listed once, and author and model are shown as declared. What differs is the evidence: every row here
is a physics rollout, re-run when the board is built and kept on disk until the level or its code changes.

Reading the entries needs the standard library only. Scoring them needs numpy and mujoco.
"""

import hashlib
import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..certs import agent_block
from ..paths import HOME
from . import policy as policies
from .level import DEFAULT_LEVEL, EVIDENCE, Level, PlayError, load_level, physics_ready

ENTRY_SCHEMA = "cyberstudio.play-entry/v1"

RULES = [
    {"id": "environment-scores",
     "text": "The environment scores, not the submitter. Every row is the policy of the entry played again on this machine. A score written in an entry file is never used."},
    {"id": "seed-from-content",
     "text": "Nobody picks the starts. They are drawn from a seed derived from the level and the policy, so the same policy always gets the same starts."},
    {"id": "data-only",
     "text": "An entry carries its policy as data. Nothing in an entry is executed."},
    {"id": "listed-once",
     "text": "The same policy is listed once. A second entry with an identical policy is refused, whoever submits it."},
    {"id": "noise-is-a-tie",
     "text": "A gap smaller than the sampling noise is a tie. Each row shows its 95% noise band."},
    {"id": "attribution-is-declared",
     "text": "Author and directing model are what the submitter declared. The board shows them as declared and does not check them."},
]

LIMITS = [
    {"text": "In simulation, on one recorded grasp of one person. A place on this board is a simulation result, and the real hand is the test that follows."},
    {"text": "This board runs on your machine and everything on it is public, so resubmitting slightly different policies can mine the noise. The public board holds its trials back: cyberstudio play board --public."},
    {"text": "Another processor or MuJoCo version can resolve a contact differently, so the same entry can score a little differently on another machine."},
]


def _text(value: Any, limit: int = 60) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:limit]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _noise_pp(successes: int, n: int) -> float:
    """95% half-width of a success rate measured on n trials, in percentage points."""
    p = min(max(successes / n, 0.5 / n), 1.0 - 0.5 / n)
    return round(196.0 * math.sqrt(p * (1.0 - p) / n), 1)


def local_entries_dir(level_id: str) -> Path:
    return HOME / "play" / level_id / "entries"


def _cache_dir(level: Level) -> Path:
    return HOME / "play" / level.id / "cache" / level.fingerprint()[:16]


def _policy(level: Level, doc: Any) -> Tuple[Dict[str, Any], str]:
    """(normalized policy, entry id). The id is the hash of the level name and the policy, so author and agent
    cannot make the same policy a second entry."""
    from . import run
    if not isinstance(doc, dict) or doc.get("schema") != ENTRY_SCHEMA:
        raise PlayError(f"Not a {ENTRY_SCHEMA} entry.")
    if str(doc.get("level") or DEFAULT_LEVEL) != level.id:
        raise PlayError(f"The entry is for level '{doc.get('level')}'.")
    policy = run.normalize(level, doc.get("policy"))
    entry_id = hashlib.sha256(f"{level.id}|{policies.sha256(policy)}".encode("utf-8")).hexdigest()[:16]
    return policy, entry_id


def starts_for(level: Level, entry_id: str) -> List[Tuple[float, float]]:
    """The starts an entry is scored on, in metres: drawn inside the box of the level from a seed nobody chooses."""
    spec = level.doc["score"]["board"]
    rng = random.Random(int(hashlib.sha256(f"starts|{level.id}|{entry_id}".encode("utf-8")).hexdigest()[:16], 16))
    box = float(spec["start_box_mm"]) / 1000.0
    return [(round(rng.uniform(-box, box), 6), round(rng.uniform(-box, box), 6)) for _ in range(int(spec["starts"]))]


def score_entry(level: Level, policy: Dict[str, Any], entry_id: str) -> Dict[str, Any]:
    """Play the entry on its own starts, or read what this machine got the last time for the same level and code."""
    from . import run
    path = _cache_dir(level) / f"{entry_id}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    got = run.evaluate(level, run._factory(level, policy), starts_m=starts_for(level, entry_id))
    score = {
        "success_rate_pct": round(100.0 * got["points"] / got["of"], 1), "successes": got["points"], "trials": got["of"],
        "noise_pp": _noise_pp(got["points"], got["of"]), "by_friction": got["by_friction"], "pad_friction": got["pad_friction"],
        "starts": len(got["starts_mm"]), "start": f"{len(got['starts_mm'])} starts drawn from the entry", "rerun": True,
        "made_with": run.made_with(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(score) + "\n", encoding="utf-8")
    return score


def make_entry(level: Level, policy: Any, author: str = "", agent: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    doc = {"schema": ENTRY_SCHEMA, "level": level.id, "policy": policy}
    normal, entry_id = _policy(level, doc)
    doc.update({
        "policy": normal, "evidence": EVIDENCE, "evidence_meaning": level.doc["evidence_meaning"],
        "author": {"name": _text(author) or "anonymous", "declared": True}, "agent": agent_block(agent),
        "entry_id": entry_id, "score": score_entry(level, normal, entry_id), "level_sha256": level.fingerprint(), "submitted_utc": _now(),
    })
    return doc


def _entry_files(level: Level) -> List[Tuple[str, Path]]:
    files = [("bundled", p) for p in sorted((level.dir / "entries").glob("*.json"))]
    local = local_entries_dir(level.id)
    if local.is_dir():
        files += [("local", p) for p in sorted(local.glob("*.json"))]
    return files


def board(level_id: Optional[str] = None) -> Dict[str, Any]:
    """The board of a level, rebuilt from the entry files: bundled baselines first, then this machine's entries."""
    level = load_level(level_id)
    ready, missing = physics_ready()
    rows: List[dict] = []
    rejected: List[dict] = []
    seen: Dict[str, str] = {}
    for source, path in _entry_files(level) if ready else []:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            policy, entry_id = _policy(level, doc)
            if entry_id in seen:
                raise PlayError(f"Same policy as {seen[entry_id]}. An entry is listed once.")
            score = score_entry(level, policy, entry_id)
        except (PlayError, OSError, ValueError) as exc:
            rejected.append({"file": path.name, "source": source, "reason": str(exc)})
            continue
        seen[entry_id] = path.name
        stated = doc.get("score") if isinstance(doc.get("score"), dict) else {}
        author = doc.get("author")
        # A direct entry might have no grid certificate. A replay link must resolve
        # to the exact submitted policy and the same version of the judge.
        from . import run as runner
        digest=policies.sha256(policy)
        key=digest[:12]
        replay=None
        if source=="local":
            try:
                cert=json.loads((runner.runs_dir(level.id)/(key+".json")).read_text())
                if cert["policy"]["sha256"]==digest and cert["level_sha256"]==level.fingerprint():
                    replay=key
            except (OSError,ValueError,KeyError,TypeError):
                pass
        elif source=="bundled":
            replay=path.stem
        rows.append({
            "run": replay,
            "entry_id": entry_id, "level": level.id, "evidence": EVIDENCE, "policy_kind": policy["kind"],
            "author": _text(author.get("name") if isinstance(author, dict) else author) or "anonymous",
            "agent": agent_block(doc.get("agent") if isinstance(doc.get("agent"), dict) else None, via=""),
            "baseline": source == "bundled", "label": _text(doc.get("label"), 120) if source == "bundled" else "",
            "submitted_utc": _text(doc.get("submitted_utc"), 20), **score,
            "stated_score_differs": "successes" in stated and stated["successes"] != score["successes"],
        })
    rows.sort(key=lambda r: (-r["success_rate_pct"], r["submitted_utc"], r["entry_id"]))
    for i, row in enumerate(rows):
        row["rank"] = i + 1
        row["tied_with_leader"] = rows[0]["success_rate_pct"] - row["success_rate_pct"] <= math.hypot(rows[0]["noise_pp"], row["noise_pp"])
    return {
        "level": {k: level.doc[k] for k in ("id", "title", "task")}, "level_sha256": level.fingerprint(),
        "evidence": EVIDENCE, "evidence_meaning": level.doc["evidence_meaning"],
        "physics_available": ready, "physics_missing": missing, "scoring": level.doc["score"]["board"]["what"],
        "rows": rows, "rejected": rejected, "entries": len(rows), "rules": RULES, "limits": LIMITS,
        "attribution_note": "Author and model are declared by the submitter and are not checked.",
    }


def add_entry(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Score an entry here, refuse it if the same policy is already listed, and put it on this machine's board."""
    level = load_level(str(doc.get("level") or DEFAULT_LEVEL) if isinstance(doc, dict) else None)
    policy, entry_id = _policy(level, doc)
    held = next((r for r in board(level.id)["rows"] if r["entry_id"] == entry_id), None)
    if held:
        raise PlayError(f"This policy is already on the board as entry {entry_id} by {held['author']}. An entry is listed once.")
    author = doc.get("author")
    stored = {
        "schema": ENTRY_SCHEMA, "level": level.id, "policy": policy, "evidence": EVIDENCE, "evidence_meaning": level.doc["evidence_meaning"],
        "author": {"name": _text(author.get("name") if isinstance(author, dict) else author) or "anonymous", "declared": True},
        "agent": agent_block(doc.get("agent") if isinstance(doc.get("agent"), dict) else None),
        "entry_id": entry_id, "score": score_entry(level, policy, entry_id), "level_sha256": level.fingerprint(),
        "submitted_utc": _text(doc.get("submitted_utc"), 20) or _now(),
    }
    folder = local_entries_dir(level.id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{entry_id}.json"
    path.write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")
    rows = board(level.id)["rows"]
    from .. import experiment_records
    experiment_records.refresh()
    row = next(r for r in rows if r["entry_id"] == entry_id)
    return {
        "entry_id": entry_id, "level": level.id, "evidence": EVIDENCE, "rank": row["rank"], "of": len(rows),
        "tied_with_leader": row["tied_with_leader"], "score": stored["score"], "author": row["author"], "agent": row["agent"],
        "file": str(path), "note": LIMITS[1]["text"],
    }


def submit(level_id: Optional[str], policy: Any, author: str = "", agent: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return add_entry(make_entry(load_level(level_id), policy, author=author, agent=agent))
