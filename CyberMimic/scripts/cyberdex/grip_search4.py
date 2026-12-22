"""phaseC G1: real knife grasp search for the connect right hand (knife held by contact only, no weld).
Candidate = handle centre (forearm frame) + knife axis (demo knife axis rotated <= MAXDEG about two axes) + thumb
opposition (finger1 joint1/joint2). For each: knife welded (gravity off), fingers start open (rejected if the open hand
already cuts into the handle > 2 mm), all fingers close to full flexion (they stop on the handle), weld released, gravity
on, wrist motions (hold, y +10 cm, rx/ry/rz +-0.3 rad). Score = worst knife tip drift in the forearm frame.
Writes the best candidates (json) to OUT. Env: KP/FORCE/FRIC as grip_hold.py, NPROC, OUT."""
import itertools, json, os
from multiprocessing import Pool
import mujoco, numpy as np
from scipy.spatial.transform import Rotation as Rot
from dex_supermimic.assets import cyberdex as cdx

KP, FORCE, FRIC = float(os.environ.get("KP", 10)), float(os.environ.get("FORCE", 10)), float(os.environ.get("FRIC", 1.0))
MAXDEG = 25
CLOSE = {f"right_finger{f}_joint{j}": v for f in range(2, 6) for j, v in
         ((1, -1.57), (2, 0.0), (3, 1.75 if f in (2, 4) else -1.75), (4, -1.4))}


def build(centre, R_axis):
    s = cdx.get_connect_cyberdex_spec("right"); cdx._scale_finger_servos(s, KP, FORCE / cdx.RIGHT_KNIFE3_SERVO_SCALE)  # the connect right hand already has x10 force
    for g in s.geoms:
        if g.contype:
            g.contype |= cdx.KNIFE_BIT; g.conaffinity |= cdx.KNIFE_BIT
    ks = cdx.get_knife_entity_spec(held="v2"); kb = ks.body("knife")
    # re-place knife geoms/sites: rigidly move the whole knife so the handle centre -> centre, axes rotated by R_axis
    h = ks.geom("knife_handle"); c0 = np.array(h.pos)
    def mv(p): return centre + R_axis @ (np.array(p) - c0)
    def mq(q):
        out = np.zeros(4); mujoco.mju_mulQuat(out, Rot.from_matrix(R_axis).as_quat(scalar_first=True), np.array(q)); return out
    for g in ks.geoms:
        g.pos = mv(g.pos); g.quat = mq(g.quat); g.friction = [FRIC, 0.005, 0.0001]
    for st in ks.sites:
        st.pos = mv(st.pos)
    kb.ipos = centre
    s.attach(ks, prefix="k_", frame=s.worldbody.add_frame())
    fa = next(b.name for b in s.bodies if b.name.endswith("right_forearm"))
    s.add_equality(type=mujoco.mjtEq.mjEQ_WELD, objtype=mujoco.mjtObj.mjOBJ_BODY, name1=fa, name2="k_knife",
                   data=[0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1])
    return s.compile(), fa


def axis_rot(phi, psi, chi):
    """knife frame in the palm: axis a in the palm plane (forearm x-z) at phi deg from the fingers (+x) toward the thumb
    (-z), tilted psi deg out of the palm (-y); blade edge direction b = a-perpendicular, rolled chi deg about a.
    Returns R with R @ K0 = desired frame (K0 = current knife frame)."""
    f, p, c = np.radians([phi, psi, chi])
    a = np.array([np.cos(f) * np.cos(p), -np.sin(p), -np.sin(f) * np.cos(p)])
    b0 = np.cross(a, [0, 1, 0]); b0 /= np.linalg.norm(b0)
    b = Rot.from_rotvec(a * c).apply(b0); Kd = np.stack([a, b, np.cross(a, b)], 1)
    K0 = cdx.ANAT @ cdx.knife2_frame()
    return Kd @ K0.T


def placed(centre, R_axis):
    m, fa = build(np.array(centre), R_axis); d = mujoco.MjData(m)
    fid = m.body(fa).id; kj = m.jnt_qposadr[m.joint("k_knife_joint").id]
    mujoco.mj_kinematics(m, d); d.qpos[kj:kj + 3] = d.xpos[fid]; mujoco.mju_mat2Quat(d.qpos[kj + 3:kj + 7], d.xmat[fid])
    mujoco.mj_forward(m, d)
    kn = {m.geom("k_knife_handle").id, m.geom("k_knife_blade").id}
    pen = max([-d.contact[i].dist for i in range(d.ncon) if {d.contact[i].geom1, d.contact[i].geom2} & kn] + [0])
    return m, fa, d, pen


