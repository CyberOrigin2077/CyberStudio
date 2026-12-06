"""v6b candidate check: on-table starts with fingers at the captured contact pose (blend b).
Reports box launches at reset and how often closure=1 + lifting the wrist succeeds."""
import sys, torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
blend = float(sys.argv[1])
cfg = task.lunchbox_lift_env_cfg(**task.VARIANTS["-v6a"]["env"]); cfg.scene.num_envs = 512; cfg.auto_reset = False
cfg.events["reset_pregrasp"].params.update(prob=1.0, open_blend=blend, inair_prob=0.0)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
box = env.scene["lunchbox"]; nw = env.action_manager._terms["wrist"].action_dim
A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device); A[:, nw] = 1.0
vmax = torch.zeros(env.num_envs, device=env.device)
for t in range(150):
    A[:, 2] = 1.0 if t >= 25 else 0.0  # lift wrist from 0.5 s at 0.3 m/s
    env.step(A); env._manual_reset_pending.zero_()
    if t < 5: vmax = torch.maximum(vmax, torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1))
h = mdp.box_height(env)
print(f"blend {blend}: launched at reset (>0.5 m/s in first 5 steps) {float((vmax > 0.5).float().mean()):.1%}; "
      f"after 3 s held in 8-20 cm band {float(((h > 0.08) & (h < 0.20) & mdp.is_grasped(env)).float().mean()):.1%}; any lift >3 cm {float((h > 0.03).float().mean()):.1%}")
env.close()
