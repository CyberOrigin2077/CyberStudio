"""phaseK2 D2 replay (Dex-Cut-Cyberdex2, play cfg, no DR, tape force 2 N): wrists scripted from the demo, no policy.
Timeline = demo time + SHIFT (3 s) so the wrist servos (~6 cm/s) can reach the demo start.
Left: high -> above the demo hold pose (5 cm up, fingers open) -> down -> fingers close to the IK joints
(left_grip_cyberdex.npz). Right: P-control of the knife tip onto the demo knife-tip track (carton frame, D1).
Logs cut fraction, carton displacement, knife-left distance, tip error; writes an mp4."""
import os, numpy as np, torch, imageio
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um
from dex_supermimic.assets.unbox_scene import CARTON_H, BOARD
from dex_supermimic.tasks.unbox.cut_env_cfg import _START
SHIFT = 3.0; EP = float(os.environ.get("EP", 20.0))
demo = np.load("demo/demo_cut_v1.npz"); TD, TIP = demo["T"], demo["knife_tip"].copy(); ok = ~np.isnan(TIP[:, 0])
# the demo enters at the very +x end (x = 9.7 cm), where the bigger robot left hand sits (knife-left 1 cm -> knife_hit
# termination, 2026-12-09); the sim tape ends at TAPE_X_MAX (4 cm exemption), so clamp the entry to XMAX
XMAX = float(os.environ.get("XMAX", 0.0585)); TIP[:, 0] = np.minimum(TIP[:, 0], XMAX)
grip = np.load(os.environ.get("GRIP", "demo/left_grip_cyberdex.npz")); gq = grip["q"]; gnames = list(grip["names"]); LT = np.load("demo/left_targets.npz")
GRIP_WRIST = grip["wrist"] if "wrist" in grip else LT["wrist"]  # v2 (clamp) solves around its own wrist base point
TASK = os.environ.get("TASK", "Dex-Cut-Cyberdex2"); cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = 1; cfg.episode_length_s = EP + 1
for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
cfg.events["reset_carton"].params.update(xy_range=0.0, yaw_range=0.0); F = float(os.environ.get("FORCE", 2.0)); cfg.events["reset_tape"].params["force_range"] = (F, F)
cfg.observations["actor"].enable_corruption = False
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array"); env.reset(); dev = env.device; dt = env.step_dt; A = env.action_manager.total_action_dim
L, R, C = env.scene["left"], env.scene["right"], env.scene["carton"]
wn = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]; lw = L.find_joints(wn, preserve_order=True)[0]
lf_ids, lf_names = L.find_joints([".*_finger.*"], preserve_order=True); ldef = L.data.default_joint_pos[0, lf_ids]
top = C.data.root_link_pos_w[0].clone(); top[2] += CARTON_H + 2 * BOARD                     # carton frame origin (yaw 0)
w0 = env.scene.env_origins[0] + torch.tensor(_START["left"], device=dev)                    # left wrist_base at q = 0
hold_t = top + torch.tensor(GRIP_WRIST, device=dev, dtype=torch.float32) + torch.tensor(gq[:3], device=dev, dtype=torch.float32) - w0
# D4 audit behaviours: HOLD_DX shifts the whole left hold along x (another hold place); STOP_CUT lifts the knife
# once that cut fraction is reached; KNIFE_IDLE keeps the knife at its start; NEAR detours the tip 1.5 cm past the
# left thumb before the entry
HOLD_DX = float(os.environ.get("HOLD_DX", 0.0)); hold_t[0] += HOLD_DX; hold_t[2] += float(os.environ.get("HOLD_DZ", 0.015))  # HOLD_DZ: left wrist up (rebuilt hand: forearm rested on the table)
STOP_CUT = float(os.environ.get("STOP_CUT", 2.0)); KNIFE_IDLE = os.environ.get("KNIFE_IDLE") == "1"; NEAR = os.environ.get("NEAR") == "1"
STOPPED = [False]
REFS = []


