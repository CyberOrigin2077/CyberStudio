"""Task-specific observation, reward and termination terms for lunchbox lifting.

Conventions:
- The table top is at world z = 0; ``env.scene.env_origins`` offsets x/y per env.
- "Box height" is the lift of the box center above its resting height
  (nominal half-height; size DR changes it by at most a few millimetres).
- Finger contact sensors are named ``finger{k}_box`` (k = 1 thumb ... 5 pinky).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import torch
from mjlab.managers.scene_entity_config import SceneEntityCfg
import math

from mjlab.utils.lab_api.math import matrix_from_quat, quat_apply, quat_apply_inverse, quat_inv, quat_mul

from dex_supermimic.assets.lunchbox_scene import LUNCHBOX_HALF_SIZE

if TYPE_CHECKING:
    from mjlab.envs import ManagerBasedRlEnv

_ROBOT = SceneEntityCfg("robot", site_names=("grasp_site",))
_BOX = SceneEntityCfg("lunchbox")
FINGER_SENSORS = tuple(f"finger{k}_box" for k in range(1, 6))
REST_HEIGHT = LUNCHBOX_HALF_SIZE[2]


def _grasp_site(env: ManagerBasedRlEnv, robot_cfg: SceneEntityCfg) -> tuple[torch.Tensor, torch.Tensor]:
    # Resolve by name and cache: defaults in function signatures are not resolved
    # by the managers (only SceneEntityCfg values passed through ``params`` are).
    robot = env.scene[robot_cfg.name]
    cache = env.__dict__.setdefault("_lunchbox_site_ids", {})
    key = (robot_cfg.name, robot_cfg.site_names)
    if key not in cache:
        ids, _ = robot.find_sites(robot_cfg.site_names)
        cache[key] = ids[0]
    pose = robot.data.site_pose_w[:, cache[key]]
    return pose[:, :3], pose[:, 3:7]


def box_height(env: ManagerBasedRlEnv, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    box = env.scene[box_cfg.name]
    return box.data.root_link_pos_w[:, 2] - REST_HEIGHT


def finger_contacts(env: ManagerBasedRlEnv) -> torch.Tensor:
    """(N, 5) bool: whether each finger (any link) touches the box."""
    cols = []
    for name in FINGER_SENSORS:
        found = env.scene[name].data.found
        cols.append((found > 0).any(dim=-1) if found is not None else torch.zeros(env.num_envs, dtype=torch.bool, device=env.device))
    return torch.stack(cols, dim=-1)


def is_grasped(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Thumb plus at least two other fingers on the box."""
    c = finger_contacts(env)
    return c[:, 0] & (c[:, 1:].sum(dim=-1) >= 2)


# ----------------------------------------------------------------------------- observations


