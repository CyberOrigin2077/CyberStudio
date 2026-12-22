"""F2b: follow the flap demo (demo_flap_v1.npz) instead of hand-written waypoints, on Dex-Flap-Cyberdex (play cfg).

Per hand: the wrist is P-controlled so the mean of the index + middle fingertips tracks the demo's (carton frame);
finger curl per finger = demo flexion (sum of the 3 joint bends from the hand keypoints) / 270 deg, applied as that
fraction of each robot finger joint's far limit. Both hands run on one demo clock, as in the demo; the clock only
advances while both control points are within GATE cm (wrist servos ~6 cm/s are slower than the human hand).
Pre-roll PRE s: move from the start pose to above the first demo pose, then down onto it.
Env vars: GATE (cm), PRE (s), EP (s), OUT, REF, AZ/EL/DIST/W/H (camera)."""
import os, numpy as np, torch, imageio
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import mdp as um
from dex_supermimic.assets.unbox_scene import FLAP_NAMES

_g = os.environ.get
GATE, PRE, EP = float(_g("GATE", 1.0)), float(_g("PRE", 4.0)), float(_g("EP", 40.0))
D = np.load(_g("DEMO", os.path.expanduser("~/dexhand/demo/demo_flap_v1.npz"))); TD = D["T"]
# demo 0-0.4 s is the right hand still putting the knife down (tips at z 1-3 cm beside the carton): start at the lift
TD0 = float(_g("TD0", 0.4))
cfg = load_env_cfg("Dex-Flap-Cyberdex", play=True); cfg.scene.num_envs = 1; cfg.episode_length_s = EP + 1
if _g("AZ"): cfg.viewer.azimuth, cfg.viewer.elevation, cfg.viewer.distance = float(_g("AZ")), float(_g("EL", -80)), float(_g("DIST", 0.45))
if _g("W"): cfg.viewer.width, cfg.viewer.height = int(_g("W")), int(_g("H", 720))
cfg.observations["actor"].enable_corruption = False
# MAJOR_REST (deg): majors' rest angle after the tape is cut (default scene 30 deg). At 30 the thumb / index shafts
# could not get under the majors from the ends (user, 2026-12-10: use 45 deg if 30 does not fit)
if _g("MAJOR_REST"): cfg.events["reset_carton"].params["major_rest"] = float(np.radians(float(_g("MAJOR_REST"))))
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array"); env.reset(); dev = env.device; dt = env.step_dt
if _g("W"):
    _m = env.sim.mj_model; _m.vis.global_.offwidth = max(_m.vis.global_.offwidth, cfg.viewer.width); _m.vis.global_.offheight = max(_m.vis.global_.offheight, cfg.viewer.height)
C = env.scene["carton"]; c0 = C.data.root_link_pos_w[0].clone()
HANDS = {s: env.scene[s] for s in ("right", "left")}; KEY = {"right": "R", "left": "L"}
WN = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]
off = {"right": 0, "left": 27}
info = {}
for s, H in HANDS.items():
    fid, fn = H.find_joints([".*_finger.*"], preserve_order=True)
    lim = H.data.soft_joint_pos_limits[0, fid]
    far = torch.where(lim[:, 0].abs() > lim[:, 1].abs(), lim[:, 0], lim[:, 1])
    tips = H.find_sites([f"{s}_finger{k}_tip" for k in range(1, 6)], preserve_order=True)[0]
    fing = torch.tensor([int(n.split("_finger")[1][0]) for n in fn], device=dev)
    info[s] = dict(fn=fn, far=far, dflt=H.data.default_joint_pos[0, fid], tips=tips, fing=fing, wid=H.find_joints(WN, preserve_order=True)[0])

# demo: control point (index + middle tips) and per-finger curl fraction
CHAINS = [(1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20)]
def flex(P):  # P (N,21,3) -> (N,5) curl fraction
    out = []
    for ch in CHAINS:
        pts = [P[:, 0]] + [P[:, j] for j in ch]
        b = [pts[i + 1] - pts[i] for i in range(4)]
        ang = 0
        for i in range(3):
            u, v = b[i], b[i + 1]
            c = (u * v).sum(1) / (np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1) + 1e-9)
            ang = ang + np.arccos(np.clip(c, -1, 1))
        out.append(ang)
    return np.clip(np.stack(out, 1) / np.radians(270), 0, 1)

# full hand orientation (ORIENT=1, default): demo palm frame (forward = wrist -> middle knuckle, side = index knuckle
# -> little knuckle, normal = forward x side) -> wrist rx/ry/rz, fitted per demo frame on a CPU copy of the model so
# the robot palm frame turns by the same rotation as the demo palm frame from its rz = 0 pose (fwd +-x, side -y)
ORIENT = _g("ORIENT", "1") == "1"
def palm_frame(P):
    f = P[:, 9] - P[:, 0]; f /= np.linalg.norm(f, axis=1, keepdims=True)
    sd = P[:, 17] - P[:, 5]; sd -= (sd * f).sum(1, keepdims=True) * f; sd /= np.linalg.norm(sd, axis=1, keepdims=True)
    return np.stack([f, sd, np.cross(f, sd)], 2)  # (N,3,3) columns
