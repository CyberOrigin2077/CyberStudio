"""The corrected CyberDex hand on the recorded runs.

The runs were trained on the first export of the hand, in which the third link of the thumb is mounted the wrong way
round: the nail faces the palm and the thumb is 16 mm short. The second export (sortedURDFv6) puts it right. This moves
a run onto that hand for display. The wrists and the four fingers keep their recorded motion; the two exports differ
there by constant joint offsets, which are measured and taken out. The thumb is solved again, frame by frame: where the
first thumb touched, the pad of the new one touches, it stays out of the things and of the other fingers, and it moves
smoothly. Nothing is trained or simulated again. Used by hands.py. Needs mujoco, numpy and scipy."""
from __future__ import annotations

from pathlib import Path

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

SIDES = ("left", "right")
LOW, HIGH = np.radians([-90, -90, -20, -15, -20]), np.radians([90, 90, 60, 15, 80])   # thumb limits of the runs
REACH = .012            # distances are kept up to this far from a surface, metres
MM = 1e3


def rot(q):
    return Rotation.from_quat(q, scalar_first=True)


def chain(m, prefix, finger):
    """The joints of a finger from the palm outwards: offset, turn, axis."""
    links = [(m.body(f"{prefix}finger{finger}_link{k}").id, m.joint(f"{prefix}finger{finger}_joint{k}").id) for k in range(1, 6 if finger == 1 else 5)]
    return [(m.body_pos[b].copy(), rot(m.body_quat[b]).as_matrix(), m.jnt_axis[j].copy()) for b, j in links]


def forward(links, q):
    """Positions and turns of every link in the frame of the palm, (frames, links, …)."""
    p, r, ps, rs = np.zeros((len(q), 3)), np.tile(np.eye(3), (len(q), 1, 1)), [], []
    for k, (offset, turn, axis) in enumerate(links):
        p = p + r @ offset
        r = r @ turn @ Rotation.from_rotvec(axis * q[:, k:k + 1]).as_matrix()
        ps.append(p)
        rs.append(r)
    return np.stack(ps, 1), np.stack(rs, 1)


def surface(m, mesh, b, shown=lambda g: True):
    """Triangles of a body in its own frame."""
    out = []
    for g in range(m.body_geomadr[b], m.body_geomadr[b] + m.body_geomnum[b]):
        if shown(g):
            v, f = mesh(g)
            out.append((rot(m.geom_quat[g]).apply(v) + m.geom_pos[g])[f])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def scatter(tri, step, rng, most=500_000):
    """Points on triangles, about `step` apart, with the direction the surface faces."""
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(n, axis=1) / 2
    tri, n, area = tri[area > 1e-13], n[area > 1e-13], area[area > 1e-13]
    count = int(min(most, max(2000, area.sum() / step ** 2 * 2)))
    i = rng.choice(len(tri), count, p=area / area.sum())
    a, b = np.sqrt(rng.random(count)), rng.random(count)
    w = np.stack([1 - a, a * (1 - b), a * b], 1)
    return (tri[i] * w[:, :, None]).sum(1), n[i] / (2 * area[i, None])


class Field:
    """Signed distance to a shape on a grid, in the frame of the shape; positive outside, REACH where it is far."""

    def __init__(self, tri, low, high, rng, step=.0012, cells=1.2e6):
        low, high = np.maximum(low, tri.min((0, 1)) - REACH), np.minimum(high, tri.max((0, 1)) + REACH)
        self.empty = bool((high <= low).any())
        if self.empty:
            return
        near = tri[((tri.max(1) > low - REACH) & (tri.min(1) < high + REACH)).all(1)]
        self.empty = not len(near)
        if self.empty:
            return
        self.step = max(step, float((np.prod(high - low) / cells) ** (1 / 3)))
        self.low, self.size = low, np.ceil((high - low) / self.step).astype(int) + 1
        axes = [low[c] + np.arange(self.size[c]) * self.step for c in range(3)]
        at = np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)
        p, n = scatter(near, min(self.step, .0015), rng)
        gap, i = cKDTree(p).query(at, k=4, distance_upper_bound=REACH)
        far = ~np.isfinite(gap[:, 0])
        i[~np.isfinite(gap)] = 0
        side = np.where(np.isfinite(gap), ((at[:, None] - p[i]) * n[i]).sum(2), 0).sum(1)
        value = np.where(side < 0, -gap[:, 0], gap[:, 0])
        value[far] = REACH
        self.value = value.astype(np.float32)

    def __call__(self, x):
        """Distances at points (…, 3)."""
        u = (x - self.low) / self.step
        i = np.floor(u).astype(int)
        inside = ((i >= 0) & (i < self.size - 1)).all(-1)
        out = np.full(x.shape[:-1], REACH)
        i, w = i[inside], u[inside] - i[inside]
        flat = (i[:, 0] * self.size[1] + i[:, 1]) * self.size[2] + i[:, 2]
        total = 0
        for c in range(8):
            d = np.array([c >> 2, c >> 1 & 1, c & 1])
            total = total + np.prod(np.where(d, w, 1 - w), 1) * self.value[flat + (d[0] * self.size[1] + d[1]) * self.size[2] + d[2]]
        out[inside] = total
        return out


