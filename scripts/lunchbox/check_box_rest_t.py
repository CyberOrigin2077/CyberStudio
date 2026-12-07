"""Rest-drift check with COM shift done via pseudo_inertia(t_range) instead of body_com_offset."""
import math, sys, torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
t = float(sys.argv[1])
cfg = task.lunchbox_lift_env_cfg(**task.TRANSPORT_VARIANTS[""]["env"]); cfg.scene.num_envs = 512; cfg.auto_reset = False
cfg.events.pop("reset_pregrasp", None); cfg.events.pop("box_com", None)
cfg.events["box_mass"].params["t_range"] = (-t, t)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
box = env.scene["lunchbox"]; bid = box.indexing.body_ids[0]
ipos = env.sim.model.body_ipos[:, bid]
print(f"COM offset |x|,|y|,|z| max over envs (cm): {(ipos.abs().amax(0) * 100).round(decimals=2).tolist()}  mass range g: {float(env.sim.model.body_mass[:, bid].min())*1000:.0f}-{float(env.sim.model.body_mass[:, bid].max())*1000:.0f}")
nw = env.action_manager._terms["wrist"].action_dim
A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device); A[:, nw] = -1.0
for _ in range(50): env.step(A); env._manual_reset_pending.zero_()
p0 = box.data.root_link_pos_w[:, :2].clone(); vmax = torch.zeros(env.num_envs, device=env.device)
for _ in range(500):
    env.step(A); env._manual_reset_pending.zero_()
    vmax = torch.maximum(vmax, torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1))
drift = torch.linalg.norm(box.data.root_link_pos_w[:, :2] - p0, dim=-1)
print(f"t_range +-{t}: drift>1cm {float((drift > 0.01).float().mean()):.1%}  median drift {float(drift.median())*100:.2f} cm  max speed median {float(vmax.median()):.3f} m/s")
env.close()
