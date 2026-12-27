"""Load distribution on observed surface patches. No asset names enter this fit."""

import mujoco as mj
import numpy as np

from .grip import PAD_OPENING_M, closest
from .kinematics import clear, rotation, smooth
from .lever import contact_motion, schedule

# The frozen native actuator order has five thumb and four joints per digit.
DIGITS = (slice(0, 5), slice(5, 9), slice(9, 13), slice(13, 17), slice(17, 21))


def clear_withdrawal(layout, c, sensors, cmd, result):
    """Avoid an unrequested second hit on a placed object.

    Use the pre-impact pose only in the private clearance calculation. Keep the
    wrist, carry and all other digits intact for the next dynamic forecast.
    """
    end = int(c["timeline"][:, 1].max())
    stride = int(cmd["stride"])
    for k, (a, _) in enumerate(c["timeline"]):
        if a < 0 or not c["rest"][k, 1]:
            continue
        for h in range(2):
            contact = result["object_region_n"][:, k, h]
            loaded = np.flatnonzero(contact.sum(1) > 0.05)
            for last, hit in zip(loaded[:-1], loaded[1:], strict=True):
                start = max(end, last) + 1
                if hit - start < 2 or last < a:
                    continue
                digit = int(contact[hit].argmax())
                if (
                    digit >= len(DIGITS)
                    or not sensors["mask"][start:, h].all()
                    or sensors["on"][start:, h].any()
                    or result["support"][hit - 1] <= 0.01
                ):
                    continue
                # Start in free space and project the actual hinge path, since
                # servo lag makes command-space clearance unreliable.
                first = (start + hit) // 2
                tail = slice(first * stride, None)
                wrist = cmd["wrist"][tail]
                t = np.arange(len(wrist)) / stride
                q = result["qpos"][first:, layout.q]
                i = t.astype(int)
                fingers = (
                    q[i]
                    + (q[np.minimum(i + 1, len(q) - 1)] - q[i]) * (t - i)[:, None, None]
                )
                _, projected, _ = clear(
                    layout,
                    np.repeat(result["object_pose"][hit : hit + 1], len(t), axis=0),
                    wrist,
                    fingers,
                    np.full((len(t), 2), -1),
                    passes=(0.5 * stride, 0.0),
                    mobile=False,
                )
                joints = DIGITS[digit]
                delta = (projected - fingers)[:, h, joints]
                if not np.any(delta):
                    continue
                ctrl = cmd["ctrl"].copy()
                u = ctrl.reshape(-1, 2, 21)[tail, h, joints]
                # Allow for tracking lag, bounded by the IK hinge step.
                u += np.clip(1.5 * smooth(delta, 0.16 * stride), -0.12, 0.12)
                np.clip(
                    u, layout.lo[h, joints] + 0.01, layout.hi[h, joints] - 0.01, out=u
                )
                return dict(cmd, ctrl=ctrl), dict(
                    object=int(k), hand=h, digit=digit, first=int(first), hit=int(hit)
                )


def squeeze_ratio(pressure):
    return 0.85 + 0.35 * smooth(pressure, 2.5)


def maintain_load(c, grips, sensors, result, loss):
    """Keep a previously stable squeeze if the glove fades before support.

    A low pressure reading can mean loosening a grip. It provides no support
    for a load that remains airborne. Respect the next handoff or placement.
    """
    start = loss - round(0.5 / float(c["dt"]))
    if start < 0 or loss >= len(sensors["on"]):
        return
    scale = np.ones_like(sensors["target"], dtype=float)
    for grip in grips:
        k, h = grip.k, grip.h
        a, b = c["timeline"][k]
        if not c["rest"][k, 1]:
            b = len(scale) - 1
        for u, v in grip.info.get("windows", [(a, b)]):
            if not u <= start < loss <= v:
                continue
            prior = slice(start, loss)
            if (
                not sensors["mask"][start : loss + 1, h].all()
                or result["support"][prior].max() > 0.01
                or result["object_region_n"][start, k, h].sum() < 0.05
            ):
                continue
            pressure = sensors["target"][:, h]
            if pressure[prior].max() - pressure[loss] < 0.2:
                continue
            ratio = squeeze_ratio(pressure)
            hold = slice(start, v + 1)
            scale[hold, h] = np.maximum(1, ratio[prior].max() / ratio[hold])
    if (scale > 1).any():
        return dict(sensors, squeeze=scale)


