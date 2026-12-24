"""
Every attribute on every object: the matrix.

Per cell: the grasp read from the geometry with the default settings (the baseline), then a small search over two
settings of the generator (how deep the fingers go, how hard they close), chosen on one set of starts and scored on
another set that the search never saw. Needs numpy and mujoco.
"""

import multiprocessing
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import mujoco as mj
import numpy as np

from ..play.level import EVIDENCE, PlayError
from .catalog import attribute, known_object
from .grasp import measure, plan, rollout
from .scene import Scene, load_object
from .shapes import Hand, family
from .spec import (ATTRIBUTES, DEFAULT, LAYER, LIFT, OBJECT_IDS, PAD_FRICTION, PHASES, REASONS, SCHEMA, SCORE_STARTS_MM, SEARCH_STARTS_MM,
                   SETTINGS, SHAPES, STAGES, STEP_S)

# One hand and one scene per object are built once in a process and then reused. A scene is changed by every
# rollout, so only one caller at a time may use them.
_LOCK = threading.Lock()
_HAND: Optional[Tuple[Hand, Dict[str, list]]] = None
_OBJECTS: Dict[str, Tuple[Scene, Dict[str, Any]]] = {}


def hand() -> Tuple[Hand, Dict[str, list]]:
    """The hand alone and the postures of every shape. Solved once in a process."""
    global _HAND
    if _HAND is None:
        one = Hand()
        _HAND = (one, {name: family(one, name) for name in SHAPES})
    return _HAND


def scene_of(object_id: str) -> Tuple[Scene, Dict[str, Any]]:
    """The scene of an object, come to rest, and what was measured of it. Built once in a process."""
    object_id = known_object(object_id)
    if object_id not in _OBJECTS:
        scene = Scene(load_object(object_id))
        scene.settle()
        _OBJECTS[object_id] = (scene, measure(scene))
    return _OBJECTS[object_id]


def _trials(scene: Scene, pl: Dict[str, Any], starts: Sequence[Tuple[float, float]]) -> List[Dict[str, Any]]:
    return [{"pad_friction": mu, "start_mm": [dx, dy], **rollout(scene, pl, mu, (dx / 1000.0, dy / 1000.0))} for mu in PAD_FRICTION for dx, dy in starts]


def _summary(trials: List[Dict[str, Any]]) -> Dict[str, Any]:
    held = [t for t in trials if t["held"]]
    stages: Dict[str, int] = {}
    for t in trials:
        stages[t["stage"]] = stages.get(t["stage"], 0) + 1
    return {"trials": len(trials), "held": len(held), "clean": sum(t["clean"] for t in trials),
            "by_friction": [sum(t["held"] for t in trials if t["pad_friction"] == mu) for mu in PAD_FRICTION],
            "grip_n": round(float(np.median([t["grip_n"] for t in held])), 1) if held else None,
            "turn_deg": round(float(np.median([t["turn_deg"] for t in held])), 1) if held else None, "stages": stages}


def _setting(setting: Tuple[float, float]) -> Dict[str, Any]:
    return {"depth_mm": round(setting[0] * 1000), "squeeze_mm": round(setting[1] * 1000), "is_default": setting == DEFAULT}


def _cell(scene: Scene, geo: Dict[str, Any], attr: Dict[str, Any], setting: Optional[Tuple[float, float]] = None) -> Dict[str, Any]:
    """One cell. With `setting` that setting is scored as it is; without, the settings are searched first."""
    hand_, fams = hand()
    base = plan(scene, hand_, fams, attr, geo)
    if base["status"] != "ok":
        return {"status": "na", "kind": base["kind"], "reason": base["reason"]}
    best, held_in_search, tried = (DEFAULT, base), None, 0
    if setting is None:
        best_key = None
        for candidate in SETTINGS:
            pl = base if candidate == DEFAULT else plan(scene, hand_, fams, attr, geo, depth=candidate[0], squeeze=candidate[1])
            if pl["status"] != "ok":
                continue
            tried += 1
            got = _summary(_trials(scene, pl, SEARCH_STARTS_MM))
            key = (got["held"], got["clean"], candidate == DEFAULT)
            if best_key is None or key > best_key:
                best, best_key = (candidate, pl), key
        held_in_search = best_key[0]
    elif setting != DEFAULT:
        pl = plan(scene, hand_, fams, attr, geo, depth=setting[0], squeeze=setting[1])
        if pl["status"] != "ok":
            raise PlayError(f"No grasp with depth {setting[0] * 1000:.0f} mm and squeeze {setting[1] * 1000:.0f} mm: {pl['reason']}.")
        best = (setting, pl)
    baseline = _summary(_trials(scene, base, SCORE_STARTS_MM))
    improved = baseline if best[0] == DEFAULT else _summary(_trials(scene, best[1], SCORE_STARTS_MM))
    chosen = _setting(best[0])
    if setting is None:
        chosen.update({"tried": tried, "held_in_search": held_in_search})
    return {"status": "run", "width_mm": round(base["width"] * 1000, 1), "baseline": baseline, "improved": improved, "setting": chosen}


