"""Smoke test of Dex-Unbox-Wuji2: build env, random actions, check shapes / NaN / speed / resets, scripted flap check."""
import time, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import mdp
cfg = load_env_cfg("Dex-Unbox-Wuji2"); cfg.scene.num_envs = 256
env = ManagerBasedRlEnv(cfg, device="cuda:0")
obs, _ = env.reset()
print("obs", {k: tuple(v.shape) for k, v in obs.items()}, "act", env.action_manager.total_action_dim)
print("action terms", env.action_manager.active_terms)
print("flap angles at reset", mdp.flap_angles(env)[0].tolist(), " carton", mdp.carton_pos(env)[0].tolist())
# 1 zero actions 2 s: nothing should move
for _ in range(100): obs, r, te, tr, _ = env.step(torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device))
print("1 zero actions 2 s: max flap |q|", mdp.flap_angles(env).abs().max().item(), " carton disp max mm", mdp.carton_disp_penalty(env).max().item() * 1000,
      " terminated", int(te.sum()), " reward mean", r.mean().item())
# 2 random actions 10 s
t = time.time(); nres = 0; bad = 0
for _ in range(500):
    a = torch.rand(env.num_envs, env.action_manager.total_action_dim, device=env.device) * 2 - 1
    obs, r, te, tr, _ = env.step(a); nres += int((te | tr).sum())
    bad += int(~torch.isfinite(obs["actor"]).all()) + int(~torch.isfinite(r).all())
dt = time.time() - t
print(f"2 random 500 steps x 256 envs: {500*256/dt:.0f} env-steps/s, resets {nres}, non-finite {bad}, "
      f"max flap {mdp.flap_angles(env).max().item():.2f} rad, reward mean {r.mean().item():.3f}")
print("reward terms", env.reward_manager.active_terms)
# 3 force a flap open in sim state -> reward terms respond
c = env.scene["carton"]; ids = mdp._flap_ids(env)
env.reset()
q = torch.zeros(env.num_envs, 4, device=env.device); q[:, :2] = 2.2
c.write_joint_state_to_sim(q, torch.zeros_like(q), joint_ids=ids); env.sim.forward()
print("3 majors set 2.2 rad: majors", mdp.majors_open_progress(env)[0].item(), " minors", mdp.minors_open_progress(env)[0].item(), " all_open", mdp.all_open(env)[0].item())
q[:, 2:] = 2.2; c.write_joint_state_to_sim(q, torch.zeros_like(q), joint_ids=ids); env.sim.forward()
print("3 all set 2.2: minors", mdp.minors_open_progress(env)[0].item(), " all_open", mdp.all_open(env)[0].item())