def fit_rot(s, P):
    import mujoco as mj
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation as Rot
    md = env.sim.mj_model; dd = mj.MjData(md); dd.qpos[:] = env.sim.data.qpos[0].cpu().numpy()
    adr = [md.jnt_qposadr[md.joint(f"{s}/{n}").id] for n in WN[3:]]; bid = md.body(f"{s}/{s}_palm_link").id
    for k in adr: dd.qpos[k] = 0
    mj.mj_kinematics(md, dd); R0 = dd.xmat[bid].reshape(3, 3).copy()
    F0 = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float).T if s == "right" else np.array([[-1, 0, 0], [0, -1, 0], [0, 0, 1]], float).T
    lim = np.array([md.jnt_range[md.joint(f"{s}/{n}").id] for n in WN[3:]])
    out, x = [], np.zeros(3)
    for Fd in palm_frame(P):
        Rt = Fd @ F0.T @ R0
        def res(q):
            for k, v in zip(adr, q): dd.qpos[k] = v
            mj.mj_kinematics(md, dd); return (dd.xmat[bid].reshape(3, 3) - Rt).ravel()
        x = least_squares(res, x, bounds=(lim[:, 0], lim[:, 1])).x; out.append(x.copy())
    out = np.array(out); out = np.stack([np.convolve(np.pad(out[:, j], 5, mode="edge"), np.ones(11) / 11, mode="valid") for j in range(3)], 1)
    return out

# FIT=1: whole-hand fit per demo frame (wrist 6 + finger joints) so all five robot fingertips match the demo
# fingertips (thumb and index weighted most: the majors are spread open by thumb + index of both hands together, the
# thumb sat 5-7 cm off with tips-only tracking, 2026-12-10), plus the palm frame rotation as a weak term
FIT = _g("FIT", "1") == "1"
def fit_hand(s, P):
    import mujoco as mj
    from scipy.optimize import least_squares
    md = env.sim.mj_model; dd = mj.MjData(md); dd.qpos[:] = env.sim.data.qpos[0].cpu().numpy()
    jn = [f"{s}/{n}" for n in WN] + [f"{s}/{n}" for n in info[s]["fn"]]
    adr = np.array([md.jnt_qposadr[md.joint(n).id] for n in jn]); lim = np.array([md.jnt_range[md.joint(n).id] for n in jn])
    lim[:3] = [[-0.5, 0.5]] * 3 if (lim[:3, 0] >= lim[:3, 1]).any() else lim[:3]
    # the MJCF thumb joint3 / joint5 ranges are symmetric (+-60 / +-80 deg), negative = toward the back of the hand: the
    # tip fit bent both thumbs back onto those limits (human demo thumb IP at most 11-21 deg back, 2026-12-10). Tighter
    # bounds in the main fit changed the whole (warm-started, path-dependent) fit even where the thumb was not near them
    # (right index fit err 0 -> 3 cm, minors not opened), so only the thumb is re-solved, after the main fit, where it
    # bends back beyond THUMB_EXT; the main solution still warm-starts the next frame.
    th = np.array([k for k, n in enumerate(jn) if "_finger1_" in n])
    thx = np.array([k for k, n in enumerate(jn) if n.endswith(("_finger1_joint3", "_finger1_joint5"))])
    thlim = lim[th].copy(); thlim[np.isin(th, thx), 0] = np.maximum(thlim[np.isin(th, thx), 0], -np.radians(float(_g("THUMB_EXT", 15))))
    sid = [md.site(f"{s}/{s}_finger{k}_tip").id for k in range(1, 6)]; bid = md.body(f"{s}/{s}_palm_link").id
    # seam window: the thumb / index shafts (link5 / link4) must also be under the raised majors, not only the tips
    # (tips under, shafts across the flap -> the shafts pressed both majors flat while sliding in, 2026-12-10)
    # every thumb / index link that is inside the carton end (|x| < half length + 0.5 cm) must stay under the majors
    # (all fingers: the index proximal link and the middle finger also caught the major end edges, 2026-12-10)
    lid = [b for b in range(md.nbody) if md.body(b).name.startswith(f"{s}/{s}_finger")]
    # forearm above the table (the left forearm rested on the table and blocked the wrist going down, 2026-12-10)
    fgs = [g for g in range(md.ngeom) if md.body(md.geom_bodyid[g]).name == f"{s}/{s}_forearm" and md.geom_contype[g] | md.geom_conaffinity[g]]
    corners = np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)], float)
    ztab = c0n_tab = float(c0.cpu().numpy()[2]) - 0.001
    def forearm_low():
        return min(float((dd.geom_xpos[g] + (dd.geom_xmat[g].reshape(3, 3) @ (md.geom_aabb[g, :3] + corners * md.geom_aabb[g, 3:]).T).T)[:, 2].min()) for g in fgs) if fgs else 1.0
    XIN = float(D["carton_size"][0]) / 2 + 0.005; HW = float(D["carton_size"][1]) / 2
    REST = float(np.radians(float(_g("MAJOR_REST", 30)))); CLR = float(_g("CLR", 0.009)); YMAX = float(_g("YMAX", 3.2)) / 100
    wseam = WSEAM * (TH.max(1) < np.radians(75)) if SEAM else np.zeros(len(TD))
    c0n = c0.cpu().numpy(); W = np.array([3.0, 3.0, 1.5, 1.0, 1.0])[:, None]
    dd.qpos[adr] = 0; mj.mj_kinematics(md, dd); R0 = dd.xmat[bid].reshape(3, 3).copy()
    # wrist translation joint axes in the world (the hand bases are not world aligned): world shift -> joint delta
    AX[s] = np.linalg.inv(np.stack([dd.xaxis[md.joint(n).id] for n in jn[:3]], 1))
    F0 = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float).T if s == "right" else np.array([[-1, 0, 0], [0, -1, 0], [0, 0, 1]], float).T
    x = np.clip(np.zeros(len(jn)), lim[:, 0], lim[:, 1]); out, err = [], []; FTIP[s] = []
    for fi, (P_, Fd) in enumerate(zip(P, palm_frame(P))):
        tgt = c0n + P_[[4, 8, 12, 16, 20]]; Rt = Fd @ F0.T @ R0; xp = x.copy(); ws = wseam[fi]; zmax = c0n[2] + float(_g("SHAFT_Z", 99)) / 100; thp, thn = TH[fi]
        def res(q):
            dd.qpos[adr] = q; mj.mj_kinematics(md, dd)
            inside = np.tile(np.abs(dd.xpos[lid, 0] - c0n[0]) < XIN, 2)
            # under a major raised to REST about its hinge (y = +-half width, z = minor top 13.3 cm): clearance falls
            # toward the hinge (the right thumb shaft wedged at y = 5 cm and pushed the carton 16 mm, 2026-12-10)
            yl = np.abs(dd.xpos[lid, 1] - c0n[1]); thl = np.where(dd.xpos[lid, 1] - c0n[1] > 0, thp, thn)
            zf = c0n[2] + 0.133 + np.maximum(0.0, HW - yl) * np.tan(thl) - CLR
            zlo = c0n[2] + 0.133 + float(_g("ZLO_CLR", 0.009))  # above the minors (right index link3 sat on the nx minor edge)
            inside = np.concatenate([inside, inside[:len(lid)]])
            sh = 20.0 * ws * inside * np.concatenate([np.maximum(0.0, dd.xpos[lid, 2] - np.minimum(zmax, zf)), np.maximum(0.0, yl - YMAX),
                                                      np.maximum(0.0, zlo - dd.xpos[lid, 2])]) * 100
            # the demo palm stays outside the carton end at about top height (demo wrist x = +-19..21 cm, z 12-15 cm),
            # fingers reaching in horizontally; without this the fit put the palm over the top, fingers draped down
            px = abs(dd.xpos[bid, 0] - c0n[0]); pz = dd.xpos[bid, 2] - c0n[2]
            sh = np.concatenate([sh, 3.0 * ws * np.array([max(0.0, XIN + float(_g("PALM_OUT", 0.03)) - px), max(0.0, pz - float(_g("PALM_Z", 0.17)))]) * 100])
            sh = np.concatenate([sh, [20.0 * max(0.0, ztab + float(_g("ARM_CLR", 0.015)) - forearm_low()) * 100]])
            # after the flip the open majors stand outside the carton width: fingers inside the end must stay within
            # |y| < HW - YIN (right middle/ring links at y = -6.5 cm pushed the open far major over 180 deg, 2026-12-10)
            yin = float(TD[fi] > FLIP_END + 0.3) * (np.abs(dd.xpos[lid, 0] - c0n[0]) < XIN) * (dd.xpos[lid, 2] > c0n[2] + 0.125)
            sh = np.concatenate([sh, float(_g("YIN_W", 20)) * yin * np.maximum(0.0, yl - (HW - float(_g("YIN", 0.012)))) * 100])
            return np.concatenate([(W * (dd.site_xpos[sid] - tgt)).ravel() * 100, (0.3 * (1 - ws) + 0.02) * (dd.xmat[bid].reshape(3, 3) - Rt).ravel(), 0.3 * (q - xp), sh])
        x = least_squares(res, x, bounds=(lim[:, 0], lim[:, 1]), max_nfev=200).x
        xo = x
        if (x[th] < thlim[:, 0]).any():
            def res_th(qt):
                q = x.copy(); q[th] = qt; return res(q)
            xo = x.copy(); xo[th] = least_squares(res_th, np.clip(x[th], thlim[:, 0], thlim[:, 1]), bounds=(thlim[:, 0], thlim[:, 1]), max_nfev=200).x
        dd.qpos[adr] = xo; mj.mj_kinematics(md, dd); out.append(xo.copy()); FTIP[s].append((dd.site_xpos[sid] - c0n) * 100); err.append(np.linalg.norm(dd.site_xpos[sid] - tgt, axis=1) * 100)
    out = np.array(out); out = np.stack([np.convolve(np.pad(out[:, j], 3, mode="edge"), np.ones(7) / 7, mode="valid") for j in range(out.shape[1])], 1)
    print(s, "fit tip err median cm (thumb..little)", np.median(err, 0).round(1), "p90", np.percentile(err, 90, 0).round(1), flush=True)
    return out