def _u0_extra(env):
    """Route A U0 (2026-12-09): extra reference fields for the generic format: palm poses and fingertips of both
    hands (env frame), tool points (env frame), per-finger contact with the object (env 0, CPU mj_forward on a copy
    of the GPU state; a finger is in contact when any of its links touches a carton geom), video frame index."""
    import mujoco as _mj
    md = env.sim.mj_model
    if "_U0D" not in globals():
        globals()["_U0D"] = _mj.MjData(md)
        globals()["_U0F"] = {}
        for b_ in range(md.nbody):
            n = md.body(b_).name
            for side in ("left", "right"):
                for i in range(1, 6):
                    if f"{side}_finger{i}_" in n: _U0F[b_] = (side, i - 1)
    dd = _U0D
    dd.qpos[:] = env.sim.data.qpos[0].cpu().numpy(); dd.qvel[:] = env.sim.data.qvel[0].cpu().numpy(); _mj.mj_forward(md, dd)
    cont = {"left": np.zeros(5, bool), "right": np.zeros(5, bool)}
    for i in range(dd.ncon):
        c = dd.contact[i]; b1, b2 = md.geom_bodyid[c.geom1], md.geom_bodyid[c.geom2]
        for x, y in ((b1, b2), (b2, b1)):
            ny = md.body(y).name
            if x in _U0F and ("carton" in ny or "flap" in ny or "tape" in ny):
                sd, fi = _U0F[x]; cont[sd][fi] = True
    o = env.scene.env_origins[0]
    out = {}
    for side in ("left", "right"):
        E = env.scene[side]
        pid = E.find_bodies([f"{side}_palm_link"])[0][0]
        out[f"{side[0]}palm"] = torch.cat([E.data.body_link_pos_w[0, pid] - o, E.data.body_link_quat_w[0, pid]]).cpu().numpy()
        tids = E.find_sites([f"{side}_finger{i}_tip" for i in range(1, 6)], preserve_order=True)[0]
        out[f"{side[0]}tips_w"] = (E.data.site_pos_w[0, tids] - o).cpu().numpy()
        out[f"{side[0]}cont"] = cont[side]
    out["tool_w"] = (env.scene["right"].data.site_pos_w[0, env._knife_sites] - o).cpu().numpy()
    out["fi"] = len(frames)
    return out
NEAR_T = [None]
from dex_supermimic.tasks.unbox.demo_mdp import _to_carton as dm_to_carton
hold_q = torch.cat([hold_t, torch.tensor(gq[3:6], device=dev, dtype=torch.float32)])
fing_q = torch.tensor([gq[gnames.index(n)] for n in lf_names], device=dev, dtype=torch.float32)
# D3: SQ=1 -> after closing to the contact pose, move the finger servo targets to the squeeze pose (tips 2 cm inside
# the walls) = grip force; NOHOLD=1 -> the left hand stays at its start (control: the carton must move)
SQ, NOHOLD = os.environ.get("SQ", "1") == "1", os.environ.get("NOHOLD", "0") == "1"
gsq = grip["q_squeeze"]; sq_q = torch.tensor([gsq[gnames.index(n)] for n in lf_names], device=dev, dtype=torch.float32)
def lerp(a, b, u): u = min(1.0, max(0.0, u)); return a + (b - a) * u
def left_target(t):
    up = hold_q.clone(); up[2] += 0.05; start = torch.zeros(6, device=dev)
    if t < 1.0: return start, ldef
    if t < 6.0: return lerp(start, up, (t - 1.0) / 5.0), ldef
    if t < 7.5: return lerp(up, hold_q, (t - 6.0) / 1.5), ldef
    if t < 8.5: return hold_q, lerp(ldef, fing_q, (t - 7.5) / 1.0)
    return hold_q, (lerp(fing_q, sq_q, (t - 8.5) / 0.5) if SQ else fing_q)
