"""Reconstruct out-of-plane transport from a measured hand and support surfaces."""

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation

from .interaction import ramp
from .roles import spans
from .support import bottom, envelope, material


def smooth(x, sigma):
    return gaussian_filter1d(x, sigma, axis=0, mode="nearest")


def unroll(q):
    y = np.array(q, float)
    y[1:] *= np.cumprod(np.where((y[1:] * y[:-1]).sum(1) < 0, -1.0, 1.0))[:, None]
    return y


def hand_frames(c, h):
    use = np.flatnonzero(c["ik_valid"][:, h])

    # Interpolate only to parameterise a command. Missing camera observations
    # retain their original validity masks and can never supervise a fit.
    def path(y):
        return np.array([np.interp(np.arange(c["n"]), use, a) for a in y.T]).T

    pose = c["ik"][use, h * 22]
    q = path(unroll(pose[:, 3:]))
    rot = Rotation.from_quat(np.roll(smooth(q, 3), -1, axis=1))
    w = smooth(path(pose[:, :3]), 3)
    fingers = c["tips"][use, h]
    p = fingers[:, 1:3].mean(1)
    return (
        w,
        rot,
        smooth(path((fingers[:, 0] + p) * 0.5), 3),
        smooth(path(fingers[:, 0] - p), 3),
    )


def level(r):
    """Nearest rotation about the gravity axis."""
    mat = r.as_matrix()
    return Rotation.from_euler(
        "z", np.arctan2(mat[1, 0] - mat[0, 1], mat[0, 0] + mat[1, 1])
    )


def handle_frame(attitude, side, major, wrist, opposition):
    """For an offset handle, prefer the broad end on the wrist side.

    A near-vertical pinch is poorly conditioned in plan view. Fall back to
    the longer baseline from the middle of the grip to the wrist in that case.
    """
    x = attitude.inv().apply(wrist)
    if side * x[major] < 0:
        attitude = attitude * Rotation.from_euler("z", np.pi)
    if (
        np.linalg.norm(opposition[:2]) < abs(opposition[2])
        and np.linalg.norm(wrist[:2]) > 0.04
    ):
        local = np.eye(3)[major] * np.sign(side)
        direction = np.arctan2(wrist[1], wrist[0]) - np.arctan2(local[1], local[0])
        return Rotation.from_euler("z", direction)
    return attitude


def palm_roll(bridge, major):
    """Estimate the handle roll from the thumb and index knuckles.

    The long axis is already known. In its transverse plane use the
    smaller, signed correction toward a level pinch. Retain one third
    of the observed slant to allow for the anatomical thumb offset.
    """
    across = bridge[1 - major]
    if abs(across) < 0.005:
        return 0.0
    slope = np.arctan(bridge[2] / across)
    return float((1 - 2 * major) * slope * (2.0 / 3))


def swing(relative):
    """Remove spin about the upright axis, preserving measured inclination."""
    up = np.array([0.0, 0.0, 1.0])
    normal = relative.apply(up)
    axis = np.cross(up, normal)
    sine = np.linalg.norm(axis, axis=-1)
    theta = np.arctan2(sine, normal[..., 2])
    return axis * (theta / np.maximum(sine, 1.0e-9))[..., None]


