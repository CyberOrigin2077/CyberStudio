"""Infer resting surfaces from object measurements, before adding the hands.

All body poses in this file are hypotheses about the recording. No physics
state from a trial is used to construct them. Geometry queries are static.
"""

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.spatial.transform import Rotation

from .common import require


def bottom(m, d, i):
    """World height of the lowest material point on a convex geom."""
    axis = d.geom_xmat[i].reshape(3, 3)[2]
    a = m.geom_size[i]
    typ = m.geom_type[i]
    if typ == mj.mjtGeom.mjGEOM_MESH:
        j = m.geom_dataid[i]
        s = m.mesh_vertadr[j]
        v = m.mesh_vert[s : s + m.mesh_vertnum[j]]
        return d.geom_xpos[i, 2] + float((v @ axis).min())
    if typ == mj.mjtGeom.mjGEOM_BOX:
        depth = abs(axis) @ a
    elif typ == mj.mjtGeom.mjGEOM_CYLINDER:
        depth = a[0] * np.linalg.norm(axis[:2]) + a[1] * abs(axis[2])
    elif typ == mj.mjtGeom.mjGEOM_CAPSULE:
        depth = a[0] + a[1] * abs(axis[2])
    elif typ == mj.mjtGeom.mjGEOM_SPHERE:
        depth = a[0]
    elif typ == mj.mjtGeom.mjGEOM_ELLIPSOID:
        depth = np.linalg.norm(a * axis)
    else:
        raise ValueError("Unsupported contact geometry")
    return d.geom_xpos[i, 2] - depth


def envelope(z, width):
    """Smooth a nonnegative minimum correction without reducing it."""
    upper = maximum_filter1d(z, 2 * width + 1, mode="nearest")
    return np.maximum(z, gaussian_filter1d(upper, width, mode="nearest"))


def material(m):
    bodies = m.jnt_bodyid[m.jnt_type == mj.mjtJoint.mjJNT_FREE]
    owner = np.full(m.nbody, -1, int)
    owner[bodies] = np.arange(len(bodies))
    for i in range(1, m.nbody):
        if owner[i] < 0:
            owner[i] = owner[m.body_parentid[i]]
    ids = owner[m.geom_bodyid]
    geoms = [
        np.flatnonzero((ids == k) & (m.geom_contype == 1)) for k in range(len(bodies))
    ]
    q = m.jnt_qposadr[m.body_jntadr[bodies]][:, None] + np.arange(7)
    d = mj.MjData(m)
    mj.mj_fwdPosition(m, d)
    z0 = np.array(
        [
            min(bottom(m, d, i) for i in coll) - d.xpos[b, 2]
            for coll, b in zip(geoms, bodies, strict=True)
        ]
    )
    return bodies, q, ids, z0


def nesting(m, q, target, base, top, span):
    """Find the first contact when two aligned parts are placed together."""
    d = mj.MjData(m)
    d.qpos[q] = target[0]
    gap = 0.0
    for depth in np.linspace(0, span, 80):
        d.qpos[q[top, 2]] = target[0, top, 2] - depth
        mj.mj_fwdPosition(m, d)
        if d.ncon and d.contact.dist.min() < -1.0e-6:
            break
        gap = depth
    return float(target[0, top, 2] - target[0, base, 2] - gap)


def separate(m, q, ids, target, lower):
    """Project independent measured parts apart along their common normal."""
    d = mj.MjData(m)
    for _ in range(12):
        delta = np.zeros_like(target[..., :3])
        for t in range(len(target)):
            d.qpos[q] = target[t]
            mj.mj_fwdPosition(m, d)
            if not d.ncon:
                continue
            row = d.contact[int(np.argmin(d.contact.dist))]
            if row.dist >= -1e-6:
                continue
            i, j = ids[row.geom]
            if i == j:
                continue
            shift = (0.0001 - row.dist) * row.frame[:3]
            delta[t, i] -= shift / 2
            delta[t, j] += shift / 2
        if not delta.any():
            break
        target[..., :3] += 0.5 * delta + 0.6 * gaussian_filter1d(
            delta, 1.5, axis=0, mode="nearest"
        )
        target[..., 2] = np.maximum(target[..., 2], lower)


