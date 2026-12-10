"""U2 reward audit for Dex-Unbox-Wuji2: scripted flap / carton states (teleported every step, hands idle),
15 s episodes; total return and per-term returns must order the behaviours correctly."""
import math, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import mdp
from mjlab.utils.lab_api.math import quat_from_euler_xyz

cfg = load_env_cfg("Dex-Unbox-Wuji2"); cfg.scene.num_envs = 1
for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
cfg.events["reset_carton"].params = {"xy_range": 0.0, "yaw_range": 0.0}
env = ManagerBasedRlEnv(cfg, device="cuda:0")
N = int(cfg.episode_length_s / env.step_dt)
c = env.scene["carton"]; ids = mdp._flap_ids(env)

def ramp(t, t0, dur, q):  # angle at time t
    return q * min(1.0, max(0.0, (t - t0) / dur))

def run(name, flaps, disp=0.0, tilt=0.0, tilt_t=None):
    """flaps: list of 4 (t0, q) or None; ramp 2 s. disp: carton slid this far in x by the end (linear from 2 s)."""
    env.reset(); ret = 0.0; terms = {k: 0.0 for k in env.reward_manager.active_terms}; steps = 0
    for i in range(N):
        t = i * env.step_dt
        q = torch.tensor([[ramp(t, f[0], 2.0, f[1]) if f else 0.0 for f in flaps]], device=env.device)
        c.write_joint_state_to_sim(q, torch.zeros_like(q), joint_ids=ids)
        root = torch.zeros(1, 13, device=env.device); root[:, :3] = env.scene.env_origins
        root[:, 0] += disp * min(1, max(0, (t - 2) / 8)); root[:, 2] += 0.001
        tl = tilt if (tilt_t is not None and t >= tilt_t) else 0.0
        root[:, 3:7] = quat_from_euler_xyz(torch.tensor([tl], device=env.device), torch.zeros(1, device=env.device), torch.zeros(1, device=env.device))
        c.write_root_state_to_sim(root)
        _, r, te, tr, _ = env.step(torch.zeros(1, env.action_manager.total_action_dim, device=env.device))
        ret += r.item(); steps += 1
        for k in terms: terms[k] += env.reward_manager._step_reward[0, env.reward_manager.active_terms.index(k)].item() * env.step_dt
        if te.any(): break
    print(f"{name:42s} return {ret:8.2f}  steps {steps:4d}  " + " ".join(f"{k}={v:.2f}" for k, v in terms.items() if abs(v) > 0.005))
    return ret

O = 2.2
R = {}
R["none"] = run("A nothing", [None] * 4)
R["one_major"] = run("B one major open", [(1, O), None, None, None])
R["majors_vert"] = run("C both majors to 90 deg only", [(1, math.pi / 2 - 0.01), (1, math.pi / 2 - 0.01), None, None])
R["majors"] = run("D both majors open", [(1, O), (1, O), None, None])
R["three"] = run("E majors + one minor", [(1, O), (1, O), (3, O), None])
R["all"] = run("F all four open", [(1, O), (1, O), (3, O), (3, O)])
R["all_late"] = run("G all four, 8 s later", [(9, O), (9, O), (11, O), (11, O)])
R["all_push5"] = run("H all four, carton slid 5 cm", [(1, O), (1, O), (3, O), (3, O)], disp=0.05)
R["all_push12"] = run("I all four, carton slid 12 cm", [(1, O), (1, O), (3, O), (3, O)], disp=0.12)
R["tip_none"] = run("J tip carton at 1 s (no flaps)", [None] * 4, tilt=0.8, tilt_t=1.0)
R["tip_after_majors"] = run("K majors open then tip at 4 s", [(1, O), (1, O), None, None], tilt=0.8, tilt_t=4.0)
R["majors_tip_vs"] = R["majors"]
checks = [
    ("F all > E three", R["all"] > R["three"]), ("E three > D majors", R["three"] > R["majors"]),
    ("D majors > C 90deg", R["majors"] > R["majors_vert"]), ("D majors > B one", R["majors"] > R["one_major"]),
    ("B one > A none", R["one_major"] > R["none"]), ("F early > G late", R["all"] > R["all_late"]),
    ("F > H push5 > I push12", R["all"] > R["all_push5"] > R["all_push12"]),
    ("H push5 > D majors (5 cm push still worth finishing)", R["all_push5"] > R["majors"]),
    ("A none > J tip by >= 5", R["none"] - R["tip_none"] >= 5), ("D majors > K majors+tip", R["majors"] > R["tip_after_majors"]),
]
for n, ok in checks: print(("PASS " if ok else "FAIL ") + n)