def transfer_tilt(m, c, target, fits, planes):
    """Use the same wrist on either side of an exchange to recover inclination."""
    if len(fits) != 1 or "tilt" not in c["verbs"]:
        return
    row = fits[0]
    if "feature" in row or "transfer" not in c["verbs"]:
        return
    a, b = row["first"], row["last"]
    pose = target[:, 0]
    R = Rotation.from_quat(np.roll(pose[:, 3:], -1, axis=1))
    n = len(pose)
    t = np.arange(n)
    tilt = np.zeros((n, 3))
    use = c["edges"][:, 0] > 0
    for h in range(2):
        shared = (c["verbs"] == "transfer") & use.all(1) & c["ik_valid"][:, h]
        if shared.sum() < 4:
            continue
        # Associate an uninterrupted hold even when some contacts have no
        # visible semantic edge. Never substitute the other hand's rotation.
        free = ((t > a) & (t < b)) & (c["verbs"] != "transfer")
        local = R.inv() * hand_frames(c, h)[1]
        baseline = local[shared].mean()
        delta = swing(local * baseline.inv())
        for start, end in spans(free):
            part = slice(start, end + 1)
            votes = use[part].sum(0)
            if votes[h] <= max(5, 2 * votes[1 - h]) or end - start < 18:
                continue
            weight = ramp(
                np.minimum(t - start, end - t) / max(6, round(0.65 / c["dt"]))
            )
            tilt[part] = (weight[:, None] * delta)[part]
    tilt = smooth(tilt, 4.0)
    tilt *= ramp(np.minimum(t - a, b - t) / 8)[:, None]
    if np.linalg.norm(tilt, axis=1).max() < np.deg2rad(10):
        return
    # Keep the visual centre and require the entire tilted shell to clear
    # the same measured surfaces. Leave both resting poses unchanged.
    tilted = R * Rotation.from_rotvec(tilt)
    pose[:, :3] += R.apply(c["center"][0]) - tilted.apply(c["center"][0])
    pose[:, 3:] = np.roll(tilted.as_quat(), 1, axis=1)
    _, q, owner, _ = material(m)
    d = mj.MjData(m)
    geoms = np.flatnonzero((owner == 0) & (m.geom_contype == 1))
    clearance = np.zeros(n)
    for i in range(a + 1, b):
        d.qpos[q[0]] = pose[i]
        mj.mj_fwdPosition(m, d)
        for p, rad in planes:
            for g in geoms:
                if np.linalg.norm(d.geom_xpos[g, :2] - p[:2]) <= rad + m.geom_rbound[g]:
                    clearance[i] = max(clearance[i], p[2] - bottom(m, d, g))
    rise = envelope(clearance, 3)
    pose[a + 1 : b, 2] += rise[a + 1 : b]
    row.update(
        peakTiltDeg=float(np.rad2deg(np.linalg.norm(tilt, axis=1).max())),
        tiltClearanceMm=float(1000 * rise.max()),
    )


def resting_attitude(m, root, addresses, owner):
    """Minimize gravitational potential on a horizontal support near the observed pose."""
    d = mj.MjData(m)
    geoms = np.flatnonzero((owner == 0) & (m.geom_contype == 1))

    def height(x):
        delta = Rotation.from_rotvec([x[0], x[1], 0.0])
        d.qpos[addresses] = np.r_[np.zeros(3), np.roll(delta.as_quat(), 1)]
        mj.mj_fwdPosition(m, d)
        return d.subtree_com[root, 2] - min(bottom(m, d, i) for i in geoms)

    result = minimize(
        height,
        np.zeros(2),
        method="Nelder-Mead",
        options=dict(
            initial_simplex=np.array([[0.0, 0.0], [0.04, 0.0], [0.0, 0.04]]),
            xatol=1.0e-7,
            fatol=1.0e-9,
            maxiter=120,
        ),
    )
    if np.linalg.norm(result.x) < 0.15 and result.fun + 1.0e-6 < height(np.zeros(2)):
        return Rotation.from_rotvec(np.r_[result.x, 0.0])
    return Rotation.identity()


def support_center(center, handle, opposition, radius):
    """Allow an observed underhand pinch at a protruding handle.

    The centre of mass must remain inside the support. A horizontal
    pinch, or a grip near the centre, gives no evidence for a free edge.
    """
    direction = np.asarray(center[:2]) - handle[:2]
    span = np.linalg.norm(direction)
    if span < 0.025 or np.linalg.norm(opposition[:2]) >= abs(opposition[2]):
        return center[:2]
    inset = max(0.012, span / 3)
    return center[:2] + max(0.0, radius - inset) * direction / span


