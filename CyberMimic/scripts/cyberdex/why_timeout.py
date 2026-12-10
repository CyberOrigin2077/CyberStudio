"""Why did trk3-s7 it100 time out: per-step clock k, stall counter, tool error (nominal, mean action)."""
import os
from dataclasses import asdict
import torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm
TASK = "Dex-Track-Cut2"; N = 256
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = load_rl_cfg(TASK)
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0")
pol = runner.get_inference_policy(device="cuda:0"); venv.reset(); obs = venv.get_observations()
K = env._tr["K"]; maxstall = torch.zeros(N, device=env.device, dtype=torch.long); adv_n = torch.zeros(N, device=env.device)
for step in range(int(env.max_episode_length) + 1):
    with torch.no_grad(): obs, r, dones, _ = venv.step(pol(obs))
    maxstall = torch.maximum(maxstall, env._tr_stall); adv_n += env._tr_dk
    if step % 100 == 0 or dones.any():
        e = tm.tool_err(env); ep, _ = tm.obj_err(env)
        print(f"step {step} | k med {env._tr_k.float().median():.0f}/{K-1} min {env._tr_k.min()} max {env._tr_k.max()} | stall med {env._tr_stall.float().median():.0f} max-so-far med {maxstall.float().median():.0f} | "
              f"tool err med {e.median()*1000:.1f} mm, frac <1cm {(e < 0.01).float().mean():.2f} | obj err med {ep.median()*1000:.1f} mm | state err med {tm.state_err(env).median():.3f} | dones {int(dones.sum())}", flush=True)
    if dones.any(): break
print("advanced steps median", adv_n.median().item(), "of", step + 1)
