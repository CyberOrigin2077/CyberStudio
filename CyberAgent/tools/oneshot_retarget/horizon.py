"""Source-seeded two-arm inverse kinematics over the complete exposure clock.

A banded Gauss-Newton step couples the torso with both hands and adjacent
exposures. Contact weights and material point offsets come from this fit's
own fresh hand forecast. Kinematic constraints are imposed again at solver
resolution, with no pass-through path for unsupported wrist targets.
"""

import numpy as np
from scipy.linalg import solveh_banded
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.spatial.transform import Rotation

from . import arm_limits as arm
from .arm_jacobian import linearize

LOW = np.r_[arm.TORSO_LOWER, np.tile(arm.Q_LOWER, 2)]

HIGH = np.r_[arm.TORSO_UPPER, np.tile(arm.Q_UPPER, 2)]

RATE = np.r_[arm.TORSO_RATE, np.tile(arm.Q_RATE, 2)]

SCALE = np.r_[[0.07] * 3, [0.25] * 3, [0.55] * 16]

D = len(RATE)

IDX = np.arange(D)


def feasible(x, dt, fraction=1.0):
    """Midpoint of Lipschitz lower and upper envelopes, with box limits."""
    v = np.clip(x, LOW, HIGH)
    ramp = np.arange(len(v))[:, None] * (RATE * fraction * dt)

    def upper(a):
        past = np.minimum.accumulate(a - ramp, axis=0) + ramp
        future = np.minimum.accumulate((a + ramp)[::-1], axis=0)[::-1] - ramp
        return np.minimum(past, future)

    return np.clip((upper(v) - upper(-v)) * 0.5, LOW, HIGH)


def reference(c, n, dt):
    """Smooth camera/body estimates only. Original observations stay immutable."""
    origin, yaw = arm._references(c, n)
    yaw = np.unwrap(yaw)
    origin = gaussian_filter1d(origin, 3.5, axis=0, mode="nearest")
    yaw = gaussian_filter1d(yaw, 4, mode="nearest")
    for i in range(1, n):
        diff = origin[i] - origin[i - 1]
        origin[i] = origin[i - 1] + diff * min(
            1, arm.REFERENCE_SPEED_MPS * dt / max(1e-12, np.linalg.norm(diff))
        )
        yaw[i] = yaw[i - 1] + np.clip(
            yaw[i] - yaw[i - 1],
            -arm.REFERENCE_YAW_RATE * dt,
            arm.REFERENCE_YAW_RATE * dt,
        )
    return origin, yaw


def _rotvec(r):
    return (
        Rotation.from_matrix(r.reshape(-1, 3, 3))
        .as_rotvec()
        .reshape(r.shape[:-2] + (3,))
    )


def _banded(H, g, edge):
    """Solve a block-tridiagonal SPD system with diagonal first differences."""
    n = len(H)
    bands = np.zeros((D + 1, n * D))
    row, col = np.tril_indices(D)
    bands[(row - col)[:, None], col[:, None] + D * np.arange(n)] = H[:, row, col].T
    term = edge.reshape(-1)
    bands[D, : len(term)] = -term
    bands[0, : len(term)] += term
    bands[0, D:] += term
    return solveh_banded(
        bands, g.reshape(-1), lower=True, check_finite=False, overwrite_ab=True
    ).reshape(n, D)


def _error(P, R, J, target, Rt, local, load):
    """Linearize world-space pad centroids alongside wrist pose objectives."""
    diff = target[..., :3] - P
    turn = _rotvec(Rt @ R.swapaxes(-2, -1))
    offset = (R @ local[..., None])[..., 0]
    point = (Rt @ local[..., None])[..., 0] - offset + diff
    vec = np.concatenate((diff, turn * 0.103, point), axis=-1)
    Jp = J[:, :, :3, :]
    Jr = J[:, :, 3:, :]
    tip = Jp + np.cross(Jr.swapaxes(-2, -1), offset[:, :, None]).swapaxes(-2, -1)
    jac = np.concatenate((Jp, Jr * 0.103, tip), axis=2)
    emphasis = np.repeat(load[..., None], 9, axis=-1)
    emphasis[:, :, 6:] *= 1.8
    return vec * emphasis, jac * emphasis[..., None]


