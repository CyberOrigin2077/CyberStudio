"""Where/when is the knife < 3 cm from the left hand? (kb-s7 final policy, mean actions, nominal)"""
import collections, sys
from dataclasses import asdict
import torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from dex_supermimic.tasks.unbox.cut_env_cfg import cut_env_cfg
from dex_supermimic.tasks.unbox import cut_mdp as cm
ck = sys.argv[1]
cfg = cut_env_cfg(play=True); cfg.scene.num_envs = 1024; cfg.seed = 0; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0")
rl = lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="eval")
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); runner.load(ck, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
policy = runner.get_inference_policy(device="cuda:0")
venv.reset(); obs = venv.get_observations()
L, R = env.scene["left"], env.scene["right"]
names = list(L.body_names) + list(L.site_names)
n, dt = env.num_envs, float(env.step_dt)
dmin = torch.full((n,), 9.0, device=env.device); t_at = torch.zeros(n, device=env.device); pt_at = torch.zeros(n, dtype=torch.long, device=env.device)
ks_at = torch.zeros(n, dtype=torch.long, device=env.device); tip_at = torch.zeros(n, 3, device=env.device); cut_at = torch.zeros(n, device=env.device)
steps_close = torch.zeros(n, device=env.device); alive = torch.ones(n, dtype=torch.bool, device=env.device)
for step in range(int(env.max_episode_length)):
    with torch.no_grad(): obs, _, dones, _ = venv.step(policy(obs))
    k = R.data.site_pos_w[:, env._knife_sites]; pts = torch.cat([L.data.body_link_pos_w, L.data.site_pos_w], dim=1)
    D_ = torch.cdist(k, pts)  # N,2,P
    d, flat = D_.flatten(1).min(1)
    better = alive & (d < dmin)
    dmin = torch.where(better, d, dmin); t_at = torch.where(better, torch.full_like(t_at, (step + 1) * dt), t_at)
    pt_at = torch.where(better, flat % pts.shape[1], pt_at); ks_at = torch.where(better, flat // pts.shape[1], ks_at)
    tip_at = torch.where(better.unsqueeze(1), cm.knife_tip_carton(env), tip_at); cut_at = torch.where(better, cm.cut_fraction(env).flatten(), cut_at)
    steps_close += (alive & (d < 0.03)).float()
    alive &= ~dones.bool()
    if not alive.any(): break
    if dones.any(): env.reset(env_ids=dones.bool().nonzero().flatten()); obs = venv.get_observations()
c = dmin < 0.03
print(f"episodes with min < 3 cm: {int(c.sum())}/{n}; min dist quantiles 5/50/95 (cm): {[round(float(x)*100,1) for x in dmin.quantile(torch.tensor([.05,.5,.95],device=dmin.device))]}")
print(f"time at min (s), close episodes: quantiles 10/50/90 {[round(float(x),2) for x in t_at[c].quantile(torch.tensor([.1,.5,.9],device=c.device))]}")
print(f"cut fraction at min, close episodes: 10/50/90 {[round(float(x),3) for x in cut_at[c].quantile(torch.tensor([.1,.5,.9],device=c.device))]}")
print(f"tip (carton frame, mm) at min, close episodes median {[round(float(x)*1000) for x in tip_at[c].median(0).values]} p10 {[round(float(x)*1000) for x in tip_at[c].quantile(0.1,0)]} p90 {[round(float(x)*1000) for x in tip_at[c].quantile(0.9,0)]}")
print(f"time steps < 3 cm per close episode: median {float(steps_close[c].median())*dt:.2f} s")
print("closest left point:", collections.Counter(names[i] for i in pt_at[c].tolist()).most_common(6))
print("knife point (0=tip, 1=mid):", collections.Counter(ks_at[c].tolist()))
