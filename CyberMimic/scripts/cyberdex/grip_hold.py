"""phaseC G2: can the connect right hand HOLD the pull knife by contact only (no weld)?
Knife (free body) starts in the cut pose in the forearm frame; a temporary weld keeps it there while the fingers close on
RIGHT_PULL_GRIP_POSE (+ SQUEEZE rad further along each joint's motion from 0), then the weld is released, gravity on, and
the wrist runs test motions (hold, lift 5 cm, move 10 cm in x/y, tilt rx/ry/rz +-0.3 rad). Prints the knife drift in the
forearm frame (tip position mm, angle deg) per phase and the finger normal forces.
Env: KP, FORCE (finger servo scales, default 10/10), FRIC (knife friction, default 1.0), SQUEEZE (default 0.3)."""
import os
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cdx

KP, FORCE = float(os.environ.get("KP", 10)), float(os.environ.get("FORCE", 10))
FRIC, SQ = float(os.environ.get("FRIC", 1.0)), float(os.environ.get("SQUEEZE", 0.3))


def build():
    s = cdx.get_connect_cyberdex_spec("right")
    cdx._scale_finger_servos(s, KP, FORCE / cdx.RIGHT_KNIFE3_SERVO_SCALE)
    for g in s.geoms:
        if g.contype:
            g.contype |= cdx.KNIFE_BIT; g.conaffinity |= cdx.KNIFE_BIT
    ks = cdx.get_knife_entity_spec(held="v2")
    for g in ks.geoms:
        g.friction = [FRIC, 0.005, 0.0001]
    s.attach(ks, prefix="k_", frame=s.worldbody.add_frame())
    fa = next(b.name for b in s.bodies if b.name.endswith("right_forearm"))
    s.add_equality(type=mujoco.mjtEq.mjEQ_WELD, objtype=mujoco.mjtObj.mjOBJ_BODY, name1=fa, name2="k_knife",
                   data=[0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1])
    return s.compile(), fa


m, fa = build(); d = mujoco.MjData(m); dt = m.opt.timestep
fid = m.body(fa).id; kid = m.body("k_knife").id; tip = m.site("k_knife_tip").id
kj = m.jnt_qposadr[m.joint("k_knife_joint").id]
mujoco.mj_kinematics(m, d)
d.qpos[kj:kj + 3] = d.xpos[fid]; mujoco.mju_mat2Quat(d.qpos[kj + 3:kj + 7], d.xmat[fid])
act = {m.joint(m.actuator_trnid[a, 0]).name: a for a in range(m.nu)}
for n, v in cdx.RIGHT_PULL_GRIP_POSE.items():
    j = m.joint(n).id; lo, hi = m.jnt_range[j]
    d.ctrl[act[n]] = np.clip(v + SQ * np.sign(v), lo, hi)
wr = [act[f"wrist_{k}"] for k in ("tx", "ty", "tz", "rx", "ry", "rz")]
kn_geoms = {m.geom("k_knife_handle").id, m.geom("k_knife_blade").id}


def rel():
    R = d.xmat[fid].reshape(3, 3); Rk = d.xmat[kid].reshape(3, 3)
    p = R.T @ (d.site_xpos[tip] - d.xpos[fid])
    ang = np.degrees(np.arccos(np.clip((np.trace(R.T @ Rk) - 1) / 2, -1, 1)))
    return p, ang


def forces():
    F = {}; f6 = np.zeros(6)
    for i in range(d.ncon):
        c = d.contact[i]
        for a_, b_ in ((c.geom1, c.geom2), (c.geom2, c.geom1)):
            if a_ in kn_geoms:
                nm = m.body(m.geom_bodyid[b_]).name; key = "palm" if "palm" in nm else ("f" + nm.split("finger")[1][0] if "finger" in nm else nm)
                mujoco.mj_contactForce(m, d, i, f6); F[key] = round(F.get(key, 0) + abs(f6[0]), 1)
    return F


g0 = m.opt.gravity.copy(); m.opt.gravity[:] = 0
for _ in range(int(1.0 / dt)): mujoco.mj_step(m, d)           # close on the welded knife
print("closed, forces N", forces())
d.eq_active[0] = 0; m.opt.gravity[:] = g0
p0, _ = rel()
base = d.ctrl[wr].copy()
moves = [("hold", np.zeros(6)), ("lift 5cm", [0, 0, .05, 0, 0, 0]), ("x +10cm", [.1, 0, 0, 0, 0, 0]), ("y +10cm", [0, .1, 0, 0, 0, 0]),
         ("rx +.3", [0, 0, 0, .3, 0, 0]), ("rx -.3", [0, 0, 0, -.3, 0, 0]), ("ry +.3", [0, 0, 0, 0, .3, 0]), ("ry -.3", [0, 0, 0, 0, -.3, 0]),
         ("rz +.3", [0, 0, 0, 0, 0, .3]), ("rz -.3", [0, 0, 0, 0, 0, -.3]), ("back", np.zeros(6))]
worst = 0
for name, dq in moves:
    tgt = base + np.asarray(dq); start = d.ctrl[wr].copy(); n = int(0.8 / dt)
    for i in range(n):
        s_ = (1 - np.cos(np.pi * min(1, i / (0.6 / dt)))) / 2
        d.ctrl[wr] = start + s_ * (tgt - start); mujoco.mj_step(m, d)
    p, a = rel(); e = np.linalg.norm(p - p0) * 1000; worst = max(worst, e)
    print(f"{name:9s} tip drift {e:6.1f} mm  angle {a:5.1f} deg  forces {forces()}")
print(f"RES KP {KP} FORCE {FORCE} FRIC {FRIC} SQUEEZE {SQ}: worst tip drift {worst:.1f} mm")