def _initial(c, origin, yaw, wrist, prior):
    q = []
    for i, w in enumerate(wrist):
        # A neutral source orientation supplies the seed even when the hand
        # target already includes a task-space grasp adjustment.
        observed = np.where(np.isfinite(prior[i]).all(-1, keepdims=True), prior[i], w)
        q0, *_ = arm._source_seed(c, w, origin[i], yaw[i], i, observed)
        q.append(q0)
    return np.column_stack(
        (np.zeros((len(wrist), 6)), np.array(q).reshape(len(wrist), 16))
    )


def _solve(origin, yaw, w, dt, prior, load, local, x0, *, refine, body=None):
    """Activate speed and position walls gradually, then project exactly."""
    n = len(w)
    x = x0.copy()
    target = arm._matrix(w[..., 3:])
    soft = 0.90 * RATE * dt
    speed = SCALE / soft
    # The angular and torso penalties share physical units after scaling.
    schedules = [
        (9, 0.04, 0.40),
        (8, 0.30, 0.25),
        (8, 2.0, 0.12),
        (6, 18.0, 0.06),
        (6, 130.0, 0.025),
        (5, 1200.0, 0.010),
    ]
    if refine:
        schedules = [(4, 1.0, 0.10), (5, 32.0, 0.05), (5, 600.0, 0.016)]
    for repeats, penalty, trust in schedules:
        for _ in range(repeats):
            p, R, J = linearize(origin, yaw, x)
            err, jac = _error(p, R, J, w, target, local, load)
            jac = jac.reshape(n, -1, D) * SCALE
            H = jac.swapaxes(1, 2) @ jac
            g = (jac.swapaxes(1, 2) @ err.reshape(n, -1, 1)).squeeze(-1)
            if body is not None:
                H_body, g_body = body.normal(origin, yaw, x, SCALE)
                H += H_body
                g += g_body
            reg = 2e-6 if penalty < 1 else 5e-9
            H[:, IDX, IDX] += reg + (0.0001 if penalty < 1 else 0.000002)
            g += reg * ((prior - x) / SCALE)
            wall = np.clip(x, LOW, HIGH) - x
            H[:, IDX, IDX] += (wall != 0) * penalty
            g += penalty * wall / SCALE
            diff = np.diff(x, axis=0)
            excess = diff - np.clip(diff, -soft, soft)
            smooth = (0.000007 if penalty < 1 else 0.00000008) * speed**2
            edge = smooth + penalty * (excess != 0)
            grad = (smooth * diff + penalty * excess) / SCALE
            g[:-1] += grad
            g[1:] -= grad
            step = _banded(H, g, edge)
            # A local trust radius keeps an isolated outlier from freezing
            # both hands for the entire recording.
            peak = maximum_filter1d(np.max(np.abs(step), axis=1), 5)
            x += (
                SCALE * step * np.minimum(1.0, trust / np.maximum(peak[:, None], 1e-12))
            )
            if peak.max() < 1e-8:
                break
        x = feasible(x, dt, 0.96)
    return x


def _polish(origin, yaw, x, w, dt, load, iterations=6, *, body=None, turn_only=False):
    """Solve the remaining small bounded nonlinear residual at every tick."""
    target = arm._matrix(w[..., 3:])
    margin = RATE * (dt * (1 - 1e-7))
    for _ in range(iterations):
        p, R, J = linearize(origin, yaw, x)
        err = np.concatenate(
            (w[..., :3] - p, 0.105 * _rotvec(target @ R.swapaxes(-1, -2))), axis=-1
        )
        if np.max(np.abs(err)) < 1e-12 and (body is None or _ > 0):
            break
        J[:, :, 3:] *= 0.105
        if turn_only:
            # A mobile shoulder can correct translation, but not orientation.
            J[:, :, :3] = 0
            err[..., :3] = 0
        lo, hi = LOW - x, HIGH - x
        d = np.diff(x, axis=0)
        slack1 = (margin + d) * 0.499
        slack2 = (margin - d) * 0.499
        hi[:-1] = np.minimum(hi[:-1], slack1)
        hi[1:] = np.minimum(hi[1:], slack2)
        lo[:-1] = np.maximum(lo[:-1], -slack2)
        lo[1:] = np.maximum(lo[1:], -slack1)
        hi = np.maximum(hi, 0)
        lo = np.minimum(lo, 0)
        # Solve the free axes again after a step hits a wall. Torso variables
        # are shared by both arms, so the loaded hand can recruit the trunk.
        A = (J * load[..., None, None]).reshape(len(x), 12, D)
        b = (err * load[..., None]).reshape(len(x), 12, 1)
        step = np.zeros_like(x)
        if body is not None and _ == 0:
            step = np.clip(body.preference(origin, yaw, x, SCALE), lo, hi)
        free = np.ones_like(x, dtype=bool)
        for outer in range(3):
            scale = SCALE * free
            B = A * scale[:, None, :]
            G = B @ B.swapaxes(1, 2)
            G[:, np.arange(12), np.arange(12)] += 1e-10
            move = (
                scale
                * (B.swapaxes(1, 2) @ np.linalg.solve(G, b - A @ step[..., None]))[
                    :, :, 0
                ]
            )
            raw = step + move
            step = np.clip(raw, lo, hi)
            hit = (raw < lo) | (raw > hi)
            if not np.any(hit):
                break
            free &= ~hit
        x += step
    return x


