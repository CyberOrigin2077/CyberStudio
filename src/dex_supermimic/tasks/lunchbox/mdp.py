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


# M3f: finger pose of a real held grasp (reward_audit_m3 g_hover30 at 10 s, nominal, 36 held envs, mean; 2026-12-08)
HELD_FINGER_POS = {
    "right_finger1_joint1": 0.199,
    "right_finger1_joint2": -0.539,
    "right_finger1_joint3": 0.513,
    "right_finger1_joint4": 0.792,
    "right_finger2_joint1": 0.878,
    "right_finger2_joint2": 0.011,
    "right_finger2_joint3": 1.053,
    "right_finger2_joint4": 0.766,
    "right_finger3_joint1": 0.906,
    "right_finger3_joint2": 0.005,
    "right_finger3_joint3": 1.06,
    "right_finger3_joint4": 0.786,
    "right_finger4_joint1": 0.834,
    "right_finger4_joint2": 0.132,
    "right_finger4_joint3": 0.982,
    "right_finger4_joint4": 0.766,
    "right_finger5_joint1": 0.951,
    "right_finger5_joint2": 0.389,
    "right_finger5_joint3": 0.914,
    "right_finger5_joint4": 0.719,
}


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
    inair_height_range: tuple[float, float] | None = None,
    inair_over_target: bool = False,
    over_target_offset: float = 0.02,
    held_squeeze: float = 0.35,  # M3f check: 0 -> 85% held under DR, 0.25 -> 94.5%, 0.35 -> 97.3% (tilt 8 deg), 0.5 -> tilt 11-15 deg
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
    if inair_over_target:  # M3f: clear last episode's target override for the envs being reset
        if "_target_override_on" not in env.__dict__:
            env._target_override_on = torch.zeros(env.num_envs, dtype=torch.bool, device=dev)
            env._target_override_xy = torch.zeros(env.num_envs, 2, device=dev)
        env._target_override_on[env_ids] = False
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
    if inair_height_range is not None:  # M3f: random held height
        hgt = torch.empty(n, device=dev).uniform_(*inair_height_range)
    else:
        hgt = torch.full((n,), inair_height, device=dev)
    bz = half[:, 2] + 0.0005 + inair.float() * hgt
    if inair_over_target and inair.any():  # M3f: place target right below the held box (0..offset away)
        ids_o = sel[inair]; m = len(ids_o)
        r = torch.rand(m, device=dev).sqrt() * over_target_offset; ang = torch.rand(m, device=dev) * 2 * math.pi
        env._target_override_xy[ids_o, 0] = bx[inair] + r * torch.cos(ang)
        env._target_override_xy[ids_o, 1] = by[inair] + r * torch.sin(ang)
        env._target_override_on[ids_o] = True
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
    if inair_over_target:  # M3f: held starts use the captured held pose (the pregrasp pose let the box fall at once)
        held = torch.tensor([HELD_FINGER_POS[k] for k in names], device=dev).expand(n, -1)
        held = held + held_squeeze * (held - grasp)  # squeeze past the held pose (narrow / slippery boxes under DR)
        finger_pos = torch.where(inair.unsqueeze(-1), held, finger_pos)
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
        if "_target_override_on" in env.__dict__:  # M3f: episodes that start held over the target
            on = env._target_override_on[ids]
            env._place_target[ids[on], :2] = env._target_override_xy[ids[on]]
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


# ----------------------------------------------------------------------------- M3: full pick-and-place by RL
# phaseG_M3_plan.md. Stages (per step, with two per-episode latches):
#   0 none
#   1 carrying: grasped, box > 3 cm above the table                 -> transport shaping
#   2 over target: ever lifted, grasped, box within 3 cm of target   -> lower the box
#   3 placed: ever lifted, lowest corner < 3 mm, < 3 cm, tilt < 10  -> open the hand / move away
#   4 done: placed, no finger contact, grasp site >= 5 cm, box still -> top reward every step
# "ever lifted" stops drag-to-target from counting as a place.