t_first = TD[ok][0] + SHIFT; tip_first = torch.tensor(TIP[ok][0], device=dev, dtype=torch.float32)
def tip_target(t, tip0):
    if KNIFE_IDLE: return tip0
    if STOPPED[0]: return STOPPED[1]
    # NEAR (audit F): detour to 2 cm beside the left thumb tip (demo hold tips, D4), above the top so the carton does
    # not block it (first version aimed at (7, 3.5, 0) cm on the top surface: blocked, never closer than 3.4 cm)
    # v3: v2 did reach its point (6.3, 4.0, 0.7) cm at 7 s, but the left hand only closes at ~9 s, so it stayed 4.3 cm
    # away -> detour AFTER the cut is done, toward the LIVE left thumb tip (2 cm beside it, 1 cm up), for 3 s
    if NEAR and NEAR_T[0] is not None and t < NEAR_T[0] + 3.0:
        Ls = env.scene["left"]; th = Ls.data.site_pos_w[0, Ls.find_sites(["left_finger1_tip"])[0][0]].unsqueeze(0)
        thc = dm_to_carton(env, th.unsqueeze(0))[0, 0]; return thc + torch.tensor([0.0, -0.02, 0.01], device=dev)
    # approach from the cut side: 3 cm toward -x and 3 cm up from the entry, then diagonally in (straight down from
    # 6 cm above the entry passed 2.8 cm from the left index link3, which stands above the top, 2026-12-09)
    above = tip_first.clone(); above[0] -= 0.03; above[2] = 0.03; above[1] = 0.0
    if t < t_first - 2.0: return lerp(tip0, above, t / (t_first - 2.0))
    if t < t_first: return lerp(above, tip_first, (t - (t_first - 2.0)) / 2.0)
    td = TDEMO[0]
    if td > TD[ok][-1]: return torch.tensor(TIP[ok][-1], device=dev, dtype=torch.float32) + torch.tensor([0, 0, 0.05], device=dev)
    p = [np.interp(td, TD[ok], TIP[ok, k]) for k in range(3)]
    # D3: from the demo cut start on, keep the tip at least 2.5 mm into the slot (the demo lowers the knife while
    # already moving; at the entry the tip was 1 mm above the slot window over the +x end cell, cut 31/32, 2026-12-09)
    if td >= demo["cut_t"][0] and td <= demo["cut_t"][1]: p[2] = min(p[2], -0.0025)
    # seam centre: the demo tip is at y = +3 mm (median, within its measurement error) but the seam is 5 mm wide,
    # so the blade sat on the flap (no-hold control never entered the slot, 2026-12-09)
    if td <= demo["cut_t"][1]: p[1] = 0.0
    return torch.tensor(p, device=dev, dtype=torch.float32)
