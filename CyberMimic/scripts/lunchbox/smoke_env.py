"""M0 check: build the mjlab lunchbox env, step it, and sanity-check terms and DR."""
import torch
from mjlab.envs import ManagerBasedRlEnv
import dex_supermimic.tasks.lunchbox as task

cfg = task.lunchbox_lift_env_cfg()
cfg.scene.num_envs = 16
env = ManagerBasedRlEnv(cfg, device="cuda:0")
obs, _ = env.reset()
print("obs shapes:", {k: tuple(v.shape) for k, v in obs.items()})
print("action dim:", env.action_manager.total_action_dim)
m = env.sim.model
box = env.scene["lunchbox"]
gid = box.indexing.geom_ids[0] if hasattr(box.indexing, "geom_ids") else None
print("box mass per env (first 6):", m.body_mass[:6, box.indexing.body_ids[0]].tolist() if hasattr(box.indexing, "body_ids") else "n/a")
if gid is not None:
    print("box friction (first 6):", m.geom_friction[:6, gid, 0].tolist())
    print("box half-size env0..2:", m.geom_size[:3, gid].tolist())
pos = box.data.root_link_pos_w - env.scene.env_origins
print("box start xy (first 4):", pos[:4, :2].tolist())
tot = torch.zeros(env.num_envs, device=env.device)
for t in range(150):
    obs, rew, term, trunc, extras = env.step(torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device))
    tot += rew
print("mean reward over 150 zero-action steps:", float(tot.mean()))
print("reward terms (episode sums logged):", {k: round(float(v.mean()), 4) for k, v in env.reward_manager._episode_sums.items()} if hasattr(env.reward_manager, "_episode_sums") else "n/a")
print("terminated any:", bool(term.any()), "box height mean:", float(task.mdp.box_height(env).mean()))
env.close()
print("SMOKE OK")
