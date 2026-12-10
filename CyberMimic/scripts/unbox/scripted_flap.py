"""F2 (phaseF_flap_routeA_plan.md): scripted flap opening on Dex-Flap-Cyberdex (play cfg, no policy).

Wrist hinges stay 0 (palms down). Each hand follows waypoints of a control point (carton frame, cm, origin bottom
centre) with closed-loop wrist actions (target - actual control point), like replay_d2.py.
- Majors: only the middle finger straight (others curled out of the way, they end up outside the box end); the
  hand comes in from its end just above the minors, under the raised major (30 deg), lifts it and sweeps it past
  the hinge line -> ~120 deg. Right hand opens the far major (ny) first, then the left hand the near one (py).
- Minors: fingers 2-5 curled into a hook, tips down into the centre gap between the minors, then outward under
  the minor and up in an arc about its hinge -> past 90 deg.
Env vars: V (cm/s), EP (s), OUT (mp4), REF (npz of the recorded run)."""
import os, numpy as np, torch, imageio
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import mdp as um
from dex_supermimic.assets.unbox_scene import FLAP_NAMES

V = float(os.environ.get("V", 10.0)) / 100  # faster does not help: the wrist servos (~6 cm/s) limit, carton moves more
EP = float(os.environ.get("EP", 40.0)); EP = float(os.environ.get("EP", 40.0))
cfg = load_env_cfg("Dex-Flap-Cyberdex", play=True); cfg.scene.num_envs = 1; cfg.episode_length_s = EP + 1
_g = os.environ.get  # camera override (2026-12-10: HD top view render)
if _g("AZ"): cfg.viewer.azimuth, cfg.viewer.elevation, cfg.viewer.distance = float(_g("AZ")), float(_g("EL", -80)), float(_g("DIST", 0.45))
if _g("W"): cfg.viewer.width, cfg.viewer.height = int(_g("W")), int(_g("H", 720))
cfg.observations["actor"].enable_corruption = False
if os.environ.get("MAJOR_REST"): cfg.events["reset_carton"].params["major_rest"] = float(os.environ["MAJOR_REST"])
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array"); env.reset(); dev = env.device; dt = env.step_dt
if os.environ.get("W"):
    _m = env.sim.mj_model; _m.vis.global_.offwidth = max(_m.vis.global_.offwidth, cfg.viewer.width); _m.vis.global_.offheight = max(_m.vis.global_.offheight, cfg.viewer.height)
C = env.scene["carton"]; c0 = C.data.root_link_pos_w[0].clone()
HANDS = {s: env.scene[s] for s in ("right", "left")}
WN = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]
info = {}
for s, H in HANDS.items():
    fid, fn = H.find_joints([".*_finger.*"], preserve_order=True)
    lim = H.data.soft_joint_pos_limits[0, fid]
    far = torch.where(lim[:, 0].abs() > lim[:, 1].abs(), lim[:, 0], lim[:, 1])
    tips = H.find_sites([f"{s}_finger{k}_tip" for k in range(1, 6)], preserve_order=True)[0]
    info[s] = dict(fid=fid, fn=fn, far=far, dflt=H.data.default_joint_pos[0, fid], tips=tips,
                   wid=H.find_joints(WN, preserve_order=True)[0])
off = {"right": 0, "left": 27}  # action layout: right_wrist(6) right_fingers(21) left_wrist(6) left_fingers(21)

def curl_q(s, fingers, amount=0.5):
    I = info[s]; q = I["dflt"].clone()
    for j, n in enumerate(I["fn"]):
        if any(n.startswith(f"{s}_finger{k}_") for k in fingers): q[j] = amount * I["far"][j]
    return q

def ctrl_point(s, mode):
    p = HANDS[s].data.site_pos_w[0, info[s]["tips"]] - c0
    return (p[2] if mode == "mid" else p[1:4].mean(0)) * 100  # cm, carton frame (yaw 0, no jitter in play)

