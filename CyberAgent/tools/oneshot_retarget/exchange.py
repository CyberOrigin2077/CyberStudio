"""Two-hand transfers with periods of single-hand support.

A transfer needs two grasps that can each carry the full load at different
tilts, yet can coexist while the load changes hands. All positions and
wrenches below are in the object's frame unless explicitly transformed.
"""

from itertools import product

import mujoco as mj
import numpy as np
from scipy.linalg import block_diag
from scipy.optimize import linprog
from scipy.spatial.transform import Rotation

from . import grip as gr
from . import roles
from .force import wrench
from .grip import UP, closest, move, normalized
from .interaction import ramp
from .kinematics import STRIDE, quat, rotation, smooth_ticks
from .metrics import velocities


def actuators(h):
    return np.r_[21 * h : 21 * h + 21, 42 + 2 * h : 44 + 2 * h]


def effort(layout, g, friction, minimum=0.08):
    """Minimize peak motor utilization under six equilibrium constraints.

    Approximate dry friction with a polygon. Only the planning estimate
    has a safety margin. The plant keeps its original contact model.
    """
    m = layout.m
    center = m.body_ipos[layout.objects[g.k]]
    normal = -np.array([p.normal for p in g.patches])
    moment = np.hstack([np.cross(p.point - center, np.eye(3)).T for p in g.patches])
    A = np.vstack([np.tile(np.eye(3), len(normal)), moment])
    angles = np.arange(12)[:, None] * (np.pi / 6)
    blocks = []
    for x in normal:
        y = normalized(np.cross(np.eye(3)[np.argmin(abs(x))], x))
        z = np.cross(x, y)
        blocks.append(
            np.vstack([-x, np.cos(angles) * y + np.sin(angles) * z - friction * x])
        )
    cone = block_diag(*blocks)
    bounds = np.zeros(len(cone))
    bounds[:: len(angles) + 1] = -minimum
    jac = np.concatenate((g.jac, g.wrist_jac), axis=-1).reshape(-1, 23).T
    j = actuators(g.h)
    ctrl = m.actuator_ctrlrange[j] - np.r_[g.q, 0.0, 0.0][:, None]
    kp = m.actuator_gainprm[j, 0]
    lo = np.maximum(m.actuator_forcerange[j, 0], (ctrl[:, 0] + 0.005) * kp)
    hi = np.minimum(m.actuator_forcerange[j, 1], (ctrl[:, 1] - 0.005) * kp)
    G = np.vstack([np.c_[cone, np.zeros(len(cone))], np.c_[jac, -hi], np.c_[-jac, lo]])
    B = np.c_[A, np.zeros(6)]
    cost = np.r_[0.001 * normal.ravel(), 1.0]
    gravity = np.r_[g.info["gravity"], g.wrist_bias]

    def solve(load, bias=gravity):
        result = linprog(
            cost,
            A_ub=G,
            b_ub=np.r_[bounds, -bias, bias],
            A_eq=B,
            b_eq=load,
            bounds=(None, None),
            method="highs",
        )
        if not result.success:
            return np.inf, None
        return result.x[-1], jac @ result.x[:-1]

    return solve


