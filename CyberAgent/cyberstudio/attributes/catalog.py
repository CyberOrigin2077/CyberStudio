"""
The matrix that ships with the package, and what can be said about it without running anything.
Standard library only: the screen and `cyberstudio attributes` read it on a machine without numpy or mujoco.
"""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..paths import WEB_ROOT
from ..play.level import PlayError, install_command, load_level, physics_ready
from . import spec

ASSETS = WEB_ROOT / "assets" / "attributes"
DOC = ASSETS / "pick.json"
DATA = WEB_ROOT / "assets" / "physics" / "live" / "data"
REBUILD = "python tools/attributes/build.py"
NAMES = {
    "bottle": "Bottle", "bottle-cap": "Bottle cap", "box-container": "Box", "box-lid": "Box lid",
    "key-blade_a": "Key blade", "key-wire_ring": "Key ring", "onset-basin": "Basin", "onset-flask": "Flask",
    "onset-closure": "Closure", "onset-protector": "Protector", "onset-tube": "Tube", "plate": "Plate",
    "pour-tray": "Tray", "pour-dispenser": "Dispenser", "scoop-ladle": "Ladle", "spatula": "Spatula",
}
# What a number of the matrix does not show. Each entry: the short claim, then what it means.
LIMITS = [
    ["In simulation.", "The same picks on a real hand are the step that follows."],
    ["Servo gains are placeholders.", "The fingers close to a position, not to a force. Grip forces of tens of newtons on objects of a few grams are a sign of that."],
    ["Pad friction stands in for the whole hand.", "It is swept over four values, not measured."],
    ["A floating left hand, no arm.", "Reach and arm collisions are not checked."],
    ["Rigid objects on an ideal table.", "A round piece that stands upright does so only because of that."],
    ["Held is judged for one second.", "Longer holds and carrying are not tested."],
    ["The search picks from nine settings.", "It is a first pass, not an optimiser, and it made some cells worse on starts it did not see."],
    ["Sixteen objects, all from the scenes of the package.", "No other object data is in yet."],
]
# The files that decide a number of the matrix. A change to any of them changes the fingerprint.
_CODE = ("spec.py", "scene.py", "shapes.py", "grasp.py", "matrix.py", "library.py", "picking.py")
_FINGERPRINT: Optional[str] = None


def name_of(object_id: str) -> str:
    return NAMES.get(object_id, object_id)


def known_object(object_id: str) -> str:
    """The id as the list has it. The one asked for can come from a request, so it is only compared."""
    found = next((name for name in spec.OBJECT_IDS if name == object_id), None)
    if found is None:
        raise PlayError(f"Unknown object '{object_id}'. Available: {', '.join(spec.OBJECT_IDS)}.")
    return found


def attribute(attribute_id: str) -> Dict[str, Any]:
    found = next((a for a in spec.ATTRIBUTES if a["id"] == attribute_id), None)
    if found is None:
        raise PlayError(f"Unknown attribute '{attribute_id}'. An attribute is named shape.approach.axis.region, for example {spec.ATTRIBUTES[0]['id']}.")
    return found


def fingerprint() -> str:
    """Hash of everything that decides a number: the code, the hand of the physics level, and the objects."""
    global _FINGERPRINT
    if _FINGERPRINT is None:
        level = load_level()
        here = Path(__file__).resolve().parent
        files = [here / name for name in _CODE]
        files += [level.dir / level.doc["model"]["file"], level.dir / level.doc["reference"]["file"]]
        for scene in sorted({scene for scene, _ in spec.OBJECTS}):
            files += [DATA / f"{scene}.mj.json", DATA / f"{scene}.poses.json"]
        h = hashlib.sha256()
        for path in files:
            # A checkout that rewrites line endings must not change the hash.
            h.update(path.read_bytes().replace(b"\r\n", b"\n"))
        _FINGERPRINT = h.hexdigest()
    return _FINGERPRINT


