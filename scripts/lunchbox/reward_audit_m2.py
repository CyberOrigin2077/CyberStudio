"""M2 reward audit: does carrying the box to the target outscore the shortcuts?

Behaviors (ground-truth scripted, synergy finger action):
  carry      grasp -> lift 10 cm -> move above the place target -> hold
  lift_only  grasp -> lift 10 cm -> hold in place
  drag       grasp -> slide along the table to the target without lifting
  hover      stay above the box, no contact
  carry_tilt like carry, but the wrist rolls 15 deg once lifted (box carried tilted)
"""
import argparse, math
import torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

HAND_START = (-0.05, 0.0, 0.20)


def run(behavior, num_envs, dr, seed=0, variant=""):
    torch.manual_seed(seed)
    v = task.TRANSPORT_VARIANTS[variant]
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
    psi = torch.remainder(theta, math.pi) - math.pi / 2
    cx, cy, cz = mdp.PREGRASP_BOX_IN_WRIST
    bpos = box.data.root_link_pos_w.clone(); c, s = torch.cos(psi), torch.sin(psi)
    gx = bpos[:, 0] - (c * cx - s * cy) - origins[:, 0] - HAND_START[0]
    gy = bpos[:, 1] - (s * cx + c * cy) - origins[:, 1] - HAND_START[1]
    gz = bpos[:, 2] - cz - HAND_START[2]
    tgt_xy = None
    tilt_sum = torch.zeros(n, device=dev); carry_n = torch.zeros(n, device=dev)
    dt = env.step_dt
    for t in range(int(env.max_episode_length)):
        time = t * dt
        if tgt_xy is None and t >= 1:
            tgt_xy = mdp.get_place_target(env)[:, :2].clone()
            dxy = tgt_xy - bpos[:, :2]
        q = robot.data.joint_pos[:, wids]
        T = torch.zeros(n, 6, device=dev); T[:, 0], T[:, 1], T[:, 5] = gx, gy, psi
        if behavior == "hover":
            T[:, 2] = gz + 0.08
        else:
            T[:, 2] = gz + 0.06 if time < 2.0 else gz
            if time >= 4.0 and behavior in ("carry", "lift_only", "carry_tilt"):
                T[:, 2] = gz + 0.14  # box well inside the 8-20 cm hold band (servo lag; tilting must not change band membership)
            if behavior == "carry_tilt" and time >= 4.0:
                T[:, 3] = math.radians(15.0) * min((time - 4.0) / 1.0, 1.0)
            if time >= 5.5 and behavior in ("carry", "drag", "carry_tilt") and tgt_xy is not None:
                frac = min((time - 5.5) / 2.0, 1.0)
                T[:, 0] = gx + frac * dxy[:, 0]; T[:, 1] = gy + frac * dxy[:, 1]
        a_w = ((T - q) / wscale).clamp(-1, 1)
        a_f = torch.zeros(n, fterm.action_dim, device=dev)
        close = 0.0 if behavior == "hover" else min(max((time - 3.0) / 1.0, 0.0), 1.0)
        a_f[:, 0] = 2.0 * close - 1.0
        env.step(torch.cat([a_w, a_f], dim=-1)); env._manual_reset_pending.zero_()
        cm = mdp._carrying(env).float(); tilt_sum += mdp.box_tilt_deg(env) * cm; carry_n += cm
        if t % 50 == 0 and __import__("os").environ.get("AUDIT_DEBUG"):
            print(behavior, f"t={time:.1f}s h_med={float(mdp.box_height(env).median())*100:.1f}cm carrying={float(cm.mean()):.2f} grasped={float(mdp.is_grasped(env).float().mean()):.2f} tilt_med={float(mdp.box_tilt_deg(env).median()):.1f} rx_med={float(robot.data.joint_pos[:, wids[3]].median()):.3f}")
    sums = {k: float(v.mean()) for k, v in env.reward_manager._episode_sums.items()}
    # scripted grasps only sometimes succeed (and differently per behavior): also report the
    # total over envs that actually carried the box for >= 2 s, the fair per-behavior comparison
    tot = sum(v for v in env.reward_manager._episode_sums.values())
    carried = carry_n >= 100
    cond = (float(tot[carried].mean()) if carried.any() else float("nan"), int(carried.sum()))
    if carried.any() and __import__("os").environ.get("AUDIT_TERMS"):
        print("TERMS", behavior, " ".join(f"{k}={float(v[carried].mean()):.2f}" for k, v in env.reward_manager._episode_sums.items()))
    tilt_c = float((tilt_sum / carry_n.clamp(min=1))[carried].median()) if carried.any() else float("nan")
    d = torch.linalg.norm(mdp.box_to_target_xy(env), dim=-1)
    arrived = float((mdp.arrive_reward(env) > 0).float().mean())
    tilt = float((tilt_sum / carry_n.clamp(min=1)).median())  # mean tilt while carrying
    env.close()
    return sums, arrived, float(d.median()), tilt_c, cond


def main():
    p = argparse.ArgumentParser(); p.add_argument("--num-envs", type=int, default=256); p.add_argument("--dr", action="store_true")
    p.add_argument("--variant", default="")
    a = p.parse_args()
    rows = {b: run(b, a.num_envs, a.dr, variant=a.variant) for b in ("carry", "carry_tilt", "lift_only", "drag", "hover")}
    terms = list(rows["carry"][0])
    print("behavior  " + " ".join(f"{t[:10]:>10}" for t in terms) + "      TOTAL  arrived  dist_med_cm  | carried>=2s: n  TOTAL  tilt_med_deg")
    for b, (s, arr, dm, tl, (ct, cn)) in rows.items():
        print(f"{b:10} " + " ".join(f"{s[t]:10.3f}" for t in terms) + f" {sum(s.values()):10.3f}  {arr:6.0%}  {dm*100:6.1f}  | {cn:5d} {ct:8.3f} {tl:6.1f}")


if __name__ == "__main__":
    main()
