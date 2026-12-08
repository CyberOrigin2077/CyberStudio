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
EXTRA = ("lower_tilted",)
# M3c gentle checks, closed-loop on the box: name -> (box lift height [m], lowering time [s], box height when released [m])
GENTLE = {
    "g_lift30_slow": (0.30, 7.0, 0.0),
    "g_lift30_fast": (0.30, 0.5, 0.0),
    "g_rel_1cm":     (0.30, 7.0, 0.01),
    "g_rel_5cm":     (0.30, 7.0, 0.05),
    "g_lift12_slow": (0.12, 7.0, 0.0),
    "g_lift4_slow":  (0.04, 7.0, 0.0),
    "g_hover30":     (0.30, 1e9, 0.0),   # lift 30 cm, carry over the target, never lower
    "g_beside30":    (0.30, 1e9, 0.0, False),  # M3d: lift 30 cm, stay beside the start, never go over the target
    "g_hover4":      (0.04, 1e9, 0.0),
    "g_hover45":     (0.45, 1e9, 0.0),   # M3e: lift too high then hover over the target: must score below g_hover30   # M3d: lift 4 cm, hover over the target (m3c2-a behaviour)
}  # like place_hold but the wrist rolls 25 deg while carrying: must score below place_hold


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
    g = GENTLE.get(behavior)
    carry_moves = g is not None or behavior in ("full", "place_hold", "hover_target", "drop_high", "drag", "lower_tilted")
    lifts = g is not None or behavior in ("full", "place_hold", "hover_target", "drop_high", "lift_only", "lower_tilted")
    max_h = torch.zeros(n, device=dev)
    g_hold = g_low = None
    for t in range(int(env.max_episode_length)):
        time = t * env.step_dt
        if tgt_xy is None and t >= 1:
            tgt_xy = mdp.get_place_target(env)[:, :2].clone(); dxy = tgt_xy - bpos[:, :2]
        q = robot.data.joint_pos[:, wids]
        T = torch.zeros(n, 6, device=dev); T[:, 0], T[:, 1], T[:, 5] = gx, gy, psi
        close = min(max((time - 3.0) / 1.0, 0.0), 1.0)
        if g is not None:  # lift (4-8 s), carry (8-10 s), lower from 10.5 s, open, back off; z closed-loop on box height
            lift, lower_s, rel = g[:3]; move = g[3] if len(g) > 3 else True
            h = mdp.box_height(env); qz = q[:, 2]
            if time < 2.0:
                T[:, 2] = gz + 0.06
            elif time < 4.0:
                T[:, 2] = gz
            elif time < 11.5:  # raise the wrist until the box is `lift` up, then hold that wrist height
                if g_hold is None:
                    g_hold = torch.full((n,), float("nan"), device=dev)
                g_hold = torch.where(torch.isnan(g_hold) & (h >= lift), qz, g_hold)
                T[:, 2] = torch.where(torch.isnan(g_hold), qz + 0.03, g_hold)
            if move and time >= 9.0 and tgt_xy is not None:
                frac = min((time - 9.0) / 2.0, 1.0)
                T[:, 0] = gx + frac * dxy[:, 0]; T[:, 1] = gy + frac * dxy[:, 1]
            t_open = 11.5 + lower_s + 0.5
            if time >= 11.5:  # box-height reference ramps from lift to rel; wrist follows the error
                if g_low is None:
                    g_low = torch.full((n,), float("nan"), device=dev)
                ref = rel + (lift - rel) * max(1.0 - (time - 11.5) / lower_s, 0.0)
                stop = h <= rel + 0.002
                g_low = torch.where(torch.isnan(g_low) & stop & (time >= 11.5 + lower_s), qz, g_low)
                T[:, 2] = torch.where(torch.isnan(g_low), qz + (ref - h).clamp(-0.03, 0.03), g_low)
            if time >= t_open:
                close = max(1.0 - (time - t_open) / 1.0, 0.0)
            if time >= t_open + 1.5:
                T[:, 2] = torch.nan_to_num(g_low, nan=0.0) + 0.10 * min((time - t_open - 1.5) / 1.5, 1.0)
        elif behavior == "hover":
            T[:, 2] = gz + 0.08; close = 0.0
        else:
            T[:, 2] = gz + 0.06 if time < 2.0 else gz
            if lifts and time >= 4.0:
                T[:, 2] = gz + 0.14
            if carry_moves and time >= 5.5 and tgt_xy is not None:
                frac = min((time - 5.5) / 2.0, 1.0)
                T[:, 0] = gx + frac * dxy[:, 0]; T[:, 1] = gy + frac * dxy[:, 1]
            if behavior == "lower_tilted" and time >= 4.5:
                T[:, 3] = math.radians(25.0) * min((time - 4.5) / 1.0, 1.0)
            if behavior in ("full", "place_hold", "lower_tilted") and time >= 8.5:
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
        if os.environ.get("AUDIT_DUMP_T") and abs(time - float(os.environ["AUDIT_DUMP_T"])) < 1e-6:  # M3f: capture a real held finger pose
            fids, fnames = robot.find_joints(tuple(mdp.PREGRASP_FINGER_POS), preserve_order=True)
            gg = mdp.is_grasped(env); torch.save(dict(names=list(mdp.PREGRASP_FINGER_POS), q=robot.data.joint_pos[gg][:, fids].cpu(),
                                                      h=mdp.box_height(env)[gg].cpu(), n_grasped=int(gg.sum()), n=n), os.environ.get("AUDIT_DUMP_OUT", "held_pose.pt"))
        carry_n += mdp._carrying(env).float()
        max_h = torch.maximum(max_h, mdp.box_height(env))
    sums = env.reward_manager._episode_sums
    tot = sum(v for v in sums.values())
    sel = carry_n >= 100 if lifts else torch.ones(n, dtype=torch.bool, device=dev)
    st = mdp.place_state(env)
    res = dict(n=int(sel.sum()), total=float(tot[sel].mean()) if sel.any() else float("nan"),
               max_h=float(max_h[sel].median()) if sel.any() else float("nan"),
               done_end=float((st["stage"][sel] == 4).float().mean()) if sel.any() else float("nan"),
               terms={k: float(v[sel].mean()) for k, v in sums.items()} if sel.any() else {})
    env.close()
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--variant", default="-a"); p.add_argument("--dr", action="store_true")
    p.add_argument("--num-envs", type=int, default=1024)
    a = p.parse_args()
    p_g = os.environ.get("AUDIT_GENTLE")
    rows = {b: run(b, a.num_envs, a.dr, a.variant) for b in BEHAVIORS + EXTRA + (tuple(GENTLE) if p_g else ())}
    terms = list(rows["full"]["terms"])
    print("behavior      n     TOTAL  done@end  " + " ".join(f"{t[:12]:>12}" for t in terms))
    for b, r in rows.items():
        print(f"{b:14} h{r['max_h']*100:4.0f}cm {r['n']:5d} {r['total']:9.2f}  {r['done_end']:7.0%}  " + " ".join(f"{r['terms'].get(t, float('nan')):12.2f}" for t in terms))
    tot = [rows[b]["total"] for b in BEHAVIORS]
    order_ok = all(x > y for x, y in zip(tot, tot[1:]) if not (math.isnan(x) or math.isnan(y)))
    gap = 1 - rows["hover_target"]["total"] / rows["full"]["total"]
    print(f"\norder full > place_hold > hover_target > drop_high > lift_only > drag > hover: {'OK' if order_ok else 'VIOLATED'}")
    print(f"hover_target is {gap:.0%} below full (need >= 20%): {'OK' if gap >= 0.2 else 'TOO SMALL'}")
    if p_g:
        G = lambda k: rows[k]["total"]
        ok1 = G('g_lift30_slow') > G("g_lift30_fast") > G("g_rel_1cm") > G("g_rel_5cm")
        ok2 = G('g_lift30_slow') > G("g_lift12_slow") > G('g_lift4_slow')
        gap30 = 1 - G('g_hover30') / G('g_lift30_slow')
        print(f"gentle: hover at 30 cm is {gap30:.0%} below the slow place (need >= 20%): {'OK' if gap30 >= 0.2 else 'TOO SMALL'}")
        print(f"gentle: slow > fast > release 1 cm > release 5 cm: {'OK' if ok1 else 'VIOLATED'}; lift 30 > 12 > 4: {'OK' if ok2 else 'VIOLATED'}")
    if p_g and "g_beside30" in rows:  # M3d (phaseG_M3d_plan.md 3.2): every step forward pays more
        G = lambda k: rows[k]["total"]
        ok3 = G('g_lift30_slow') > G('g_hover30') > G('g_beside30') > max(G('g_lift4_slow'), G('g_hover4'))
        print(f"m3d: place {G('g_lift30_slow'):.1f} > hover30 {G('g_hover30'):.1f} > beside30 {G('g_beside30'):.1f} > "
              f"lift4 place {G('g_lift4_slow'):.1f} / hover4 {G('g_hover4'):.1f}: {'OK' if ok3 else 'VIOLATED'}")
    if p_g and "g_hover45" in rows:
        print(f"m3e: hover45 {rows['g_hover45']['total']:.1f} (h {rows['g_hover45']['max_h']*100:.0f} cm) < hover30 {rows['g_hover30']['total']:.1f}: {'OK' if rows['g_hover45']['total'] < rows['g_hover30']['total'] else 'VIOLATED'}")
    lt, ph = rows["lower_tilted"]["total"], rows["place_hold"]["total"]
    print(f"lower_tilted {lt:.1f} vs place_hold {ph:.1f}: {'OK (tilted lower scores less)' if lt < ph else 'VIOLATED'}")


if __name__ == "__main__":
    main()
