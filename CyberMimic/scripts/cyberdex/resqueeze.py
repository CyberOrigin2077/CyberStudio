"""Re-solve only the squeeze finger targets of demo/left_grip_cyberdex_v2.npz for SQ_IN (no wrist re-solve)."""
import os, numpy as np, mujoco
from scipy.optimize import least_squares
src = open("scripts/cyberdex/left_grip_ik2.py").read().split("tgt = {1:")[0]
g = {"__name__": "x"}; exec(src, g)
G = dict(np.load("demo/left_grip_cyberdex_v2.npz")); rows = G["clamp_rows"]
X, Y, Z = rows[0], -rows[1], -rows[2]
m, _ = g["build"](X, Y, Z, G["wrist"]); d = mujoco.MjData(m)
names = list(G["names"]); qa = np.array([m.jnt_qposadr[m.joint(n).id] for n in names]); q = G["q"]
d.qpos[qa] = q; mujoco.mj_kinematics(m, d)
XE, W2, PAD = g["XE"], g["W2"], g["PAD"]; SQ = float(os.environ["SQ_IN"])
sites = {k: m.site(f"left_finger{k}_tip").id for k in range(1, 6)}
tin = {}
for k in sites:
    p = d.site_xpos[sites[k]].copy(); side = 1.0 if p[1] > 0 else -1.0
    tin[k] = np.array([p[0], side * (W2 - SQ), p[2]])  # push each pad SQ inside its wall
fj = [m.joint(n).id for n in names[6:]]; lo, hi = m.jnt_range[fj].T
def r(qf):
    qq = q.copy(); qq[6:] = qf; d.qpos[qa] = qq; mujoco.mj_kinematics(m, d)
    return np.r_[np.concatenate([d.site_xpos[sites[k]] - tin[k] for k in sites]), 0.003 * qf]
qs = q.copy(); qs[6:] = least_squares(r, np.clip(q[6:], lo + 1e-4, hi - 1e-4), bounds=(lo, hi), diff_step=1e-3, max_nfev=400).x
G["q_squeeze"] = qs; np.savez(os.environ["OUT"], **G)
print("SQ_IN", SQ, "joint change max %.2f mean %.2f" % (np.abs(qs - q).max(), np.abs(qs - q).mean()))
