"""Kinematic completion of a sealed upper-body trajectory in capture coordinates.

The solved torso frame and both arms are boundary conditions. Nothing here is
an input to the wrist controller, contact simulation or its acceptance tests.
"""

import numpy as np
from scipy.linalg import solveh_banded
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

# SMPL-X first 22 joints, in the order of f501_body_observations.JOINTS.
PARENTS = (0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19)

KNEE = np.deg2rad([5.0, 145.0])  # modelling bounds on flexion

PITCH = np.deg2rad(30.0)

# Rows of the position residual and its Jacobian. Each pair is left, right.
POINTS = [6, 3, 0, 1, 2, 4, 5, 7, 8, 9]


def norm(x):
    return np.linalg.norm(x, axis=-1)


def unit(x):
    d = norm(x)
    if np.any(d < 1e-8) or not np.isfinite(d).all():
        raise ValueError("Degenerate full-body direction")
    return x / d[..., None]


def _frame(j):
    right = unit(j[:, 2] - j[:, 1])
    up = j[:, 0] - j[:, 1:3].mean(axis=1)
    front = unit(np.cross(up, right))
    return np.stack((right, front, np.cross(right, front)), axis=-1)


def _targets(source, dt):
    """Interpolate *solver seeds* across isolated interior gaps only."""
    valid = np.isfinite(source).all(axis=(1, 2))
    if not valid[0] or not valid[-1] or np.any(~valid[1:] & ~valid[:-1]):
        raise ValueError("Missing full-body reference span")
    raw = source.copy()
    missing = np.flatnonzero(~valid)
    raw[missing] = (raw[missing - 1] + raw[missing + 1]) * 0.5
    j = gaussian_filter1d(raw, 0.035 / dt, axis=0, mode="nearest")
    # Independently damp displacement of slow feet. The capture contains
    # seated poses and drifting vertical estimates, not a measured floor.
    for h in (0, 1):
        foot = raw[:, [7 + h, 10 + h]].reshape(len(j), 6)
        speed = norm(np.diff(foot, axis=0)) / (np.sqrt(2) * dt)
        weight = 0.45 + (0.38 / dt) ** 2 / (1 + (speed / 0.08) ** 4)
        # First differences reduce sliding, second differences ease the
        # transitions on release/landing. Store just the three upper bands
        # of I + D1.T @ W @ D1 + strength * D2.T @ D2.
        band = np.zeros((3, len(j)))
        band[2] = 1 + np.r_[weight, 0] + np.r_[0, weight]
        band[1, 1:] = -weight
        strength = (0.055 / dt) ** 4
        band[0, 2:] += strength
        band[1, 1:-1] -= 2 * strength
        band[1, 2:] -= 2 * strength
        band[2, :-2] += strength
        band[2, 1:-1] += 4 * strength
        band[2, 2:] += strength
        j[:, [7 + h, 10 + h]] = solveh_banded(band, foot).reshape(-1, 2, 3)
    return j, source[valid]


def _skew(v):
    """Derivative of the rotated vector with respect to a world rotation."""
    x, y, z = np.moveaxis(v, -1, 0)
    o = np.zeros_like(x)
    return np.stack((o, z, -y, -z, o, x, y, -x, o), axis=-1).reshape(*v.shape, 3)


def _rotate(x):
    return Rotation.from_rotvec(x.reshape(-1, 3))


def _bounded_step(lhs, rhs, lo, hi):
    """If a knee or pitch hits its limit, let the free joints take up the error."""
    step = np.linalg.solve(lhs, rhs[..., None])[..., 0]
    clipped = np.clip(step[:, 15:], lo, hi)
    fixed = clipped != step[:, 15:]
    idx = np.flatnonzero(fixed.any(axis=1))
    if len(idx):
        adjust = np.where(fixed[idx], clipped[idx], 0)
        constrained = np.zeros_like(step[idx], dtype=bool)
        constrained[:, 15:] = fixed[idx]
        h = lhs[idx]
        error = rhs[idx] - (h[:, :, 15:] @ adjust[..., None])[..., 0]
        h[constrained] = 0
        h.swapaxes(1, 2)[constrained] = 0
        h += np.eye(18) * constrained[:, None, :]
        error[constrained] = 0
        step[idx] = np.linalg.solve(h, error[..., None])[..., 0]
        step[idx, 15:] += adjust
    return step


