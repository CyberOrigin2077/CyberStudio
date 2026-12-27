"""Bounded upper-body kinematics and independent checks on the executed wrists.

Body basis columns are right, forward and up. Arms are ordered left, right.
Torso translations use that basis, followed by intrinsic Rx/Ry/Rz rotations.
The forearm has distal X and radial Y. Shoulder flexion and abduction set the
humerus direction. Swivel places the elbow plane about that bone relative to
the projected forward axis.

All dimensions and ranges are anthropometric assumptions. The audit checks
fixed lengths, rates, angular limits and the forward reconstruction. Collision
and contact evidence come from the separate hand and object simulation.
"""

import numpy as np

SCHEMA = "f501_joint_limits_v121"

UPPER_ARM_M = 0.30

FOREARM_M = 0.27

SHOULDER_HALF_M = 0.19

Q_LOWER = np.deg2rad([0, 5, -80, 5, -85, -65, -30, -10])

Q_UPPER = np.deg2rad([150, 85, 80, 150, 85, 65, 30, 10])

Q_RATE = np.deg2rad([150, 120, 180, 180, 200, 180, 140, 90])

TORSO_UPPER = np.r_[0.12, 0.20, 0.10, np.deg2rad([25, 20, 35])]

TORSO_LOWER = -TORSO_UPPER

TORSO_RATE = np.r_[0.30, 0.40, 0.25, np.deg2rad([35, 30, 60])]

SCAPULA_MAX_M = 0.05

SCAPULA_RATE_MPS = 1.0

REFERENCE_SPEED_MPS = 1.8

REFERENCE_YAW_RATE = np.deg2rad(100.0)


def _unit(x):
    x = np.asarray(x, float)
    length = np.linalg.norm(x, axis=-1, keepdims=True)
    if np.any(length < 1e-12):
        raise ValueError("Degenerate kinematic direction")
    return x / length


def _axis(angle, k):
    angle = np.asarray(angle)
    r = np.zeros(angle.shape + (3, 3))
    a = (k + 1) % 3
    b = (k + 2) % 3
    c = np.cos(angle)
    s = np.sin(angle)
    r[..., k, k] = 1
    r[..., a, a] = r[..., b, b] = c
    r[..., a, b] = -s
    r[..., b, a] = s
    return r


def _matrix(q):
    q = np.asarray(q, float)
    if q.shape[-1] != 4 or not np.isfinite(q).all():
        raise ValueError("Invalid WXYZ quaternion")
    q = _unit(q)
    w, x, y, z = np.moveaxis(q, -1, 0)
    r = np.empty(q.shape[:-1] + (3, 3))
    r[..., 0, 0] = 1 - 2 * (y * y + z * z)
    r[..., 0, 1] = 2 * (x * y - w * z)
    r[..., 0, 2] = 2 * (x * z + w * y)
    r[..., 1, 0] = 2 * (x * y + w * z)
    r[..., 1, 1] = 1 - 2 * (x * x + z * z)
    r[..., 1, 2] = 2 * (y * z - w * x)
    r[..., 2, 0] = 2 * (x * z - w * y)
    r[..., 2, 1] = 2 * (y * z + w * x)
    r[..., 2, 2] = 1 - 2 * (x * x + y * y)
    return r


