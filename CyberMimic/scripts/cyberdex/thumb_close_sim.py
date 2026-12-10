"""D3 step 0: thumb (and index) onto the knife by simulated closing (contacts are reliable; mj_geomDistance gave a
suspicious constant 50.0 mm for thumb link4/5). Knife collides with the hand here. For each sign pattern of the
thumb joints (2^5, targets = 80 % of the range end), run 1 s and record contacts of thumb link3-5 with the knife."""
import itertools, mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
def run(thumb_t, index_t=None):
    s = cd.get_right_pullknife_cyberdex_spec()
    for n in ("knife_handle", "knife_blade"):
        g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
    m = s.compile(); d = mujoco.MjData(m); m.opt.gravity[:] = 0
    tg = dict(cd.RIGHT_PULL_GRIP_POSE)
    for k in range(5): tg[f"right_finger1_joint{k+1}"] = 0.0
    for n, v in tg.items(): d.qpos[m.jnt_qposadr[m.joint(n).id]] = v
    for a in range(m.nu):
        n = m.joint(m.actuator_trnid[a, 0]).name
        if n in tg: d.ctrl[a] = tg[n]
    for k, v in enumerate(thumb_t): d.ctrl[m.actuator(f"right_finger1_joint{k+1}_actuator").id] = v
    for _ in range(400): mujoco.mj_step(m, d)
    kn = {m.geom("knife_handle").id: "handle", m.geom("knife_blade").id: "blade"}; hit = set()
    for i in range(d.ncon):
        c = d.contact[i]
        for a_, b_ in ((c.geom1, c.geom2), (c.geom2, c.geom1)):
            if a_ in kn and "finger1" in m.body(m.geom_bodyid[b_]).name: hit.add((m.body(m.geom_bodyid[b_]).name[-5:], kn[a_]))
    q = [round(float(d.qpos[m.jnt_qposadr[m.joint(f"right_finger1_joint{k+1}").id]]), 2) for k in range(5)]
    return hit, q
m0 = cd.get_right_pullknife_cyberdex_spec().compile()
rng = [m0.jnt_range[m0.joint(f"right_finger1_joint{k+1}").id] for k in range(5)]
res = []
for signs in itertools.product((0, 1), repeat=5):
    t = [0.8 * (r[1] if s else r[0]) for s, r in zip(signs, rng)]
    hit, q = run(t)
    if hit: res.append((len([h for h in hit if h[1] == "handle"]), sorted(hit), q, [round(v, 2) for v in t]))
res.sort(key=lambda r: -r[0])
print("thumb ranges", [tuple(np.round(r, 2)) for r in rng])
for r in res[:8]: print("handle contacts", r[0], r[1], "final q", r[2], "targets", r[3])