PLACE_TOL = 0.03
OVER_TOL = 0.03  # = PLACE_TOL: no reward cliff while lowering 2-3 cm off (audit 2026-12-07)
PLACE_GAP = 0.003
PLACE_TILT = 10.0


def box_lowest_corner_z(env: ManagerBasedRlEnv, box_cfg: SceneEntityCfg = _BOX) -> torch.Tensor:
    """Height of the lowest box corner above the table top (handles tilted boxes)."""
    box = env.scene[box_cfg.name]
    half = env.sim.model.geom_size[:, box.indexing.geom_ids[0]]  # (N, 3)
    cache = env.__dict__.setdefault("_lunchbox_corner_signs", {})
    if "s" not in cache:
        cache["s"] = torch.tensor([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)],
                                  device=env.device, dtype=half.dtype)
    q = box.data.root_link_quat_w[:, None].expand(-1, 8, 4)
    cw = quat_apply(q.reshape(-1, 4), (cache["s"][None] * half[:, None]).reshape(-1, 3)).reshape(-1, 8, 3)
    return box.data.root_link_pos_w[:, 2] + cw[..., 2].min(dim=-1).values


def place_state(env: ManagerBasedRlEnv) -> dict:
    """Stage and helper quantities, computed once per env step and cached."""
    st = env.__dict__.get("_place_state")
    if st is not None and st["step"] == env.common_step_counter:
        return st
    n, dev = env.num_envs, env.device
    if "_ever_lifted" not in env.__dict__:
        env._ever_lifted = torch.zeros(n, dtype=torch.bool, device=dev)
        env._ever_placed = torch.zeros(n, dtype=torch.bool, device=dev)
    new_ep = env.episode_length_buf <= 1
    env._ever_lifted &= ~new_ep
    env._ever_placed &= ~new_ep
    box = env.scene["lunchbox"]
    grasped = is_grasped(env)
    h = box_height(env)
    d = torch.linalg.norm(box_to_target_xy(env), dim=-1)
    tilt = box_tilt_deg(env)
    gap = box_lowest_corner_z(env)
    contacts = finger_contacts(env)
    gp, _ = _grasp_site(env, _ROBOT)
    away = torch.linalg.norm(gp - box.data.root_link_pos_w, dim=-1)
    speed = torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1)
    env._ever_lifted |= grasped & (h > 0.03)
    if "_max_lift" not in env.__dict__:
        env._max_lift = torch.zeros(n, device=dev)
    env._max_lift = torch.where(new_ep, torch.zeros_like(h), env._max_lift)
    env._max_lift = torch.maximum(env._max_lift, torch.where(grasped, h, torch.zeros_like(h)))
    carrying = grasped & (h > 0.03)
    over = env._ever_lifted & grasped & (d < OVER_TOL)
    placed = env._ever_lifted & (gap < PLACE_GAP) & (d < PLACE_TOL) & (tilt < PLACE_TILT)
    env._ever_placed |= placed
    done = placed & ~contacts.any(dim=-1) & (away >= 0.05) & (speed < 0.02)
    stage = torch.zeros(n, dtype=torch.long, device=dev)
    stage[carrying] = 1
    stage[over] = 2
    stage[placed] = 3
    stage[done] = 4
    st = dict(step=env.common_step_counter, stage=stage, h=h, d=d, tilt=tilt, gap=gap, contacts=contacts,
              away=away, speed=speed, vz=box.data.root_link_lin_vel_w[:, 2])
    env._place_state = st
    return st


def place_stage(env: ManagerBasedRlEnv) -> torch.Tensor:
    return place_state(env)["stage"]


