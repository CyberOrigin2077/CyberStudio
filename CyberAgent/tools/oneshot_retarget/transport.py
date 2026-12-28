"""Fit a material grasp from raw sensors and distribute load on its fingertips.

Only the articulated hand actuators and bounded wrist requests are commanded.
The physical model never receives the estimated object trajectory as a control.
"""

from itertools import product

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from . import cyberhand as native
from . import exchange, roles, sequence
from .feedback import follow
from .grip import (
    MOTION_SCALE,
    association,
    button,
    grasp,
    pose_axis,
    press,
    reference,
)
from .interaction import ramp
from .kinematics import (
    STRIDE,
    clear,
    command,
    dense_arm,
    observations,
    quat,
    rotation,
    smooth_ticks,
)
from .lever import contact_motion, drive, spring
from .rails import rails


def candidates(layout, c, ref, sensors):
    """Rank hand pairs using shape, measured motion and quasi-static force balance."""
    if "stage" not in c and (stages := sequence.segments(c)):
        return sequence.combine(
            [candidates(layout, stage, ref, sensors) for stage in stages]
        )
    owners = association(c, ref, sensors)
    feature = button(layout)
    by_hand = []
    for h, k in enumerate(owners):
        if k < 0:
            by_hand.append([None])
            continue
        k = int(k)
        if feature is not None and layout.object[feature[1]] == k:
            by_hand.append(press(layout, c, ref, sensors, k, h, feature))
            continue
        windows, solo = roles.contact_windows(c, sensors, k)
        cooperative = bool(owners[1 - h] == k)
        paired = cooperative and h not in solo
        dx = min(0.025, c["extent"][k, :2].max() * 0.19)
        dz = min(0.012, c["extent"][k, 2] * 0.24)
        variants = [
            {},
            dict(height=dz),
            dict(height=-dz),
            dict(slide=dx),
            dict(slide=-dx),
            dict(spread=0.009),
            dict(slide=-dx, height=dz),
            dict(slide=dx, height=dz),
            dict(slide=1.8 * dx),
            dict(slide=-1.8 * dx),
        ]
        if not paired:
            variants.extend(
                dict(angle=a) for a in [0.35, -0.35, 0.7, -0.7, 1.57, -1.57]
            )
            if max(c["extent"][k, :2]) > 2.8 * min(c["extent"][k, :2]):
                variants.extend(
                    dict(slide=slide, angle=turn, spread=spread)
                    for slide in (-1.4 * dx, 0.0, 1.4 * dx)
                    for turn in (0.0, np.pi)
                    for spread in (0.010, 0.016)
                )
                if c["extent"][k, 2] < 0.5 * min(c["extent"][k, :2]):
                    variants.extend(
                        dict(slide=slide, angle=turn, turn=scale)
                        for slide in (-1.8 * dx, -dx, 0.0, dx, 1.8 * dx)
                        for turn in (0.0, np.pi)
                        for scale in (0.15, 0.31, 0.46)
                    )
            if min(c["extent"][k, :2]) > 0.1:
                variants.extend(
                    dict(angle=a, height=dz, lever=1.25 * dz)
                    for a in (0.0, 1.57, -1.57)
                )
        else:
            variants.extend(dict(digits=[2, 3, 4], height=z) for z in (0.0, dz))
        variants.extend(
            dict(turn=0.16, height=z, slide=d)
            for z in (0.0, dz)
            for d in (0.0, dx, -dx)
        )
        if cooperative and h in solo:
            # Leave a free part of a tall body for the receiving hand.
            vertical = min(0.075, 0.23 * c["extent"][k, 2])
            variants.extend(
                dict(height=z, angle=a, turn=turn)
                for z in (-vertical, 0.0, vertical)
                for a in (-1.05, -0.7, -0.35, 0.0, 0.35, 0.7, 1.05)
                for turn in (0.24, 0.11)
            )
        if not paired and c["extent"][k, 2] < 0.5 * min(c["extent"][k, :2]):
            w0, _, tip = reference(c, ref, sensors, h, k)
            oppose = tip[0] - tip[1:3].mean(0)
            a = c["timeline"][k, 0]
            reach = ref["tips"][a : a + 6, h][ref["valid"][a : a + 6, h]]
            if len(reach) >= 3:
                measured = np.median(reach[:, 0] - reach[:, 1:3].mean(1), axis=0)
                oppose = rotation(c["target"][a, k, 3:]).inv().apply(measured)
            axis = pose_axis(c, k, tip, w0, False)
            along = np.eye(3)[np.argmax(c["extent"][k, :2])]
            turn = np.arctan2(oppose @ np.cross(along, axis), oppose @ axis)
            if abs(turn) > np.pi / 4:
                # Thin implements can protrude beyond the edge of their
                # support. Evaluate the thickest reachable section too.
                m = layout.m
                ids = np.flatnonzero((layout.object == k) & (m.geom_contype == 1))
                volume = np.prod(m.geom_aabb[ids, 3:], axis=1)
                core = m.geom_pos[ids[volume.argmax()]]
                variants.extend(
                    dict(roll=roll, section=core, slide=d, spread=spacing, turn=angle)
                    for roll in (turn, np.sign(turn) * np.pi / 2, 0.0)
                    for spacing in (0.010, 0.016)
                    for d in (-0.006, 0.0, 0.006)
                    for angle in (0.19, 0.36)
                )
        if not paired and c["extent"][k, 2] > 1.4 * min(c["extent"][k, :2]):
            tip = reference(c, ref, sensors, h, k)[2]
            if np.ptp(tip[1:, 2]) > 0.038:
                # A long contact line can resist a tilting moment. Explore
                # both sides of the load centre for the second hand.
                step = min(0.04, 0.12 * c["extent"][k, 2])
                preferred = np.sign(np.median(tip[:, 2]) - c["center"][k, 2])
                variants.extend(
                    dict(vertical=True, digits=pads, height=z, angle=a, turn=0.24)
                    for z in (0.0, preferred * step, -preferred * step)
                    for a in (-0.7, -0.35, 0.0, 0.35, 0.7)
                    for pads in ((0, 1, 2, 3), (0, 1, 2, 3, 4), (0, 2, 3, 4))
                )
        if (
            "handle" in c
            and np.any(c["handle"][k])
            and (joint := spring(layout, k)) is not None
        ):
            variants = [
                dict(
                    vertical=True,
                    digits=pads,
                    height=z,
                    angle=a,
                    turn=0.32,
                    leverJoint=joint,
                    depth=depth,
                    side=side,
                )
                for a in (-0.7, -0.35, 0.0, 0.35, 0.7)
                for pads in ((0, 2, 3, 4), (0, 2, 3))
                for z in (-dz, 0.0)
                for depth, side in ((0.75, 0.0), (0.52, -0.004), (0.82, 0.003))
            ]
        if paired and "pull" in c["verbs"]:
            pair = rails(layout.m, layout.objects[k])
            if pair is not None:
                variants = [
                    dict(rails=pair, slant=angle, slide=position, digits=digits)
                    for angle in (-0.35, 0.0, 0.35)
                    for position in (0.0, -0.025, 0.025)
                    for digits in [[1, 2, 3, 4], [1, 2, 3], [2, 3, 4]]
                ]
        if "rim" in c:
            variants = [
                dict(
                    rim=True,
                    fingers=digits,
                    inset=inset,
                    pitch=pitch,
                    slide=x,
                    turn=0.35,
                )
                for x in (0.0, -dx, dx)
                for digits in ((1, 2), (2, 3), (1, 2, 3))
                for pitch in (0.024, 0.037)
                for inset in (0.004, 0.012)
            ]
        if "stage" in c:
            height = 0.5 * c["extent"][k, 2]
            variants.extend(
                dict(height=height - offset, slide=v, turn=turn)
                for offset in (0.018, 0.038)
                for v in (-dx, 0.0, dx)
                for turn in (0.16, 0.45)
            )
        fit = dict(c, gripWindows=windows[h])
        fitted = [
            grasp(layout, fit, ref, sensors, k, h, paired, params)
            for params in variants
        ]
        # When the leading fit relies on a large wrist correction, also
        # distribute it over the fingers. All poses use the same final cost.
        seed = min(fitted, key=lambda g: g.info["cost"])
        if np.any(seed.info["motion"] > MOTION_SCALE):
            for weight in (2.0, 3.0):
                variant = dict(seed.info["variant"], wristWeight=weight)
                fitted.append(grasp(layout, fit, ref, sensors, k, h, paired, variant))
        for g in fitted:
            g.info.update(windows=windows[h], solo=bool(cooperative and h in solo))
            if len(solo) == 2:
                g.info["exchangeCost"] = roles.exchange_cost(c, ref, g)
                g.info["cost"] += g.info["exchangeCost"]
        by_hand.append(
            sorted(fitted, key=lambda g: g.info["cost"])[
                : 24 if cooperative and solo else 12
            ]
        )
    ranking = []
    for left, right in product(*by_hand):
        grips = [g for g in [left, right] if g is not None]
        penalty = sum(g.info["cost"] for g in grips)
        for k in set(g.k for g in grips):
            group = [g for g in grips if g.k == k]
            _, cost = roles.share(layout, c, group, None, 1.0)
            penalty += cost
            if any(g.info.get("solo") for g in group):
                penalty += roles.clearance_cost(layout, c, group)
        ranking.append((penalty, grips))
    return sorted(ranking, key=lambda pair: pair[0])


