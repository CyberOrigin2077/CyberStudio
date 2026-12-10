"""D0: find the handle centre inside the closed fist: grid over (x, y) in the hand frame, maximise the smallest
distance from the handle box to the hand's collision geoms (centre of the hole the fingers leave)."""
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
best = None
spec = cd.get_right_knife_cyberdex_spec(); m = spec.compile(); d = mujoco.MjData(m)
for j, v in cd.RIGHT_GRIP_POSE.items():
    jid = m.joint(j).id; lo, hi = m.jnt_range[jid]; d.qpos[m.jnt_qposadr[jid]] = np.clip(v, lo, hi)
h = m.geom("knife_handle").id
hand = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and m.body(m.geom_bodyid[g]).name.startswith("right_")]
res = []
for x in np.arange(0.05, 0.125, 0.005):
    for y in np.arange(-0.01, 0.06, 0.005):
        m.geom_pos[h] = [x, y, -0.01]; mujoco.mj_forward(m, d)
        dist = min(mujoco.mj_geomDistance(m, d, h, g, 0.2, None) for g in hand)
        res.append((dist, x, y))
res.sort(reverse=True)
print("best (min distance mm, x, y):", [(round(a * 1000, 1), round(b, 3), round(c, 3)) for a, b, c in res[:8]])
