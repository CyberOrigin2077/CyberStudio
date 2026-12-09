"""D2 v2 (2026-12-09, user: grip like the demo = open hand clamping the +x end from outside, palm facing the end
face, thumb on one long side, fingers on the other, slight downward press; v1 solved only fingertip positions and
lay palm-down on the top). Kinematic IK on the cyberdex LEFT hand, carton = static box (top face z = 0, +x end at
x = L/2). Costs: fingertip pads on the side walls (thumb +y, index..little -y, stacked down the wall), palm normal
along -x (facing the end face, tilt allowed), palm close to the end face, no penetration. Several start orientations.
Output demo/left_grip_cyberdex_v2.npz (+ squeeze targets) and /tmp/left_grip_v2.png."""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from scipy.optimize import least_squares
from PIL import Image
from dex_supermimic.assets import cyberdex as cd
from dex_supermimic.assets.unbox_scene import CARTON_L, CARTON_W, CARTON_H

XE, W2, PAD = CARTON_L / 2, CARTON_W / 2, 0.007
XT = float(os.environ.get("XT", 0.025))
FA_UP = float(os.environ.get("FA_UP", 0.5))
RW = float(os.environ.get("RW", 5.0))  # weight of the wall-window terms      # how far in from the end the pads sit (m)
ZT = [float(v) for v in os.environ.get("ZT", "-0.03,-0.015,-0.035,-0.055,-0.075").split(",")]  # thumb, index..little heights


def build(X, Y, Z, wrist):
    rows_c = np.stack([X, -Y, -Z])  # -> forearm axes (X, Y, Z) in the carton frame (checked against grip_frame.py)
    hs = cd.get_floating_cyberdex_spec("left", attach_quat=cd._quat(rows_c.T))
    spec = mujoco.MjSpec(); spec.compiler.degree = False; spec.meshdir = hs.meshdir; spec.assets = dict(hs.assets)
    spec.worldbody.add_geom(name="carton", type=mujoco.mjtGeom.mjGEOM_BOX, size=[CARTON_L / 2, CARTON_W / 2, CARTON_H / 2],
                            pos=[0, 0, -CARTON_H / 2], rgba=(0.7, 0.5, 0.3, 1))
    # table (2026-12-09: without it the solved forearm went 4.4 cm into the table; in the sim the table lifted the hand)
    spec.worldbody.add_geom(name="table", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.5, 0.5, 0.02], pos=[0, 0, -CARTON_H - 0.02], rgba=(0.4, 0.3, 0.2, 1))
    fr = spec.worldbody.add_frame(pos=wrist); spec.attach(hs, frame=fr, prefix="")
    return spec.compile(), rows_c


tgt = {1: [XE - XT, W2 + PAD, ZT[0]]}
for k in (2, 3, 4, 5):
    tgt[k] = [XE - XT, -W2 - PAD, ZT[k - 1]]
# start orientations: forearm (finger direction X, palm normal = -Y, thumb side Z); palm normal along -x
starts = {
    "fingers -y, thumb side up": (np.array([0, -1.0, 0]), np.array([1.0, 0, 0])),
    "fingers down, thumb side -y": (np.array([0, 0, -1.0]), np.array([1.0, 0, 0])),
    "fingers -y tilted down 30": (np.array([0, -np.cos(.52), -np.sin(.52)]), np.array([1.0, 0, 0])),
    "fingers up, thumb side +y": (np.array([0, 0, 1.0]), np.array([1.0, 0, 0])),
    "fingers -y tilted down 45": (np.array([0, -np.cos(.79), -np.sin(.79)]), np.array([1.0, 0, 0])),
    "fingers down-ish, arm from +x above": (np.array([-0.5, -0.4, -0.77]) / np.linalg.norm([-0.5, -0.4, -0.77]), np.array([0.85, 0, -0.52]) / np.linalg.norm([0.85, 0, -0.52])),
}
if os.environ.get("NSTART"):  # broad search: random orientations with the palm normal within 40 deg of -x
    rng = np.random.default_rng(1)
    for i in range(int(os.environ["NSTART"])):
        pn = np.array([-1.0, 0, 0]) + rng.normal(0, 0.35, 3); pn /= np.linalg.norm(pn)
        f = rng.normal(0, 1, 3); f -= f.dot(pn) * pn; f /= np.linalg.norm(f)
        starts[f"rand{i}"] = (f, -pn)
