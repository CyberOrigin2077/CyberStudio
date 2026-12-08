"""MDP terms for the bimanual carton-unbox task (phaseU_unbox_plan.md).

Entities: "right", "left" (floating Wuji Hand 2), "carton" (free body + 4 flap hinges), "table".
Flap angle q: 0 closed, + opening outward. REWARD TERMS HERE ARE A FIRST DRAFT: they must pass the U2 audit
(scripted orderings + counterfactuals) before any training run.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import torch
from mjlab.utils.lab_api.math import matrix_from_quat, quat_apply_inverse, quat_from_euler_xyz

from dex_supermimic.assets.unbox_scene import CARTON_H, FLAP_NAMES, FLAP_REST_MAJOR

if TYPE_CHECKING:
    from mjlab.envs import ManagerBasedRlEnv

MAJORS = (0, 1)  # index into FLAP_NAMES
MINORS = (2, 3)
OPEN_ANGLE = 2.0  # rad (~115 deg) counts as "open": placeholder until the user fixes the criterion (plan U §6.1)


def _flap_ids(env) -> list[int]:
    c = env.scene["carton"]
    if not hasattr(env, "_flap_jids"):
        ids, names = c.find_joints([n + "_hinge" for n in FLAP_NAMES], preserve_order=True)
        assert names == [n + "_hinge" for n in FLAP_NAMES], names
        env._flap_jids = ids
    return env._flap_jids


def flap_angles(env: ManagerBasedRlEnv) -> torch.Tensor:
    return env.scene["carton"].data.joint_pos[:, _flap_ids(env)]


def flap_vel(env: ManagerBasedRlEnv) -> torch.Tensor:
    return env.scene["carton"].data.joint_vel[:, _flap_ids(env)]


def carton_pos(env: ManagerBasedRlEnv) -> torch.Tensor:
    return env.scene["carton"].data.root_link_pos_w - env.scene.env_origins


def carton_rot6d(env: ManagerBasedRlEnv) -> torch.Tensor:
    return matrix_from_quat(env.scene["carton"].data.root_link_quat_w)[..., :2].reshape(env.num_envs, 6)


def _tips(env, side: str) -> torch.Tensor:
    h = env.scene[side]
    key = f"_tip_ids_{side}"
    if not hasattr(env, key):
        ids, _ = h.find_sites([f"{side}_finger{k}_tip" for k in range(1, 6)], preserve_order=True)
        setattr(env, key, ids)
    return h.data.site_pos_w[:, getattr(env, key)]  # (N, 5, 3)


def _edge(env, name: str) -> torch.Tensor:
    c = env.scene["carton"]
    if not hasattr(env, "_edge_ids"):
        ids, _ = c.find_sites([n + "_edge" for n in FLAP_NAMES], preserve_order=True)
        env._edge_ids = ids
    return c.data.site_pos_w[:, env._edge_ids[FLAP_NAMES.index(name)]]


def tips_rel_carton(env: ManagerBasedRlEnv, side: str) -> torch.Tensor:
    """Fingertip positions in the carton frame (top centre origin), flattened (N, 15)."""
    c = env.scene["carton"]
    top = c.data.root_link_pos_w + 0.0
    top = top + quat_apply_inverse(c.data.root_link_quat_w, torch.zeros_like(top))  # body frame origin = bottom centre
    rel = _tips(env, side) - c.data.root_link_pos_w.unsqueeze(1)
    q = c.data.root_link_quat_w.unsqueeze(1).expand(-1, 5, -1)
    rel = quat_apply_inverse(q.reshape(-1, 4), rel.reshape(-1, 3)).reshape(env.num_envs, 5, 3)
    rel[..., 2] -= CARTON_H
    return rel.reshape(env.num_envs, 15)


# ----------------------------------------------------------------------------- rewards (draft, audit in U2)


def reach_flap_edge(env: ManagerBasedRlEnv, side: str, flap: str, std: float = 0.05) -> torch.Tensor:
    """exp(-d/std), d = closest fingertip to the flap's free edge. Off once that flap is open."""
    d = torch.linalg.norm(_tips(env, side) - _edge(env, flap).unsqueeze(1), dim=-1).min(dim=1).values
    open_ = flap_angles(env)[:, FLAP_NAMES.index(flap)] >= OPEN_ANGLE
    return torch.exp(-d / std) * (~open_)


