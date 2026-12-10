import torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
torch.manual_seed(0)
v = task.PLACE_VARIANTS["-m3f-a"]
cfg = task.lunchbox_lift_env_cfg(play=False, **v["env"])
for k in [k for k, e in cfg.events.items() if e.mode != "reset"]: cfg.events.pop(k)
cfg.events["reset_pregrasp"].params.update(prob=0.0, inair_prob=1.0)
cfg.scene.num_envs = 64; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
robot = env.scene["robot"]; box = env.scene["lunchbox"]
fterm = env.action_manager._terms["fingers"]; wterm = env.action_manager._terms["wrist"]
wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
print("events order:", list(cfg.events.keys()))
print("after reset (pre-step): box z", box.data.root_link_pos_w[:4, 2].tolist(), "wrist q", robot.data.joint_pos[0, wids].tolist())
for t in range(8):
    af = torch.zeros(64, fterm.action_dim, device="cuda:0"); af[:, 0] = 1.0
    env.step(torch.cat([torch.zeros(64, 6, device="cuda:0"), af], -1)); env._manual_reset_pending.zero_()
    s = mdp.place_state(env)
    print(t, "h", [round(x*100,1) for x in s["h"][:4].tolist()], "grasped", mdp.is_grasped(env)[:4].tolist(), "contacts", s["contacts"][0].int().tolist(),
          "tilt", [round(x,1) for x in s["tilt"][:4].tolist()], "wrist z", round(float(robot.data.joint_pos[0, wids[2]]),3), "ep_len", int(env.episode_length_buf[0]))
