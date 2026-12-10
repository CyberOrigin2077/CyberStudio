"""Reward audit: do scripted behaviors get the rewards we intend?

Runs ground-truth scripted controllers in the training env and reports the
per-term episode reward sums. A sound reward must rank a successful grasp-and-
lift clearly above hovering, thumb-only touching, or grasping without lifting.

Behaviors:
  success      rotate across the box -> descend -> close fingers -> lift 10 cm -> hold
  hover        go above the box and stay there (no contact)
  thumb_only   descend next to the box but keep the fingers open
  grasp_nolift descend -> close fingers -> never lift

Usage: python scripts/lunchbox/reward_audit.py [--num-envs 256] [--dr]
"""

from __future__ import annotations

import argparse
import math

import torch
from mjlab.envs import ManagerBasedRlEnv

import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

HAND_START = (-0.05, 0.0, 0.20)
CLOSED = {**{f"right_finger{f}_joint1": 1.1 for f in range(2, 6)}, **{f"right_finger{f}_joint3": 1.3 for f in range(2, 6)},
          **{f"right_finger{f}_joint4": 0.9 for f in range(2, 6)}, **{f"right_finger{f}_joint2": 0.0 for f in range(2, 6)},
          "right_finger1_joint1": 1.0, "right_finger1_joint2": -0.4, "right_finger1_joint3": 0.9, "right_finger1_joint4": 0.8}


def run(behavior: str, num_envs: int, dr: bool, variant: str = "", seed: int = 0):
    torch.manual_seed(seed)
    cfg = task.lunchbox_lift_env_cfg(play=not dr, **task.VARIANTS[variant]["env"])
    cfg.scene.num_envs = num_envs
    cfg.auto_reset = False
    cfg.events.pop("reset_pregrasp", None)
    env = ManagerBasedRlEnv(cfg, device="cuda:0")
    env.reset()
    dev, n = env.device, env.num_envs
    robot, box = env.scene["robot"], env.scene["lunchbox"]
    wterm, fterm = env.action_manager._terms["wrist"], env.action_manager._terms["fingers"]
    nw = wterm.action_dim
    wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
    fids, _ = robot.find_joints(tuple(fterm._target_names), preserve_order=True)
    wscale = torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)
    open_pose = robot.data.default_joint_pos[:, fids]
    closed = torch.tensor([CLOSED[k.split("/")[-1]] for k in fterm._target_names], device=dev).expand(n, -1)
    origins = env.scene.env_origins
    # plan from the initial box pose (ground truth)
    bq = box.data.root_link_quat_w
    theta = 2 * torch.atan2(bq[:, 3], bq[:, 0])
    psi = torch.remainder(theta, math.pi) - math.pi / 2
    cx, cy, cz = mdp.PREGRASP_BOX_IN_WRIST
    bpos = box.data.root_link_pos_w
    c, s = torch.cos(psi), torch.sin(psi)
    gx = bpos[:, 0] - (c * cx - s * cy) - origins[:, 0] - HAND_START[0]
    gy = bpos[:, 1] - (s * cx + c * cy) - origins[:, 1] - HAND_START[1]
    gz_grasp = bpos[:, 2] - cz - HAND_START[2]
    dt = env.step_dt
    steps = int(env.max_episode_length)
    for t in range(steps):
        time = t * dt
        q = robot.data.joint_pos[:, wids]
        tgt = torch.zeros(n, 6, device=dev)
        tgt[:, 0], tgt[:, 1], tgt[:, 5] = gx, gy, psi
        if behavior == "hover":
            tgt[:, 2] = gz_grasp + 0.08
        elif time < 2.0:
            tgt[:, 2] = gz_grasp + 0.06
        elif time < 3.0 or behavior in ("thumb_only", "grasp_nolift") or time < 4.0:
            tgt[:, 2] = gz_grasp
        else:  # success: lift 10 cm
            tgt[:, 2] = gz_grasp + 0.10
        a_w = ((tgt - q) / wscale).clamp(-1, 1)
        close_frac = 0.0
        if behavior in ("success", "grasp_nolift"):
            close_frac = min(max((time - 3.0) / 1.0, 0.0), 1.0)
        if fterm.action_dim == len(fids) + 1:  # synergy: [closure, residuals]
            a_f = torch.zeros(n, fterm.action_dim, device=dev)
            a_f[:, 0] = 2.0 * close_frac - 1.0
        else:
            f_tgt = open_pose + close_frac * (closed - open_pose)
            a_f = ((f_tgt - open_pose) / 2.0).clamp(-1, 1)
        env.step(torch.cat([a_w, a_f], dim=-1))
        env._manual_reset_pending.zero_()
    sums = {k: float(v.mean()) for k, v in env.reward_manager._episode_sums.items()}
    h = mdp.box_height(env)
    lifted = float(((h > 0.08) & (h < 0.20) & mdp.is_grasped(env)).float().mean())
    env.close()
    return sums, lifted


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--num-envs", type=int, default=256)
    p.add_argument("--dr", action="store_true", help="use training DR instead of nominal")
    p.add_argument("--variant", default="")
    args = p.parse_args()
    rows = {}
    for b in ("success", "hover", "thumb_only", "grasp_nolift"):
        rows[b] = run(b, args.num_envs, args.dr, args.variant)
    terms = list(rows["success"][0])
    print("behavior      " + " ".join(f"{t[:11]:>11}" for t in terms) + "       TOTAL  held_at_end")
    for b, (sums, lifted) in rows.items():
        print(f"{b:13} " + " ".join(f"{sums[t]:11.3f}" for t in terms) + f" {sum(sums.values()):11.3f}  {lifted:.0%}")


if __name__ == "__main__":
    main()