def landing(c, result):
    """Return the largest error after placement and a corrective grip path.

    Estimate the rigid offset while the gripped material is still airborne.
    A table contact can tilt the load, so it cannot identify wrist slip.
    Apply the inverse offset only to the hand request on the next approach.
    """
    error = 0.0
    corrections = {}
    span = round(0.5 / float(c["dt"]))
    samples = max(2, round(0.2 / float(c["dt"])))
    for k, (a, b) in enumerate(c["timeline"]):
        if a < 0 or not c["rest"][k, 1] or b + 1 >= len(c["target"]):
            continue
        goal = c["target"][:, k]
        actual = result["object_pose"][:, k]
        drift = np.linalg.norm(actual[b:, :3] - goal[-1, :3], axis=1).max()
        error = max(error, float(drift))
        if drift <= 0.020 or "payloads" in c:
            continue
        free = np.flatnonzero(result["support"][a:b] < 0.01) + a
        air = free[-samples:]
        if len(air) < samples or b - air[-1] > span or np.any(np.diff(air) != 1):
            continue
        target = rotation(goal[:, 3:])
        observed = rotation(actual[air, 3:]).inv()
        shift = np.median(observed.apply(goal[air, :3] - actual[air, :3]), axis=0)
        turn = np.median((observed * target[air]).as_rotvec(), axis=0)
        blend = ramp((np.arange(len(goal)) - air[-1] + span) / span)[:, None]
        corrections[k] = blend * target.apply(shift), blend * turn
    return error, corrections


