"""M3 reward audit (phaseG_M3_plan.md §4.3): does a full, gentle place-and-release outscore
every shortcut? Scripted behaviours (synergy finger action), 18 s episode:

  full         grasp -> lift -> carry over the target -> lower onto the table -> open -> back off
  place_hold   same, but never opens the hand
  hover_target carry over the target and keep holding it up there
  drop_high    carry over the target, open the hand ~10 cm up (box falls)
  lift_only    grasp -> lift -> hold in place
  drag         grasp -> slide along the table to the target -> open -> back off
  hover        stay above the box, no contact

Scripted grasps only sometimes succeed, so the fair comparison is over envs that carried the
box for >= 2 s (drag / hover: all envs). Required order (plan): full > place_hold > hover_target
> drop_high > lift_only > drag > hover, with hover_target at least 20% below full.

Usage: python scripts/lunchbox/reward_audit_m3.py [--variant=-a] [--dr] [--num-envs 1024]
"""
import argparse
import math
import os

import torch
from mjlab.envs import ManagerBasedRlEnv

import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

HAND_START = (-0.05, 0.0, 0.20)
BEHAVIORS = ("full", "place_hold", "hover_target", "drop_high", "lift_only", "drag", "hover")


def run(behavior, num_envs, dr, variant, seed=0):
    torch.manual_seed(seed)
    v = task.PLACE_VARIANTS[variant]
    cfg = task.lunchbox_lift_env_cfg(play=not dr, **v["env"])
    cfg.scene.num_envs = num_envs; cfg.auto_reset = False
    cfg.events.pop("reset_pregrasp", None)
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
    dev, n = env.device, env.num_envs
    robot, box = env.scene["robot"], env.scene["lunchbox"]
    wterm = env.action_manager._terms["wrist"]; fterm = env.action_manager._terms["fingers"]
    wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
    wscale = torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)
    origins = env.scene.env_origins
    bq = box.data.root_link_quat_w; theta = 2 * torch.atan2(bq[:, 3], bq[:, 0])
    psi = torch.remainder(theta, math.pi) - math.pi / 2  # same convention as mdp.reset_pregrasp
    cx, cy, cz = mdp.PREGRASP_BOX_IN_WRIST
    bpos = box.data.root_link_pos_w.clone(); c, s = torch.cos(psi), torch.sin(psi)
    gx = bpos[:, 0] - (c * cx - s * cy) - origins[:, 0] - HAND_START[0]
    gy = bpos[:, 1] - (s * cx + c * cy) - origins[:, 1] - HAND_START[1]
    gz = bpos[:, 2] - cz - HAND_START[2]
    tgt_xy = None
    carry_n = torch.zeros(n, device=dev)
    carry_moves = behavior in ("full", "place_hold", "hover_target", "drop_high", "drag")
    lifts = behavior in ("full", "place_hold", "hover_target", "drop_high", "lift_only")
    for t in range(int(env.max_episode_length)):
        time = t * env.step_dt
        if tgt_xy is None and t >= 1:
            tgt_xy = mdp.get_place_target(env)[:, :2].clone(); dxy = tgt_xy - bpos[:, :2]
        q = robot.data.joint_pos[:, wids]
        T = torch.zeros(n, 6, device=dev); T[:, 0], T[:, 1], T[:, 5] = gx, gy, psi
        close = min(max((time - 3.0) / 1.0, 0.0), 1.0)
        if behavior == "hover":
            T[:, 2] = gz + 0.08; close = 0.0
        else:
            T[:, 2] = gz + 0.06 if time < 2.0 else gz
            if lifts and time >= 4.0:
                T[:, 2] = gz + 0.14
            if carry_moves and time >= 5.5 and tgt_xy is not None:
                frac = min((time - 5.5) / 2.0, 1.0)
                T[:, 0] = gx + frac * dxy[:, 0]; T[:, 1] = gy + frac * dxy[:, 1]
            if behavior in ("full", "place_hold") and time >= 8.5:
                T[:, 2] = gz + 0.14 * max(1.0 - (time - 8.5) / 2.5, 0.0)   # lower over 2.5 s
            if behavior == "full" and time >= 11.5:
                close = max(1.0 - (time - 11.5) / 1.0, 0.0)                 # open over 1 s
            if behavior == "full" and time >= 13.0:
                T[:, 2] = gz + 0.10 * min((time - 13.0) / 1.5, 1.0)         # back off upward
            if behavior == "drop_high" and time >= 8.5:
                close = max(1.0 - (time - 8.5) / 0.3, 0.0)
            if behavior == "drag" and time >= 8.5:
                close = max(1.0 - (time - 8.5) / 1.0, 0.0)
                if time >= 10.0:
                    T[:, 2] = gz + 0.10 * min((time - 10.0) / 1.5, 1.0)
        a_w = ((T - q) / wscale).clamp(-1, 1)
        a_f = torch.zeros(n, fterm.action_dim, device=dev); a_f[:, 0] = 2.0 * close - 1.0
        env.step(torch.cat([a_w, a_f], dim=-1)); env._manual_reset_pending.zero_()
        carry_n += mdp._carrying(env).float()
    sums = env.reward_manager._episode_sums
    tot = sum(v for v in sums.values())
    sel = carry_n >= 100 if lifts else torch.ones(n, dtype=torch.bool, device=dev)
    st = mdp.place_state(env)
    res = dict(n=int(sel.sum()), total=float(tot[sel].mean()) if sel.any() else float("nan"),
               done_end=float((st["stage"][sel] == 4).float().mean()) if sel.any() else float("nan"),
               terms={k: float(v[sel].mean()) for k, v in sums.items()} if sel.any() else {})
    env.close()
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--variant", default="-a"); p.add_argument("--dr", action="store_true")
    p.add_argument("--num-envs", type=int, default=1024)
    a = p.parse_args()
    rows = {b: run(b, a.num_envs, a.dr, a.variant) for b in BEHAVIORS}
    terms = list(rows["full"]["terms"])
    print("behavior      n     TOTAL  done@end  " + " ".join(f"{t[:12]:>12}" for t in terms))
    for b, r in rows.items():
        print(f"{b:12} {r['n']:5d} {r['total']:9.2f}  {r['done_end']:7.0%}  " + " ".join(f"{r['terms'].get(t, float('nan')):12.2f}" for t in terms))
    tot = [rows[b]["total"] for b in BEHAVIORS]
    order_ok = all(x > y for x, y in zip(tot, tot[1:]) if not (math.isnan(x) or math.isnan(y)))
    gap = 1 - rows["hover_target"]["total"] / rows["full"]["total"]
    print(f"\norder full > place_hold > hover_target > drop_high > lift_only > drag > hover: {'OK' if order_ok else 'VIOLATED'}")
    print(f"hover_target is {gap:.0%} below full (need >= 20%): {'OK' if gap >= 0.2 else 'TOO SMALL'}")


if __name__ == "__main__":
    main()
