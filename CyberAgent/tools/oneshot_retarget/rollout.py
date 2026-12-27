"""Integrate articulated hands with prescribed wrist roots and passive objects."""

import re

import mujoco as mj
import numpy as np

from .cyberhand import validate_layout


def _free_indices(model, names):
    joints = np.array([model.joint(name).id for name in names], int)
    if not np.all(model.jnt_type[joints] == mj.mjtJoint.mjJNT_FREE):
        raise ValueError("Expected free root joints")
    return model.jnt_qposadr[joints, None] + np.arange(7), model.jnt_dofadr[
        joints, None
    ] + np.arange(6)


def rollout(m, c, controls, disabled=False):
    """Replay wrists and bounded servo targets without assigning object states.

    qpos precedes each first integration substep. Contact normals and centers
    use the contact solution immediately after that same step. Frame means and
    peaks accumulate all substeps. The optional control changes only the two
    directions of the hand/object collision filter and restores them on exit.
    """
    stride = int(np.asarray(controls["stride"]).item())
    n = int(c["n"])
    wrist = np.asarray(controls["wrist"], float)
    velocity = np.asarray(controls["velocity"], float)
    commands = np.asarray(controls["ctrl"], float)
    initial = np.asarray(controls["initial"], float)
    steps = n * stride
    validate_layout(m)
    if (
        stride < 1
        or wrist.shape != (steps, 2, 7)
        or velocity.shape != (steps, 2, 6)
        or commands.shape != (steps, m.nu)
        or initial.shape != (m.nu,)
    ):
        raise ValueError("Unexpected articulated controller dimensions")
    if not all(np.isfinite(x).all() for x in (wrist, velocity, commands, initial)):
        raise ValueError("Nonfinite hand commands")
    if not np.allclose(np.linalg.norm(wrist[..., 3:], axis=-1), 1, atol=1e-5, rtol=0):
        raise ValueError("Nonunit wrist quaternions")
    root_q, root_v = _free_indices(m, ["left_base_free", "right_base_free"])
    roots = [m.body(name).id for name in c["names"]]
    object_joints = [int(m.body_jntadr[b]) for b in roots]
    if any(m.jnt_type[j] != mj.mjtJoint.mjJNT_FREE for j in object_joints):
        raise ValueError("Expected passive object free roots")
    object_q = m.jnt_qposadr[np.array(object_joints), None] + np.arange(7)
    owner = np.full(m.nbody, -1, int)
    owner[roots] = np.arange(len(roots))
    for body in range(1, m.nbody):
        if owner[body] < 0:
            owner[body] = owner[m.body_parentid[body]]
    object_dofs = np.flatnonzero(owner[m.jnt_bodyid] >= 0)
    object_v = np.concatenate(
        [
            np.arange(
                m.jnt_dofadr[j],
                m.jnt_dofadr[j] + (6 if m.jnt_type[j] == mj.mjtJoint.mjJNT_FREE else 1),
            )
            for j in object_dofs
        ]
    )
    actuator_joints = m.actuator_trnid[:, 0].astype(int)
    if len(set(actuator_joints.tolist())) != m.nu or not np.all(
        m.jnt_type[actuator_joints] == mj.mjtJoint.mjJNT_HINGE
    ):
        raise ValueError("Expected independent hand hinge actuators")
    aq = m.jnt_qposadr[actuator_joints]
    limit = m.jnt_range[actuator_joints]
    limited = m.jnt_limited[actuator_joints].astype(bool)
    # The Apollo position actuators have no built-in control clipping.
    # Audit every requested position against the actual native hinge range.
    ctrl_mask = limited if m.nu == 46 else m.actuator_ctrllimited.astype(bool)
    ctrl_limits = limit if m.nu == 46 else m.actuator_ctrlrange
    object_geom = m.geom_contype == 1
    hand_geom = m.geom_contype == 4
    support_geom = m.geom_contype == 2
    actor = {}
    forearm = set()
    for g in np.flatnonzero(hand_geom):
        name = m.body(int(m.geom_bodyid[g])).name
        side = 0 if name.startswith("left_") else 1 if name.startswith("right_") else -1
        if side < 0:
            raise ValueError("Unknown hand geom ownership")
        match = re.search(r"_finger([1-5])_link", name)
        actor[int(g)] = (side, int(match[1]) - 1 if match else 5)
        if name in ("left_palm", "right_palm"):
            forearm.add(int(g))
    data = mj.MjData(m)
    # Finger initialization happens once. Integrated joints are never reset.
    data.qpos[aq] = initial
    qpos = np.empty((n, m.nq))
    all_load = np.zeros((n, stride, 2, 6))
    points = np.zeros((n, 2, 6, 3))
    support = np.zeros((n, stride))
    penetration = np.zeros((n, stride))
    regions = np.zeros((n, stride, 2))
    palm = np.zeros_like(regions)
    palm_geoms = {
        g
        for g in actor
        if m.body(int(m.geom_bodyid[g])).name in ("left_palm_link", "right_palm_link")
    }
    event_fit = c.get("event_objects", False) and not disabled
    if event_fit:
        # Keep identity through every solver tick, even during multi-object grasps.
        per_object = np.zeros((n, len(roots), 2, 6))
        local_points = np.zeros((*per_object.shape, 3))
    wrench = np.zeros(6)
    overlaps = dict.fromkeys(
        [
            "object_hand",
            "object_support",
            "object_object",
            "hand_self",
            "hand_hand",
            "hand_support",
            "other",
        ],
        0.0,
    )
    max_joint = 0.0
    max_ctrl = 0.0
    max_ratio = 0.0
    peak_torque = np.zeros(m.nu)
    object_input = dict(
        applied_generalized=0.0,
        actuator_generalized=0.0,
        applied_body_force_or_torque=0.0,
    )
    finite = True
    original_affinity = m.geom_conaffinity.copy()
    try:
        if disabled:
            m.geom_conaffinity[object_geom] &= ~4
            m.geom_conaffinity[hand_geom] &= ~1
        for i in range(steps):
            frame, sub = divmod(i, stride)
            data.qpos[root_q] = wrist[i]
            data.qvel[root_v] = velocity[i]
            data.ctrl[:] = commands[i]
            if sub == 0:
                qpos[frame] = data.qpos
            mj.mj_step(m, data)
            finite = finite and bool(
                np.isfinite(data.qpos).all()
                and np.isfinite(data.qvel).all()
                and np.isfinite(data.actuator_force).all()
            )
            over = np.maximum(limit[:, 0] - data.qpos[aq], data.qpos[aq] - limit[:, 1])
            max_joint = max(
                max_joint, float(np.max(np.maximum(over[limited], 0), initial=0))
            )
            ctrl_over = np.maximum(
                ctrl_limits[:, 0] - commands[i],
                commands[i] - ctrl_limits[:, 1],
            )
            max_ctrl = max(
                max_ctrl,
                float(np.maximum(ctrl_over[ctrl_mask], 0).max(initial=0)),
            )
            torque = np.abs(data.actuator_force)
            peak_torque = np.maximum(peak_torque, torque)
            bounds = np.where(
                data.actuator_force >= 0,
                m.actuator_forcerange[:, 1],
                -m.actuator_forcerange[:, 0],
            )
            bound_mask = m.actuator_forcelimited.astype(bool)
            ratio = np.divide(torque, np.maximum(bounds, 1e-12))
            max_ratio = max(max_ratio, float(ratio[bound_mask].max(initial=0)))
            object_input["applied_generalized"] = max(
                object_input["applied_generalized"],
                float(np.abs(data.qfrc_applied[object_v]).max(initial=0)),
            )
            object_input["actuator_generalized"] = max(
                object_input["actuator_generalized"],
                float(np.abs(data.qfrc_actuator[object_v]).max(initial=0)),
            )
            object_input["applied_body_force_or_torque"] = max(
                object_input["applied_body_force_or_torque"],
                float(np.abs(data.xfrc_applied[owner >= 0]).max(initial=0)),
            )
            for contact_index, contact in enumerate(data.contact):
                a, b = (int(x) for x in contact.geom)
                overlap = max(0.0, -1000 * float(contact.dist))
                penetration[frame, sub] = max(penetration[frame, sub], overlap)
                if (object_geom[a] and hand_geom[b]) or (
                    hand_geom[a] and object_geom[b]
                ):
                    category = "object_hand"
                    hand = b if object_geom[a] else a
                    side, finger = actor[hand]
                    mj.mj_contactForce(m, data, contact_index, wrench)
                    normal = max(0.0, float(wrench[0]))
                    all_load[frame, sub, side, finger] += normal
                    if sub == 0:
                        points[frame, side, finger] += normal * contact.pos
                    if hand in forearm:
                        regions[frame, sub, side] += normal
                    if hand in palm_geoms:
                        palm[frame, sub, side] += normal
                    if event_fit and normal > 0 and (finger < 5 or hand in palm_geoms):
                        obj = a if object_geom[a] else b
                        k = int(owner[m.geom_bodyid[obj]])
                        if k < 0:
                            raise ValueError("Hand touched an unknown dynamic object")
                        root = roots[k]
                        pos = data.xmat[root].reshape(3, 3).T @ (
                            contact.pos - data.xpos[root]
                        )
                        per_object[frame, k, side, finger] += normal
                        local_points[frame, k, side, finger] += normal * pos
                elif (object_geom[a] and support_geom[b]) or (
                    support_geom[a] and object_geom[b]
                ):
                    category = "object_support"
                    mj.mj_contactForce(m, data, contact_index, wrench)
                    support[frame, sub] += max(0.0, float(wrench[0]))
                elif object_geom[a] and object_geom[b]:
                    category = "object_object"
                elif hand_geom[a] and hand_geom[b]:
                    category = (
                        "hand_self" if actor[a][0] == actor[b][0] else "hand_hand"
                    )
                elif (hand_geom[a] and support_geom[b]) or (
                    support_geom[a] and hand_geom[b]
                ):
                    category = "hand_support"
                else:
                    category = "other"
                overlaps[category] = max(overlaps[category], overlap)
    finally:
        m.geom_conaffinity[:] = original_affinity
    force = all_load[:, 0].copy()
    np.divide(points, force[..., None], out=points, where=force[..., None] > 0)
    total = all_load.sum(3)
    signal = dict(mean=total.mean(1), step=total, support=support, forearm=regions)
    warning_map = {
        mj.mjtWarning(i).name: int(w.number)
        for i, w in enumerate(data.warning)
        if w.number
    }
    external = max(object_input.values())
    result = dict(
        qpos=qpos,
        force=force,
        points=points,
        object_pose=qpos[:, object_q],
        support=support[:, 0].copy(),
        penetration_mm=penetration.ravel(),
        peak_penetration_mm=float(penetration.max()),
        max_external=float(external),
        warnings=list(warning_map.values()),
        normal=signal["mean"].copy(),
        peak=total.max(1),
    )
    if c.get("digit_fit"):
        # The sixth historical bucket includes wrist and forearm. Keep it
        # intact and publish a separate five-digit and palm-only mean.
        result["digit_mean"] = all_load.mean(1)
        result["digit_mean"][:, :, 5] = palm.mean(1)
    if event_fit:
        result["object_region_n"] = per_object / stride
        result["object_local_mm"] = np.divide(
            1000 * local_points,
            per_object[..., None],
            out=np.zeros_like(local_points),
            where=per_object[..., None] > 0,
        )
        np.testing.assert_allclose(
            result["object_region_n"].sum(1),
            result["digit_mean"],
            atol=1e-8,
            rtol=1e-10,
        )
    audit = dict(
        schema="christmas_v8_rollout_v1",
        frames=n,
        stride=stride,
        steps=steps,
        timestep_s=float(m.opt.timestep),
        simulated_time_s=float(data.time),
        expected_time_s=float(steps * m.opt.timestep),
        complete_clock=bool(
            abs(data.time - steps * m.opt.timestep)
            <= max(1e-8, steps * m.opt.timestep * 1e-9)
        ),
        finite=finite,
        hand_object_contact_disabled=bool(disabled),
        max_overlap_mm=overlaps,
        max_joint_limit_overstep_rad=max_joint,
        max_ctrl_limit_overstep_rad=max_ctrl,
        max_actuator_torque_limit_ratio=max_ratio,
        peak_actuator_torque_nm=peak_torque.tolist(),
        actuator_joint_names=[m.joint(int(j)).name for j in actuator_joints],
        object_input_max=object_input,
        warnings=warning_map,
        collision_filter_restored=bool(
            np.array_equal(m.geom_conaffinity, original_affinity)
        ),
        contact_channels=["thumb", "index", "middle", "ring", "little", "palm"],
        force_scope="Object-to-hand normal force only. Self contact and hand-to-support forces are excluded. Mean and peak totals use every solver substep.",
    )
    return result, signal, audit
