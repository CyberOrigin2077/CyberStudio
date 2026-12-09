"""K3 reward audit: constant residuals added to the reference (play cfg, from the reference start, 64 envs each).
Actions: a[0:6] left wrist (tx ty tz rx ry rz, 1 = 1.5 cm / 0.1 rad), a[6:27] left fingers (1 = 0.3 rad), a[27:33]
right wrist. Applied from the hold phase on (k >= K_HOLD) unless noted."""
import os, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um, k3_mdp as k3

def beh(name, a, k, gen):
    if name == "A_reference": return a
    if name == "B_left_palm_up_on_top": a[:, 2] = 1.0; a[:, 6:27] = -1.0  # wrist 1.5 cm up, fingers opened 0.3 rad
    if name == "C_left_fingers_open": a[:, 6:27] = -1.0
    if name == "D_left_wrist_away_x": a[:, 0] = 1.0  # left hand 1.5 cm away along +x (off the end)
    if name == "E_knife_high": a[:, 29] = 1.0  # right wrist 1.5 cm up: blade above the slot
    if name == "F_knife_off_seam_y": a[:, 28] = 0.5  # right wrist 7.5 mm along y
    if name == "G_jitter_all": a = torch.randint(0, 2, a.shape, device=a.device, generator=gen).float() * 2 - 1; return a
    if name == "H_jitter_small": a = (torch.rand(a.shape, device=a.device, generator=gen) - 0.5) * 0.6; return a
    return a * (k >= k3.K_HOLD).float().unsqueeze(1) if name[0] in "BCD" else a

cfg = load_env_cfg(os.environ.get("TASK", "Dex-Cut-Cyberdex2-K3"), play=True); cfg.scene.num_envs = 64; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; A = env.action_manager.total_action_dim; tm = env.termination_manager
gen = torch.Generator(device=dev); gen.manual_seed(0)
for name in ["A_reference", "B_left_palm_up_on_top", "C_left_fingers_open", "D_left_wrist_away_x", "E_knife_high", "F_knife_off_seam_y", "G_jitter_all", "H_jitter_small"]:
    env.reset(); n = env.num_envs; alive = torch.ones(n, dtype=torch.bool, device=dev); ret = torch.zeros(n, device=dev); cause = {}
    sums = {t: torch.zeros(n, device=dev) for t in env.reward_manager.active_terms}; cut = torch.zeros(n, device=dev); disp = torch.zeros(n, device=dev)
    for step in range(int(env.max_episode_length)):
        a = beh(name, torch.zeros(n, A, device=dev), env._k3_k, gen)
        _, r, te, tr, _ = env.step(a)
        for i, t in enumerate(env.reward_manager.active_terms): sums[t] += torch.where(alive, env.reward_manager._step_reward[:, i] * env.step_dt, 0.0)
        ret += torch.where(alive, r, 0.0); d = (te | tr) & alive
        cut = torch.where(alive, cm.cut_fraction(env), cut); disp = torch.where(alive, torch.maximum(disp, um.carton_disp_penalty(env)), disp)
        for t in tm.active_terms:
            m = tm.get_term(t).bool() & d
            if m.any(): cause[t] = cause.get(t, 0) + int(m.sum())
        alive &= ~d
        if not alive.any(): break
        if d.any(): env.reset(env_ids=d.nonzero().flatten())
    top = {t: round(float(v.mean()), 1) for t, v in sums.items() if abs(float(v.mean())) > 0.05}
    print(f"{name}: return {ret.mean():.1f} | cut {cut.mean():.2f} | push {disp.median()*1000:.1f} mm | end {cause} | {top}", flush=True)
