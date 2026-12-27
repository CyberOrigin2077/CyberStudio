"""Infer paired load-bearing rails above a wide body using collision geometry.

An isolated back, post, or seat cannot satisfy the paired-rail test. The
source hand span fixes metric scale and retained stereo points resolve the
remaining front/back ambiguity. No camera or image landmarks are configured.
"""

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .interaction import ramp, vertices
from .support import material


def rails(m, root):
    top = []
    for g in np.flatnonzero(
        (m.geom_bodyid == root) & (m.geom_contype == 1) & (m.geom_dataid >= 0)
    ):
        v = vertices(m, g)
        centers = v.mean(0)
        _, _, axes = np.linalg.svd(v - centers, full_matrices=False)
        span = np.ptp(v @ axes.T, axis=0)
        if (
            centers[2] > m.body_ipos[root, 2]
            and abs(axes[0, 2]) < 0.55
            and span[0] > 1.45 * span[1:].max()
            and span[1:].max() < 0.1
        ):
            top.append((int(g), centers, axes[0]))
    if len(top) < 2:
        return None
    p = np.array([x[1] for x in top])
    D = np.array([x[2][:2] for x in top])
    D /= np.linalg.norm(D, axis=1)[:, None]
    # Find collinear members at similar height, separated across their common axis.
    best = None
    for i, (g, x, _) in enumerate(top):
        mask = (np.abs(p[:, 2] - x[2]) < 0.065) & (np.abs(D @ D[i]) > 0.84)
        along = np.linalg.eigh(D[mask].T @ D[mask])[1][:, -1]
        normal = np.array([-along[1], along[0]])
        signed = (p[:, :2] - m.body_ipos[root, :2]) @ normal
        left = mask & (signed < -0.08)
        right = mask & (signed > 0.08)
        if not left.any() or not right.any():
            continue
        a, b = [np.median(p[selected], axis=0) for selected in (left, right)]
        span = np.linalg.norm(a[:2] - b[:2])
        if abs(along @ (a - b)[:2]) > 0.30 * span:
            continue
        if abs((a[2] - b[2])) > 0.04:
            continue
        score = mask.sum() + span
        if best is None or score > best[0]:
            best = (
                score,
                dict(
                    axis=np.r_[normal, 0.0],
                    along=np.r_[along, 0.0],
                    left=np.array(
                        [row[0] for row, u in zip(top, left, strict=True) if u]
                    ),
                    right=np.array(
                        [row[0] for row, u in zip(top, right, strict=True) if u]
                    ),
                    points=np.array([a, b]),
                ),
            )
    return best[1] if best else None


