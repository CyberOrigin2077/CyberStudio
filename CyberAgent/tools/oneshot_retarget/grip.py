"""Select and fit opposing fingertip contacts on native collision surfaces.

Inputs are anonymous object geometry and simultaneous observations. The fit is
made in the material frame, including the fingers' true convex collision mesh.
It does not use a controller library, stored grasps or earlier simulations.
"""

from dataclasses import dataclass

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from .kinematics import quat, rotation
from .lever import surface
from .rails import contacts
from .rim import patches as rim_patches

UP = np.array([0.0, 0.0, 1.0])

# Median and 90th percentile wrist position (mm), then orientation (degrees).
MOTION_SCALE = np.array([70.0, 125.0, 42.0, 75.0])

PAD_OPENING_M = 0.009


def normalized(v):
    return v / max(1.0e-10, np.linalg.norm(v))


@dataclass
class Patch:
    digit: int
    geom: int
    point: np.ndarray
    normal: np.ndarray


@dataclass
class Grip:
    k: int
    h: int
    wrist: np.ndarray
    q: np.ndarray
    patches: list
    jac: np.ndarray
    opening: np.ndarray
    axis: np.ndarray
    info: dict
    wrist_jac: np.ndarray | None = None
    wrist_bias: np.ndarray | None = None


def association(c, ref, sensors):
    """A unique observed target per participating hand, without relabelling."""
    owners = np.where(sensors["on"][:, None, :], c["edges"], 0.0)
    scores = owners.sum(0)
    scores[c["timeline"][:, 0] < 0] = 0
    best = scores.argmax(0)
    return np.where((scores > 0).sum(0) == 1, best, -1)


def reference(c, ref, sensors, h, k):
    use = (c["edges"][:, k, h] > 0) & ref["valid"][:, h] & sensors["on"][:, h]
    pose = c["target"][use, k]
    inv = rotation(pose[:, 3:]).inv()
    w = ref["wrist"][use, h]
    p = inv.apply(w[:, :3] - pose[:, :3])
    root = inv * rotation(w[:, 3:])
    # Robust relative hand posture while the glove and semantics agree.
    r = root.mean()
    dist = (
        np.linalg.norm(p - np.median(p, axis=0), axis=-1)
        + 0.08 * (r.inv() * root).magnitude()
    )
    use_pose = dist <= np.percentile(dist, 75)
    wrist = np.r_[np.median(p[use_pose], axis=0), quat(root[use_pose].mean())]
    q = np.median(ref["q"][use, h][use_pose], axis=0)
    tip = np.stack(
        [inv.apply(t - pose[:, :3]) for t in ref["tips"][use, h].transpose(1, 0, 2)], 1
    )
    return wrist, q, np.median(tip[use_pose], axis=0)


def move(w, p):
    r = rotation(p[3:])
    return np.r_[r.apply(w[:3]) + p[:3], quat(r * rotation(w[3:]))]


def relative(w, p):
    r = rotation(p[3:]).inv()
    return np.r_[r.apply(w[:3] - p[:3]), quat(r * rotation(w[3:]))]


def pose_axis(c, k, tip, w, paired):
    ext = c["extent"][k]
    line = w[:3] - c["center"][k] if paired else tip[0] - tip[1:3].mean(0)
    line[2] = 0
    if paired or max(ext[:2]) > 1.4 * min(ext[:2]) or np.linalg.norm(line) < 0.005:
        a = np.argmin(ext[:2])
        return np.eye(3)[a] * (1 if line[a] >= 0 else -1)
    return normalized(line)