ENTERED = [False]
SNAPS = {} if os.environ.get("SNAP") else None
TDEMO = [t_first - SHIFT]  # demo clock: advances only while the tip tracks within 1 cm (servo ~6 cm/s, 2026-12-09)
frames, log = [], []; tip0 = cm.knife_tip_carton(env)[0].clone(); t = 0.0; minkl = 9.0; maxdisp = 0.0; terr = []
while t < EP:
    a = torch.zeros(1, A, device=dev)
    lq, fq = left_target(t)
    if NOHOLD: lq, fq = torch.zeros(6, device=dev), ldef
    if os.environ.get("LEFT_TOP") == "1": lq = lq.clone(); lq[2] += 0.03; fq = ldef
    a[0, 0:6] = ((lq - L.data.joint_pos[0, lw]) / torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)).clamp(-1, 1)
    a[0, 6:27] = (fq - ldef) / 1.5
    tip = cm.knife_tip_carton(env)[0]
    if not STOPPED[0] and float(cm.cut_fraction(env)[0]) >= STOP_CUT: STOPPED[:] = [True, tip + torch.tensor([0, 0, 0.05], device=dev)]
    if NEAR and NEAR_T[0] is None and float(cm.cut_fraction(env)[0]) >= 1.0: NEAR_T[0] = t
    tg = tip_target(t, tip0); a[0, 27:30] = ((tg - tip) / 0.006).clamp(-1, 1)
    if os.environ.get("JITTER") == "1" and float(cm.cut_fraction(env)[0]) >= 1.0: a = torch.randint(0, 2, a.shape, device=dev).float() * 2 - 1
    _CD = float(os.environ.get("CDBG_DT", 1.0))
    if os.environ.get("CDBG") and abs(t / _CD - round(t / _CD)) < dt / (2 * _CD) and float(os.environ.get("CDBG_T0", 7)) < t < float(os.environ.get("CDBG_T1", 99)):
        # left-hand contact forces, env 0: copy the GPU state into a CPU MjData and run mj_forward
        import mujoco as _mj
        md = env.sim.mj_model
        if "CD" not in globals(): globals()["CD"] = _mj.MjData(md)
        dd = CD; dd.qpos[:] = env.sim.data.qpos[0].cpu().numpy(); dd.qvel[:] = env.sim.data.qvel[0].cpu().numpy()
        dd.ctrl[:] = env.sim.data.ctrl[0].cpu().numpy(); _mj.mj_forward(md, dd)
        F = {}; f6 = np.zeros(6)
        for i in range(dd.ncon):
            c = dd.contact[i]; b1, b2 = md.body(md.geom_bodyid[c.geom1]).name, md.body(md.geom_bodyid[c.geom2]).name
            for x, y in ((b1, b2), (b2, b1)):
                if x.startswith("left/") or x.startswith("left_") or "left_" in x:
                    other = "carton" if "carton" in y or "flap" in y else ("table" if "table" in y else None)
                    if other:
                        _mj.mj_contactForce(md, dd, i, f6); key = f"{x.split('/')[-1].replace('left_', '')}->{other}"; F[key] = round(F.get(key, 0) + abs(f6[0]), 1)
        # total force of the left hand ON the carton (world = carton frame, yaw 0): +x = toward the held end, -z = pressing down
        Ftot = np.zeros(3); Fpy = 0.0; Fny = 0.0
        for i in range(dd.ncon):
            c = dd.contact[i]; b1, b2 = md.body(md.geom_bodyid[c.geom1]).name, md.body(md.geom_bodyid[c.geom2]).name
            l1, l2 = "left_" in b1, "left_" in b2; k1, k2 = ("carton" in b1 or "flap" in b1), ("carton" in b2 or "flap" in b2)
            if (l1 and k2) or (l2 and k1):
                _mj.mj_contactForce(md, dd, i, f6); fw = c.frame.reshape(3, 3).T @ f6[:3]  # force on geom2 from geom1 (contact frame -> world)
                fw = fw if l1 else -fw
                Ftot += fw; Fpy += max(0.0, -fw[1]) if c.pos[1] > 0 else 0.0; Fny += max(0.0, fw[1]) if c.pos[1] < 0 else 0.0
        print("CDBG", round(t, 1), "cut", round(float(cm.cut_fraction(env)[0]), 2), "disp mm", round(float(um.carton_disp_penalty(env)[0]) * 1000, 1),
              "| left->carton total F (x,y,z) N", Ftot.round(2), "squeeze +y wall", round(Fpy, 2), "-y wall", round(Fny, 2), "|", F)
    if os.environ.get("GDBG") and abs(t - round(t)) < dt / 2:
        from dex_supermimic.tasks.unbox import demo_mdp as _dm2
        g = float(_dm2.sides_grip(env)[0]); _tp = _dm2._to_carton(env, L.data.site_pos_w[:, env._ltip_ids])[0] * 100
        print("GDBG", round(t), "grip", g, "touch", bool((env.scene["left_carton"].data.found > 0).any()), "y", _tp[:, 1].cpu().numpy().round(1), "z", _tp[:, 2].cpu().numpy().round(1), "cut", round(float(cm.cut_fraction(env)[0]), 2))
    if os.environ.get("DBG") and int(t / dt) % 10 == 0 and t_first - 4 < t < t_first: print("DBG", round(t, 2), "tip", (tip * 100).cpu().numpy().round(1), "tg", (tg * 100).cpu().numpy().round(1), "kl", round(float(cm.left_knife_dist(env)[0]) * 100, 1))
    _, _, te, _, _ = env.step(a); t += dt
    # K3: record the reference trajectory (REF=path): joint targets and states of both hands, knife tip, left tips,
    # tape, carton, per env step (before the auto-reset of the terminating step: recorded only if not terminated)
    if os.environ.get("REF") and not bool(te[0]):
        from dex_supermimic.tasks.unbox import demo_mdp as _dmr
        _dmr.left_demo_hold(env)
        REFS.append(dict(lt=L.data.joint_pos_target[0].cpu().numpy(), rt=R.data.joint_pos_target[0].cpu().numpy(),
                         lq=L.data.joint_pos[0].cpu().numpy(), rq=R.data.joint_pos[0].cpu().numpy(),
                         tip=cm.knife_tip_carton(env)[0].cpu().numpy(), ltips=_dmr._to_carton(env, L.data.site_pos_w[:, env._ltip_ids])[0].cpu().numpy(),
                         tape=env._tape[0].cpu().numpy(), carton=(C.data.root_link_pos_w[0] - env.scene.env_origins[0]).cpu().numpy(),
                         cquat=C.data.root_link_quat_w[0].cpu().numpy(), cut=float(cm.cut_fraction(env)[0]), t=t, **_u0_extra(env)))
    RET = RET + env.reward_manager._step_reward[0] * dt if 'RET' in globals() else env.reward_manager._step_reward[0] * dt
    # D4: snapshots of the passing scripted run for demo starts (SNAP=path): hold (left squeezed, knife above the
    # entry), slot (tip entered the slot), mid (half the tape cut)
    if SNAPS is not None:
        cf = float(cm.cut_fraction(env)[0])
        key = "hold" if ("hold" not in SNAPS and t > 9.2 and not ENTERED[0]) else ("slot" if ("slot" not in SNAPS and ENTERED[0]) else ("mid" if ("mid" not in SNAPS and cf >= 0.5) else None))
        if key:
            cr = C.data.root_link_pos_w[0] - env.scene.env_origins[0]
            tips_c = torch.stack([L.data.site_pos_w[0, L.find_sites([f"left_finger{k}_tip"])[0][0]] for k in range(1, 6)]) - top
            SNAPS[key] = dict(t=t, left_q=L.data.joint_pos[0].cpu().numpy(), left_target=torch.cat([lq + 0 * lq, fq]).cpu().numpy(),
                              right_q=R.data.joint_pos[0].cpu().numpy(), tape=env._tape[0].cpu().numpy(), carton=cr.cpu().numpy(),
                              left_tips_carton=tips_c.cpu().numpy(), left_palm_carton=(L.data.body_link_pos_w[0, L.find_bodies(["left_palm_link"])[0][0]] - top).cpu().numpy(),
                              tip=cm.knife_tip_carton(env)[0].cpu().numpy())
            print("SNAP", key, round(t, 2), "cut", cf, "carton", (cr * 1000).cpu().numpy().round(1))
    if t > t_first:
        terr.append(float((tg - tip).norm()))
        # D3: at the demo cut start, hold the demo clock until the tip is in the slot (z < -1.5 mm): with only the
        # 1 cm error gate the clock ran on while the tip was still a few mm above the slot -> the +x end cells were
        # passed above the tape (1 N: cells 26-30 missed, 2 N: cell 31; 2026-12-09)
        entering = TDEMO[0] >= demo["cut_t"][0] and not ENTERED[0]
        if entering and float(tip[2]) < -0.0015: ENTERED[0] = True
        if float((tg - tip).norm()) < 0.01 and not (entering and not ENTERED[0]): TDEMO[0] += dt
    kl = float(cm.left_knife_dist(env)[0])
    if kl < minkl:
        minkl, t_minkl, tip_minkl = kl, t, [round(float(v)*100, 1) for v in tip]
        kp = torch.stack([R.data.site_pos_w[0, R.find_sites(["knife_tip"])[0][0]], R.data.site_pos_w[0, R.find_sites(["knife_mid"])[0][0]]])
        lp = torch.cat([L.data.body_link_pos_w[0], L.data.site_pos_w[0]]); names_l = list(L.body_names) + list(L.site_names)
        dd = torch.cdist(kp, lp); j = int(dd.min(0).values.argmin()); near_part = (names_l[j], ["tip", "blade mid"][int(dd[:, j].argmin())])
    maxdisp = max(maxdisp, float(um.carton_disp_penalty(env)[0]))  # was on the line above (only ran on a new minimum)
    if bool(te[0]): print("TERM", [k for k in env.termination_manager.active_terms if bool(env.termination_manager.get_term(k)[0])]); print("TERMINATED at", round(t, 2)); break
    if int(round(t / dt)) % 2 == 0: frames.append(env.render())
    if abs(t * 2 - round(t * 2)) < dt / 2: print(f"t {t:5.2f} tip {[round(float(v)*100,1) for v in tip]} cm  cut {float(cm.cut_fraction(env)[0]):.2f}  disp {float(um.carton_disp_penalty(env)[0])*1000:.1f} mm  knife-left {float(cm.left_knife_dist(env)[0])*100:.1f} cm", flush=True)