def supported_motion(m, c, target, fits):
    if len(fits) != 1 or not fits[0].get("twoHand") or "pull" not in c["verbs"]:
        return None
    roots, _, _, bottom = material(m)
    rail = rails(m, roots[0])
    if rail is None:
        return None
    row = fits[0]
    palm = (c["tips"][:, :, 0] + c["tips"][:, :, 1:4].mean(2)) * 0.5
    delta = palm[:, 1] - palm[:, 0]
    valid = c["ik_valid"].all(1) & (c["edges"][:, 0] > 0).all(1)
    n = len(target)
    t = np.arange(n)
    a, b = row["first"], row["last"]
    use = valid & (t >= a) & (t <= b)
    if use.sum() < 8:
        return None
    middle = palm.mean(1)
    middle = np.array([np.interp(t, t[valid], u) for u in middle[valid].T]).T
    middle = gaussian_filter1d(middle, 4, axis=0, mode="nearest")
    axis = np.median(delta[use, :2], axis=0)
    observed = np.linalg.norm(axis)
    pair = rail["points"]
    if not 0.65 < observed / np.linalg.norm(pair[0] - pair[1]) < 1.45:
        return None
    yaw = np.arctan2(axis[1], axis[0]) - np.arctan2(rail["axis"][1], rail["axis"][0])
    pull = np.flatnonzero(c["verbs"] == "pull")
    first, last = pull[[0, -1]]
    if last - first < 5:
        return None
    begin = max(a, int(first) - 6)
    finish = min(b, int(last) + 7)
    # A light touch before a supported pull can still be a moving hand.
    # Leave a short, two-handed preload before the measured displacement.
    a = max(a, begin - max(5, int(round(0.20 / c["dt"]))))
    # Suppress high-frequency depth noise in the two hands while keeping
    # the measured average displacement and order of movement.
    translation = middle[t.clip(begin, finish)] - middle[begin]
    center = np.median((middle - translation)[use], axis=0)
    offset = pair.mean(0)
    offset -= rail["along"] * (rail["along"] @ (offset - m.body_ipos[roots[0]]))
    scene = mj.mjtGeom.mjGEOM_MESH
    mesh = np.vstack(
        [
            vertices(m, i)
            for i in np.flatnonzero(
                (m.geom_bodyid == roots[0]) & (m.geom_type == scene)
            )
        ]
    )
    tree = cKDTree(mesh)
    frames, index, x = c["stereo"]
    keep = (index == 0) & valid[frames]
    evidence = x[keep] - center - translation[frames[keep]]
    candidates = []
    for angle in (yaw, yaw + np.pi):
        r = Rotation.from_euler("z", angle)
        score = 0.0
        if len(evidence):
            distance = tree.query(r.inv().apply(evidence) + offset)[0]
            score = np.minimum(distance, 0.15).mean()
        candidates.append((float(score), r))
    _, rotation = min(candidates, key=lambda v: v[0])
    original = target[:, 0, :3].copy()
    location = center - rotation.apply(offset)
    # A modest unloading stroke follows the measured rise during the pull.
    # Bound the vertical component by the actual two-hand excursion.
    excursion = np.percentile(middle[use, 2], 80) - np.percentile(middle[use, 2], 20)
    dz = float(np.clip(excursion, 0.0, 0.012))
    lift = ramp((t - a) / max(5, begin - a)) * ramp((b - t) / max(5, b - finish))
    translation[:, 2] = dz * lift
    target[:, 0, :3] = location + translation
    target[:, 0, 3:] = np.roll(rotation.as_quat(), 1)
    err = np.linalg.norm(target[:, 0, :3] - original, axis=1)
    row.update(
        feature="bilateral_rails",
        first=int(a),
        restingAtStart=True,
        placementEvidence=True,
        railSpanM=float(np.linalg.norm(pair[0] - pair[1])),
        observedHandSpanM=float(observed),
        unweightedRiseM=dz,
        stereoResidualM=[v[0] for v in candidates],
        medianCorrectionMm=float(1000 * np.median(err)),
        maxCorrectionMm=float(1000 * np.max(err)),
    )
    level = location[2] + bottom[0]
    radius = (
        np.linalg.norm(c["extent"][0, :2]) / 2
        + np.linalg.norm(translation[:, :2], axis=1).max()
    )
    return [(np.r_[location[:2], level], radius)]


def contacts(layout, c, k, tip, w, variant):
    from .grip import UP, Patch, normalized
    from .kinematics import rotation

    m, d = layout.m, layout.d
    rail = variant["rails"]
    outward = rail["axis"]
    side = int((w[:3] - rail["points"].mean(0)) @ outward > 0)
    if not side:
        outward = -outward
    tang = rail["along"]
    slot = rail["points"][side].copy()
    slot += tang * (
        variant.get("slide", 0.0) + tang @ (m.body_ipos[layout.objects[k]] - slot)
    )
    pieces = rail["right" if side else "left"]
    pose = c["target"][0, k]
    rot = rotation(pose[3:])
    m.geom_group[:] = 0
    m.geom_group[pieces] = 1
    m.geom_rgba[pieces, 3] = 1.0
    mask = np.array([0, 1, 0, 0, 0, 0], np.uint8)
    hits = []
    fingers = list(variant.get("digits", [1, 2, 3, 4]))
    fingers.sort(key=lambda i: tip[i] @ tang)
    offsets = variant.get("spread", 0.021) * (
        np.arange(len(fingers)) - (len(fingers) - 1) * 0.5
    )
    direction = normalized(UP + variant.get("slant", 0.0) * outward)
    cross = np.cross(direction, tang)
    for i, offset in [(0, 0.0), *zip(fingers, offsets, strict=True)]:
        axis = direction * (1 if i == 0 else -1)
        normal = rot.apply(axis)
        g = np.full(1, -1, np.int32)
        v = np.empty(3)
        best = None
        for dy in (0.0, 0.004, -0.004, 0.008, -0.008, 0.012, -0.012, 0.016, -0.016):
            for dx in (0.0, 0.003, -0.003):
                source = slot + (offset + dx) * tang + dy * cross + axis * 0.09
                origin = pose[:3] + rot.apply(source)
                dist = mj.mj_ray(m, d, origin, -normal, mask, True, -1, g, v)
                if dist < 0 or v @ normal < 0.65:
                    continue
                quality = abs(dx) + 0.2 * abs(dy) + 0.06 * (1.0 - v @ normal)
                pt = origin - dist * normal
                if best is None or quality < best[0]:
                    best = quality, Patch(i, int(g[0]), pt, v.copy())
        if best is not None:
            hits.append(best[1])
    return hits, outward
