"""v4 check: pre-grasp resets are physically sane and liftable by a fixed action."""
import os
os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np, torch
from PIL import Image
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

cfg = task.lunchbox_lift_env_cfg()
cfg.scene.num_envs = 64
cfg.events["reset_pregrasp"].params["prob"] = 1.0
env = ManagerBasedRlEnv(cfg, device="cuda:0")
env.reset()
robot, box = env.scene["robot"], env.scene["lunchbox"]
names = tuple(mdp.PREGRASP_FINGER_POS)
fid, _ = robot.find_joints(names, preserve_order=True)
act_terms = env.action_manager._terms
fingers_term = act_terms["fingers"]
# action that targets the captured grasp pose (absolute targets: default + a * scale)
target = torch.tensor([mdp.PREGRASP_FINGER_POS[k] for k in names], device=env.device)
open_pose = robot.data.default_joint_pos[0, fid]
a_f = ((target - open_pose) / 2.0 + 0.15).clamp(-1, 1)  # a bit past the contact pose: squeeze
order = [fingers_term._target_names.index(n) if hasattr(fingers_term, "_target_names") else i for i, n in enumerate(names)]
n_w = act_terms["wrist"].action_dim
A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device)
A[:, n_w:][:, order] = a_f
h_hist, v_hist = [], []
r = mujoco.Renderer(env.sim.mj_model, 300, 400)
for t in range(150):
    if t >= 50:
        A[:, 2] = 1.0  # wrist z up at 0.3 m/s
    else:
        A[:, 2] = 0.0
    env.step(A); env._manual_reset_pending.zero_()
    h_hist.append(mdp.box_height(env).clone()); v_hist.append(torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1).clone())
h = torch.stack(h_hist); v = torch.stack(v_hist)
print("max box speed in first 10 steps (m/s):", float(v[:10].max()))
print("box height after squeeze (t=1.0 s) mean cm:", float(h[49].mean() * 100))
print("box height after lifting (t=3.0 s): mean cm", float(h[-1].mean() * 100), " lifted >5cm:", float((h[-1] > 0.05).float().mean()))
print("grasped at end:", float(mdp.is_grasped(env).float().mean()))
env.close()
