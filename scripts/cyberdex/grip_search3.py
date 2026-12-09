"""D3 step 0 (user: option 1, knife stays welded, make the grip a real-looking grip): search the handle centre so
that ALL five fingers can close on it. Knife axis fixed (demo, 35 deg). For each clear candidate centre (open hand,
no penetration, <= 8 mm from palm/proximal links): close fingers 2-5 to full flexion and try the 32 thumb sign
patterns; score = distinct fingers touching (thumb counted), then thumb on the handle, then contacts."""
import itertools, sys, mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
def build(P):
    s = cd.get_right_pullknife_cyberdex_spec(P)
    for n in ("knife_handle", "knife_blade"):
        g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
    m = s.compile(); m.opt.gravity[:] = 0; return m
m = build(cd.KNIFE2_PASS); d = mujoco.MjData(m); h = m.geom("knife_handle").id
hand = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and m.body(m.geom_bodyid[g]).name.startswith("right_") and "knife" not in m.body(m.geom_bodyid[g]).name]
palmish = [g for g in hand if any(k in m.body(m.geom_bodyid[g]).name for k in ("palm", "link1"))]
cand = []
for x, y, z in itertools.product(np.arange(0.04, 0.12, 0.01), np.arange(0.0, 0.07, 0.01), np.arange(-0.04, 0.061, 0.01)):
    m.geom_pos[h] = cd.ANAT @ np.array([x, y, z]); mujoco.mj_forward(m, d)  # candidates in the old convention (palm +y)
    if min(mujoco.mj_geomDistance(m, d, h, g, 0.1, None) for g in hand) >= 0 and min(mujoco.mj_geomDistance(m, d, h, g, 0.1, None) for g in palmish) < 0.008:
        cand.append((round(x, 3), round(y, 3), round(z, 3)))
print("clear candidates", len(cand), flush=True)
trng = [m.jnt_range[m.joint(f"right_finger1_joint{k+1}").id] for k in range(5)]
def close(P, tsigns):
    mm = build(P); dd = mujoco.MjData(mm); kn = (mm.geom("knife_handle").id, mm.geom("knife_blade").id)
    for a in range(mm.nu):
        j = mm.actuator_trnid[a, 0]; n = mm.joint(j).name
        if "finger" not in n: continue
        lo, hi = mm.jnt_range[j]; k = int(n[-1]); f = int(n.split("finger")[1][0])
        if f == 1: dd.ctrl[a] = 0.8 * (trng[k - 1][1] if tsigns[k - 1] else trng[k - 1][0])
        else: dd.ctrl[a] = 0.0 if k == 2 else (lo if abs(lo) > abs(hi) else hi)
    for _ in range(400): mujoco.mj_step(mm, dd)
    fing, th_handle, nc = set(), False, 0
    for i in range(dd.ncon):
        c = dd.contact[i]
        for a_, b_ in ((c.geom1, c.geom2), (c.geom2, c.geom1)):
            if a_ in kn:
                nm = mm.body(mm.geom_bodyid[b_]).name
                if "finger" in nm:
                    fing.add(nm.split("finger")[1][0]); nc += 1
                    if nm.startswith("right_finger1") and a_ == kn[0]: th_handle = True
    q = {mm.joint(j).name: round(float(dd.qpos[mm.jnt_qposadr[j]]), 3) for j in range(mm.njnt) if "finger" in mm.joint(j).name}
    return (len(fing), th_handle, nc), sorted(fing), q
best = []
for i, P in enumerate(cand):
    base = close(P, (0, 0, 0, 0, 0))
    if base[0][0] < 3: continue                     # fingers 2-5 must mostly wrap before trying thumbs
    for ts in itertools.product((0, 1), repeat=5):
        sc, fg, q = close(P, ts); best.append((sc, P, ts, fg, q))
best.sort(key=lambda r: r[0], reverse=True)
for r in best[:6]: print("score", r[0], "fingers", r[3], "at", r[1], "thumb signs", r[2])
if best: print("BEST_POSE", best[0][4]); print("BEST_P", best[0][1])
