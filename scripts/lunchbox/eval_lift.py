"""Evaluate a Dex-Lunchbox-Lift-Wuji2 checkpoint (M1: grasp and lift/hold).

One episode per env (auto-reset off; ended envs are frozen and excluded).
Success: box grasped (thumb + >=2 fingers) and 8-20 cm above rest, held
continuously for 2 s. Also reports drops (box lifted >3 cm then back on the
table or out of bounds), time to first lift, action jerk, and hand-table contact.

Usage:
  python scripts/lunchbox/eval_lift.py --checkpoint <model.pt> [--condition nominal|train_dr]
      [--num-envs 1024] [--seed 0] [--out-root eval/lunchbox_m1] [--name NAME]
      [--set box_friction=0.5 | box_mass=0.25 | box_size=1.15]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper

HOLD_STEPS = 100  # 2 s at 50 Hz
LIFT_H, DROP_FROM, DROP_TO = 0.08, 0.03, 0.01


def build_cfg(args):
    v = task.VARIANTS[args.variant]
    cfg = task.lunchbox_lift_env_cfg(play=(args.condition == "nominal"), **v["env"])
    cfg.scene.num_envs = args.num_envs
    cfg.seed = args.seed
    cfg.auto_reset = False
    cfg.events.pop("reset_pregrasp", None)  # always evaluate from the standard start
    if args.episode_s is not None:
        cfg.episode_length_s = args.episode_s
    for item in args.set or []:
        key, val = item.split("=")
        val = float(val)
        if key == "box_friction":
            cfg.events["box_friction"].params["ranges"] = (val, val)
        elif key == "box_mass":  # absolute kg -> pseudo_inertia alpha (nominal 150 g)
            a = math.log(val / 0.15) / 2
            cfg.events["box_mass"].params["alpha_range"] = (a, a)
        elif key == "box_size":
            cfg.events["box_size"].params["ranges"] = (val, val)
        else:
            raise ValueError(f"unknown --set key {key}")
    return cfg


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--variant", default="", help="task variant suffix, e.g. -v5a (see tasks/lunchbox/__init__.py)")
    p.add_argument("--condition", choices=["nominal", "train_dr"], default="nominal")
    p.add_argument("--num-envs", type=int, default=1024)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out-root", default="eval/lunchbox_m1")
    p.add_argument("--name", default=None)
    p.add_argument("--set", action="append", help="pin a DR factor (train_dr only)")
    p.add_argument("--episode-s", type=float, default=None, help="override episode length (s) for comparisons")
    args = p.parse_args()
    if args.set and args.condition != "train_dr":
        raise SystemExit("--set requires --condition train_dr")
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)

    env = ManagerBasedRlEnv(build_cfg(args), device="cuda:0")
    rl_cfg = task.lunchbox_ppo_runner_cfg(**task.VARIANTS[args.variant]["rl"])
    venv = RslRlVecEnvWrapper(env, clip_actions=rl_cfg.clip_actions)
    runner = MjlabOnPolicyRunner(venv, asdict(rl_cfg), device="cuda:0")
    runner.load(args.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
    policy = runner.get_inference_policy(device="cuda:0")

    n, horizon, dt, dev = env.num_envs, int(env.max_episode_length), float(env.step_dt), env.device
    active = torch.ones(n, dtype=torch.bool, device=dev)
    success = torch.zeros_like(active); dropped = torch.zeros_like(active); was_lifted = torch.zeros_like(active)
    out_bounds = torch.zeros_like(active)
    hold_run = torch.zeros(n, dtype=torch.long, device=dev)
    t_first_lift = torch.full((n,), -1, dtype=torch.long, device=dev)
    t_success = torch.full((n,), -1, dtype=torch.long, device=dev)
    max_h = torch.zeros(n, device=dev)
    grasp_steps = torch.zeros(n, device=dev); table_steps = torch.zeros(n, device=dev)
    jerk_sum = torch.zeros(n, device=dev); alive_steps = torch.zeros(n, device=dev)
    wid, _ = env.scene["robot"].find_bodies("wrist_base")
    wspeed_max = torch.zeros(n, device=dev); wspeed_sum = torch.zeros(n, device=dev)
    prev_a = prev_d = None

    obs, _ = venv.reset()
    t0 = time.time()
    with torch.no_grad():
        for t in range(horizon):
            a = policy(obs)
            obs, _, _, _ = venv.step(a)
            env._manual_reset_pending.zero_()  # frozen-after-end, see docstring
            alive = active.clone()
            h = mdp.box_height(env)
            g = mdp.is_grasped(env)
            held = g & (h > LIFT_H) & (h < 0.20)
            hold_run = torch.where(held & alive, hold_run + 1, torch.zeros_like(hold_run))
            newly = (hold_run >= HOLD_STEPS) & ~success & alive
            t_success = torch.where(newly, torch.full_like(t_success, t + 1), t_success)
            success |= newly
            first = (h > LIFT_H) & (t_first_lift < 0) & alive
            t_first_lift = torch.where(first, torch.full_like(t_first_lift, t + 1), t_first_lift)
            max_h = torch.where(alive, torch.maximum(max_h, h), max_h)
            was_lifted |= (h > DROP_FROM) & alive
            dropped |= was_lifted & (h < DROP_TO) & alive & ~success
            grasp_steps += (g & alive).float()
            table_steps += (mdp.contact_found_penalty(env, "hand_table") > 0).float() * alive.float()
            if prev_a is not None:
                d = a - prev_a
                if prev_d is not None:
                    jerk_sum += torch.where(alive, (d - prev_d).pow(2).mean(-1).sqrt(), torch.zeros(n, device=dev))
                prev_d = d
            prev_a = a
            alive_steps += alive.float()
            ws = torch.linalg.norm(env.scene["robot"].data.body_link_lin_vel_w[:, wid[0]], dim=-1)
            wspeed_max = torch.where(alive, torch.maximum(wspeed_max, ws), wspeed_max)
            wspeed_sum += ws * alive.float()
            ob = mdp.box_out_of_bounds(env) & alive
            out_bounds |= ob
            active &= ~ob
    wall = time.time() - t0
    env.close()

    S = lambda x: x.float().cpu().numpy()
    succ, drop, ob = S(success), S(dropped | out_bounds), S(out_bounds)
    al = np.maximum(S(alive_steps), 1)
    summary = dict(
        success_rate=float(succ.mean()), success_ci95=float(1.96 * math.sqrt(succ.mean() * (1 - succ.mean()) / n)),
        drop_rate=float(drop.mean()), out_of_bounds_rate=float(ob.mean()),
        lifted_rate=float((S(t_first_lift) > 0).mean()),
        time_to_lift_s_median=float(np.median(S(t_first_lift)[S(t_first_lift) > 0]) * dt) if (S(t_first_lift) > 0).any() else None,
        time_to_success_s_median=float(np.median(S(t_success)[succ > 0]) * dt) if succ.any() else None,
        max_height_cm_mean=float(S(max_h).mean() * 100),
        grasp_time_frac=float((S(grasp_steps) / al).mean()),
        hand_table_contact_frac=float((S(table_steps) / al).mean()),
        action_jerk_rms=float((S(jerk_sum) / al).mean()),
        wrist_speed_max_mps_median=float(np.median(S(wspeed_max))),
        wrist_speed_mean_mps=float((S(wspeed_sum) / al).mean()),
        episode_s=horizon * dt, wall_s=round(wall, 1),
    )
    name = args.name or f"{Path(args.checkpoint).parent.name}_{Path(args.checkpoint).stem}__{args.condition}" + \
        ("".join(f"__{s.replace('=', '-')}" for s in (args.set or []))) + f"__s{args.seed}"
    out = Path(args.out_root) / name
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    (out / "config.json").write_text(json.dumps(vars(args), indent=2))
    with open(out / "episodes.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["env", "success", "dropped", "out_of_bounds", "t_first_lift_s", "t_success_s", "max_height_cm"])
        for i in range(n):
            w.writerow([i, int(succ[i]), int(drop[i]), int(ob[i]), round(float(S(t_first_lift)[i]) * dt, 2),
                        round(float(S(t_success)[i]) * dt, 2), round(float(S(max_h)[i]) * 100, 2)])
    print(json.dumps(dict(out=str(out), **summary), indent=2))


if __name__ == "__main__":
    main()