def hold_until_supported(layout, c, grips, on, events, stride, positions):
    """Keep pad pressure up to placement when a measured hand unloaded early.

    Measure the gap left by the last forecast. Use the same opening Jacobian
    as release, without extending transport or delaying wrist withdrawal.
    """
    t = np.arange(len(on) * stride) / stride
    delta = np.zeros((len(t), 42))
    for grip in grips:
        k, h = grip.k, grip.h
        a, b = c["timeline"][k]
        if not c["rest"][k, 1] or a < 0 or not grip.patches:
            continue
        for e in events:
            stop = e["sim"]
            if (
                e["handIndex"] != h
                or e["transition"] != "fall"
                or stop is None
                or not max(a, b - 6) <= stop <= b
                or e["frame"] <= b
                or not on[stop : b + 1, h].all()
            ):
                continue
            gaps = []
            for f in range(stop, b + 1):
                layout.d.qpos[:] = positions[f]
                mj.mj_fwdPosition(layout.m, layout.d)
                gaps.append(
                    np.mean(
                        [
                            closest(layout, p.geom, layout.pad[h, p.digit])[0]
                            for p in grip.patches
                        ]
                    )
                )
            # Only bridge a small separation. Never chase a lost object.
            if max(gaps) > PAD_OPENING_M / 4:
                continue
            correction = np.interp(
                t,
                [stop - 1, *range(stop, b + 1), b + 3],
                [0, *gaps, 0],
            )
            delta[:, 21 * h : 21 * (h + 1)] -= np.outer(
                np.maximum(correction, 0) / PAD_OPENING_M, grip.opening
            )
            break
    return delta


def modulate(sensors, measured, dt, *, conservative=False):
    """Correct relative squeeze using the last forecast, not an assumed N scale.

    Only adjust existing grips. An absent glove sample cannot request more or
    less force. If changing both ways destabilizes a grip, allow increases only.
    """
    known = sensors["mask"] & (measured > 0)
    delta = np.where(known, sensors["target"] - measured, 0.0)
    filtered = smooth(delta, 0.09 / dt)
    prior = sensors.get("squeeze", np.ones_like(filtered))
    for h in range(2):
        valid = known[:, h]
        if valid.any():
            # The signal has been normalized by a separate scale per hand.
            # Adjust the time profile around a loaded baseline for that hand.
            filtered[:, h] -= np.quantile(
                filtered[valid, h], 0.15 if conservative else 0.4
            )
    correction = np.clip(1.5 * filtered, 0.0 if conservative else -0.32, 0.6)
    return np.where(known, np.clip(prior * np.exp(correction), 0.65, 2.7), 1.0)


def wrench(m, body, path, dt, mass):
    R = rotation(path[:, 3:])
    center = path[:, :3] + R.apply(m.body_ipos[body])
    acc = np.gradient(np.gradient(center, axis=0), axis=0) / dt**2
    force = mass * R.inv().apply(smooth(acc, 1.0) - m.opt.gravity)
    axes = rotation(m.body_iquat[body]).as_matrix()
    inertia = (axes * m.body_inertia[body]) @ axes.T
    omega = (R[:-1].inv() * R[1:]).as_rotvec() / dt
    speed = np.vstack([omega[0], 0.5 * (omega[1:] + omega[:-1]), omega[-1]])
    torque = (np.gradient(speed, axis=0) / dt) @ inertia + np.cross(
        speed, speed @ inertia
    )
    return np.column_stack((force, torque))


def distribute(points, normals, load, squeeze, *, friction=0.78):
    """Alternate projection onto force balance and conservative friction cones."""
    v = np.asarray(points)
    n = -np.asarray(normals)
    scale = max(0.01, np.linalg.norm(v, axis=1).mean())
    A = np.hstack([np.vstack([np.eye(3), np.cross(p, np.eye(3)).T / scale]) for p in v])
    pinv = np.linalg.pinv(A, rcond=0.006)
    weight = np.array(load, copy=True, dtype=float)
    weight[:, 3:] /= scale
    internal = np.eye(len(v) * 3) - pinv @ A
    push = internal @ n.ravel()
    push /= max(0.3, np.linalg.norm(push.reshape(-1, 3), axis=1).max())
    external = weight @ pinv.T
    forces = external + squeeze[:, None] * push
    for _ in range(24):
        F = forces.reshape(-1, len(v), 3)
        normal = (F * n).sum(-1)
        tangent = F - normal[..., None] * n
        length = np.linalg.norm(tangent, axis=2)
        defect = np.maximum(np.maximum(0.12 - normal, 0), length - friction * normal)
        if defect.max() < 0.001:
            break
        projection = np.maximum(
            0.12,
            normal
            + np.maximum(0, length - friction * normal) * friction / (1 + friction**2),
        )
        factor = np.minimum(1.0, friction * projection / np.maximum(1.0e-12, length))
        projected = projection[..., None] * n + tangent * factor[..., None]
        forces = external + projected.reshape(forces.shape) @ internal.T
    residual = np.linalg.norm(forces @ A.T - weight, axis=1)
    return forces.reshape(len(load), len(v), 3), float(defect.max() + residual.max())