def carry(m, c, target, fits):
    """A rigid palm frame for one-hand carries with changing inclination."""
    if len(fits) != 1 or fits[0].get("feature") or fits[0]["twoHand"]:
        return None
    weights = c["edges"][:, 0].sum(0)
    if (weights > 0).sum() != 1:
        return None
    h = int(weights.argmax())
    extent = c["extent"][0]
    major = np.argmax(extent[:2])
    if extent[major] < 1.6 * extent[1 - major]:
        return None
    n = len(target)
    t = np.arange(n)
    row = fits[0]
    w, r, finger, oppose = hand_frames(c, h)
    a, b = row["first"], row["last"]
    # Stable pickup is near the bottom of the approach. A weak first glove
    # sample can otherwise place a surface through fingers already underneath.
    use = (c["edges"][:, 0, h] > 0) & c["ik_valid"][:, h]
    sample = np.flatnonzero(use & (t <= a + 4) & (t >= a - 0.95 / c["dt"]))
    if not len(sample) or b - a < 20:
        return None
    a = int(sample[(finger[sample, 2] + 0.0004 * np.abs(sample - a)).argmin()])
    placed = bool(
        np.isin(c["verbs"][n // 2 :], ["release", "place", "replace", "lower"]).any()
    )
    if placed:
        release = np.flatnonzero((c["verbs"] == "release") & (t > n // 2))
        if len(release):
            b = max(b, int(release[0] - 4))
        b = min(n - 6, b)
    else:
        b = n - 1
    phase = use & (t >= a) & (t <= b)
    if phase.sum() < 5:
        return None
    root, addresses, owner, bottom_z = material(m)
    h0 = r[a : min(b, a + 6)].mean()
    change = r * h0.inv()
    axis = np.median(oppose[a : a + 6, :2], axis=0)
    if np.linalg.norm(axis) < 0.002:
        return None
    yaw = np.arctan2(axis[1], axis[0]) - (np.pi / 2 if major == 0 else 0)
    attitude = Rotation.from_euler("z", yaw)
    # The larger load-bearing section is closer to the hand than the thin
    # end of an elongated implement. Select it using native collision volume.
    geoms = np.flatnonzero((m.geom_bodyid == root[0]) & (m.geom_contype == 1))
    volume = np.prod(m.geom_aabb[geoms, 3:], axis=1)
    distance = np.linalg.norm(m.geom_pos[geoms] - m.body_ipos[root[0]], axis=1)
    core = int(geoms[(volume / (1 + distance / extent[1 - major])).argmax()])
    local = m.geom_pos[core].copy()
    side = (local - c["center"][0])[major]
    pinch = np.median(oppose[a : a + 6], axis=0)
    offset_handle = abs(side) > 0.1 * extent[major]
    if offset_handle:
        # Near a vertical pinch, a few millimetres of finger retargeting
        # can rotate a projected handle by a quarter turn. Use the observed
        # thumb and opposing fingers to identify an underhand grasp.
        valid = c["ik_valid"][a : a + 6, h]
        digits = c["hand21_world_m"][a : a + 6, h][valid]
        if len(digits) >= 3:
            observed = np.median(digits[:, 4] - digits[:, [8, 12]].mean(1), axis=0)
            if np.linalg.norm(observed[:2]) < abs(observed[2]):
                pinch = observed
        attitude = handle_frame(attitude, side, major, w[a] - finger[a], pinch)
    # Dampen the uncertain slant near each observed support. At the end of a
    # sustained hold no fictitious support or final release is added.
    window = np.clip((b - a) * 0.17, 8, 25)
    ix = t.clip(a, b)
    start = change[a].inv().as_rotvec()
    alignment = Rotation.from_rotvec((1 - ramp((t - a) / window))[:, None] * start)
    predicted = alignment * change[ix] * attitude
    contact = np.median(r[phase].inv().apply(finger[phase] - w[phase]), axis=0)
    # The free palm must have room above the support. Blend the smallest
    # correction back to the measured orientation away from the table.
    hold = attitude.inv().apply(h0.apply(-contact))
    horizontal = np.linalg.norm(hold[:2])
    low = np.arctan2(hold[2], horizontal)
    clearance = max(0.0, 0.062 - (local[2] - bottom_z[0]))
    needed = np.arcsin(np.clip(clearance / max(np.linalg.norm(hold), 1e-6), 0.0, 0.8))
    correction = max(0.0, needed - low)
    axis = np.cross(hold, [0.0, 0.0, 1.0]) / max(1.0e-6, horizontal)
    flying = ramp((t - a) / window)
    if placed:
        flying *= ramp((b - t) / window)
    predicted = predicted * Rotation.from_rotvec(np.outer(-correction * flying, axis))
    if offset_handle and np.linalg.norm(pinch[:2]) < abs(pinch[2]):
        hand = c["hand21_world_m"][phase, h]
        bridge = predicted[phase].inv().apply(hand[:, 2] - hand[:, 5])
        roll = palm_roll(np.median(bridge, axis=0), major)
        # Reserve clearance for the lower edge of a rotated pinch. The
        # complete correction fades out on either measured support.
        shaft = np.eye(3)[major]
        rise = np.cross(shaft, [0.0, 0.0, 1.0]) * -np.sign(side)
        predicted = (
            predicted
            * Rotation.from_rotvec(np.outer(abs(roll) * 0.5 * flying, rise))
            * Rotation.from_rotvec(np.outer(roll * flying, shaft))
        )
        row["palmRollDeg"] = float(np.rad2deg(roll))
    if placed:
        end = (level(predicted[b]) * predicted[b].inv()).as_rotvec()
        predicted = (
            Rotation.from_rotvec(ramp((t - b + window) / window)[:, None] * end)
            * predicted
        )
    quats = smooth(unroll(predicted.as_quat()), 1.8)
    rot = Rotation.from_quat(quats[ix])
    incline = np.arccos(np.clip(rot.as_matrix()[:, 2, 2], -1, 1))
    # Freeze horizontal support orientations exactly, including interpolation.
    for j in (a, b) if placed else (a,):
        tilt = (level(rot[j]) * rot[j].inv()).as_rotvec()
        rot = (
            Rotation.from_rotvec((1 - ramp(abs(t - j) / window))[:, None] * tilt) * rot
        )
    tilt = resting_attitude(m, root[0], addresses[0], owner)
    rot = rot * Rotation.from_rotvec(np.outer(1.0 - flying, tilt.as_rotvec()))
    anchor = w + r.apply(contact)
    anchor = smooth(0.8 * anchor + 0.2 * finger, 2.5)
    point = anchor[ix]
    # Keep the full native collision shell above the initial/final supports.
    z_clear = np.zeros(n)
    d = mj.MjData(m)
    root_q = addresses[0]
    q = np.roll(rot.as_quat(), 1, axis=1)
    for u in range(n):
        d.qpos[root_q] = np.r_[np.zeros(3), q[u]]
        mj.mj_fwdPosition(m, d)
        z_clear[u] = -min(
            bottom(m, d, i)
            for i in np.flatnonzero((owner == 0) & (m.geom_contype == 1))
        )
    position = point - rot.apply(local)
    # Uncertain hand depth is anchored to the native estimated object centre.
    # Use the robust part of the visual correction for the whole carry.
    offset = np.array(row["offset"])
    position += rot.apply(0.20 * offset)
    rest = (a, b) if placed else (a,)
    radius = np.linalg.norm(extent[:2]) / 2
    planes = []
    for u in rest:
        # Both hand and shell must fit above the same support. The minimum
        # wrist height is estimated from the space occupied by the grasp.
        z = min(position[u, 2] - z_clear[u], w[u, 2] - 0.052)
        delta = position[u, 2] - z - z_clear[u]
        position[:, 2] -= delta * (1 - ramp(abs(t - u) / window))
        center = position[u] + rot[u].apply(m.body_ipos[root[0]])
        xy = center[:2]
        if offset_handle:
            observed = np.median(oppose[max(0, u - 3) : u + 4], axis=0)
            handle = position[u] + rot[u].apply(local)
            xy = support_center(center, handle, observed, radius)
            row.setdefault("supportCenterOffsetM", []).append(
                (xy - center[:2]).tolist()
            )
        planes.append((np.r_[xy, z], radius))
    if len(planes) == 2:
        dist = np.linalg.norm(planes[1][0][:2] - planes[0][0][:2])
        if dist < 2 * radius:
            p = (planes[1][0] + planes[0][0]) / 2
            z0, z1 = planes[0][0][2], planes[1][0][2]
            position[:, 2] += p[2] - (z0 + (z1 - z0) * ramp((t - a) / (b - a)))
            planes = [(p, radius + dist / 2)]
    raise_by = np.zeros(n)
    for p, rad in planes:
        near = np.linalg.norm(position[:, :2] - p[:2], axis=1) < rad + radius
        raise_by[near] = np.maximum(
            raise_by[near], p[2] + z_clear[near] - position[near, 2]
        )
    position[:, 2] += envelope(raise_by, 3)
    # Fix the two stationary tails after all filtering.
    for u in rest:
        z = planes[int(u == b) if len(planes) > 1 else 0][0][2]
        err = position[u, 2] - z - z_clear[u]
        position[:, 2] -= err * (1 - ramp(abs(t - u) / window))
        near = np.linalg.norm(position[:, :2] - position[u, :2], axis=1) < 2 * radius
        position[near, 2] = np.maximum(position[near, 2], z + z_clear[near])
    original = target[:, 0, :3].copy()
    target[:, 0, :3] = position[ix]
    target[:, 0, 3:] = q[ix]
    diff = np.linalg.norm(original - position[ix], axis=1) * 1000
    row.update(
        first=a,
        last=b,
        feature="inclined_carry",
        restingAtStart=True,
        placementEvidence=placed,
        materialOffset=local.tolist(),
        peakTiltDeg=float(np.rad2deg(incline.max())),
        restTiltDeg=np.rad2deg(tilt.as_rotvec()).tolist(),
        clearanceRotationDeg=float(np.rad2deg(correction)),
        medianCorrectionMm=float(np.median(diff)),
        maxCorrectionMm=float(diff.max()),
    )
    return planes