def simultaneous(layout, c, ref, sensors, group, sep, directions, shift, source):
    """Slide two feasible wraps apart while keeping real pads on the surface."""
    d = layout.d
    pose = c["target"][0]
    center = pose[group[0].k]
    w0 = np.array([move(g.wrist, pose[g.k]) for g in group])
    q0 = np.vstack([g.q for g in group])
    w = w0.copy()
    q = q0.copy()
    layout.set(pose, w, q)
    anchor = np.array([[d.geom_xpos[v].copy() for v in row] for row in layout.pad])
    # Reduce tangential demand under the largest roll of the object.
    for h, direction in enumerate(directions):
        anchor[h] += rotation(center[3:]).apply(direction) * shift
    # Each hand is free to slide axially. A separate initialization lets the
    # fingers find either order when starting with crossing phalanges.
    w[:, :3] += np.array([1, -1])[:, None] * rotation(center[3:]).apply([0, 0, sep])
    pairs = {
        (p.geom, int(layout.pad[g.h, p.digit])): (g.h, p.digit)
        for g in group
        for p in g.patches
    }
    weights = np.tile(np.r_[[1 / 0.023] * 3, [1 / 0.20] * 3, [1 / 0.19] * 21], 2)
    best = None
    rot0 = rotation(w0[:, 3:])
    targets = np.vstack([move(w, center) for w in source])
    angular = rotation(targets[:, 3:])
    # Reserve part of the wrist budget for motion around the material frame.
    offsets = np.array(
        [
            np.linalg.norm(g.wrist[:3] - source[h][:3]) - g.info["motion"][0] * 0.001
            for h, g in enumerate(group)
        ]
    )
    limit = np.clip(0.073 + offsets, 0.03, 0.082)
    for it in range(47):
        layout.set(pose, w, q)
        r = rotation(w[:, 3:])
        error = np.c_[
            w0[:, :3] - w[:, :3], (r.inv() * rot0).as_rotvec(), q0 - q
        ].ravel()
        residual = [error * weights]
        J = [np.diag(weights)]
        maxerr = collision = 0
        for h, delta in enumerate(targets[:, :3] - w[:, :3]):
            for error0, cap, dim, start in [
                (delta, limit[h], 0.0025, 0),
                ((r[h].inv() * angular[h]).as_rotvec(), 0.79, 0.034, 3),
            ]:
                excess = np.linalg.norm(error0) - cap
                if excess > 0:
                    v = np.zeros(54)
                    v[27 * h + start : 27 * h + start + 3] = error0 / np.linalg.norm(
                        error0
                    )
                    J.append(v[None] / dim)
                    residual.append(np.array([excess]) / dim)

        fade = max(0, 1 - it / 20) ** 2
        # Leave a few mm to accommodate passive compliance.
        for (obj, g), (h, finger) in pairs.items():
            gap, n, _, pos = closest(layout, obj, g)
            v = np.zeros(54)
            s = slice(27 * h, 27 * h + 27)
            v[s] = n @ layout.derivative(g, pos)
            eps = 0.000014 + 0.00050 * fade
            maxerr = max(maxerr, abs(0.000085 - gap))
            J.append(v[None] / eps)
            residual.append(np.array([0.000085 - gap]) / eps)
            guide = np.zeros((3, 54))
            guide[:, s] = layout.derivative(g, d.geom_xpos[g])
            J.append(guide / 0.010)
            residual.append((anchor[h, finger] - d.geom_xpos[g]) / 0.010)
        for contact in d.contact:
            i, j = contact.geom
            other, h = layout.hand[i], layout.hand[j]
            if max(other, h) < 0 or (i, j) in pairs or (j, i) in pairs:
                continue
            gap = (
                0.0025
                if other >= 0 and h >= 0 and other != h
                else (0.0011 if other == h else 0.0015)
            )
            if contact.dist >= gap:
                continue
            v = np.zeros((2, 27))
            for a, sg in [(i, -1), (j, 1)]:
                if layout.hand[a] >= 0:
                    v[layout.hand[a]] += sg * (
                        contact.frame[:3] @ layout.derivative(a, contact.pos)
                    )
            eps = 0.00013 + 0.00037 * fade
            J.append(v.reshape(1, -1) / eps)
            residual.append(np.array([gap - contact.dist]) / eps)
            collision = max(collision, gap * 0.7 - contact.dist)
        norm = np.linalg.norm(error * weights)
        cost = 0.04 * norm + maxerr / 0.00004 + collision / 0.00035
        if best is None or best[0] > cost:
            best = (cost, w.copy(), q.copy(), maxerr, collision)
        if it >= 23 and maxerr < 0.000008 and collision <= 0:
            break
        A = np.vstack(J)
        b = np.concatenate(residual)
        H = A.T @ A + np.diag((weights * 1.3) ** 2)
        rhs = A.T @ b
        dx = gr.bounded_solve(H, rhs, q, layout, slice(None), clearance=0.041).reshape(
            2, 27
        )
        dx *= 0.77 / max(
            1,
            np.linalg.norm(dx[:, :3], axis=1).max() / 0.012,
            np.max(abs(dx[:, 3:])) / 0.16,
        )
        w[:, :3] += dx[:, :3]
        w[:, 3:] = quat(r * Rotation.from_rotvec(dx[:, 3:6]))
        q += dx[:, 6:]
    cost, w, q, err, collision = best
    if err > 0.00009 or collision > 0.0003:
        return None
    pair = []
    for h, g in enumerate(group):
        fit = gr.grasp(
            layout,
            c,
            ref,
            sensors,
            g.k,
            h,
            False,
            g.info["variant"],
            fit=(cost, w[h], q[h]),
        )
        fit.info.update(windows=g.info["windows"], solo=True)
        pair.append(fit)
    return pair


def payload(layout, c, k):
    m = layout.m
    body = layout.objects[k]
    return wrench(m, body, c["target"][:, k], float(c["dt"]), m.body_subtreemass[body])


