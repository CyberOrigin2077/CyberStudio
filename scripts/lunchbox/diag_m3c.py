"""M3c diagnosis: per-term reward return of the policy's own rollouts + trajectory summary over time."""
import argparse, json
from dataclasses import asdict
import numpy as np, torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp

p = argparse.ArgumentParser(); p.add_argument("--checkpoint"); p.add_argument("--variant"); p.add_argument("--num-envs", type=int, default=256)
a = p.parse_args(); torch.manual_seed(0)
v = task.PLACE_VARIANTS[a.variant]
cfg = task.lunchbox_lift_env_cfg(play=True, **v["env"]); cfg.scene.num_envs = a.num_envs; cfg.auto_reset = False
cfg.events.pop("reset_pregrasp", None)
env = ManagerBasedRlEnv(cfg, device="cuda:0")
rl = task.lunchbox_ppo_runner_cfg(**v["rl"]); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); runner.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
pol = runner.get_inference_policy(device="cuda:0")
rm = env.reward_manager; names = rm.active_terms
obs, _ = venv.reset(); env.common_step_counter = 10**8  # penalties at full weight, as at the end of training
H = int(env.max_episode_length); dt = float(env.step_dt)
ret = torch.zeros(a.num_envs, len(names), device="cuda:0"); bystage = torch.zeros(5, len(names), device="cuda:0"); cnt = torch.zeros(5, device="cuda:0")
rows = []
with torch.no_grad():
    for t in range(H):
        obs, _, _, _ = venv.step(pol(obs).clamp(-1, 1)); env._manual_reset_pending.zero_()
        r = rm._step_reward * dt; ret += r
        s = mdp.place_state(env); st = s["stage"]
        for k in range(5):
            m = st == k; cnt[k] += m.sum(); bystage[k] += r[m].sum(0)
        if t % 50 == 49:
            g = mdp.is_grasped(env).float()
            rows.append(dict(t=round((t+1)*dt,1), h_cm=round(float(s["h"].median())*100,1), d_cm=round(float(s["d"].median())*100,1),
                             grasped=round(float(g.mean()),2), stage=[round(float((st==k).float().mean()),2) for k in range(5)]))
print("TRAJ"); [print(r) for r in rows]
print("RETURN per term (mean over episodes)")
for i, nme in enumerate(names): print(f"  {nme:24s} {float(ret[:, i].mean()):8.2f}   per-step by stage " + " ".join(f"{float(bystage[k,i]/max(cnt[k],1)):7.4f}" for k in range(5)))
print("steps per stage", [int(c) for c in cnt.tolist()], "total", float(ret.sum(1).mean()))
