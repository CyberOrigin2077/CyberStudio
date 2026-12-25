"""
Writes the files the Studio pages read, next to the recording bundle:

  scribe-contacts.json    contact events of the whole recording, per hand and glove site (annotation panel)
  scribe-segments.json    the recording cut into sub-clips: by subtask, and by tactile contact episode
  scribe-reference.json   one sub-clip moved onto CyberDex: what the retarget did, the phases of the reference,
                          and the zero-residual replay (written when a retarget result is given)
  scribe-sim.json         glove contact against simulated CyberDex contact for that sub-clip, on the same sites
                          and the same clock
  scribe-fit.json         fingertip friction and object mass fitted to the recording, and the replay at the fitted
                          friction (written when a fit is given)

`run.py` calls `write` with everything. `python export_web.py` alone refreshes the first two.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import annotate
import f501

PALM = f501.SITES[5:]


def _overlap(rows, a, b):
    return [r for r in rows if r["end"] > a and r["start"] < b]


def episodes(touch: np.ndarray, words: dict) -> list:
    """Sub-clips cut by touch: every span in which at least one site of a hand is in contact."""
    out = []
    for h, hand in enumerate(f501.HANDS):
        masks = np.stack([annotate.contact_mask(touch[:, h, s]) for s in range(len(f501.SITES))], 1)
        for a, b in annotate._runs(masks.any(1)):
            t0, t1 = a * f501.STEP, b * f501.STEP
            share = masks[a:b].mean(0)
            acts = _overlap(words[hand], t0, t1)
            best = max(acts, key=lambda r: min(r["end"], t1) - max(r["start"], t0), default=None)
            step = next((i for i, s in enumerate(words["steps"]) if s["start"] <= (t0 + t1) / 2 < s["end"]), None)
            out.append({
                "id": f"{hand[0].upper()}{a:05d}", "hand": hand, "start": round(t0, 3), "end": round(t1, 3), "frames": [a, b - 1],
                "sites": [f501.SITES[s] for s in range(len(f501.SITES)) if share[s] > 0],
                "share": {f501.SITES[s]: round(float(share[s]), 2) for s in range(len(f501.SITES)) if share[s] > 0},
                "fingers": [f501.FINGERS[s] for s in range(5) if share[s] > 0.5],
                "palm": bool(share[5:].max() > 0.5),
                "peak": round(float(touch[a:b, h].max()), 4),
                "subtask": None if step is None else f"S{step + 1:02d}",
                "action": None if best is None else best["label"],
            })
    return sorted(out, key=lambda e: e["start"])


def subtasks(words: dict, eps: list) -> list:
    """One row per subtask. A sub-clip counts in every subtask it runs through, with the part of its time that lies inside."""
    out = []
    for i, s in enumerate(words["steps"]):
        a, b = s["start"], s["end"]
        mine = _overlap(eps, a, b)
        out.append({
            "id": f"S{i + 1:02d}", "label": s["label"], "start": round(a, 3), "end": round(b, 3),
            "frames": [f501.frame_of(a), f501.frame_of(b)],
            "actions": len(_overlap(words["actions"], a, b)), "actions_vision_only": len(_overlap(words["vision"], a, b)),
            "atomic": {h: len(_overlap(words[h], a, b)) for h in f501.HANDS},
            "episodes": {h: sum(e["hand"] == h for e in mine) for h in f501.HANDS},
            "contact_s": {h: round(sum(min(e["end"], b) - max(e["start"], a) for e in mine if e["hand"] == h), 2) for h in f501.HANDS},
        })
    return out


def _spans(mask: np.ndarray, t0: float, dt: float) -> list:
    return [[round(t0 + a * dt, 3), round(t0 + b * dt, 3)] for a, b in annotate._runs(mask)]


def sim_compare(reference: Path, touch: np.ndarray = None, sc=None) -> dict:
    """Zero-residual replay of a reference in the CPU simulation, against the glove contact it was built from.
    `sc` sets the physics of the replay; without it the hand model's friction and the assumed mass are used."""
    import simenv
    sc = sc or simenv.Scenario()
    ref = dict(np.load(reference, allow_pickle=True)); meta = json.loads(str(ref["meta"]))
    side = meta["contact_hands"][0]
    env = simenv.HandObjectEnv(ref, meta, side)
    out = simenv.rollout(env, sc=sc, record=True)
    K = env.K; dt = float(ref["t"][1] - ref["t"][0]) / float(meta["slow"])
    t0 = float(meta["window_s"][0])
    glove, sim, force = out["ref_contact"][:K], out["contact"][:K], out["force"][:K]
    sites = list(simenv.SITES)
    frame = np.clip(np.round((t0 + np.arange(K) * dt) / f501.STEP).astype(int), 0, f501.FRAMES - 1)
    rows = []
    for s, name in enumerate(sites):
        g = glove[:, s] if s < 5 else np.zeros(K, bool)
        m = sim[:, s]
        gr, mr = annotate._runs(g), annotate._runs(m)
        row = {
            "site": name, "glove": _spans(g, t0, dt), "sim": _spans(m, t0, dt),
            "agreement": round(float((g == m).mean()), 3),
            "onset_error_s": None if not (gr and mr) else round((mr[0][0] - gr[0][0]) * dt, 3),
            "release_error_s": None if not (gr and mr) else round((mr[-1][1] - gr[-1][1]) * dt, 3),
            "peak_force_n": round(float(force[:, s].max()), 2),
            "force_n": [round(float(x), 2) for x in force[:, s]],
        }
        if touch is not None:
            signal = touch[frame, f501.HANDS.index(side), s] if s < 5 else touch[frame, f501.HANDS.index(side), 5:].max(1)
            row["glove_signal"] = [round(float(x), 4) for x in signal]
        rows.append(row)
    z0 = float(env.obj_ref[0, 2])
    return {
        "schema": "cyberstudio.contact_compare/v1",
        "episode": meta.get("episode"), "hand": side, "window_s": meta["window_s"], "step_s": round(dt, 5), "steps": K,
        "slow": float(meta["slow"]), "unpin_step": int(env.k_unpin),
        "sites": sites, "rows": rows,
        "agreement": round(float(out["contact_agreement"]), 3),
        "tip_error_mm": round(float(out["tip_error_mm"]), 1),
        "outcome": {k: bool(out[k]) for k in ("lifted", "carried", "placed", "success")},
        "object_error_mm": {k: round(float(v), 1) for k, v in out["object_error_mm"].items()},
        "object_z_mm": {"reference": [round(float(z - z0) * 1000, 1) for z in env.obj_ref[:, 2]],
                        "simulation": [round(float(z - z0) * 1000, 1) for z in out["object"][:K, 2]]},
        "evidence": "teacher_replay",
        "what": "CPU MuJoCo, zero residual: the CyberDex joint servos follow the retargeted reference; no trained policy",
        "assumed": {"object_mass_kg": sc.mass, "fingertip_friction": 0.3 if sc.tip_mu is None else sc.tip_mu,
                    "fingertip_friction_source": ("the hand model's value; the pads' real friction was not measured" if sc.tip_mu is None
                                                  else "fitted to the recording in simulation; the pads' real friction was not measured"),
                    "support": "pinned where it rests until the recorded lift; the gift box is not simulated",
                    "contact_threshold_n": simenv.CONTACT_MIN_N,
                    "glove_threshold": {"on": annotate.ON, "off": annotate.OFF, "calibrated": False}},
        "note": "the simulation tells five fingers and the palm apart; the glove's six palm sites map to 'palm'",
    }


