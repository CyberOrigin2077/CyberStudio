"""K3 policy eval: same statistics as check_k3_zero.py but with the trained policy (mean actions), 1024 envs.
Also: residual magnitude (mean |a|), left tip error and knife error to the reference (median over alive steps)."""
import os
from dataclasses import asdict
import torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um, k3_mdp as k3

for mode in os.environ.get("MODES", "nominal,train").split(","):
    cfg = load_env_cfg(os.environ.get("TASK", "Dex-Cut-Cyberdex2-K3"), play=(mode == "nominal")); cfg.scene.num_envs = 1024; cfg.auto_reset = False
    if mode == "train": cfg.events["reset_k3"].params["p_start"] = float(os.environ.get("PSTART", 1.0))  # train DR; PSTART<1 = random phase starts as in training
    env = ManagerBasedRlEnv(cfg, device="cuda:0")
    rl = lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=3000, experiment_name="eval")
    venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions); runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
    runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = runner.get_inference_policy(device="cuda:0")
    venv.reset(); obs = venv.get_observations(); n, dev = env.num_envs, env.device; tm = env.termination_manager
    alive = torch.ones(n, dtype=torch.bool, device=dev); cause = {}; disp = torch.zeros(n, device=dev); kl = torch.full((n,), 9.0, device=dev)
    t_end = torch.full((n,), float("nan"), device=dev); amag, lerr, kerr, kend = [], [], [], []
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): a = pol(obs)
        if os.environ.get("STOCH"): a = a + runner.alg.actor.distribution.std_param.detach().flatten() * torch.randn_like(a)
        obs, _, dones, _ = venv.step(a)
        m = alive.clone()
        amag.append(a.clamp(-1, 1)[m].abs().mean(0)); lerr.append(k3.ltip_err(env)[m]); kerr.append(k3.knife_err(env)[m])
        disp = torch.where(m, torch.maximum(disp, um.carton_disp_penalty(env)), disp); kl = torch.where(m, torch.minimum(kl, cm.left_knife_dist(env)), kl)
        d = dones.bool() & m
        for t in tm.active_terms:
            mm = tm.get_term(t).bool() & d
            if mm.any(): cause[t] = cause.get(t, 0) + int(mm.sum())
        t_end = torch.where(d & tm.get_term("success").bool(), torch.full_like(t_end, (step + 1) * env.step_dt), t_end)
        if d.any(): kend.append(env._k3_k[d & tm.get_term("k3_stall").bool()])
        alive &= ~d
        if not alive.any(): break
        if dones.any(): env.reset(env_ids=dones.bool().nonzero().flatten()); obs = venv.get_observations()
    am = torch.stack(amag).mean(0); ke = torch.cat(kend).float()
    if len(ke): print(f"stall at reference step: median {int(ke.median())}, p10 {int(ke.quantile(0.1))}, p90 {int(ke.quantile(0.9))} of {k3.K} (hold starts {k3.K_HOLD}); policy std {[round(float(x),2) for x in runner.alg.actor.distribution.std_param.detach().flatten()]}")
    print(f"{mode}: success {cause.get('success', 0) / n:.3f} | ends {cause} | time median {t_end.nanmedian():.1f} s | push median {disp.median()*1000:.1f} mm p95 {disp.quantile(0.95)*1000:.1f} | "
          f"knife-left min {kl.min()*100:.1f} cm, <3 cm {float((kl < 0.03).float().mean()):.3f} | left tip err median {torch.cat(lerr).median()*100:.1f} cm | knife err median {torch.cat(kerr).median()*1000:.1f} mm | "
          f"|a| left wrist {am[:6].mean():.2f} fingers {am[6:27].mean():.2f} right wrist {am[27:].mean():.2f}", flush=True)
    del env, runner