def _fit(neck, up, front, pitch, target, lengths, pelvis, dt):
    """Damped least squares, with rotation increments in world coordinates.

    Columns 0:15 are two spine links, rigid pelvis and two hip rotations.
    The last three are knee flexions in the observed bending planes and
    upper spine pitch relative to the fixed torso frame.
    """
    n = len(neck)
    trunk = unit(target[:, [6, 3]] - target[:, [9, 6]]) * lengths[[9, 6], None]
    thigh = unit(target[:, 4:6] - target[:, 1:3])
    shin = unit(target[:, 7:9] - target[:, 4:6])
    cosine = (thigh * shin).sum(-1).clip(-1, 1)
    bend = shin - cosine[..., None] * thigh
    straight = norm(bend) < 1e-4
    if straight.any():
        # A straight leg does not define a hinge plane. Prefer a knee
        # pointing forward, or up if the leg itself is pointing forward.
        frame = _frame(target)
        back = -frame[:, None, :, 1]
        parallel = np.abs((back * thigh).sum(axis=-1, keepdims=True)) > 0.99
        bend[straight] = np.where(parallel, -frame[:, None, :, 2], back)[straight]
    bend = unit(bend - (bend * thigh).sum(-1, keepdims=True) * thigh)
    knee = np.arccos(cosine)
    goals = target[:, POINTS]
    # Ankles are stronger, still soft, targets. An unreachable foot must
    # be free to move instead of stretching the leg or disturbing the hands.
    weights = np.array([1, 1, 1, 1, 1, 1, 1, 5, 5, 1])
    params = np.zeros((n, 18))
    jac = np.zeros((n, 10, 3, 18))

    def forward():
        rotations = _rotate(params[:, :15])
        r = rotations.as_matrix().reshape(n, 5, 3, 3)
        spine = (r[:, :2] @ trunk[..., None]).squeeze(-1)
        hips = pelvis @ r[:, 2].swapaxes(1, 2)
        legs = r[:, 3:]
        upper = (legs @ thigh[..., None]).squeeze(-1)
        tangent = (legs @ bend[..., None]).squeeze(-1)
        flex = knee + params[:, 15:17]
        c, s = np.cos(flex)[..., None], np.sin(flex)[..., None]
        lower = (c * upper + s * tangent) * lengths[7:9, None]
        derivative = (c * tangent - s * upper) * lengths[7:9, None]
        upper = upper * lengths[4:6, None]
        angle = pitch + params[:, 17:18]
        down = np.cos(angle) * up + np.sin(angle) * front
        root = neck - lengths[12] * down
        deriv = lengths[12] * (np.sin(angle) * up - np.cos(angle) * front)
        jac[:, :, :, 17] = deriv[:, None]
        p = np.empty_like(goals)
        p[:, 9] = root
        p[:, :2] = root[:, None] + spine.cumsum(axis=1)
        p[:, 2:5] = p[:, 1:2] + hips
        p[:, 5:7] = p[:, 3:5] + upper
        p[:, 7:9] = p[:, 5:7] + lower
        jac[:, :9, :, :3] = _skew(spine[:, 0:1])
        jac[:, 1:9, :, 3:6] = _skew(spine[:, 1:2])
        jac[:, 2:9, :, 6:9] = _skew(hips[:, [0, 1, 2, 1, 2, 1, 2]])
        for h in (0, 1):
            cols = slice(9 + 3 * h, 12 + 3 * h)
            jac[:, 5 + h, :, cols] = _skew(upper[:, h])
            jac[:, 7 + h, :, cols] = _skew(upper[:, h] + lower[:, h])
            jac[:, 7 + h, :, 15 + h] = derivative[:, h]
        return p, rotations

    # Cost per radian in metres, relative to the measured pose.
    prior = np.array([0.075] * 6 + [0.055] * 11 + [0.075]) ** 2
    lo = np.column_stack([KNEE[0] - knee, -PITCH - pitch])
    hi = np.column_stack([KNEE[1] - knee, PITCH - pitch])
    for it in range(22):
        points, current = forward()
        a = (jac * weights[None, :, None, None]).reshape(n, -1, 18)
        y = ((goals - points) * weights[None, :, None]).reshape(n, -1, 1)
        trans = a.swapaxes(1, 2)
        lhs = trans @ a + (prior + 0.028) * np.eye(18)
        rhs = (trans @ y)[..., 0] - prior * params
        step = _bounded_step(lhs, rhs, lo - params[:, 15:], hi - params[:, 15:])
        step *= np.minimum(0.28 / np.maximum(norm(step), 1e-10), 1)[:, None]
        rotated = _rotate(step[:, :15]) * current
        params[:, :15] = rotated.as_rotvec().reshape(n, 15)
        params[:, 15:] += step[:, 15:]
        # Smooth the *corrections*, leaving two final updates for local fit.
        if it < 20:
            params = gaussian_filter1d(params, 0.035 / dt, axis=0, mode="nearest")
        params[:, 15:] = np.clip(params[:, 15:], lo, hi)
    return forward()[0]


