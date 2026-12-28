"""Combine distinct supported transfers while preserving a single physical clock."""

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

from .common import require
from .interaction import ramp
from .kinematics import quat, rotation


def segments(c):
    if "payloads" not in c:
        return []
    timeline = c["timeline"]
    seq = sorted(np.flatnonzero(timeline[:, 0] >= 0), key=lambda k: timeline[k, 0])
    stages = []
    previous = -1
    for k in seq:
        a, b = timeline[k]
        require(
            a > previous, "Overlapping loads require simultaneous physical planning"
        )
        previous = b
        span = np.full_like(timeline, -1)
        span[k] = [a, b]
        trajectory = c["target"][np.arange(c["n"]).clip(a, b)]
        stages.append(
            dict(
                c,
                timeline=span,
                target=trajectory,
                stage=int(k),
                firstStage=timeline[seq[0], 0],
            )
        )
    return stages


def flight(trajectory, a, b, dt, *, sag=None, footprint=None):
    """Carry a stack clear of its shelves, settling slowly before release.

    A few millimetres of vertical hand noise must not bounce the entire
    payload back onto the surface. Keep the frozen comparison poses intact.
    """
    y = trajectory.copy()
    t = np.arange(len(y))
    duration = min((b - a) / 3, max(8, round(0.5 / dt)))
    y[:, 2] += 0.008 * ramp((t - a) / duration) * ramp((b - t) / duration)
    # Give contact time to settle after the last horizontal motion. A
    # zero terminal speed also avoids an impulsive tilt of the upper layers.
    weight = ramp((b - 2 - t) / duration)
    y[:, :3] = y[b, :3] + weight[:, None] * (y[:, :3] - y[b, :3])
    if sag is not None:
        # A downward hand dip during pickup would press into the support
        # and rebound. Lift vertically first before following the hand.
        launch = (t >= a) & (t < a + duration)
        if y[launch, 2].min() < y[a, 2]:
            blend = ramp((t[launch] - a) / duration)
            y[launch, :2] = y[a, :2] + blend[:, None] * (y[launch, :2] - y[a, :2])
            y[launch, 2] = np.maximum(y[launch, 2], y[a, 2] + 0.008 * blend)
        # Feed forward the last forecast's measured sag before touchdown.
        # Blend out the horizontal hand noise, then approach vertically
        # with a small, smooth velocity and unload the pads on the table.
        blend = 1 - ramp((b - t - duration) / duration)
        start = trajectory[b, 2] + 0.012 * ramp((b - t - 4) / (duration * 1.6))
        settle = sag * (1 + 0.15 * ramp((t - b + 6) / 6))
        y[:, 2] += blend * (start + settle - y[:, 2])
        y[:, :2] += blend[:, None] * (y[b, :2] - y[:, :2])
        weight *= 1 - blend
        if footprint is not None:
            # A noisy height trace can dip back through the support, even
            # after the initial lift. Hold clearance while the footprints
            # overlap, then descend on the already modelled landing path.
            span = max(1e-6, max(footprint[:2]))
            z = y[:, 2]
            for j, progress in (
                (a, ramp((t - a) / duration)),
                (b, ramp((b - t - 4) / (1.6 * duration))),
            ):
                travel = np.linalg.norm(trajectory[:, :2] - trajectory[j, :2], axis=1)
                near = 1 - ramp((travel / span - 0.4) / 0.6)
                if j == b:
                    near *= 1 - blend
                z += near * np.maximum(0, trajectory[j, 2] + 0.008 * progress - z)
            free = ramp((t - a) / duration) * ramp((b - t) / duration)
            z += free * (gaussian_filter1d(z, duration / 6, mode="nearest") - z)
    R = rotation(y[:, 3:])
    delta = (R[b].inv() * R).as_rotvec()
    y[:, 3:] = quat(R[b] * Rotation.from_rotvec(delta * weight[:, None]))
    return y


def combine(lists):
    """Rank combinations of independently fitted stages, no physics restarts."""
    ranking = [(0.0, [])]
    for candidates in lists:
        ranking = sorted(
            [
                (old + extra, prefix + option)
                for old, prefix in ranking
                for extra, option in candidates
            ],
            key=lambda pair: pair[0],
        )[:96]
    return ranking


