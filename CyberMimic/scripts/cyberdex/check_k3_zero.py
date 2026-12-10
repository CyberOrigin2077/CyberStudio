"""K3 check before training: zero residual (= the D3 reference replayed through the residual action) on many envs.
Modes: nominal (play cfg, from the reference start) and train (training cfg: carton xy noise, friction DR, tape force
1-3 N, reference state initialisation). Reports success, carton push, knife-left distance, termination causes."""
import os, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um, k3_mdp as k3

for mode in os.environ.get("MODES", "nominal,train").split(","):
    cfg = load_env_cfg(os.environ.get("TASK", "Dex-Cut-Cyberdex2-K3"), play=(mode == "nominal")); cfg.scene.num_envs = int(os.environ.get("N", 256)); cfg.auto_reset = False
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset(); n = env.num_envs; dev = env.device
    A = env.action_manager.total_action_dim; z = torch.zeros(n, A, device=dev)
    alive = torch.ones(n, dtype=torch.bool, device=dev); cause = {}; disp = torch.zeros(n, device=dev); kl = torch.full((n,), 9.0, device=dev)
    k0 = env._k3_k.clone(); ret = torch.zeros(n, device=dev)
    tm = env.termination_manager
    for step in range(int(env.max_episode_length)):
        if step and ((te | tr) & ~d).any(): env.reset(env_ids=((te | tr) & ~d).nonzero().flatten())
        _, r, te, tr, _ = env.step(z)
        ret += torch.where(alive, r, torch.zeros_like(r))
        disp = torch.where(alive, torch.maximum(disp, um.carton_disp_penalty(env)), disp)
        kl = torch.where(alive, torch.minimum(kl, cm.left_knife_dist(env)), kl)
        d = (te | tr) & alive
        for name in tm.active_terms:
            m = tm.get_term(name).bool() & d
            if m.any(): cause[name] = cause.get(name, 0) + int(m.sum())
        alive &= ~d
        if not alive.any(): break
        if d.any(): env.reset(env_ids=((te | tr)).nonzero().flatten())
    cause["still alive"] = int(alive.sum())
    print(f"{mode}: n {n} | causes {cause} | success {cause.get('success', 0) / n:.3f} | carton push median {disp.median()*1000:.1f} mm p95 {disp.quantile(0.95)*1000:.1f} | "
          f"knife-left min {kl.min()*100:.1f} cm, <3 cm {float((kl < 0.03).float().mean()):.3f} | return median {ret.median():.1f} | start phase median {int(k0.float().median())}/{k3.K}", flush=True)
    del env
