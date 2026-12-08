"""D0: grip pose for the cyberdex knife hand by closing the fingers on the handle in simulation.
Handle temporarily collides with the hand; all finger servos are driven toward full flexion; they stop on the
handle. Prints the joint angles (-> RIGHT_GRIP_POSE) and the handle-hand contact count."""
import sys
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
fist = tuple(float(v) for v in sys.argv[1].split(",")) if len(sys.argv) > 1 else cd.FIST_CENTER
spec = cd.get_right_knife_cyberdex_spec(fist)
for n in ("knife_handle",):
    g = spec.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
m = spec.compile(); d = mujoco.MjData(m)
m.opt.timestep = 0.002
flex = {}
for a in range(m.nu):
    j = m.actuator_trnid[a, 0]; n = m.joint(j).name
    if "finger" not in n: continue
    lo, hi = m.jnt_range[j]; k = int(n[-1]); f = int(n.split("finger")[1][0])
    if f >= 2 and k == 2: tgt = 0.0                      # abduction 0
    elif f >= 2: tgt = lo if abs(lo) > abs(hi) else hi    # flex direction = the larger side of the range
    else: tgt = {1: 0.6, 2: 0.6, 3: 0.5, 4: 0.0, 5: 0.5}[k]  # thumb: guess, wraps over the fingers
    d.ctrl[a] = tgt; flex[n] = tgt
for _ in range(1500): mujoco.mj_step(m, d)
h = m.geom("knife_handle").id
nc = sum(1 for i in range(d.ncon) if h in (d.contact[i].geom1, d.contact[i].geom2))
pen = min([d.contact[i].dist for i in range(d.ncon) if h in (d.contact[i].geom1, d.contact[i].geom2)] or [0])
print(f"fist {fist}: handle contacts {nc}, deepest {pen*1000:.1f} mm")
pose = {m.joint(j).name: round(float(d.qpos[m.jnt_qposadr[j]]), 3) for j in range(m.njnt) if "finger" in m.joint(j).name}
print("POSE", pose)