def object_row(object_id: str) -> Dict[str, Any]:
    """One row of the matrix: an object, what was measured of it, and every attribute tried on it."""
    clock = time.time()
    with _LOCK:
        scene, geo = scene_of(object_id)
        obj = scene.obj
        spread = lambda axis: round(float(np.ptp((geo["points"] - geo["com"]) @ geo[axis])) * 1000)
        row = {"id": obj["id"], "scene": obj["scene"], "body": obj["body"], "mass_g": round(obj["mass"] * 1000, 1),
               "friction": float(obj["friction"].split()[0]), "height_mm": round(float(geo["hi"][2]) * 1000),
               "narrow_mm": spread("narrow"), "wide_mm": spread("wide"), "at_rest": bool(scene.rest_still), "cells": {}}
        for attr in ATTRIBUTES:
            row["cells"][attr["id"]] = _cell(scene, geo, attr)
    row["seconds"] = round(time.time() - clock, 1)
    return row


def run(jobs: int = 0) -> Dict[str, Any]:
    """The whole matrix, one process per object."""
    clock = time.time()
    jobs = max(1, min(jobs or (multiprocessing.cpu_count() or 2) - 1, len(OBJECT_IDS)))
    if jobs == 1:
        rows = [object_row(object_id) for object_id in OBJECT_IDS]
    else:
        with multiprocessing.get_context("spawn").Pool(jobs) as pool:
            rows = pool.map(object_row, OBJECT_IDS, chunksize=1)
    return document(rows, time.time() - clock)


def document(rows: List[Dict[str, Any]], seconds: float) -> Dict[str, Any]:
    return {"schema": SCHEMA, "layer": LAYER, "evidence": EVIDENCE, "engine": {"mujoco": mj.__version__},
            "shapes": SHAPES, "attributes": ATTRIBUTES, "stages": list(STAGES), "reasons": REASONS,
            "pad_friction": list(PAD_FRICTION), "search_starts_mm": [list(s) for s in SEARCH_STARTS_MM],
            "score_starts_mm": [list(s) for s in SCORE_STARTS_MM], "default": _setting(DEFAULT),
            "settings": [[round(a * 1000), round(b * 1000)] for a, b in SETTINGS], "lift_mm": round(LIFT * 1000),
            "hold_s": round(dict(PHASES)["hold"] * STEP_S, 2), "objects": rows, "seconds": round(seconds, 1)}


def cell(object_id: str, attribute_id: str, shipped: Optional[Dict[str, Any]] = None, search: bool = False) -> Dict[str, Any]:
    """One cell run again on this machine. With the shipped cell, its setting is scored as shipped and the two are
    compared; with `search`, or without a shipped cell, the settings are searched again."""
    attr = attribute(attribute_id)
    clock = time.time()
    setting = None
    if not search and shipped and shipped.get("status") == "run":
        setting = (shipped["setting"]["depth_mm"] / 1000.0, shipped["setting"]["squeeze_mm"] / 1000.0)
    with _LOCK:
        scene, geo = scene_of(object_id)
        got = _cell(scene, geo, attr, setting=setting)
    out = {"object": scene.obj["id"], "attribute": attr["id"], "searched": setting is None and got["status"] == "run",
           "cell": got, "evidence": EVIDENCE, "engine": {"mujoco": mj.__version__}, "seconds": round(time.time() - clock, 1)}
    if shipped:
        out["shipped"] = shipped
        out["same"] = same(got, shipped)
    return out


def same(got: Dict[str, Any], shipped: Dict[str, Any]) -> bool:
    """Whether a cell run here says what the shipped one says: the same counts, plan by plan."""
    if got["status"] != shipped.get("status"):
        return False
    if got["status"] == "na":
        return got["kind"] == shipped.get("kind")
    counts = lambda c: [(c[p]["held"], c[p]["clean"], c[p]["by_friction"], c[p]["stages"]) for p in ("baseline", "improved")]
    return counts(got) == counts(shipped) and all(got["setting"][k] == shipped["setting"][k] for k in ("depth_mm", "squeeze_mm"))