best = None
for name, (X, Y) in starts.items():
    Z = np.cross(X, Y)
    wrist = np.array([XE + 0.10, 0.0, -0.04])
    m, rows_c = build(X, Y, Z, wrist); d = mujoco.MjData(m)
    box = m.geom("carton").id; hand = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and g != box and g != m.geom("table").id]
    wj = [m.joint(n).id for n in ("wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz")]
    fj = [j for j in range(m.njnt) if "finger" in m.joint(j).name]
    qa = np.array([m.jnt_qposadr[j] for j in wj + fj])
    lo = np.r_[[-0.15] * 3, [-0.8] * 3, m.jnt_range[fj, 0]]; hi = np.r_[[0.15] * 3, [0.8] * 3, m.jnt_range[fj, 1]]
    sites = {k: m.site(f"left_finger{k}_tip").id for k in tgt}; fa = m.body("left_forearm").id; pa = m.body("left_palm_link").id

    def res(q, m=m, d=d, qa=qa, sites=sites, hand=hand, box=box, fa=fa, pa=pa):
        d.qpos[qa] = q; mujoco.mj_forward(m, d)
        if os.environ.get("REGION"):  # pads anywhere in a window on their wall instead of fixed points
            r = []
            for k in tgt:
                p_ = d.site_xpos[sites[k]]
                zt = -0.015 if k == 1 else -0.005  # thumb pad clearly below the top edge (2026-12-09: it sat on the edge)
                r.append(np.array([p_[1] - tgt[k][1],
                                   RW * (max(0.0, p_[0] - (XE - 0.015)) + min(0.0, p_[0] - (XE - 0.06))),
                                   RW * (max(0.0, p_[2] - zt) + min(0.0, p_[2] - (-0.08)))]))
        else:
            r = [(d.site_xpos[sites[k]] - tgt[k]) for k in tgt]
        R = d.xmat[fa].reshape(3, 3); pn = -R[:, 1]
        orient = 0.03 * (pn - np.array([-1.0, 0, 0]))[[1]]  # palm normal y-component ~ 0 (allow tilt in x-z)
        # forearm comes down from above like the demo arm (the forearm is a 10 cm thick, 25 cm long body: level, it
        # lies on the table): the direction from the hand to the elbow (-finger dir) rises >= FA_UP
        rise = np.array([0.3 * max(0.0, FA_UP - (-R[:, 0])[2])])
        face = np.array([0.5 * max(0.0, pn[0] + 0.75)])  # palm must face the end face (normal x <= -0.75): not palm-down on the top
        orient = np.r_[orient, rise, face]
        palm_x = 0.5 * min(0.0, 0.06 - (d.xpos[pa][0] - XE)) if False else 0.0
        pen = [min(0.0, mujoco.mj_geomDistance(m, d, g, box, 0.05, None)) * 20 for g in hand]
        tab = [min(0.0, mujoco.mj_geomDistance(m, d, g, m.geom("table").id, 0.05, None) - 0.01) * 100 for g in hand]  # >= 1 cm clearance
        return np.r_[np.concatenate(r), orient, pen, tab, 0.02 * q[3:6], 0.003 * q[6:]]

    x0 = np.zeros(len(qa)); x0[6:] = np.clip(0.0, lo[6:] + 0.05 * (hi[6:] - lo[6:]), hi[6:] - 0.05 * (hi[6:] - lo[6:]))  # strictly inside
    r = None
    for trial in range(int(os.environ.get("NTRIAL", 4))):  # (a start exactly on a joint limit made trf stop after 2 evaluations, 2026-12-09)
        xs = x0 if trial == 0 else np.clip(x0 + np.random.default_rng(trial).normal(0, 0.25, len(qa)) * (hi - lo) / 4, lo + 1e-4, hi - 1e-4)
        rr = least_squares(res, xs, bounds=(lo, hi), diff_step=1e-3, max_nfev=800, x_scale="jac")
        if r is None or rr.cost < r.cost: r = rr
    res(r.x)
    err = [round(float(np.linalg.norm(d.site_xpos[sites[k]] - tgt[k])) * 100, 1) for k in tgt]
    if os.environ.get("REGION"):
        err = [round(float(np.linalg.norm(res(r.x)[3 * i:3 * i + 3])) * 100, 1) for i in range(len(tgt))]
        print("   pads (cm):", {k: (d.site_xpos[sites[k]] * 100).round(1).tolist() for k in tgt})
    pen = min(mujoco.mj_geomDistance(m, d, g, box, 0.05, None) for g in hand)
    tcl = min(mujoco.mj_geomDistance(m, d, g, m.geom("table").id, 0.2, None) for g in hand)
    R = d.xmat[fa].reshape(3, 3)
    print(f"[{name}] cost {r.cost:.4f} | tip err cm {err} | penetration {min(pen,0)*1000:.1f} mm | table clearance {tcl*100:.1f} cm | palm normal {(-R[:,1]).round(2)} "
          f"finger dir {R[:,0].round(2)} thumb side {R[:,2].round(2)} | palm pos cm {(d.xpos[pa]*100).round(1)}", flush=True)
    if best is None or r.cost < best[0]:
        best = (r.cost, name, r.x.copy(), m, d, qa, wj, fj, sites, rows_c, err, lo, hi)
