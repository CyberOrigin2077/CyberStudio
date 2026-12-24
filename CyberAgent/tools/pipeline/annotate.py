"""
Step 2 of the chain: the annotation of a window of the recording.

Two things are put in one document:
  - the CyberScribe labels (subtask, action, per-hand atomic action), imported as they are;
  - contact events read from the tactile gloves: for every glove site, when it touches, holds and lets go.

The contact layer is what the later steps consume: the retarget presses the fingers the glove says are pressing,
and the simulation reports contact per site in the same vocabulary so the two can be laid side by side.
"""

from __future__ import annotations

from typing import Dict, List

import numpy as np

import f501

SCHEMA = "cyberstudio.annotation/v1"
# Contact vocabulary of the Physical Experience Schema draft. `slip` needs shear or a calibrated signal and is
# never produced here.
STATES = ("free", "touch", "stable", "slip", "release")
ON, OFF = 0.008, 0.005          # glove display scale: a site is in contact above ON and stays so until below OFF
MIN_FRAMES = 3                  # shorter blips are dropped (0.1 s)
BRIDGE_FRAMES = 2               # gaps this short inside a contact are closed


def contact_mask(signal: np.ndarray, on: float = ON, off: float = OFF) -> np.ndarray:
    """Hysteresis threshold on one site's signal, with short blips removed and short gaps closed."""
    out = np.zeros(len(signal), bool)
    state = False
    for k, v in enumerate(signal):
        state = v >= on if not state else v >= off
        out[k] = state
    for a, b in _runs(~out):                                   # close short gaps first
        if 0 < a and b < len(out) and b - a <= BRIDGE_FRAMES:
            out[a:b] = True
    for a, b in _runs(out):
        if b - a < MIN_FRAMES:
            out[a:b] = False
    return out


