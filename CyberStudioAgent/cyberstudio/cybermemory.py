"""
CyberMemory: what the flow keeps after an episode has gone through it.

Two kinds of deposit live under `cyberstudio/memory/`:

  skills/<id>/skill.json   one hand and one object. Either trained weights, or a mechanics module: the contact plan,
                           the pinch geometry, the forces and the reference the hand followed. A skill records what
                           it was checked against and which gates it passed, so a failed attempt is kept as a failure.
  chains/<id>.json         one episode through the whole flow: what each step decided, the numbers behind it,
                           and the rules that came out of it. A chain of kind `sop` is a procedure instead: what an
                           agent summarized from the corrections people gave, step by step (when, judge, change,
                           accept), each with the correction behind it.

Standard library only. `tools/pipeline/deposit.py` writes these files; the pages and `/api/memory` read them.
"""

import json
from pathlib import Path
from typing import Any, Dict, List

from cyberstudio.skillpack import EVIDENCE_LEVELS, sha256_file

MEMORY_ROOT = Path(__file__).resolve().parent / "memory"
SKILL_SCHEMA = "cyberstudio.memory.skill/v1"
CHAIN_SCHEMA = "cyberstudio.memory.chain/v1"
SKILL_KINDS = ("weights", "mechanics_module")
OUTCOMES = ("success", "partial", "failure")
STAGES = ("data", "scribe", "mimic", "physics", "memory")
SOP_PARTS = {"sop": ("when", "check", "do", "accept"), "case": ("where", "saw", "before", "after", "note")}


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_skill(doc: Dict[str, Any], folder: Path = None) -> List[str]:
    """Problems with a skill deposit. Empty when it is fine."""
    if doc.get("schema") != SKILL_SCHEMA:
        return [f"'schema' must be '{SKILL_SCHEMA}'"]
    problems = []
    for key in ("id", "name", "kind", "embodiment", "object", "source", "evidence", "outcome", "gates", "contact"):
        if key not in doc:
            problems.append(f"'{key}' is missing")
    if problems:
        return problems
    if not _text(doc["name"]):
        problems.append("'name' needs a text")
    if doc["kind"] not in SKILL_KINDS:
        problems.append(f"'kind' must be one of {SKILL_KINDS}")
    if doc["evidence"] not in EVIDENCE_LEVELS:
        problems.append(f"'evidence' must be one of {tuple(EVIDENCE_LEVELS)}")
    if doc["outcome"] not in OUTCOMES:
        problems.append(f"'outcome' must be one of {OUTCOMES}")
    if not all(isinstance(v, bool) for v in doc["gates"].values()):
        problems.append("every gate is true or false")
    if doc["outcome"] == "success" and not all(doc["gates"].values()):
        problems.append("a skill with a failed gate cannot be recorded as a success")
    if doc["kind"] == "weights" and not doc.get("weights"):
        problems.append("a 'weights' skill names its weights file")
    if doc["kind"] == "mechanics_module" and not doc.get("mechanics"):
        problems.append("a 'mechanics_module' skill carries its mechanics")
    ref = doc.get("reference")
    if ref and folder is not None:
        target = folder / ref["path"]
        if not target.is_file():
            problems.append(f"reference file {ref['path']} is missing")
        elif ref.get("sha256") and sha256_file(target) != ref["sha256"]:
            problems.append(f"reference file {ref['path']} does not match its recorded hash")
    return problems


def validate_chain(doc: Dict[str, Any]) -> List[str]:
    """Problems with a chain record. Empty when it is fine."""
    if doc.get("schema") != CHAIN_SCHEMA:
        return [f"'schema' must be '{CHAIN_SCHEMA}'"]
    problems = []
    for key in ("id", "title", "episode", "outcome", "steps", "rules"):
        if key not in doc:
            problems.append(f"'{key}' is missing")
    if problems:
        return problems
    if doc["outcome"] not in OUTCOMES:
        problems.append(f"'outcome' must be one of {OUTCOMES}")
    for i, step in enumerate(doc["steps"], 1):
        if step.get("stage") not in STAGES:
            problems.append(f"step {i}: 'stage' must be one of {STAGES}")
        if step.get("status") not in ("ok", "warn", "fail", "not_run"):
            problems.append(f"step {i}: 'status' must be ok, warn, fail or not_run")
        for key in ("what", "decision"):
            if not _text(step.get(key)):
                problems.append(f"step {i}: '{key}' needs a text")
        for part, keys in SOP_PARTS.items() if doc.get("kind") == "sop" else ():
            problems += [f"step {i}: '{part}.{key}' needs a text" for key in keys if not _text((step.get(part) or {}).get(key))]
    known = {step.get("n") for step in doc["steps"]}
    for rule in doc["rules"]:
        if not (_text(rule.get("when")) and _text(rule.get("then"))):
            problems.append(f"rule {rule.get('id')}: needs 'when' and 'then'")
        if rule.get("from_step") not in known:
            problems.append(f"rule {rule.get('id')}: 'from_step' names no step of this chain")
    return problems


def index() -> Dict[str, Any]:
    """Everything deposited so far. A file that does not validate is listed under `problems`, not returned as memory."""
    skills, chains, problems = [], [], []
    for manifest in sorted(MEMORY_ROOT.glob("skills/*/skill.json")):
        try:
            doc = json.loads(manifest.read_text(encoding="utf-8"))
            found = validate_skill(doc, manifest.parent)
        except (OSError, ValueError) as exc:
            found = [str(exc)]
        if found:
            problems.append({"file": str(manifest.relative_to(MEMORY_ROOT)), "problems": found})
        else:
            skills.append(doc)
    for path in sorted(MEMORY_ROOT.glob("chains/*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            found = validate_chain(doc)
        except (OSError, ValueError) as exc:
            found = [str(exc)]
        if found:
            problems.append({"file": str(path.relative_to(MEMORY_ROOT)), "problems": found})
        else:
            chains.append(doc)
    return {"skills": skills, "chains": chains, "problems": problems,
            "schemas": {"skill": SKILL_SCHEMA, "chain": CHAIN_SCHEMA}, "outcomes": list(OUTCOMES)}
