"""D2: try every clear handle centre (open hand, no penetration, <= 6 mm from palm/proximal links), close the hand,
score = number of distinct fingers (thumb..little) touching the knife, then contacts. Prints the best 6."""
import itertools, mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
def build(P):
    s = cd.get_right_pullknife_cyberdex_spec(P)
    for n in ("knife_handle", "knife_blade"):
        g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
    m = s.compile(); return m, mujoco.MjData(m)
m, d = build(cd.KNIFE2_PASS); h = m.geom("knife_handle").id
hand = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and m.body(m.geom_bodyid[g]).name.startswith("right_") and "knife" not in m.geom(g).name]
palmish = [g for g in hand if any(k in m.body(m.geom_bodyid[g]).name for k in ("palm", "link1"))]
cand = []
for x, y, z in itertools.product(np.arange(0.05, 0.13, 0.01), np.arange(0.0, 0.08, 0.01), np.arange(-0.05, 0.051, 0.01)):
    m.geom_pos[h] = [x, y, z]; mujoco.mj_forward(m, d)
    if min(mujoco.mj_geomDistance(m, d, h, g, 0.1, None) for g in hand) >= 0 and min(mujoco.mj_geomDistance(m, d, h, g, 0.1, None) for g in palmish) < 0.006:
        cand.append((x, y, z))
print("clear candidates", len(cand))
out = []
for P in cand:
    m, d = build(P); h, bl = m.geom("knife_handle").id, m.geom("knife_blade").id
    for a in range(m.nu):
        j = m.actuator_trnid[a, 0]; n = m.joint(j).name
        if "finger" not in n: continue
        lo, hi = m.jnt_range[j]; k = int(n[-1]); f = int(n.split("finger")[1][0])
        d.ctrl[a] = 0.0 if (f >= 2 and k == 2) else ((lo if abs(lo) > abs(hi) else hi) if f >= 2 else {1: 0.6, 2: 0.6, 3: 0.5, 4: 0.0, 5: 0.5}[k])
    for _ in range(1000): mujoco.mj_step(m, d)
    fing = set(); nc = 0; deep = 0
    for i in range(d.ncon):
        c = d.contact[i]
        if h in (c.geom1, c.geom2) or bl in (c.geom1, c.geom2):
            o = c.geom1 if c.geom2 in (h, bl) else c.geom2; nm = m.body(m.geom_bodyid[o]).name
            if "finger" in nm: fing.add(nm.split("finger")[1][0])
            nc += 1; deep = min(deep, c.dist)
    out.append((len(fing), nc, P, sorted(fing), deep))
out.sort(key=lambda r: (-r[0], -r[1]))
for r in out[:6]: print(f"fingers {r[0]} {r[3]} contacts {r[1]} deepest {r[4]*1000:.1f} mm at {tuple(round(v, 2) for v in r[2])}")