def _runs(mask: np.ndarray) -> List[tuple]:
    """[a, b) index ranges where the mask is true."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]


def contact_events(signal: np.ndarray, frame0: int = 0) -> List[dict]:
    """Contacts of one site. Each has its span and three phases: touch (rising), stable (held), release (falling)."""
    events = []
    for a, b in _runs(contact_mask(signal)):
        seg = signal[a:b]
        level = 0.7 * float(np.median(seg))
        held = np.flatnonzero(seg >= level)
        i, j = (int(held[0]), int(held[-1]) + 1) if len(held) else (0, len(seg))
        t = lambda k: round((frame0 + k) * f501.STEP, 3)
        phases = [{"state": s, "start": t(x), "end": t(y)}
                  for s, x, y in (("touch", a, a + i), ("stable", a + i, a + j), ("release", a + j, b)) if y > x]
        events.append({"start": t(a), "end": t(b), "frames": [frame0 + a, frame0 + b - 1],
                       "peak": round(float(seg.max()), 4), "mean": round(float(seg.mean()), 4), "phases": phases})
    return events


def all_contacts(touch: np.ndarray) -> Dict[str, Dict[str, List[dict]]]:
    """Contact events for the whole recording: {hand: {site: [events]}}."""
    return {hand: {site: contact_events(touch[:, h, s]) for s, site in enumerate(f501.SITES)}
            for h, hand in enumerate(f501.HANDS)}


def grasp_window(touch: np.ndarray, hand: str, at_s: float, pre_s: float = 0.9, post_s: float = 0.6) -> dict:
    """The grasp that contains `at_s`: the span where any finger pad of the hand is in contact, plus a margin."""
    h = f501.HANDS.index(hand)
    pads = np.stack([contact_mask(touch[:, h, s]) for s in range(5)], 1)
    k = f501.frame_of(at_s)
    hit = [r for r in _runs(pads.any(1)) if r[0] <= k < r[1]]
    if not hit:
        raise ValueError(f"no finger pad of the {hand} hand is in contact at {at_s} s")
    a, b = hit[0]
    f0 = max(0, a - round(pre_s / f501.STEP)); f1 = min(f501.FRAMES - 1, b - 1 + round(post_s / f501.STEP))
    return {"hand": hand, "frames": [f0, f1], "grasp_frames": [a, b - 1],
            "window_s": [round(f0 * f501.STEP, 3), round(f1 * f501.STEP, 3)],
            "grasp_s": [round(a * f501.STEP, 3), round(b * f501.STEP, 3)],
            "fingers": [f501.FINGERS[s] for s in range(5) if pads[a:b, s].mean() > 0.5]}


def _clip(items: List[dict], t0: float, t1: float, how: dict) -> List[dict]:
    out = []
    for it in items:
        if it["end"] > t0 and it["start"] < t1:
            row = {"start": round(max(it["start"], t0), 3), "end": round(min(it["end"], t1), 3), "label": it["label"]}
            if it.get("verb"):
                row["verb"] = it["verb"]
            row["_how"] = how
            out.append(row)
    return out


def build(words: Dict[str, List[dict]], touch: np.ndarray, window: dict) -> dict:
    """The annotation document for one window."""
    t0, t1 = window["window_s"]; f0, f1 = window["frames"]
    scribe = lambda basis: {"source": "cyberscribe", "basis": basis}
    hands = {}
    for h, hand in enumerate(f501.HANDS):
        contact = []
        for s, site in enumerate(f501.SITES):
            for ev in contact_events(touch[f0:f1 + 1, h, s], f0):
                contact.append({"site": site, **ev,
                                "_how": {"source": "tactile_glove", "method": "hysteresis threshold on the site signal",
                                         "on": ON, "off": OFF, "calibrated": False}})
        hands[hand] = {"actions": _clip(words[hand], t0, t1, scribe("vision+tactile")), "contact": contact}
    actions = _clip(words["actions"], t0, t1, scribe("vision+tactile"))
    vision = _clip(words["vision"], t0, t1, scribe("vision"))
    return {
        "schema": SCHEMA,
        "episode": {"recording": "F501", "task": "Assembling Christmas", "window_s": [t0, t1], "frames": [f0, f1],
                    "step_s": f501.STEP, "evidence": "real recording"},
        "subtasks": _clip(words["steps"], t0, t1, scribe("vision")),
        "actions": actions,
        "actions_vision_only": vision,
        "hands": hands,
        "grasp": {k: window[k] for k in ("hand", "grasp_s", "grasp_frames", "fingers")},
        "tactile_gain": {"actions_with_touch": len(actions), "actions_vision_only": len(vision)},
        "vocabulary": {"contact_states": list(STATES), "sites": list(f501.SITES),
                       "note": "slip is in the vocabulary but is not produced: the gloves are not calibrated to force"},
    }


def validate(doc: dict) -> List[str]:
    """Problems with an annotation document. Empty when it is fine."""
    problems: List[str] = []
    if doc.get("schema") != SCHEMA:
        return [f"'schema' must be '{SCHEMA}'"]
    t0, t1 = doc["episode"]["window_s"]
    def spans(rows, where):
        last = t0 - 1e-6
        for r in rows:
            if not (t0 - 1e-6 <= r["start"] < r["end"] <= t1 + 1e-6):
                problems.append(f"{where}: span {r['start']}-{r['end']} is empty or outside the window")
            if r["start"] < last - 1e-6:
                problems.append(f"{where}: spans overlap or are out of order at {r['start']}")
            last = r["end"]
            if not r.get("label") and "site" not in r:
                problems.append(f"{where}: a span has no label")
    for key in ("subtasks", "actions", "actions_vision_only"):
        spans(doc.get(key, []), key)
    for hand in f501.HANDS:
        block = doc.get("hands", {}).get(hand)
        if block is None:
            problems.append(f"hands.{hand} is missing"); continue
        spans(block["actions"], f"hands.{hand}.actions")
        for site in f501.SITES:
            rows = [c for c in block["contact"] if c["site"] == site]
            spans(rows, f"hands.{hand}.contact.{site}")
            for c in rows:
                edge = c["start"]
                for p in c["phases"]:
                    if p["state"] not in STATES or p["state"] in ("free", "slip"):
                        problems.append(f"hands.{hand}.contact.{site}: phase '{p['state']}' is not allowed here")
                    if abs(p["start"] - edge) > 1e-6 or p["end"] <= p["start"]:
                        problems.append(f"hands.{hand}.contact.{site}: phases do not tile the contact")
                    edge = p["end"]
                if abs(edge - c["end"]) > 1e-6:
                    problems.append(f"hands.{hand}.contact.{site}: phases do not reach the end of the contact")
        if any(c["site"] not in f501.SITES for c in block["contact"]):
            problems.append(f"hands.{hand}.contact names an unknown site")
    return problems


def contact_matrix(doc: dict, hand: str) -> np.ndarray:
    """(frames in window, 11 sites) boolean contact from the document."""
    f0, f1 = doc["episode"]["frames"]
    m = np.zeros((f1 - f0 + 1, len(f501.SITES)), bool)
    for c in doc["hands"][hand]["contact"]:
        a, b = c["frames"]
        m[a - f0:b - f0 + 1, f501.SITES.index(c["site"])] = True
    return m
