"""
Derive the vertex sets that give hand keypoints on the recorded body surface, and the scene excerpt for one segment.

Run once against a checkout of the CyberOrigin site; the outputs are small JSON files committed under `data/`:

    python derive.py --site /path/to/CyberStudio_Site

The surface has the fixed SMPL-X topology, so a vertex set found once holds for every frame. Fingertips are found
from the mesh alone: they are the points farthest from the torso along the surface.
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra

import f501


def _graph(verts: np.ndarray, faces: np.ndarray):
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    e = np.unique(np.sort(e, 1), axis=0)
    w = np.linalg.norm(verts[e[:, 0]] - verts[e[:, 1]], axis=1)
    g = sp.coo_matrix((w, (e[:, 0], e[:, 1])), shape=(len(verts),) * 2)
    return (g + g.T).tocsr(), e


def find_fingertips(surface: f501.Surface) -> dict:
    """Five fingertip vertices per hand: local maxima of the surface distance from the chest."""
    v = surface.vertices(0)
    g, e = _graph(v, surface.faces)
    nb = [[] for _ in range(len(v))]
    for a, b in e:
        nb[a].append(b); nb[b].append(a)
    chest = int(np.argmin(np.linalg.norm(v - [0, v[:, 1].mean() + 0.2, 0], axis=1)))
    d = dijkstra(g, indices=chest)
    tips = {"left": [], "right": []}
    for i in np.nonzero(np.isfinite(d) & (d > 0.6))[0]:
        ring = {i}
        for _ in range(3):
            ring |= {k for j in ring for k in nb[j]}
        if d[i] >= max(d[j] for j in ring) and v[i, 1] > -0.5:        # above the knees: hands, not toes
            tips["left" if v[i, 0] > 0 else "right"].append(int(i))
    for side, ids in tips.items():
        if len(ids) != 5:
            raise RuntimeError(f"expected 5 fingertips on the {side} hand, found {len(ids)}")
        # SMPL-X numbers the fingers index, middle, ring, little, then thumb.
        ids.sort()
        tips[side] = [ids[4]] + ids[:4]
    return tips


def hand_sets(surface: f501.Surface) -> dict:
    tips = find_fingertips(surface)
    out = {}
    for i, side in enumerate(f501.HANDS):
        spread = lambda f: np.linalg.norm(np.diff(surface.vertices(f)[tips[side]], axis=0), axis=1).sum()
        frames = range(0, surface.frames, 25)
        f_open = max(frames, key=spread)                              # measure on the most open hand
        v = surface.vertices(f_open)
        g, _ = _graph(v, surface.faces)
        d = dijkstra(g, indices=tips[side])                           # (5, vertices)
        own = d <= d.min(0) + 1e-9
        knuckles = {name: np.nonzero((np.abs(d[k] - 0.06) < 0.004) & own[k])[0].tolist() for k, name in enumerate(f501.FINGERS)}
        wrist = np.nonzero((np.abs(d[2] - 0.19) < 0.006) & (d.min(0) > 0.10))[0].tolist()
        out[side] = {"tips": tips[side], "knuckles": knuckles, "wrist": wrist, "measured_on_frame": int(f_open)}
    out["note"] = ("Vertex ids on the recorded SMPL-X surface. tips: fingertips thumb to little; knuckles: ring of vertices "
                   "6 cm from each tip along the surface; wrist: ring 19 cm from the middle fingertip. Found by derive.py.")
    return out


def _glb_mesh(path: Path):
    raw = path.read_bytes()
    n = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + n]); blob = raw[20 + n + 8:]
    def acc(i):
        a = doc["accessors"][i]; bv = doc["bufferViews"][a["bufferView"]]
        dt = {5126: "<f4", 5123: "<u2", 5125: "<u4"}[a["componentType"]]
        width = {"SCALAR": 1, "VEC3": 3}[a["type"]]
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        stride = bv.get("byteStride") or np.dtype(dt).itemsize * width
        rows = np.ndarray((a["count"], width), dt, blob, off, (stride, np.dtype(dt).itemsize))
        return np.array(rows)
    verts, faces = [], []
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            v = acc(prim["attributes"]["POSITION"]); f = acc(prim["indices"]).reshape(-1, 3) + sum(len(x) for x in verts)
            verts.append(v); faces.append(f)
    return np.concatenate(verts), np.concatenate(faces)


def scene_excerpt(site: Path, track_id: str = "08_tbase", obj: str = "base") -> dict:
    tracks = site / "public/cyberstudio/v2/assets3d/tracks"
    meta = json.loads((tracks / f"{track_id}.json").read_text())
    arr = np.fromfile(tracks / meta["bin"], "<f4").reshape(meta["frames"], meta["body_count"], 7)
    names = meta["bodies"]
    verts, faces = _glb_mesh(site / f"public/cyberstudio/v2/assets3d-hq/meshes/{obj}.glb")
    hull_v = np.unique(np.round(verts, 5), axis=0)
    pose0 = arr[0, names.index(obj)]
    return {
        "id": "f501_tbase", "segment": "s08_tbase", "label": meta["label"],
        "frame": "F501 digital twin: metres, +Z up",
        "source": "CyberOrigin site, F501 replay assets (track %s, mesh %s.glb)" % (track_id, obj),
        "table_top_z": next(s["z"] for s in meta["supports"] if s["type"] == "plane"),
        "object": {
            "name": obj, "vertices": hull_v.round(5).tolist(),
            "start_pos": [round(float(x), 5) for x in pose0[:3]],
            "start_quat_wxyz": [round(float(x), 6) for x in pose0[[6, 3, 4, 5]]],
            "note": "shape and start pose from the reconstructed scene; mass and friction are not measured",
        },
        "registration": {
            "note": ("palm positions of the published replay of the same seconds, used only to place the body-centred "
                     "hand track in the scene (one yaw and one shift)"),
            "t_f501_s": [round(t - f501.RECORD_OFFSET_S, 4) for t in meta["t_record"]],
            "left_palm": arr[:, names.index("left_palm"), :3].round(4).tolist(),
            "right_palm": arr[:, names.index("right_palm"), :3].round(4).tolist(),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--site", type=Path, required=True)
    args = ap.parse_args()
    f501.DATA.mkdir(exist_ok=True)
    surface = f501.load_surface(args.site / "public/media/cyber-x/scribe/f501-smplx.bin")
    (f501.DATA / "hand_vertex_sets.json").write_text(json.dumps(hand_sets(surface)) + "\n")
    (f501.DATA / "f501_tbase.scene.json").write_text(json.dumps(scene_excerpt(args.site)) + "\n")
    print("wrote", sorted(p.name for p in f501.DATA.iterdir()))


if __name__ == "__main__":
    main()