class Hand:
    """One side of the corrected hand, next to the same side of the first one in the room of the package."""

    def __init__(self, folder: Path, side, room):
        self.side, self.room = side, room
        self.m = m = mj.MjModel.from_xml_path(str(folder / f"mjcf/{side}.xml"))
        self.d = mj.MjData(m)
        self.first = f"{side}_{side}_"
        self.drawn = lambda g: m.geom_group[g] == 0
        self.thumb, self.old = chain(m, f"{side}_", 1), chain(room.m, self.first, 1)
        rng = np.random.default_rng(0)
        self.offset = np.zeros(21)
        for f in range(2, 6):
            self.offset[5 + 4 * (f - 2):9 + 4 * (f - 2)] = self._offset(f, rng)
        self.points = self._thumb_points(m, self._mesh, f"{side}_", self.drawn, rng)
        self.old_points = self._thumb_points(room.m, room._mesh, self.first, room._shown, rng)
        self.links = [("palm", None)] + [(f, k) for f in range(2, 6) for k in range(1, 5)]
        box = np.full(3, .2)
        self.fields = [Field(surface(m, self._mesh, m.body(f"{side}_palm_link" if f == "palm" else f"{side}_finger{f}_link{k}").id, self.drawn),
                             -box, box, rng, cells=2e5) for f, k in self.links]

    def _mesh(self, g):
        m, k = self.m, self.m.geom_dataid[g]
        return (m.mesh_vert[m.mesh_vertadr[k]:m.mesh_vertadr[k] + m.mesh_vertnum[k]].astype(float),
                m.mesh_face[m.mesh_faceadr[k]:m.mesh_faceadr[k] + m.mesh_facenum[k]].astype(int))

    def _offset(self, f, rng):
        """Constant joint offsets that lay a finger of this hand over the same finger of the first one."""
        a, b = chain(self.room.m, self.first, f), chain(self.m, f"{self.side}_", f)
        end = np.array([.0242, -.0035, 0])
        q = rng.uniform(-.1, 1.2, (40, 4)) * [1, .15, 1, 1]
        p, r = forward(a, q)

        def miss(o):
            p2, r2 = forward(b, q + o)
            return np.c_[(p2 - p).reshape(len(q), -1), (p2 - p)[:, -1] + (r2 - r)[:, -1] @ end].ravel() * MM
        fit = least_squares(miss, np.zeros(4))
        assert np.abs(fit.fun).max() < 1.5, (self.side, f, np.abs(fit.fun).max())
        return fit.x

    @staticmethod
    def _thumb_points(m, mesh, prefix, shown, rng):
        """Points spread over the last three links of a thumb: (link, point), and the way each one faces."""
        link, point, face = [], [], []
        for k, count in ((3, 24), (4, 60), (5, 110)):
            p, n = scatter(surface(m, mesh, m.body(f"{prefix}finger1_link{k}").id, shown), .001, rng, 20000)
            pick = [0]
            gap = np.linalg.norm(p - p[0], axis=1)
            for _ in range(count - 1):
                pick.append(int(gap.argmax()))
                gap = np.minimum(gap, np.linalg.norm(p - p[pick[-1]], axis=1))
            link += [k - 1] * count
            point.append(p[pick])
            face.append(n[pick])
        return np.array(link), np.concatenate(point), np.concatenate(face)

    # ------------------------------------------------------------------ the run
    def solve(self, q, palm, bodies, fields):
        """Joint angles of this hand, (frames, 21), for a run of the first one.

        `palm` is its pose (p, r) per frame; `bodies` the poses of the things near it and `fields` their distances."""
        n = len(q)
        out = q + self.offset
        inverse = palm[1].transpose(0, 2, 1)
        near = [(field, np.einsum("nij,nj->ni", inverse, p - palm[0]), inverse @ r) for field, (p, r) in zip(fields, bodies)]
        at = {f: forward(chain(self.m, f"{self.side}_", f), out[:, 5 + 4 * (f - 2):9 + 4 * (f - 2)]) for f in range(2, 6)}
        still = np.zeros((n, 3)), np.tile(np.eye(3), (n, 1, 1))
        own = [(field, *(still if f == "palm" else (at[f][0][:, k - 1], at[f][1][:, k - 1]))) for field, (f, k) in zip(self.fields, self.links)]

        def spread(links, points, angles):
            p, r = forward(links, angles)
            return p[:, points[0]] + np.einsum("nkij,kj->nki", r[:, points[0]], points[1]), p, r

        def distance(x, things, pick):
            """Smallest distance of every point to any of the things, (frames, points)."""
            best = np.full(x.shape[:2], REACH)
            for field, p, r in things:
                if not field.empty:
                    best = np.minimum(best, field(np.einsum("nji,nkj->nki", r[pick], x - p[pick, None])))
            return best

        everything = np.arange(n)
        x1, p1, r1 = spread(self.old, self.old_points, q[:, :5])
        gap1 = distance(x1, near, everything)[:, self.old_points[0] > 2].min(1)
        depth = gaussian_filter1d(np.maximum(-gap1, 0), 2, mode="nearest") + .0003          # as deep as the first thumb was, no deeper
        touch = gaussian_filter1d(np.clip((.005 - gap1) / .0035, 0, 1), 2, mode="nearest")   # 1 where the first thumb touches
        # The last link is the same part, turned half round its long axis: where it was, and which way its touching side looked.
        goal = p1[:, -1] + r1[:, -1] @ [0, .018, 0]
        long, pad = r1[:, -1, :, 1], r1[:, -1, :, 0]
        side = np.where((self.points[0] == 4) & (self.points[2][:, 1] > .35) & (self.points[1][:, 0] > .006))[0]

        def residual(angles, pick, before=None, stiff=0.):
            x, p, r = spread(self.thumb, self.points, angles)
            to_things, to_hand = distance(x, near, pick), distance(x, own, pick)
            tip = p[:, -1] + r[:, -1] @ [.018, 0, 0]
            parts = [.45 * (tip - goal[pick]) * MM, 5 * (r[:, -1, :, 1] - pad[pick]), 2.5 * (r[:, -1, :, 0] - long[pick]),
                     (2.5 * touch[pick] * (to_things[:, side].min(1) - np.clip(gap1[pick], 0, .005)) * MM)[:, None],
                     1.5 * np.minimum(to_things + depth[pick, None], 0) * MM, 1.5 * np.minimum(to_hand + .0003, 0) * MM,
                     angles[:, 3:4] * 3, (angles[:, 2:3] - .2) * 1.2]
            if before is not None:
                parts.append(stiff * (angles - before))
            return np.concatenate(parts, 1)

        def descend(angles, pick, rounds, before=None, stiff=0.):
            """Levenberg-Marquardt on all frames at once."""
            e = residual(angles, pick, before, stiff)
            cost, damp = (e ** 2).sum(1), np.full(len(angles), 1e-2)
            for _ in range(rounds):
                j = np.stack([(residual(angles + 2e-4 * np.eye(5)[k], pick, before, stiff) - e) / 2e-4 for k in range(5)], 2)
                a, g = np.einsum("nki,nkj->nij", j, j), np.einsum("nki,nk->ni", j, e)
                a = a + damp[:, None, None] * (np.einsum("nii->ni", a)[:, :, None] * np.eye(5) + 1e-6 * np.eye(5))
                new = np.clip(angles - np.linalg.solve(a, g[:, :, None])[:, :, 0], LOW, HIGH)
                e2 = residual(new, pick, before, stiff)
                better = (e2 ** 2).sum(1) < cost
                angles, e = np.where(better[:, None], new, angles), np.where(better[:, None], e2, e)
                cost, damp = (e ** 2).sum(1), np.clip(np.where(better, damp * .3, damp * 5), 1e-7, 1e4)
            return angles, cost

        # Many starts on a few frames give the ways to hold the thumb that work somewhere. Each is tried on every fourth
        # frame, the smoothest way through the answers is taken, and then all frames are solved together.
        rng = np.random.default_rng(1)
        few, key = (np.unique(np.r_[np.arange(0, n, gap), n - 1]) for gap in (12, 4))
        starts = np.concatenate([[[0, 0, .2, 0, .4], [-1.27, -.95, 1, 0, .1]], rng.uniform([-1.4, -1, -.3, -.1, 0], [1.4, 1, .9, .1, 1.2], (16, 5))])
        first = [descend(np.clip(q[few, :5] if s is None else np.tile(s, (len(few), 1)), LOW, HIGH), few, 14) for s in [None, *starts]]
        angle, cost, ways = np.stack([t[0] for t in first], 1), np.stack([t[1] for t in first], 1), []
        for i in np.argsort(cost.min(1)):
            best = angle[i, cost[i].argmin()]
            if len(ways) < 6 and all(np.linalg.norm(best - w) > .35 for w in ways):
                ways.append(best)
        near_key = np.abs(few[None] - key[:, None]).argmin(1)
        tried = [descend(s, key, 12) for s in [angle[np.arange(len(few)), cost.argmin(1)][near_key], *(np.tile(w, (len(key), 1)) for w in ways)]]
        angle, cost = np.stack([t[0] for t in tried], 1), np.stack([t[1] for t in tried], 1)
        total, back = cost[0], []
        for i in range(1, len(key)):
            step = total[None] + 60 * ((angle[i][:, None] - angle[i - 1][None]) ** 2).sum(2)
            back.append(step.argmin(1))
            total = step.min(1) + cost[i]
        way = [int(total.argmin())]
        for b in reversed(back):
            way.append(int(b[way[-1]]))
        angles = np.stack([np.interp(everything, key, angle[np.arange(len(key)), way[::-1], c]) for c in range(5)], 1)
        for sigma, stiff in ((4, 4), (3, 8), (2, 12), (2, 16), (1.5, 20), (1.5, 24)):
            angles, _ = descend(angles, everything, 5, gaussian_filter1d(angles, sigma, axis=0, mode="nearest"), stiff)
        out[:, :5] = np.clip(gaussian_filter1d(angles, 1.2, axis=0, mode="nearest"), LOW, HIGH)

        x, p, r = spread(self.thumb, self.points, out[:, :5])
        things, hand = distance(x, near, everything), distance(x, own, everything)
        was = distance(x1, own, everything).min(1)
        on = gap1 < .002
        report = {"frames": n, "touching": int(on.sum()),
                  "still_touching": int((things[:, side].min(1)[on] < .002).sum()),
                  "deepest_mm": round(float(max(0, -things.min()) * MM), 1), "deepest_before_mm": round(float(max(0, -gap1.min()) * MM), 1),
                  "deeper_than_before_mm": round(float(np.percentile(np.maximum(-things.min(1) - np.maximum(-gap1, 0), 0), 99) * MM), 1),
                  "into_hand_mm": round(float(np.percentile(np.maximum(-hand.min(1), 0), 99) * MM), 1), "into_hand_before_mm": round(float(np.percentile(np.maximum(-was, 0), 99) * MM), 1),
                  "tip_moved_mm": np.round(np.percentile(np.linalg.norm(p[:, -1] + r[:, -1] @ [.018, 0, 0] - goal, axis=1), [50, 95]) * MM, 1).tolist(),
                  "pad_turned_deg": np.round(np.degrees(np.arccos(np.clip(np.percentile((r[:, -1, :, 1] * pad).sum(1), [50, 5]), -1, 1))), 0).tolist(),
                  "fastest_deg": round(float(np.degrees(np.abs(np.diff(out[:, :5], axis=0)).max(initial=0))), 1),
                  "fastest_before_deg": round(float(np.degrees(np.abs(np.diff(q[:, :5], axis=0)).max(initial=0))), 1)}
        return out, report


