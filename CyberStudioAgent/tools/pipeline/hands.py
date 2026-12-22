"""The hands and things of recording F501, with the policy runs of its 22 steps.

    python hands.py --package F501_22 --hand sortedURDFv6/assets
                                             writes web/assets/f501/room.json, room.bin and motion-NN.bin,
                                             which the browser draws in 3D, in the furnished room of salon.py

Hands and objects come from the raw policy runs (05_motion/world_native), one pose per frame of the recording.
The runs were trained on the first export of the hand, whose thumb is mounted the wrong way round. They are drawn
on the corrected one, see refit.py. What a step does not simulate stands where the recording has it.
Needs mujoco, numpy, scipy and fast_simplification."""
from __future__ import annotations

import argparse
import glob
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import mujoco as mj
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

import refit

FRAME_S = 0.033216
OUT = Path(__file__).resolve().parents[2] / "cyberstudio/web/assets/f501"
COLORS = {"o_c1": (.569, .325, .192), "o_c2": (.569, .325, .192), "o_c3": (.569, .325, .192), "room_mantel": (.89, .843, .769)}
FACES = {"o_chair0_2": 24000, "o_sofa_3": 20000, "o_housing": 9000, "o_table_1": 9000}   # woven or large: more than the usual limit


def rot(q):
    return Rotation.from_quat(q, scalar_first=True)


def at_times(t, x, when):
    """Pose tracks (n, 7) at the times `when`."""
    k = np.clip(np.interp(when, t, np.arange(len(t))), 0, len(t) - 1)
    a = np.floor(k).astype(int)
    b = np.minimum(a + 1, len(t) - 1)
    w = (k - a)[:, None]
    qa, qb = x[a, 3:7], x[b, 3:7]
    same = np.where((qa * qb).sum(1, keepdims=True) < 0, -1, 1)
    q = qa * (1 - w) + qb * w * same
    return np.c_[x[a, :3] * (1 - w) + x[b, :3] * w, q / np.linalg.norm(q, axis=1, keepdims=True)]


