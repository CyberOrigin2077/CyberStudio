"""D4: demo starts hold still for 2 s (actions keep the snapshot targets): carton motion, knife tip position, tape
change, knife-left distance, terminations. 64 envs per stage, training cfg (carton xy/yaw noise, friction DR)."""
import os, numpy as np, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um, demo_mdp as dm
for stage, probs in (("hold", (0, 1, 0, 0)), ("slot", (0, 0, 1, 0)), ("mid", (0, 0, 0, 1))):
    cfg = load_env_cfg(os.environ.get("TASK", "Dex-Cut-Cyberdex2-K2a")); cfg.scene.num_envs = 64
    cfg.events["reset_demo_start"].params["probs"] = probs; cfg.events["reset_tape"].params["force_range"] = (2.0, 2.0)
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset(); dev = env.device; A = env.action_manager.total_action_dim
    L = env.scene["left"]; lf = L.find_joints([".*_finger.*"], preserve_order=True)[0]; ldef = L.data.default_joint_pos[:, lf]
    S = dm._snap(stage); a = torch.zeros(64, A, device=dev)
    a[:, 6:27] = (torch.tensor(S["left_target"][6:], dtype=torch.float32, device=dev) - ldef) / 1.5
    tape0 = None; disp = []; kl = []; z = []; term = torch.zeros(64, dtype=torch.bool, device=dev)
    for i in range(int(2.0 / env.step_dt)):
        _, _, te, _, _ = env.step(a); term |= te
        if i == 3: tape0 = env._tape.clone()
        disp.append(um.carton_disp_penalty(env)); kl.append(cm.left_knife_dist(env)); z.append(cm.knife_tip_carton(env)[:, 2])
    disp, kl, z = torch.stack(disp), torch.stack(kl), torch.stack(z)
    print(f"{stage}: carton disp max (median env) {disp.max(0).values.median()*1000:.1f} mm, worst {disp.max()*1000:.1f} mm | knife-left min {kl.min()*100:.1f} cm | "
          f"tip z end median {z[-1].median()*1000:.1f} mm | tape changed in {int((env._tape != tape0).any(1).sum())}/64 | terminated {int(term.sum())} | cut frac {cm.cut_fraction(env).mean():.2f}", flush=True)
    del env
