"""Static clearance and arm retargeting for two native articulated hands.

The collision projection uses a private broad-phase copy. It cannot change
the simulator's collision margins, wrist physics, torques, or passive objects.
"""

from copy import copy

import mujoco as mj
import numpy as np
from scipy.interpolate import CubicSpline
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

from . import arm_limits as arm
from .common import STRIDE, require
from .horizon import fit_frames, interpolate
from .metrics import sample, velocities


def smooth(a, sigma):
    return gaussian_filter1d(a, sigma, axis=0, mode="nearest")


def rotation(q):
    return Rotation.from_quat(np.roll(q, -1, axis=-1))


def quat(r):
    return np.roll(r.as_quat(), 1, axis=-1)


def observations(ref):
    """Nearest valid sample for commands only. Never impute measured data."""
    valid = ref["valid"]
    x = np.arange(len(valid))
    nearest = []
    for use in valid.T:
        seen = np.flatnonzero(use)
        require(len(seen) > 0, "No wrist observation")
        nearest.append(seen[np.abs(x[:, None] - seen).argmin(1)])
    idx = np.column_stack(nearest), np.arange(2)
    wrist = ref["wrist"][idx].copy()
    for h in range(2):
        q = wrist[:, h, 3:]
        q[1:] *= np.where(
            np.cumprod(np.where((q[1:] * q[:-1]).sum(1) < 0, -1.0, 1.0)) < 0, -1.0, 1.0
        )[:, None]
        q[:] = quat(rotation(smooth(q, 1.65)))
    wrist[..., :3] = smooth(wrist[..., :3], 1.65)
    fingers = smooth(ref["q"][idx], 1.5)
    return wrist, fingers, ref["local_tips"][idx].mean(2)


class Layout:
    def __init__(self, m, *, margin=0.001):
        self.m = m = copy(m)
        self.d = mj.MjData(m)
        base = np.array([m.joint(side + "_base_free").id for side in ("left", "right")])
        objects = np.setdiff1d(
            np.flatnonzero(m.jnt_type == mj.mjtJoint.mjJNT_FREE), base
        )
        self.objects = m.jnt_bodyid[objects].copy()
        self.obj = m.jnt_qposadr[objects, None] + np.arange(7)
        self.base = m.jnt_qposadr[base, None] + np.arange(7)
        self.joints = m.actuator_trnid[:42, 0].reshape(2, 21).copy()
        self.q = m.jnt_qposadr[self.joints]
        self.dof = np.column_stack(
            (m.jnt_dofadr[base, None] + np.arange(6), m.jnt_dofadr[self.joints])
        )
        self.lo, self.hi = m.actuator_ctrlrange[:42].T.reshape(2, 2, 21)
        self.hand = np.full(m.ngeom, -1, int)
        self.digit = np.full(m.ngeom, -1, int)
        self.owner = np.full(m.nbody, -1, int)
        self.owner[self.objects] = np.arange(len(self.objects))
        for i in range(1, m.nbody):
            if self.owner[i] < 0:
                self.owner[i] = self.owner[m.body_parentid[i]]
        self.object = self.owner[m.geom_bodyid]
        self.pad = np.empty((2, 5), int)
        self.site = np.empty((2, 5), int)
        for g in np.flatnonzero(m.geom_contype == 4):
            name = m.body(int(m.geom_bodyid[g])).name
            side = name.split("_")[0]
            h = ("left", "right").index(side)
            self.hand[g] = h
            f = 5
            if "_finger" in name:
                f = int(name.split("_finger")[1][0]) - 1
                site = m.site(f"{side}_finger{f + 1}_tip")
                if site.bodyid[0] == m.geom_bodyid[g]:
                    self.pad[h, f] = g
                    self.site[h, f] = site.id
            self.digit[g] = f
        require(
            np.all(self.hand[self.pad] == np.array([[0], [1]])),
            "Missing fingertip collision mesh",
        )
        m.geom_margin[self.hand >= 0] = margin
        self.jac = np.empty((3, m.nv))

    def set(self, objects, wrist, fingers):
        self.d.qpos[self.obj] = objects
        self.d.qpos[self.base] = wrist
        self.d.qpos[self.q] = fingers
        mj.mj_fwdPosition(self.m, self.d)

    def derivative(self, g, point):
        h = self.hand[g]
        mj.mj_jac(self.m, self.d, self.jac, None, point, self.m.geom_bodyid[g])
        return self.jac[:, self.dof[h]]

    def constraints(self, engaged):
        # Linearize separation in each contact's own world normal.
        jac = []
        values = []
        for row in self.d.contact:
            i, j = row.geom
            if self.hand[i] < 0 and self.hand[j] < 0:
                continue
            obj = max(self.object[i], self.object[j])
            g = i if self.hand[i] >= 0 else j
            grip = obj >= 0 and engaged[self.hand[g]] == obj and self.digit[g] != 5
            gap = 0.00006 if grip else 0.00085
            if row.dist >= gap:
                continue
            v = np.zeros((2, 27))
            for k, sign in ((i, -1), (j, 1)):
                if self.hand[k] >= 0:
                    v[self.hand[k]] += sign * (
                        row.frame[:3] @ self.derivative(k, row.pos)
                    )
            jac.append(v)
            values.append(gap - row.dist)
        return np.asarray(jac), np.asarray(values)