def fit_support(m, c, target, fits):
    """Use native collision shape for resting heights and ideal ground contacts."""
    roots, q, ids, bottom_z = material(m)
    require(len(roots) == len(fits), "One free root per source object")
    initial = target.copy()
    lower = np.full(target.shape[:2], -np.inf)
    planes = []
    coupled = {}
    n = len(target)
    verbs = c["verbs"]
    for k, row in enumerate(fits):
        if "passiveCompanion" in row:
            base = row["passiveCompanion"]
            spacing = nesting(m, q, initial, base, k, c["extent"][k, 2])
            coupled[k] = (base, spacing)
            continue
        pose = target[:, k]
        rot = Rotation.from_quat(np.roll(pose[:, 3:], -1, axis=1))
        # Reconstruct displacement at the likely grasp material. Long tools
        # are typically supported nearer their mass center than their tip.
        offset = c["center"][k].copy()
        if not row["twoHand"] and "feature" not in row:
            offset[:2] = m.body_ipos[roots[k], :2]
        point = pose[:, :3] + rot.apply(c["center"][k])
        a, b = row["first"], row["last"]
        turn = np.unwrap(np.arctan2(rot.as_matrix()[:, 1, 0], rot.as_matrix()[:, 0, 0]))
        angle = gaussian_filter1d(turn, 4, mode="nearest")
        t = np.clip(np.arange(n), a, b)
        # Suppress exposure noise in the direction of contact before computing
        # any hand control. A stationary interval stays exactly stationary.
        rot = Rotation.from_euler("z", angle[t, None])
        pose[:, 3:] = np.roll(rot.as_quat(), 1, axis=1)
        pose[:, :3] = gaussian_filter1d(point, 2, axis=0, mode="nearest")[
            t
        ] - rot.apply(offset)
        z = pose[:, 2] + bottom_z[k]
        radius = np.linalg.norm(c["extent"][k, :2]) / 2
        rest = bool(
            np.isin(
                verbs[n // 2 :], ["place", "lower", "replace", "cover", "release"]
            ).any()
        )
        loaded_before = (
            a <= 1 and len(fits) > 1 and not any("passiveCompanion" in x for x in fits)
        )
        # Infer one continuous ground level when the pickup and placement
        # footprints overlap. Never add a second platform above the first.
        com = pose[:, :3] + rot.apply(m.body_ipos[roots[k]])
        dist = np.linalg.norm(com[-1, :2] - com[0, :2])
        grounded = bool(
            "pull" in verbs and not np.isin(verbs, ["pick_up", "lift", "raise"]).any()
        )
        share = dist < 2 * radius or grounded
        if share and rest and not loaded_before:
            level = (z[0] + z[-1]) / 2
            if grounded:
                pose[:, 2] = level - bottom_z[k]
            else:
                # The vertical drift is weakly determined by images. Respect
                # both measured resting endpoints in one consistent frame.
                frac = np.clip((t - a) / max(1, b - a), 0, 1)
                pose[:, 2] += level - ((1 - frac) * z[0] + frac * z[-1])
            z = pose[:, 2] + bottom_z[k]
        row.update(
            placementEvidence=rest,
            restingAtStart=not loaded_before,
            supportedPull=grounded,
            materialOffset=offset.tolist(),
        )
        for j in ([] if loaded_before else [0]) + ([-1] if rest else []):
            p = np.r_[com[j, :2], z[j]]
            r = radius
            if share and rest and not loaded_before:
                p[:2] = (com[0, :2] + com[-1, :2]) / 2
                r += dist / 2
            if any(np.linalg.norm(p - o) < 1.0e-5 for o, _ in planes):
                continue
            planes.append((p, r))
    for k, row in enumerate(fits):
        if k in coupled:
            continue
        radius = np.linalg.norm(c["extent"][k, :2]) / 2
        rot = Rotation.from_quat(np.roll(target[:, k, 3:], -1, axis=1))
        center = target[:, k, :3] + rot.apply(c["center"][k])
        for p, r in planes:
            near = np.linalg.norm(center[:, :2] - p[:2], axis=1) < r + radius
            lower[near, k] = np.maximum(lower[near, k], p[2] - bottom_z[k])
        correction = envelope(np.maximum(lower[:, k] - target[:, k, 2], 0), 2)
        target[:, k, 2] += correction
        # Preserve contact rather than smoothing the object off its support.
        for interval, rest in [
            (slice(0, row["first"] + 1), row["restingAtStart"]),
            (slice(row["last"], None), row["placementEvidence"]),
        ]:
            if rest:
                target[interval, k, 2] -= correction[interval]
    for k, (base, spacing) in coupled.items():
        target[:, k] = target[:, base]
        target[:, k, 2] += spacing
        fits[k]["spacing"] = spacing
    if len(roots) > 1 and not coupled:
        separate(m, q, ids, target, lower)
    for k, row in enumerate(fits):
        delta = np.linalg.norm(target[:, k, :3] - initial[:, k, :3], axis=1)
        row.update(
            medianCorrectionMm=float(np.median(delta) * 1000),
            maxCorrectionMm=float(delta.max() * 1000),
        )
    return planes
