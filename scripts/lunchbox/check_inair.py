"""v6b check: in-air starts are physically sane and holdable with closure alone."""
import torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
cfg = task.lunchbox_lift_env_cfg(**task.VARIANTS["-v6b"]["env"]); cfg.scene.num_envs = 256; cfg.auto_reset = False
cfg.events["reset_pregrasp"].params.update(prob=0.0, inair_prob=1.0)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
box = env.scene["lunchbox"]
nw = env.action_manager._terms["wrist"].action_dim
A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
A[:, nw] = 1.0  # closure = 1 (squeeze), wrist still, no residuals
print("initial box height cm mean:", float(mdp.box_height(env).mean() * 100))
vmax = 0.0
for t in range(100):
    env.step(A); env._manual_reset_pending.zero_()
    if t < 5:
        vmax = max(vmax, float(torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1).max()))
h = mdp.box_height(env)
print("max box speed first 5 steps:", round(vmax, 3))
print("after 2 s: held in 8-20 cm band and grasped:", float(((h > 0.08) & (h < 0.20) & mdp.is_grasped(env)).float().mean()), " mean height cm:", float(h.mean() * 100))
env.close()