def vertical_contacts(tip, fingers, along, extent):
    """Preserve measured digit order on an upright handle or tall shell."""
    pads = np.asarray(fingers[1:], dtype=int)
    if len(pads) < 2 or fingers[0] != 0:
        raise ValueError("A vertical pinch needs a thumb and opposing pads")
    fingers_xyz = tip[pads]
    center = np.median(fingers_xyz, axis=0)
    # Relative heights matter more than absolute locations. A digit track
    # can be off the surface even when its order along the handle is clear.
    z = fingers_xyz[:, 2] - center[2]
    separation = np.clip(np.ptp(z) / (len(z) - 1), 0.017, 0.026)
    rank = z.argsort().argsort() - (len(z) - 1) / 2
    height = np.clip(0.7 * separation * rank + 0.3 * z, -0.4 * extent, 0.4 * extent)
    lateral = np.clip((fingers_xyz - center) @ along, -0.010, 0.010)
    return {
        0: (0.0, 0.0),
        **{f: (side, up) for f, side, up in zip(pads, lateral, height, strict=True)},
    }


def targets(layout, c, k, h, tip, w, paired, variant):
    """Cast through the load-bearing section and prefer near-normal hits."""
    if "rails" in variant:
        return contacts(layout, c, k, tip, w, variant)
    if "rim" in variant:
        return rim_patches(layout, c, k, tip, w, variant)
    m, d = layout.m, layout.d
    pose = c["target"][0, k]
    r = rotation(pose[3:])
    active = (layout.object == k) & (m.geom_contype == 1)
    m.geom_group[:] = 0
    m.geom_group[active] = 1
    m.geom_rgba[active, 3] = 1
    g = np.full(1, -1, np.int32)
    n = np.empty(3)
    mask = np.array([0, 1, 0, 0, 0, 0], np.uint8)
    ext = c["extent"][k]
    cent = c["center"][k]
    com = m.body_ipos[layout.objects[k]].copy()
    if "handle" in c and np.any(c["handle"][k]):
        com = c["handle"][k].copy()
    axis = pose_axis(c, k, tip, w, paired)
    if variant.get("angle"):
        axis = Rotation.from_rotvec(UP * variant["angle"]).apply(axis)
    along = np.cross(UP, axis)
    half = (abs(axis) @ ext) / 2
    height = cent[2] - ext[2] / 2
    com[2] = np.clip(
        com[2] + variant.get("height", 0.0),
        height + min(0.012, 0.75 * ext[2]),
        height + ext[2] - 0.003,
    )
    wall = bool(not paired and min(ext[:2]) > 0.10)
    offset = 0.0
    # Very large objects are contacted near the measured hands. A center
    # of mass can be in empty space, outside both arms' reach.
    if paired:
        com[2] += np.clip(1.0 - 0.13 / ext[2], 0.0, 1.0) * (
            np.median(tip[:, 2]) - com[2]
        )
        com += along * (
            variant.get("slide", 0.0)
            + (np.median(tip @ along) - com @ along)
            * np.clip(1.0 - 0.28 / max(ext[:2]), 0.0, 1.0)
        )
    else:
        com += along * variant.get("slide", 0.0)
    transverse = UP
    if "roll" in variant:
        # Rotate the search rays in the free end's cross-section. Keep
        # the measured finger order along the material's long axis.
        along = np.eye(3)[np.argmax(ext[:2])]
        axis = Rotation.from_rotvec(along * variant["roll"]).apply(axis)
        com = np.array(variant["section"]) + along * variant["slide"]
        transverse = np.cross(along, axis)
    if wall:
        offset = half * np.sign(axis @ (w[:3] - cent))
    fingers = tuple(variant.get("digits", (1, 2, 3) if paired else (0, 1, 2)))
    spread = variant.get("spread", 0.012)
    if variant.get("vertical"):
        pos = vertical_contacts(tip, fingers, along, ext[2])
    else:
        locs = [-2 * spread, 0, 2 * spread] if paired else [-spread, spread]
        ids = sorted([i for i in fingers if i != 0], key=lambda i: tip[i] @ along)
        pos = {i: (x, 0.0) for i, x in zip(ids, locs, strict=True)}
        pos[0] = (0.0, 0.0)
    faces = []
    for finger in fingers:
        sign = 1.0 if paired or finger == 0 else -1.0
        direction = axis * sign
        # Pinching a thin wall off-centre needs a vertical moment arm.
        lever = -sign * np.sign(offset) * variant.get("lever", 0.0)
        best = None
        for zoffset in (0.0, 0.003, -0.003, 0.009, -0.009, 0.016, -0.016):
            for shift in (0.0, 0.005, -0.005):
                # For a wide hollow shape each finger approaches the same
                # wall from its own side, including the open cavity.
                origin = (
                    com
                    + axis * offset
                    + along * (pos[finger][0] + shift)
                    + transverse * (pos[finger][1] + zoffset + lever)
                )
                radius = 0.6 * half if wall else np.linalg.norm(ext)
                start = r.apply(origin + direction * radius) + pose[:3]
                normal = r.apply(direction)
                length = mj.mj_ray(m, d, start, -normal, mask, True, -1, g, n)
                if length < 0 or n @ normal < 0.05:
                    continue
                pt = start - normal * length
                value = (1.0 - n @ normal) * 0.024 + abs(zoffset) + abs(shift)
                value += 0.35 * np.linalg.norm(pt - pose[:3] - r.apply(tip[finger]))
                if best is None or value < best[0]:
                    best = (value, Patch(finger, int(g[0]), pt, n.copy()))
        if best is not None:
            faces.append(best[1])
    if "leverJoint" in variant:
        contact = surface(
            layout, variant["leverJoint"], variant["depth"], variant["side"]
        )
        if contact:
            faces.append(Patch(1, *contact))
    return faces, axis


