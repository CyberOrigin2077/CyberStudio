"""K3 pre-training check of the staged starts (Dex-Cut-Wuji2-kb, training DR, 1024 envs): hold for 2 s
(left fingers at the grip targets, wrists zero relative action). Gripped starts must stay gripped, carton still,
knife starts must stay in the slot, no tape cell may change, no termination."""
import torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um
cfg = load_env_cfg("Dex-Cut-Wuji2-kb"); cfg.scene.num_envs = 1024
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
dev = env.device; n = env.num_envs
grip0 = cm.left_grip(env).bool()
tip0 = cm.knife_tip_carton(env)
knife0 = (tip0[:, 0] - 0.0595).abs() < 0.01
L = env.scene["left"]
lf = L.find_joints([".*_finger.*"], preserve_order=True)[0]
a = torch.zeros(n, env.action_manager.total_action_dim, device=dev)
a[:, 6:26] = ((torch.tensor(cm.GRIP_LEFT_TARGET, device=dev) - L.data.default_joint_pos[:, lf]) / 1.5).clamp(-1, 1)
# apply finger targets only where the hand started gripping; others open (zero = default pose)
a[~grip0, 6:26] = 0
term = torch.zeros(n, dtype=torch.bool, device=dev)
for step in range(100):
    prev_tape = env._tape.clone()
    _, r, te, tr, _ = env.step(a); term |= te
    newc = env._tape & ~prev_tape
    if newc.any() and step < 100:
        e = int(newc.any(1).nonzero()[0]); c = int(newc[e].nonzero()[0])
        print(f"  step {step}: {int(newc.any(1).sum())} envs got a new cell; e.g. env {e} cell {c}, tip {[round(v*1000,2) for v in cm.knife_tip_carton(env)[e].tolist()]} mm, prev {[round(v*1000,2) for v in env._tip_prev[e].tolist()]}")
g = cm.left_grip(env).bool(); tip = cm.knife_tip_carton(env); disp = um.carton_disp_penalty(env)
print(f"gripped starts {int(grip0.sum())}/{n} ({grip0.float().mean():.1%}); knife starts {int(knife0.sum())} ({knife0.float().mean():.1%})")
print(f"after 2 s: still gripped {g[grip0].float().mean():.1%}; carton disp (gripped) median {disp[grip0].median()*1000:.2f} mm, "
      f"95% {disp[grip0].quantile(0.95)*1000:.2f} mm; knife tip drift (knife starts) max {(tip-tip0)[knife0].norm(dim=-1).max()*1000:.2f} mm, "
      f"still in slot {cm._in_slot(tip)[knife0].float().mean():.1%}")
print(f"tape: envs with cut cells {int(env._tape.any(1).sum())}, cells per such env max {int(env._tape.sum(1).max())}, knife-start tip drift x mean {(tip-tip0)[knife0][:,0].mean()*1000:.2f} mm; terminations {int(term.sum())}; "
      f"min knife-left (gripped) {cm.left_knife_dist(env)[grip0].min()*100:.1f} cm")
d = (tip - tip0)[knife0]
print("knife starts: tip0 median mm", [round(float(x)*1000,2) for x in tip0[knife0].median(0).values], "end median", [round(float(x)*1000,2) for x in tip[knife0].median(0).values],
      "end p5/p95 z", round(float(tip[knife0][:,2].quantile(0.05))*1000,2), round(float(tip[knife0][:,2].quantile(0.95))*1000,2))