cost, name, q, m, d, qa, wj, fj, sites, rows_c, err, lo, hi = best
print("BEST", name, "tip err cm", err)
d.qpos[qa] = q; mujoco.mj_forward(m, d)
SQ_IN = float(os.environ.get("SQ_IN", 0.02))
tgt_in = {k: [v[0], v[1] - np.sign(v[1]) * (PAD + SQ_IN), v[2]] for k, v in tgt.items()}
def res_in(qf):
    qq = q.copy(); qq[6:] = qf; d.qpos[qa] = qq; mujoco.mj_kinematics(m, d)
    return np.r_[np.concatenate([(d.site_xpos[sites[k]] - tgt_in[k]) for k in tgt_in]), 0.003 * qf]
q_sq = q.copy(); q_sq[6:] = least_squares(res_in, q[6:], bounds=(lo[6:], hi[6:]), diff_step=1e-3, max_nfev=400).x
d.qpos[qa] = q; mujoco.mj_forward(m, d)
# bake the solved wrist rotation into the base orientation (the scene's wrist hinges are limited to +-0.35 rad):
# rebuild with rows from the solved forearm axes, wrist hinges 0, same translation + fingers, and check the tips
Rf = d.xmat[m.body("left_forearm").id].reshape(3, 3).copy()
tips_ref = {k: d.site_xpos[sites[k]].copy() for k in sites}
m2, rows_b = build(Rf[:, 0], Rf[:, 1], Rf[:, 2], np.array([XE + 0.10, 0.0, -0.04])); d2 = mujoco.MjData(m2)
qb = q.copy(); qb[3:6] = 0.0
qa2 = np.array([m2.jnt_qposadr[m2.joint(n).id] for n in [m.joint(j).name for j in wj + fj]])
d2.qpos[qa2] = qb; mujoco.mj_forward(m2, d2)
bake_err = max(float(np.linalg.norm(d2.site_xpos[m2.site(f"left_finger{k}_tip").id] - tips_ref[k])) for k in sites)
print("baked orientation: max tip difference %.2f mm" % (bake_err * 1000), "| clamp rows", rows_b.round(4).tolist())
q_sq_b = q_sq.copy(); q_sq_b[3:6] = 0.0
np.savez("demo/left_grip_cyberdex_v2.npz", q=qb, q_squeeze=q_sq_b, q_unbaked=q, clamp_rows=rows_b, bake_err_mm=bake_err * 1000, names=[m.joint(j).name for j in wj + fj], tip_err_cm=err,
         wrist_rows=rows_b, wrist=np.array([XE + 0.10, 0.0, -0.04]), start=name)
r_ = mujoco.Renderer(m, 480, 640); imgs = []
for az, el in [(0, -20), (90, -25), (180, -85), (-120, -35)]:
    cam = mujoco.MjvCamera(); cam.lookat[:] = [0.06, 0, -0.05]; cam.distance = 0.5; cam.azimuth = az; cam.elevation = el
    r_.update_scene(d, cam); imgs.append(r_.render())
Image.fromarray(np.concatenate([np.concatenate(imgs[:2], 1), np.concatenate(imgs[2:], 1)], 0)).save("/tmp/left_grip_v2.png"); print("saved")