def _quaternion(r):
    r = np.asarray(r, float)
    shape = r.shape[:-2]
    r = r.reshape(-1, 3, 3)
    q = np.zeros((len(r), 4))
    scores = np.stack(
        [
            1 + np.trace(r, axis1=1, axis2=2),
            1 + r[:, 0, 0] - r[:, 1, 1] - r[:, 2, 2],
            1 - r[:, 0, 0] + r[:, 1, 1] - r[:, 2, 2],
            1 - r[:, 0, 0] - r[:, 1, 1] + r[:, 2, 2],
        ],
        axis=1,
    )
    for k in range(4):
        ix = np.flatnonzero(np.argmax(scores, axis=1) == k)
        if not len(ix):
            continue
        m = r[ix]
        v = np.sqrt(np.maximum(scores[ix, k], 1e-30)) * 0.5
        q[ix, k] = v
        den = 4 * v
        if k == 0:
            q[ix, 1] = (m[:, 2, 1] - m[:, 1, 2]) / den
            q[ix, 2] = (m[:, 0, 2] - m[:, 2, 0]) / den
            q[ix, 3] = (m[:, 1, 0] - m[:, 0, 1]) / den
        elif k == 1:
            q[ix, 0] = (m[:, 2, 1] - m[:, 1, 2]) / den
            q[ix, 2] = (m[:, 0, 1] + m[:, 1, 0]) / den
            q[ix, 3] = (m[:, 0, 2] + m[:, 2, 0]) / den
        elif k == 2:
            q[ix, 0] = (m[:, 0, 2] - m[:, 2, 0]) / den
            q[ix, 1] = (m[:, 0, 1] + m[:, 1, 0]) / den
            q[ix, 3] = (m[:, 1, 2] + m[:, 2, 1]) / den
        else:
            q[ix, 0] = (m[:, 1, 0] - m[:, 0, 1]) / den
            q[ix, 1] = (m[:, 0, 2] + m[:, 2, 0]) / den
            q[ix, 2] = (m[:, 1, 2] + m[:, 2, 1]) / den
    q = _unit(q)
    q *= np.where(q[:, :1] < 0, -1, 1)
    return q.reshape(shape + (4,))


def _log(r):
    q = _quaternion(r)
    v = q[..., 1:]
    s = np.linalg.norm(v, axis=-1)
    angle = 2 * np.arctan2(s, q[..., 0])
    return v * (angle / np.maximum(s, 1e-12))[..., None]


def _basis(yaw):
    c = np.cos(yaw)
    s = np.sin(yaw)
    b = np.zeros(np.shape(yaw) + (3, 3))
    b[..., 0, 0] = c
    b[..., 1, 0] = s
    b[..., 0, 1] = -s
    b[..., 1, 1] = c
    b[..., 2, 2] = 1
    return b


def forward(reference_origin, reference_yaw_rad, torso_dof, q, *, scapula_m=None):
    """Vectorized FK for frame or batch. Scapula vectors are in WORLD metres."""
    q = np.asarray(q, float)
    td = np.asarray(torso_dof, float)
    origin = np.asarray(reference_origin, float)
    yaw = np.asarray(reference_yaw_rad, float)
    if q.shape[-2:] != (2, 8) or td.shape[-1:] != (6,) or origin.shape[-1:] != (3,):
        raise ValueError("Invalid FK shape")
    lead = np.broadcast_shapes(
        q.shape[:-2], td.shape[:-1], origin.shape[:-1], yaw.shape
    )
    q = np.broadcast_to(q, lead + (2, 8))
    td = np.broadcast_to(td, lead + (6,))
    origin = np.broadcast_to(origin, lead + (3,))
    yaw = np.broadcast_to(yaw, lead)
    scap = (
        np.zeros(lead + (2, 3))
        if scapula_m is None
        else np.broadcast_to(np.asarray(scapula_m, float), lead + (2, 3))
    )
    b0 = _basis(yaw)
    B = b0 @ _axis(td[..., 3], 0) @ _axis(td[..., 4], 1) @ _axis(td[..., 5], 2)
    C = origin + np.einsum("...ij,...j->...i", b0, td[..., :3])
    sign = np.array([-1.0, 1.0])
    fl, ab, sw, el, tw, wf, wd, wa = np.moveaxis(q, -1, 0)
    local = np.stack(
        [sign * np.sin(ab), np.cos(ab) * np.sin(fl), -np.cos(ab) * np.cos(fl)], axis=-1
    )
    d = np.einsum("...ij,...hj->...hi", B, local)
    F = np.broadcast_to(B[..., None, :, 1], d.shape)
    g0 = _unit(F - d * np.sum(F * d, axis=-1, keepdims=True))
    g = (
        g0 * np.cos(sw)[..., None]
        + sign[:, None] * np.cross(d, g0) * np.sin(sw)[..., None]
    )
    S = (
        C[..., None, :]
        + B[..., None, :, 0] * (sign * SHOULDER_HALF_M)[..., None]
        + scap
    )
    E = S + UPPER_ARM_M * d
    f = d * np.cos(el)[..., None] + g * np.sin(el)[..., None]
    W = E + FOREARM_M * f
    y = -d * np.sin(el)[..., None] + g * np.cos(el)[..., None]
    F0 = np.stack([f, y, np.cross(f, y)], axis=-1)
    FR = F0 @ _axis(sign * tw, 0)
    WR = (
        FR
        @ _axis(sign * wf, 1)
        @ _axis(wd, 2)
        @ _axis(sign * wa, 0)
        @ _axis(sign * np.pi / 2, 0)
    )
    return dict(
        body_origin=C,
        body_basis=B,
        shoulder=S,
        elbow=E,
        forearm_quat=_quaternion(FR),
        wrist=np.concatenate([W, _quaternion(WR)], axis=-1),
        head=C + 0.20 * B[..., :, 2],
        neck=C + 0.04 * B[..., :, 2],
        torso=C - 0.22 * B[..., :, 2],
    )


