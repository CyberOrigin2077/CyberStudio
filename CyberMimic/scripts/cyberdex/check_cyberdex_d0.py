"""phaseK2 D0 checks: the cut task on the cyberDexV1 tendon hand (Dex-Cut-Cyberdex, play config, F = 2 N).
  C1 joint ranges: both hands' finger ranges = limits.yaml (placeholders), 21 finger joints per hand
  C2 hold still:   zero action for 2 s -> wrists and carton do not drift, no termination
  C3 knife:        right wrist scripted (left hand idle): knife tip down into the slot at the tape start and along
                   -x -> cut fraction, depth, carton push, any right-HAND (not knife) contact with the carton
  C4 left span:    kinematic: largest thumb-tip to finger-tip distance of the left hand (carton is 11 cm wide)
  C5 speed:        env steps per second with 2048 envs (zero actions)
"""
import math, os, time
import mujoco, numpy as np, torch, yaml
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.assets import cyberdex as cdx
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um

res = {}
# C1
Y = yaml.safe_load((cdx.CYBERDEX_DIR / "src" / "limits.yaml").read_text())
lim = dict(Y["thumb"]); [lim.update(v) for v in Y["fingers"].values()]
order = ["J2", "J3", "J4", "J5", "J6"] + [f"J{i}" for i in range(7, 23)]
names = [f"finger1_joint{k}" for k in range(1, 6)] + [f"finger{f}_joint{k}" for f in range(2, 6) for k in range(1, 5)]
bad = 0
for side in ("right", "left"):
    m = cdx.get_cyberdex_spec(side).compile()
    assert sum("finger" in m.joint(j).name for j in range(m.njnt)) == 21
    for J, n in zip(order, names):
        r = m.jnt_range[m.joint(f"{side}_{n}").id]
        bad += int(not np.allclose(r, np.deg2rad(lim[J]), atol=1e-6))
res["C1 ranges mismatches"] = bad

# C4 (kinematic, left hand)
m = cdx.get_cyberdex_spec("left").compile(); d = mujoco.MjData(m); rng = np.random.default_rng(0); span = 0
for _ in range(20000):
    d.qpos[:] = rng.uniform(m.jnt_range[:, 0], m.jnt_range[:, 1]); mujoco.mj_kinematics(m, d)
    th = d.site_xpos[m.site("left_finger1_tip").id]
    span = max(span, max(np.linalg.norm(th - d.site_xpos[m.site(f"left_finger{f}_tip").id]) for f in (2, 3)))
res["C4 left thumb-index/middle max span (cm)"] = round(span * 100, 1)


def make(n, ep=17.0):
    cfg = load_env_cfg(os.environ.get("TASK", "Dex-Cut-Cyberdex"), play=True); cfg.scene.num_envs = n; cfg.episode_length_s = ep
    for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
    cfg.events["reset_carton"].params.update(xy_range=0.0, yaw_range=0.0)
    cfg.events["reset_tape"].params["force_range"] = (2.0, 2.0)
    cfg.observations["actor"].enable_corruption = False
    return ManagerBasedRlEnv(cfg, device="cuda:0")


# C2 + C3 in one 1-env episode
env = make(1); env.reset(); dev = env.device; dt = env.step_dt; A = env.action_manager.total_action_dim
L, R = env.scene["left"], env.scene["right"]
wn = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]
lw, rw = L.find_joints(wn, preserve_order=True)[0], R.find_joints(wn, preserve_order=True)[0]
ql0, qr0 = L.data.joint_pos[0, lw].clone(), R.data.joint_pos[0, rw].clone()
term = False
for _ in range(int(2.0 / dt)):
    _, _, te, _, _ = env.step(torch.zeros(1, A, device=dev)); term |= bool(te[0])
res["C2 wrist drift L/R (mm)"] = (round(float((L.data.joint_pos[0, lw[:3]] - ql0[:3]).norm()) * 1000, 2),
                                  round(float((R.data.joint_pos[0, rw[:3]] - qr0[:3]).norm()) * 1000, 2))
res["C2 carton disp (mm), terminated"] = (round(float(um.carton_disp_penalty(env)[0]) * 1000, 2), term)
# C3: knife plan in the carton frame (tape surface origin), P-control on the tip through the right wrist slides
SX, Z = 0.0595, -0.0025
def plan(t):
    # wrist servo tops out at ~6 cm/s: the tip needs ~3 s from its start (x=-8 cm) to the tape start
    # (first version descended at t=3-4 s while still travelling and entered the slot at x=+1.4 cm, 2026-12-09)
    if t < 6.5: return [SX, 0.0, 0.04]
    if t < 7.5: return [SX, 0.0, 0.04 + (Z - 0.04) * (t - 6.5)]
    if t < 8.0: return [SX, 0.0, Z]
    if t < 15.0: return [SX + (-0.0995 - SX) * (t - 8.0) / 7.0, 0.0, Z]
    return [-0.0995, 0.0, 0.05]
min_z = 1.0; maxdisp = 0.0; t = 2.0
while t < 16.5:
    tip = cm.knife_tip_carton(env)[0]
    err = torch.tensor(plan(t), device=dev) - tip
    a = torch.zeros(1, A, device=dev); a[0, 27:30] = (err / 0.006).clamp(-1, 1)
    env.step(a); t += dt
    if os.environ.get("TRACE") and abs(t * 2 - round(t * 2)) < dt: print(f"T t {t:5.2f} tip mm {[round(float(v)*1000,1) for v in cm.knife_tip_carton(env)[0]]} disp {float(um.carton_disp_penalty(env)[0])*1000:.1f} tape " + "".join("x" if v else "." for v in env._tape[0].tolist()))
    if 8.0 < t < 15.0: min_z = min(min_z, float(tip[2]))
    maxdisp = max(maxdisp, float(um.carton_disp_penalty(env)[0]))
res["C3 cut fraction"] = round(float(cm.cut_fraction(env)[0]), 3)
res["C3 deepest tip during cut (mm)"] = round(min_z * 1000, 1)
res["C3 carton max disp (mm)"] = round(maxdisp * 1000, 1)
res["C3 knife-left min (cm)"] = round(float(cm.left_knife_dist(env)[0]) * 100, 1)

# C5 speed
env2 = make(2048); env2.reset(); z = torch.zeros(2048, env2.action_manager.total_action_dim, device=env2.device)
for _ in range(20): env2.step(z)
torch.cuda.synchronize(); t0 = time.time()
for _ in range(100): env2.step(z)
torch.cuda.synchronize(); res["C5 env steps/s (2048 envs)"] = round(100 * 2048 / (time.time() - t0))
for k, v in res.items(): print(f"RES {k}: {v}")
