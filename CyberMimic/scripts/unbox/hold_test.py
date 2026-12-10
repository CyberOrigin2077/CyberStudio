"""Crease model test: no spring, hinge frictionloss holds the flap where it is left (user: ~no spring-back)."""
import numpy as np, mujoco, dex_supermimic.assets.unbox_scene as C
for fl in (0.005, 0.01, 0.02):
    C.FLAP_STIFFNESS = 0.0
    sp = C.get_carton_spec()
    for j in sp.joints:
        if j.name.endswith("_hinge"): j.frictionloss = fl; j.solref_friction = [0.005, 1.0]; j.solimp_friction = [0.99, 0.999, 0.001, 0.5, 2]
    s = mujoco.MjSpec(); s.compiler.degree = False
    s.worldbody.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, .01])
    s.attach(sp, frame=s.worldbody.add_frame(pos=[0, 0, .001]), prefix="")
    m = s.compile(); res = []
    for a0 in (30, 60, 90, 120, 180, 250):
        d = mujoco.MjData(m); q = m.jnt_qposadr[m.joint("flap_major_py_hinge").id]
        d.qpos[q] = np.radians(a0); mujoco.mj_forward(m, d)
        for _ in range(1500): mujoco.mj_step(m, d)
        res.append(f"{a0}->{np.degrees(d.qpos[q]):.0f}")
    # can a fingertip-sized push still open it? torque needed = frictionloss (+ gravity)
    print(f"frictionloss {fl}: released 3 s: " + " ".join(res))
