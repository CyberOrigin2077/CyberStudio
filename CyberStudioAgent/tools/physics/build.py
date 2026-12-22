"""Regenerates the recorded physics scenes served by the workspace at /physics.

    python tools/physics/build.py            # hand mesh and all scenes
    python tools/physics/build.py lab        # one part: lab, xmas, soft, or hand
    python tools/physics/build.py --coarse   # coarse soft bodies, for a quick look

"lab" and "xmas" follow the backdrop of the workspace. "soft" holds the deformable-object probes, which the page
lists under both.

Needs mujoco (4.x), numpy and scipy. Output goes to cyberstudio/web/assets/physics/ and is committed, so the
workspace itself needs none of them. The soft-body probes take a few minutes each.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import time
from pathlib import Path

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probes  # noqa: E402
from materials import MATERIALS, SOURCES  # noqa: E402
from rig import Rig  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "cyberstudio" / "web" / "assets" / "physics"

LIMITS = [
    "Recorded simulation (MuJoCo, CPU), driven by a fixed script. Not a learned policy and not a real hand.",
    "Contact forces are simulated. They are not CyberGlove readings and not measurements.",
    "Material numbers are typical handbook values unless marked observed. None was measured on our objects or with our fingertip pads.",
    "Each check compares the simulation with a number known in advance: the material table, a weight, a textbook formula. "
    "It shows the simulation is consistent with what it was given, not that it matches a real object.",
    "The wrist is an ideal scripted rig. Finger servo gains and force limits are placeholders. The links of the hand do not collide with each other.",
    "Soft bodies are linear-elastic tetrahedral meshes: no plasticity, no viscoelastic creep, no foam collapse, and they soften at large strain.",
    "Friction is the solver's Coulomb model with one coefficient per pair, slightly softened: no difference between static and sliding friction, and objects creep a little before they slide.",
]

SCENES = {
    "lab": {
        "title": "Chemistry lab bench",
        "probes": [
            ("friction", "Friction strip", "The index fingertip is pressed down with 2 N and dragged over PTFE, brushed stainless steel and a nitrile rubber mat. "
             "The friction force steps as the fingertip crosses from one material to the next; the normal force does not.",
             lambda coarse: probes.friction_strip(["ptfe", "steel", "nitrile"])),
            ("press-silicone", "Press a silicone stopper", "The fingertip presses a block of soft silicone with a force ramp to 6 N, holds, and lets go. "
             "Silicone is stiff for a soft material: the block dents by about a millimetre, bulges sideways a little and springs back.",
             lambda coarse: probes.press_soft("silicone", 6.0, count=(7, 7, 4) if coarse else (9, 9, 5))),
            ("press-sponge", "Press a damp sponge", "The same press with 2 N on a sponge that is seventeen times softer than the silicone. A third of the force sinks the fingertip several times deeper.",
             lambda coarse: probes.press_soft("sponge", 2.0, count=(7, 7, 4) if coarse else (9, 9, 5))),
            ("pinch-glass", "Pinch and lift a glass block", "Thumb against index and middle finger on a borosilicate glass block held by a fixture. The thumb closes to a set force, "
             "the fixture lets go and the hand lifts. Then the thumb force is ramped down. The block stays until friction on its two faces can no longer carry its weight, and slides out.",
             lambda coarse: probes.pinch_lift("glass")),
        ],
    },
    "xmas": {
        "title": "Christmas living room",
        "probes": [
            ("friction", "Friction strip", "The index fingertip is pressed down with 2 N and dragged over coated wrapping paper, varnished oak and wool felt. "
             "The friction force steps as the fingertip crosses from one material to the next; the normal force does not.",
             lambda coarse: probes.friction_strip(["wrap", "oak", "felt"])),
            ("press-plush", "Press a plush toy", "The fingertip presses a soft toy, modelled as one soft solid, with a force ramp to 1 N, holds, and lets go.",
             lambda coarse: probes.press_soft("plush", 1.0, count=(7, 7, 4) if coarse else (9, 9, 5))),
            ("flap", "Open a carton flap", "The fingertip pushes a carton flap open along an arc about its crease, then lets go. The crease has dry friction and no spring-back, "
             "so the flap stays where it is left. The torque from the fingertip equals crease friction plus the weight of the flap.",
             lambda coarse: probes.carton_flap()),
            ("pinch-giftbox", "Pinch and lift a gift box", "Thumb against index and middle finger on a small gift box held by a fixture. The thumb closes to a set force, "
             "the fixture lets go and the hand lifts. Then the thumb force is ramped down. The box is lighter than the glass block but more slippery, and slides out once friction on its two faces can no longer carry its weight.",
             lambda coarse: probes.pinch_lift("giftbox")),
        ],
    },
    "soft": {
        "title": "Deformable objects",
        "limits": {2: "The numbers of the foam slice are marked assumed: placeholders picked in a plausible range, not handbook values. None was measured on our objects or with our fingertip pads.",
                   5: "Soft bodies are linear-elastic solids: no plasticity, no viscoelastic creep, no foam collapse, no tearing, and they soften at large strain. "
                      "The foam slice is a grid of quadratic cells, because a mesh of linear tetrahedra of the same size bends far too stiffly."},
        "probes": [
            ("bend-foam", "Bend a foam slice", "A slice of soft foam, a stand-in for a slice of bread, is held in a clamp at one end. Its support is lowered away and it sags under its own weight. "
             "Then the index fingertip pushes the free end down by a centimetre, holds, and lets go. The force is a few hundredths of a newton. "
             "The fingertip feels the slice stiffer than a level beam would be, because the slice already hangs at an angle and the pad's friction holds its end back.",
             lambda coarse: probes.bend_foam(cells=(5, 2, 1), count=(16, 9, 4)) if coarse else probes.bend_foam()),
            ("pinch-foam", "Pinch and bend a foam slice", "The same slice stands in a clamp. Thumb against index and middle finger pinch it near its top with 0.5 N, "
             "then the hand carries the pinch 8 mm towards the thumb and 8 mm towards the fingers, which bends the slice, and lets go. "
             "While the slice is bent, the forces on its two faces differ: the difference is what bends it.",
             lambda coarse: probes.pinch_foam()),
        ],
    },
}

def clean(x):
    """JSON-ready: numpy scalars to Python, NaN to None."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def build_scene(scene_id, coarse=False):
    spec = SCENES[scene_id]
    limits = [spec.get("limits", {}).get(i, text) for i, text in enumerate(LIMITS)]
    out = {"format": "cyberstudio.physics/1", "scene": scene_id, "title": spec["title"], "coarse": coarse,
           "engine": {"name": "MuJoCo", "version": mj.__version__, "device": "CPU"},
           "limits": limits, "sources": SOURCES, "materials": {}, "probes": []}
    for pid, title, summary, run in spec["probes"]:
        t0 = time.time()
        rec, _ = run(coarse)
        rec.update({"id": pid, "title": title, "summary": summary})
        for m in rec["materials"]:
            out["materials"][m] = MATERIALS[m]
        out["probes"].append(rec)
        failed = [c["label"] for c in rec["checks"] if not c["pass"]]
        print(f"  {scene_id}/{pid}: {rec['frames']} frames, {len(rec['checks'])} checks, {len(failed)} failed, {time.time() - t0:.0f} s", flush=True)
        for c in rec["checks"]:
            print(f"      {'ok  ' if c['pass'] else 'FAIL'} {c['label']}: expected {c['expected']} measured {c['measured']} {c['unit']}", flush=True)
    body = json.dumps(clean(out), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / f"{scene_id}.json.gz", "wb") as fh:
        with gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:      # mtime 0: the same recording gives the same bytes
            gz.write(body)
    print(f"  wrote {scene_id}.json.gz: {len(body) / 1e6:.2f} MB of JSON, {(OUT / f'{scene_id}.json.gz').stat().st_size / 1e6:.2f} MB on disk, sha256 {hashlib.sha256(body).hexdigest()[:16]}")


