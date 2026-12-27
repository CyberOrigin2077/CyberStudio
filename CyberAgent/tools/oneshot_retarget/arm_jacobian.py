"""Batch analytic geometric Jacobian for the frozen F501 bounded arm model.

The columns are torso translation (reference R/F/U), torso Rx/Ry/Rz,
left eight joints, right eight joints. Rows are world translation followed
by world infinitesimal rotation (dR @ R.T). Native mirrored installation
rotations are included. No controller, recording, or optimized path is read.
"""

import numpy as np

from .arm_limits import FOREARM_M, SHOULDER_HALF_M, UPPER_ARM_M


def _rotation(a, axis):
    r = np.zeros(a.shape + (3, 3))
    i, j = (axis + 1) % 3, (axis + 2) % 3
    c, s = np.cos(a), np.sin(a)
    r[..., axis, axis] = 1
    r[..., i, i] = r[..., j, j] = c
    r[..., i, j], r[..., j, i] = -s, s
    return r


def linearize(origin, yaw, x):
    """Return P[N,2,3], native R[N,2,3,3], J[N,2,6,22].

    Angles use radians; translations and their derivatives use metres.
    ``origin`` and ``yaw`` are fixed reference inputs, not Jacobian columns.
    Finite coordinates outside the joint boxes are accepted for line searches;
    bounds and temporal constraints remain the caller's responsibility.
    """
    x = np.asarray(x, float)
    origin = np.asarray(origin, float)
    yaw = np.asarray(yaw, float)
    if x.ndim != 2 or x.shape[1] != 22:
        raise ValueError("Expected x shape (N,22)")
    n = len(x)
    if origin.shape != (n, 3) or yaw.shape != (n,):
        raise ValueError("Expected origin (N,3) and yaw (N,)")
    if not all(np.isfinite(a).all() for a in (origin, yaw, x)):
        raise ValueError("Nonfinite kinematic input")
    td, q = x[:, :6], x[:, 6:].reshape(n, 2, 8)
    B0 = _rotation(yaw, 2)
    Bx = B0 @ _rotation(td[:, 3], 0)
    Bxy = Bx @ _rotation(td[:, 4], 1)
    B = Bxy @ _rotation(td[:, 5], 2)
    # World rotation axes for ordered torso Rx/Ry/Rz.
    axes = np.stack((B0[:, :, 0], Bx[:, :, 1], Bxy[:, :, 2]), axis=1)
    C = origin + np.einsum("nij,nj->ni", B0, td[:, :3])
    side = np.array([-1.0, 1.0])
    fl, ab, sw, el, tw, wf, wd, wa = np.moveaxis(q, -1, 0)
    cf, sf, ca, sa = np.cos(fl), np.sin(fl), np.cos(ab), np.sin(ab)
    local = np.stack((side * sa, ca * sf, -ca * cf), axis=-1)
    d = np.einsum("nij,nhj->nhi", B, local)
    F = B[:, None, :, 1]
    projection = np.sum(F * d, axis=-1)
    v = F - d * projection[..., None]
    norm = np.linalg.norm(v, axis=-1)
    if np.any(norm < 1e-12):
        raise ValueError("Singular projected-forward elbow frame")
    g0 = v / norm[..., None]
    cross_d_g0 = np.cross(d, g0)
    cs, ss = np.cos(sw), np.sin(sw)
    g = g0 * cs[..., None] + side[None, :, None] * cross_d_g0 * ss[..., None]
    ce, se = np.cos(el), np.sin(el)
    f = d * ce[..., None] + g * se[..., None]
    y = -d * se[..., None] + g * ce[..., None]
    z = np.cross(f, y)
    offset = B[:, None, :, 0] * (side * SHOULDER_HALF_M)[None, :, None]
    P = C[:, None] + offset + UPPER_ARM_M * d + FOREARM_M * f

    # Only seven angular columns can affect each elbow frame: torso3,
    # shoulder flex/abduction/swivel, elbow flex. Translation is separate.
    Dd = np.zeros((n, 2, 7, 3))
    DF = np.zeros_like(Dd)
    Dd[:, :, :3] = np.cross(axes[:, None], d[:, :, None])
    DF[:, :, :3] = np.cross(axes[:, None], F[:, :, None])
    Dd[:, :, 3] = np.einsum(
        "nij,nhj->nhi", B, np.stack((np.zeros_like(fl), ca * cf, ca * sf), axis=-1)
    )
    Dd[:, :, 4] = np.einsum(
        "nij,nhj->nhi", B, np.stack((side * ca, -sa * sf, sa * cf), axis=-1)
    )
    Da = np.sum(Dd * F[:, :, None] + DF * d[:, :, None], axis=-1)
    Dv = DF - Dd * projection[:, :, None, None] - d[:, :, None] * Da[..., None]
    Dg0 = (
        Dv - g0[:, :, None] * np.sum(Dv * g0[:, :, None], axis=-1)[..., None]
    ) / norm[:, :, None, None]
    Dg = (
        Dg0 * cs[:, :, None, None]
        + side[None, :, None, None]
        * (np.cross(Dd, g0[:, :, None]) + np.cross(d[:, :, None], Dg0))
        * ss[:, :, None, None]
    )
    Dg[:, :, 5] += (
        -g0 * ss[..., None] + side[None, :, None] * cross_d_g0 * cs[..., None]
    )
    Df = Dd * ce[:, :, None, None] + Dg * se[:, :, None, None]
    Df[:, :, 6] += y
    Dy = -Dd * se[:, :, None, None] + Dg * ce[:, :, None, None]
    Dy[:, :, 6] -= f
    Dp = UPPER_ARM_M * Dd + FOREARM_M * Df
    Dp[:, :, :3] += np.cross(axes[:, None], offset[:, :, None])
    # omega = f x df + f*(z dot dy), avoiding a redundant derivative of z.
    omega = (
        np.cross(f[:, :, None], Df)
        + f[:, :, None] * np.sum(z[:, :, None] * Dy, axis=-1)[..., None]
    )

    ct, st = np.cos(side * tw), np.sin(side * tw)
    FRy = y * ct[..., None] + z * st[..., None]
    FRz = -y * st[..., None] + z * ct[..., None]
    cw, swf = np.cos(side * wf), np.sin(side * wf)
    A1x = f * cw[..., None] - FRz * swf[..., None]
    A1z = f * swf[..., None] + FRz * cw[..., None]
    cd, sd = np.cos(wd), np.sin(wd)
    A2x = A1x * cd[..., None] + FRy * sd[..., None]
    A2y = -A1x * sd[..., None] + FRy * cd[..., None]
    # The native Rx(side*pi/2) follows the axial Rx about the same axis.
    cn, sn = np.cos(side * (wa + np.pi / 2)), np.sin(side * (wa + np.pi / 2))
    R = np.stack(
        (
            A2x,
            A2y * cn[..., None] + A1z * sn[..., None],
            -A2y * sn[..., None] + A1z * cn[..., None],
        ),
        axis=-1,
    )
    J = np.zeros((n, 2, 6, 22))
    J[:, :, :3, :3] = B0[:, None]
    J[:, :, :3, 3:6] = Dp[:, :, :3].swapaxes(-1, -2)
    J[:, :, 3:, 3:6] = omega[:, :, :3].swapaxes(-1, -2)
    for h in range(2):
        k = 6 + 8 * h
        J[:, h, :3, k : k + 4] = Dp[:, h, 3:7].swapaxes(-1, -2)
        J[:, h, 3:, k : k + 4] = omega[:, h, 3:7].swapaxes(-1, -2)
        J[:, h, 3:, k + 4] = side[h] * f[:, h]
        J[:, h, 3:, k + 5] = side[h] * FRy[:, h]
        J[:, h, 3:, k + 6] = A1z[:, h]
        J[:, h, 3:, k + 7] = side[h] * A2x[:, h]
    return P, R, J