def trial(args):
    (x, z), rv, th = args
    R_axis = axis_rot(*rv)
    for y in np.arange(-0.01, -0.10, -0.003):   # handle as close to the palm as the open hand allows
        centre = (x, float(y), z); m, fa, d, pen = placed(centre, R_axis)
        if pen <= 0.001: break
    else:
        return None
    dt = m.opt.timestep; fid = m.body(fa).id; tip = m.site("k_knife_tip").id
    kn = {m.geom("k_knife_handle").id, m.geom("k_knife_blade").id}
    act = {m.joint(m.actuator_trnid[a, 0]).name: a for a in range(m.nu)}
    tgt = dict(CLOSE); tgt.update({"right_finger1_joint1": th[0], "right_finger1_joint2": th[1], "right_finger1_joint3": 1.05,
                                   "right_finger1_joint4": 0.0, "right_finger1_joint5": 1.4})
    g0 = m.opt.gravity.copy(); m.opt.gravity[:] = 0
    n = int(1.0 / dt)
    for i in range(n):
        s_ = min(1, i / (0.7 / dt))
        for k, v in tgt.items(): d.ctrl[act[k]] = s_ * v
        mujoco.mj_step(m, d)
    touch = set()
    for i in range(d.ncon):
        c = d.contact[i]
        for a_, b_ in ((c.geom1, c.geom2), (c.geom2, c.geom1)):
            if a_ in kn:
                nm = m.body(m.geom_bodyid[b_]).name
                touch.add("palm" if "palm" in nm else ("f" + nm.split("finger")[1][0] if "finger" in nm else nm))
    d.eq_active[0] = 0; m.opt.gravity[:] = g0
    R = d.xmat[fid].reshape(3, 3); p0 = R.T @ (d.site_xpos[tip] - d.xpos[fid])
    wr = [act[f"wrist_{k}"] for k in ("tx", "ty", "tz", "rx", "ry", "rz")]; base = d.ctrl[wr].copy(); worst = 0
    for dq in (np.zeros(6), [0, .1, 0, 0, 0, 0], [0, 0, 0, .3, 0, 0], [0, 0, 0, -.3, 0, 0], [0, 0, 0, 0, .3, 0],
               [0, 0, 0, 0, -.3, 0], [0, 0, 0, 0, 0, .3], [0, 0, 0, 0, 0, -.3], np.zeros(6)):
        st = d.ctrl[wr].copy(); tg = base + np.asarray(dq)
        for i in range(int(0.6 / dt)):
            s_ = (1 - np.cos(np.pi * min(1, i / (0.4 / dt)))) / 2; d.ctrl[wr] = st + s_ * (tg - st); mujoco.mj_step(m, d)
        R = d.xmat[fid].reshape(3, 3); e = np.linalg.norm(R.T @ (d.site_xpos[tip] - d.xpos[fid]) - p0)
        worst = max(worst, e)
        if worst > 0.05: break
    return dict(centre=list(map(float, centre)), frame_deg=list(map(float, rv)), thumb=list(map(float, th)),
                touch=sorted(touch), worst_mm=float(worst * 1000), tip=list(map(float, p0)))


if __name__ == "__main__":
    # handle centres: between the palm (x 0.05) and the curled fingers, depth in front of the palm (-y), across the width (z)
    if os.environ.get("FINE"):   # refine around one frame: FINE=phi,psi,chi
        f0, p0, c0 = map(float, os.environ["FINE"].split(","))
        C = [(x, z) for x in (0.075, 0.09, 0.105) for z in (0.0, 0.01, 0.02, 0.03)]
        RV = [(f0 + df, p0 + dp, c0 + dc) for df in (-15, 0, 15) for dp in (0, 10) for dc in (-30, 0, 30)]
        TH = [(a, b) for a in (0.6, 1.2, 1.57) for b in (-1.2, -0.6, 0.0, 0.6, 1.2)]
    else:
        C = [(x, z) for x in (0.06, 0.09, 0.12) for z in (-0.02, 0.0, 0.02)]
        RV = [(f, p, c) for f in range(-60, 241, 30) for p in (0, 15) for c in (0, 90, 180, 270)]
        TH = [(1.2, 0.0), (1.2, 1.2), (0.0, 1.2), (1.2, -1.2)]
    jobs = list(itertools.product(C, RV, TH))
    with Pool(int(os.environ.get("NPROC", os.cpu_count()))) as P:
        res = [r for r in P.imap_unordered(trial, jobs, chunksize=4) if r]
    res.sort(key=lambda r: (r["worst_mm"], -len(r["touch"])))
    print(len(jobs), "candidates,", len(res), "without initial penetration")
    for r in res[:15]: print(round(r["worst_mm"], 1), "mm", r["touch"], r["centre"], r["frame_deg"], r["thumb"])
    json.dump(res[:50], open(os.environ.get("OUT", "/tmp/grip_search4.json"), "w"), indent=1)
