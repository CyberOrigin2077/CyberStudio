"""
Turns the pinch of recording F501 into a physics level of the package: `cyberstudio/play/levels/pinch/`.

    cd tools/pipeline && PYTHONPATH=. python level.py

The level is the scene `run.py` replays (one floating-wrist CyberDex hand, the piece, the table and the pin that
stands in for the gift box), written so that it needs nothing outside the package:

  model.xml        the compiled scene as one MJCF file. Every link of the hand is kept as the convex hull of its
                   mesh, which is the shape MuJoCo collides with anyway; the drawn meshes are left out.
  reference.json   the retargeted reference: joint targets, the glove's contact plan, fingertip and object paths.
  level.json       the rules: what a policy sees and moves, the starts and friction values it is scored on, the
                   checks, and what the reference scores under them with nothing added.
  entries/         the two entries every board starts with: the reference alone, and what the built-in random
                   search finds.

It also writes a few rollouts to `web/assets/play/`, for the copy of the play screen that cannot simulate.

The script then plays the same replays in the baked model and in the scene it came from and prints how far apart
they are, so a change in either shows up here.

Needs numpy, scipy and mujoco, and the CyberMimic checkout for the CyberDex model.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np
from scipy.spatial import ConvexHull

import annotate
import f501
import identify
import retarget
import simenv

AGENT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AGENT_ROOT))
from cyberstudio.play import level as play_level, policy as policies  # noqa: E402
from cyberstudio.skillpack import EVIDENCE_LEVELS  # noqa: E402

LEVEL_ID = "pinch"
OUT = AGENT_ROOT / "cyberstudio" / "play" / "levels" / LEVEL_ID
WEB = AGENT_ROOT / "cyberstudio" / "web" / "assets" / "play"
EXAMPLE_ROLLOUTS = 1500
# Two of the joints the random search moves most, with round numbers: small enough to read, and it helps.
STARTER_ACTION = {"wrist_tx": 0.8, "left_finger3_joint2": -0.8}


def stl_vertices(raw: bytes) -> np.ndarray:
    """The corners of a binary STL file, (triangles * 3, 3)."""
    count = int(np.frombuffer(raw, "<u4", 1, 80)[0])
    tri = np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count, 84)
    return tri["v"].reshape(-1, 3).astype(float)


def bake_xml(env: simenv.HandObjectEnv) -> str:
    m = env.model
    root = ET.fromstring(env.spec.to_xml())
    root.set("model", f"cyberstudio level {LEVEL_ID}")
    root.find("compiler").attrib.pop("meshdir", None)
    files = {Path(name).name: raw for name, raw in env.spec.assets.items()}
    for mesh in root.find("asset").findall("mesh"):
        name = mesh.attrib.pop("file", None)
        mesh.attrib.pop("content_type", None)
        if name is None:
            continue
        if "scale" in mesh.attrib:
            raise SystemExit(f"mesh {mesh.get('name')} is scaled; the bake does not handle that")
        v = stl_vertices(files[name])
        corners = v[ConvexHull(v).vertices]
        mesh.set("vertex", " ".join("%.9g" % x for x in corners.ravel()))
    num = lambda a: " ".join("%.9g" % x for x in np.asarray(a).ravel())
    for body in root.iter("body"):
        for geom in list(body.findall("geom")):
            if geom.get("contype") == "0" and geom.get("conaffinity") == "0":      # drawn only, and without mass
                body.remove(geom)
        # Mass, inertia and gravity compensation are written as the compiled scene has them: the export leaves out
        # what was set on a body directly, and a hull would otherwise weigh differently from the mesh it stands for.
        b = m.body(body.get("name")).id
        for old in body.findall("inertial"):
            body.remove(old)
        if m.body_mass[b] > 0:
            body.insert(0, ET.Element("inertial", {"pos": num(m.body_ipos[b]), "quat": num(m.body_iquat[b]), "mass": num(m.body_mass[b]),
                                                   "diaginertia": num(m.body_inertia[b])}))
        body.attrib.pop("gravcomp", None)
        if m.body_gravcomp[b]:
            body.set("gravcomp", num(m.body_gravcomp[b]))
    ET.indent(root, space=" ")
    return ET.tostring(root, encoding="unicode") + "\n"


def check_model(old: mj.MjModel, new: mj.MjModel) -> None:
    """The baked model must be the scene it was written from, up to the digits of the text."""
    names = lambda m: [m.body(b).name for b in range(m.nbody)]
    if names(old) != names(new) or old.nu != new.nu or old.njnt != new.njnt:
        raise SystemExit("the baked model has other bodies, joints or servos than the scene")
    for field in ("body_mass", "body_inertia", "body_ipos", "body_pos", "body_quat", "body_gravcomp", "jnt_range", "dof_damping", "dof_armature",
                  "actuator_gainprm", "actuator_biasprm", "actuator_forcerange", "actuator_ctrlrange", "eq_data"):
        a, b = getattr(old, field), getattr(new, field)
        if field.startswith("body_"):
            a, b = a[1:], b[1:]                         # the world body carries no mass, so what it is set to does nothing
        gap = float(np.abs(a - b).max())
        if gap > 1e-5:
            raise SystemExit(f"the baked model differs from the scene in {field} by {gap:.3g}")
    for field in ("timestep", "cone", "impratio", "integrator", "iterations", "ls_iterations"):
        if getattr(old.opt, field) != getattr(new.opt, field):
            raise SystemExit(f"the baked model differs from the scene in option {field}")


def reference_doc(ref: dict, side: str) -> dict:
    c = side[0]
    exact = lambda a: [[float(x) for x in row] for row in np.asarray(a).reshape(len(a), -1)]
    return {
        "schema": "cyberstudio.level-reference/v1",
        "q": exact(ref[f"q_{side}"]),
        "contact": [[int(x) for x in row] for row in np.asarray(ref[f"contact_{c}"])],
        "tips": [[[float(x) for x in p] for p in row] for row in np.asarray(ref[f"tips_{c}"])],
        "object": exact(ref["obj_pose"]),
        "layout": {"q": "per step: joint targets in the order of control.joints", "contact": "per step: thumb to little, 1 where the glove reads a touch",
                   "tips": "per step and finger: fingertip position, metres", "object": "per step: position xyz in metres, quaternion wxyz"},
    }


STARTS_MM = [[dx, dy] for dx in (0.0, 2.0, -2.0) for dy in (0.0, 2.0, -2.0)]
PAD_FRICTION = [0.8, 0.6, 0.4, 0.3, 0.2, 0.15, 0.1]          # grippy to slippery; 0.3 is the value of the hand model

OBSERVATION = {
    "size": 18,
    "what": "What the hand senses at one control step. It does not see where the piece started.",
    "entries": [
        {"index": [0], "name": "one", "what": "Always 1."},
        {"index": [1, 2, 3, 4, 5], "name": "planned_contact",
         "what": "1 where the person's glove reads a touch at this step: thumb, index, middle, ring, little. 0 once the reference has ended."},
        {"index": [6, 7, 8, 9, 10], "name": "missing_contact",
         "what": "Planned contact minus simulated contact on the step before, per finger: 1 should touch and does not, -1 touches and should not."},
        {"index": [11, 12, 13], "name": "object_error",
         "what": "Where the reference has the piece minus where it is, x y z, in units of 20 mm, cut to [-3, 3]. "
                 "The reference moves with the start, so this is 0 at the start of every rollout."},
        {"index": [14, 15, 16, 17], "name": "clock", "what": "Four smooth bumps centred at 1/8, 3/8, 5/8 and 7/8 of the episode."},
    ],
}

LIMITS = [
    "Simulation only. Nothing here was run on a real hand.",
    "One recording of one person and one object. A policy that scores well has learned this grasp, not grasping.",
    "The mass and friction of the piece are assumed, and the servo gains of the hand are placeholders. Friction of the real fingertips was not measured.",
    "The gift box is not simulated. The piece is pinned where it rests until the step at which the recording shows it leaving the box.",
    "In the recording the piece ends lying flat. In the simulation it stays standing where the fingers leave it, and the last check does not ask for more than that it is in place and at rest.",
    "Each link of the hand collides as the convex hull of its mesh.",
    "MuJoCo gives the same result every time on one machine. Another processor or MuJoCo version can resolve a contact differently, so a certificate records what it was made with.",
    "On your machine everything is public, the starts included, so a policy can be tuned to them. The public board judges on trials that are not published.",
]


def level_doc(env: simenv.HandObjectEnv, meta: dict, side: str, sha) -> dict:
    step_s = simenv.TIMESTEP * simenv.DECIMATION
    held = np.asarray(env.contact_ref, bool).any(1)
    unit = lambda n: "m" if n.startswith("wrist_t") else "rad"
    scale = lambda n: simenv.ACTION_SCALE["wrist_t" if n.startswith("wrist_t") else "wrist_r" if n.startswith("wrist_r") else "finger"]
    p0 = env.obj_ref[0, :3]
    return {
        "schema": play_level.LEVEL_SCHEMA, "id": LEVEL_ID,
        "title": "Pinch: carry it with slippery fingers",
        "task": ("A CyberDex hand takes a small piece out of its box with three fingers, carries it and sets it down, following one recorded "
                 "grasp of a person. A policy adds a small correction to every joint target. The fingertips get more slippery row by row."),
        "evidence": play_level.EVIDENCE, "evidence_meaning": EVIDENCE_LEVELS[play_level.EVIDENCE],
        "recording": {"id": "F501", "episode": meta["episode"], "window_s": meta["window_s"], "slow": meta["slow"],
                      "note": "The reference plays at half the person's speed."},
        "hand": side,
        "object": {"name": meta["object_name"], "mass_kg": simenv.OBJECT_MASS, "friction": simenv.OBJECT_MU,
                   "note": "Assumed: the piece was not weighed and its friction was not measured."},
        "model": {"file": "model.xml", "sha256": sha("model.xml"), "made_with_mujoco": mj.__version__, "pad_friction": identify.MODEL_PAD_FRICTION},
        "reference": {"file": "reference.json", "sha256": sha("reference.json"), "evidence": "kinematic_reference"},
        "scene": {"origin": [float(p0[0]), float(p0[1]), float(meta["table_top_z"])],
                  "note": "The replay page draws positions relative to this point: the table under the piece at its start."},
        "control": {
            "timestep_s": simenv.TIMESTEP, "decimation": simenv.DECIMATION, "step_s": step_s, "steps": int(env.K),
            "settle_steps": int(env.settle), "contact_min_n": simenv.CONTACT_MIN_N, "action_scale": simenv.ACTION_SCALE,
            "joints": list(env.joint_names),
        },
        "timeline": {
            "first_touch_step": int(np.flatnonzero(held)[0]), "unpin_step": int(env.k_unpin), "peak_step": int(env.obj_ref[:, 2].argmax()),
            "release_step": int(np.flatnonzero(held)[-1]), "reference_steps": int(env.K), "steps": int(env.K + env.settle),
            "what": "Control steps of %g ms. The person's fingers first touch, the piece leaves its support, is highest, and is let go. "
                    "After the reference ends the hand holds its last target for the remaining steps." % (step_s * 1000),
        },
        "observation": OBSERVATION,
        "action": {
            "size": len(env.joint_names), "range": [-1.0, 1.0],
            "what": "One number per joint. The joint target is the reference plus scale times the number, cut to the joint range.",
            "joints": [{"name": n, "scale": scale(n), "unit": unit(n)} for n in env.joint_names],
            "fingers": "finger1 is the thumb, finger2 the index, finger3 the middle, finger4 the ring, finger5 the little finger.",
        },
        "policy_kinds": policies.KINDS,
        "score": {
            "starts_mm": STARTS_MM, "pad_friction": PAD_FRICTION,
            "checks": {
                "lifted": {"lift_min_fraction": 0.8, "what": "The piece rises to at least 80% of the height the recording lifts it to."},
                "carried": {"error_max_m": 0.03, "turn_max_deg": 30.0,
                            "what": "From the first touch to the release the piece is never more than 30 mm from where the recording has it, "
                                    "and never turned more than 30 degrees from how the recording holds it."},
                "placed": {"final_xy_max_m": 0.04, "final_speed_max_m_s": 0.02, "what": "At the end the piece lies within 40 mm of where the recording sets it down, at rest."},
            },
            "points": "One point for every start and friction on which all three checks hold.",
            "of": len(STARTS_MM) * len(PAD_FRICTION),
            "board": {"starts": 12, "start_box_mm": 2.0,
                      "what": "A board entry is scored again on 12 starts inside the same 2 mm box, drawn from a seed derived from the policy."},
            "public": {"starts": 24, "start_box_mm": 2.0, "held_back": {"trials": 72, "pad_friction": [0.2, 0.8], "mass_kg": [0.03, 0.08]},
                       "what": "On the public board every entry is played on the same 240 trials, drawn from a secret of the judge: the 7 frictions above "
                               "on 24 starts inside the same 2 mm box, and 72 held-back trials with a fingertip friction between 0.2 and 0.8 and a piece of 30 to 80 g."},
        },
        "baseline": None, "starter": None, "examples": [],
        "open_question": "In our own short searches no policy passed at friction 0.15 or below. Whether one exists is not known.",
        "limits": LIMITS,
    }


def compare(old: simenv.HandObjectEnv, new, checks: dict) -> dict:
    """The same zero-residual replays in the scene the level came from and in the baked model."""
    from cyberstudio.play import sim
    same = cells = 0
    worst = 0.0
    for pad in identify.PAD_FRICTION:
        for start in identify.STARTS:
            a = simenv.rollout(old, sc=simenv.Scenario(dxy=start, tip_mu=pad), record=True)
            b = sim.rollout(new, sc=sim.Scenario(dxy=start, pad_friction=pad), record=True)
            ok = b["lift_m"] >= 0.5 * b["lift_ref_m"] and b["error_at_release_m"] <= 0.03 and b["final_xy_m"] <= 0.04   # the rule of simenv
            cells += 1
            same += int(ok == a["success"])
            worst = max(worst, float(np.abs(a["object"][:, :3] - b["record"]["object"][:, :3]).max()))
    return {"replays": cells, "same_outcome": same, "largest_object_gap_mm": round(worst * 1000, 3)}


def main() -> None:
    surface = f501.load_surface(); _, _, touch = f501.load_signals(); words = f501.load_words(); scene = f501.load_scene()
    window = annotate.grasp_window(touch, "left", 92.4)
    doc = annotate.build(words, touch, window)
    side = "left"
    rt = retarget.run(surface, doc, scene, annotate.contact_matrix(doc, side)[:, :5])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ref.npz"
        meta = retarget.write_reference(rt, scene, path)
        ref = dict(np.load(path, allow_pickle=True))
    env = simenv.HandObjectEnv(ref, meta, side)

    OUT.mkdir(parents=True, exist_ok=True)
    model_xml = bake_xml(env)
    # Never ship an obsolete or unverified thumb from an old recording.
    from cyberstudio.play.level import WUJI_SHA
    if hashlib.sha256(model_xml.encode("utf-8")).hexdigest()!=WUJI_SHA:
        raise ValueError("Only the approved Wuji 2.2 model can replace the current Pinch fixture")
    (OUT / "model.xml").write_text(model_xml, encoding="utf-8")
    (OUT / "reference.json").write_text(json.dumps(reference_doc(ref, side), separators=(",", ":")), encoding="utf-8")
    sha = lambda name: hashlib.sha256((OUT / name).read_bytes()).hexdigest()
    level = level_doc(env, meta, side, sha)
    write = lambda: (OUT / "level.json").write_text(json.dumps(level, indent=1) + "\n", encoding="utf-8")
    write()

    from cyberstudio.play import run, sim
    lv = play_level.load_level(LEVEL_ID)
    new = sim.LevelEnv(lv)
    check_model(env.model, new.model)
    if new.k_unpin != env.k_unpin:
        raise SystemExit("the baked level lets go of the pin at another step than the scene")
    print(json.dumps({"step": "bake", "model_bytes": len(model_xml), "bodies": int(new.model.nbody)}))
    print(json.dumps({"step": "compare", **compare(env, new, level["score"]["checks"])}))
    level["baseline"] = run.baseline(lv)
    write()
    print(json.dumps({"step": "baseline", **{k: level["baseline"][k] for k in ("points", "of", "by_friction")}}))

    steps = [max(0, level["timeline"]["first_touch_step"] - 20), level["timeline"]["first_touch_step"] + 6, level["timeline"]["release_step"], level["timeline"]["release_step"] + 26]
    starter = {"schema": policies.POLICY_SCHEMA, "kind": "schedule",
               "knots": [{"step": s, "action": STARTER_ACTION if 0 < i < 3 else {}} for i, s in enumerate(steps)]}
    scored = run.evaluate(lv, run._factory(lv, run.normalize(lv, starter)))
    level["starter"] = {
        "what": "A small policy to start from. From just before the first touch until the release it moves the wrist 4 mm along x and bends one joint "
                "of the middle finger. Joints left out are 0. Change the numbers and score again.",
        "policy": starter, **{k: scored[k] for k in ("points", "of", "by_friction")},
    }
    write()
    print(json.dumps({"step": "starter", **{k: scored[k] for k in ("points", "of", "by_friction")}}))
    # What ships next to the level: the two entries every board starts with, and a few rollouts to watch where
    # nothing can be simulated (the static copy of the screens).
    from cyberstudio.play import board
    entries = OUT / "entries"
    entries.mkdir(exist_ok=True)
    entry = lambda label, policy: json.dumps({"schema": board.ENTRY_SCHEMA, "level": LEVEL_ID, "label": label,
                                              "author": {"name": "CyberStudio", "declared": True}, "policy": policy}, indent=1) + "\n"
    (entries / "reference.json").write_text(entry("The reference alone: the recorded grasp on CyberDex, nothing added", policies.zero(env.joint_names)), encoding="utf-8")
    found = run.search(lv, rollouts=EXAMPLE_ROLLOUTS, seed=0)
    (entries / "random-search.json").write_text(entry(f"Built-in random search, seed 0, {EXAMPLE_ROLLOUTS} rollouts", found["policy"]), encoding="utf-8")
    got = run.evaluate(lv, run._factory(lv, run.normalize(lv, found["policy"])))
    level["examples"] = [{
        "id": "random-search", "title": f"Random search, {EXAMPLE_ROLLOUTS} rollouts", "entry": "entries/random-search.json",
        "what": "What the built-in search finds in about a minute: one joint offset, held from the first touch to the release, tuned to the public starts.",
        "command": f"cyberstudio play search --rollouts {EXAMPLE_ROLLOUTS} --seed 0",
        **{k: got[k] for k in ("points", "of", "grid", "by_friction")},
    }]
    write()
    print(json.dumps({"step": "example", **{k: got[k] for k in ("points", "of", "by_friction")}, "search_seconds": found["seconds"]}))

    lv = play_level.load_level(LEVEL_ID)
    ladder, base, mine = level["score"]["pad_friction"], level["baseline"]["grid"], got["grid"]
    # The same rollout without and with the example: the most slippery friction at which the example holds a start the reference loses.
    won = [(r, -i) for r in range(len(ladder)) for i in range(len(STARTS_MM)) if mine[r][i] and not base[r][i]]
    rung, start = (max(won)[0], -max(won)[1]) if won else (ladder.index(identify.MODEL_PAD_FRICTION), 0)
    shown = [("reference", rung, start), ("random-search", rung, start)]
    lost = next((r for r in range(len(ladder)) if not any(mine[r])), None)
    if lost is not None:
        shown.append(("random-search", lost, start))
    WEB.mkdir(parents=True, exist_ok=True)
    for old in WEB.glob("*.json"):
        old.unlink()
    index = {"schema": "cyberstudio.play-static/v1", "level": LEVEL_ID, "made_with": run.made_with(),
             "what": "Rollouts made when the level was made, for the copy of this screen that cannot simulate.", "replays": []}
    for name, r, s in shown:
        doc = run.replay(lv, run.policy_of(lv, name), start=s, pad_friction=ladder[r])
        for key, digits in (("pose", 4), ("object", 4), ("contact_point", 4), ("reference", 4), ("focus", 4), ("contact_force", 2)):
            doc[key] = [round(x, digits) for x in doc[key]]
        file = f"{LEVEL_ID}-{name}-{r}-{s}.json"
        (WEB / file).write_text(json.dumps({**doc, "run": name, "rung": r}, separators=(",", ":")), encoding="utf-8")
        index["replays"].append({"run": name, "rung": r, "start": s, "file": file, "ok": doc["verdict"]["ok"]})
    (WEB / f"{LEVEL_ID}.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"step": "replays", "files": [(x["file"], x["ok"], (WEB / x["file"]).stat().st_size) for x in index["replays"]]}))


if __name__ == "__main__":
    main()