def _infer(body_basis, shoulder, elbow, wrist, forearm_quat):
    """Independent geometric inverse; never reads encoded q or solver status."""
    B = np.asarray(body_basis)
    S = np.asarray(shoulder)
    E = np.asarray(elbow)
    W = np.asarray(wrist)[..., :3]
    d = _unit(E - S)
    f = _unit(W - E)
    sign = np.array([-1.0, 1.0])
    local = np.einsum("...ji,...hj->...hi", B, d)
    fl = np.arctan2(local[..., 1], -local[..., 2])
    ab = np.arcsin(np.clip(sign * local[..., 0], -1, 1))
    el = np.arccos(np.clip(np.sum(d * f, axis=-1), -1, 1))
    g = _unit(f - d * np.sum(d * f, axis=-1, keepdims=True))
    F = np.broadcast_to(B[..., None, :, 1], d.shape)
    g0 = _unit(F - d * np.sum(F * d, axis=-1, keepdims=True))
    sw = sign * np.arctan2(
        np.sum(g * np.cross(d, g0), axis=-1), np.sum(g * g0, axis=-1)
    )
    y = -d * np.sin(el)[..., None] + g * np.cos(el)[..., None]
    F0 = np.stack([f, y, np.cross(f, y)], axis=-1)
    FR = _matrix(forearm_quat)
    rel = F0.swapaxes(-1, -2) @ FR
    tw = sign * np.arctan2(rel[..., 2, 1], rel[..., 1, 1])
    rel = (
        FR.swapaxes(-1, -2)
        @ _matrix(np.asarray(wrist)[..., 3:])
        @ _axis(-sign * np.pi / 2, 0)
    )
    wd = np.arcsin(np.clip(rel[..., 1, 0], -1, 1))
    wf = sign * np.arctan2(-rel[..., 2, 0], rel[..., 0, 0])
    wa = sign * np.arctan2(-rel[..., 1, 2], rel[..., 1, 1])
    return np.stack([fl, ab, sw, el, tw, wf, wd, wa], axis=-1)


