"""Interpolate poses and score simulated object motion and contact."""

import numpy as np
from scipy.spatial.transform import Rotation


def sample(track, coordinates):
    """Interpolate translations and sign-consistent quaternions at solver time."""
    i = np.floor(coordinates).astype(int)
    j = np.minimum(i + 1, len(track) - 1)
    f = (coordinates - i)[:, None, None]
    lo, hi = track[i], track[j]
    dot = (lo[..., 3:] * hi[..., 3:]).sum(-1)
    hi[..., 3:] *= np.where(dot < 0, -1, 1)[..., None]
    value = lo + (hi - lo) * f
    value[..., 3:] /= np.linalg.norm(value[..., 3:], axis=-1, keepdims=True)
    return value


def velocities(poses, step):
    v = np.zeros((*poses.shape[:2], 6))
    v[:-1, :, :3] = np.diff(poses[:, :, :3], axis=0) / step
    q = Rotation.from_quat(poses[:, :, [4, 5, 6, 3]].reshape(-1, 4))
    k = poses.shape[1]
    v[:-1, :, 3:] = (q[:-k].inv() * q[k:]).as_rotvec().reshape(-1, k, 3) / step
    return v


def score(r, target):
    o = r["object_pose"]
    err = np.linalg.norm(o[:, :, :3] - target[:, :, :3], axis=-1) * 1000
    theta = np.rad2deg(
        2
        * np.arccos(np.clip(abs(np.sum(o[:, :, 3:] * target[:, :, 3:], axis=-1)), 0, 1))
    )

    def lift(p):
        return 1000 * (p[:, :, 2].max(0) - p[0, :, 2])

    def dist(p):
        return 1000 * np.linalg.norm(p[:, :, :3] - p[0, :, :3], axis=-1).max(0)

    rmse = np.mean(err**2, axis=0) ** 0.5
    loads = r["force"].sum(2)
    held = loads.sum(1) > 0.05
    angle = np.sqrt(np.mean(theta**2, axis=0))
    penetration = np.percentile(r["penetration_mm"], 95)
    metrics = dict(
        position_rmse_mm=rmse.tolist(),
        final_error_mm=err[-1].tolist(),
        max_error_mm=err.max(0).tolist(),
        angle_rmse_deg=angle.tolist(),
        final_angle_deg=theta[-1].tolist(),
        lift_mm=lift(o).tolist(),
        target_lift_mm=lift(target).tolist(),
        excursion_mm=dist(o).tolist(),
        target_excursion_mm=dist(target).tolist(),
        peak_penetration_mm=float(r["peak_penetration_mm"]),
        p95_penetration_mm=float(penetration),
        sampled_peak_hand_n=loads.max(0).tolist(),
        loaded_frames=int(held.sum()),
        peak_applied_input=float(r["max_external"]),
    )
    checks = dict(
        passive_dynamics=not r["warnings"] and r["max_external"] == 0,
        loaded_contact=held.sum() >= max(3, len(o) * 0.05),
        position_rmse_25mm=rmse.max() <= 25,
        endpoint_20mm=err[-1].max() <= 20,
        path_50mm=err.max() <= 50,
        rotation_rmse_20deg=angle.max() <= 20,
        final_rotation_25deg=theta[-1].max() <= 25,
        lift_error_15mm=np.max(abs(lift(o) - lift(target))) <= 15,
        peak_overlap_1_5mm=r["peak_penetration_mm"] <= 1.5,
        p95_overlap_0_75mm=penetration <= 0.75,
        sampled_hand_force_80n=loads.max() <= 80,
    )
    checks = {k: bool(v) for k, v in checks.items()}
    cost = (
        rmse.max() / 25
        + err[-1].max() / 20
        + err.max() / 50
        + angle.max() / 20
        + theta[-1].max() / 25
        + np.max(abs(lift(o) - lift(target))) / 15
        + r["peak_penetration_mm"] / 1.5
        + penetration / 0.75
        + loads.max() / 80
    )
    return metrics, checks, float(cost)
