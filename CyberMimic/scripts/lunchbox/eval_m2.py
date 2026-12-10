"""M2 full-pipeline evaluation: RL pick-and-carry + scripted place state machine.

Phases per env:
  0 RL       policy grasps, lifts and carries the box above the place target
  1 DESCEND  triggered once the "arrive" condition holds for 1 s: wrist down
             (closed loop on the box-bottom gap using the per-env box size, slowing
             within 3 cm of the table) while a P-controller on the box-to-target xy error steers the
             wrist (box pose and target are available on hardware too); fingers
             frozen at the last RL command; ends when the box bottom is within
             --land-gap-mm (10 mm; 3 mm made 25-40% of descents time out) of the
             table, the hand touches the table, or 4 s pass
  2 RELEASE  closure ramps to fully open over 0.5 s, residuals to 0
  3 RETREAT  wrist straight up 8 cm over 1 s
  4 SETTLE   0.5 s still, then judge success
Success (M2 plan): box centre < 3 cm from the target, tilt < 10 deg, speed
< 2 cm/s, no finger touching the box, grasp point >= 5 cm from the box.

Usage: python scripts/lunchbox/eval_m2.py --checkpoint <model.pt> [--condition nominal|train_dr]
       [--num-envs 1024] [--seed 0] [--out-root eval/lunchbox_m2] [--name NAME] [--set box_mass=0.25 ...]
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
from mjlab.utils.lab_api.math import quat_apply

import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

RL, DESCEND, RELEASE, RETREAT, SETTLE, DONE = range(6)
ARRIVE_HOLD = 50      # 1 s
DESCEND_MAX = 200     # 4 s
RELEASE_STEPS = 25    # 0.5 s
RETREAT_STEPS = 50    # 1 s, 8 cm
SETTLE_STEPS = 25     # 0.5 s
WRIST_STEP = 0.006    # m per step at action 1.0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--variant", default="")
    p.add_argument("--condition", choices=["nominal", "train_dr"], default="nominal")
    p.add_argument("--num-envs", type=int, default=1024)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--episode-s", type=float, default=20.0, help="RL budget + time for the place sequence")
    p.add_argument("--out-root", default="eval/lunchbox_m2")
    p.add_argument("--name", default=None)
    p.add_argument("--set", action="append")
    p.add_argument("--release-mode", choices=["ramp_all", "closure_only"], default="closure_only",
                   help="ramp_all: closure -> open AND residuals -> 0; closure_only: keep residuals frozen")
    p.add_argument("--release-s", type=float, default=0.5, help="duration of the finger opening")
    p.add_argument("--release-lift-mm", type=float, default=0.0, help="raise the wrist this much while opening")
    p.add_argument("--land-gap-mm", type=float, default=10.0,
                   help="release once the box bottom (per-env randomized size) is within this gap of the table")
    p.add_argument("--land-by", choices=["center", "corner"], default="center",
                   help="center: box centre minus half height (assumes upright); corner: lowest box corner (handles tilt)")
    p.add_argument("--trace", type=int, default=0, help="dump per-step descend/release traces for the first N envs")
    a = p.parse_args()
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)

    v = task.TRANSPORT_VARIANTS[a.variant]
    cfg = task.lunchbox_lift_env_cfg(play=(a.condition == "nominal"), **v["env"])
    cfg.scene.num_envs = a.num_envs; cfg.seed = a.seed; cfg.auto_reset = False
    cfg.episode_length_s = a.episode_s
    cfg.events.pop("reset_pregrasp", None)
    for item in a.set or []:
        key, val = item.split("="); val = float(val)
        if key == "box_friction": cfg.events["box_friction"].params["ranges"] = (val, val)
        elif key == "box_mass": al = math.log(val / 0.15) / 2; cfg.events["box_mass"].params["alpha_range"] = (al, al)
        elif key == "box_size": cfg.events["box_size"].params["ranges"] = (val, val)
        else: raise ValueError(key)
    env = ManagerBasedRlEnv(cfg, device="cuda:0")
    rl_cfg = task.lunchbox_ppo_runner_cfg(**v["rl"])
    venv = RslRlVecEnvWrapper(env, clip_actions=rl_cfg.clip_actions)
    runner = MjlabOnPolicyRunner(venv, asdict(rl_cfg), device="cuda:0")
    runner.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
    policy = runner.get_inference_policy(device="cuda:0")

    n, dev, dt = env.num_envs, env.device, float(env.step_dt)
    horizon = int(env.max_episode_length)
    nw = env.action_manager._terms["wrist"].action_dim
    box, robot = env.scene["lunchbox"], env.scene["robot"]
    phase = torch.full((n,), RL, dtype=torch.long, device=dev)
    pcount = torch.zeros(n, dtype=torch.long, device=dev)     # steps spent in the current phase
    arrive_run = torch.zeros(n, dtype=torch.long, device=dev)
    frozen = torch.zeros(n, env.action_manager.total_action_dim, device=dev)
    ever_lifted = torch.zeros(n, dtype=torch.bool, device=dev)
    dropped = torch.zeros_like(ever_lifted); out = torch.zeros_like(ever_lifted)
    t_arrive = torch.full((n,), -1, dtype=torch.long, device=dev); t_done = torch.full_like(t_arrive, -1)
    touched_down = torch.zeros_like(ever_lifted); carried_off = torch.zeros_like(ever_lifted)
    final_err = torch.full((n,), float("nan"), device=dev); final_tilt = torch.full_like(final_err, float("nan"))
    success = torch.zeros_like(ever_lifted)
    err_land = torch.full((n,), float("nan"), device=dev); h_land = torch.full_like(err_land, float("nan"))
    err_rel = torch.full_like(err_land, float("nan")); err_ret = torch.full_like(err_land, float("nan"))
    # release diagnostics: box xy at landing / end of release, grasp-site pose at landing,
    # per-finger contact steps during release
    p_land = torch.full((n, 2), float("nan"), device=dev); p_rel = torch.full_like(p_land, float("nan"))
    q_land = torch.zeros(n, 4, device=dev); q_land[:, 0] = 1.0
    g_land = torch.full((n, 3), float("nan"), device=dev)
    fc_rel = torch.zeros(n, 5, device=dev)
    gz_land = torch.full((n,), float("nan"), device=dev); gz_rel = torch.full_like(gz_land, float("nan"))
    bz_land = torch.full_like(gz_land, float("nan")); bz_rel = torch.full_like(gz_land, float("nan"))
    t_out = torch.full((n,), -1, dtype=torch.long, device=dev); phase_out = torch.full((n,), -1, dtype=torch.long, device=dev)

    RELEASE_N = max(1, int(round(a.release_s / dt)))
    half_z = env.sim.model.geom_size[:, box.indexing.geom_ids[0], 2]  # per-env randomized half height

    half_all = env.sim.model.geom_size[:, box.indexing.geom_ids[0]]  # (n, 3) per-env half sizes
    signs = torch.tensor([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], device=dev, dtype=half_all.dtype)

    def bottom_gap():  # box bottom above the table
        if a.land_by == "corner":
            cw = quat_apply(box.data.root_link_quat_w[:, None].expand(-1, 8, 4), signs[None] * half_all[:, None])
            return box.data.root_link_pos_w[:, 2] + cw[..., 2].min(dim=-1).values
        return box.data.root_link_pos_w[:, 2] - half_z  # assumes the box is upright
    obs, _ = venv.reset()
    t0 = time.time()
    with torch.no_grad():
        for t in range(horizon):
            act = policy(obs).clamp(-1, 1)
            h = mdp.box_height(env)
            # -------- phase transitions (decided on the current state) --------
            arr = mdp.arrive_reward(env) > 0
            arrive_run = torch.where((phase == RL) & arr, arrive_run + 1, torch.zeros_like(arrive_run))
            go = (phase == RL) & (arrive_run >= ARRIVE_HOLD)
            frozen[go] = act[go]
            t_arrive = torch.where(go, torch.full_like(t_arrive, t), t_arrive)
            phase = torch.where(go, torch.full_like(phase, DESCEND), phase); pcount[go] = 0
            hand_table = mdp.contact_found_penalty(env, "hand_table") > 0
            gap = bottom_gap()
            near = gap < a.land_gap_mm / 1000.0
            land = (phase == DESCEND) & (near | hand_table | (pcount >= DESCEND_MAX))
            touched_down |= land & (near | hand_table)
            e_now = torch.linalg.norm(mdp.box_to_target_xy(env), dim=-1)
            err_land = torch.where(land, e_now, err_land); h_land = torch.where(land, gap, h_land)
            if land.any():
                gp_, gq_ = mdp._grasp_site(env, mdp._ROBOT)
                p_land[land] = box.data.root_link_pos_w[land, :2]; q_land[land] = gq_[land]
                g_land[land] = gp_[land] - box.data.root_link_pos_w[land]
                gz_land[land] = gp_[land, 2]; bz_land[land] = box.data.root_link_pos_w[land, 2]
            phase = torch.where(land, torch.full_like(phase, RELEASE), phase); pcount[land] = 0
            rel_done = (phase == RELEASE) & (pcount >= RELEASE_N)
            e_now2 = torch.linalg.norm(mdp.box_to_target_xy(env), dim=-1)
            err_rel = torch.where(rel_done, e_now2, err_rel)
            p_rel[rel_done] = box.data.root_link_pos_w[rel_done, :2]
            if rel_done.any():
                gz_rel[rel_done] = mdp._grasp_site(env, mdp._ROBOT)[0][rel_done, 2]; bz_rel[rel_done] = box.data.root_link_pos_w[rel_done, 2]
            phase = torch.where(rel_done, torch.full_like(phase, RETREAT), phase); pcount[rel_done] = 0
            ret_done = (phase == RETREAT) & (pcount >= RETREAT_STEPS)
            err_ret = torch.where(ret_done, e_now2, err_ret)
            phase = torch.where(ret_done, torch.full_like(phase, SETTLE), phase); pcount[ret_done] = 0
            # -------- scripted actions --------
            sm = phase != RL
            A = torch.where(sm.unsqueeze(-1), torch.zeros_like(act), act)
            d_ = phase == DESCEND
            A[d_, nw:] = frozen[d_, nw:]
            # closed loop on box height: full speed when high, slow near the table
            # (the relative-position wrist servo only achieves ~40% of the commanded speed)
            A[d_, 2] = -(bottom_gap()[d_] / 0.03).clamp(0.3, 1.0)
            exy = mdp.box_to_target_xy(env)  # world frame; wrist slides are world-aligned
            A[d_, 0:2] = (exy[d_] * 0.5 / WRIST_STEP).clamp(-0.3, 0.3)  # P gain 0.5/step, <= 0.09 m/s
            r_ = phase == RELEASE
            frac = (pcount.float() / RELEASE_N).clamp(0, 1).unsqueeze(-1)
            rel = frozen[:, nw:] * (1 - frac) if a.release_mode == "ramp_all" else frozen[:, nw:].clone()
            rel[:, 0] = frozen[:, nw] + (-1.0 - frozen[:, nw]) * frac.squeeze(-1)
            A[r_, nw:] = rel[r_]
            if a.release_lift_mm > 0:
                A[r_, 2] = (a.release_lift_mm / 1000.0 / (RELEASE_N * dt)) / (WRIST_STEP / dt) / 0.4  # /0.4: servo reaches ~40% of command
            o_ = (phase == RETREAT) | (phase == SETTLE) | (phase == DONE)
            A[o_, nw:] = frozen[o_, nw:] if a.release_mode == "closure_only" else 0.0
            A[o_, nw] = -1.0  # keep the hand open and still after the sequence
            A[phase == RETREAT, 2] = (0.08 / (RETREAT_STEPS * dt)) / (WRIST_STEP / dt)
            obs, _, _, _ = venv.step(A)
            if a.trace:
                if t == 0:
                    wj = robot.find_joints(["wrist_.*"])[0]; wnames = [robot.joint_names[j] for j in wj]
                    lim = robot.data.soft_joint_pos_limits[0, wj].cpu().numpy() if hasattr(robot.data, "soft_joint_pos_limits") else None
                    gnames = robot.geom_names; trace_rows = []
                    print("TRACE wrist joints", wnames, "limits", None if lim is None else lim.round(3).tolist())
                k = a.trace
                gz = robot.data.geom_pose_w[:k, :, 2]; gmin, gi = gz.min(dim=-1)
                fcs = mdp.finger_contacts(env)[:k]
                # true lowest box corner (box can be tilted in the hand)
                hs = env.sim.model.geom_size[:k, box.indexing.geom_ids[0]]
                sg = torch.tensor([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], device=dev, dtype=hs.dtype)
                cw = quat_apply(box.data.root_link_quat_w[:k, None].expand(k, 8, 4), sg[None] * hs[:, None]) + box.data.root_link_pos_w[:k, None]
                corner_z = cw[..., 2].min(dim=-1).values
                zax_ = quat_apply(box.data.root_link_quat_w[:k], torch.tensor([0.0, 0.0, 1.0], device=dev).expand(k, 3))
                tilt_now = torch.rad2deg(torch.acos(zax_[:, 2].clamp(-1, 1)))
                for e in range(k):
                    if phase[e] in (DESCEND, RELEASE):
                        trace_rows.append([e, t, int(phase[e]), round(float(bottom_gap()[e]) * 1000, 2),
                                           int(hand_table[e]), round(float(A[e, 2]), 3)]
                                          + [round(float(x), 4) for x in robot.data.joint_pos[e, wj]]
                                          + [round(float(gmin[e]) * 1000, 1), gnames[int(gi[e])],
                                             "".join(str(int(x)) for x in fcs[e]),
                                             round(float(box.data.root_link_lin_vel_w[e, 2]) * 1000, 1),
                                             round(float(tilt_now[e]), 1), round(float(corner_z[e]) * 1000, 2)])
            env._manual_reset_pending.zero_()
            fc_rel += (mdp.finger_contacts(env) & (phase == RELEASE).unsqueeze(-1)).float()
            pcount += 1
            # -------- bookkeeping --------
            h = mdp.box_height(env)
            ever_lifted |= h > 0.03
            dropped |= (phase == RL) & ever_lifted & (h < 0.01) & (t_arrive < 0)
            ob = mdp.box_out_of_bounds(env)
            newly_out = ob & ~out
            t_out = torch.where(newly_out, torch.full_like(t_out, t), t_out); phase_out = torch.where(newly_out, phase, phase_out)
            out |= ob
            carried_off |= (phase >= RETREAT) & (phase <= SETTLE) & (h > 0.02)
            judge = (phase == SETTLE) & (pcount >= SETTLE_STEPS)
            if judge.any():
                err = torch.linalg.norm(mdp.box_to_target_xy(env), dim=-1)
                zax = quat_apply(box.data.root_link_quat_w, torch.tensor([0.0, 0.0, 1.0], device=dev).expand(n, 3))
                tilt = torch.rad2deg(torch.acos(zax[:, 2].clamp(-1, 1)))
                spd = torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1)
                touch = mdp.finger_contacts(env).any(-1)
                gp, _ = mdp._grasp_site(env, mdp._ROBOT)
                away = torch.linalg.norm(gp - box.data.root_link_pos_w, dim=-1) >= 0.05
                ok = (err < 0.03) & (tilt < 10) & (spd < 0.02) & ~touch & away
                final_err = torch.where(judge, err, final_err); final_tilt = torch.where(judge, tilt, final_tilt)
                success |= judge & ok
                t_done = torch.where(judge, torch.full_like(t_done, t + 1), t_done)
                phase = torch.where(judge, torch.full_like(phase, DONE), phase)
            if (phase == DONE).all():
                break
    wall = time.time() - t0
    env.close()

    f = lambda x: x.float().cpu().numpy()
    S, arrived, judged = f(success), f(t_arrive >= 0), f(t_done >= 0)
    err, tilt = f(final_err), f(final_tilt)
    summary = dict(
        success_rate=float(S.mean()), success_ci95=float(1.96 * math.sqrt(S.mean() * (1 - S.mean()) / n)),
        stage_lifted=float(f(ever_lifted).mean()), stage_arrived=float(arrived.mean()),
        stage_touched_down=float(f(touched_down).mean()), stage_judged=float(judged.mean()),
        drop_during_carry=float(f(dropped).mean()), out_of_bounds=float(f(out).mean()),
        carried_off_during_release=float(f(carried_off).mean()),
        place_err_cm_median=float(np.nanmedian(err) * 100) if judged.any() else None,
        place_err_cm_p90=float(np.nanpercentile(err, 90) * 100) if judged.any() else None,
        tilt_deg_median=float(np.nanmedian(tilt)) if judged.any() else None,
        fail_err_gt_3cm=float(((err >= 0.03) & (judged > 0)).mean()), fail_tilt_gt_10=float(((tilt >= 10) & (judged > 0)).mean()),
        time_to_arrive_s_median=float(np.median(f(t_arrive)[arrived > 0]) * dt) if arrived.any() else None,
        time_total_s_median=float(np.median(f(t_done)[judged > 0]) * dt) if judged.any() else None,
        err_at_land_cm_median=float(np.nanmedian(f(err_land)) * 100) if np.isfinite(f(err_land)).any() else None,
        err_at_land_gt_3cm=float((f(err_land) >= 0.03).mean()),
        err_after_release_gt_3cm=float((f(err_rel) >= 0.03).mean()), err_after_retreat_gt_3cm=float((f(err_ret) >= 0.03).mean()),
        height_at_land_cm_median=float(np.nanmedian(f(h_land)) * 100) if np.isfinite(f(h_land)).any() else None,
        out_by_phase={int(k): int(v) for k, v in zip(*np.unique(f(phase_out)[f(out) > 0], return_counts=True))},
        episode_s=a.episode_s, wall_s=round(wall, 1),
    )
    name = a.name or f"{Path(a.checkpoint).parent.name}_{Path(a.checkpoint).stem}__{a.condition}__s{a.seed}"
    outd = Path(a.out_root) / name; outd.mkdir(parents=True, exist_ok=True)
    (outd / "summary.json").write_text(json.dumps(summary, indent=2)); (outd / "config.json").write_text(json.dumps(vars(a), indent=2))
    with open(outd / "episodes.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["env", "success", "lifted", "arrived", "touched_down", "dropped", "carried_off", "err_cm", "tilt_deg"])
        for i in range(n):
            w.writerow([i, int(S[i]), int(f(ever_lifted)[i]), int(arrived[i]), int(f(touched_down)[i]), int(f(dropped)[i]),
                        int(f(carried_off)[i]), round(float(err[i]) * 100, 2), round(float(tilt[i]), 1)])
    # release push in world frame and in the grasp-site frame at landing
    dw = torch.zeros(n, 3, device=dev); dw[:, :2] = p_rel - p_land
    qc = q_land.clone(); qc[:, 1:] *= -1
    dh = quat_apply(qc, torch.nan_to_num(dw)); gh = quat_apply(qc, torch.nan_to_num(g_land))
    D = np.concatenate([f(dw[:, :2]) * 100, f(dh) * 100, f(gh) * 100, f(fc_rel),
                        f(gz_rel - gz_land)[:, None] * 1000, f(bz_rel - bz_land)[:, None] * 1000], axis=1)
    with open(outd / "release_diag.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["env", "success", "err_cm", "push_wx_cm", "push_wy_cm", "push_hx_cm", "push_hy_cm", "push_hz_cm",
                    "site_minus_box_hx_cm", "site_minus_box_hy_cm", "site_minus_box_hz_cm",
                    "rel_contact_steps_thumb", "rel_contact_steps_f2", "rel_contact_steps_f3", "rel_contact_steps_f4", "rel_contact_steps_f5",
                    "rel_site_dz_mm", "rel_box_dz_mm"])
        for i in range(n):
            w.writerow([i, int(S[i]), round(float(err[i]) * 100, 2)] + [round(float(x), 2) for x in D[i]])
    if a.trace:
        with open(outd / "trace.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["env", "t", "phase", "gap_mm", "hand_table", "cmd_z"] + wnames + ["lowest_geom_z_mm", "lowest_geom", "fingers", "box_vz_mm_s", "box_tilt_deg", "box_corner_z_mm"])
            w.writerows(trace_rows)
    print(json.dumps(dict(out=str(outd), **summary), indent=2))


if __name__ == "__main__":
    main()