def reference_report(rt, window: dict, scene: dict, meta: dict, replay: dict, hold: dict) -> dict:
    """One sub-clip moved onto CyberDex: the retarget report, the phases of the reference and its replay."""
    import simenv
    rep = rt.report; check = rep["reference_check"]; K = len(rt.t)
    dt = rep["reference"]["dt"] / rep["reference"]["slow"]                 # recording seconds per reference step
    t0 = window["window_s"][0]
    touching = rt.contact.any(1)
    first = int(np.argmax(touching)); lift, release = check["lift_step"], check["release_step"]
    span = lambda a, b: {"steps": [int(a), int(b)], "s": [round(t0 + a * dt, 3), round(t0 + b * dt, 3)]}
    verts = np.asarray(scene["object"]["vertices"], float)
    return {
        "schema": "cyberstudio.reference_report/v1", "episode": meta["episode"], "hand": rt.side,
        "window_s": window["window_s"], "grasp_s": window["grasp_s"], "fingers": window["fingers"],
        "step_s": round(dt, 5), "steps": K,
        "object": {"name": scene["object"]["name"], "size_mm": [round(float(x) * 1000) for x in sorted(np.ptp(verts, 0), reverse=True)],
                   "mass_kg": simenv.OBJECT_MASS, "mass_assumed": True},
        "embodiment": {"robot": "cyberdex-v1", "hand": rt.side, "dof": 23,
                       "simulated_as": "21 finger joints and a 6-DoF floating wrist"},
        "phases": [{"name": "approach", **span(0, first)}, {"name": "close", **span(first, lift)},
                   {"name": "carry", **span(lift, release + 1)}, {"name": "retreat", **span(release + 1, K)}],
        "plan": {name: _spans(rt.contact[:, s], t0, dt) for s, name in enumerate(f501.FINGERS)},
        "report": rep,
        "replay": {
            "evidence": "teacher_replay", "policy": None,
            "outcome": {k: bool(replay[k]) for k in ("lifted", "carried", "placed", "success")},
            "contact_agreement": round(float(replay["contact_agreement"]), 3),
            "tip_error_mm": round(float(replay["tip_error_mm"]), 1),
            "object_error_mm": {k: round(float(v), 1) for k, v in replay["object_error_mm"].items()},
            "peak_force_n": {name: round(float(f), 2) for name, f in zip(simenv.SITES, replay["peak_force_n"])},
        },
        "static_hold": hold,
        "training": {"status": "not_run", "note": "no policy was trained; the replay uses zero residual on top of the reference"},
    }


