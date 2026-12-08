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
grip = np.load("demo/left_grip_cyberdex.npz"); gq = grip["q"]; gnames = list(grip["names"]); LT = np.load("demo/left_targets.npz")
cfg = load_env_cfg("Dex-Cut-Cyberdex2", play=True); cfg.scene.num_envs = 1; cfg.episode_length_s = EP + 1
for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
cfg.events["reset_carton"].params.update(xy_range=0.0, yaw_range=0.0); cfg.events["reset_tape"].params["force_range"] = (2.0, 2.0)
cfg.observations["actor"].enable_corruption = False
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array"); env.reset(); dev = env.device; dt = env.step_dt; A = env.action_manager.total_action_dim
L, R, C = env.scene["left"], env.scene["right"], env.scene["carton"]
wn = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]; lw = L.find_joints(wn, preserve_order=True)[0]
lf_ids, lf_names = L.find_joints([".*_finger.*"], preserve_order=True); ldef = L.data.default_joint_pos[0, lf_ids]
top = C.data.root_link_pos_w[0].clone(); top[2] += CARTON_H + 2 * BOARD                     # carton frame origin (yaw 0)
w0 = env.scene.env_origins[0] + torch.tensor(_START["left"], device=dev)                    # left wrist_base at q = 0
hold_t = top + torch.tensor(LT["wrist"], device=dev, dtype=torch.float32) + torch.tensor(gq[:3], device=dev, dtype=torch.float32) - w0
hold_q = torch.cat([hold_t, torch.tensor(gq[3:6], device=dev, dtype=torch.float32)])
fing_q = torch.tensor([gq[gnames.index(n)] for n in lf_names], device=dev, dtype=torch.float32)
def lerp(a, b, u): u = min(1.0, max(0.0, u)); return a + (b - a) * u
def left_target(t):
    up = hold_q.clone(); up[2] += 0.05; start = torch.zeros(6, device=dev)
    if t < 1.0: return start, ldef
    if t < 6.0: return lerp(start, up, (t - 1.0) / 5.0), ldef
    if t < 7.5: return lerp(up, hold_q, (t - 6.0) / 1.5), ldef
    return hold_q, lerp(ldef, fing_q, (t - 7.5) / 1.0)
t_first = TD[ok][0] + SHIFT; tip_first = torch.tensor(TIP[ok][0], device=dev, dtype=torch.float32)
def tip_target(t, tip0):
    above = tip_first.clone(); above[2] = 0.06
    if t < t_first - 2.0: return lerp(tip0, above, t / (t_first - 2.0))
    if t < t_first: return lerp(above, tip_first, (t - (t_first - 2.0)) / 2.0)
    td = TDEMO[0]
    if td > TD[ok][-1]: return torch.tensor(TIP[ok][-1], device=dev, dtype=torch.float32) + torch.tensor([0, 0, 0.05], device=dev)
    return torch.tensor([np.interp(td, TD[ok], TIP[ok, k]) for k in range(3)], device=dev, dtype=torch.float32)
TDEMO = [t_first - SHIFT]  # demo clock: advances only while the tip tracks within 1 cm (servo ~6 cm/s, 2026-12-09)
frames, log = [], []; tip0 = cm.knife_tip_carton(env)[0].clone(); t = 0.0; minkl = 9.0; maxdisp = 0.0; terr = []
while t < EP:
    a = torch.zeros(1, A, device=dev)
    lq, fq = left_target(t)
    a[0, 0:6] = ((lq - L.data.joint_pos[0, lw]) / torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)).clamp(-1, 1)
    a[0, 6:27] = (fq - ldef) / 1.5
    tip = cm.knife_tip_carton(env)[0]; tg = tip_target(t, tip0); a[0, 27:30] = ((tg - tip) / 0.006).clamp(-1, 1)
    _, _, te, _, _ = env.step(a); t += dt
    if t > t_first:
        terr.append(float((tg - tip).norm()))
        if float((tg - tip).norm()) < 0.01: TDEMO[0] += dt
    kl = float(cm.left_knife_dist(env)[0])
    if kl < minkl: minkl, t_minkl, tip_minkl = kl, t, [round(float(v)*100, 1) for v in tip]
    maxdisp = max(maxdisp, float(um.carton_disp_penalty(env)[0]))  # was on the line above (only ran on a new minimum)
    if bool(te[0]): print("TERMINATED at", round(t, 2)); break
    if int(round(t / dt)) % 2 == 0: frames.append(env.render())
    if abs(t * 2 - round(t * 2)) < dt / 2: print(f"t {t:5.2f} tip {[round(float(v)*100,1) for v in tip]} cm  cut {float(cm.cut_fraction(env)[0]):.2f}  disp {float(um.carton_disp_penalty(env)[0])*1000:.1f} mm  knife-left {float(cm.left_knife_dist(env)[0])*100:.1f} cm", flush=True)
print("closest knife-left at t", round(t_minkl, 2), "tip", tip_minkl)
print(f"RES cut {float(cm.cut_fraction(env)[0]):.3f} | carton max disp {maxdisp*1000:.1f} mm | knife-left min {minkl*100:.1f} cm | tip tracking err median {np.median(terr)*1000:.1f} mm, p90 {np.percentile(terr,90)*1000:.1f} mm")
imageio.mimsave(os.environ.get("OUT", "/tmp/d2_replay.mp4"), frames, fps=int(round(1 / dt / 2)))