def place_progress_reward(env: ManagerBasedRlEnv, transport_std: float = 0.10, lower_from: float = 0.10,
                          level_std_deg: float | None = None, carry_height: float | None = None,
                          require_height: float | None = None, gate_height: float | None = None,
                          over_base: float = 2.0, over_top: float = 3.0, lower_rel: bool = False,
                          over_max_tilt: float | None = None) -> torch.Tensor:
    """Staged, monotone progress: every later stage pays more than any earlier one.
    1 carrying: 1 + closeness to the target            in [1, 2]
    2 over target: 2 + how far it has been lowered     in [2, 3]
    3 placed: 4 + fingers off (0.5) + hand away (0.5)  in [4, 5]
    4 done: 6"""
    s = place_state(env)
    st = s["stage"]
    if gate_height is not None:  # M3d: stages 2-4 only count once the box has been lifted gate_height this episode
        st = torch.where((st >= 2) & (env._max_lift < gate_height), torch.ones_like(st), st)
    if over_max_tilt is not None:  # M3e: a tilted box over the target only pays as carrying
        st = torch.where((st == 2) & (s["tilt"] > over_max_tilt), torch.ones_like(st), st)
    r = torch.zeros(env.num_envs, device=env.device)
    close = 1.0 - torch.tanh(s["d"] / transport_std)
    if carry_height is None:
        r = torch.where(st == 1, 1.0 + close, r)
    else:  # M3c: full carry reward only once the box is carry_height above the table
        hf = (s["h"] / carry_height).clamp(0.0, 1.0)
        r = torch.where(st == 1, 1.0 + 0.5 * hf + 0.5 * hf * close, r)
    if lower_rel:  # M3e: lowering measured from the highest lift of this episode (pays from any height)
        top = torch.clamp(env._max_lift, min=gate_height or lower_from)
        lowered = 1.0 - (s["h"] / top).clamp(0.0, 1.0)
    else:
        lowered = 1.0 - (s["h"] / lower_from).clamp(0.0, 1.0)
    if level_std_deg is not None:  # M3-c: lowering only pays if the box is level (lb-m3 1000-iter check)
        lowered = lowered * torch.exp(-(s["tilt"] / level_std_deg) ** 2)
    r = torch.where(st == 2, over_base + (over_top - over_base) * lowered, r)  # M3d: over_base 2.2 > carry max 2
    off = 1.0 - s["contacts"].float().mean(dim=-1)
    r = torch.where(st == 3, 4.0 + 0.5 * off + 0.5 * (s["away"] / 0.05).clamp(0.0, 1.0), r)
    r = torch.where(st == 4, torch.full_like(r, 6.0), r)
    if require_height is not None:  # M3c: a place only pays once the box has been carried that high
        # proportional, not a cliff: a place after a low lift pays between stage 2 (2) and the full value
        frac = (env._max_lift / require_height).clamp(0.0, 1.0)
        r = torch.where(st >= 3, 2.0 + (r - 2.0) * frac, r)
    return r


def pre_place_gate(env: ManagerBasedRlEnv) -> torch.Tensor:
    """1 until the box has been placed this episode: grasp-shaping terms stop there."""
    place_state(env)
    return (~env._ever_placed).float()


def gated_reach_box(env: ManagerBasedRlEnv, std: float = 0.1) -> torch.Tensor:
    return reach_box(env, std=std) * pre_place_gate(env)


def gated_fingertip_proximity(env: ManagerBasedRlEnv, std: float = 0.02) -> torch.Tensor:
    return fingertip_proximity_reward(env, std=std) * pre_place_gate(env)


def gated_lift_off(env: ManagerBasedRlEnv, min_height: float = 0.03) -> torch.Tensor:
    """lift_off only before the box is over the target (it must not resist lowering)."""
    s = place_state(env)
    return lift_off_reward(env, min_height) * (s["d"] >= OVER_TOL).float() * pre_place_gate(env)


def height_cap_penalty(env: ManagerBasedRlEnv, cap: float = 0.35, per: float = 0.05) -> torch.Tensor:
    """M3e: a held box above cap costs (h - cap) / per (m3d-a kept lifting to the wrist limit)."""
    return ((box_height(env) - cap) / per).clamp(min=0.0) * is_grasped(env).float()