def _references(c, n):
    if "reference_origin" in c:
        origin = np.broadcast_to(
            np.asarray(c["reference_origin"], float), (n, 3)
        ).copy()
        yaw = np.broadcast_to(np.asarray(c["reference_yaw_rad"], float), (n,)).copy()
        if not np.isfinite(origin).all() or not np.isfinite(yaw).all():
            raise ValueError("Invalid explicit body reference")
        return origin, yaw
    cam = np.asarray(c["cam"], float)
    if cam.shape == (4, 4):
        cam = np.broadcast_to(cam, (n, 4, 4))
    if cam.shape != (n, 4, 4) or not np.isfinite(cam).all():
        raise ValueError("Invalid camera reference")
    origin = (
        cam[:, :3, 3]
        + np.einsum("nij,j->ni", cam[:, :3, :3], [0.0, -0.04, -0.07])
        - [0, 0, 0.20]
    )
    right = cam[:, :3, 0].copy()
    right[:, 2] = 0
    body = c.get("upper_body_prior", {})
    S = np.asarray(body.get("shoulder", np.full((n, 2, 3), np.nan)), float)
    valid = np.asarray(body.get("valid", np.zeros((n, 2), bool)))
    if S.shape == (2, 3):
        S = S[None]
    if valid.shape == (2,):
        valid = valid[None]
    if S.shape == (n, 2, 3) and valid.shape == (n, 2):
        mask = (
            valid.all(1)
            & np.isfinite(S).all((1, 2))
            & (np.linalg.norm(S[:, 1] - S[:, 0], axis=1) > 0.1)
        )
        origin[mask] = S[mask].mean(1)
        right[mask] = S[mask, 1] - S[mask, 0]
        right[:, 2] = 0
    for i in range(n):
        if np.linalg.norm(right[i]) < 1e-8:
            right[i] = [1, 0, 0] if i == 0 else right[i - 1]
    return origin, np.unwrap(np.arctan2(right[:, 1], right[:, 0]))


def _source_seed(c, target, origin, yaw, index=0, wrist_prior=None):
    body = c.get("upper_body_prior", {})
    orientation = target[:, 3:] if wrist_prior is None else wrist_prior[:, 3:]
    B = _basis(yaw)
    S = origin + B[:, 0][None] * np.array([-0.19, 0.19])[:, None]
    pe = np.asarray(body.get("elbow", np.full((2, 3), np.nan)), float)
    pw = np.asarray(body.get("wrist", target[:, :3]), float)
    valid = np.asarray(body.get("valid", np.zeros(2, bool)))
    if pe.ndim == 3:
        pe = pe[index]
    if pw.ndim == 3:
        pw = pw[index]
    if valid.ndim == 2:
        valid = valid[index]
    q = np.tile(np.deg2rad([30, 15, 0, 80, 0, 0, 0, 0]), (2, 1))
    forearm_prior = np.zeros((2, 3))
    used = np.zeros(2, bool)
    for h, side in enumerate((-1, 1)):
        W = target[h, :3]
        delta = W - S[h]
        distance = np.linalg.norm(delta)
        axis = delta / max(distance, 1e-10)
        distance = np.clip(distance, 0.08, 0.565)
        a = (UPPER_ARM_M**2 - FOREARM_M**2 + distance**2) / (2 * distance)
        center = S[h] + a * axis
        r = np.sqrt(max(0, UPPER_ARM_M**2 - a * a))
        ideal = W - FOREARM_M * _matrix(orientation[h])[:, 0]
        if (
            valid[h]
            and np.isfinite(pe[h]).all()
            and np.isfinite(pw[h]).all()
            and np.linalg.norm(pw[h] - pe[h]) > 1e-5
        ):
            ideal = pe[h]
            forearm_prior[h] = _unit(pw[h] - pe[h])
            used[h] = True
        radial = ideal - center
        radial -= axis * (radial @ axis)
        if np.linalg.norm(radial) < 1e-8:
            radial = np.cross(axis, [0, 0, 1.0])
        if np.linalg.norm(radial) < 1e-8:
            radial = [1, 0, 0]
        E = center + r * _unit(radial)
        d = _unit(E - S[h])
        loc = B.T @ d
        q[h, 0] = np.clip(np.arctan2(loc[1], -loc[2]), Q_LOWER[0], Q_UPPER[0])
        q[h, 1] = np.clip(
            np.arcsin(np.clip(side * loc[0], -1, 1)), Q_LOWER[1], Q_UPPER[1]
        )
        q[h, 3] = np.clip(
            np.arccos(np.clip(d @ _unit(W - E), -1, 1)), Q_LOWER[3], Q_UPPER[3]
        )
        fl, ab = q[h, :2]
        d = B @ np.array(
            [side * np.sin(ab), np.cos(ab) * np.sin(fl), -np.cos(ab) * np.cos(fl)]
        )
        g0 = _unit(B[:, 1] - d * (B[:, 1] @ d))
        fp = _unit(W - E)
        gp = fp - d * (fp @ d)
        if np.linalg.norm(gp) > 1e-8:
            q[h, 2] = np.clip(
                side * np.arctan2(_unit(gp) @ np.cross(d, g0), _unit(gp) @ g0),
                Q_LOWER[2],
                Q_UPPER[2],
            )
    geometry = forward(origin, yaw, np.zeros(6), q)
    F0 = _matrix(geometry["forearm_quat"])
    for h, side in enumerate((-1, 1)):
        rel = F0[h].T @ _matrix(orientation[h]) @ _axis(-side * np.pi / 2, 0)
        tw = np.clip(side * np.arctan2(rel[2, 1], rel[1, 1]), Q_LOWER[4], Q_UPPER[4])
        q[h, 4] = tw
        rel = _axis(-side * tw, 0) @ rel
        q[h, 5] = np.clip(
            side * np.arctan2(-rel[2, 0], rel[0, 0]), Q_LOWER[5], Q_UPPER[5]
        )
        q[h, 6] = np.clip(np.arcsin(np.clip(rel[1, 0], -1, 1)), Q_LOWER[6], Q_UPPER[6])
        q[h, 7] = np.clip(
            side * np.arctan2(-rel[1, 2], rel[1, 1]), Q_LOWER[7], Q_UPPER[7]
        )
    return q, forearm_prior, used


