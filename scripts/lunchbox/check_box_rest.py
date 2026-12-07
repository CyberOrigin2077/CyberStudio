"""Does a lunchbox left alone on the table stay put? Ablate DR terms to find instability."""
import sys, torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
keep = sys.argv[1]  # comma list of DR events to keep, or "all" / "none"
cfg = task.lunchbox_lift_env_cfg(**task.TRANSPORT_VARIANTS[""]["env"]); cfg.scene.num_envs = 512; cfg.auto_reset = False
cfg.events.pop("reset_pregrasp", None)
dr = ["box_friction", "box_mass", "box_size", "box_com"]
for k in dr:
    if keep != "all" and k not in keep.split(","):
        cfg.events.pop(k, None)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
box = env.scene["lunchbox"]; robot = env.scene["robot"]
nw = env.action_manager._terms["wrist"].action_dim
A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device); A[:, nw] = -1.0  # hand open, still, 15+ cm above
for _ in range(50): env.step(A); env._manual_reset_pending.zero_()  # settle 1 s
p0 = box.data.root_link_pos_w[:, :2].clone(); vmax = torch.zeros(env.num_envs, device=env.device)
for _ in range(500):  # 10 s alone
    env.step(A); env._manual_reset_pending.zero_()
    vmax = torch.maximum(vmax, torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1))
drift = torch.linalg.norm(box.data.root_link_pos_w[:, :2] - p0, dim=-1)
print(f"keep={keep:28s} drift>1cm {float((drift > 0.01).float().mean()):6.1%}  drift>5cm {float((drift > 0.05).float().mean()):6.1%}  "
      f"median drift {float(drift.median()) * 100:.2f} cm  max speed median {float(vmax.median()):.3f} m/s")
env.close()
