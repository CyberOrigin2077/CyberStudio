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
for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
cfg.events["reset_carton"].params.update(xy_range=0.0, yaw_range=0.0)
cfg.events["reset_tape"].params["force_range"] = (float(os.environ.get("FORCE", 5.0)),) * 2
cfg.observations["actor"].enable_corruption = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; dt = env.step_dt
L, R = env.scene["left"], env.scene["right"]
lw = L.find_joints(["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"], preserve_order=True)[0]
rw = R.find_joints(["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"], preserve_order=True)[0]
ltips = L.find_sites([f"left_finger{k}_tip" for k in (2, 3, 4, 5)], preserve_order=True)[0]

def lerp(a, b, u): u = min(1.0, max(0.0, u)); return [x + (y - x) * u for x, y in zip(a, b)]

def right_plan(t):  # knife tip target, carton frame (origin top of seam)
    # tip z relative to the tape surface; -1.5 mm = inside the 3 mm cut window
    # go over the top (not through the slot) to the +x end, dwell, descend, dwell, then cut along -x
    a, b = [0.096, 0.0, 0.04], [0.096, 0.0, -0.0015]
    if t < 2.0: return lerp([-0.12, 0.0, 0.075], [0.096, 0.0, 0.075], t / 2.0)
    if t < 2.6: return lerp([0.096, 0.0, 0.075], a, (t - 2.0) / 0.6)
    if t < 3.4: return lerp(a, b, (t - 2.6) / 0.6)
    if t < 3.7: return b
    if t < 8.7: return lerp(b, [-0.099, 0.0, -0.0015], (t - 3.7) / 5.0)
    return lerp([-0.099, 0.0, -0.0015], [-0.13, 0.0, 0.06], (t - 8.7) / 1.0)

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
    tgt = left_plan(t) if HOLD else None
    if tgt is not None:
        cur = L.data.site_pos_w[0, ltips].mean(0) - env.scene.env_origins[0]
        a[0, :3] = ((torch.tensor(tgt, device=dev) - cur) / 0.006).clamp(-1, 1)
    a[0, 3:6] = (-ql[3:6] / 0.03).clamp(-1, 1)
    tip = cm.knife_tip_carton(env)[0]
    a[0, 26:29] = ((torch.tensor(right_plan(t), device=dev) - tip) / 0.006).clamp(-1, 1)
    a[0, 29:32] = (-qr[3:6] / 0.03).clamp(-1, 1)
    _, r, te, tr, _ = env.step(a)
    ret += r.item(); mind = min(mind, cm.left_knife_dist(env)[0].item())
    maxdisp = max(maxdisp, um.carton_disp_penalty(env)[0].item()); maxtilt = max(maxtilt, math.degrees(um.carton_tilt(env)[0].item()))
    for j, k in enumerate(env.reward_manager.active_terms): terms[k] += env.reward_manager._step_reward[0, j].item() * dt
    if i % 50 == 0:
        print(f"t {t:4.1f} tip {[round(v, 3) for v in tip.tolist()]} cut {cm.cut_fraction(env)[0].item():.2f} "
              f"disp {um.carton_disp_penalty(env)[0].item()*1000:.1f}mm grip {int(cm.left_grip(env)[0].item())} dLK {cm.left_knife_dist(env)[0].item()*100:.1f}cm")
    if te.any() or tr.any(): print("END at", round(t, 2), "terminated" if te.any() else "timeout"); break
    final_cut = cm.cut_fraction(env)[0].item()
print(f"HOLD={int(HOLD)} FORCE={cfg.events['reset_tape'].params['force_range'][0]}: cut {final_cut:.3f}, return {ret:.2f}, "
      f"max carton disp {maxdisp*1000:.1f} mm, max tilt {maxtilt:.1f} deg, min knife-left {mind*100:.1f} cm")
print("terms", {k: round(v, 2) for k, v in terms.items() if abs(v) > 0.005})