def pickup(layout, c, k, pose):
    """Predict passive settling during the reach, never resetting the object."""
    a = int(c["timeline"][k, 0])
    if a < 5 or not c["rest"][k, 0] or "stage" in c:
        return pose
    m = layout.m
    d = mj.MjData(m)
    d.qpos[layout.base[:, 0]] = [-20, 20]
    mj.mj_step(m, d, nstep=STRIDE * min(a - 3, 18))
    settled = d.qpos[layout.obj[k]]
    delta = settled[:3] - pose[0, :3]
    turn = (rotation(pose[0, 3:]).inv() * rotation(settled[3:])).as_rotvec()
    length = np.linalg.norm(delta) + 0.05 * np.linalg.norm(turn)
    weight = (1 - ramp((np.arange(len(pose)) - a) / 15))[:, None]
    p = pose.copy()
    if 0.0002 < length < 0.020:
        p[:, :3] += weight * delta
        p[:, 3:] = quat(rotation(pose[:, 3:]) * Rotation.from_rotvec(weight * turn))
    if c.get("softPickup"):
        # The object begins at rest. Spread the launch over several
        # observations, merging back into the measured path continuously.
        frames = np.arange(a, min(len(p), a + 8))
        f = (frames - a) / 8
        mix = (1 - (1 - f) ** 2)[:, None]
        p[frames, :3] = p[a, :3] + mix * (p[frames, :3] - p[a, :3])
        A = rotation(p[frames, 3:])
        p[frames, 3:] = quat(
            A[0] * Rotation.from_rotvec(mix * (A[0].inv() * A).as_rotvec())
        )
    return p