def join(c, stages, actions):
    """Move between grip frames around the outside of the measured support."""
    seq = iter(zip(stages, actions, strict=True))
    first, output = next(seq)
    w, q, active, local, engage, bias = output
    k = first["stage"]
    t = np.arange(len(w))
    for ctx, (W, Q, A, L, E, B) in seq:
        j = ctx["stage"]
        a = ctx["timeline"][j, 0]
        b = c["timeline"][k, 1]
        f = ramp((t - b - 7) / max(1, a - b - 14))
        center = c["target"][b, k, :2]
        for h in range(2):
            start = rotation(w[:, h, 3:])
            delta = (start.inv() * rotation(W[:, h, 3:])).as_rotvec()
            w[:, h, 3:] = quat(start * Rotation.from_rotvec(delta * f[:, None]))
            for x, y in ((w[:, :, :3], W[:, :, :3]), (q, Q), (local, L), (bias, B)):
                old = x[:, h].copy()
                x[:, h] = np.where(
                    (f == 1)[:, None], y[:, h], old + f[:, None] * (y[:, h] - old)
                )
            bridge = (f > 0) & (f < 1)
            x = w[b + 7, h, :2] - center
            y = W[a - 7, h, :2] - center
            angle = np.arctan2(x[1], x[0])
            turn = np.angle(np.exp(1j * (np.arctan2(y[1], y[0]) - angle)))
            r = np.linalg.norm(x) * (1 - f) + np.linalg.norm(y) * f
            theta = angle + turn * f
            w[bridge, h, :2] = (
                center + np.c_[r * np.cos(theta), r * np.sin(theta)][bridge]
            )
            w[:, h, 2] += 0.028 * np.sin(np.pi * f)
        active[f > 0.5] = A[f > 0.5]
        engage[f > 0.5] = E[f > 0.5]
        k = j
    return w, q, active, local, engage, bias


def ticks(m, cmd, expected):
    joints = np.array([m.joint(side + "_base_free").id for side in ("left", "right")])
    q = m.jnt_qposadr[joints, None] + np.arange(7)
    v = m.jnt_dofadr[joints, None] + np.arange(6)
    d = mj.MjData(m)
    d.qpos[m.jnt_qposadr[m.actuator_trnid[:, 0]]] = cmd["initial"]
    for i in range(len(cmd["ctrl"])):
        d.qpos[q] = cmd["wrist"][i]
        d.qvel[v] = cmd["velocity"][i]
        d.ctrl[:] = cmd["ctrl"][i]
        if i % cmd["stride"] == 0:
            np.testing.assert_array_equal(d.qpos, expected[i // cmd["stride"]])
        mj.mj_step(m, d)
        yield i, d


def integrated_positions(m, cmd, expected):
    """Save every post-step state for a separate load-path verification."""
    arr = np.empty((len(cmd["ctrl"]), m.nq))
    for i, d in ticks(m, cmd, expected):
        arr[i] = d.qpos
    return arr


def passive_contacts(c, result):
    """Identify fingers striking a carried layer instead of its supporting grip."""
    if "payloads" not in c:
        return []
    passive = c["timeline"][:, 0] < 0
    normal = result["object_region_n"][:, passive].sum(axis=(1, 3))
    return np.flatnonzero((normal >= 0.05).any(axis=1)).tolist()


def loss_frames(m, c, layout, cmd, expected):
    """Detect unloaded interfaces in a carried column at integration cadence."""
    if "payloads" not in c:
        return []
    owners = layout.object
    groups = {}
    for root, (a, b) in enumerate(c["timeline"]):
        if a < 0:
            continue
        bodies = np.flatnonzero(c["payloads"][root])
        pairs = list(zip(bodies[:-1], bodies[1:], strict=True))
        weight = (
            abs(m.opt.gravity[2]) * m.body_subtreemass[layout.objects[bodies]].sum()
        )
        for t in range(a, b + 3):
            groups[t] = root, pairs, weight, a, b
    w = np.empty(6)
    forces = np.zeros((len(layout.objects),) * 2)
    missing = set()
    grounded = np.ones(len(expected), bool)
    bearing = np.zeros(len(expected))
    for i, data in ticks(m, cmd, expected):
        frame = i // cmd["stride"]
        if frame not in groups or frame in missing:
            continue
        root, pairs, weight, a, b = groups[frame]
        support = 0.0
        forces.fill(0)
        for j, row in enumerate(data.contact):
            x, y = owners[row.geom]
            if x == y:
                continue
            mj.mj_contactForce(m, data, j, w)
            force = w[:3] @ row.frame[2::3]
            if x < 0 or y < 0:
                if root in (x, y):
                    other = row.geom[0 if y == root else 1]
                    vertical = force if y == root else -force
                    if layout.hand[other] >= 0:
                        bearing[frame] += vertical / cmd["stride"]
                    else:
                        support += vertical
                continue
            forces[x, y] += force
            forces[y, x] -= force
        grounded[frame] &= support + forces[:root, root].sum() > 0.01
        if any(forces[x, y] <= 0.01 for x, y in pairs):
            missing.add(frame)
        elif (i + 1) % cmd["stride"] == 0 and frame > a:
            if not grounded[frame] and bearing[frame] < 0.25 * weight:
                missing.add(frame)
        if frame > b and not grounded[frame]:
            missing.add(frame)
    return sorted(missing)