DEM = {}; AX = {}; FTIP = {}; MPH = {}; MEXD = {}
MRT = _g("MRT", "1") == "1"; MHOLDON = _g("MHOLDON", "1") == "1"; HOOK_ON = _g("HOOK", "1") == "1"
# demo correction before the flip (user, 2026-12-10: both majors are spread open together by thumb + index of both
# hands). The tracked tips sit ~1 cm too high / outside the end there (left index at z 14.8 = on top of the far
# major, sim fingers landed on the flaps and pressed them down), so until 1.15 s the thumb and index tips are put into
# the seam under the raised majors (thumb under the near major y>0, index under the far one y<0, inside the end,
# just above the minors), blended back to the demo by 1.4 s, when the spread / flip motion takes over
SEAM = _g("SEAM", "1") == "1"
SX = float(_g("SEAM_X", 8.0)) / 100; REST_D = np.radians(float(_g("MAJOR_REST", 30)))
HWc, HZ, FMW = float(D["carton_size"][1]) / 2, 0.133, 0.0525
DFRAC, TCLR, FLIP_END = float(_g("DFRAC", 0.65)), float(_g("TIP_CLR", 0.009)), float(_g("FLIP_END", 1.5))
# each major's angle along the demo clock: the demo (video estimate) once it is above the rest angle
TH = np.maximum(D["flap_angles"][:, :2], REST_D)  # (N, 2): py, ny
MINOR = _g("MINOR", "1") == "1"; MDROP = float(_g("MDROP", 0.015))
WSEAM = np.clip((FLIP_END + 0.3 - TD) / 0.3, 0, 1)
def seam_fix(P, s=""):
    """Thumb under the near major (py), index under the far one (ny), both entering from the carton end, then
    following the underside of their major as it turns open (demo flap angle), until FLIP_END, blended back to the
    demo over 0.3 s. Point: DFRAC of the flap width from the hinge, TIP_CLR below the flap surface."""
    P = P.copy()
    for kp, side, j in ((4, 1, 0), (8, -1, 1)):
        th = TH[:, j]; d = DFRAC * FMW
        y = side * HWc - side * d * np.cos(th) - side * TCLR * np.sin(th); z = HZ + d * np.sin(th) - TCLR * np.cos(th)
        t = P[:, kp].copy(); t[:, 0] = np.sign(t[:, 0]) * np.minimum(np.abs(t[:, 0]), SX); t[:, 1] = y; t[:, 2] = z
        w = WSEAM[:, None]; P[:, kp] = w * t + (1 - w) * P[:, kp]
    if MINOR:
        # spread phase: the demo fingertips dip into the centre gap and sweep out and up along the arc of the minor's
        # free edge (right hand demo 2.6-4.5 s: (-2.7, 13.6) -> (-6.4, 17) cm, the minor edge at 45 deg is at
        # (-5.5, 17.2)), ~1.5 cm above where the finger has to be to be under the minor. Put index / middle / ring
        # tips under the minor: in the gap and low -> down below the minor; over the minor -> on its underside at
        # the demo angle about the hinge
        HX = float(D["carton_size"][0]) / 2; RM = 0.055; after = (TD > FLIP_END + 0.3)
        for kp in (8, 12, 16):
            x, z = P[:, kp, 0].copy(), P[:, kp, 2].copy(); dx = HX - np.abs(x); dz = z - HZ
            gap = after & (dx > 0.95 * RM) & (dz < 0.022)
            z_new = np.where(gap, np.minimum(z, HZ - MDROP), z)
            under = after & (dx > 0) & (dx <= 0.95 * RM) & (dz < 0.07)
            th = np.clip(np.arctan2(np.maximum(dz, 0), dx), 0, np.radians(110)); r = np.minimum(np.hypot(dx, np.maximum(dz, 0)), 0.85 * RM)
            # the arc angle grows from 0 only after the tip got under the minor: the demo tip jumps from the gap to
            # 27 deg up the arc (left index, demo 6.0 -> 6.4 s), the target then lay above the still-flat minor and
            # the finger went over it (px stayed 0, 2026-12-10)
            rate = np.radians(float(_g(f"MRATE_{s[:1].upper()}", _g("MRATE", 0)))) * np.diff(TD, prepend=TD[0])
            for i in range(len(th)):
                prev = th[i - 1] if i and under[i - 1] else 0.0
                th[i] = min(th[i], prev + rate[i]) if under[i] and rate[i] > 0 else th[i]
            r = np.where(under & (th < np.radians(10)) & (rate > 0), np.minimum(dx, 0.85 * RM), r)
            xa = np.sign(x) * (HX - r * np.cos(th) - TCLR * np.sin(th)); za = HZ + r * np.sin(th) - TCLR * np.cos(th)
            P[:, kp, 0] = np.where(under, xa, x); P[:, kp, 2] = np.where(under, za, z_new)
    return P