def audit(result, *, actual_wrist=None, dt=None, previous=None):
    """Independent geometry/angle/rate checks; stopped frames are never skipped."""
    q = np.asarray(result["q"], float)
    td = np.asarray(result["torso_dof"], float)
    scap = np.asarray(result["scapula_m"], float)
    origin = np.asarray(result["reference_origin"], float)
    yaw = np.asarray(result["reference_yaw_rad"], float)
    step = float(result["dt"] if dt is None else dt)
    if not np.isfinite(step) or step <= 0:
        raise ValueError("Invalid audit clock")
    if q.ndim == 2:
        q = q[None]
        td = td[None]
        scap = scap[None]
        origin = origin[None]
        yaw = yaw[None]
    fk = forward(origin, yaw, td, q, scapula_m=scap)
    given = {
        key: np.asarray(result[key])
        for key in ("shoulder", "elbow", "forearm_quat", "wrist")
    }
    for key in given:
        if given[key].ndim == fk[key].ndim - 1:
            given[key] = given[key][None]
    W = given["wrist"] if actual_wrist is None else np.asarray(actual_wrist, float)
    if W.ndim == 2:
        W = W[None]
    inferred = _infer(
        fk["body_basis"], given["shoulder"], given["elbow"], W, given["forearm_quat"]
    )
    angle_error = float(np.max(abs(inferred - q)))
    q_violation = np.maximum(0, np.maximum(Q_LOWER - inferred, inferred - Q_UPPER))
    body_violation = np.maximum(0, np.maximum(TORSO_LOWER - td, td - TORSO_UPPER))
    scap_violation = np.maximum(0, np.linalg.norm(scap, axis=-1) - SCAPULA_MAX_M)
    bone = np.stack(
        [
            np.abs(
                np.linalg.norm(given["elbow"] - given["shoulder"], axis=-1)
                - UPPER_ARM_M
            ),
            np.abs(np.linalg.norm(W[:, :, :3] - given["elbow"], axis=-1) - FOREARM_M),
        ],
        axis=-1,
    )
    position_error = max(
        float(np.max(abs(given[k] - fk[k]))) for k in ("shoulder", "elbow")
    )
    position_error = max(
        position_error, float(np.max(abs(W[:, :, :3] - fk["wrist"][:, :, :3])))
    )
    orientation_error = float(
        np.max(
            np.linalg.norm(
                _log(
                    _matrix(W[:, :, 3:])
                    @ _matrix(fk["wrist"][:, :, 3:]).swapaxes(-1, -2)
                ),
                axis=-1,
            )
        )
    )
    values = [q, td, scap, origin, yaw, W, inferred]
    finite = all(np.isfinite(x).all() for x in values)
    q_rate = 0.0
    torso_rate = 0.0
    scap_rate = 0.0
    ref_rate = 0.0
    yaw_rate = 0.0
    if len(q) > 1:
        q_rate = float(np.max(np.maximum(0, abs(np.diff(q, axis=0)) / step - Q_RATE)))
        torso_rate = float(
            np.max(np.maximum(0, abs(np.diff(td, axis=0)) / step - TORSO_RATE))
        )
        scap_rate = float(
            np.max(
                np.maximum(
                    0,
                    np.linalg.norm(np.diff(scap, axis=0), axis=-1) / step
                    - SCAPULA_RATE_MPS,
                )
            )
        )
        ref_rate = float(
            np.max(
                np.maximum(
                    0,
                    np.linalg.norm(np.diff(origin, axis=0), axis=-1) / step
                    - REFERENCE_SPEED_MPS,
                )
            )
        )
        yaw_rate = float(
            np.max(np.maximum(0, abs(np.diff(yaw)) / step - REFERENCE_YAW_RATE))
        )
    if previous is not None:
        q_rate = max(
            q_rate,
            float(np.max(np.maximum(0, abs(q[0] - previous["q"]) / step - Q_RATE))),
        )
        torso_rate = max(
            torso_rate,
            float(
                np.max(
                    np.maximum(
                        0, abs(td[0] - previous["torso_dof"]) / step - TORSO_RATE
                    )
                )
            ),
        )
        scap_rate = max(
            scap_rate,
            float(
                np.max(
                    np.maximum(
                        0,
                        np.linalg.norm(scap[0] - previous["scapula_m"], axis=-1) / step
                        - SCAPULA_RATE_MPS,
                    )
                )
            ),
        )
    if previous is not None:
        ref_rate = max(
            ref_rate,
            max(
                0.0,
                float(
                    np.linalg.norm(origin[0] - previous["reference_origin"]) / step
                    - REFERENCE_SPEED_MPS
                ),
            ),
        )
        yaw_rate = max(
            yaw_rate,
            max(
                0.0,
                float(
                    abs(yaw[0] - previous["reference_yaw_rad"]) / step
                    - REFERENCE_YAW_RATE
                ),
            ),
        )
    for key in ("body_origin", "body_basis", "head", "neck", "torso"):
        if key in result:
            position_error = max(
                position_error, float(np.max(abs(np.asarray(result[key]) - fk[key])))
            )
    orientation_error = max(
        orientation_error,
        float(
            np.max(
                np.linalg.norm(
                    _log(
                        _matrix(given["forearm_quat"])
                        @ _matrix(fk["forearm_quat"]).swapaxes(-1, -2)
                    ),
                    axis=-1,
                )
            )
        ),
    )
    maximum = max(
        float(q_violation.max()),
        float(body_violation.max()),
        float(scap_violation.max()),
        float(bone.max()),
        position_error,
        orientation_error,
        angle_error,
        q_rate,
        torso_rate,
        scap_rate,
        ref_rate,
        yaw_rate,
    )
    return dict(
        passed=bool(finite and maximum <= 1e-6),
        finite=finite,
        q_violation_rad=q_violation,
        torso_violation=body_violation,
        scapula_violation_m=scap_violation,
        bone_error_m=bone,
        inferred_q=inferred,
        max_angle_reconstruction_rad=angle_error,
        max_fk_position_m=position_error,
        max_fk_orientation_rad=orientation_error,
        max_q_rate_excess_rad_s=q_rate,
        max_torso_rate_excess=torso_rate,
        max_scapula_rate_excess_mps=scap_rate,
        max_reference_speed_excess_mps=ref_rate,
        max_reference_yaw_rate_excess_rad_s=yaw_rate,
    )
