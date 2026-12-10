"""K3 diagnosis (2026-12-09, before training on the rebuilt hands), Dex-Cut-Cyberdex2-K3b, no training:
 1. freshly initialised policy (seed 42): mean action magnitude on observations of a zero-residual rollout
 2. reward sensitivity: return (1 episode from the reference start, play cfg) vs a constant residual of size e on
    one action group (left wrist / left fingers / right wrist), both signs, e = 0.05 .. 0.5 (1 = full residual)
 3. observation sanity: ref_obs vs actual (knife tip, left tips) along the zero-residual rollout; obs scale"""
import os
from dataclasses import asdict
import torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.unbox import cut_mdp as cm, k3_mdp as k3

TASK = "Dex-Cut-Cyberdex2-K3b"
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = 64; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; A = env.action_manager.total_action_dim
rl = load_rl_cfg(TASK); rl.seed = 42
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions); runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
pol = runner.get_inference_policy(device="cuda:0")
groups = {"left wrist": slice(0, 6), "left fingers": slice(6, 27), "right wrist": slice(27, 33)}

# 1 + 3
SKIP1 = os.environ.get("SKIP1")
venv.reset(); obs = venv.get_observations(); acts = []; dtip = []; dl = []
for step in range(int(env.max_episode_length)):
    with torch.no_grad(): acts.append(pol(obs).clone())
    R = k3._ref(env); k = env._k3_k
    dtip.append(torch.linalg.norm(cm.knife_tip_carton(env) - R["tip"][k], dim=-1)); dl.append(k3.ltip_err(env))
    obs, _, dones, _ = venv.step(torch.zeros(64, A, device=dev))
    if dones.all(): break
a = torch.cat(acts)
for g, sl in groups.items():
    print(f"INIT policy mean action {g}: mean |a| {a[:, sl].abs().mean():.3f}, |mean over steps| max {a[:, sl].mean(0).abs().max():.3f}")
print(f"OBS zero-residual rollout: knife tip vs ref median {torch.cat(dtip).median()*1000:.1f} mm, p95 {torch.cat(dtip).quantile(0.95)*1000:.1f}; left tips vs ref median {torch.cat(dl).median()*1000:.1f} mm")
o = obs["actor"] if isinstance(obs, dict) or hasattr(obs, "keys") else obs
o = o if torch.is_tensor(o) else o["actor"]
print(f"OBS actor dim {o.shape[-1]}, |obs| max {o.abs().max():.1f}, mean {o.abs().mean():.3f}")

# 2
def episode(vec):
    env.reset(); ret = torch.zeros(64, device=dev); alive = torch.ones(64, dtype=torch.bool, device=dev); succ = torch.zeros_like(alive)
    for step in range(int(env.max_episode_length)):
        _, r, te, tr, _ = env.step(vec.expand(64, -1))
        ret += torch.where(alive, r, 0.0); d = (te | tr) & alive
        succ |= d & env.termination_manager.get_term("success").bool(); alive &= ~d
        if not alive.any(): break
        if (te | tr).any(): env.reset(env_ids=(te | tr).nonzero().flatten())
    return float(ret.mean()), float(succ.float().mean())
base = episode(torch.zeros(1, A, device=dev)); print(f"SENS zero residual: return {base[0]:.1f}, success {base[1]:.2f}")
for g, sl in groups.items():
    row = []
    for e in (0.05, 0.1, 0.2, 0.5):
        for sgn in (1, -1):
            v = torch.zeros(1, A, device=dev); v[0, sl] = sgn * e; r, s = episode(v); row.append(f"{sgn*e:+.2f}:{r:.0f}/{s:.2f}")
    print(f"SENS {g} (all components, return/success): " + "  ".join(row), flush=True)