for s, k in KEY.items():
    P = D[k]
    # hand yaw: wrist -> middle knuckle in the table plane; the sim hand at rz = 0 points +x (right) / -x (left).
    # The demo hands reach in from the person side (yaw -60 / -125 deg): with rz held at 0 the robot palm lay flat
    # on the near major and pressed it down (2026-12-10)
    v = P[:, 9] - P[:, 0]; yaw = np.unwrap(np.arctan2(v[:, 1], v[:, 0])) - (0.0 if s == "right" else np.pi)
    yaw = (yaw + np.pi) % (2 * np.pi) - np.pi
    yaw = np.convolve(np.pad(yaw, 5, mode="edge"), np.ones(11) / 11, mode="valid")
    rot = fit_rot(s, P) if ORIENT else np.stack([np.zeros_like(yaw), np.zeros_like(yaw), yaw], 1)
    DEM[s] = dict(cp=(P[:, 8] + P[:, 12]) / 2 * 100, curl=flex(P), rot=rot, tips=P[:, [4, 8, 12, 16, 20]] * 100)
    if FIT:
        Pf = seam_fix(P, s) if SEAM else P
        DEM[s]["q"] = fit_hand(s, Pf)
        # track / gate on the fitted tips, not the demo ones: where the fit's contact constraints move a tip off the
        # demo (left thumb at y = 7 cm outside the open near major), the wrist integrator chased the demo tip and
        # pushed the near major over 180 deg (2026-12-10)
        DEM[s]["tips"] = np.array(FTIP[s]) if _g("FTIPS", "1") == "1" else Pf[:, [4, 8, 12, 16, 20]] * 100
    print(s, "wrist rx/ry/rz deg, every 40 frames", np.degrees(rot[::40]).round(0).tolist(), flush=True)
    # minor-push window: demo index tip low in the carton end after the flip (right demo ~2.8-4.4 s, left ~5.6-6.0 s),
    # plus MEXT s for the sweep out
    zi, dxi = P[:, 8, 2], float(D["carton_size"][0]) / 2 - np.abs(P[:, 8, 0])
    m = (TD > FLIP_END + 0.3) & (dxi > 0) & (zi - HZ < float(_g("MWIN_DZ", 0.035)))
    MPH[s] = (float(TD[m].min()), float(TD[m].max()) + float(_g("MEXT", 0.6))) if m.any() else (99.0, 99.0)
    print(s, "minor window demo s", np.round(MPH[s], 2), flush=True)
