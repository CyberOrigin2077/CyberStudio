"""The whole-body runs of recording F501, for the 3D view of CyberMimic, Whole body.

    python body.py --package CyberStudio        writes web/assets/f501/body.json, body.bin and body-TASK-HANDS.bin

The package has every run as poses of all bodies at 25 frames per second, taken from the simulation. This packs them as hands.py
does. Chair, tables, bottle and the other things are the shapes of room.bin, which must be there already; only the robot and
what the two packages have in different sizes is written here. The room around it comes from salon.py and shares the axes of
these runs. Needs numpy, scipy, fast_simplification, and what hands.py needs."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

import fast_simplification
import numpy as np

from hands import OUT, carry_normals, corner_normals, pack_motion, pack_shapes, rot, smooth, welded

FPS = 25
KEPT, SMALL = .22, 500            # the share of the robot's triangles that is drawn, and the size below which a part stays whole
RUNS = {   # poses, and the folder with the shapes they belong to
    "ignite-cyberdex": ("library/cyberdex-flow", "studio"), "ignite-wuji2": ("library/wuji2-01_ignite",) * 2,
    "chair-cyberdex": ("studio", "studio"), "chair-wuji2": ("library/wuji2-02_chair",) * 2,
    "boxes-cyberdex": ("library/cyberdex-03_boxes",) * 2, "boxes-wuji2": ("library/wuji2-03_boxes",) * 2,
    "wine-cyberdex": ("library/cyberdex-04_wine",) * 2, "wine-wuji2": ("library/wuji2-04_wine",) * 2}
PHONE = {"tel": [-1.37451, -2.87055, 1.23, .99987, 0, 0, -.01604], "receiver": [-1.37797, -2.90256, 1.27775, .99987, 0, 0, -.01604]}
OWN = ("box0", "box1", "cake", "front", "back", "wax1", "wax2", "wax3")     # in room.bin too, but not in the same size
SEAT = (.37, -.51, .453)                                                   # a stand-in for the cushion, never drawn
CABINET = (-.9112, -2.8477, .5688)                                         # the fireplace of the room stands there
# The camera: seconds, direction from camera to robot (degrees), tilt, distance, height of the point it looks at.
VIEW = {"ignite": [(0, -116, -10, 2.5, 1.08), (21, -116, -10, 2.5, 1.08), (26, -40, -17, 2.7, .95)],
        "chair": [(0, 73, -14, 2.7, .88)], "boxes": [(0, 20, -17, 2.7, .85)], "wine": [(0, 20, -18, 2.1, .95)]}
# How wide each glass is inside, millimetres above its origin and radius, and how high its rim is.
GLASS = {"glassA": ([[0, 10], [10, 15], [20, 21], [30, 25], [40, 28], [50, 31], [60, 33], [70, 33]], .114419445),
         "glassB": ([[-10, 10], [0, 23], [10, 30], [20, 34], [30, 37], [40, 39], [50, 39]], .113760762)}


def label(name):
    return {"glue": "gluegun_body"}.get(name.removeprefix("room_"), name.removeprefix("room_"))


def joined(v, f):
    """The same shape with one vertex where several lie on the same point, so that reducing it does not tear it open."""
    v, same = np.unique(np.round(v, 6), axis=0, return_inverse=True)
    f = same.reshape(-1)[f]
    return v, f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]


def plain_shape(kind, size):
    """A box or a cylinder as triangles."""
    if kind == 6:
        v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * size
        return v, np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    assert kind == 5, kind
    a = np.arange(24) / 24 * 2 * np.pi
    v = np.array([[r * np.cos(t), r * np.sin(t), h] for r, h in ((0, -size[1]), (size[0], -size[1]), (size[0], size[1]), (0, size[1])) for t in a])
    i, j = np.meshgrid(np.arange(3), np.arange(24), indexing="ij")
    p, q = (i * 24 + j).ravel(), (i * 24 + (j + 1) % 24).ravel()
    return v, np.r_[np.c_[p, q, q + 24], np.c_[p, q + 24, p + 24]]


class Shapes:
    """The shapes of one folder. The robot is reduced here from the full ones, which keeps its shell whole; the things come
    reduced with the package. Either way the full shape says how the surface catches the light."""

    def __init__(self, folder: Path):
        self.small, self.full = (json.loads((folder / f"{n}.json").read_text()) for n in ("detail", "scene"))
        self.small_data, self.full_data = (gzip.decompress((folder / f"{n}.gz").read_bytes()) for n in ("detail", "mesh"))
        self.bodies = self.small["bodies"]
        self.items = {}
        for body, name, kind, mesh, p, q, size, color in self.small["items"]:
            self.items.setdefault((body, label(name)), []).append((kind, mesh, np.array(p), np.array(q), size, color))

    @staticmethod
    def mesh(doc, data, k):
        at, n, f = doc["meshes"][str(k)]
        return np.frombuffer(data, "<f4", n * 3, at).reshape(-1, 3).astype(float), np.frombuffer(data, "<u4", f * 3, at + n * 12).reshape(-1, 3).astype(int)

    def surface(self, item, robot):
        kind, k, p, q, size, color = item
        v, f = self.mesh(self.small, self.small_data, k) if kind == 7 else plain_shape(kind, size)
        if kind == 7 and robot:
            w, g = joined(*self.mesh(self.full, self.full_data, k))
            v, f = w, g
            if len(g) > SMALL:
                v, f = fast_simplification.simplify(w.astype(np.float32), g.astype(np.int32), target_count=max(SMALL, int(len(g) * KEPT)))
                v, f = v.astype(float), f.astype(int)
        fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        f, fn = (x[np.linalg.norm(fn, axis=1) > 1e-14] for x in (f, fn))
        nrm = corner_normals(v, f)
        if kind == 7:
            w, g = joined(*self.mesh(self.full, self.full_data, k))
            if len(g) > len(f) * 1.2:
                full = carry_normals(v[f.reshape(-1)], fn / np.linalg.norm(fn, axis=1, keepdims=True), corner_normals(w, g), w[g.reshape(-1)])
                nrm = np.where(full.any(1)[:, None], full, nrm)
        if robot and max(color[:3]) - min(color[:3]) < .12:   # the shell, its darker panels, and the joints between them
            color = (.91, .914, .898) if color[0] > .85 else (.749, .792, .784) if color[0] > .65 else (.137, .165, .173)
        turn = rot(q)
        return welded(turn.apply(v) + p, f.reshape(-1), turn.apply(nrm), np.array(color))


def pour(poses, at, count):
    """The wine as the package estimates it: drops leave the tilted bottle, fall freely, and count where they pass a rim.
    Returns millilitres per frame and glass, and the drops of each frame (x, y, z, radius, glass or -1)."""
    def along(name, height):
        q = rot(poses[:, at[name], 3:])
        axis = q.apply([0, 0, 1])
        return poses[:, at[name], :3] + axis * height, axis

    spout, axes = along("bottle", .154)
    rims = [along(g, GLASS[g][1])[0] for g in GLASS]
    ml, drops = np.zeros((count, 2)), [[] for _ in range(count)]
    for i in range(count - 1):
        for j in range(20):
            u = j / 20
            axis = axes[i] * (1 - u) + axes[i + 1] * u
            axis /= np.linalg.norm(axis)
            rate = min(1, -2 * axis[2])
            if rate <= 0:
                continue
            start, glass = spout[i] * (1 - u) + spout[i + 1] * u, -1
            for k in range(i + (j > 0), min(count - 1, i + 10) + 1):
                t = (k - i - u) / FPS
                p = start + axis * .24 * t - [0, 0, 4.905 * t * t]
                if glass < 0:
                    for g, rim in enumerate(rims):
                        if p[2] <= rim[k, 2] and np.hypot(*(p - rim[k])[:2]) < .024:
                            glass = g
                            ml[k, g] += .112 * rate
                            break
                if p[2] < (.736 if glass < 0 else rims[glass][k, 2] - .116):
                    break
                drops[k].append((*p, .0051 * np.sqrt(rate), glass))
    return np.cumsum(ml, axis=0), drops


def keyed(keys, seconds):
    """The camera between its keys, eased."""
    t = np.array([k[0] for k in keys], float)
    out = []
    for c in range(1, 5):
        x = np.array([k[c] for k in keys], float)
        if len(keys) == 1:
            out.append(np.full(len(seconds), x[0]))
            continue
        i = np.clip(np.searchsorted(t, seconds, side="right") - 1, 0, len(t) - 2)
        w = np.clip((seconds - t[i]) / (t[i + 1] - t[i]), 0, 1)
        w = w * w * (3 - 2 * w)
        out.append(x[i] * (1 - w) + x[i + 1] * w)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--package", type=Path, required=True)
    root = ap.parse_args().package
    room = json.loads((OUT / "room.json").read_text())
    known = {b["name"]: i for i, b in enumerate(room["bodies"]) if not b["hand"]}
    folders = {f: Shapes(root / f) for f in dict.fromkeys(f for _, f in RUNS.values())}
    bodies, groups, seen, runs = [], {}, {}, {}

    def body(name, robot=False, shared=None):
        bodies.append({"name": name, "robot": robot, **({"room": shared} if shared is not None else {})})
        return len(bodies) - 1

    def look_up(shapes, key):
        """The number of this body in the document. The first run that has it brings its shapes along."""
        name, items = key[1], shapes.items[key]
        if name in known and name not in OWN:
            return seen[name] if name in seen else seen.setdefault(name, body(name, shared=known[name]))
        same = (name, json.dumps([[i[0], i[2].round(4).tolist(), i[3].round(4).tolist(), np.round(i[4], 4).tolist()] for i in items]))
        if same not in seen:
            robot = name not in OWN
            seen[same] = body(name, robot=robot)
            groups[seen[same], "solid"] = [shapes.surface(i, robot) for i in items]
        return seen[same]

    slab = [(kind, mesh, p, q, size, (.89, .843, .769)) for (b, _), items in folders["studio"].items.items() if b == 0
            for kind, mesh, p, q, size, _ in items if abs(p[2] - CABINET[2]) > .1 and abs(p[2] - SEAT[2]) > .1]
    assert len(slab) == 1
    top = body("mantel_top")
    groups[top, "solid"] = [folders["studio"].surface(slab[0], False)]
    flames = [body(f"burn{i}") for i in range(4)]
    for run, (motion, folder) in RUNS.items():
        shapes, task = folders[folder], run.split("-")[0]
        poses = np.frombuffer(gzip.decompress((root / (motion + ("/reference.gz" if motion == "studio" else "/motion.gz"))).read_bytes()), "<f4").reshape(-1, shapes.bodies, 7).astype(float)
        meta = {} if motion == "studio" else json.loads((root / motion / "meta.json").read_text())
        assert meta.get("fps", FPS) == FPS and meta.get("count", len(poses)) == len(poses)
        n, seconds = len(poses), np.arange(len(poses)) / FPS
        keys = [k for k in shapes.items if k[0] > 0]
        at = {name: b for b, name in keys}
        numbers = [look_up(shapes, k) for k in keys]
        track = np.concatenate([poses[:, [b for b, _ in keys]], np.tile([0, 0, 0, 1, 0, 0, 0], (n, 1, 1)), np.tile([0, 0, -5, 1, 0, 0, 0], (n, 4, 1))], 1).astype(float)
        numbers += [top, *flames]
        sway = np.stack([np.sin(seconds * 15 + 2 * i) * .05 for i in range(4)], 1)
        for i, (start, *p) in enumerate(meta.get("candles", [])):       # a wick burns from the moment the lighter reached it
            track[start:, len(keys) + 1 + i, :3] = np.array(p) - [0, 0, .003]
        for start, *p in meta.get("fire", []):                          # the lighter, while its trigger is held
            track[start, len(keys) + 4, :3] = np.array(p) - [0, 0, .003]
        for i in range(4):
            k = len(keys) + 1 + i
            track[:, k, 3:] = np.where(track[:, k, 2:3] > -1, np.c_[np.cos(sway[:, i]), np.sin(sway[:, i]), np.zeros((n, 2))], [1, 0, 0, 0])
        az, tilt, dist, height = keyed(VIEW[task], seconds)
        hands = poses[:, [at.get("L_P2", at.get("l_wrist")), at.get("R_P2", at.get("r_wrist"))], :2].mean(1)
        middle = .6 * poses[:, at["base_link"], :2] + .4 * hands
        look = np.c_[smooth(middle[:, 0], 75), smooth(middle[:, 1], 75), height]
        doc, live, still = pack_motion(track, np.c_[look, dist, az, tilt], np.zeros(n), OUT / f"body-{run}.bin")
        runs[run] = {**doc, "move": [numbers[k] for k in live], "still": [[numbers[k], *track[0, k].round(5).tolist()] for k in still if track[0, k, 2] > -1]}
        if meta.get("candles"):
            runs[run]["lit_s"] = [c[0] / FPS for c in meta["candles"]]
        if task == "wine":
            ml, drops = pour(poses, at, n)
            sizes = np.array([len(x) for x in drops], "<u2")
            with open(OUT / f"body-{run}.bin", "ab") as f:
                f.write(b"\0" * (-f.tell() % 4))
                runs[run]["pour"] = {"at": f.tell(), "drops": int(sizes.sum()), "glasses": [numbers[keys.index((at[g], g))] for g in GLASS], "inside_mm": [GLASS[g][0] for g in GLASS]}
                f.write(ml.astype("<f4").tobytes() + np.array([d for x in drops for d in x], "<f4").tobytes() + sizes.tobytes())
            print(run, "millilitres", ml[-1].round(1).tolist())
        print(run, n, "frames,", len(live), "moving,", (OUT / f"body-{run}.bin").stat().st_size // 1000, "kB", runs[run].get("lit_s", ""))
    # The phone is scenery. Two of the scenes leave it out and four have it sunk into the mantel, so all runs get the place it has in the others.
    for doc in runs.values():
        doc["still"] = [s for s in doc["still"] if s[0] not in [seen[k] for k in PHONE]] + [[seen[k], *p] for k, p in PHONE.items()]
    parts, faces = pack_shapes(groups, OUT / "body.bin")
    (OUT / "body.json").write_text(json.dumps({"fov": 50, "fps": FPS, "faces": faces, "bodies": bodies, "parts": parts, "runs": runs}, separators=(",", ":")) + "\n")
    print(f"{faces} faces, {len(parts)} parts, body.bin {(OUT / 'body.bin').stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
