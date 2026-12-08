"""K0 scripted checks for Dex-Cut-Wuji2 (no DR, F = 5 N unless FORCE is set).
Right: knife tip to the +x end of the seam, down into the slot, along -x at 4 cm/s, then up.
Left (HOLD=1): fingertips pressed onto the top of the carton's +x end on the far (+y) flap, 1 cm below the rim
target so the servo presses down; HOLD=0: left hand stays home."""
import math, os, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um
from dex_supermimic.assets.unbox_scene import CARTON_H as H

HOLD = os.environ.get("HOLD", "1") == "1"
LX, LY, LPRESS = float(os.environ.get("LX", 0.06)), float(os.environ.get("LY", 0.035)), float(os.environ.get("LPRESS", 0.01))
cfg = load_env_cfg("Dex-Cut-Wuji2", play=True) if "play" in load_env_cfg.__code__.co_varnames else load_env_cfg("Dex-Cut-Wuji2")
cfg.scene.num_envs = 1
cfg.episode_length_s = float(os.environ.get("EP", 15.0))
for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
cfg.events["reset_carton"].params.update(xy_range=0.0, yaw_range=0.0)
cfg.events["reset_tape"].params["force_range"] = (float(os.environ.get("FORCE", 2.0)),) * 2
cfg.observations["actor"].enable_corruption = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; dt = env.step_dt
L, R = env.scene["left"], env.scene["right"]
lw = L.find_joints(["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"], preserve_order=True)[0]
rw = R.find_joints(["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"], preserve_order=True)[0]
ltips = L.find_sites([f"left_finger{k}_tip" for k in (2, 3, 4, 5)], preserve_order=True)[0]

def lerp(a, b, u): u = min(1.0, max(0.0, u)); return [x + (y - x) * u for x, y in zip(a, b)]

def right_plan(t):  # knife tip target, carton frame (origin on the tape surface at the seam centre)
    if os.environ.get("KNIFE_IDLE"): return [-0.16, 0.0, 0.075]  # whole episode (was only after the descent: audit A/B bug)
    # The wrist servo tops out at ~6 cm/s (kp 600 / kv 60 with the 6 mm per-step action), so every leg is timed
    # below that. 1) over the top to the +x end, 2) down into the slot, 3) wait for the left grip, 4) cut along -x
    # at 4 cm/s, 5) lift. -1.5 mm = inside the 3 mm cut window.
    a, b = [SX, 0.0, 0.04], [SX, 0.0, -0.0025]
    if t < 5.0: return lerp([-0.16, 0.0, 0.075], [SX, 0.0, 0.075], t / 5.0)
    if t < 6.0: return lerp([SX, 0.0, 0.075], b, (t - 5.0) / 1.0)
    if t < T_CUT: return b
    if os.environ.get("KNIFE_HOLD") and t > T_CUT: return lerp(b, [float(v) for v in os.environ["KNIFE_HOLD"].split(",")], (t - T_CUT) / 1.0)
    if os.environ.get("KNIFE_AT_LEFT") and t > T_CUT: return lerp(b, [0.13, -0.01, 0.03], (t - T_CUT) / 2.0)
    if t < T_CUT + CUT_DUR: return lerp(b, [CUT_TO, 0.0, CUT_Z], (t - T_CUT) / CUT_DUR)
    return lerp([-0.0995, 0.0, -0.0025], [-0.13, 0.0, 0.06], (t - T_CUT - 6.5) / 1.0) if t > T_CUT + 6.5 else [-0.0995, 0.0, -0.0025]


SX = float(os.environ.get("START_X", 0.0595))  # tape now ends at x = 6 cm  # knife entry point along the seam
CUT_DUR = float(os.environ.get("CUT_DUR", 6.0))
CUT_Z = float(os.environ.get("CUT_Z", -0.0025))
CUT_TO = float(os.environ.get("CUT_TO", -0.0995))
T_CUT = float(os.environ.get("T_CUT", 8.5))