def majors_open_progress(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Mostly the LESS open major (so opening one only is worth less), plus a little of the mean."""
    q = (flap_angles(env)[:, list(MAJORS)] / OPEN_ANGLE).clamp(0, 1)
    return 0.7 * q.min(dim=1).values + 0.3 * q.mean(dim=1)


def minors_open_progress(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Same for the minors, paid only once both majors are past vertical (minors are trapped before that)."""
    a = flap_angles(env)
    gate = (a[:, list(MAJORS)] >= math.pi / 2).all(dim=1)
    q = (a[:, list(MINORS)] / OPEN_ANGLE).clamp(0, 1)
    return (0.7 * q.min(dim=1).values + 0.3 * q.mean(dim=1)) * gate


def all_open(env: ManagerBasedRlEnv) -> torch.Tensor:
    return (flap_angles(env) >= OPEN_ANGLE).all(dim=1).float()


def carton_disp_penalty(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Horizontal displacement from the reset position (m)."""
    return torch.linalg.norm((carton_pos(env) - env._carton_start)[:, :2], dim=-1)


def carton_disp_cost(env: ManagerBasedRlEnv, free: float = 0.03, extra: float = 4.0) -> torch.Tensor:
    """Audit fix 1 (2026-12-08): displacement d plus extra * (d - free) beyond 3 cm."""
    d = carton_disp_penalty(env)
    return d + extra * (d - free).clamp(min=0)


def carton_tipped_event(env: ManagerBasedRlEnv, max_tilt: float = 0.5) -> torch.Tensor:
    """Audit fix 3: 1 on the step the carton tips (that step terminates)."""
    return carton_tipped(env, max_tilt).float()


def carton_tilt(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Tilt of the carton's z axis from vertical (rad)."""
    z = matrix_from_quat(env.scene["carton"].data.root_link_quat_w)[..., 2, 2]
    return torch.acos(z.clamp(-1, 1))


def carton_tipped(env: ManagerBasedRlEnv, max_tilt: float = 0.5) -> torch.Tensor:
    return carton_tilt(env) > max_tilt


def carton_out(env: ManagerBasedRlEnv, max_xy: float = 0.15) -> torch.Tensor:
    return carton_disp_penalty(env) > max_xy


# ----------------------------------------------------------------------------- events


def reset_carton(env: ManagerBasedRlEnv, env_ids: torch.Tensor, xy_range: float = 0.02, yaw_range: float = 0.15,
                 major_rest: float = FLAP_REST_MAJOR, major_rest_jitter: float = 0.1):
    """Carton on the table near the origin with small xy / yaw noise, flaps closed, at rest. Records start pos."""
    c = env.scene["carton"]
    n = len(env_ids)
    dev = env.device
    pos = torch.zeros(n, 3, device=dev)
    pos[:, :2] = (torch.rand(n, 2, device=dev) * 2 - 1) * xy_range
    pos[:, 2] = 0.001
    yaw = (torch.rand(n, device=dev) * 2 - 1) * yaw_range
    quat = quat_from_euler_xyz(torch.zeros_like(yaw), torch.zeros_like(yaw), yaw)
    root = torch.zeros(n, 13, device=dev)
    root[:, :3] = pos + env.scene.env_origins[env_ids]
    root[:, 3:7] = quat
    c.write_root_state_to_sim(root, env_ids=env_ids)
    ids = _flap_ids(env)
    q = torch.zeros(n, len(ids), device=dev)
    q[:, list(MAJORS)] = major_rest + (torch.rand(n, 2, device=dev) * 2 - 1) * major_rest_jitter
    c.write_joint_state_to_sim(q, torch.zeros(n, len(ids), device=dev),
                               joint_ids=ids, env_ids=env_ids)
    if not hasattr(env, "_carton_start"):
        env._carton_start = torch.zeros(env.num_envs, 3, device=dev)
    env._carton_start[env_ids] = pos
