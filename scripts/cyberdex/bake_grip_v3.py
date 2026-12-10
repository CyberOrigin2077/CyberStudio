"""phaseC G1: bake the grip_search4 best grasp (knife held by contact): close the fingers on the welded knife (gravity
off, servos KP/FORCE x10), then print the settled finger joints, the finger targets and the knife pose relative to the
forearm, as constants for cyberdex.py (KNIFE3_*). Arg: json from grip_search4 (first entry used)."""
import json, sys
import mujoco, numpy as np
sys.path.insert(0, __import__("os").path.dirname(__file__)); import grip_search4 as g

r = json.load(open(sys.argv[1]))[0]
m, fa, d, pen = g.placed(r["centre"], g.axis_rot(*r["frame_deg"]))
act = {m.joint(m.actuator_trnid[a, 0]).name: a for a in range(m.nu)}
tgt = dict(g.CLOSE); tgt.update({"right_finger1_joint1": r["thumb"][0], "right_finger1_joint2": r["thumb"][1],
                                 "right_finger1_joint3": 1.05, "right_finger1_joint4": 0.0, "right_finger1_joint5": 1.4})
m.opt.gravity[:] = 0
for i in range(int(1.0 / m.opt.timestep)):
    for k, v in tgt.items(): d.ctrl[act[k]] = min(1, i / 140) * v
    mujoco.mj_step(m, d)
d.eq_active[0] = 0
for i in range(int(0.5 / m.opt.timestep)): mujoco.mj_step(m, d)   # settle by contact only
fid = m.body(fa).id; kid = m.body("k_knife").id
Rf = d.xmat[fid].reshape(3, 3); pk = Rf.T @ (d.xpos[kid] - d.xpos[fid]); Rk = Rf.T @ d.xmat[kid].reshape(3, 3)
qk = np.zeros(4); mujoco.mju_mat2Quat(qk, Rk.ravel())
q = {n: round(float(d.qpos[m.jnt_qposadr[m.joint(n).id]]), 4) for n in tgt}
print("KNIFE3_PLACE = dict(centre=%s, frame_deg=%s)" % ([round(c, 4) for c in r["centre"]], r["frame_deg"]))
print("KNIFE3_SETTLE = dict(pos=%s, quat=%s)" % (pk.round(5).tolist(), qk.round(5).tolist()))
print("RIGHT_KNIFE3_GRIP_Q =", q)
print("RIGHT_KNIFE3_GRIP_TARGET =", {k: round(float(v), 4) for k, v in tgt.items()})
