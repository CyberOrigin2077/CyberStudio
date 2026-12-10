"""K3 evaluation (phaseK_cut_plan.md §4): episodes always start from scratch (no staged starts).
Per episode: all tape cut (success), final cut fraction, time to all cut, max carton displacement, min knife-left
distance, safety termination, left grip at the end.
Usage: python scripts/unbox/eval_cut.py --checkpoint model.pt [--condition nominal|train_dr] [--stochastic 0|1]"""
import argparse, json, random
from dataclasses import asdict
import numpy as np, torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from dex_supermimic.tasks.unbox.cut_env_cfg import cut_env_cfg
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um

p = argparse.ArgumentParser()
p.add_argument("--checkpoint", required=True); p.add_argument("--condition", choices=["nominal", "train_dr"], default="nominal")
p.add_argument("--stochastic", type=int, default=0); p.add_argument("--num-envs", type=int, default=1024); p.add_argument("--seed", type=int, default=0)
a = p.parse_args()
random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
import os as _osk
# phaseK2 (2026-12-09): K2=a/b evaluates Dex-Cut-Cyberdex2-K2a/b (cyberdex_pull, 20 s), from scratch: demo starts off
_K2 = _osk.environ.get("K2")
cfg = cut_env_cfg(play=(a.condition == "nominal"), **(dict(hand="cyberdex_pull", k2=_K2, episode_s=20.0) if _K2 else {}))
cfg.events.pop("reset_demo_start", None); cfg.scene.num_envs = a.num_envs; cfg.seed = a.seed; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0")
import os as _os0
vx_slot = []
rl = lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="eval")
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
runner.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
actor = runner.alg.actor; std = actor.distribution.std_param.detach().flatten()
policy = runner.get_inference_policy(device="cuda:0")
n, dev, dt = env.num_envs, env.device, float(env.step_dt)
obs, _ = venv.reset() if isinstance(venv.reset(), tuple) else (venv.get_observations(), None)
obs = venv.get_observations()
alive = torch.ones(n, dtype=torch.bool, device=dev); hit = torch.zeros_like(alive); other_term = torch.zeros_like(alive)
t_all = torch.full((n,), float("nan"), device=dev); disp = torch.zeros(n, device=dev); dmin = torch.full((n,), 9.0, device=dev)
cut = torch.zeros(n, device=dev); grip = torch.zeros(n, device=dev)
for step in range(int(env.max_episode_length)):
    with torch.no_grad():
        act = policy(obs)
        if a.stochastic: act = act + std * torch.randn_like(act)
    import os as _os
    if _os.environ.get("PUSH") and step * dt > 8.0:  # diagnostic: add a scripted -x drift (and optional dz) to the right wrist
        px, pz = (float(v) for v in _os.environ["PUSH"].split(","))
        act = act.clone(); act[:, 26] = px; act[:, 28] = pz
    obs, _, dones, extras = venv.step(act)
    m = alive.clone()
    f = cm.cut_fraction(env).flatten()
    cut = torch.where(m, torch.maximum(cut, f), cut); grip = torch.where(m, cm.left_grip(env).float().flatten(), grip)
    disp = torch.where(m, torch.maximum(disp, um.carton_disp_penalty(env).flatten()), disp)
    dmin = torch.where(m, torch.minimum(dmin, cm.left_knife_dist(env).flatten()), dmin)
    t_all = torch.where(m & t_all.isnan() & (f >= 0.999), torch.full_like(t_all, (step + 1) * dt), t_all)
    term = env.termination_manager.terminated & m
    if term.any():
        hk = env.termination_manager.get_term("knife_hit_left").bool() & term
        # K2c ends the episode at success: not an 'other' termination
        sk = env.termination_manager.get_term("success").bool() & term if "success" in env.termination_manager.active_terms else torch.zeros_like(hk)
        hit |= hk; other_term |= term & ~hk & ~sk
    if __import__("os").environ.get("TRACE") and step % 50 == 0:
        tp = cm.knife_tip_carton(env)[alive]
        print(f"TRACE t {step*dt:5.1f} tip median mm {[round(float(v)*1000) for v in tp.median(0).values]} p10 {[round(float(v)*1000) for v in tp.quantile(0.1,0)]} p90 {[round(float(v)*1000) for v in tp.quantile(0.9,0)]} cut {float(cm.cut_fraction(env).flatten()[alive].mean()):.3f} grip {float(cm.left_grip(env).float().flatten()[alive].mean()):.2f}")
    _v = (cm.knife_tip_carton(env)[:, 0] - _px) / dt if step else None
    if step: vx_slot.append(_v[cm._in_slot(cm.knife_tip_carton(env)) & alive])
    _px = cm.knife_tip_carton(env)[:, 0].clone()
    if _K2:  # demo similarity: left fingertips to the demo hold (mean of 5, carton frame), knife lateral offset in the slot
        from dex_supermimic.tasks.unbox import demo_mdp as _dm
        if step == 0: hold_err = torch.zeros(n, device=dev); lat = []
        if not hasattr(env, "_ltip_ids"): _dm.left_demo_hold(env)
        _tips = _dm._to_carton(env, env.scene["left"].data.site_pos_w[:, env._ltip_ids])
        hold_err = torch.where(m, torch.linalg.norm(_tips - env._hold_tips, dim=-1).mean(-1), hold_err)
        _tp = cm.knife_tip_carton(env); lat.append(_tp[cm._in_slot(_tp) & m, 1].abs())
        if step == 0: side_ok = torch.zeros(n, dtype=torch.bool, device=dev)
        side_ok = torch.where(m, (_tips[:, 0, 1] > 0) & (_tips[:, 1:, 1] < 0).all(-1), side_ok)
    alive &= ~dones.bool()
    if not alive.any(): break
    if dones.any():  # finished episodes are ignored from here on; reset them so step() keeps working
        env.reset(env_ids=dones.bool().nonzero().flatten()); obs = venv.get_observations()
