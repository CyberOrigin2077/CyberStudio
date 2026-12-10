"""Rebuilt right hand, knife handle at the grip_search3 best (0.11, 0.06, 0.01) (old convention): normal force of each
finger on the knife after closing. Targets: (a) the searched targets (thumb 0.8 x its range end), (b) thumb targets
pushed to its full range end (squeeze). Servo force limits are placeholders (gen_cyberdex.py SERVO)."""
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
P = (0.11, 0.06, 0.01); TS = (1, 1, 0, 0, 1)
def run(thumb_frac):
    s = cd.get_right_pullknife_cyberdex_spec(P)
    for n in ("knife_handle", "knife_blade"):
        g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
    m = s.compile(); m.opt.gravity[:] = 0; d = mujoco.MjData(m)
    kn = (m.geom("knife_handle").id, m.geom("knife_blade").id)
    for a in range(m.nu):
        j = m.actuator_trnid[a, 0]; n = m.joint(j).name
        if "finger" not in n: continue
        lo, hi = m.jnt_range[j]; k = int(n[-1]); f = int(n.split("finger")[1][0])
        if f == 1: d.ctrl[a] = thumb_frac * (hi if TS[k - 1] else lo)
        else: d.ctrl[a] = 0.0 if k == 2 else (lo if abs(lo) > abs(hi) else hi)
    for _ in range(600): mujoco.mj_step(m, d)
    F = {}; f6 = np.zeros(6)
    for i in range(d.ncon):
        c = d.contact[i]
        for a_, b_ in ((c.geom1, c.geom2), (c.geom2, c.geom1)):
            if a_ in kn:
                nm = m.body(m.geom_bodyid[b_]).name
                if "finger" in nm or "palm" in nm:
                    mujoco.mj_contactForce(m, d, i, f6); key = "palm" if "palm" in nm else "f" + nm.split("finger")[1][0]
                    F[key] = F.get(key, 0) + abs(f6[0])
    th = [round(float(d.qpos[m.jnt_qposadr[m.joint(f"right_finger1_joint{k}").id]] - d.ctrl[m.actuator(f"right_finger1_joint{k}_actuator").id]), 3) for k in range(1, 6)]
    lim = [float(m.actuator_forcerange[m.actuator(f"right_finger1_joint{k}_actuator").id, 1]) for k in range(1, 6)]
    print(f"thumb target {thumb_frac:.1f} x range end | normal force on knife (N): " + ", ".join(f"{k} {v:.2f}" for k, v in sorted(F.items())) +
          f" | thumb joint lag to target (rad) {th} | thumb servo force limits (N m) {lim}")
for fr in (0.8, 1.0):
    run(fr)
