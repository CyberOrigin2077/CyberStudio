"""
The hand twin of one sub-clip, for the Eval view: what the page needs to draw the person's hand and the simulated
CyberDex hand in one scene, on one clock.

  the person's hand   the recorded SMPL-X surface of the hand, placed in the scene by the registration the retarget
                      uses, with the 11 glove sites on it and the raw glove signal of every recording frame. This is
                      a replay of the recorded pose: nothing about it is simulated and it carries no force.
  CyberDex            the links of the simulated hand and where each one is at every step of the zero-residual replay,
                      once per set of contact parameters, with the contact point and force of each site.
  the piece           its collision hull, where the recording has it and where each replay has it.

Historical export in tools/pipeline/out/archive-twin. The live Pinch views use tools/play/wuji_twin.py.
The archive contains `scribe-twin.json` (header) and `scribe-twin.bin` (arrays).

    python twin.py            # rebuilds the twin of the default episode from the files already written by run.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import mujoco as mj
import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import ConvexHull

import annotate
import f501
import retarget
import simenv

FOREARM_M = 0.075        # how much of the forearm is drawn past the wrist ring; it fades out over this length
SITE_REACH_M = 0.011     # the surface around a glove site that lights up with it
MESH_CELL_M = 0.0016     # the links are simplified by clustering vertices on a grid of this size
# Where the six palm sites sit, as (share of the way from the wrist to a knuckle, which knuckle, shift toward the
# little finger in metres). The glove's own layout was not available: these positions are approximate.
PALM_SITES = {
    "inner_palm": (0.80, "index", 0.0), "center_palm": (0.55, "palm", 0.0), "outer_palm": (0.80, "little", 0.0),
    "palm_edge": (0.45, "little", 0.012), "palm_heel": (0.16, "palm", 0.0), "thumb_base": (0.45, "thumb", 0.0),
}


class Blob:
    """Arrays packed one after another, each described in the header by offset, type and shape."""

    def __init__(self) -> None:
        self.raw = bytearray()

    def put(self, array, dtype: str) -> dict:
        a = np.ascontiguousarray(array, dtype=dtype)
        at = len(self.raw)
        self.raw += a.tobytes()
        self.raw += b"\0" * (-len(self.raw) % 4)
        return {"offset": at, "type": dtype, "shape": list(a.shape)}


def _graph(verts: np.ndarray, faces: np.ndarray):
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    e = np.unique(np.sort(e, 1), axis=0)
    w = np.linalg.norm(verts[e[:, 0]] - verts[e[:, 1]], axis=1)
    g = sp.coo_matrix((w, (e[:, 0], e[:, 1])), shape=(len(verts),) * 2)
    return (g + g.T).tocsr()


def _normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    fn = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]])
    vn = np.zeros_like(verts)
    for k in range(3):
        np.add.at(vn, faces[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)


def _decimate(v: np.ndarray, f: np.ndarray, cell: float):
    """Vertex clustering on a grid. Returns triangle corner positions and normals, not indexed; hard edges stay hard."""
    _, inverse = np.unique(np.floor(v / cell).astype(np.int64), axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    n = inverse.max() + 1
    pos = np.zeros((n, 3)); np.add.at(pos, inverse, v); pos /= np.bincount(inverse, minlength=n)[:, None]
    tri = inverse[f]
    tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
    _, first = np.unique(np.sort(tri, axis=1), axis=0, return_index=True)
    tri = tri[np.sort(first)]
    fn = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    keep = np.linalg.norm(fn, axis=1) > 1e-12
    tri, fn = tri[keep], fn[keep]
    vn = np.zeros((n, 3))
    for k in range(3):
        np.add.at(vn, tri[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)
    flat = np.repeat(fn / np.linalg.norm(fn, axis=1, keepdims=True), 3, axis=0)
    smooth = vn[tri].reshape(-1, 3)
    sharp = np.sum(smooth * flat, axis=1) < np.cos(np.radians(38))
    return pos[tri].reshape(-1, 3), np.where(sharp[:, None], flat, smooth)


def human_hand(surface: f501.Surface, side: str, scene: dict, frames, touch: np.ndarray, origin: np.ndarray, blob: Blob) -> dict:
    """The recorded surface of one hand over `frames`, in the scene, with the glove sites and their signal."""
    sets = f501.load_hand_sets()[side]
    mine = f501.hand_track(surface, side); other = f501.hand_track(surface, "right" if side == "left" else "left")
    R, t, reg = retarget.register(mine, other, side, scene)
    flat = int(sets["measured_on_frame"])                       # the frame the vertex sets were measured on
    v0 = surface.vertices(flat)
    g = _graph(v0, surface.faces)
    from_tip = dijkstra(g, indices=sets["tips"][2])             # along the surface, from the middle fingertip
    ring = float(np.mean(from_tip[sets["wrist"]]))
    keep = np.flatnonzero(from_tip <= ring + FOREARM_M)
    index = np.full(len(v0), -1); index[keep] = np.arange(len(keep))
    faces = surface.faces[(index[surface.faces] >= 0).all(1)]
    faces = index[faces]
    fade = np.clip((ring + FOREARM_M - from_tip[keep]) / (FOREARM_M - 0.012), 0.0, 1.0)

    # glove sites: the five fingertips, and six points on the palm
    vs = v0[keep]; nrm = _normals(vs, faces)
    wrist = mine.wrist[flat]; kn = mine.knuckles[flat]
    F = retarget.hand_frame(wrist, kn)
    palmar = -F[:, 2] if side == "left" else F[:, 2]
    knuckle = {name: kn[i] for i, name in enumerate(f501.FINGERS)}; knuckle["palm"] = kn[1:].mean(0)
    site_vertex = [int(index[v]) for v in sets["tips"]]
    for name in f501.SITES[5:]:
        share, toward, out = PALM_SITES[name]
        want = wrist + share * (knuckle[toward] - wrist) + out * F[:, 1] + 0.02 * palmar
        ok = np.flatnonzero((nrm @ palmar > 0.2) & (fade >= 1.0))
        site_vertex.append(int(ok[np.argmin(np.linalg.norm(vs[ok] - want, axis=1))]))
    sub = _graph(vs, faces)
    near = dijkstra(sub, indices=site_vertex, limit=3 * SITE_REACH_M)
    glow = np.exp(-(near / SITE_REACH_M) ** 2)                 # (11, vertices); zero where the surface is out of reach
    glow[~np.isfinite(near)] = 0.0
    pairs = [(s, v, glow[s, v]) for s in range(len(site_vertex)) for v in np.flatnonzero(glow[s] > 0.04)]

    fr = np.arange(frames[0], frames[1] + 1)
    pos = np.stack([surface.vertices(int(f))[keep] @ R.T + t - origin for f in fr])
    span = float(np.abs(pos).max()) * 1.001
    h = f501.HANDS.index(side)
    on = np.stack([annotate.contact_mask(touch[:, h, s]) for s in range(len(f501.SITES))], 1)[fr]
    return {
        "what": "replay of the recorded hand surface (SMPL-X); not simulated, no force",
        "frames": [int(frames[0]), int(frames[1])], "frame_s": f501.STEP, "vertices": int(len(keep)), "triangles": int(len(faces)),
        "registration": reg,
        "positions": {**blob.put(np.round(pos / span * 32767), "<i2"), "scale": span / 32767},
        "faces": blob.put(faces, "<u2"), "fade": blob.put(np.round(fade * 255), "u1"),
        "sites": list(f501.SITES), "site_vertex": site_vertex,
        "site_note": "fingertip sites are the fingertip vertices; the six palm sites are placed by rule and are approximate",
        "glow": {"site": blob.put([p[0] for p in pairs], "u1"), "vertex": blob.put([p[1] for p in pairs], "<u2"),
                 "weight": blob.put(np.round(np.array([p[2] for p in pairs]) * 255), "u1")},
        "signal": blob.put(touch[fr, h], "<f4"), "contact": blob.put(on, "u1"),
        "signal_note": "display scale of the raw glove signal; not calibrated to force",
        "threshold": {"on": annotate.ON, "off": annotate.OFF},
    }


def robot_hand(env: simenv.HandObjectEnv, scenarios: dict, origin: np.ndarray, blob: Blob) -> dict:
    """The links of the simulated hand, and one zero-residual replay per scenario."""
    m, d = env.model, env.data
    ids = [b for b in range(1, m.nbody) if m.body(b).name not in ("object", "holder")]
    index = {b: i for i, b in enumerate(ids)}
    site_of = {}
    for gi in range(m.ngeom):
        if int(m.geom_bodyid[gi]) in index:
            site_of[int(m.geom_bodyid[gi])] = int(env.geom_site[gi])
    children = {b: [c for c in ids if m.body_parentid[c] == b] for b in ids}
    bodies = [{"name": m.body(b).name, "site": site_of.get(b, 5),
               "pad": bool(site_of.get(b, 5) < 5 and not children[b])} for b in ids]      # the last link of a finger carries the pad
    meshes = []
    for gi in range(m.ngeom):
        b = int(m.geom_bodyid[gi])
        if b not in index or m.geom_type[gi] != mj.mjtGeom.mjGEOM_MESH or m.geom_contype[gi] != 0:
            continue
        mid = int(m.geom_dataid[gi])
        v = m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid] + m.mesh_vertnum[mid]].astype(float)
        f = m.mesh_face[m.mesh_faceadr[mid]:m.mesh_faceadr[mid] + m.mesh_facenum[mid]]
        Rg = np.zeros(9); mj.mju_quat2Mat(Rg, m.geom_quat[gi])
        v = v @ Rg.reshape(3, 3).T + m.geom_pos[gi]             # MuJoCo re-centres meshes; back into the body frame
        corners, normals = _decimate(v, f, 2 * MESH_CELL_M if m.body(b).name.endswith("forearm") else MESH_CELL_M)
        lo = corners.min(0); scale = float((corners.max(0) - lo).max()) / 65535
        meshes.append({"body": index[b], "count": int(len(corners)), "origin": [float(x) for x in lo], "scale": scale,
                       "light": bool(m.geom_rgba[gi][0] > 0.8),
                       "positions": blob.put(np.round((corners - lo) / scale), "<u2"), "normals": blob.put(np.round(normals * 127), "i1")})
    tips = [{"body": index[int(m.site_bodyid[s])], "pos": [float(x) for x in m.site_pos[s]]} for s in env.tip_sites]

    runs = {}
    for name, sc in scenarios.items():
        env.reset(sc)
        K = env.K
        pose = np.zeros((K, len(ids), 7)); obj = np.zeros((K, 7)); at = np.zeros((K, 6, 3)); push = np.zeros((K, 6, 3))
        for k in range(K):
            env.step(k)
            pose[k, :, :3] = d.xpos[ids] - origin; pose[k, :, 3:] = d.xquat[ids]
            obj[k] = env.object_pose(); obj[k, :3] -= origin
            total = np.zeros(6); buf = np.zeros(6)
            for i in range(d.ncon):
                c = d.contact[i]
                if c.geom1 == env.obj_geom:
                    s, sign = env.geom_site[c.geom2], 1.0
                elif c.geom2 == env.obj_geom:
                    s, sign = env.geom_site[c.geom1], -1.0
                else:
                    continue
                if s < 0:
                    continue
                mj.mj_contactForce(m, d, i, buf)
                fn = max(buf[0], 0.0)
                at[k, s] += fn * (np.asarray(c.pos) - origin); push[k, s] += fn * sign * np.asarray(c.frame[:3]); total[s] += fn
            hit = total > simenv.CONTACT_MIN_N
            at[k, hit] /= total[hit, None]; at[k, ~hit] = 0.0; push[k, ~hit] = 0.0
        runs[name] = {"pad_friction": 0.3 if sc.tip_mu is None else sc.tip_mu, "object_mass_kg": sc.mass,
                      "pose": blob.put(pose, "<f4"), "object": blob.put(obj, "<f4"),
                      "contact_point": blob.put(at, "<f4"), "contact_force": blob.put(push, "<f4")}
    return {
        "what": "CPU MuJoCo, zero residual: the joint servos follow the retargeted reference; no trained policy",
        "bodies": bodies, "meshes": meshes, "tips": tips, "sites": list(simenv.SITES),
        "pose_layout": "per step and body: position xyz in the scene, quaternion wxyz",
        "contact_layout": "per step and site: where the piece presses on the hand, and the normal force on the hand in newtons",
        "runs": runs,
    }


def build(surface: f501.Surface, rt, scene: dict, env: simenv.HandObjectEnv, touch: np.ndarray, scenarios: dict) -> tuple:
    """Header and bytes of the twin. `scenarios` maps a name to the `simenv.Scenario` of a replay."""
    p0 = env.obj_ref[0, :3]
    origin = np.array([p0[0], p0[1], float(env.meta["table_top_z"])])          # the table under the piece is the origin of the page's scene
    blob = Blob()
    hull = ConvexHull(np.asarray(scene["object"]["vertices"], float))
    tri = hull.simplices.copy()
    centre = hull.points[hull.vertices].mean(0)
    for i, (a, b, c) in enumerate(hull.points[tri]):                           # wind every triangle outward
        if np.cross(b - a, c - a) @ (a - centre) < 0:
            tri[i, 1], tri[i, 2] = tri[i, 2], tri[i, 1]
    dt = rt.report["reference"]["dt"] / rt.report["reference"]["slow"]
    shift = lambda poses: np.c_[poses[:, :3] - origin, poses[:, 3:]]
    focus = 0.5 * (env.tips_ref.mean(1) + env.obj_ref[:, :3]) - origin
    for _ in range(3):                                                         # a calm path for the camera to follow
        focus = np.stack([np.convolve(np.pad(focus[:, a], 20, mode="edge"), np.ones(41) / 41, mode="valid") for a in range(3)], 1)
    doc = {
        "schema": "cyberstudio.hand_twin/v1", "episode": env.meta.get("episode"), "hand": rt.side,
        "frame": "metres, +Z up; the origin is the table under the piece at its start",
        "window_s": env.meta["window_s"], "step_s": round(dt, 5), "steps": int(env.K), "unpin_step": int(env.k_unpin),
        "bin": "scribe-twin.bin",
        "human": human_hand(surface, rt.side, scene, rt.frames, touch, origin, blob),
        "object": {"name": scene["object"]["name"], "what": "the collision hull of the piece",
                   "vertices": blob.put(hull.points, "<f4"), "faces": blob.put(tri, "<u2"),
                   "recorded": blob.put(shift(rt.obj_frames), "<f4"), "reference": blob.put(shift(env.obj_ref), "<f4"),
                   "pose_layout": "position xyz, quaternion wxyz; `recorded` per recording frame, `reference` per step"},
        "robot": robot_hand(env, scenarios, origin, blob),
        "focus": blob.put(focus, "<f4"),
        "limits": ["The person's hand is the recorded pose played back. It is not simulated and shows no force.",
                   "The glove signal is raw and uncalibrated: it says when a site touches, not how hard.",
                   "The six palm sites are placed on the surface by rule; the glove's own layout was not used.",
                   "Forces on CyberDex are simulated."],
    }
    doc["bin_sha256"] = hashlib.sha256(bytes(blob.raw)).hexdigest()
    return doc, bytes(blob.raw)


def write(surface, rt, scene, env, touch, scenarios, out: Path = Path(__file__).resolve().parent / "out" / "archive-twin") -> dict:
    if out.resolve() == f501.BUNDLE.resolve():
        raise ValueError("The current Pinch renderer uses tools/play/wuji_twin.py.")
    out.mkdir(parents=True, exist_ok=True)
    doc, raw = build(surface, rt, scene, env, touch, scenarios)
    (out / doc["bin"]).write_bytes(raw)
    (out / "scribe-twin.json").write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    return {"vertices": doc["human"]["vertices"], "links": len(doc["robot"]["bodies"]), "runs": list(doc["robot"]["runs"]),
            "bytes": len(raw)}


if __name__ == "__main__":
    _surface = f501.load_surface(); _, _, _touch = f501.load_signals(); _scene = f501.load_scene()
    _window = annotate.grasp_window(_touch, "left", 92.4)
    _doc = annotate.build(f501.load_words(), _touch, _window)
    _rt = retarget.run(_surface, _doc, _scene, annotate.contact_matrix(_doc, "left")[:, :5])
    _path = Path(__file__).resolve().parent / "out" / ("ref_%s%05d.npz" % ("L", _window["grasp_frames"][0]))
    _ref = dict(np.load(_path, allow_pickle=True)); _meta = json.loads(str(_ref["meta"]))
    _env = simenv.HandObjectEnv(_ref, _meta, "left")
    _runs = {"model": simenv.Scenario()}
    _fit = f501.BUNDLE / "scribe-fit.json"
    if _fit.is_file() and json.loads(_fit.read_text(encoding="utf-8")).get("fitted"):
        _runs["fit"] = simenv.Scenario(tip_mu=json.loads(_fit.read_text(encoding="utf-8"))["fitted"]["pad_friction"])
    print(json.dumps(write(_surface, _rt, _scene, _env, _touch, _runs)))
