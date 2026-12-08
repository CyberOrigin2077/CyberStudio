"""Carton checks (CPU MuJoCo): rest stability, closed-state contacts, opening direction, limits, spring-back,
minor-under-major blocking."""
import sys; sys.path.insert(0, "scripts/unbox")
import numpy as np, mujoco
from carton_scene import *

def scene():
    s = mujoco.MjSpec(); s.compiler.degree = False; s.option.timestep = 0.002
    s.worldbody.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, 0.01], friction=[0.4, 0.005, 0.0001])
    f = s.worldbody.add_frame(pos=[0, 0, 0.001]); s.attach(get_carton_spec(), frame=f, prefix="")
    return s.compile()
m = scene(); d = mujoco.MjData(m)
fq = {n: m.jnt_qposadr[m.joint(n + "_hinge").id] for n in FLAP_NAMES}
fd = {n: m.jnt_dofadr[m.joint(n + "_hinge").id] for n in FLAP_NAMES}
def run(sec, torque=None):
    for _ in range(int(sec / m.opt.timestep)):
        d.qfrc_applied[:] = 0
        if torque:
            for n, tq in torque.items(): d.qfrc_applied[fd[n]] = tq
        mujoco.mj_step(m, d)
mujoco.mj_forward(m, d)
print(f"total mass {m.body_subtreemass[m.body('carton').id]:.3f} kg, ncon at start {d.ncon}")
p0 = d.qpos[:3].copy(); run(3.0)
print("1 rest 3 s: drift mm", np.round((d.qpos[:3] - p0) * 1000, 2), " flaps", {n: round(float(d.qpos[q]), 4) for n, q in fq.items()})
# 2 open direction: edge site goes up when angle grows
for n in FLAP_NAMES:
    mujoco.mj_resetData(m, d); d.qpos[fq[n]] = 1.0 if "major" in n else 0.0
    if "minor" in n:  # majors must be out of the way first
        for k in FLAP_NAMES[:2]: d.qpos[fq[k]] = 2.0
        d.qpos[fq[n]] = 1.0
    mujoco.mj_forward(m, d); print(f"2 {n}: q=1.0 -> edge z {d.site(n + '_edge').xpos[2]*100:.1f} cm (top {CARTON_H*100:.1f})")
# 3 blocking: push minor open while majors closed
mujoco.mj_resetData(m, d); run(0.5, {"flap_minor_px": 0.05})
print(f"3 minor pushed with majors closed: q = {d.qpos[fq['flap_minor_px']]:.3f} rad (should stay ~0)")
# 4 limits + spring: push major fully open
mujoco.mj_resetData(m, d); run(1.0, {"flap_major_py": 0.2}); qmax = d.qpos[fq["flap_major_py"]]
run(2.0); print(f"4 major pushed 0.2 Nm: q {qmax:.3f} (limit {FLAP_RANGE[1]}); released 2 s -> {d.qpos[fq['flap_major_py']]:.3f}")
mujoco.mj_resetData(m, d); d.qpos[fq["flap_major_py"]] = np.pi / 2; mujoco.mj_forward(m, d); run(2.0)
print(f"5 major released at 90 deg -> {np.degrees(d.qpos[fq['flap_major_py']]):.1f} deg after 2 s")
print("box drift after all mm", np.round(d.qpos[:3] * 1000, 1))