def closest(layout, a, b):
    xy = np.empty(6)
    gap = mj.mj_geomDistance(layout.m, layout.d, a, b, 1.0, xy)
    normal = normalized(xy[3:] - xy[:3]) * (1.0 if gap >= 0 else -1.0)
    return gap, normal, xy[:3], xy[3:]


def bounded_solve(H, b, q, layout, h, clearance=0.045):
    x = np.zeros(len(b))
    free = np.ones(len(b), bool)
    for _ in range(4):
        rhs = b - H @ x
        x[free] += np.linalg.solve(H[np.ix_(free, free)], rhs[free])
        # Each hand contributes six root coordinates and 21 finger hinges.
        fingers = x.reshape(-1, 27)[:, 6:]
        mask = free.reshape(-1, 27)[:, 6:]
        limited = np.clip(
            fingers, layout.lo[h] + clearance - q, layout.hi[h] - clearance - q
        )
        active = (limited != fingers) & mask
        fingers[:] = limited
        if not active.any():
            break
        mask &= ~active
    return x


def external_gap(layout, patch, g):
    """Extreme point in a designated approach direction, even inside a thin wall."""
    m, d = layout.m, layout.d
    mesh = m.geom_dataid[g]
    i = m.mesh_vertadr[mesh]
    vertices = m.mesh_vert[i : i + m.mesh_vertnum[mesh]]
    R = d.geom_xmat[g].reshape(3, 3)
    v = vertices[(vertices @ (R.T @ patch.normal)).argmin()]
    p = R @ v + d.geom_xpos[g]
    return float((p - patch.point) @ patch.normal), patch.normal, p


