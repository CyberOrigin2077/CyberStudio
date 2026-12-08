"""Capture the finger joint pose of a real held grasp: start in pregrasp on the table, close 1.5 s, lift 10 cm over 2 s."""
import torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
torch.manual_seed(0)
v = task.PLACE_VARIANTS["-m3f-a"]
cfg = task.lunchbox_lift_env_cfg(play=False, **v["env"])
for k in [k for k, e in cfg.events.items() if e.mode != "reset"]: cfg.events.pop(k)
cfg.events["reset_pregrasp"].params.update(prob=1.0, inair_prob=0.0)
cfg.scene.num_envs = 256; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
robot = env.scene["robot"]; fterm = env.action_manager._terms["fingers"]; wterm = env.action_manager._terms["wrist"]
wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
names = tuple(mdp.PREGRASP_FINGER_POS); fids, _ = robot.find_joints(names, preserve_order=True)
n = 256; q0 = robot.data.joint_pos[:, wids].clone(); wscale = torch.tensor([0.006] * 3 + [0.03] * 3, device="cuda:0")
for t in range(175):
    T = q0.clone(); T[:, 2] += 0.10 * min(max((t - 75) / 100, 0), 1)
    aw = ((T - robot.data.joint_pos[:, wids]) / wscale).clamp(-1, 1)
    af = torch.zeros(n, fterm.action_dim, device="cuda:0"); af[:, 0] = 1.0
    env.step(torch.cat([aw, af], -1)); env._manual_reset_pending.zero_()
s = mdp.place_state(env); g = mdp.is_grasped(env)
fp = robot.data.joint_pos[:, fids]
print("held fraction", float(g.float().mean()), "h median", float(s["h"].median()), "tilt median", float(s["tilt"].median()))
m = fp[g].mean(0); sd = fp[g].std(0)
print("HELD_FINGER_POS = {"); [print(f'    "{k}": {float(m[i]):.4f},  # sd {float(sd[i]):.4f}') for i, k in enumerate(names)]; print("}")
print("pregrasp:", {k: round(v_, 3) for k, v_ in mdp.PREGRASP_FINGER_POS.items()})