# Demo (mcap 7-10.3 s, seam frame): left thumb tip y=+6 cm, finger tips y=-6 cm, 4-8 cm below the top, at the
# +x end; wrist beyond the end. -> PINCH mode: palm servo target above the end, fingers wrap the -y wall, thumb the +y wall.
PINCH = os.environ.get("PINCH", "0") == "1"
LYAW = float(os.environ.get("LYAW", 0.0))  # +pi/2: the mirrored left hand points its fingers -y
PX, PY, PZ = float(os.environ.get("PX", 0.075)), float(os.environ.get("PY", 0.0)), float(os.environ.get("PZ", 0.05))
lpalm = L.find_bodies(["left_palm_link"])[0][0]
lf = L.find_joints([".*_finger.*"], preserve_order=True)
# thumb on the +y wall (thumb_search.py: q=(0.05,-1.48,-0.61,0.26) puts the tip 6.4 cm to +y, 3-4 cm below the
# palm, 7-8 cm toward -x); THUMB_FLEX > 0.05 pushes it further in (-y) so the position servo squeezes.
_TF = float(os.environ.get("THUMB_FLEX", 0.45))
PINCH_POSE = {"finger1_joint1": _TF, "finger1_joint2": -1.48, "finger1_joint3": -0.61, "finger1_joint4": 0.26,
              **{f"finger{f}_joint1": 1.2 for f in range(2, 6)}, **{f"finger{f}_joint2": 0.0 for f in range(2, 6)},
              **{f"finger{f}_joint3": 1.0 for f in range(2, 6)}, **{f"finger{f}_joint4": 0.6 for f in range(2, 6)}}
pinch_q = torch.tensor([PINCH_POSE[n.split("_", 1)[1]] for n in lf[1]], device=dev)
ldef = L.data.default_joint_pos[0, lf[0]]


def left_palm_plan(t):
    # beside the +x end early (out of the knife's way), come over the end once the knife is in the slot, go down,
    # then close (fingers wrap the walls)
    hi, side, over = [0.22, PY, 0.30], [0.17, PY, H + PZ + 0.03], [PX, PY, H + PZ + 0.03]
    if t < 1.5: return hi  # turn first (fingers -y): at yaw 0 the mirrored fingers point -x, into the knife path
    if t < 4.0: return lerp(hi, side, (t - 1.5) / 2.5)
    if t < 6.0: return side
    if t < 7.2: return lerp(side, over, (t - 6.0) / 1.2)
    return lerp(over, [PX, PY, H + PZ], (t - 7.2) / 0.5)


def left_plan(t):  # mean fingertip target (world - env origin)
    a = [LX, LY, H + 0.05]
    if t < 1.5: return lerp([0.2, LY, H + 0.15], a, t / 1.5)
    return lerp(a, [LX, LY, H - LPRESS], (t - 1.5) / 0.5)