def request(c, ref, sensors, grips, layout, *, gain=1.0, lift=0.0):
    if "stage" not in c and (stages := sequence.segments(c)):
        return sequence.join(
            c,
            stages,
            [
                request(
                    stage,
                    ref,
                    sensors,
                    [g for g in grips if g.k == stage["stage"]],
                    layout,
                    gain=gain,
                    lift=lift,
                )
                for stage in stages
            ],
        )
    wrist, q, local = observations(ref)
    initial = wrist.copy()
    q = np.clip(q, layout.lo + 0.055, layout.hi - 0.055)
    t = np.arange(len(wrist))
    active = np.full((len(wrist), 2), -1)
    engage = np.zeros_like(active, float)
    bias = exchange.torques(layout, c, grips) if c.get("exchange") else None
    if bias is None:
        bias = np.zeros((*q.shape[:2], 23 if c.get("balanceWrists") else 21))
        for k in set(g.k for g in grips):
            tau, _ = roles.share(
                layout, c, [g for g in grips if g.k == k], sensors, gain
            )
            for h, x in tau.items():
                bias[:, h] = x
    for grip in grips:
        k, h = grip.k, grip.h
        a, b = c["timeline"][k]
        start, end = c["rest"][k]
        if not start:
            a = 0
        if not end:
            b = t[-1]
        pose = c["target"][:, k]
        if "stage" in c:
            pose = sequence.flight(
                pose,
                a,
                b,
                float(c["dt"]),
                sag=c.get("sag", {}).get(k),
                footprint=c["extent"][k],
            )
        else:
            pose = pickup(layout, c, k, pose)
            if k in c.get("landing", {}):
                shift, turn = c["landing"][k]
                pose = np.c_[
                    pose[:, :3] + shift,
                    quat(rotation(pose[:, 3:]) * Rotation.from_rotvec(turn)),
                ]
        R = rotation(pose[:, 3:])
        p = pose[:, :3] + R.apply(grip.wrist[:3])
        orient = R * rotation(grip.wrist[3:])
        # Seek, close before taking load, release on the resting surface.
        windows = grip.info.get("windows", [(a, b)])
        steady = c.get("steady", {}).get((k, h))
        if steady is not None and windows == [(a, b)]:
            # The hand need only stabilise the part once the table takes
            # its weight. Preserve both the transport and the resting pose.
            relax = ramp((t - b) / 6)[:, None]
            rest_torque = grip.info["gravity"]
            if c.get("balanceWrists"):
                rest_torque = np.r_[rest_torque, grip.wrist_bias]
            bias[:, h] += 0.7 * relax * (rest_torque - bias[:, h])
            b = steady
            windows = [(a, b)]
        transfer = windows != [(a, b)]
        if (k, h) in c.get("retime", {}):
            windows = c["retime"][k, h]
            if not transfer:
                a, b = windows[0]
        elif not transfer and grip.info["paired"] and "stage" not in c:
            a = roles.first_touch(c, sensors, k, h, a)
            windows = [(a, b)]
        if "sag" in c and not transfer:
            # On a loaded stack build a bilateral grip before lifting if a
            # hand is already taking weight. The load path stays frozen.
            early = max(0, a - round(0.1 / float(c["dt"])))
            preload = np.flatnonzero(sensors["on"][early:a].any(1))
            if preload.size:
                a = int(early + preload[0])
                windows = [(a, b)]
        distance = roles.distance(t, windows)
        closure = 1.0 - ramp((distance - 1.5) / 4)
        # Retain source displacement on short reaches. Start retiring the
        # contact frame only after the hand has cleared the resting object.
        approach = np.clip(np.linalg.norm(p - initial[:, h, :3], axis=1) / 0.2, 0, 1)
        near = 1.0 - ramp((distance - 6) / 12)
        reach = 1.0 - ramp((distance - 2) / 6)
        variant = grip.info.get("variant", {})
        rim = "rim" in variant
        under = abs(variant.get("roll", 0.0)) > np.pi / 4
        lever = "leverJoint" in variant
        side_approach = transfer or "rails" in variant or rim or under or lever
        if transfer or under or lever:
            near = 1 - ramp((distance - 15) / 12)
            if under:
                # Avoid extrapolating a long approach beyond a short tail.
                near = np.where(t > b, 1 - ramp((distance - 7) / 8), near)
        elif side_approach:
            near = 1.0 - ramp((distance - 8) / 10)
        else:
            near = np.where(
                t < a,
                near + approach**4 * (reach - near),
                1.0 - ramp((distance - 10) / 14),
            )
        release = 1.0 - closure
        paired = grip.info["paired"]
        hover = ramp((distance - 2) / 7)
        if "travel" in grip.info:
            depth = grip.info["travel"] * (0.9 + 0.12 * sensors["target"][:, h])
            p -= R.apply(grip.axis) * (depth * ramp((2.0 - distance) / 3))[:, None]
        if side_approach:
            # First reach the outside of the surface with spread fingers.
            # Enter and leave along the observed wrist side, without passing
            # the palm through the body during a handover.
            outward = p[:, :2] - pose[:, :2]
            if rim:
                outward = R.apply(grip.axis)[:, :2]
            if under:
                # Open outside the exposed end, slide along the shaft,
                # then squeeze. A top-down reach would hit the upper face.
                outward = R.apply(variant["section"] - c["center"][k])[:, :2]
            if lever:
                outward = R.apply(grip.wrist[:3] - c["handle"][k])[:, :2]
            outward /= np.maximum(
                1.0e-8, np.linalg.norm(outward, axis=1, keepdims=True)
            )
            p[:, :2] += outward * (0.054 * ramp((distance - 4) / 5))[:, None]
            if (transfer or under or lever) and not rim:
                p[:, :2] += outward * (0.074 * ramp((distance - 8) / 6))[:, None]
            p[:, 2] += 0.010 * (
                ramp((distance - 8) / 6) if rim or under or lever else hover
            )
        else:
            p[:, 2] += 0.032 * hover
        if paired and not side_approach:
            p += R.apply(grip.axis) * (0.014 * release[:, None])
        if "stage" in c:
            # Enter from either side and keep the two sets of fingers
            # clear of the upper layers during withdrawal.
            # Begin from the recorded reach. Only the transfer from one
            # stage to the next needs to stay outside the supported stack.
            near = (
                ramp((t - a + 32) / 22)
                if c["timeline"][k, 0] == c["firstStage"]
                else np.ones(len(t))
            )
            p += (
                R.apply(grip.axis)
                * ((0.050 + lift * 0.5) * ramp((distance - 2) / 6))[:, None]
            )
            p[:, 2] += ramp((distance - 8) / 15) * np.maximum(
                initial[:, h, 2] - p[:, 2], 0.0
            )
            hover[:] = 0.0
        scale = 1.8 if side_approach else (0.25 if paired else 1.0)
        opened = grip.q + np.outer(release, grip.opening * scale)
        if lever and (contact := contact_motion(layout.m, grip)) is not None:
            opened += drive(layout, c, grip, sensors, contact)
            if "press" in c:
                p += c["press"]
        source = rotation(initial[:, h, 3:])
        delta = (source.inv() * orient).as_rotvec()
        wrist[:, h, 3:] = quat(source * Rotation.from_rotvec(delta * near[:, None]))
        wrist[:, h, :3] += near[:, None] * (p - wrist[:, h, :3])
        q[:, h] += near[:, None] * (opened - q[:, h])
        if rim:
            # Stay outside the overhang after release. The minimum applies
            # only to the last actual owner, while still near that edge.
            out = R[b].apply(grip.axis)
            width = grip.axis @ grip.wrist[:3] + 0.050
            separation = (wrist[:, h, :3] - pose[:, :3]) @ out
            back = ramp((t - b - 4) / 5) * (windows[-1][1] == b)
            wrist[:, h, :3] += np.outer(back * np.maximum(0, width - separation), out)
        # A hand near a resting object approaches above the inferred surface.
        wrist[:, h, 2] += lift * hover * (1.0 - near if side_approach else 1.0)
        if h in c.get("restoreApproach", ()) and a >= 9:
            # Preserve the observed direction of the reach in the new grasp
            # frame. Keep the last part of the collision-checked entry intact.
            anchor = a - 8
            join = ramp((t - a + 34) / 10) * (1 - ramp((t - anchor + 3) / 3))
            offset = wrist[anchor, h, :3] - initial[anchor, h, :3]
            wrist[:, h, :3] += join[:, None] * (
                initial[:, h, :3] + offset - wrist[:, h, :3]
            )
        # A released hand gives way to another hand still handling a
        # different part. Retreat toward its own wrist on the table plane.
        if len(c["timeline"]) > 1 and (c["timeline"][:, 1] > c["timeline"][k, 1]).any():
            side = p[b, :2] - pose[b, :2]
            direction = side / max(1.0e-8, np.linalg.norm(side))
            free = ramp((t - b - 3) / 10)
            gap = (wrist[:, h, :2] - pose[:, :2]) @ direction
            separation = np.maximum(0.0, np.linalg.norm(side) + 0.066 - gap)
            wrist[:, h, :2] += np.outer(free * separation, direction)
        engage[:, h] = closure
        active[closure > 0.05, h] = k
        bias[:, h] *= (1.0 - ramp(distance / 2))[:, None]
        if "sag" in c:
            # The support takes the weight at touchdown, even when the
            # fingers continue to steady the surface before opening.
            unload = min(b, c["timeline"][k, 1])
            if c.get("balanceWrists"):
                # Transfer weight to the support without opening the fingers
                # while this glove still measures pressure. The grasp window
                # above continues to bound both finger and wrist torque.
                span = min((b - a) / 3, 0.6 / float(c["dt"]))
                airborne = ramp((unload - t) / max(1, round(span)))
                pressure = sensors["target"][:, h]
                bias[:, h] *= (airborne + (1 - airborne) * pressure)[:, None]
            else:
                bias[:, h] *= ramp((unload + 1 - t) / 7)[:, None]
        local[:, h] += near[:, None] * (
            rotation(grip.wrist[3:]).inv().apply(c["center"][k] - grip.wrist[:3])
            - local[:, h]
        )
    q = np.clip(q, layout.lo + 0.035, layout.hi - 0.035)
    if c.get("exchange"):
        exchange.approach(layout, grips, pose, initial, wrist, q, engage, active)
    return wrist, q, active, local, engage, bias