def write(touch: np.ndarray, words: dict, compare: dict = None, reference: dict = None, out: Path = f501.BUNDLE, fit: dict = None) -> dict:
    eps = episodes(touch, words)
    dump = lambda name, doc: (out / name).write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    dump("scribe-contacts.json", {"schema": "cyberstudio.contacts/v1", "step_s": f501.STEP, "sites": list(f501.SITES),
                                  "states": ["touch", "stable", "release"], "threshold": {"on": annotate.ON, "off": annotate.OFF},
                                  "calibrated": False, "hands": annotate.all_contacts(touch)})
    median = lambda rows: round(float(np.median([r["end"] - r["start"] for r in rows])), 3)
    doc = {"schema": "cyberstudio.segments/v1", "recording": "F501", "duration_s": round(f501.FRAMES * f501.STEP, 2),
           "frames": f501.FRAMES, "step_s": f501.STEP, "subtasks": subtasks(words, eps), "episodes": eps,
           "totals": {"subtasks": len(words["steps"]), "actions": len(words["actions"]), "actions_vision_only": len(words["vision"]),
                      "atomic": {h: len(words[h]) for h in f501.HANDS},
                      "median_action_s": {"vision_and_touch": median(words["actions"]), "vision_only": median(words["vision"])},
                      "episodes": len(eps), "contact_events": {h: sum(len(v) for v in annotate.all_contacts(touch)[h].values()) for h in f501.HANDS}},
           "how": {"subtasks": "CyberScribe labels (vision)", "episodes": "cut by touch: spans where any glove site of a hand is in contact",
                   "threshold": {"on": annotate.ON, "off": annotate.OFF}}}
    if compare:
        dump("scribe-sim.json", compare)
        doc["chained"] = compare["episode"]
    elif (out / "scribe-sim.json").is_file():
        doc["chained"] = json.loads((out / "scribe-sim.json").read_text(encoding="utf-8")).get("episode")
    if reference:
        dump("scribe-reference.json", reference)
    if fit:
        dump("scribe-fit.json", fit)
    dump("scribe-segments.json", doc)
    return doc


if __name__ == "__main__":
    _, _, _touch = f501.load_signals()
    _doc = write(_touch, f501.load_words())
    print(json.dumps({"subtasks": len(_doc["subtasks"]), "episodes": len(_doc["episodes"]), "chained": _doc.get("chained")}))
