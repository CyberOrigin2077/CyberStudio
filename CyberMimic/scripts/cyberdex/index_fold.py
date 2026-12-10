"""D2: curl the right index onto/behind the knife (demo: index on the knife back, never ahead of the tip).
Drive index MCP/PIP/DIP to targets with the other fingers at RIGHT_PULL_GRIP_POSE; report index tip vs knife tip
(along the knife axis) and contacts. Picks the least-flexed pose whose index tip is >= 2 cm behind the knife tip."""
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
s = cd.get_right_pullknife_cyberdex_spec()
for n in ("knife_handle", "knife_blade"):
    g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
m = s.compile(); K = cd.knife2_frame()
for f in np.arange(0.2, 1.61, 0.2):
    d = mujoco.MjData(m); m.opt.gravity[:] = 0
    tg = dict(cd.RIGHT_PULL_GRIP_POSE); tg.update({"right_finger2_joint1": f, "right_finger2_joint3": -f, "right_finger2_joint4": min(1.3, f)})
    for a in range(m.nu):
        n = m.joint(m.actuator_trnid[a, 0]).name
        if n in tg: d.ctrl[a] = tg[n]; d.qpos[m.jnt_qposadr[m.joint(n).id]] = tg[n]
    for _ in range(800): mujoco.mj_step(m, d)
    root = m.body("right_forearm").id; Rr = d.xmat[root].reshape(3, 3)
    tip = d.site_xpos[m.site("knife_tip").id]; it = d.site_xpos[m.site("right_finger2_tip").id]
    ax = Rr @ K[:, 0]; ahead = (it - tip) @ ax
    nc = sum(1 for i in range(d.ncon) if "finger2" in m.body(m.geom_bodyid[d.contact[i].geom1]).name + m.body(m.geom_bodyid[d.contact[i].geom2]).name)
    q = {k: round(float(d.qpos[m.jnt_qposadr[m.joint(k).id]]), 3) for k in ("right_finger2_joint1", "right_finger2_joint3", "right_finger2_joint4")}
    print(f"index flex {f:.1f}: index tip {ahead*100:+.1f} cm along the knife from the tip, index contacts {nc}, q {q}")