def controlled(m, c, dense, joint, bias):
    cmd = command(m, dense, joint)
    x = np.arange(len(cmd["ctrl"])) / STRIDE
    lo, hi = m.actuator_ctrlrange[:42].T
    offset = np.array(
        [
            np.interp(x, np.arange(len(joint)), channel)
            for channel in bias.reshape(len(joint), -1).T
        ]
    ).T
    margin = 0.002 if c.get("exchange") else 0.01
    if c.get("balanceWrists"):
        by_hand = offset.reshape(len(x), 2, 23)
        offset = by_hand[:, :, :21].reshape(len(x), 42)
        wrist = by_hand[:, :, 21:].reshape(len(x), 4)
        low, high = m.actuator_ctrlrange[42:].T
        if c.get("exchange"):
            low, high = low + margin, high - margin
        cmd["wrist_ctrl"] = np.clip(wrist / m.actuator_gainprm[42:, 0], low, high)
    cmd["ctrl"] = np.clip(
        cmd["ctrl"] + offset / m.actuator_gainprm[:42, 0], lo + margin, hi - margin
    )
    return cmd


def reach(m, c, ref, layout, w, q, active, local, engage, *, pilot=None):
    """Project clearances, anticipate drift at a transfer and solve arm IK."""
    layout.m.geom_margin[layout.hand >= 0] = 0.001
    wrist, joint, stats = clear(layout, c["target"], w, q, active, passes=(1.8, 0.0))
    priority = engage**2
    wrist[..., :3] += priority[..., None] * (w[..., :3] - wrist[..., :3])
    joint += priority[..., None] * (q - joint)
    if pilot is not None:
        grips, bias, feedback = pilot
        trial = controlled(m, c, dict(wrist=smooth_ticks(wrist)), joint, bias)
        wrist, measurements = exchange.anticipate(
            m, layout, c, grips, native.complete(m, trial)
        )
        feedback["transfer"] = measurements
    dense = dense_arm(m, c, ref, wrist, 0.5 + 2.0 * engage, local)
    actual = dense["wrist"][::STRIDE]
    diff = np.linalg.norm(actual[..., :3] - wrist[..., :3], axis=2) * 1000
    return dense, joint, stats, diff


