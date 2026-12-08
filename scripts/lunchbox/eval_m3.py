"""M3 evaluation: the policy alone does grasp -> carry -> place -> release -> back off.

Success (same as M2, phaseG_M3_plan.md §2): at some point the box is placed (centre < 3 cm
from the target, tilt < 10 deg, lowest corner < 3 mm), still (< 2 cm/s), no finger touching it,
grasp point >= 5 cm away, held like that for 0.5 s; and still true at the end of the episode
(nothing knocked it afterwards).

Usage: python scripts/lunchbox/eval_m3.py --checkpoint <model.pt> [--variant=-a] [--condition nominal|train_dr]
       [--num-envs 1024] [--seed 0] [--out-root eval/lunchbox_m3] [--name NAME]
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
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper

import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

HOLD_STEPS = 25  # 0.5 s at 50 Hz


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--variant", default="-a")
    p.add_argument("--condition", choices=["nominal", "train_dr"], default="nominal")
    p.add_argument("--num-envs", type=int, default=1024)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out-root", default="eval/lunchbox_m3")
    p.add_argument("--name", default=None)
    p.add_argument("--stochastic", type=int, default=0)  # sample actions like training rollouts (mean + std * noise)
    p.add_argument("--std", type=float, default=None)  # M3g: override the checkpoint's action std (stochastic runs)
    p.add_argument("--start", choices=["standard", "over_target"], default="standard")  # M3f: episodes start held over the target
    a = p.parse_args()
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)

    v = task.PLACE_VARIANTS[a.variant]
    if a.start == "over_target":  # training config (only it has the held start); nominal drops the non-reset DR
        cfg = task.lunchbox_lift_env_cfg(play=False, **v["env"])
        if a.condition == "nominal":
            for k in [k for k, e in cfg.events.items() if e.mode != "reset"]: cfg.events.pop(k)
        cfg.events["reset_pregrasp"].params.update(prob=0.0, inair_prob=1.0)
        cfg.scene.num_envs = a.num_envs; cfg.seed = a.seed; cfg.auto_reset = False
    else:
        cfg = task.lunchbox_lift_env_cfg(play=(a.condition == "nominal"), **v["env"])
        cfg.scene.num_envs = a.num_envs; cfg.seed = a.seed; cfg.auto_reset = False
        cfg.events.pop("reset_pregrasp", None)  # evaluate from the standard start only
    env = ManagerBasedRlEnv(cfg, device="cuda:0")
    rl_cfg = task.lunchbox_ppo_runner_cfg(**v["rl"])
    venv = RslRlVecEnvWrapper(env, clip_actions=rl_cfg.clip_actions)
    runner = MjlabOnPolicyRunner(venv, asdict(rl_cfg), device="cuda:0")
    runner.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
    policy = runner.get_inference_policy(device="cuda:0")
    spar = runner.alg.actor.distribution.std_param
    if a.std is not None:
        with torch.no_grad(): spar.fill_(a.std)
    std_info = dict(std_wrist=[round(float(x), 3) for x in spar.flatten()[:6]], std_fingers_min=round(float(spar.flatten()[6:].min()), 3),
                    std_fingers_max=round(float(spar.flatten()[6:].max()), 3), stochastic=a.stochastic, start=a.start)

    n, dev, dt = env.num_envs, env.device, float(env.step_dt)
    horizon = int(env.max_episode_length)
    max_stage = torch.zeros(n, dtype=torch.long, device=dev)
    t_stage = torch.full((n, 5), -1, dtype=torch.long, device=dev)   # first step each stage was reached
    done_run = torch.zeros(n, dtype=torch.long, device=dev)
    success_t = torch.full((n,), -1, dtype=torch.long, device=dev)
    touch_vz = torch.full((n,), float("nan"), device=dev)            # downward speed when first reaching the table after lifting
    dropped = torch.zeros(n, dtype=torch.bool, device=dev)           # box back on the table away from the target while carrying
    tilt_lower = torch.full((n,), float("nan"), device=dev)          # tilt when first over the target
    out = torch.zeros(n, dtype=torch.bool, device=dev)
    # M3c metrics
    box0 = None
    push_mm = torch.zeros(n, device=dev)                              # box xy travel on the table before the lift
    push_v = torch.zeros(n, device=dev)                               # max box xy speed before the lift
    max_h = torch.zeros(n, device=dev)
    max_speed = torch.zeros(n, device=dev)
    rel_gap = torch.full((n,), float("nan"), device=dev)              # box bottom height when first let go after lifting

    obs, _ = venv.reset()
    t0 = time.time()
    with torch.no_grad():
        for t in range(horizon):
            act = policy(obs)
            if a.stochastic:
                act = act + spar * torch.randn_like(act)
            obs, _, _, _ = venv.step(act.clamp(-1, 1))
            env._manual_reset_pending.zero_()
            s = mdp.place_state(env)
            st = s["stage"]
            for k in range(5):
                t_stage[:, k] = torch.where((st == k) & (t_stage[:, k] < 0), torch.full_like(st, t), t_stage[:, k])
            max_stage = torch.maximum(max_stage, st)
            first_over = (st == 2) & torch.isnan(tilt_lower)
            tilt_lower = torch.where(first_over, s["tilt"], tilt_lower)
            landing = env._ever_lifted & (s["gap"] < 0.003) & torch.isnan(touch_vz)
            touch_vz = torch.where(landing, -s["vz"], touch_vz)
            dropped |= env._ever_lifted & (s["gap"] < 0.003) & (s["d"] >= mdp.PLACE_TOL) & ~env._ever_placed
            out |= mdp.box_out_of_bounds(env)
            bp = env.scene["lunchbox"].data.root_link_pos_w
            if box0 is None:
                box0 = bp[:, :2].clone()
            pre = ~env._ever_lifted
            push_mm = torch.where(pre, torch.linalg.norm(bp[:, :2] - box0, dim=-1) * 1000, push_mm)
            vxy = torch.linalg.norm(env.scene["lunchbox"].data.root_link_lin_vel_w[:, :2], dim=-1)
            push_v = torch.where(pre, torch.maximum(push_v, vxy), push_v)
            max_h = torch.maximum(max_h, s["h"])
            max_speed = torch.maximum(max_speed, s["speed"])
            let_go = env._ever_lifted & ~mdp.is_grasped(env) & torch.isnan(rel_gap)
            rel_gap = torch.where(let_go, s["gap"], rel_gap)
            done_run = torch.where(st == 4, done_run + 1, torch.zeros_like(done_run))
            hit = (done_run >= HOLD_STEPS) & (success_t < 0)
            success_t = torch.where(hit, torch.full_like(success_t, t), success_t)
    wall = time.time() - t0
    s = mdp.place_state(env)
    still_ok = s["stage"] == 4
    success = (success_t >= 0) & still_ok
    env.close()

    f = lambda x: x.float().cpu().numpy()
    S = f(success)
    reached = {f"reached_{name}": float(f((t_stage[:, k] >= 0) if k else torch.ones_like(success)).mean())
               for k, name in enumerate(["start", "carry", "over_target", "placed", "done"])}
    vz = f(touch_vz); vz_ok = np.isfinite(vz)
    tl = f(tilt_lower); tl_ok = np.isfinite(tl)
    ts = f(success_t)
    fail = ~success
    summary = dict(
        success_rate=float(S.mean()), success_ci95=float(1.96 * math.sqrt(S.mean() * (1 - S.mean()) / n)),
        **reached,
        success_then_lost=float(f((success_t >= 0) & ~still_ok).mean()),
        drop_during_carry=float(f(dropped).mean()), out_of_bounds=float(f(out).mean()),
        touch_vz_median=float(np.median(vz[vz_ok])) if vz_ok.any() else None,
        touch_vz_gt_0p3=float((vz[vz_ok] > 0.3).mean()) if vz_ok.any() else None,
        tilt_over_target_median=float(np.median(tl[tl_ok])) if tl_ok.any() else None,
        tilt_over_target_gt10=float((tl[tl_ok] > 10).mean()) if tl_ok.any() else None,
        place_err_cm_median_success=float(np.median(f(s["d"])[S > 0]) * 100) if S.any() else None,
        time_to_success_s_median=float(np.median(ts[S > 0]) * dt) if S.any() else None,
        grasp_push_mm_median=float(np.median(f(push_mm))), grasp_push_mm_p90=float(np.percentile(f(push_mm), 90)),
        grasp_push_vmax_median=float(np.median(f(push_v))),
        max_height_cm_median=float(np.median(f(max_h)) * 100),
        max_box_speed_median=float(np.median(f(max_speed))),
        release_gap_mm_median=float(np.nanmedian(f(rel_gap)) * 1000) if np.isfinite(f(rel_gap)).any() else None,
        release_gap_gt5mm=float((f(rel_gap)[np.isfinite(f(rel_gap))] > 0.005).mean()) if np.isfinite(f(rel_gap)).any() else None,
        touch_vz_gt_0p15=float((vz[vz_ok] > 0.15).mean()) if vz_ok.any() else None,
        fail_max_stage={int(k): int(c) for k, c in zip(*np.unique(f(max_stage)[f(fail) > 0], return_counts=True))},
        episode_s=float(env.cfg.episode_length_s), wall_s=round(wall, 1), **std_info,
    )
    name = a.name or f"{Path(a.checkpoint).parent.name}_{Path(a.checkpoint).stem}__{a.condition}__s{a.seed}"
    outd = Path(a.out_root) / name; outd.mkdir(parents=True, exist_ok=True)
    (outd / "summary.json").write_text(json.dumps(summary, indent=2)); (outd / "config.json").write_text(json.dumps(vars(a), indent=2))
    with open(outd / "episodes.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["env", "success", "max_stage", "t_success_s", "touch_vz", "tilt_over_target", "dropped", "final_err_cm"])
        for i in range(n):
            w.writerow([i, int(S[i]), int(f(max_stage)[i]), round(float(ts[i]) * dt, 2), round(float(vz[i]), 3),
                        round(float(tl[i]), 1), int(f(dropped)[i]), round(float(f(s["d"])[i]) * 100, 2)])
    print(json.dumps(dict(out=str(outd), **summary), indent=2))


if __name__ == "__main__":
    main()
