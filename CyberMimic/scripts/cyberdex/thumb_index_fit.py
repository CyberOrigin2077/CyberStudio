"""D3 step 0: make the grip look/act like a grip. Kinematic search (other fingers at RIGHT_PULL_GRIP_POSE):
thumb (5 joints): its distal links touch the handle (gap 0-1.5 mm) without penetration; index (4 joints): middle and
distal links rest on the knife (demo: index on the knife back). Random search + local refine, prints the poses."""
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
m = cd.get_right_pullknife_cyberdex_spec().compile(); d = mujoco.MjData(m)
for n, v in cd.RIGHT_PULL_GRIP_POSE.items(): d.qpos[m.jnt_qposadr[m.joint(n).id]] = v
knife = [m.geom("knife_handle").id, m.geom("knife_blade").id]
def geoms(prefix): return [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and m.body(m.geom_bodyid[g]).name.startswith(prefix)]
others = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and m.body(m.geom_bodyid[g]).name.startswith("right_") and "knife" not in m.body(m.geom_bodyid[g]).name]
def score(f, nj, touch_links, q):
    ids = [m.jnt_qposadr[m.joint(f"right_finger{f}_joint{k}").id] for k in range(1, nj + 1)]
    d.qpos[ids] = q; mujoco.mj_kinematics(m, d); mujoco.mj_forward(m, d)
    own = geoms(f"right_finger{f}_")
    gap = [min(mujoco.mj_geomDistance(m, d, g, k, 0.1, None) for k in knife) for g in own]
    touch = [gap[i] for i, g in enumerate(own) if any(m.body(m.geom_bodyid[g]).name.endswith(l) for l in touch_links)]
    # knife penetration only: the convex hulls of the hand's own links overlap 20-30 mm at rest (D0), so hand-hand
    # distances are not penetration (first run counted them, 2026-12-09)
    pen = sum(min(0.0, x) for x in gap)
    return sum(max(0.0, t - 0.001) for t in touch) - 10 * pen, touch, pen
rng = np.random.default_rng(0)
for f, nj, links in ((1, 5, ("link4", "link5")), (2, 4, ("link3", "link4"))):
    lo, hi = np.array([m.jnt_range[m.joint(f"right_finger{f}_joint{k}").id] for k in range(1, nj + 1)]).T
    best = (9, None)
    for _ in range(3000):
        q = rng.uniform(lo, hi); s, _, _ = score(f, nj, links, q)
        if s < best[0]: best = (s, q)
    q = best[1]
    for it in range(3000):
        q2 = np.clip(q + rng.normal(0, 0.05, nj), lo, hi); s, _, _ = score(f, nj, links, q2)
        if s < best[0]: best, q = (s, q2), q2
    s, touch, pen = score(f, nj, links, q)
    print(f"finger{f}: score {s*1000:.1f} | touch gaps mm {[round(t*1000, 1) for t in touch]} | penetration {pen*1000:.1f} mm")
    print("POSE", {f"right_finger{f}_joint{k+1}": round(float(v), 3) for k, v in enumerate(q)})