def candidates(layout, c, ref, sensors):
    """Look for a compatible pair when both hands carry a tall part alone."""
    if "stage" in c or len(c["timeline"]) != 1:
        return []
    k, other = gr.association(c, ref, sensors)
    if k < 0 or k != other or c["extent"][k, 2] <= max(c["extent"][k, :2]):
        return []
    windows, solo = roles.contact_windows(c, sensors, k)
    if len(solo) != 2:
        return []
    load = payload(layout, c, k)
    times, guide, targets, pools = [], [], [], []
    for h in (0, 1):
        t = np.flatnonzero(roles.distance(np.arange(len(load)), windows[h]) == 0)
        tilt = rotation(c["target"][t, k, 3:]).inv().apply(UP)[:, 2]
        samples = t[[tilt.argmax(), tilt.argmin()]]
        times.append(samples)
        guide.append(normalized(-load[samples[1], :3] * [1, 1, 0]))
        targets.append(gr.reference(c, ref, sensors, h, k)[0])
        strongest = []
        for z, angle, slide, turn in product(
            (-0.025, 0.0, 0.025),
            (0.85, 1.10, 1.35, 1.50),
            (0.0, 0.01, 0.02),
            (0.10, 0.20),
        ):
            variant = dict(
                vertical=True,
                digits=tuple(range(5)),
                height=z,
                angle=angle * (2 * h - 1),
                slide=slide * (1 - 2 * h),
                turn=turn,
                wristWeight=1.5,
            )
            g = gr.grasp(
                layout,
                dict(c, gripWindows=windows[h]),
                ref,
                sensors,
                int(k),
                h,
                False,
                variant,
            )
            if (
                len(g.patches) < 5
                or max(abs(np.asarray(g.info["gapsMm"]) - 0.085)) > 0.2
                or g.info["peakOverlapMm"] > 0.4
                or g.info["cost"] > 65
            ):
                continue
            g.info.update(windows=windows[h], solo=True)
            solve = effort(layout, g, 1.08)
            score = max(solve(load[t])[0] for t in samples) + 0.006 * g.info["cost"]
            if np.isfinite(score):
                strongest.append((score, g))
        pools.append([g for _, g in sorted(strongest, key=lambda x: x[0])[:6]])
    ranked = []
    for left, right, sep, shift in product(
        *pools, (-0.027, -0.043, 0.027, 0.043), (0.010, 0.019)
    ):
        pair = simultaneous(
            layout,
            c,
            ref,
            sensors,
            (left, right),
            sep,
            guide,
            shift,
            targets,
        )
        if pair is None:
            continue
        ratios = []
        for h, g in enumerate(pair):
            solve = effort(layout, g, 1.03)
            ratios.extend(solve(load[t])[0] for t in times[h])
        if max(ratios) > 2:
            continue
        motion = np.array([g.info["motion"] for g in pair])
        penalty = np.maximum(0, motion / np.array([81, 140, 52, 88]) - 1).sum()
        score = (
            max(ratios) + 0.15 * sum(ratios) + 2 * penalty + 0.001 * motion[:, 0].mean()
        )
        ranked.append((score, pair))
    return sorted(ranked, key=lambda x: x[0])


def events(c, group):
    t = np.arange(c["n"])
    masks = np.array([roles.distance(t, g.info["windows"]) == 0 for g in group]).T
    alpha = masks.astype(float)
    for a, b in roles.spans(masks.all(1)):
        f = ramp((t[a : b + 1] - a) / max(1, b - a))
        before = alpha[a - 1] if a else np.full(2, 0.5)
        after = alpha[b + 1] if b + 1 < len(t) else np.full(2, 0.5)
        alpha[a : b + 1] = before + np.outer(f, after - before)
    a, b = c["timeline"][group[0].k]
    for h in range(2):
        alpha[:a, h] = alpha[a, h]
        alpha[b + 1 :, h] = alpha[b, h]
    return alpha


def gravitymap(layout, c, g):
    # Jacobian transpose of gravity resolved in the object coordinate frame.
    m = layout.m
    d = layout.d
    pose = c["target"][0, g.k]
    h = g.h
    d.qpos[layout.base[h]] = move(g.wrist, pose)
    d.qpos[layout.q[h]] = g.q
    mj.mj_fwdPosition(m, d)
    idx = actuators(h)
    j = m.actuator_trnid[idx, 0]
    ib = m.jnt_bodyid[j]
    deriv = np.cross(d.xaxis[j], d.subtree_com[ib] - d.xanchor[j])
    return (rotation(pose[3:]).inv().apply(deriv) * m.body_subtreemass[ib, None]).T


def torques(layout, c, group):
    """Blend full-load support only over the observed period of shared contact."""
    k = group[0].k
    mass = layout.m.body_subtreemass[layout.objects[k]]
    load = payload(layout, c, k)
    alpha = events(c, group)
    bias = np.empty((len(load), 2, 23))
    for g in group:
        h = g.h
        gravity = load[:, :3] @ gravitymap(layout, c, g) / mass
        idx = np.flatnonzero(alpha[:, h] > 0.001)
        if not idx.size:
            return None
        solve = effort(layout, g, friction=0.89, minimum=0.10)
        anchors = np.unique(np.r_[idx[::6], idx[-1]])
        values = []
        for t in anchors:
            _, tau = solve(load[t], gravity[t])
            if tau is None:
                return None
            values.append(tau)
        support = np.column_stack(
            [np.interp(np.arange(len(load)), anchors, r) for r in np.array(values).T]
        )
        bias[:, h] = gravity + alpha[:, h, None] * support
    return bias


