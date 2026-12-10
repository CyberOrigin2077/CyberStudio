"""D2: place the pull-knife handle in the cyberdex right palm and close the fingers on it.
1) grid over the handle centre (hand frame): open hand, handle colliding with the hand -> keep centres with
   clearance 0-6 mm from the palm/proximal links (touching the palm, not inside); 2) close: fingers driven to full
   flexion, thumb toward the handle; report contacts and the pose."""
import sys, itertools
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
def build(P):
    s = cd.get_right_pullknife_cyberdex_spec(P)
    for n in ("knife_handle", "knife_blade"):
        g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
    m = s.compile(); return m, mujoco.MjData(m)
m, d = build(cd.KNIFE2_PASS); h = m.geom("knife_handle").id
hand = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and m.body(m.geom_bodyid[g]).name.startswith("right_") and "knife" not in m.geom(g).name]
palmish = [g for g in hand if any(k in m.body(m.geom_bodyid[g]).name for k in ("palm", "link1"))]
res = []
for x, y, z in itertools.product(np.arange(0.06, 0.13, 0.01), np.arange(0.0, 0.07, 0.01), np.arange(-0.04, 0.041, 0.01)):
    m.geom_pos[h] = [x, y, z]; mujoco.mj_forward(m, d)
    dmin = min(mujoco.mj_geomDistance(m, d, h, g, 0.1, None) for g in hand)
    dpalm = min(mujoco.mj_geomDistance(m, d, h, g, 0.1, None) for g in palmish)
    if 0.0 <= dmin and dpalm < 0.006: res.append((dpalm, x, y, z))
res.sort(); print("candidates (palm gap mm, x, y, z):", [(round(a*1000, 1), round(b, 2), round(c, 2), round(e, 2)) for a, b, c, e in res[:8]])
if len(sys.argv) > 1: P = tuple(float(v) for v in sys.argv[1].split(","))
else: P = tuple(res[0][1:]) if res else cd.KNIFE2_PASS
m, d = build(P); h, bl = m.geom("knife_handle").id, m.geom("knife_blade").id
for a in range(m.nu):
    j = m.actuator_trnid[a, 0]; n = m.joint(j).name
    if "finger" not in n: continue
    lo, hi = m.jnt_range[j]; k = int(n[-1]); f = int(n.split("finger")[1][0])
    d.ctrl[a] = 0.0 if (f >= 2 and k == 2) else ((lo if abs(lo) > abs(hi) else hi) if f >= 2 else {1: 0.6, 2: 0.6, 3: 0.5, 4: 0.0, 5: 0.5}[k])
for _ in range(1500): mujoco.mj_step(m, d)
c = [d.contact[i] for i in range(d.ncon) if h in (d.contact[i].geom1, d.contact[i].geom2) or bl in (d.contact[i].geom1, d.contact[i].geom2)]
who = sorted({m.body(m.geom_bodyid[cc.geom1 if cc.geom2 in (h, bl) else cc.geom2]).name for cc in c})
print(f"pass point {P}: knife contacts {len(c)}, deepest {min([cc.dist for cc in c] or [0])*1000:.1f} mm, touching {who}")
print("POSE", {m.joint(j).name: round(float(d.qpos[m.jnt_qposadr[j]]), 3) for j in range(m.njnt) if "finger" in m.joint(j).name})