succ = ~t_all.isnan() & ~hit
r = dict(checkpoint=a.checkpoint, condition=a.condition, stochastic=a.stochastic, n=n,
         std_wrist_left=[round(float(x), 3) for x in std[:6]], std_fingers=[round(float(std[6:26].min()), 3), round(float(std[6:26].max()), 3)],
         std_wrist_right=[round(float(x), 3) for x in std[26:32]],
         success=round(float(succ.float().mean()), 3), cut_mean=round(float(cut.mean()), 3), cut_median=round(float(cut.median()), 3),
         time_all_cut_median_s=round(float(t_all[succ].median()), 2) if succ.any() else None,
         carton_disp_median_mm=round(float(disp.median()) * 1000, 1), carton_disp_p95_mm=round(float(disp.quantile(0.95)) * 1000, 1),
         knife_left_min_cm=round(float(dmin.min()) * 100, 1), episodes_knife_left_lt3cm=round(float((dmin < 0.03).float().mean()), 3),
         knife_hit_term=round(float(hit.float().mean()), 3), other_term=round(float(other_term.float().mean()), 3),
         left_grip_end=round(float(grip.mean()), 3))
vs = torch.cat(vx_slot)
if len(vs): print(f"SLOTV in-slot steps {len(vs)}, -vx mm/s quantiles 10/50/90: {[round(float(x)*-1000,1) for x in vs.quantile(torch.tensor([0.9,0.5,0.1],device=vs.device))]}, frac moving -x faster than 2 cm/s {float((vs < -0.02).float().mean()):.3f}, faster than 0.5 cm/s {float((vs < -0.005).float().mean()):.3f}")
if _K2:
    _l = torch.cat(lat)
    r.update(hold_tip_err_median_cm=round(float(hold_err.median()) * 100, 1), thumb_fingers_sides_ok=round(float(side_ok.float().mean()), 3),
             slot_lateral_median_mm=round(float(_l.median()) * 1000, 1) if len(_l) else None)
print("RESULT " + json.dumps(r))