def propose(m, c, ref, sensors, layout, grips, *, gain=1.0, lift=0.0, previous=None):
    details = [dict(hand=g.h, object=g.k, **g.info) for g in grips]
    w, q, active, local, engage, bias = request(
        c, ref, sensors, grips, layout, gain=gain, lift=lift
    )
    args = w, q, active, local, engage
    feedback = {}
    pilot = (grips, bias, feedback) if c.get("exchange") else None
    recovery = bool(c.get("recoverReach")), bool(c.get("balanceWrists"))
    same = (
        pilot is None
        and bool(previous)
        and previous["recovery"] == recovery
        and all(
            np.array_equal(a, b) for a, b in zip(previous["request"], args, strict=True)
        )
    )
    if same:
        dense, joint, stats, diff = previous["answer"]
    else:
        dense, joint, stats, diff = reach(m, c, ref, layout, *args, pilot=pilot)
        if previous is not None:
            previous.update(
                request=args, recovery=recovery, answer=(dense, joint, stats, diff)
            )
    cmd = controlled(m, c, dense, joint, bias)
    log = dict(
        grips=details,
        reusedKinematics=same,
        clearance=stats,
        feedback=feedback if pilot else follow(m, layout, cmd, c, grips),
        forecasts=0,
        armErrorMm=np.percentile(diff[engage > 0.9], [50, 90, 100])
        if (engage > 0.9).any()
        else None,
    )
    return cmd, dense, log