def smooth(x, width):
    width = min(width, len(x) // 2 * 2 - 1)
    return np.convolve(np.pad(x, width // 2, "edge"), np.ones(width) / width, "valid")


def corner_normals(v, f, turn=40):
    """A normal per corner: the faces around it that turn by less than `turn` degrees, averaged by area."""
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    unit = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-20)
    corner = f.reshape(-1)
    order = np.argsort(corner, kind="stable")
    start = np.searchsorted(corner[order], corner)
    count = np.bincount(corner, minlength=len(v))[corner]
    one = np.repeat(np.arange(len(corner)), count)
    other = order[np.repeat(start, count) + np.arange(len(one)) - np.repeat(np.cumsum(count) - count, count)]
    near = (unit[one // 3] * unit[other // 3]).sum(1) > np.cos(np.radians(turn))
    one, other = one[near], other[near]
    out = np.stack([np.bincount(one, fn[other // 3, c], minlength=len(corner)) for c in range(3)], 1)
    size = np.linalg.norm(out, axis=1, keepdims=True)
    return np.where(size > 1e-20, out / np.maximum(size, 1e-20), unit[np.arange(len(corner)) // 3])


def carry_normals(corners, fn, near, at):
    """Normals for the corners of a reduced shape, taken from the full one: `near` are its corner normals at the points `at`.
    `fn` is the direction of the reduced faces; what looks the other way there is on another side of the shape."""
    face = np.repeat(fn, 3, axis=0)
    gap, i = cKDTree(at).query(corners, k=12)
    w = np.where((near[i] * face[:, None]).sum(2) > .35, 1 / (gap + 1e-5) ** 2, 0)
    mean = (near[i] * w[:, :, None]).sum(1)
    size = np.linalg.norm(mean, axis=1)
    return np.where((size > 1e-6)[:, None], mean / np.maximum(size, 1e-9)[:, None], 0)


def welded(v, corner, nrm, color):
    """Vertices, normals, colours and triangles, with one vertex for all corners that share point and normal."""
    key, inverse = np.unique(np.c_[corner, np.round(nrm * 127)].astype(int), axis=0, return_inverse=True)
    return v[key[:, 0]], key[:, 1:] / 127, np.tile(np.clip(color[:3], 0, 1), (len(key), 1)), inverse.reshape(-1, 3)


def pack_shapes(groups, out: Path):
    """Writes the shapes, {(body, kind): [surface, …]}, and returns how to read them and the number of triangles."""
    parts, blob, faces = [], bytearray(), 0
    for (body, kind), pack in sorted(groups.items()):
        base = np.cumsum([0] + [len(p[0]) for p in pack])
        v, nrm, col = (np.concatenate([p[i] for p in pack]) for i in range(3))
        tri = np.concatenate([p[3] + base[i] for i, p in enumerate(pack)])
        low, span = v.min(0), max(np.ptp(v, axis=0).max(), 1e-6)
        part = {"body": body, "kind": kind, "vertices": len(v), "indices": tri.size, "origin": low.round(6).tolist(), "scale": float(span / 65535)}
        for key, data in (("position", np.round((v - low) / span * 65535).astype("<u2")), ("normal", np.round(nrm * 127).astype("i1")),
                          ("color", np.round(col * 255).astype("u1")), ("index", tri.astype("<u2" if len(v) < 65536 else "<u4"))):
            blob.extend(b"\0" * (-len(blob) % 4))
            part[key] = len(blob)
            blob.extend(data.tobytes())
        parts.append(part)
        faces += len(tri)
    out.write_bytes(blob)
    return parts, faces


def pack_motion(track, view, power, out: Path):
    """Writes the poses of what moves, (frames, bodies, 7); what stands still is returned for the document."""
    for i in range(1, len(track)):   # the short way round between two frames
        track[i, :, 3:] *= np.where((track[i, :, 3:] * track[i - 1, :, 3:]).sum(1, keepdims=True) < 0, -1, 1)
    still = np.ptp(track, axis=0).max(1) < 2e-5
    live = np.where(~still)[0]
    poses = track[:, live]
    # A part put away below the floor would stretch the range the positions are stored in, so its frames are marked instead.
    gone = poses[:, :, 2] < -1
    inside = poses[:, :, :3][~gone]
    low, span = inside.min(0), np.ptp(inside, axis=0).max()
    packed = np.zeros((*poses.shape[:2], 7), "<i2")
    packed[:, :, :3] = np.round(np.clip((poses[:, :, :3] - low) / span, 0, 1) * 65535 - 32768)
    packed[:, :, 3:] = np.round(poses[:, :, 3:] * 32767)
    packed[gone] = 0
    out.write_bytes(view.astype("<f4").tobytes() + packed.tobytes() + np.asarray(power).astype("u1").tobytes())
    error = np.abs((packed[:, :, :3].astype(float) + 32768) * span / 65535 + low - poses[:, :, :3])[~gone].max()
    assert error < 1e-4, (out.name, error)
    return {"frames": len(track), "origin": low.round(6).tolist(), "scale": float(span / 65535)}, live, np.where(still)[0]


class Room:
    def __init__(self, package: Path, hand: Path):
        self.package, self.hand = package, hand
        self.raw = np.load(package / "05_motion/full22_raw.npz")
        self.shown = np.load(package / "09_plate91/full22.npz")
        self.z = dict(np.load(package / "09_plate91/replay.npz"))
        self.names = [str(x) for x in self.raw["obj_names"]]
        self.m = m = mj.MjModel.from_xml_path(str(package / "09_plate91/room.xml"))
        self.d = mj.MjData(m)
        self.root = np.zeros(m.nbody, int)
        for b in range(1, m.nbody):
            self.root[b] = b if m.body_parentid[b] == 0 else self.root[m.body_parentid[b]]
        plate = m.body("o_front").id   # added for the display version, not part of any run
        for g in range(m.ngeom):
            if self.root[m.geom_bodyid[g]] == plate:
                m.geom_rgba[g, 3], m.geom_matid[g] = 0, -1

    def step(self, n):
        """Per frame of step n: joint angles, object poses and the camera (look-at point, distance)."""
        z, frames = self.z, np.where(self.raw["segment"] == n)[0]
        run = np.load(glob.glob(str(self.package / f"05_motion/world_native/{n:02d}_*.npz"))[0])
        when, t, hands = frames * FRAME_S, run["t_record"], run["hands"]
        k = np.clip(np.interp(when, t, np.arange(len(t))), 0, len(t) - 1)
        i0 = np.floor(k).astype(int)
        i1, w = np.minimum(i0 + 1, len(t) - 1), (k - i0)[:, None]
        q, wrists = np.zeros((len(frames), 54)), []
        for h in (0, 1):
            g = at_times(t, hands[:, h, :7], when)
            q[:, 27 * h:27 * h + 3] = g[:, :3]
            q[:, 27 * h + 3:27 * h + 6] = np.unwrap(rot(g[:, 3:]).as_euler("XYZ"), axis=0)
            q[:, 27 * h + 6:27 * h + 27] = hands[i0, h, 7:] * (1 - w) + hands[i1, h, 7:] * w
            wrists.append(g[:, :3])
        run_of = {str(o): at_times(t, run["obj_pose"][:, j], when) for j, o in enumerate(run["obj_names"])}
        pos, quat = z["p"][frames].copy(), z["quat"][frames].copy()
        recorded, shown = self.raw["obj_pose"][frames], self.shown["obj_pose"][frames]
        box = run_of.get("box2", recorded[:, 3])
        box = np.where(np.isfinite(box), box, shown[:, 3])
        for j, o in enumerate(self.names):
            if o in run_of:
                x = run_of[o]
            elif np.isfinite(recorded[:, j]).all():
                x = recorded[:, j]
            elif 7 <= n <= 11 and o in ("green", "small", "base"):   # lying in the box, so it moves with the box
                rel = rot(shown[:, 3, 3:]).inv()
                x = np.c_[box[:, :3] + rot(box[:, 3:]).apply(rel.apply(shown[:, j, :3] - shown[:, 3, :3])),
                          (rot(box[:, 3:]) * rel * rot(shown[:, j, 3:])).as_quat(scalar_first=True)]
            else:
                x = np.where(np.isfinite(shown[:, j]), shown[:, j], np.c_[pos[:, j], quat[:, j]])
            pos[:, j], quat[:, j] = x[:, :3], x[:, 3:]
        away = [0, 0, -5]
        if n == 4:                    # one of the three boxes is carried
            pos[:, 16:18] = away
        if n <= 6 or n >= 19:         # the parts are in the closed box, which is empty in these runs
            for o in ("green", "small", "base"):
                if o not in run_of:
                    pos[:, self.names.index(o)] = away
        if n == 18:                   # the box is empty in the run: its parts, standing where the recording has them, go before the lid comes down on them
            shut = np.linalg.norm(run_of["lid"][:, :3] - run_of["lid"][-1, :3], axis=1) < .035
            for o in ("green", "small", "base"):
                pos[shut, self.names.index(o)] = away
        # The camera frames the hands and what they hold, as close as the picture allows, and moves slowly.
        held, wrists = np.stack([x[:, :3] for x in run_of.values()], 1), np.stack(wrists, 1)
        near = np.linalg.norm(wrists[:, :, None] - held[:, None], axis=-1).min(2)
        w = np.clip((.36 - near) / .08, 0, 1)
        w = np.where(w.max(1, keepdims=True) > 0, w, near == near.min(1, keepdims=True))
        w, pts = np.c_[w, np.ones((len(w), held.shape[1]))], np.concatenate([wrists, held], 1)
        look = (pts * w[:, :, None]).sum(1) / w.sum(1)[:, None]
        far = (np.linalg.norm(pts - look[:, None], axis=-1) * w).max(1)
        size = .52 if n == 3 else .16 if n in (4, 6, 7, 11, 16, 18, 19) else .13 if n in (2, 20) else .1
        look = np.stack([smooth(look[:, c], 45) for c in range(3)], 1)
        wide = np.pad(far, 60, "edge")
        far = smooth(np.maximum.reduce([wide[i:i + len(far)] for i in range(0, 121, 10)]), 61)
        dist = np.clip((far + size) / np.tan(np.radians(self.m.vis.global_.fovy / 2)), .42, 2.2)
        return frames, q, pos, quat, look, dist

    def pose(self, f, q, pos, quat):
        m, d, z = self.m, self.d, self.z
        d.qpos[:], d.mocap_pos[:], d.mocap_quat[:] = q, pos, quat
        m.body("o_ig_trigger").pos[0] = -z["slide"][f]
        m.body("o_power_switch").pos[:] = z["switch_origin"] - [0, 0, z["switch"][f]]
        m.body("o_gg_trigger").quat[:] = z["gg"][f]

    # ---------------------------------------------------------------- pictures
    def export(self, out: Path):
        m, d = self.m, self.d
        hands = [m.body("left_wrist_base").id, m.body("right_wrist_base").id]
        moving = [b for b in range(1, m.nbody) if self.root[b] in hands or m.body(b).name.startswith(("o_", "burn"))]
        moving = [b for b in moving if any(self._shown(g) for g in self._geoms(b))]
        mj.mj_forward(m, d)
        groups = {}
        for side in refit.SIDES:
            new = refit.Hand(self.hand, side, self)
            for g in filter(new.drawn, range(new.m.ngeom)):
                name = new.m.body(new.m.geom_bodyid[g]).name
                kind = "sleeve" if name.endswith("forearm") else "solid"
                groups.setdefault((moving.index(m.body(f"{side}_{name}").id), kind), []).append(self._surface(g, False, new))
        for g in range(m.ngeom):
            b = m.geom_bodyid[g]
            if self.root[b] in hands:
                continue
            name = m.body(b).name
            # The room itself comes from salon.py. Of the one in the package only the top of the mantel stays, which things stand on.
            if not self._shown(g) or name.startswith("burn") or b not in moving and not (name == "room_mantel" and d.geom_xpos[g, 2] - m.geom_size[g, 2] > .84):
                continue
            body = moving.index(b) if b in moving else -1
            groups.setdefault((body, self._kind(g)), []).append(self._surface(g, world=body < 0))
        parts, faces = pack_shapes(groups, out / "room.bin")
        with ProcessPoolExecutor(5) as pool:
            steps = list(pool.map(_step, *zip(*((self.package, self.hand, n, moving, out) for n in range(1, 23)))))
        doc = {"fov": float(m.vis.global_.fovy), "frame_s": FRAME_S, "faces": faces, "hand": "sortedURDFv6",
               "bodies": [{"name": m.body(b).name.removeprefix("o_"), "hand": bool(self.root[b] in hands)} for b in moving], "parts": parts, "steps": steps}
        out.joinpath("room.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n")
        print(f"{faces} faces, {len(parts)} parts, room.bin {(out / 'room.bin').stat().st_size / 1e6:.1f} MB, motion {sum(p.stat().st_size for p in out.glob('motion-*.bin')) / 1e6:.1f} MB")

    def _geoms(self, b):
        return range(self.m.body_geomadr[b], self.m.body_geomadr[b] + self.m.body_geomnum[b])

    def _color(self, g):
        m, k = self.m, self.m.geom_matid[g]
        name = m.body(m.geom_bodyid[g]).name
        if name in COLORS and m.geom_rgba[g, 3] > 0:
            return np.r_[COLORS[name], 1]
        if k < 0:
            return m.geom_rgba[g].copy()
        tex = m.mat_texid[k].max()
        if tex >= 0:   # two small labels, drawn in their mean colour
            size = m.tex_width[tex] * m.tex_height[tex]
            return np.r_[m.tex_data[m.tex_adr[tex]:m.tex_adr[tex] + size * 3].reshape(-1, 3).mean(0) / 255, 1]
        return m.mat_rgba[k].copy()

    def _shown(self, g):
        return self.m.geom_group[g] < 3 and self._color(g)[3] > 0

    def _kind(self, g):
        m, k = self.m, self.m.geom_matid[g]
        name = m.body(m.geom_bodyid[g]).name
        if k in self.z["lights"]:
            return "lamp"
        if k >= 0 and m.mat_emission[k] > .1:
            return "glow"
        return "clear" if self._color(g)[3] < 1 else "solid"

    def _surface(self, g, world, hand=None):
        """Vertices, normals, colours and triangles of one shape of the room or of a hand, in the frame of its body or of the room."""
        m, d = (hand or self).m, (hand or self).d
        v, f = (hand or self)._mesh(g)
        fine = None
        if m.geom_type[g] == mj.mjtGeom.mjGEOM_MESH:
            v, inverse = np.unique(np.round(v, 7), axis=0, return_inverse=True)
            f = inverse.reshape(-1)[f]
            f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
            limit = max(260, int(len(f) * .12)) if hand else FACES.get(m.mesh(m.geom_dataid[g]).name, 5000)
            if len(f) > limit:
                import fast_simplification
                fine = corner_normals(v, f), v[f.reshape(-1)]
                v, f = fast_simplification.simplify(v.astype(np.float32), f.astype(np.int32), target_count=limit, agg=3 if hand else 7)
        plain = v
        if world:
            v = v @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g]
        else:
            v = rot(m.geom_quat[g]).apply(v) + m.geom_pos[g]
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        fn = np.cross(b - a, c - a)
        keep = np.linalg.norm(fn, axis=1) > 1e-14
        f, fn = f[keep], fn[keep]
        corner = f.reshape(-1)
        nrm = corner_normals(v, f)
        if fine is not None:   # a reduced shape keeps the shading of the full one
            back = rot(m.geom_quat[g]).inv() if not world else Rotation.from_matrix(d.geom_xmat[g].reshape(3, 3)).inv()
            full = carry_normals(plain[corner], back.apply(fn / np.linalg.norm(fn, axis=1, keepdims=True)), *fine)
            nrm = np.where(full.any(1)[:, None], back.inv().apply(full), nrm)
        return welded(v, corner, nrm, m.geom_rgba[g] if hand else self._color(g))

    def _mesh(self, g):
        m, kind, s = self.m, self.m.geom_type[g], self.m.geom_size[g]
        if kind == mj.mjtGeom.mjGEOM_MESH:
            k = m.geom_dataid[g]
            return (m.mesh_vert[m.mesh_vertadr[k]:m.mesh_vertadr[k] + m.mesh_vertnum[k]].astype(float),
                    m.mesh_face[m.mesh_faceadr[k]:m.mesh_faceadr[k] + m.mesh_facenum[k]].astype(int))
        if kind == mj.mjtGeom.mjGEOM_BOX:
            v = np.array([[x, y, w] for x in (-1, 1) for y in (-1, 1) for w in (-1, 1)]) * s
            return v, np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
        around = 40 if s.max() > .05 else 20 if s.max() > .01 else 10
        if kind == mj.mjtGeom.mjGEOM_CYLINDER:
            profile = [(0, -s[1]), (s[0], -s[1]), (s[0], s[1]), (0, s[1])]
        else:
            turns, half = np.linspace(-np.pi / 2, np.pi / 2, around // 2 + 1), s[1] if kind == mj.mjtGeom.mjGEOM_CAPSULE else 0
            r, h = (s[0], s[2]) if kind == mj.mjtGeom.mjGEOM_ELLIPSOID else (s[0], s[0])
            profile = [(r * np.cos(t), h * np.sin(t) + np.sign(t) * half) for t in turns]
        a = np.arange(around) / around * 2 * np.pi
        flat = s[1] / s[0] if kind == mj.mjtGeom.mjGEOM_ELLIPSOID else 1
        v = np.array([[r * np.cos(t), r * np.sin(t) * flat, h] for r, h in profile for t in a])
        i, j = np.meshgrid(np.arange(len(profile) - 1), np.arange(around), indexing="ij")
        p, q = (i * around + j).ravel(), (i * around + (j + 1) % around).ravel()
        return v, np.r_[np.c_[p, q, q + around], np.c_[p, q + around, p + around]]

    def _motion(self, n, moving, out):
        """Writes the poses of what moves in step n; what stands still goes into the document."""
        m, d, z = self.m, self.d, self.z
        frames, q, pos, quat, look, dist = self.step(n)
        track = np.zeros((len(frames), len(moving), 7))
        for i, f in enumerate(frames):
            self.pose(f, q[i], pos[i], quat[i])
            mj.mj_kinematics(m, d)
            track[i] = np.c_[d.xpos[moving], d.xquat[moving]]
        for new, angles, note in zip(*refit.refit(self, self.hand, q, pos, quat, frames)):
            print(f"step {n:2d}", json.dumps(note), flush=True)
            palm = moving.index(m.body(f"{new.first}palm_link").id)
            names = [new.m.body(b).name for b in range(1, new.m.nbody)]
            mine = [(b, moving.index(m.body(f"{new.side}_{name}").id)) for b, name in enumerate(names, 1) if m.body(f"{new.side}_{name}").id in moving]
            root, own = track[:, palm].copy(), new.m.body(f"{new.side}_palm_link").id
            for i in range(len(frames)):
                new.d.qpos[:] = angles[i]
                mj.mj_kinematics(new.m, new.d)
                turn = rot(root[i, 3:]) * rot(new.d.xquat[own]).inv()
                for b, k in mine:
                    track[i, k] = np.r_[root[i, :3] + turn.apply(new.d.xpos[b] - new.d.xpos[own]), (turn * rot(new.d.xquat[b])).as_quat(scalar_first=True)]
        view = np.c_[look, dist, np.degrees(np.unwrap(np.radians(z["camera"][frames][:, 1]))), z["camera"][frames][:, 2]]
        doc, live, still = pack_motion(track, view, z["power"][frames], out / f"motion-{n:02d}.bin")
        # The two glasses stand on a table this room does not have; no step touches them.
        still = [k for k in still if track[0, k, 2] > -1 and not m.body(moving[k]).name.startswith("o_glass")]
        return {"n": n, **doc, "move": live.tolist(), "still": [[int(k), *track[0, k].round(5).tolist()] for k in still]}


def _step(package, hand, n, moving, out):
    return Room(package, hand)._motion(n, moving, out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--package", type=Path, required=True)
    ap.add_argument("--hand", type=Path, required=True, help="folder of the corrected hand, with mjcf/left.xml and mjcf/right.xml")
    given = ap.parse_args()
    Room(given.package, given.hand).export(OUT)