def demo_at(s, td):
    i = np.clip(np.searchsorted(TD, td), 1, len(TD) - 1); w = (td - TD[i - 1]) / (TD[i] - TD[i - 1]); w = min(max(w, 0), 1)
    d = DEM[s]; L = lambda x: x[i - 1] * (1 - w) + x[i] * w
    return L(d["cp"]), L(d["curl"]), L(d["rot"])
def demo_q(s, td):
    i = np.clip(np.searchsorted(TD, td), 1, len(TD) - 1); w = min(max((td - TD[i - 1]) / (TD[i] - TD[i - 1]), 0), 1)
    d = DEM[s]; return d["q"][i - 1] * (1 - w) + d["q"][i] * w, d["tips"][i - 1] * (1 - w) + d["tips"][i] * w

def ctrl_point(s): return (HANDS[s].data.site_pos_w[0, info[s]["tips"][1:3]] - c0).mean(0) * 100
def finger_action(s, curl):
    I = info[s]; c = torch.tensor(curl, device=dev, dtype=torch.float32)[I["fing"] - 1]
    q = I["dflt"] + c * (I["far"] - I["dflt"]); return (q - I["dflt"]) / 1.5

p_start = {s: ctrl_point(s).clone() for s in HANDS}; LOGR = []; CORR = {s: torch.zeros(3, device=dev) for s in HANDS}
MC = {s: torch.zeros(3, device=dev) for s in HANDS}; MHOLD = {s: 0.0 for s in HANDS}; MWAIT = {}; MWT = {}; MDONE = {}; MIN_WIN = {}
frames, rec = [], []; T = 0.0; td = TD0; maxd = 0.0; A = env.action_manager.total_action_dim; errs = []
while T < EP and td < TD[-1]:
    a = torch.zeros(1, A, device=dev); e_max = 0.0; MWAIT.clear(); MIN_WIN.clear()
    for s, H in HANDS.items():
        if FIT:
            qd, tips_d = demo_q(s, td); qd = torch.tensor(qd, device=dev, dtype=torch.float32); o = off[s]; I = info[s]
            if T < PRE:  # start -> (fitted first pose shifted 6 cm out past the carton end) -> slide in
                # 6 cm out was not enough: the yawed hand's ring/little fingers still came down on the far major
                u = T / PRE; out = qd.clone()
                out[:3] += torch.tensor(AX[s] @ np.array([float(_g("OUT_X", 0.12)) * float(np.sign(DEM[s]["tips"][0, 1, 0])), 0, 0]), device=dev, dtype=torch.float32)
                q0 = torch.cat([torch.zeros(6, device=dev), I["dflt"]])
                # hold at the outside pose before sliding in: the wrist rotation (up to 90 deg) lags, a still-turning
                # hand swept the index across the near major (2026-12-10)
                qd = q0 + (out - q0) * min(1, u / 0.4) if u < 0.6 else out + (qd - out) * (u - 0.6) / 0.4
            qw = H.data.joint_pos[0, I["wid"]]
            # the wrist servos sag under load (left hand pitched 46 deg: thumb/index 1.3-1.6 cm off with joints on
            # target, 2026-12-10): integrate the thumb+index tip error into the wrist translation target
            if T >= PRE and not (MRT and MPH[s][0] <= td <= MPH[s][1]):
                tp_now = ((H.data.site_pos_w[0, I["tips"][:2]] - c0) * 100).mean(0)
                CORR[s] = (CORR[s] + (torch.tensor(tips_d[:2].mean(0), device=dev, dtype=torch.float32) - tp_now) / 100 * dt * 2.0).clamp(-0.03, 0.03)
            qd = qd.clone(); qd[:3] += CORR[s]
            w0, w1 = MPH[s]
            # after its push the hook keeps holding the minor open (demo: the right hand stays at its minor while the left
            # pushes); returned to the demo pose, the right fingers reached into the centre and blocked the left hand (3 N)
            if MRT and T >= PRE and w0 <= td and (td <= w1 or MDONE.get(s)) and (not MDONE.get(s) or MHOLDON):
                # live minor push: the index tip target is set from the minor's actual angle in the sim (offline fit
                # cannot see it: tips went over the still-flat minor, 2026-12-10). Not under the minor yet: go down in
                # the gap, then in under it MDEPTH below; under it: along its underside at angle + MLEAD.
                k = 3 if s == "right" else 2; sg = -1.0 if s == "right" else 1.0
                phi = float(um.flap_angles(env)[0, k]); cpos = C.data.root_link_pos_w[0]; MIN_WIN[s] = True
                if phi >= np.radians(float(_g("MTGT", 100))): MDONE[s] = True  # pushed: hold (MHOLDON) or back to the demo
                # hook (user, 2026-12-10): index / middle / ring curled to HOOK_AMT of their far limit, as in the F2
                # script (fingers straight down from the demo fit caught the minor edge with the upper links and
                # dragged the carton 9 cm); little finger straight (curled it sat in the hook mouth, F2). Control
                # point = mean of the three hooked tips
                u = 1.0
                if HOOK_ON:
                    hk = torch.tensor([any(nm.startswith(f"{s}_finger{k}_") for k in (2, 3, 4)) for nm in I["fn"]], device=dev)
                    MWT[s] = MWT.get(s, 0.0) + dt; u = min(1.0, MWT[s] / 1.0); hq = I["dflt"] + float(_g("HOOK_AMT", 0.5)) * (I["far"] - I["dflt"])
                    qd[6:] = torch.where(hk, qd[6:] * (1 - u) + hq * u, qd[6:])
                    if _g("HOOK_ROT", "1") == "1":  # F2 hook posture: palm down, fingers along the carton length (yawed demo hand: thumb + little finger rested on the minor edges either side of the 7.7 cm gap)
                        qd[3:6] = qd[3:6] * (1 - u)
                        qd[6:] = torch.where(hk, qd[6:], qd[6:] * (1 - u) + I["dflt"] * u)  # thumb / little at default, as in F2
                        # thumb curled in: at default it stuck out to y = 8.7 cm and pushed the open near major over (191 deg)
                        th1 = torch.tensor([nm.startswith(f"{s}_finger1_") for nm in I["fn"]], device=dev)
                        qd[6:] = torch.where(th1, I["dflt"] + float(_g(f"THUMB_AMT_{s[:1].upper()}", _g("THUMB_AMT", 0.5))) * u * (I["far"] - I["dflt"]), qd[6:])
                tipw = H.data.site_pos_w[0, I["tips"][1:4]].mean(0) if HOOK_ON else H.data.site_pos_w[0, I["tips"][1]]; tip = (tipw - cpos).cpu().numpy()

                hx = float(D["carton_size"][0]) / 2; RMm = 0.055; dxt = hx - sg * tip[0]; dzt = tip[2] - HZ
                cu, su = np.cos(phi), np.sin(phi)
                # under = below the minor's underside (cardboard + tip radius MTHK; a tip resting on top of the flat
                # minor at z 13.2 cm counted as under and pressed it down, 2026-12-10)
                MTHK = float(_g("MTHK", 0.008)); ex, ez = RMm * cu, RMm * su
                under = dxt > 0 and (0 < dxt * cu + dzt * su < RMm + (0.0 if MDONE.get(s) else float(_g("MSPAN_M", 0.02))) if _g("MSPAN", "1") == "1" else np.hypot(dxt, dzt) < RMm) and dzt * cu - dxt * su < -MTHK  # MSPAN: below the minor with its projection along the minor within the minor length (a deep hook at 6.7 cm from the hinge counted as not under, kept sliding out flat and its knuckle pushed the flat minor's edge sideways: no torque on the minor, carton dragged 4 cm)
                MD, rr = float(_g("MDEPTH", 0.028)), float(_g("MR", 0.7)) * RMm
                if under:
                    ang = min(phi + np.radians(float(_g("MLEAD", 25))), np.radians(130)) if not MDONE.get(s) else np.radians(float(_g("MHOLD_ANG", 115))); tdx, tdz = rr * np.cos(ang) + TCLR * np.sin(ang), rr * np.sin(ang) - TCLR * np.cos(ang)
                # thumb / index / middle all past the free edge before going down (the right thumb rested on the nx
                # edge and held the hand up, 2026-12-10)
                t3 = (H.data.site_pos_w[0, I["tips"][1:4] if _g("MCLR_HOOK") == "1" else I["tips"][1:] if HOOK_ON else I["tips"]] - cpos).cpu().numpy(); dx3 = hx - sg * t3[:, 0]  # hook: thumb left out (curled, z ~15.3 at the band edge, flickered in/out and bounced the hook up/down)
                ok3 = (dx3 > 0) & (t3[:, 2] < HZ + ez + 0.02) & (t3[:, 2] > HZ + ez - 0.004)  # only tips at/above the minor count as over it (tips already below its level sent the hook back up: both hooks bounced between up/down in the gap, 2026-12-10)  # only tips inside the end near the minor (outside ones gave a 6 cm shift that dragged the carton 9 cm)
                dxa = float(dx3[ok3].min()) if ok3.any() else 1.0; sh_in = min(0.03, max(0.0, ex + 0.012 - dxa))  # no tip at the minor's level = none over it (falling back to the hook centre sent a hook sliding under it back up)

                # hook links that will pass the free edge when sliding out must be below the minor's underside, not
                # only the tips (tips under but the ring finger link2/3 at z 12.4-12.8 pushed the flat minor's edge
                # sideways and dragged the carton 1-4 cm, 2026-12-10); deeper is only asked for when they are not
                exc = 0.0
                if HOOK_ON and _g("MLINK", "0") == "1":  # off: deeper hooks hit the far major (170 deg) and dragged the carton 2.4-12 cm
                    if f"_LB{s}" not in globals(): globals()[f"_LB{s}"] = H.find_bodies([f"{s}_finger[234]_link[234]"])[0]
                    lp = (H.data.body_link_pos_w[0, globals()[f"_LB{s}"]] - cpos).cpu().numpy(); ldx = hx - sg * lp[:, 0]
                    mk = (ldx > 0) & (ldx < RMm + 0.025)
                    if mk.any(): exc = min(float(_g("MLINK_MAX", 0.015)), max(0.0, float(lp[mk, 2].max()) - HZ - (ez - MTHK - float(_g("MLINK_CLR", 0.008)))))
                MEXD[s] = max(MEXD.get(s, 0.0), exc) if exc > 0.002 else MEXD.get(s, 0.0); MD2 = MD + MEXD[s]  # kept: sliding back up to MD lifted the links into the edge again
                if not under and dxa < ex + float(_g("MOVER", 0.004)):  # 0.8 cm caught the curled thumb 0.65 cm inside the edge and 2 cm above it  # over the minor: inward past its free edge, staying above it
                    BR = "over"; tdx, tdz = min(dxt + sh_in + 0.006, ex + 0.03), max(dzt, ez + 0.01)  # capped: relative steps walked the left hand past the centre
                elif not under and dzt > ez - MD2 + 0.009:  # in the gap: down below the free edge
                    BR = "down"; tdx, tdz = min(dxt + sh_in, ex + 0.03), ez - MD2
                elif not under:  # below the edge: slide out under the minor
                    BR = "slide"; tdx, tdz = rr * cu + MD2 * su, rr * su - MD2 * cu
                BR = "arc" if under else BR
                if MDONE.get(s) and _g("MHOLD_FIX", "1") == "1":  # holding: always the hold point on the minor's inner side (a hook judged not under fell into "down", whose x past a >90 deg minor lies outside the end: it pushed nx over to 259, 2026-12-10)
                    BR = "hold"; ang = np.radians(float(_g("MHOLD_ANG", 115))); tdx, tdz = rr * np.cos(ang) + TCLR * np.sin(ang), rr * np.sin(ang) - TCLR * np.cos(ang)
                if _g("BRDBG") and s == _g("BRDBG") and float(_g("BR_T0", 0)) < T < float(_g("BR_T0", 0)) + 1: print("BR", round(T, 2), BR, np.round(tip * 100, 1).tolist(), "dxa", round(dxa * 100, 2), "ok", ok3.tolist(), np.round(t3[:, 2] * 100, 1).tolist(), flush=True)
                ty = float(_g(f"MY_{s[:1].upper()}", 0.01 * sg if s.startswith("r") else -0.015))  # along the seam (F2: -1 / +1 cm); both thumbs are on +y, so the mirrored left +1 put the left palm/thumb at y 7-9 cm on the near major
                if HOOK_ON and u < 1:  # change posture above the minors in the open seam (turning inside the end swept the fingers into both majors, 170-190 deg)
                    tdx, tdz = max(dxt, ex + 0.015), max(dzt, float(_g("MUP", 0.05)))
                tgt = cpos + torch.tensor([sg * (hx - tdx), ty, HZ + tdz], device=dev, dtype=torch.float32)
                MC[s] = (MC[s] + (tgt - tipw) * dt * float(_g("MGAIN", 4.0))).clamp(-float(_g("MC_MAX", 0.12)), float(_g("MC_MAX", 0.12)))
                # demo clock waits for the minor: required angle grows linearly to MTGT over the window
                req = np.radians(float(_g("MTGT", 100))) * min(1.0, (td - w0) / max(w1 - w0 - float(_g("MEXT", 0.6)) * 0.5, 0.1))
                if not MDONE.get(s) and phi < req - np.radians(10) and MHOLD[s] < float(_g("MHOLD_S", 20)): MWAIT[s] = True; MHOLD[s] += dt
                if _g("MDBG") and abs(T * 2 - round(T * 2)) < dt / 2:
                    print("MDBG", s, round(T, 1), round(td, 2), "phi", round(np.degrees(phi)), "under", under, "tip", np.round(tip * 100, 1).tolist(), "tgt", np.round((tgt - cpos).cpu().numpy() * 100, 1).tolist(), "tips5", np.round(t3 * 100, 1).tolist(), "MC", np.round(MC[s].cpu().numpy() * 100, 1).tolist(), "qd", np.round(qd[:6].cpu().numpy(), 3).tolist(), "qw", np.round(H.data.joint_pos[0, I["wid"]].cpu().numpy(), 3).tolist(), "lim", np.round(H.data.soft_joint_pos_limits[0, I["wid"][:3]].cpu().numpy(), 3).tolist(), flush=True)
            else:
                MC[s] *= 0.995
            qd[:3] += torch.tensor(AX[s] @ MC[s].cpu().numpy(), device=dev, dtype=torch.float32)
            if _g("MDBG") and MIN_WIN.get(s) and abs(T * 2 - round(T * 2)) < dt / 2:
                print("QFIN", s, round(T, 1), "qd", np.round(qd[:6].cpu().numpy(), 3).tolist(), "qw", np.round(H.data.joint_pos[0, I['wid']].cpu().numpy(), 3).tolist(), "tgt_j", np.round(H.data.joint_pos_target[0, I['wid']].cpu().numpy(), 3).tolist(), "AX", np.round(AX[s], 2).tolist(), flush=True)
            a[0, o:o + 6] = ((qd[:6] - qw) / torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)).clamp(-1, 1)
            a[0, o + 6:o + 27] = (qd[6:] - I["dflt"]) / 1.5
            if T >= PRE:
                tp = ((H.data.site_pos_w[0, I["tips"][:2]] - c0) * 100).cpu().numpy()
                if not MIN_WIN.get(s): e_max = max(e_max, float(np.linalg.norm(tp - tips_d[:2], axis=1).max()))  # in the minor window the clock waits on the minor angle instead
                if _g("QDBG") and abs(T - round(T)) < dt / 2:
                    fq = H.data.joint_pos[0, H.find_joints([".*_finger.*"], preserve_order=True)[0]]
                    print("QDBG", s, round(T, 1), "tip err", np.linalg.norm(tp - tips_d[:2], axis=1).round(2), "wrist err", (qd[:6] - qw).cpu().numpy().round(3),
                          "finger err max", float((qd[6:] - fq).abs().max()), H.find_joints([".*_finger.*"], preserve_order=True)[1][int((qd[6:] - fq).abs().argmax())], flush=True)
            continue
        cp_d, curl_d, rot_d = demo_at(s, td); tgt = torch.tensor(cp_d, device=dev, dtype=torch.float32)
        if T < PRE:
            # pre-roll: to 6 cm outside the carton end at the first demo height, then slide in along x like the demo
            # (coming down from above landed on the raised major and flattened it, 2026-12-10)
            above = tgt.clone(); above[0] += 6 * float(np.sign(cp_d[0])); u = T / PRE
            tgt = p_start[s] + (above - p_start[s]) * min(1, u / 0.7) if u < 0.7 else above + (tgt - above) * (u - 0.7) / 0.3
            curl_d = curl_d * max(0.0, (T - (PRE - 1)) / 1.0); rot_d = rot_d * min(1.0, u / 0.7)
        p = ctrl_point(s); o = off[s]
        a[0, o:o + 3] = ((tgt - p) / 100 / 0.006).clamp(-1, 1)
        rot = torch.tensor(rot_d, device=dev, dtype=torch.float32)
        a[0, o + 3:o + 6] = ((rot - H.data.joint_pos[0, info[s]["wid"][3:]]) / 0.03).clamp(-1, 1)
        a[0, o + 6:o + 27] = finger_action(s, curl_d)
        if T >= PRE: e_max = max(e_max, float((tgt - p).norm()))
    env.step(a); T += dt
    if T >= PRE:
        errs.append(e_max)
        # above GATE the clock slows instead of stopping: a tip blocked by a flap froze the clock for good
        td += 0.0 if MWAIT else dt if e_max < GATE else dt * float(_g("SLOW", 0))
    fl = np.degrees(um.flap_angles(env)[0].cpu().numpy()); cp = (C.data.root_link_pos_w[0] - c0) * 1000
    maxd = max(maxd, float(cp[:2].norm()))
    if (fl >= 90).all() and "t_open" not in globals(): t_open = T
    if _g("REF"):
        o = env.scene.env_origins[0]; r = dict(t=T)
        for s, H in HANDS.items():
            c = s[0]; pid = H.find_bodies([f"{s}_palm_link"])[0][0]
            r[f"q_{s}"] = H.data.joint_pos_target[0].cpu().numpy(); r[f"qs_{s}"] = H.data.joint_pos[0].cpu().numpy()
            r[f"wrist_{c}"] = torch.cat([H.data.body_link_pos_w[0, pid] - o, H.data.body_link_quat_w[0, pid]]).cpu().numpy()
            r[f"tips_{c}"] = (H.data.site_pos_w[0, info[s]["tips"]] - o).cpu().numpy()
            r[f"contact_{c}"] = np.array([bool((env.scene[f"{s}_f{i}_obj"].data.found[0] > 0).any()) for i in range(1, 6)])
        r["obj_pose"] = torch.cat([C.data.root_link_pos_w[0] - o, C.data.root_link_quat_w[0]]).cpu().numpy()
        r["obj_internal"] = um.flap_angles(env)[0].cpu().numpy()
        rec.append(r)
    if _g("CDBG") and (_g("CDBG_EVERY") or abs(T * 4 - round(T * 4)) < dt * 2) and float(_g("CDBG_T0", 0)) < T < float(_g("CDBG_T1", 99)):
        import mujoco as _mj
        md = env.sim.mj_model
        if "_CD" not in globals(): globals()["_CD"] = _mj.MjData(md)
        _CD.qpos[:] = env.sim.data.qpos[0].cpu().numpy(); _mj.mj_forward(md, _CD); cc = {}
        for ci in range(_CD.ncon):
            c = _CD.contact[ci]; b1, b2 = md.body(md.geom_bodyid[c.geom1]).name, md.body(md.geom_bodyid[c.geom2]).name
            for x, y in ((b1, b2), (b2, b1)):
                if x.split("/")[0] in ("right", "left") and (_g("CDBG_ALL") or not y.split("/")[0] in ("right", "left")):
                    _f6 = np.zeros(6); _mj.mj_contactForce(md, _CD, ci, _f6)
                    cc[f"{x.split('/')[-1]}->{y.split('/')[-1]} @{np.round((c.pos - c0.cpu().numpy()) * 100, 1).tolist()} n{np.round(c.frame[:3], 2).tolist()} F{_f6[0]:.1f}"] = 1
        print("CDBG", round(T, 2), "carton", np.round(cp.cpu().numpy(), 1).tolist(), sorted(cc), flush=True)
    if int(round(T / dt)) % 2 == 0:
        frames.append(env.render())
        if _g("LOG"): LOGR.append(dict(T=T, td=td, fl=fl, **{f"tips_{s[0]}": ((HANDS[s].data.site_pos_w[0, info[s]["tips"]] - c0) * 100).cpu().numpy() for s in HANDS}))
    if abs(T * 2 - round(T * 2)) < dt / 2:
        print(f"t {T:5.1f} demo {td:4.2f} flaps {np.round(fl).astype(int).tolist()} carton mm {np.round(cp.cpu().numpy(),1).tolist()} err {e_max:.1f} "
              f"R {np.round(ctrl_point('right').cpu().numpy(),1).tolist()} L {np.round(ctrl_point('left').cpu().numpy(),1).tolist()}", flush=True)