def solve(source, upper, dt):
    """Solve 22 joint centres in world metres on the exposure clock.

    source is the masked SMPL-X observation. upper contains the verified
    neck / torso reference and arm trajectories sampled at the same times.
    No floor height, object transform, contact label or clip ID is used.
    """
    source = np.asarray(source, dtype=float)
    if (
        source.ndim != 3
        or source.shape[1:] != (22, 3)
        or len(source) < 2
        or not np.isfinite(dt)
        or dt <= 0
    ):
        raise ValueError("Invalid body or clock")
    n = len(source)
    pins = {}
    for name in ("neck", "torso", "shoulder", "elbow", "wrist"):
        a = np.asarray(upper.get(name), dtype=float)
        if name == "wrist" and a.shape == (n, 2, 7):
            a = a[..., :3]
        shape = (n, 3) if name in ("neck", "torso") else (n, 2, 3)
        if a.shape != shape or not np.isfinite(a).all():
            raise ValueError(f"Invalid upper-body trajectory: {name}")
        pins[name] = a
    targets, real = _targets(source, dt)
    # Calibrate per segment on real exposures only. Arm lengths are fixed
    # by the upper IK, independent of the observed elbows and wrists.
    lengths = np.r_[0, np.median(norm(real[:, 1:18] - real[:, PARENTS[:17]]), axis=0)]
    if (lengths[1:] < 1e-8).any():
        raise ValueError("Degenerate body segment")
    template = np.median((real[:, :3] - real[:, 3:4]) @ _frame(real), axis=0)
    pelvis = template @ _frame(targets).swapaxes(1, 2)
    out = np.empty_like(source)
    out[:, 12] = pins["neck"]
    out[:, 15] = out[:, 12] + lengths[15] * unit(targets[:, 15] - targets[:, 12])
    out[:, 16:18] = pins["shoulder"]
    out[:, 18:20] = pins["elbow"]
    out[:, 20:22] = pins["wrist"]
    # The upper IK can include a bounded scapular translation in world
    # metres, after the rigid collar. Fit the clavicle to the carriage's
    # neutral point and keep the verified moving shoulder as the arm root.
    collar = pins["shoulder"]
    if "scapula_m" in upper:
        from .arm_limits import SCAPULA_MAX_M, SCAPULA_RATE_MPS

        travel = np.asarray(upper["scapula_m"], dtype=float)
        if (
            travel.shape != collar.shape
            or not np.isfinite(travel).all()
            or np.any(norm(travel) > SCAPULA_MAX_M + 1e-10)
            or np.any(norm(np.diff(travel, axis=0)) > SCAPULA_RATE_MPS * dt + 1e-10)
        ):
            raise ValueError("Invalid scapular travel")
        collar = collar - travel
    up = unit(pins["neck"] - pins["torso"])
    right = unit(collar[:, 1] - collar[:, 0])
    front = unit(np.cross(up, right))
    inclination = targets[:, 12] - targets[:, 9]
    pitch = np.arctan2((inclination * front).sum(1), (inclination * up).sum(1))
    pitch = pitch.clip(-PITCH, PITCH)[:, None]
    out[:, POINTS] = _fit(out[:, 12], up, front, pitch, targets, lengths, pelvis, dt)
    # Solve the rigid collar links by the cosine rule.
    line = collar - out[:, 9:10]
    d = norm(line)
    axis = unit(line)
    rise = unit(up[:, None] - (up[:, None] * axis).sum(-1, keepdims=True) * axis)
    along = (d**2 + lengths[13:15] ** 2 - lengths[16:18] ** 2) / (2 * d)
    height_sq = lengths[13:15] ** 2 - along**2
    if np.any(height_sq < -1e-10):
        raise ValueError("Unreachable shoulder span")
    height = np.sqrt(np.maximum(0, height_sq))
    out[:, 13:15] = out[:, 9:10] + along[..., None] * axis + height[..., None] * rise
    out[:, 10:12] = out[:, 7:9] + lengths[10:12, None] * unit(
        targets[:, 10:12] - targets[:, 7:9]
    )
    if not np.isfinite(out).all():
        raise ValueError("Invalid full-body solution")
    return out