def load() -> Dict[str, Any]:
    if not DOC.is_file():
        raise PlayError(f"The matrix is not in this copy. From a checkout, make it with: {REBUILD}")
    doc = json.loads(DOC.read_text(encoding="utf-8"))
    if doc.get("schema") != spec.SCHEMA:
        raise PlayError(f"{DOC} is not a {spec.SCHEMA} file.")
    return doc


def shipped_cell(doc: Dict[str, Any], object_id: str, attribute_id: str) -> Optional[Dict[str, Any]]:
    row = next((o for o in doc["objects"] if o["id"] == object_id), None)
    return row["cells"].get(attribute_id) if row else None


def totals(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Every sum the screen and the command show, counted from the cells."""
    attrs = {a["id"]: a for a in doc["attributes"]}
    plans = ("baseline", "improved")
    held = {p: 0 for p in plans}
    by_friction = {p: [0] * len(doc["pad_friction"]) for p in plans}
    stages: Dict[str, Dict[str, int]] = {p: {} for p in plans}
    half, never, always = ({p: 0 for p in plans} for _ in range(3))
    reasons: Dict[str, int] = {}
    dims: Dict[str, Dict[str, List[int]]] = {}
    objects: Dict[str, Dict[str, Any]] = {}
    columns = {a: {"run": 0, "held": 0, "trials": 0} for a in attrs}
    ran = trials = kept_default = worse = better = 0
    for o in doc["objects"]:
        mine = {"run": 0, "held": 0, "trials": 0, "best": None}
        top = -1
        for aid, c in o["cells"].items():
            if c["status"] != "run":
                reasons[c["kind"]] = reasons.get(c["kind"], 0) + 1
                continue
            a, b, i = attrs[aid], c["baseline"], c["improved"]
            ran += 1
            trials += i["trials"]
            mine["run"] += 1
            mine["held"] += i["held"]
            mine["trials"] += i["trials"]
            if i["held"] > top:
                mine["best"], top = aid, i["held"]
            columns[aid]["run"] += 1
            columns[aid]["held"] += i["held"]
            columns[aid]["trials"] += i["trials"]
            for p, d in ((plans[0], b), (plans[1], i)):
                held[p] += d["held"]
                for stage, n in d["stages"].items():
                    stages[p][stage] = stages[p].get(stage, 0) + n
                for j, n in enumerate(d["by_friction"]):
                    by_friction[p][j] += n
                half[p] += d["held"] * 2 >= d["trials"]
                never[p] += d["held"] == 0
                always[p] += d["held"] == d["trials"]
            kept_default += bool(c["setting"]["is_default"])
            worse += i["held"] < b["held"]
            better += i["held"] > b["held"]
            keys = [(dim, a[dim]) for dim in ("shape", "approach", "axis", "region")] + [("approach_region", f"{a['approach']}.{a['region']}")]
            for dim, key in keys:
                g = dims.setdefault(dim, {}).setdefault(key, [0, 0, 0, 0])
                g[0] += 1
                g[1] += b["held"]
                g[2] += i["held"]
                g[3] += i["trials"]
        objects[o["id"]] = mine
    return {
        "objects": len(doc["objects"]), "attributes": len(attrs), "cells": len(doc["objects"]) * len(attrs), "ran": ran, "na": sum(reasons.values()),
        "trials": trials, "held": held, "by_friction": by_friction, "stages": stages, "half": half, "never": never, "always": always,
        "kept_default": kept_default, "worse": worse, "better": better, "reasons": reasons,
        # Per group: [key, cells, held with the default, held after the search, trials].
        "dims": {dim: [[key] + g for key, g in groups.items()] for dim, groups in dims.items()},
        "by_object": objects, "by_attribute": columns, "no_cell": [o for o, mine in objects.items() if mine["run"] == 0],
    }


def overview() -> Dict[str, Any]:
    """The shipped matrix with its sums, and what this machine can do with it."""
    doc = load()
    ok, reason = physics_ready()
    return {**doc, "objects": [{**o, "name": name_of(o["id"])} for o in doc["objects"]], "totals": totals(doc), "limits": LIMITS,
            "physics_available": ok, "physics_missing": reason, "physics_install": install_command(),
            "same_code": fingerprint() == doc.get("code_sha256")}