def forces(layout, c, group, sensors=None, gain=1.0):
    m = layout.m
    k = group[0].k
    body = layout.objects[k]
    mass = m.body_subtreemass[body] + sum(
        m.body_subtreemass[layout.objects[j]]
        for j, span in enumerate(c["timeline"])
        if span[0] < 0
    )
    if "payloads" in c:
        mass = m.body_subtreemass[layout.objects[c["payloads"][k]]].sum()
    points = [p for g in group for p in g.patches]
    static = sensors is None
    if not points:
        return {}, 1.0e4
    if all("travel" in g.info for g in group):
        if static:
            return {}, 0.0
        out = {}
        for g in group:
            pressure = 0.85 + 0.35 * smooth(sensors["target"][:, g.h], 2.5)
            preload = g.info["travel"] * g.info["spring"] * pressure * gain
            out[g.h] = g.info["gravity"] - np.outer(preload, g.axis @ g.jac[0])
        return out, 0.0
    if static:
        load = np.r_[-mass * m.opt.gravity, np.zeros(3)][None]
        ratio = np.ones(1)
    else:
        load = wrench(m, body, c["target"][:, k], float(c["dt"]), mass)
        pressure = np.mean([sensors["target"][:, g.h] for g in group], axis=0)
        ratio = squeeze_ratio(pressure)
        if "squeeze" in sensors:
            ratio *= np.mean([sensors["squeeze"][:, g.h] for g in group], axis=0)
    squeeze = (0.8 + mass * 9.81 * 1.1 / len(group)) * ratio * gain
    if any("rails" in g.info["variant"] for g in group):
        # On a bearing surface normal force already opposes gravity.
        squeeze = (1.0 + 0.12 * mass * 9.81 / len(group)) * ratio * gain
    v = [p.point - m.body_ipos[body] for p in points]
    if len(group) == 1 and "rim" in group[0].info["variant"]:
        # A one-sided pinch balances the off-centre weight with a pair
        # of tangential forces separated by the thickness of the rim.
        reach = np.linalg.norm(np.mean(v, axis=0)[:2])
        lever = max(0.005, np.ptp(np.array(v)[:, 2]))
        squeeze += mass * 9.81 * (reach / lever) * 1.4 * ratio * gain
    normals = [p.normal for p in points]
    if len(group) == 1 and "leverJoint" in group[0].info["variant"]:
        # The lever is free to rotate. It cannot serve as another fixed
        # grip point. Balance its reaction with the remaining fingertips.
        grip = group[0]
        contact = contact_motion(m, grip)
        if contact is None or len(v) < 4:
            return {}, 1e4
        idx, joint, _, moment = contact
        fraction = np.array([0.55]) if static else schedule(c, grip.h, sensors)
        reaction = -np.outer(
            fraction * m.jnt_range[joint, 1] * m.jnt_stiffness[joint] / moment,
            normals[idx],
        )
        rest = load - np.column_stack((reaction, np.cross(v[idx], reaction)))
        keep = np.arange(len(v)) != idx
        F = np.empty((len(load), len(v), 3))
        F[:, idx] = reaction
        F[:, keep], defect = distribute(
            np.array(v)[keep], np.array(normals)[keep], rest, squeeze
        )
    else:
        F, defect = distribute(v, normals, load, squeeze)
    score = 10 * defect
    out = {}
    first = 0
    for g in group:
        count = len(g.patches)
        if not count:
            score += 500.0
            continue
        tau = (
            np.einsum("nfc,fcj->nj", F[:, first : first + count], g.jac)
            + g.info["gravity"]
        )
        bound = m.actuator_forcerange[21 * g.h : 21 * (g.h + 1), 1]
        if not static and c.get("balanceWrists"):
            wrist = (
                np.einsum("nfc,fcj->nj", F[:, first : first + count], g.wrist_jac)
                + g.wrist_bias
            )
            tau = np.column_stack((tau, wrist))
            bound = np.r_[bound, m.actuator_forcerange[42 + 2 * g.h : 44 + 2 * g.h, 1]]
        score += 25 * max(0, (np.abs(tau) / bound).max() - 0.7)
        score += 0.075 * np.linalg.norm(F[:, first : first + count], axis=-1).max()
        out[g.h] = tau
        first += count
    return out, float(score)