MAJ = (2, 4, 5)  # curled for the major push (index, ring, little); middle straight
HOOK = (2, 3, 4)  # little finger straight: curled, the short finger sat inside the hook mouth and hit the minor edge
def mirror(w): return [((-x, -y, z), m, c) for (x, y, z), m, c in w]
# sweep below the flap edge (a 70 deg flap's edge is at z 18.4: a sweep at 19.5 passed over it, 2026-12-09);
# end at (-7.5, 16.5) = ~120 deg, then back off toward the seam before going up
# entry under the raised major: as close to the seam and as low as the minor below allows (minor top 13.3 cm + finger
# radius ~0.8): a 24 deg start (rest - jitter, sagging further) blocked the entry at y = -2, z = 14.4 (2026-12-09)
YI, ZI = float(os.environ.get("Y_IN", 1.2)), float(os.environ.get("Z_IN", 14.2))
R_MAJ = [((-15, -YI, 22), "mid", MAJ), ((-15, -YI, ZI), "mid", MAJ), ((-6, -YI, ZI), "mid", MAJ), ((-6, -YI, 16.5), "mid", MAJ),
         ((-6, -3, 17.5), "mid", MAJ), ((-6, -5, 17.5), "mid", MAJ), ((-6, -7.5, 16.5), "mid", MAJ), ((-6, -4, 16.5), "mid", MAJ),
         ((-6, -4, 26), "mid", MAJ)]
# hook goes 2.8 cm below the minor before sliding out: at 11.8 the little finger link4 (1.4 cm above the tip mean)
# hit the minor's inner edge and pushed the carton 18 mm (2026-12-09)
# descend at x = -0.5: the little finger sits >= 1.7 cm further out than the tip mean, at -2 its link3 landed on
# the minor's inner edge (gap edge at -3.85)
R_MIN = [((-0.5, -1, 24), "hook", HOOK), ((-0.5, -1, 10.5), "hook", HOOK), ((-5, -1, 10.5), "hook", HOOK), ((-5.5, -1, 14.5), "hook", HOOK),
         ((-7, -1, 16.5), "hook", HOOK), ((-9.5, -1, 17.5), "hook", HOOK), ((-11.5, -1, 16.5), "hook", HOOK), ((-11.5, -1, 24), "hook", HOOK),
         ((-16, -1, 26), "hook", HOOK)]
L_MAJ = mirror(R_MAJ)
PLAN = {"right": R_MAJ + R_MIN, "left": L_MAJ + mirror(R_MIN)}
# gates: left starts its majors when the right hand has finished its major (waypoint 9); left minors after the right is done
# right minors only after the left major is done (the hook flattened a half-open major, 2026-12-09)
# the left hand starts when the right one begins to lift (the majors sag 30 -> 22 deg in 19 s with the friction
# crease model; at 20 deg the left middle finger hit the py end edge and pushed the carton 30 mm, 2026-12-09)
# The right hook only starts after its own major is past 90 deg (it flattened a 70 deg major, 2026-12-09); it does
# not cross the left major sweep (x <= -0.5 vs x = +6). The two hooks share the centre gap: the left one goes down
# once the right one has slid out under its minor (right waypoint 3 of R_MIN).
GATE = {("left", 0): ("right", 3), ("left", len(R_MAJ)): ("right", len(R_MAJ) + 3)}

st = {s: dict(i=0, seg_t=0.0, p0=None, mode=None, curl_wait=0.0, done=False) for s in HANDS}
def step_hand(s, a):
    S = st[s]; I = info[s]; o = off[s]
    if S["i"] >= len(PLAN[s]):
        S["done"] = True; tq = S.get("lastq", I["dflt"]); a[0, o + 6:o + 27] = (tq - I["dflt"]) / 1.5; return
    g = GATE.get((s, S["i"]))
    target, mode, curl = PLAN[s][S["i"]]
    if g and st[g[0]]["i"] < g[1] and not (S["p0"] is not None):
        tq = S.get("lastq", I["dflt"]); a[0, o + 6:o + 27] = (tq - I["dflt"]) / 1.5; return
    tq = curl_q(s, curl); a[0, o + 6:o + 27] = (tq - I["dflt"]) / 1.5
    if S.get("lastq") is None or not torch.equal(tq, S["lastq"]) or mode != S["mode"]:
        S["lastq"] = tq; S["mode"] = mode; S["curl_wait"] = 0.6; S["p0"] = None
    if S["curl_wait"] > 0: S["curl_wait"] -= dt; return
    p = ctrl_point(s, mode)
    if S["p0"] is None: S["p0"] = p.clone(); S["seg_t"] = 0.0
    tgt = torch.tensor(target, device=dev, dtype=torch.float32)
    L = float((tgt - S["p0"]).norm()) / 100; u = min(1.0, S["seg_t"] * V / max(L, 1e-6))
    cur = S["p0"] + (tgt - S["p0"]) * u
    a[0, o:o + 3] = ((cur - p) / 100 / 0.006).clamp(-1, 1)
    hold = (torch.zeros(3, device=dev) - HANDS[s].data.joint_pos[0, I["wid"][3:]]) / 0.03
    a[0, o + 3:o + 6] = hold.clamp(-1, 1)
    S["seg_t"] += dt
    err = float((tgt - p).norm())
    if u >= 1.0 and (err < 0.6 or S["seg_t"] > L / V + 1.5):
        S["log"] = S.get("log", []) + [(round(T, 2), S["i"], round(err, 2))]
        S["i"] += 1; S["p0"] = None