final_cut = 0.0
env.reset(); ret = 0.0; mind = 1.0; maxdisp = 0.0; maxtilt = 0.0
terms = {k: 0.0 for k in env.reward_manager.active_terms}
for i in range(int(cfg.episode_length_s / dt)):
    t = i * dt
    a = torch.zeros(1, env.action_manager.total_action_dim, device=dev)
    ql, qr = L.data.joint_pos[0, lw], R.data.joint_pos[0, rw]
    tgt = left_plan(t) if (HOLD and not PINCH) else None
    if tgt is not None:
        cur = L.data.site_pos_w[0, ltips].mean(0) - env.scene.env_origins[0]
        a[0, :3] = ((torch.tensor(tgt, device=dev) - cur) / 0.006).clamp(-1, 1)
    if HOLD and PINCH:
        cur = L.data.body_link_pos_w[0, lpalm] - env.scene.env_origins[0]
        a[0, :3] = ((torch.tensor(left_palm_plan(t), device=dev) - cur) / 0.006).clamp(-1, 1)
        close = min(1.0, max(0.0, (t - 7.7) / 0.7))
        a[0, 6:26] = ((ldef + close * (pinch_q - ldef) - ldef) / 1.5).clamp(-1, 1)
    a[0, 3:6] = (-ql[3:6] / 0.03).clamp(-1, 1)
    a[0, 5] = ((LYAW - ql[5]) / 0.03).clamp(-1, 1)
    tip = cm.knife_tip_carton(env)[0]
    a[0, 26:29] = ((torch.tensor(right_plan(t), device=dev) - tip) / 0.006).clamp(-1, 1)
    a[0, 29:32] = (-qr[3:6] / 0.03).clamp(-1, 1)
    _, r, te, tr, _ = env.step(a)
    ret += r.item(); mind = min(mind, cm.left_knife_dist(env)[0].item())
    maxdisp = max(maxdisp, um.carton_disp_penalty(env)[0].item()); maxtilt = max(maxtilt, math.degrees(um.carton_tilt(env)[0].item()))
    for j, k in enumerate(env.reward_manager.active_terms): terms[k] += env.reward_manager._step_reward[0, j].item() * dt
    if os.environ.get("DBG") and i in (250, 290, 320):
        pts = torch.cat([L.data.body_link_pos_w[0], L.data.site_pos_w[0]], 0) - env.scene.env_origins[0]
        names = list(L.body_names) + list(L.site_names)
        j = int(torch.cdist(R.data.site_pos_w[0, env._knife_sites] - env.scene.env_origins[0], pts).amin(0).argmin())
        print("  DBG t", round(t, 2), "closest left point", names[j], [round(v, 3) for v in pts[j].tolist()],
              "left x-range", round(pts[:, 0].min().item(), 3), round(pts[:, 0].max().item(), 3), "wrist q", [round(v, 2) for v in ql.tolist()])
    if PINCH and i in (420, 600):
        from dex_supermimic.tasks.unbox import mdp as _um
        tips = _um.tips_rel_carton(env, "left")[0].reshape(5, 3) * 100
        print("  left tips carton frame cm (thumb,index,middle,ring,pinky):", [[round(v, 1) for v in p] for p in tips.tolist()],
              " palm", [round(v * 100, 1) for v in (L.data.body_link_pos_w[0, lpalm] - env.scene.env_origins[0]).tolist()])
    if os.environ.get("TAPEDBG") and i % 25 == 0 and t > float(os.environ.get("TDT", 7.5)):
        print(f"  TD t {t:5.2f} tip {[round(v*1000, 1) for v in cm.knife_tip_carton(env)[0].tolist()]} mm  tape " + "".join("x" if c else "." for c in env._tape[0].tolist()))
    if os.environ.get("DUMP_T") and abs(t - float(os.environ["DUMP_T"])) < 1e-6:
        import json
        print("DUMP " + json.dumps({"left_q": L.data.joint_pos[0].tolist(), "left_names": list(L.joint_names),
                                    "right_q": R.data.joint_pos[0].tolist(), "right_names": list(R.joint_names),
                                    "carton_pos": um.carton_pos(env)[0].tolist(), "flaps": um.flap_angles(env)[0].tolist(),
                                    "tip": cm.knife_tip_carton(env)[0].tolist(), "left_finger_target": pinch_q.tolist()}))
    if i % 50 == 0:
        print(f"t {t:4.1f} tip {[round(v, 3) for v in tip.tolist()]} cut {cm.cut_fraction(env)[0].item():.2f} "
              f"disp {um.carton_disp_penalty(env)[0].item()*1000:.1f}mm grip {int(cm.left_grip(env)[0].item())} dLK {cm.left_knife_dist(env)[0].item()*100:.1f}cm")
    if te.any() or tr.any(): print("END at", round(t, 2), "terminated" if te.any() else "timeout"); break
    final_cut = cm.cut_fraction(env)[0].item()
print(f"HOLD={int(HOLD)} FORCE={cfg.events['reset_tape'].params['force_range'][0]}: cut {final_cut:.3f}, return {ret:.2f}, "
      f"max carton disp {maxdisp*1000:.1f} mm, max tilt {maxtilt:.1f} deg, min knife-left {mind*100:.1f} cm")
print("terms", {k: round(v, 2) for k, v in terms.items() if abs(v) > 0.005})