def approach(layout, grips, pose, observed, w, q, engage, active):
    """Clear the other hand axially before withdrawing along the wrist side."""
    t = np.arange(len(w))
    axial_gap, radial_gap = 0.060, 0.120
    for g in grips:
        h = g.h
        R = rotation(pose[:, 3:])
        ctr = pose[:, :3] + R.apply(g.wrist[:3])
        z = float(np.mean([p.point[2] for p in g.patches]))
        other = grips[1 - h]
        zo = float(np.mean([p.point[2] for p in other.patches]))
        handed = np.sign(z - zo)
        dist = roles.distance(t, g.info["windows"])
        passon = roles.distance(t, other.info["windows"]) == 0
        active_transfer = (dist > 0) & (dist <= 21) & passon
        outward = normalized(g.wrist[:3] * [1, 1, 0])
        shift = axial_gap * handed * ramp((dist - 2) / 6)
        radial = radial_gap * ramp((dist - 6) / 10)
        point = ctr + R.apply(np.outer(radial, outward) + np.outer(shift, [0, 0, 1]))
        f = active_transfer * (1 - ramp((dist - 15) / 6))
        w[:, h, :3] += f[:, None] * (point - w[:, h, :3])
        # Once the fingers clear the other hand, a free wrist need not
        # follow the load. Keep the axial + radial clearance allowance,
        # fading any larger detour back toward the measured reach.
        delta = observed[:, h, :3] - w[:, h, :3]
        length = np.maximum(np.linalg.norm(delta, axis=1), 1e-5)
        free = passon * ramp((dist - 8) / 8)
        excess = np.maximum(0, 1 - (axial_gap + radial_gap) / length)
        w[:, h, :3] += (free * excess)[:, None] * delta
        opening = g.q + np.outer(1.35 * ramp((dist - 0.5) / 4), g.opening)
        q[:, h] += f[:, None] * (opening - q[:, h])
        q[:, h] = q[:, h].clip(layout.lo[h] + 0.035, layout.hi[h] - 0.035)
        engage[:, h] += f * (1 - ramp((dist - 0.5) / 4) - engage[:, h])
        active[active_transfer & (dist >= 2), h] = -1


def anticipate(m, layout, c, group, cmd):
    """Use only drift already accumulated before the receiving hand closes.

    This is a planning rollout. Never write a pose, velocity or force to
    the object. The final IK solution still needs its own fresh replay.
    """
    samples = {}
    for g in group:
        for a, b in g.info["windows"]:
            for u, v in group[1 - g.h].info["windows"]:
                if u < a <= v < b and a >= 10:
                    samples[(a - 10) * STRIDE] = (g, a, v)
    d = mj.MjData(m)
    d.qpos[m.jnt_qposadr[m.actuator_trnid[:, 0]]] = cmd["initial"]
    notes = []
    for i in range(max(samples, default=-1) + 1):
        if i in samples:
            g, a, b = samples[i]
            h, t = g.h, i // STRIDE
            target = c["target"][t, g.k]
            actual = d.qpos[layout.obj[g.k]]
            inv = rotation(target[3:]).inv()
            shift = inv.apply(actual[:3] - target[:3])
            turn = (inv * rotation(actual[3:])).magnitude()
            small = np.linalg.norm(shift) < 0.025 and turn < 0.20
            notes.append(
                dict(
                    hand=h,
                    observed=t,
                    arrival=a,
                    shiftMm=shift * 1000,
                    adjusted=bool(small),
                )
            )
            if small:
                frames = np.arange(t, min(len(c["target"]), b + 22))
                R = rotation(c["target"][frames, g.k, 3:])
                weight = ramp((frames - t) / 8) * ramp((b + 20 - frames) / 15)
                wr = cmd["wrist"][::STRIDE].copy()
                wr[frames, h, :3] += R.apply(np.outer(weight, shift))
                updated = smooth_ticks(wr)
                cmd["wrist"][i:, h] = updated[i:, h]
                cmd["velocity"][i:, h] = velocities(updated, m.opt.timestep)[i:, h]
        d.qpos[layout.base] = cmd["wrist"][i]
        d.qvel[layout.dof[:, :6]] = cmd["velocity"][i]
        d.ctrl[:] = cmd["ctrl"][i]
        mj.mj_step(m, d)
    return cmd["wrist"][::STRIDE], notes