def body_points(origin, yaw, x):
    """Return body P[N,6,3] and world translation J[N,6,3,22].

    Point order: torso, neck, left/right shoulder, left/right elbow. These are
    exactly the corresponding ``f501_arm_limits.forward`` points with zero
    scapula offsets. Reference origin/yaw are fixed, not optimization columns.
    Joint/body boxes and temporal bounds remain the caller's responsibility.
    Unlike a wrist frame, these points remain defined at elbow-frame g0
    singularities because none depends on the elbow-plane swivel branch.
    """
    x = np.asarray(x, float)
    origin = np.asarray(origin, float)
    yaw = np.asarray(yaw, float)
    if x.ndim != 2 or x.shape[1] != 22:
        raise ValueError("Expected x shape (N,22)")
    n = len(x)
    if origin.shape != (n, 3) or yaw.shape != (n,):
        raise ValueError("Expected origin (N,3) and yaw (N,)")
    if not all(np.isfinite(a).all() for a in (origin, yaw, x)):
        raise ValueError("Nonfinite kinematic input")
    td = x[:, :6]
    B0 = _rotation(yaw, 2)
    Bx = B0 @ _rotation(td[:, 3], 0)
    Bxy = Bx @ _rotation(td[:, 4], 1)
    B = Bxy @ _rotation(td[:, 5], 2)
    C = origin + np.einsum("nij,nj->ni", B0, td[:, :3])
    axes = np.stack((B0[:, :, 0], Bx[:, :, 1], Bxy[:, :, 2]), axis=1)
    side = np.array([-1.0, 1.0])
    fl, ab = x[:, (6, 14)], x[:, (7, 15)]
    cf, sf, ca, sa = np.cos(fl), np.sin(fl), np.cos(ab), np.sin(ab)
    local = np.stack((side * sa, ca * sf, -ca * cf), axis=-1)
    d = np.einsum("nij,nhj->nhi", B, local)
    shoulder_offset = B[:, None, :, 0] * (side * SHOULDER_HALF_M)[None, :, None]
    S = C[:, None] + shoulder_offset
    E = S + UPPER_ARM_M * d
    P = np.stack(
        (
            C - 0.22 * B[:, :, 2],
            C + 0.04 * B[:, :, 2],
            S[:, 0],
            S[:, 1],
            E[:, 0],
            E[:, 1],
        ),
        axis=1,
    )
    offsets = np.stack(
        (
            -0.22 * B[:, :, 2],
            0.04 * B[:, :, 2],
            shoulder_offset[:, 0],
            shoulder_offset[:, 1],
            shoulder_offset[:, 0] + UPPER_ARM_M * d[:, 0],
            shoulder_offset[:, 1] + UPPER_ARM_M * d[:, 1],
        ),
        axis=1,
    )
    J = np.zeros((n, 6, 3, 22))
    J[:, :, :, :3] = B0[:, None]
    J[:, :, :, 3:6] = np.cross(axes[:, None], offsets[:, :, None]).swapaxes(-1, -2)
    fl_derivative = np.einsum(
        "nij,nhj->nhi", B, np.stack((np.zeros_like(fl), ca * cf, ca * sf), axis=-1)
    )
    ab_derivative = np.einsum(
        "nij,nhj->nhi", B, np.stack((side * ca, -sa * sf, sa * cf), axis=-1)
    )
    for h in range(2):
        J[:, 4 + h, :, 6 + 8 * h] = UPPER_ARM_M * fl_derivative[:, h]
        J[:, 4 + h, :, 7 + 8 * h] = UPPER_ARM_M * ab_derivative[:, h]
    return P, J