fl = np.degrees(um.flap_angles(env)[0].cpu().numpy())
print(f"RES t {T:.1f} s demo clock {td:.2f}/{TD[-1]:.2f} flaps {dict(zip(FLAP_NAMES, np.round(fl,1).tolist()))} all>=90 {bool((fl >= 90).all())} "
      f"(first at {globals().get('t_open', float('nan')):.1f} s) carton max xy disp {maxd:.1f} mm | track err median {np.median(errs):.2f} cm p90 {np.percentile(errs,90):.2f}")
if _g("REF"):
    import json
    from dex_supermimic.tasks.track.objects import CartonFlaps
    ref = {k: np.stack([r[k] for r in rec]) for k in rec[0]}
    ref["obj_state"] = CartonFlaps.state_of(torch.tensor(ref["obj_internal"])).numpy()
    ref["meta"] = json.dumps(dict(object="carton_flaps", obj_state=[f"open_{n}" for n in FLAP_NAMES],
                                  frame="env (world minus env origin); wrist = palm_link pose [pos, quat wxyz]",
                                  contact="per-finger contact sensors <hand>_f<i>_obj (finger subtree vs carton subtree)",
                                  source="demo_flap.py (demo-following)"))
    np.savez(_g("REF"), **ref); print("REF saved", _g("REF"), len(rec))
if _g("LOG"): np.savez(_g("LOG"), **{k: np.stack([r[k] for r in LOGR]) for k in LOGR[0]})
imageio.mimsave(_g("OUT", "/tmp/flap_demo.mp4"), frames, fps=int(round(1 / dt / 2)))