def contacts_dbg():
    import mujoco as _mj
    md = env.sim.mj_model
    if "_CD" not in globals(): globals()["_CD"] = _mj.MjData(md)
    dd = _CD; dd.qpos[:] = env.sim.data.qpos[0].cpu().numpy(); dd.qvel[:] = env.sim.data.qvel[0].cpu().numpy(); _mj.mj_forward(md, dd)
    out = {}
    for i in range(dd.ncon):
        c = dd.contact[i]; b1, b2 = md.body(md.geom_bodyid[c.geom1]).name, md.body(md.geom_bodyid[c.geom2]).name
        for x, y in ((b1, b2), (b2, b1)):
            if (x.startswith("right/") or x.startswith("left/")) and y.startswith("carton/"):
                k = f"{x.split('/')[1]}->{y.split('/')[1]}"; out[k] = round(min(out.get(k, 1.0), c.dist) * 1000, 1)
    return out
frames, rec = [], []; T = 0.0; maxd = 0.0; A = env.action_manager.total_action_dim
while T < EP and not all(S["done"] for S in st.values()):
    a = torch.zeros(1, A, device=dev)
    for s in HANDS: step_hand(s, a)
    env.step(a); T += dt
    fl = np.degrees(um.flap_angles(env)[0].cpu().numpy()); cp = (C.data.root_link_pos_w[0] - c0) * 1000
    maxd = max(maxd, float(cp[:2].norm()))
    if (fl >= 90).all() and "t_open" not in globals(): t_open = T
    if os.environ.get("REF"):
        # generic reference (track_mdp / make_ref.py format), env frame; contacts from the task's per-finger sensors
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
    if int(round(T / dt)) % 2 == 0: frames.append(env.render())
    if abs(T * 2 - round(T * 2)) < dt / 2:
        print(f"t {T:5.1f} wp R{st['right']['i']} L{st['left']['i']} flaps {np.round(fl).astype(int).tolist()} carton mm {np.round(cp.cpu().numpy(),1).tolist()}"
              f" {contacts_dbg() if os.environ.get('CDBG') else ''} R {np.round(ctrl_point('right', st['right']['mode'] or 'mid').cpu().numpy(),1).tolist()} L {np.round(ctrl_point('left', st['left']['mode'] or 'mid').cpu().numpy(),1).tolist()}", flush=True)
fl = np.degrees(um.flap_angles(env)[0].cpu().numpy())
print("waypoint log", {s: st[s].get("log") for s in st})
print(f"RES t {T:.1f} s flaps {dict(zip(FLAP_NAMES, np.round(fl,1).tolist()))} all>=90 {bool((fl >= 90).all())} (first at {globals().get('t_open', float('nan')):.1f} s) carton max xy disp {maxd:.1f} mm")
if os.environ.get("REF"):
    import json
    from dex_supermimic.tasks.track.objects import CartonFlaps
    ref = {k: np.stack([r[k] for r in rec]) for k in rec[0]}
    ref["obj_state"] = CartonFlaps.state_of(torch.tensor(ref["obj_internal"])).numpy()
    ref["meta"] = json.dumps(dict(object="carton_flaps", obj_state=[f"open_{n}" for n in FLAP_NAMES],
                                  frame="env (world minus env origin); wrist = palm_link pose [pos, quat wxyz]",
                                  contact="per-finger contact sensors <hand>_f<i>_obj (finger subtree vs carton subtree)",
                                  source=f"scripted_flap.py V={V*100:.0f} cm/s, major_rest {cfg.events['reset_carton'].params.get('major_rest', 'default')}"))
    np.savez(os.environ["REF"], **ref)
    cl, cr = ref["contact_l"].astype(int), ref["contact_r"].astype(int)
    print("REF saved", os.environ["REF"], len(rec), "steps; final state", ref["obj_state"][-1].round(3),
          "| contact fraction L", cl.mean(0).round(2), "R", cr.mean(0).round(2))
imageio.mimsave(os.environ.get("OUT", "/tmp/flap_scripted.mp4"), frames, fps=int(round(1 / dt / 2)))
