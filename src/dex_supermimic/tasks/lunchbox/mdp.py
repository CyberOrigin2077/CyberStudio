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
from mjlab.utils.lab_api.math import matrix_from_quat, quat_apply_inverse, quat_inv, quat_mul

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