def held_lift_off(env: ManagerBasedRlEnv, min_height: float = 0.03) -> torch.Tensor:
    """M3d: lift_off paid whenever held clear of the table until the first place (no zeroing over the target,
    which made moving over the target a net loss for m3c2-b)."""
    return lift_off_reward(env, min_height) * pre_place_gate(env)


def place_upright_reward(env: ManagerBasedRlEnv, std_deg: float = 10.0) -> torch.Tensor:
    """Level box while held in the air (carrying or lowering)."""
    s = place_state(env)
    held = is_grasped(env) & (s["gap"] > PLACE_GAP)
    return torch.exp(-(s["tilt"] / std_deg) ** 2) * (held & env._ever_lifted).float()


def drop_impact_penalty(env: ManagerBasedRlEnv, max_vz: float = 0.3) -> torch.Tensor:
    """Box arriving at the table faster than max_vz (dropped from > ~5 mm)."""
    s = place_state(env)
    return ((s["gap"] < 0.01) & (s["vz"] < -max_vz)).float()


def post_place_disturb_penalty(env: ManagerBasedRlEnv, max_speed: float = 0.05) -> torch.Tensor:
    """After the box was placed, any knock that moves it (or lifts it again)."""
    s = place_state(env)
    return (env._ever_placed & ((s["speed"] > max_speed) | (s["gap"] > 0.01))).float()



# ----------------------------------------------------------------------------- M3c: gentle (phaseG_M3c_gentle_plan.md)

def gentle_fingertip_proximity(env: ManagerBasedRlEnv, std: float = 0.02) -> torch.Tensor:
    """Half mean-of-tips, half worst tip: fingers arrive together instead of one poking first."""
    dist = fingertip_box_distance(env)
    worst = 1.0 - torch.tanh(dist.max(dim=-1).values / std)
    return (0.5 * fingertip_proximity_reward(env, std) + 0.5 * worst) * pre_place_gate(env)


def grasp_push_penalty(env: ManagerBasedRlEnv, ang_scale: float = 0.05) -> torch.Tensor:
    """Box sliding / turning on the table before it has been lifted (fingers pushing it)."""
    s = place_state(env)
    box = env.scene["lunchbox"]
    v = torch.linalg.norm(box.data.root_link_lin_vel_w[:, :2], dim=-1)
    w = torch.linalg.norm(box.data.root_link_ang_vel_w, dim=-1)
    on_table = (s["gap"] < 0.01) & ~env._ever_lifted
    return (v + ang_scale * w) * on_table.float()


def soft_touchdown_penalty(env: ManagerBasedRlEnv, free_vz: float = 0.05, scale: float = 0.05) -> torch.Tensor:
    """Box within 1 cm of the table moving down faster than free_vz: graded, (vz-free)/scale, max 5."""
    s = place_state(env)
    over = ((-s["vz"] - free_vz) / scale).clamp(0.0, 5.0)
    return over * ((s["gap"] < 0.01) & env._ever_lifted).float()


def air_release_penalty(env: ManagerBasedRlEnv, min_gap: float = 0.005) -> torch.Tensor:
    """Box off the table (> min_gap) after a lift but no longer held: it was let go in the air."""
    s = place_state(env)
    return ((s["gap"] > min_gap) & env._ever_lifted & ~is_grasped(env)).float()


def box_speed_penalty(env: ManagerBasedRlEnv, max_speed: float = 0.15, scale: float = 0.05) -> torch.Tensor:
    """Box moving faster than max_speed (slow, careful tempo): graded, max 5."""
    s = place_state(env)
    return ((s["speed"] - max_speed) / scale).clamp(0.0, 5.0)


def ramped(env: ManagerBasedRlEnv, func, ramp_steps: int | None = None, **params) -> torch.Tensor:
    """M3c-b curriculum: penalty `func` scaled from 0 to 1 over the first ramp_steps env steps
    (so a from-scratch policy learns to grasp before the gentleness penalties bite)."""
    v = func(env, **params)
    if ramp_steps:
        v = v * min(env.common_step_counter / ramp_steps, 1.0)
    return v
