import argparse
from dataclasses import asdict
import torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
p = argparse.ArgumentParser(); p.add_argument("--checkpoint"); p.add_argument("--variant"); a = p.parse_args()
v = task.PLACE_VARIANTS[a.variant]
cfg = task.lunchbox_lift_env_cfg(play=True, **v["env"]); cfg.scene.num_envs = 256; cfg.auto_reset = False; cfg.events.pop("reset_pregrasp", None)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = task.lunchbox_ppo_runner_cfg(**v["rl"]); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
r = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); r.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = r.get_inference_policy(device="cuda:0")
obs, _ = venv.reset(); env.common_step_counter = 10**8
with torch.no_grad():
    for t in range(int(env.max_episode_length)):
        act = pol(obs).clamp(-1, 1); obs, _, _, _ = venv.step(act); env._manual_reset_pending.zero_()
        if t % 100 == 99:
            s = mdp.place_state(env); tl = s["tilt"]
            print(f"t {(t+1)*0.02:4.1f}s h {float(s['h'].median())*100:5.1f}cm tilt median {float(tl.median()):5.1f} p10 {float(tl.quantile(.1)):5.1f} p90 {float(tl.quantile(.9)):5.1f} <10deg {float((tl<10).float().mean()):.2f}  wrist z-action median {float(act[:,2].median()):+.2f}  rx {float(act[:,3].median()):+.2f} ry {float(act[:,4].median()):+.2f}")