def fit_frames(c, request, ref, load, local, dt, *, previous=None):
    """Return FK at every integration step plus reusable in-invocation state."""
    stride = int(request["stride"])
    goal = request["wrist"]
    w = goal[::stride]
    n = len(w)
    delta = dt * stride
    if n < 1 or load.shape != (n, 2) or local.shape != (n, 2, 3):
        raise ValueError("Mismatched arm fit inputs")
    if previous is None:
        o, y = reference(c, n, delta)
        prior = _initial(c, o, y, w, np.where(ref["valid"][..., None], ref["wrist"], w))
        x = feasible(gaussian_filter1d(prior, 2.5, axis=0), delta, 0.92)
    else:
        o, y, prior, x = previous
    body = c.get("body_objective")
    if body is not None:
        body = body.frames(load, stride)
    x = _solve(
        o, y, w, delta, prior, load, local, x, refine=previous is not None, body=body
    )
    x = _polish(o, y, x, w, delta, load, 9, body=body)
    return (o, y, prior, x), body


def interpolate(state, request, load, dt, body, *, iterations=5, turn_first=False):
    """Polish at physics cadence, then compute one self-consistent FK stream."""
    o, y, _, x = state
    stride = int(request["stride"])
    n = len(x)
    goal = request["wrist"]
    indices = np.arange(n * stride) // stride
    j = np.minimum(n - 1, indices + 1)
    alpha = np.arange(n * stride) % stride / stride

    def dense(v):
        f = alpha.reshape((-1,) + (1,) * (v.ndim - 1))
        return v[indices] + (v[j] - v[indices]) * f

    frame_origins, frame_yaws, commands = dense(o), dense(y), dense(x)
    commands = _polish(
        frame_origins,
        frame_yaws,
        commands,
        goal,
        dt,
        load[indices],
        iterations=iterations,
        body=body.dense(indices, j, alpha) if body is not None else None,
    )
    if turn_first:
        # Two passes reclaim a little rate headroom at saturated joints.
        # The caller then solves for bounded scapular travel and checks FK.
        for i in range(2):
            if i:
                commands = feasible(commands, dt, 0.99)
            commands = _polish(
                frame_origins,
                frame_yaws,
                commands,
                goal,
                dt,
                load[indices],
                iterations=9,
                turn_only=True,
            )
    dof = commands[:, :6]
    q = commands[:, 6:].reshape(len(commands), 2, 8)
    stream = dict(
        reference_origin=frame_origins,
        reference_yaw_rad=frame_yaws,
        torso_dof=dof,
        q=q,
        scapula_m=np.zeros((len(commands), 2, 3)),
        dt=np.array(dt),
        schema=np.asarray(arm.SCHEMA),
        motion_stopped=np.zeros(len(commands), bool),
        plan_tick=np.arange(len(commands)),
        **arm.forward(frame_origins, frame_yaws, dof, q),
    )
    return stream


def fit(c, request, ref, load, local, dt, *, previous=None):
    state, body = fit_frames(c, request, ref, load, local, dt, previous=previous)
    stream = interpolate(state, request, load, dt, body)
    if not arm.audit(stream, dt=dt)["passed"]:
        raise ValueError("Horizon FK or rate violation")
    return stream, state