print("closest knife-left at t", round(t_minkl, 2), "tip", tip_minkl, "nearest", near_part)
sums = {k: round(float(RET[i]), 2) for i, k in enumerate(env.reward_manager.active_terms) if abs(float(RET[i])) > 1e-3}
print("RETURN", round(sum(sums.values()), 2), sums)
print("TAPE (cell 0 = -x end ... 31 = +x end, x = cut):", "".join("x" if v else "." for v in env._tape[0].tolist()), "| cell x range cm", round(cm.TAPE_X_MIN*100, 2), round(cm.TAPE_X_MAX*100, 2))
print(f"RES force {F} SQ {SQ} NOHOLD {NOHOLD} | cut {float(cm.cut_fraction(env)[0]):.3f} | carton max disp {maxdisp*1000:.1f} mm | knife-left min {minkl*100:.1f} cm | tip tracking err median {np.median(terr)*1000:.1f} mm, p90 {np.percentile(terr,90)*1000:.1f} mm")
if os.environ.get("REF"):
    np.savez(os.environ["REF"], **{k: np.stack([r[k] for r in REFS]) for k in REFS[0]})
    print("REF saved", len(REFS), "steps, final cut", REFS[-1]["cut"])
if SNAPS is not None:
    np.savez(os.environ["SNAP"], **{f"{k}__{kk}": vv for k, v in SNAPS.items() for kk, vv in v.items()}, left_joint_names=np.array(L.joint_names), right_joint_names=np.array(R.joint_names))
imageio.mimsave(os.environ.get("OUT", "/tmp/d2_replay.mp4"), frames, fps=int(round(1 / dt / 2)))