def fields_near(room, poses, tips, rng):
    """The things of the room that a thumb comes close to, with their distance fields. `tips` (hands, frames, 3) in the room."""
    m, found = room.m, []
    for b in range(1, m.nbody):
        if "wrist_base" in m.body(room.root[b]).name:
            continue
        tri = surface(m, room._mesh, b, room._shown)
        if not len(tri):
            continue
        p, r = poses[b]
        x = np.concatenate([np.einsum("nji,nj->ni", r, t - p) for t in tips])
        close = ((x > tri.min((0, 1)) - .05) & (x < tri.max((0, 1)) + .05)).all(1)
        if close.any():
            field = Field(tri, x[close].min(0) - .06, x[close].max(0) + .06, rng)
            if not field.empty:
                found.append((b, field))
    return found


def refit(room, folder: Path, q, pos, quat, frames):
    """The run of one step on the corrected hands: per side the joint angles (frames, 21), and what came of it."""
    m, d = room.m, room.d
    hands = [Hand(folder, side, room) for side in SIDES]
    track = np.zeros((len(frames), m.nbody, 12))
    for i, f in enumerate(frames):
        room.pose(f, q[i], pos[i], quat[i])
        mj.mj_kinematics(m, d)
        track[i] = np.c_[d.xpos, d.xmat]
    poses = {b: (track[:, b, :3], track[:, b, 3:].reshape(-1, 3, 3)) for b in range(m.nbody)}
    tips = [poses[m.body(f"{h.first}finger1_link5").id][0] for h in hands]
    things = fields_near(room, poses, tips, np.random.default_rng(2))
    out, report = [], []
    for k, h in enumerate(hands):
        angles, note = h.solve(q[:, 27 * k + 6:27 * k + 27], poses[m.body(f"{h.first}palm_link").id], [poses[b] for b, _ in things], [f for _, f in things])
        out.append(angles)
        report.append({"side": h.side, "near": [m.body(b).name for b, _ in things], **note})
    return hands, out, report
