"""四元数与旋转工具（numpy，w-x-y-z 顺序，与 MuJoCo / mjlab 一致）。

函数逐一对应 mjlab.utils.lab_api.math 中同名函数的数学定义，供 Deploy 环境在不依赖 torch 的情况下
复现观测与判定；数值一致性由 tests/sim2sim/test_rot.py 对照检查。
"""
from __future__ import annotations

import numpy as np


def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    w1, x1, y1, z1 = np.moveaxis(a, -1, 0)
    w2, x2, y2, z2 = np.moveaxis(b, -1, 0)
    return np.stack([
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    ], axis=-1)


def quat_conj(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    return np.concatenate([q[..., :1], -q[..., 1:]], axis=-1)


def quat_inv(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    return quat_conj(q) / np.sum(q * q, axis=-1, keepdims=True)


def quat_apply(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    xyz = q[..., 1:]
    t = 2.0 * np.cross(xyz, v)
    return v + q[..., :1] * t + np.cross(xyz, t)


def quat_apply_inverse(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    xyz = q[..., 1:]
    t = 2.0 * np.cross(xyz, v)
    return v - q[..., :1] * t + np.cross(xyz, t)


def matrix_from_quat(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    r, i, j, k = np.moveaxis(q, -1, 0)
    two_s = 2.0 / np.sum(q * q, axis=-1)
    o = np.stack([
        1 - two_s * (j * j + k * k), two_s * (i * j - k * r), two_s * (i * k + j * r),
        two_s * (i * j + k * r), 1 - two_s * (i * i + k * k), two_s * (j * k - i * r),
        two_s * (i * k - j * r), two_s * (j * k + i * r), 1 - two_s * (i * i + j * j),
    ], axis=-1)
    return o.reshape(q.shape[:-1] + (3, 3))


def quat_from_matrix(m: np.ndarray) -> np.ndarray:
    """数值稳定的矩阵→四元数（与 mjlab 相同的四候选取最大分量法），结果 w ≥ 0。"""
    m = np.asarray(m, dtype=np.float64)
    batch = m.shape[:-2]
    m = m.reshape((-1, 3, 3))
    m00, m01, m02 = m[:, 0, 0], m[:, 0, 1], m[:, 0, 2]
    m10, m11, m12 = m[:, 1, 0], m[:, 1, 1], m[:, 1, 2]
    m20, m21, m22 = m[:, 2, 0], m[:, 2, 1], m[:, 2, 2]
    q_abs = np.sqrt(np.maximum(0.0, np.stack([
        1.0 + m00 + m11 + m22, 1.0 + m00 - m11 - m22, 1.0 - m00 + m11 - m22, 1.0 - m00 - m11 + m22], axis=-1)))
    cand = np.stack([
        np.stack([q_abs[:, 0] ** 2, m21 - m12, m02 - m20, m10 - m01], axis=-1),
        np.stack([m21 - m12, q_abs[:, 1] ** 2, m10 + m01, m02 + m20], axis=-1),
        np.stack([m02 - m20, m10 + m01, q_abs[:, 2] ** 2, m12 + m21], axis=-1),
        np.stack([m10 - m01, m20 + m02, m21 + m12, q_abs[:, 3] ** 2], axis=-1),
    ], axis=-2)
    cand = cand / (2.0 * np.maximum(q_abs[..., None], 0.1))
    q = cand[np.arange(len(m)), np.argmax(q_abs, axis=-1)]
    q = np.where(q[:, :1] < 0, -q, q)
    return q.reshape(batch + (4,))


def quat_error_magnitude(q1: np.ndarray, q2: np.ndarray) -> np.ndarray:
    """q1 与 q2 之间的最短旋转角（rad，0–π），与 mjlab quat_error_magnitude 同义。"""
    d = quat_mul(np.asarray(q1, dtype=np.float64), quat_conj(q2))
    w = np.abs(d[..., 0])
    s = np.linalg.norm(d[..., 1:], axis=-1)
    return 2.0 * np.arctan2(s, w)


def quat_from_euler_xyz(roll, pitch, yaw) -> np.ndarray:
    cy, sy = np.cos(np.multiply(yaw, 0.5)), np.sin(np.multiply(yaw, 0.5))
    cr, sr = np.cos(np.multiply(roll, 0.5)), np.sin(np.multiply(roll, 0.5))
    cp, sp = np.cos(np.multiply(pitch, 0.5)), np.sin(np.multiply(pitch, 0.5))
    return np.stack([cy * cr * cp + sy * sr * sp, cy * sr * cp - sy * cr * sp,
                     cy * cr * sp + sy * sr * cp, sy * cr * cp - cy * sr * sp], axis=-1)


def random_quat_uniform(rng: np.random.Generator, n: int) -> np.ndarray:
    """SO(3) 上均匀分布（Shoemake），与上游 random_quat_uniform 同一构造。"""
    u1, u2, u3 = rng.random((3, n))
    s1, s2 = np.sqrt(1.0 - u1), np.sqrt(u1)
    a, b = 2.0 * np.pi * u2, 2.0 * np.pi * u3
    return np.stack([s1 * np.sin(a), s1 * np.cos(a), s2 * np.sin(b), s2 * np.cos(b)], axis=-1)


def quat_pow(q: np.ndarray, k: float) -> np.ndarray:
    """单位四元数的 k 次幂（转轴不变、转角乘 k；按最短旋转取号）。"""
    q = np.asarray(q, dtype=np.float64)
    q = np.where(q[..., :1] < 0, -q, q)
    v = q[..., 1:]
    s = np.linalg.norm(v, axis=-1, keepdims=True)
    half = np.arctan2(s, q[..., :1])
    axis = np.where(s > 1e-12, v / np.maximum(s, 1e-12), 0.0)
    return np.concatenate([np.cos(k * half), axis * np.sin(k * half)], axis=-1)


def quat_extrapolate(q_prev: np.ndarray, q_now: np.ndarray, k: float) -> np.ndarray:
    """按 q_prev→q_now 的相对旋转再转 k 次：(q_now ⊗ q_prev⁻¹)^k ⊗ q_now。"""
    dq = quat_mul(q_now, quat_conj(q_prev))
    return quat_mul(quat_pow(dq, k), q_now)


def rot6d_last_rows(q: np.ndarray) -> np.ndarray:
    """旋转矩阵按行展开后的后 6 个元素（即第 2、3 行），上游 goal_rot_err_6d 的定义。"""
    r = matrix_from_quat(q)
    return r.reshape(r.shape[:-2] + (9,))[..., 3:]