def box_pos_in_grasp_frame(env: ManagerBasedRlEnv, robot_cfg: SceneEntityCfg = _ROBOT, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    pos, quat = _grasp_site(env, robot_cfg)
    box = env.scene[box_cfg.name]
    return quat_apply_inverse(quat, box.data.root_link_pos_w - pos)


def box_rot6d_in_grasp_frame(env: ManagerBasedRlEnv, robot_cfg: SceneEntityCfg = _ROBOT, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    _, quat = _grasp_site(env, robot_cfg)
    box = env.scene[box_cfg.name]
    rel = quat_mul(quat_inv(quat), box.data.root_link_quat_w)
    return matrix_from_quat(rel)[..., :2].reshape(env.num_envs, 6)


def box_height_obs(env: ManagerBasedRlEnv, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    return box_height(env, box_cfg).unsqueeze(-1)


def box_lin_vel(env: ManagerBasedRlEnv, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    return env.scene[box_cfg.name].data.root_link_lin_vel_w


def finger_contact_obs(env: ManagerBasedRlEnv) -> torch.Tensor:
    return finger_contacts(env).float()


# ----------------------------------------------------------------------------- rewards


def reach_box(env: ManagerBasedRlEnv, std: float = 0.1, robot_cfg: SceneEntityCfg = _ROBOT, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    pos, _ = _grasp_site(env, robot_cfg)
    dist = torch.linalg.norm(env.scene[box_cfg.name].data.root_link_pos_w - pos, dim=-1)
    return 1.0 - torch.tanh(dist / std)


def finger_contact_reward(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Thumb contact counts double: an opposed grasp needs the thumb."""
    c = finger_contacts(env).float()
    return (2.0 * c[:, 0] + c[:, 1:].sum(dim=-1)) / 6.0


def lift_reward(env: ManagerBasedRlEnv, target_height: float = 0.10) -> torch.Tensor:
    """Grasp-gated, clipped lift height."""
    h = box_height(env).clamp(min=0.0, max=target_height) / target_height
    return h * is_grasped(env).float()


def hold_reward(env: ManagerBasedRlEnv, min_height: float = 0.08, max_height: float = 0.20) -> torch.Tensor:
    """Grasped and held inside a height band (no reward for yanking it to the top)."""
    h = box_height(env)
    return ((h > min_height) & (h < max_height) & is_grasped(env)).float()


def lift_off_reward(env: ManagerBasedRlEnv, min_height: float = 0.03) -> torch.Tensor:
    """Grasped and the whole box clear of the table by at least ``min_height``."""
    return ((box_height(env) > min_height) & is_grasped(env)).float()


def contact_found_penalty(env: ManagerBasedRlEnv, sensor_name: str) -> torch.Tensor:
    found = env.scene[sensor_name].data.found
    if found is None:
        return torch.zeros(env.num_envs, device=env.device)
    return (found > 0).any(dim=-1).float()


# ----------------------------------------------------------------------------- terminations


def box_out_of_bounds(env: ManagerBasedRlEnv, max_xy: float = 0.35, min_z: float = -0.05, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    pos = env.scene[box_cfg.name].data.root_link_pos_w - env.scene.env_origins
    return (torch.linalg.norm(pos[:, :2], dim=-1) > max_xy) | (pos[:, 2] < min_z)


# ----------------------------------------------------------------------------- metrics helpers


def lift_success(env: ManagerBasedRlEnv, min_height: float = 0.08, max_height: float = 0.20) -> torch.Tensor:
    return hold_reward(env, min_height, max_height)


# ----------------------------------------------------------------------------- pre-grasp resets (v4)

# Captured from the validated M0 scripted grasp (scripts/lunchbox/pregrasp_snapshot.py)
# at t = 2.6 s: fingers closed around a 10x7x4.5 cm box, thumb links 2-3 and all
# four fingertips in contact, box still resting on the table.
PREGRASP_FINGER_POS = {
    "right_finger1_joint1": 0.2399, "right_finger1_joint2": -0.5515, "right_finger1_joint3": 0.8039, "right_finger1_joint4": 0.8016,
    "right_finger2_joint1": 0.6606, "right_finger2_joint2": 0.0798, "right_finger2_joint3": 0.9796, "right_finger2_joint4": 0.7843,
    "right_finger3_joint1": 0.7914, "right_finger3_joint2": 0.0952, "right_finger3_joint3": 0.9488, "right_finger3_joint4": 0.7420,
    "right_finger4_joint1": 0.6879, "right_finger4_joint2": 0.0717, "right_finger4_joint3": 0.9765, "right_finger4_joint4": 0.7869,
    "right_finger5_joint1": 0.6064, "right_finger5_joint2": 0.0793, "right_finger5_joint3": 0.9114, "right_finger5_joint4": 0.7595,
}
# Box center in the (unrotated) wrist frame at that moment; the box long axis is
# perpendicular to the fingers (box yaw = wrist yaw + 90 deg).
PREGRASP_BOX_IN_WRIST = (0.053, -0.0073, -0.0551)


def reset_pregrasp(
    env: ManagerBasedRlEnv,
    env_ids: torch.Tensor,
    prob: float = 0.4,
    open_blend: float = 0.5,
    inair_prob: float = 0.0,
    inair_height: float = 0.10,
    inair_open_blend: float = 0.15,
    hand_start: tuple[float, float, float] = (-0.05, 0.0, 0.20),
    xy_range: tuple[tuple[float, float], tuple[float, float]] = ((-0.06, 0.08), (-0.08, 0.08)),
) -> None:
    """Start a fraction of episodes with the hand already around the box.

    Box: random xy / yaw, resting on the table. Wrist: rotated so the fingers are
    perpendicular to the box long axis and placed at the captured grasp offset.
    Fingers: the captured grasp pose blended ``open_blend`` toward the open pose,
    leaving clearance for size DR; the policy still has to close and lift.
    """
    if env_ids is None or len(env_ids) == 0:
        return
    dev = env.device
    u = torch.rand(len(env_ids), device=dev)
    # u < inair_prob: box already held in the air (reverse curriculum, v6b);
    # inair_prob <= u < inair_prob + prob: hand around the box on the table.
    pick = u < inair_prob + prob
    sel = env_ids[pick]
    inair = (u[pick] < inair_prob)
    n = len(sel)
    if n == 0:
        return
    robot, box = env.scene["robot"], env.scene["lunchbox"]
    origins = env.scene.env_origins[sel]

    (x0, x1), (y0, y1) = xy_range
    bx = origins[:, 0] + torch.empty(n, device=dev).uniform_(x0, x1)
    by = origins[:, 1] + torch.empty(n, device=dev).uniform_(y0, y1)
    # Use each env's randomized box size: rest the box on the table and keep the
    # captured palm-to-box-top clearance (size DR otherwise causes penetration).
    half = env.sim.model.geom_size[sel, box.indexing.geom_ids[0]]  # (n, 3) half sizes
    bz = half[:, 2] + 0.0005 + inair.float() * inair_height
    theta = torch.empty(n, device=dev).uniform_(-math.pi, math.pi)
    box_state = torch.zeros(n, 13, device=dev)
    box_state[:, 0], box_state[:, 1], box_state[:, 2] = bx, by, bz
    box_state[:, 3], box_state[:, 6] = torch.cos(theta / 2), torch.sin(theta / 2)
    box.write_root_state_to_sim(box_state, env_ids=sel)

    # Wrist yaw so the fingers cross the box; the box is 180-deg symmetric, so keep |psi| <= pi/2.
    psi = torch.remainder(theta - math.pi / 2 + math.pi / 2, math.pi) - math.pi / 2
    cx, cy, cz = PREGRASP_BOX_IN_WRIST
    c, s_ = torch.cos(psi), torch.sin(psi)
    wx = bx - (c * cx - s_ * cy)
    wy = by - (s_ * cx + c * cy)
    wz = bz + half[:, 2] + (-cz - REST_HEIGHT)  # box top + captured palm clearance
    wrist_ids, _ = robot.find_joints(("wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"), preserve_order=True)
    wrist_pos = torch.stack(
        [wx - origins[:, 0] - hand_start[0], wy - origins[:, 1] - hand_start[1], wz - hand_start[2],
         torch.zeros_like(psi), torch.zeros_like(psi), psi], dim=-1)
    robot.write_joint_state_to_sim(wrist_pos, torch.zeros_like(wrist_pos), joint_ids=wrist_ids, env_ids=sel)

    names = tuple(PREGRASP_FINGER_POS)
    finger_ids, _ = robot.find_joints(names, preserve_order=True)
    grasp = torch.tensor([PREGRASP_FINGER_POS[k] for k in names], device=dev).expand(n, -1)
    open_pose = robot.data.default_joint_pos[sel][:, finger_ids]
    blend = torch.where(inair, torch.full((n,), inair_open_blend, device=dev), torch.full((n,), open_blend, device=dev)).unsqueeze(-1)
    finger_pos = grasp + blend * (open_pose - grasp)
    robot.write_joint_state_to_sim(finger_pos, torch.zeros_like(finger_pos), joint_ids=finger_ids, env_ids=sel)


# ----------------------------------------------------------------------------- v5 shaping

TIP_SITES = tuple(f"right_finger{k}_tip" for k in range(1, 6))


def fingertip_box_distance(env: ManagerBasedRlEnv) -> torch.Tensor:
    """(N, 5) distance from each fingertip site to the (randomized-size) box surface."""
    robot, box = env.scene["robot"], env.scene["lunchbox"]
    cache = env.__dict__.setdefault("_lunchbox_tip_ids", {})
    if "ids" not in cache:
        ids, _ = robot.find_sites(TIP_SITES, preserve_order=True)
        cache["ids"] = ids
    tips = robot.data.site_pos_w[:, cache["ids"]]  # (N, 5, 3)
    rel = tips - box.data.root_link_pos_w.unsqueeze(1)
    q = box.data.root_link_quat_w.unsqueeze(1).expand(-1, rel.shape[1], -1)
    local = quat_apply_inverse(q.reshape(-1, 4), rel.reshape(-1, 3)).reshape(rel.shape)
    half = env.sim.model.geom_size[:, box.indexing.geom_ids[0]].unsqueeze(1)  # (N, 1, 3)
    outside = (local.abs() - half).clamp(min=0.0)
    return torch.linalg.norm(outside, dim=-1)


def fingertip_proximity_reward(env: ManagerBasedRlEnv, std: float = 0.02) -> torch.Tensor:
    """Continuous fingertip-to-box shaping (thumb counts double), in [0, 1]."""
    prox = 1.0 - torch.tanh(fingertip_box_distance(env) / std)
    return (2.0 * prox[:, 0] + prox[:, 1:].sum(dim=-1)) / 6.0


# ----------------------------------------------------------------------------- M2: place target + transport

def mark_place_target_stale(env: ManagerBasedRlEnv, env_ids: torch.Tensor | None) -> None:
    """Reset event: the target is re-sampled lazily from the post-reset box pose.

    Reading the box pose inside a reset event can return pre-forward values, so
    sampling happens on first use after the next physics step (get_place_target).
    """
    n = env.num_envs
    if "_place_target" not in env.__dict__:
        env._place_target = torch.zeros(n, 3, device=env.device)
        env._place_target_stale = torch.ones(n, dtype=torch.bool, device=env.device)
    if env_ids is None:
        env._place_target_stale[:] = True
    else:
        env._place_target_stale[env_ids] = True


def get_place_target(env: ManagerBasedRlEnv, dist_range=(0.10, 0.25), bound: float = 0.28) -> torch.Tensor:
    """(N, 3) world-frame place target on the table (z = box rest height)."""
    if "_place_target" not in env.__dict__:
        mark_place_target_stale(env, None)
    stale = env._place_target_stale
    if stale.any():
        ids = stale.nonzero(as_tuple=False).squeeze(-1)
        m = len(ids)
        origins = env.scene.env_origins[ids]
        box_xy = env.scene["lunchbox"].data.root_link_pos_w[ids, :2]
        rel_box = box_xy - origins[:, :2]
        target = torch.zeros(m, 2, device=env.device)
        todo = torch.ones(m, dtype=torch.bool, device=env.device)
        for _ in range(16):  # rejection sampling: keep targets reachable and on the table
            d = torch.empty(m, device=env.device).uniform_(*dist_range)
            a = torch.empty(m, device=env.device).uniform_(-math.pi, math.pi)
            cand = rel_box + torch.stack([d * torch.cos(a), d * torch.sin(a)], dim=-1)
            ok = (cand.abs() <= bound).all(dim=-1) & todo
            target[ok] = cand[ok]
            todo &= ~ok
            if not todo.any():
                break
        if todo.any():  # fallback: point toward the env centre at the minimum distance
            back = -rel_box[todo] / rel_box[todo].norm(dim=-1, keepdim=True).clamp_min(1e-6)
            target[todo] = rel_box[todo] + dist_range[0] * back
        env._place_target[ids, :2] = target + origins[:, :2]
        env._place_target[ids, 2] = REST_HEIGHT
        stale[ids] = False
    return env._place_target


def box_to_target_xy(env: ManagerBasedRlEnv) -> torch.Tensor:
    return get_place_target(env)[:, :2] - env.scene["lunchbox"].data.root_link_pos_w[:, :2]


def target_pos_in_grasp_frame(env: ManagerBasedRlEnv, robot_cfg: SceneEntityCfg = _ROBOT) -> torch.Tensor:
    pos, quat = _grasp_site(env, robot_cfg)
    above = get_place_target(env).clone()
    above[:, 2] += 0.10  # carry height
    return quat_apply_inverse(quat, above - pos)


def box_to_target_obs(env: ManagerBasedRlEnv) -> torch.Tensor:
    return box_to_target_xy(env)


def _carrying(env: ManagerBasedRlEnv, min_height: float = 0.03) -> torch.Tensor:
    return (box_height(env) > min_height) & is_grasped(env)


def transport_reward(env: ManagerBasedRlEnv, std: float = 0.10) -> torch.Tensor:
    """Grasped and lifted: closer to the target (horizontally) is better."""
    d = torch.linalg.norm(box_to_target_xy(env), dim=-1)
    return (1.0 - torch.tanh(d / std)) * _carrying(env).float()


def box_tilt_deg(env: ManagerBasedRlEnv, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    """Angle between the box's own z axis and world vertical, in degrees."""
    q = env.scene[box_cfg.name].data.root_link_quat_w
    zax = quat_apply(q, torch.tensor([0.0, 0.0, 1.0], device=q.device).expand(q.shape[0], 3))
    return torch.rad2deg(torch.acos(zax[:, 2].clamp(-1.0, 1.0)))


def box_upright_reward(env: ManagerBasedRlEnv, std_deg: float = 10.0) -> torch.Tensor:
    """M2b: while carrying, keep the box level: exp(-(tilt/std)^2)."""
    return torch.exp(-(box_tilt_deg(env) / std_deg) ** 2) * _carrying(env).float()


def arrive_reward(env: ManagerBasedRlEnv, tol: float = 0.02, max_speed: float = 0.05,
                  max_tilt_deg: float | None = None) -> torch.Tensor:
    """Held in the carry band, within ``tol`` of the target, and nearly still
    (and, if ``max_tilt_deg`` is set, nearly level)."""
    h = box_height(env)
    d = torch.linalg.norm(box_to_target_xy(env), dim=-1)
    v = torch.linalg.norm(env.scene["lunchbox"].data.root_link_lin_vel_w, dim=-1)
    ok = (h > 0.08) & (h < 0.20) & is_grasped(env) & (d < tol) & (v < max_speed)
    if max_tilt_deg is not None:
        ok &= box_tilt_deg(env) < max_tilt_deg
    return ok.float()


def box_ang_vel_penalty(env: ManagerBasedRlEnv) -> torch.Tensor:
    w = env.scene["lunchbox"].data.root_link_ang_vel_w
    return w.pow(2).sum(dim=-1) * _carrying(env).float()