def correction(layout, objects, wrist, fingers, engaged, *, mobile=True, iterations=10):
    """Smallest local corrections in wrist translations and hinge angles."""
    w = wrist.copy()
    q = fingers.copy()
    # Unit cost corresponds to 9 mm of translation or 0.12 rad at a hinge.
    scale = np.tile(np.r_[[0.009 if mobile else 0] * 3, [0.0] * 3, [0.12] * 21], (2, 1))
    best = None
    for _ in range(iterations):
        layout.set(objects, w, q)
        J, b = layout.constraints(engaged)
        peak = b.max(initial=0.0)
        if best is None or peak < best[0]:
            best = (peak, w.copy(), q.copy())
        if peak < 2e-5:
            break
        A = J * scale
        # Do not ask a hinge to leave its mechanical range.
        combined = (A * b[:, None, None]).sum(0)
        fixed = ((q <= layout.lo + 0.035) & (combined[:, 6:] < 0)) | (
            (q >= layout.hi - 0.035) & (combined[:, 6:] > 0)
        )
        A[:, :, 6:] *= ~fixed
        A = A.reshape(len(b), -1)
        x = np.zeros(A.shape[1])
        norms = np.einsum("ij,ij->i", A, A) + 1e-9
        for _ in range(4):
            for a, limit, norm in zip(A, b, norms, strict=True):
                x += a * max(0.0, (limit - a @ x) / norm)
        change = scale * np.clip(x.reshape(2, -1), -1.3, 1.3)
        w[:, :3] += change[:, :3]
        q = np.clip(q + change[:, 6:], layout.lo + 0.035, layout.hi - 0.035)
    return best


def clear(
    layout, objects, wrist, fingers, active, *, passes=(2.0, 1.0, 0.0), mobile=True
):
    stats = []
    for sigma in passes:
        projected = [
            correction(layout, *z, mobile=mobile)
            for z in zip(objects, wrist, fingers, active, strict=True)
        ]
        res, w, q = map(np.array, zip(*projected))
        stats.append(
            dict(unresolved=int((res > 0.0005).sum()), worstMm=1000 * res.max())
        )
        if sigma:
            w[:, :, :3] = wrist[:, :, :3] + smooth(w[:, :, :3] - wrist[:, :, :3], sigma)
            q = fingers + smooth(q - fingers, sigma)
        wrist = w
        fingers = np.clip(q, layout.lo + 0.035, layout.hi - 0.035)
    return wrist, fingers, stats


def smooth_ticks(wrist):
    """Continuous wrist velocity across observations, with sign-safe rotations."""
    path = wrist.copy()
    q = path[..., 3:]
    sign = np.where((q[:-1] * q[1:]).sum(-1) < 0, -1.0, 1.0)
    q[1:] *= np.cumprod(sign, axis=0)[..., None]
    tick = np.arange(len(wrist) * STRIDE) / STRIDE
    if len(path) == 1:
        return np.repeat(path, STRIDE, axis=0)
    interp = CubicSpline(np.arange(len(path)), path, axis=0, bc_type="clamped")
    y = interp(np.minimum(tick, len(path) - 1))
    y[..., 3:] /= np.linalg.norm(y[..., 3:], axis=2, keepdims=True)
    return y