def decimate(v, f, cell):
    """Vertex clustering on a grid of `cell` metres. Returns triangle corner positions and normals, not indexed."""
    key = np.floor(v / cell).astype(np.int64)
    _, inverse = np.unique(key, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    n = inverse.max() + 1
    pos = np.zeros((n, 3))
    np.add.at(pos, inverse, v)
    pos /= np.bincount(inverse, minlength=n)[:, None]
    tri = inverse[f]
    tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
    _, first = np.unique(np.sort(tri, axis=1), axis=0, return_index=True)
    tri = tri[np.sort(first)]
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    fn = np.cross(b - a, c - a)                       # length is twice the area, so sums are area-weighted
    keep = np.linalg.norm(fn, axis=1) > 1e-12
    tri, fn = tri[keep], fn[keep]
    vn = np.zeros((n, 3))
    for k in range(3):
        np.add.at(vn, tri[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)
    unit = fn / np.linalg.norm(fn, axis=1, keepdims=True)
    corners = pos[tri].reshape(-1, 3)
    smooth = vn[tri].reshape(-1, 3)
    flat = np.repeat(unit, 3, axis=0)
    sharp = np.sum(smooth * flat, axis=1) < np.cos(np.radians(38))     # keep hard edges hard
    normals = np.where(sharp[:, None], flat, smooth)
    return corners, normals


def export_hand():
    """Kinematic tree and display meshes of the simulated hand, taken from the model the probes run on."""
    rig = Rig(hand_pos=(0, 0, 0), hand_quat=(1, 0, 0, 0))
    m, d = rig.m, rig.d
    root = m.body("wrist_base").id
    ids = [root] + sorted(rig.hand_bodies)
    index = {b: i for i, b in enumerate(ids)}
    bodies = []
    for b in ids:
        joint = None
        for k, j in enumerate(rig.hinges):
            if m.jnt_bodyid[j] == b:
                assert not np.any(m.jnt_pos[j]), "joint anchors are expected at the body origin"
                joint = {"axis": [round(float(x), 6) for x in m.jnt_axis[j]], "q": k, "name": m.joint(j).name, "range": [round(float(x), 4) for x in m.jnt_range[j]]}
        bodies.append({"name": m.body(b).name, "parent": index.get(int(m.body_parentid[b]), -1),
                       "pos": [round(float(x), 7) for x in m.body_pos[b]], "quat": [round(float(x), 7) for x in m.body_quat[b]], "joint": joint})
    blob, meshes = bytearray(), []
    for g in range(m.ngeom):
        b = int(m.geom_bodyid[g])
        if b not in index or m.geom_type[g] != mj.mjtGeom.mjGEOM_MESH or m.geom_contype[g] != 0:
            continue
        mid = int(m.geom_dataid[g])
        v = m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid] + m.mesh_vertnum[mid]].astype(float)
        f = m.mesh_face[m.mesh_faceadr[mid]:m.mesh_faceadr[mid] + m.mesh_facenum[mid]]
        R = np.zeros(9)
        mj.mju_quat2Mat(R, m.geom_quat[g])
        v = v @ R.reshape(3, 3).T + m.geom_pos[g]     # MuJoCo re-centres meshes; this puts the vertices back in the body frame
        corners, normals = decimate(v, f, 0.003 if m.body(b).name.endswith("forearm") else 0.0013)
        lo = corners.min(axis=0)
        scale = float((corners.max(axis=0) - lo).max()) / 65535
        meshes.append({"body": index[b], "offset": len(blob), "count": len(corners), "origin": [float(x) for x in lo], "scale": scale,
                       "color": [round(float(x), 4) for x in m.geom_rgba[g][:3]], "source_triangles": int(len(f))})
        blob += np.round((corners - lo) / scale).astype("<u2").tobytes()
        blob += np.round(normals * 127).astype("i1").tobytes()
        blob += b"\0" * (-len(blob) % 4)

    # A pose with known fingertip positions, so a reader of this file can test its forward kinematics.
    rng = np.random.default_rng(7)
    w = rig.wrist_adr
    quat = rng.normal(size=4)
    d.qpos[w:w + 3] = [0.12, -0.05, 0.21]
    d.qpos[w + 3:w + 7] = quat / np.linalg.norm(quat)
    for j in rig.hinges:
        lo, hi = m.jnt_range[j]
        d.qpos[m.jnt_qposadr[j]] = rng.uniform(lo, hi)
    mj.mj_kinematics(m, d)
    frame = [float(x) for x in d.qpos[w:w + 7]] + [float(d.qpos[m.jnt_qposadr[j]]) for j in rig.hinges]
    tips = [{"body": index[int(m.site_bodyid[s])], "pos": [float(x) for x in m.site_pos[s]], "world": [float(x) for x in d.site_xpos[s]]} for s in rig.tip.values()]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "hand_right.bin").write_bytes(bytes(blob))
    head = {"format": "cyberstudio.hand/1", "side": "right", "source": "CyberDex v1 simulation model (the links the probes collide with)",
            "frame_layout": "wrist position xyz, wrist quaternion wxyz, then one angle per joint in `q` order",
            "bodies": bodies, "meshes": meshes, "bin": "hand_right.bin", "bin_sha256": hashlib.sha256(bytes(blob)).hexdigest(),
            "mesh_layout": "per mesh at `offset`: count x 3 uint16 positions (origin + value x scale, metres, body frame), then count x 3 int8 normals (/127), padded to 4 bytes",
            "fk_check": {"frame": frame, "tips": tips}}
    (OUT / "hand_right.json").write_text(json.dumps(head, separators=(",", ":")) + "\n")
    print(f"  wrote hand_right: {len(bodies)} bodies, {len(meshes)} meshes, {sum(x['count'] for x in meshes) // 3} triangles "
          f"(from {sum(x['source_triangles'] for x in meshes)}), {len(blob) / 1e6:.2f} MB")


def main(argv):
    coarse = "--coarse" in argv
    what = [a for a in argv if not a.startswith("--")] or ["hand", "lab", "xmas", "soft"]
    for name in what:
        print(name, flush=True)
        if name == "hand":
            export_hand()
        else:
            build_scene(name, coarse)


if __name__ == "__main__":
    main(sys.argv[1:])