class Supports:
    """Sweep measured finite supports past the hand in the grasp frame."""

    def __init__(self, layout, c, h, k):
        m, d = layout.m, layout.d
        self.ids = np.flatnonzero(layout.hand == h)
        self.centers = []
        self.radii = []
        path = c["target"][:, k]
        start = path[0]
        rest = rotation(start[3:])
        if "gripWindows" in c:
            # The support at the destination can be inaccessible to the
            # giver of a handover, who no longer holds the object by then.
            t = np.arange(len(path))
            seen = np.logical_or.reduce(
                [(t >= a - 4) & (t <= b + 4) for a, b in c["gripWindows"]]
            )
            path = path[seen]
        R = rotation(path[:, 3:])
        normals = (rest * R.inv()).apply(UP)
        self.tilted = bool(np.any(normals[:, 2] < 0.99999))
        for g in np.flatnonzero(
            (m.geom_contype == 2) & (m.geom_type == mj.mjtGeom.mjGEOM_CYLINDER)
        ):
            center = d.geom_xpos[g] + UP * m.geom_size[g, 1]
            relative = rest.apply(R.inv().apply(center - path[:, :3])) + start[:3]
            self.centers.append(relative)
            self.radii.append(np.full(len(path), m.geom_size[g, 0]))
        if self.centers:
            self.centers = np.vstack(self.centers)
            self.radii = np.concatenate(self.radii)
            self.normals = np.tile(normals, (len(self.centers) // len(path), 1))
            ii = np.flatnonzero(
                ((start[:3] - self.centers) * self.normals).sum(1) < 0.24
            )
            self.centers = self.centers[ii]
            self.radii = self.radii[ii]
            self.normals = self.normals[ii]

    def avoid(self, layout):
        if not len(self.centers):
            return
        if self.tilted:
            yield from self.inclined(layout)
            return
        m, d = layout.m, layout.d
        # Broad phase for all links, exact low vertex for near links.
        g = self.ids
        x = d.geom_xpos[g]
        reach = m.geom_rbound[g]
        near = x[:, 2] - reach < self.centers[:, 2].max() + 0.004
        if not near.any():
            return
        for i in g[near]:
            x = d.geom_xpos[i]
            o = self.centers[:, :2] - x[:2]
            mask = (o[:, 0] ** 2 + o[:, 1] ** 2) < (self.radii + m.geom_rbound[i]) ** 2
            if not mask.any():
                continue
            mesh = m.geom_dataid[i]
            a = m.mesh_vertadr[mesh]
            vertices = m.mesh_vert[a : a + m.mesh_vertnum[mesh]]
            R = d.geom_xmat[i].reshape(3, 3)
            v = vertices[(vertices @ R[2]).argmin()]
            p = R @ v + x
            delta = self.centers[:, 2][mask].max() + 0.003 - p[2]
            if delta > 0:
                yield layout.derivative(i, p)[2], delta

    def inclined(self, layout):
        m, d = layout.m, layout.d
        for i in self.ids:
            x = d.geom_xpos[i]
            rel = x - self.centers
            dz = np.einsum("ij,ij->i", rel, self.normals)
            radial = np.einsum("ij,ij->i", rel, rel) - dz * dz
            near = (dz < m.geom_rbound[i] + 0.004) & (
                radial < (self.radii + m.geom_rbound[i]) ** 2
            )
            if not near.any():
                continue
            index = np.argmin(np.where(near, dz, np.inf))
            normal = self.normals[index]
            mesh = m.geom_dataid[i]
            a = m.mesh_vertadr[mesh]
            vertices = m.mesh_vert[a : a + m.mesh_vertnum[mesh]]
            R = d.geom_xmat[i].reshape(3, 3)
            v = vertices[(vertices @ (R.T @ normal)).argmin()]
            p = R @ v + x
            delta = 0.003 - (p - self.centers[index]) @ normal
            if delta > 0:
                yield normal @ layout.derivative(i, p), delta


def fit_pads(
    layout, h, k, w0, q0, patches, approach, supports, angle_scale, wrist_weight=1.0
):
    """Damped contact IK: first locate the pads, then fit tangent planes."""
    m, d = layout.m, layout.d
    w = w0.copy()
    w[:3] += approach
    q = np.clip(q0, layout.lo[h] + 0.06, layout.hi[h] - 0.06)
    stiffness = np.r_[[1 / 0.04] * 3, [1 / angle_scale] * 3, [1 / 0.42] * 21]
    # Extra wrist tracking effort shifts part of the alignment to the
    # fingers. Always compare converged poses on the original physical scale.
    reference = stiffness.copy()
    stiffness[:6] *= wrist_weight
    pairs = {(p.geom, layout.pad[h, p.digit]) for p in patches}
    best = None
    for step in range(54):
        d.qpos[layout.base[h]] = w
        d.qpos[layout.q[h]] = q
        mj.mj_fwdPosition(m, d)
        stage = np.clip((step - 8) / 17, 0.0, 1.0)
        pose_error = np.r_[
            w0[:3] - w[:3],
            (rotation(w[3:]).inv() * rotation(w0[3:])).as_rotvec(),
            q0 - q,
        ]
        J = [np.diag(stiffness)]
        e = [pose_error * stiffness]
        max_gap = 0.0
        pad_dist = 0.0
        for s in patches:
            g = layout.pad[h, s.digit]
            site = d.site_xpos[layout.site[h, s.digit]]
            ctr = site * 0.45 + d.geom_xpos[g] * 0.55
            center_error = s.point + s.normal * 0.0075 - ctr
            size = 0.003 + stage * 0.004
            J.append(layout.derivative(g, ctr) / size)
            e.append(center_error / size)
            pad_dist += np.linalg.norm(center_error)
            if step >= 6:
                gap, normal, _, where = closest(layout, s.geom, g)
                # Match signed distance to actual mesh rather than its site.
                tol = 0.00002 + 0.002 * (1 - stage) ** 2
                if step < 15 or normal @ s.normal < 0.5:
                    gap, normal, where = external_gap(layout, s, g)
                J.append((normal @ layout.derivative(g, where))[None] / tol)
                e.append(np.array([0.000085 - gap]) / tol)
                max_gap = max(max_gap, abs(0.000085 - gap))
        # Keep the other links, palm and forearm clear of support, self
        # collisions, other objects and the surfaces beside the selected ones.
        max_overlap = 0.0
        for row in d.contact:
            i, j = row.geom
            if (
                h not in (layout.hand[i], layout.hand[j])
                or (i, j) in pairs
                or (j, i) in pairs
            ):
                continue
            gap = 0.0012 if layout.hand[i] >= 0 and layout.hand[j] >= 0 else 0.0018
            if step < 8 and (layout.object[i] >= 0 or layout.object[j] >= 0):
                continue
            if row.dist >= gap:
                continue
            v = np.zeros(27)
            for g, sgn in ((i, -1), (j, 1)):
                if layout.hand[g] == h:
                    v += sgn * (row.frame[:3] @ layout.derivative(g, row.pos))
            tol = 0.00017 + 0.002 * (1 - stage) ** 2
            J.append(v[None] / tol)
            e.append(np.array([gap - row.dist]) / tol)
            max_overlap = max(max_overlap, 0.00055 - row.dist)
        for normal, dist in supports.avoid(layout):
            tol = 0.00015 + 0.002 * (1 - stage) ** 2
            J.append(normal[None] / tol)
            e.append(np.array([dist]) / tol)
            max_overlap = max(max_overlap, dist - 0.0015)
        if step >= 25:
            cost = (
                max_gap / 0.00005
                + max_overlap / 0.0002
                + pad_dist / 0.02
                + 0.1 * np.linalg.norm(pose_error * reference)
            )
            if best is None or cost < best[0]:
                best = (cost, w.copy(), q.copy())
            if step >= 33 and max_gap < 0.000008 and max_overlap <= 0:
                break
        A = np.vstack(J)
        b = np.concatenate(e)
        H = A.T @ A + np.diag((stiffness * 1.5) ** 2)
        change = bounded_solve(H, A.T @ b, q, layout, h)
        limit = max(
            1,
            np.linalg.norm(change[:3]) / 0.023,
            np.linalg.norm(change[3:6]) / 0.21,
            abs(change[6:]).max() / 0.26,
        )
        change *= 0.88 / limit
        w[:3] += change[:3]
        w[3:] = quat(rotation(w[3:]) * Rotation.from_rotvec(change[3:6]))
        q += change[6:]
    return best


def grasp(layout, c, ref, sensors, k, h, paired, variant, *, fit=None):
    """Optimize one hand in an anonymous material frame at the resting pose."""
    m, d = layout.m, layout.d
    w0, q0, tip = reference(c, ref, sensors, h, k)
    pose = c["target"][0, k]
    d.qpos[:] = m.qpos0
    if "stage" in c:
        d.qpos[layout.obj] = c["target"][0]
    d.qpos[layout.base[:, 0]] = [-20, 20]
    for j in range(len(layout.obj)):
        if j != k and c["timeline"][j, 0] >= 0:
            d.qpos[layout.obj[j, 0]] = 40 + j
    mj.mj_fwdPosition(m, d)
    patches, axis = targets(layout, c, k, h, tip, w0, paired, variant)
    w0 = move(w0, pose)
    approach = rotation(pose[3:]).apply(axis) * (0.038 if paired else 0) + UP * 0.023
    if fit is None:
        fit = fit_pads(
            layout,
            h,
            k,
            w0,
            q0,
            patches,
            approach,
            Supports(layout, c, h, k),
            variant.get("turn", 0.46),
            variant.get("wristWeight", 1.0),
        )
    cost, w, q = fit
    d.qpos[layout.base[h]] = w
    d.qpos[layout.q[h]] = q
    mj.mj_fwdPosition(m, d)
    mj.mj_fwdVelocity(m, d)
    bias = d.qfrc_bias[layout.dof[h, 6:]] - d.qfrc_passive[layout.dof[h, 6:]]
    inv = rotation(pose[3:]).inv()
    transformed = []
    J = []
    wrist_jac = []
    wrist_bias = None
    if m.nu == 46:
        wrist_dof = m.jnt_dofadr[m.actuator_trnid[42 + h * 2 : 44 + h * 2, 0]]
        wrist_bias = d.qfrc_bias[wrist_dof] - d.qfrc_passive[wrist_dof]
    normal_jac = []
    gaps = []
    for p in patches:
        g = layout.pad[h, p.digit]
        gap, n, pt, handle = closest(layout, p.geom, g)
        if np.linalg.norm(n) < 0.5:
            n = p.normal
        derivative = layout.derivative(g, handle)[:, 6:]
        if wrist_bias is not None:
            # Use the point on the material for the net load on the wrist.
            mj.mj_jac(m, d, layout.jac, None, pt, m.geom_bodyid[g])
            wrist_jac.append(inv.as_matrix() @ layout.jac[:, wrist_dof])
        normal_jac.append(n @ derivative)
        J.append(inv.as_matrix() @ derivative)
        gaps.append(float(gap * 1000))
        transformed.append(
            Patch(p.digit, p.geom, inv.apply(pt - pose[:3]), inv.apply(n))
        )
    if normal_jac:
        a = np.array(normal_jac)
        opening = a.T @ np.linalg.solve(
            a @ a.T + np.eye(len(a)) * 0.00012, np.full(len(a), PAD_OPENING_M)
        )
    else:
        opening = np.zeros(21)
    alignment = [
        a.normal @ inv.apply(b.normal)
        for a, b in zip(transformed, patches, strict=True)
    ]
    required = len(variant.get("digits", (0, 1, 2)))
    if "leverJoint" in variant:
        required += 1
    if "rails" in variant:
        required = 1 + len(variant.get("digits", (1, 2, 3, 4)))
    if "rim" in variant:
        required = len(variant["fingers"]) + 1
    penalty = 100 * (required - len(patches)) + sum(
        max(0, 0.83 - a) * 20 for a in alignment
    )
    if gaps:
        penalty += max(abs(np.asarray(gaps) - 0.085)) * 20
    rel = relative(w, pose)
    use = (c["edges"][:, k, h] > 0) & ref["valid"][:, h] & sensors["on"][:, h]
    observed = ref["wrist"][use, h]
    curve = c["target"][use, k]
    spin = rotation(curve[:, 3:])
    pos = curve[:, :3] + spin.apply(rel[:3])
    error = np.linalg.norm(pos - observed[:, :3], axis=1) * 1000
    turn = (rotation(observed[:, 3:]).inv() * spin * rotation(rel[3:])).magnitude()
    delta = np.array(
        [
            np.median(error),
            np.percentile(error, 90),
            np.rad2deg(np.median(turn)),
            np.rad2deg(np.percentile(turn, 90)),
        ]
    )
    scale = delta / MOTION_SCALE
    source_cost = np.sum(scale**2) + np.sum(np.maximum(0, scale - 1) ** 2) * 45
    details = dict(
        cost=cost + penalty + source_cost,
        motion=delta,
        geometryCost=cost + penalty,
        paired=paired,
        gapsMm=gaps,
        peakOverlapMm=max(0.0, -1000 * min(d.contact.dist, default=0.0)),
        digits=[p.digit for p in patches],
        centers=[p.point for p in transformed],
        normals=[p.normal for p in transformed],
        wristShiftMm=1000 * np.linalg.norm(w0[:3] - w[:3]),
        jointDeg=np.rad2deg(abs(q0 - q).mean()),
        variant=variant,
        gravity=bias,
    )
    return Grip(
        k,
        h,
        relative(w, pose),
        q,
        transformed,
        np.asarray(J),
        opening,
        axis,
        details,
        np.asarray(wrist_jac) if wrist_jac else None,
        wrist_bias,
    )


def button(layout):
    """Return one unactuated spring slider with its own collision material."""
    m = layout.m
    ids = np.flatnonzero(
        (m.jnt_type == mj.mjtJoint.mjJNT_SLIDE) & (m.jnt_stiffness > 0) & m.jnt_limited
    )
    found = []
    for j in ids:
        g = np.flatnonzero((m.geom_bodyid == m.jnt_bodyid[j]) & (m.geom_contype == 1))
        if (
            len(g) == 1
            and m.geom_type[g[0]] == mj.mjtGeom.mjGEOM_BOX
            and m.jnt_range[j, 1] > 0
        ):
            found.append((int(j), int(g[0])))
    return found[0] if len(found) == 1 else None


def press(layout, c, ref, sensors, k, h, feature):
    """Rank fingers by observed distance and static single-pad clearance."""
    j, g = feature
    m, d = layout.m, layout.d
    pose = c["target"][0, k]
    w0, q0, tips = reference(c, ref, sensors, h, k)
    w0 = move(w0, pose)
    d.qpos[:] = m.qpos0
    d.qpos[layout.base[:, 0]] = [-20, 20]
    mj.mj_fwdPosition(m, d)
    normal = -d.xaxis[j].copy()
    center = d.geom_xpos[g].copy()
    point = center + normal * (
        np.abs(d.geom_xmat[g].reshape(3, 3).T @ normal) @ m.geom_size[g]
    )
    inv = rotation(pose[3:]).inv()
    local = inv.apply(point - pose[:3])
    approach = normal * 0.04
    options = []
    support = Supports(layout, c, h, k)
    for digit in np.argsort(np.linalg.norm(tips - local, axis=1)):
        p = Patch(int(digit), g, point, normal)
        cost, w, q = fit_pads(layout, h, k, w0, q0, [p], approach, support, 0.28)
        d.qpos[layout.base[h]] = w
        d.qpos[layout.q[h]] = q
        mj.mj_fwdPosition(m, d)
        mj.mj_fwdVelocity(m, d)
        dofs = layout.dof[h, 6:]
        bias = d.qfrc_bias[dofs] - d.qfrc_passive[dofs]
        pad = layout.pad[h, digit]
        gap, n, pt, where = closest(layout, g, pad)
        J = inv.as_matrix() @ layout.derivative(pad, where)[:, 6:]
        axis = inv.apply(normal)
        patch = Patch(int(digit), g, inv.apply(pt - pose[:3]), axis)
        loss = (
            cost
            + 80 * max(0, 0.99 - n @ normal)
            + np.linalg.norm(pt - point) / 0.002
            + np.linalg.norm(tips[digit] - local) / 0.025
            + np.linalg.norm(w[:3] - w0[:3]) / 0.015
        )
        info = dict(
            cost=loss,
            paired=False,
            gravity=bias,
            travel=m.jnt_range[j, 1],
            spring=m.jnt_stiffness[j],
            digits=[int(digit)],
            gapsMm=[gap * 1000],
            centers=[patch.point],
            normals=[axis],
        )
        options.append(
            Grip(k, h, relative(w, pose), q, [patch], J[None], np.zeros(21), axis, info)
        )
    return sorted(options, key=lambda g: g.info["cost"])