def recover_reach(dense, requested, dt):
    """Use bounded scapular travel after a failed reach, preserving arm FK."""
    delta = requested[..., :3] - dense["wrist"][..., :3]
    distance = np.linalg.norm(delta, axis=2, keepdims=True)
    delta *= np.minimum(1, arm.SCAPULA_MAX_M / np.maximum(distance, 1e-12))
    # Limit each step relative to the last reachable position, including
    # the unloaded approach and retreat. No joint or target is teleported.
    step = arm.SCAPULA_RATE_MPS * dt
    for i in range(1, len(delta)):
        change = delta[i] - delta[i - 1]
        length = np.linalg.norm(change, axis=1)
        if length.max() > step:
            delta[i] = (
                delta[i - 1]
                + change * np.minimum(1, step / np.maximum(length, 1e-12))[:, None]
            )
    fk = arm.forward(
        dense["reference_origin"],
        dense["reference_yaw_rad"],
        dense["torso_dof"],
        dense["q"],
        scapula_m=delta,
    )
    return dict(dense, scapula_m=delta, **fk)


def dense_arm(m, c, ref, wrist, load, local):
    # Passive loads on a stack or a held workpiece are sensitive to
    # velocity jumps at exposure boundaries. Preserve each exposure while
    # approaching and leaving contact with a continuous velocity.
    if "payloads" in c or "handle" in c or c.get("exchange"):
        requested = smooth_ticks(wrist)
    else:
        requested = sample(wrist, np.arange(len(wrist) * STRIDE) / STRIDE)
    goal = dict(wrist=requested, stride=STRIDE)
    dt = m.opt.timestep
    state, body = fit_frames(c, goal, ref, load, local, dt)
    if c.get("recoverReach"):
        dense = interpolate(
            state,
            goal,
            load,
            dt,
            None,
            iterations=10,
            # Prioritize orientation when the wrists must support a torque.
            # Otherwise keep the position fit for the existing grasp.
            turn_first=bool(c.get("balanceWrists")),
        )
        return recover_reach(dense, requested, dt)
    dense = interpolate(state, goal, load, dt, body)

    def ripple(arm):
        # Wrist errors at *every tick* matter. An exact fit at every exposure
        # can still inject a velocity spike at a finger under load.
        y = arm["wrist"]
        loaded = np.repeat(load > 1.5, STRIDE, axis=0)
        p = y[..., :3] - goal["wrist"][..., :3]
        turn = np.abs((y[..., 3:] * goal["wrist"][..., 3:]).sum(-1))
        deviation = np.linalg.norm(p, axis=2) + 0.2 * np.arccos(np.minimum(turn, 1.0))
        return deviation[loaded].max(initial=0.0)

    initial = ripple(dense)
    if initial > 2.0e-5:
        # Reuse the same constrained whole-body solve. During interpolation
        # prefer continuity over a second application of the visual prior.
        alt = interpolate(state, goal, load, dt, None, iterations=10)
        if ripple(alt) < initial:
            dense = alt
    return dense


def command(m, dense, fingers):
    t = np.arange(len(fingers))
    x = np.minimum(t[-1], np.arange(len(t) * STRIDE) / STRIDE)
    interp = CubicSpline(t, fingers.reshape(len(t), -1), bc_type="clamped")
    q = interp(x)
    # Feed forward native viscous torque; position actuators stay bounded.
    j = m.actuator_trnid[:42, 0]
    b = m.dof_damping[m.jnt_dofadr[j]] - m.actuator_biasprm[:42, 2]
    dt = m.opt.timestep
    control = q + interp(x, 1) * b / (m.actuator_gainprm[:42, 0] * dt * STRIDE)
    lo, hi = m.actuator_ctrlrange[:42].T
    return dict(
        wrist=dense["wrist"],
        velocity=velocities(dense["wrist"], dt),
        stride=STRIDE,
        ctrl=np.clip(control, lo + 0.018, hi - 0.018),
        initial=q[0],
    )
