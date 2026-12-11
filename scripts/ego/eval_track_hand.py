"""Route A eval, copy of scripts/cyberdex/eval_track.py with HAND (tip error hand, default left) for single-hand tasks (2026-12-11).
Route A eval (generic): zero residual (no CKPT) or a policy (CKPT, mean action), nominal (play cfg) and train DR.
env: TASK (Dex-Track-Cut), CKPT, MODES=nominal,train, N=1024, PSTART (train mode reference-start probability)."""
import os
import dex_supermimic.tasks.track.spray  # noqa  (ego tasks)
from dataclasses import asdict
import torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm

TASK = os.environ.get("TASK", "Dex-Track-Cut"); N = int(os.environ.get("N", 1024)); CK = os.environ.get("CKPT")
for mode in os.environ.get("MODES", "nominal,train").split(","):
    cfg = load_env_cfg(TASK, play=(mode == "nominal")); cfg.scene.num_envs = N; cfg.auto_reset = False
    if mode == "train" and os.environ.get("PSTART"):
        cfg.events["reset_track"].params["p_start"] = float(os.environ["PSTART"])
    if os.environ.get("FORCE") and "reset_tape" in cfg.events:  # tape tasks: evaluate at this tape force (trk5 evals)
        cfg.events["reset_tape"].params["force_range"] = (float(os.environ["FORCE"]),) * 2
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; A = env.action_manager.total_action_dim
    venv = RslRlVecEnvWrapper(env, clip_actions=load_rl_cfg(TASK).clip_actions)  # as in training (2026-12-09: was unclipped)
    pol = None
    if CK:
        rl = load_rl_cfg(TASK); runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
        runner.load(CK, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = runner.get_inference_policy(device="cuda:0")
    venv.reset(); obs = venv.get_observations(); rm = env.reward_manager; tmgr = env.termination_manager
    alive = torch.ones(N, dtype=torch.bool, device=dev); ret = torch.zeros(N, device=dev)
    S = {t: torch.zeros(N, device=dev) for t in rm.active_terms}; cause = {}
    k0 = env._tr_k.clone(); kmax = env._tr_k.clone(); objmax = torch.zeros(N, device=dev); dmin = torch.full((N,), 9.0, device=dev)
    tipmax = torch.zeros(N, device=dev); toolm = []; tipm = []; has_tool = env._tr["tool"] is not None
    th = "left" if has_tool else None; tipr = []  # no tool: both hands' tip errors (left in tipm, right in tipr)
    for step in range(int(env.max_episode_length) + 1):
        with torch.no_grad():
            a = pol(obs) if pol is not None else torch.zeros(N, A, device=dev)
        obs, r, dones, _ = venv.step(a)
        for i, t in enumerate(rm.active_terms):
            S[t] += torch.where(alive, rm._step_reward[:, i] * env.step_dt, 0.0)
        ret += torch.where(alive, r, 0.0)
        ep, _ = tm.obj_err(env); objmax = torch.where(alive, torch.maximum(objmax, ep), objmax)
        kmax = torch.where(alive, torch.maximum(kmax, env._tr_k), kmax)
        te = tm.tip_err(env, os.environ.get("HAND", "left")); tipm.append(te[alive])
        if has_tool:
            dmin = torch.where(alive, torch.minimum(dmin, tm.tool_other_dist(env)), dmin); toolm.append(tm.tool_err(env)[alive])
        else:
            tipr.append(tm.tip_err(env, "right")[alive]); toolm.append(torch.zeros(0, device=dev))
        d = dones.bool() & alive
        if d.any():
            for name in tmgr.active_terms:
                hit = tmgr.get_term(name).bool() & d
                if hit.any(): cause[name] = cause.get(name, 0) + int(hit.sum())
                d = d & ~hit
            alive &= ~dones.bool()
        if not alive.any(): break
        if dones.any(): env.reset(env_ids=dones.nonzero().flatten())
    cause["still alive"] = int(alive.sum())
    succ = cause.get("success", 0) / N
    print(f"{mode}: n {N} | causes {cause} | success {succ:.3f} | obj err max median {objmax.median()*1000:.1f} mm p95 {objmax.quantile(0.95)*1000:.1f} | "
          f"tool-other min {dmin.median()*100:.1f} cm, <3 cm {(dmin < 0.03).float().mean():.3f} | tip err median {torch.cat(tipm).median()*1000:.1f} mm | " +
          (f"tool err median {torch.cat(toolm).median()*1000:.1f} mm" if has_tool else f"right tip err median {torch.cat(tipr).median()*1000:.1f} mm, p95 {torch.cat(tipr).quantile(0.95)*1000:.1f}") + f" | 进度 k 中位 {kmax.float().median().item():.0f}/{env._tr['K']} | return median {ret.median():.1f} | start k median {k0.median().item()}", flush=True)
    print(f"{mode} terms (mean per episode): " + ", ".join(f"{t} {float(v.mean()):.1f}" for t, v in S.items()), flush=True)
    env.close()
