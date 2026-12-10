"""M3f pre-training check (phaseG_M3f_plan.md 3.2/3.3): every episode starts held over the target.
mode hold: keep wrist still, fingers closed, 2 s -> still grasped? stage over target? box slip?
mode place / hover: scripted slow lowering + release vs hovering for the whole episode -> placed rate, return."""
import argparse, math
import torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
p = argparse.ArgumentParser(); p.add_argument("--variant", default="-m3f-a"); p.add_argument("--num-envs", type=int, default=1024)
p.add_argument("--mode", default="hold"); p.add_argument("--dr", type=int, default=1); p.add_argument("--squeeze", type=float, default=None); a = p.parse_args()
torch.manual_seed(0)
v = task.PLACE_VARIANTS[a.variant]
cfg = task.lunchbox_lift_env_cfg(play=not a.dr, **v["env"]) if a.dr else None
cfg = task.lunchbox_lift_env_cfg(play=False, **v["env"])  # training config (reset_pregrasp only exists there)
if not a.dr:  # nominal: drop the startup/interval domain randomization, keep the reset events
    for k in [k for k, e in cfg.events.items() if e.mode != "reset"]: cfg.events.pop(k)
cfg.events["reset_pregrasp"].params.update(prob=0.0, inair_prob=1.0)
if a.squeeze is not None: cfg.events["reset_pregrasp"].params["held_squeeze"] = a.squeeze
cfg.scene.num_envs = a.num_envs; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset(); env.common_step_counter = 10**8
robot = env.scene["robot"]; wterm = env.action_manager._terms["wrist"]; fterm = env.action_manager._terms["fingers"]
wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
n, dev, dt = env.num_envs, env.device, float(env.step_dt)
wscale = torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)
hold = robot.data.joint_pos[:, wids].clone()
ret = torch.zeros(n, device=dev); fz = torch.full((n,), float("nan"), device=dev); t_touch = torch.full((n,), -1.0, device=dev)
h0 = None; done_any = torch.zeros(n, dtype=torch.bool, device=dev)
H = 100 if a.mode == "hold" else int(env.max_episode_length)
for t in range(H):
    q = robot.data.joint_pos[:, wids]; s = mdp.place_state(env); time = t * dt
    if h0 is None and t == 1: h0 = s["h"].clone(); st0 = s["stage"].clone(); ml0 = env._max_lift.clone()
    T = hold.clone(); close = torch.ones(n, device=dev)
    if a.mode == "place" and time >= 1.0:
        gap = s["gap"]
        touched = (gap < 0.003) & (t_touch < 0)
        t_touch = torch.where(touched, torch.full_like(t_touch, time), t_touch); fz = torch.where(touched & torch.isnan(fz), q[:, 2], fz)
        vdown = (gap / 0.05).clamp(0.1, 1.0) * 0.03 * dt * 3
        hold[:, 2] = torch.where(t_touch < 0, q[:, 2] - vdown, fz); T = hold.clone()
        since = (time - t_touch).clamp(min=0.0)
        close = torch.where((t_touch >= 0) & (since > 0.3), torch.zeros_like(close), close)
        back = (t_touch >= 0) & (since > 1.5)
        T[:, 2] = torch.where(back, fz + 0.10 * ((since - 1.5) / 1.5).clamp(max=1.0), T[:, 2])
    aw = ((T - q) / wscale).clamp(-1, 1)
    af = torch.zeros(n, fterm.action_dim, device=dev); af[:, 0] = 2 * close - 1
    env.step(torch.cat([aw, af], dim=-1)); env._manual_reset_pending.zero_()
    ret += env.reward_manager._step_reward.sum(1) * dt
    done_any |= mdp.place_state(env)["stage"] == 4
s = mdp.place_state(env); g = mdp.is_grasped(env)
if a.mode == "hold" and a.dr:  # which DR draws drop the box
    box = env.scene["lunchbox"]; half = env.sim.model.geom_size[:, box.indexing.geom_ids[0]]
    mass = env.sim.model.body_mass[:, box.indexing.body_ids[0]]; fr = env.sim.model.geom_friction[:, box.indexing.geom_ids[0], 0]
    for nm, x in (("half_x", half[:, 0]), ("half_y", half[:, 1]), ("half_z", half[:, 2]), ("mass", mass), ("friction", fr)):
        qs = x.quantile(torch.tensor([0.33, 0.66], device=dev))
        bins = [x <= qs[0], (x > qs[0]) & (x <= qs[1]), x > qs[1]]
        print(f"DRCORR {nm}: held rate low/mid/high third = " + " / ".join(f"{float(g[b].float().mean()):.2f}" for b in bins) + f"  (range {float(x.min()):.4f}-{float(x.max()):.4f})")
if a.mode == "hold":
    hi = ml0 >= 0.25
    print(f"HOLD dr={a.dr} n={n}: start h median {float(h0.median())*100:.1f} cm (range {float(h0.min())*100:.1f}-{float(h0.max())*100:.1f}); "
          f"grasped after 2 s {float(g.float().mean()):.3f}; box slip median {float((h0 - s['h']).median())*1000:.1f} mm p95 {float((h0 - s['h']).quantile(.95))*1000:.1f} mm; "
          f"start stage=over-target among start h>=25cm {float((st0[hi]==2).float().mean()):.3f} (n={int(hi.sum())}); d median {float(s['d'].median())*100:.2f} cm; tilt median {float(s['tilt'].median()):.1f}")
else:
    hi = ml0 >= 0.25
    print(f"{a.mode.upper()} dr={a.dr}: reached done {float(done_any.float().mean()):.3f} (start h>=25: {float(done_any[hi].float().mean()):.3f}); "
          f"done at end {float((s['stage']==4).float().mean()):.3f}; return mean {float(ret.mean()):.1f} (start h>=25: {float(ret[hi].mean()):.1f}, <25: {float(ret[~hi].mean()):.1f})")
