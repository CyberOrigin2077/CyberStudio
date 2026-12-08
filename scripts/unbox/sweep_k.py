import sys; sys.path.insert(0, "scripts/unbox")
import numpy as np, mujoco, carton_scene as C
for k in (0.0, 0.002, 0.005, 0.01, 0.02):
    C.FLAP_STIFFNESS = k
    s = mujoco.MjSpec(); s.compiler.degree = False
    s.worldbody.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, .01])
    s.attach(C.get_carton_spec(), frame=s.worldbody.add_frame(pos=[0, 0, .001]), prefix="")
    m = s.compile(); out = []
    for a0 in (90, 120, 180):
        d = mujoco.MjData(m); q = m.jnt_qposadr[m.joint("flap_major_py_hinge").id]
        d.qpos[q] = np.radians(a0); mujoco.mj_forward(m, d)
        for _ in range(1500): mujoco.mj_step(m, d)
        out.append(f"{a0}->{np.degrees(d.qpos[q]):.0f}")
    print(f"k={k}: released 3 s:", " ".join(out))
