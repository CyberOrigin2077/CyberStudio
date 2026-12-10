"""Scripted bimanual flap opening in Dex-Unbox-Wuji2 (no DR, carton at origin): checks that the flaps can be
opened physically and that the reward ranks a real (hand-driven) opening like the U2 audit.

Fingers 2-5 curl down into a rake whose tips form a row; each wrist is servoed (feedback on the measured mean
fingertip of fingers 2-5) along a waypoint path:
  majors: right opens flap_major_ny, left opens flap_major_py: enter the seam, go under the raised edge, sweep an
          arc around the hinge past vertical;
  minors: right opens flap_minor_nx, left opens flap_minor_px: enter the box between the minor edges, arc likewise.
"""
import math, os, sys, json, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.unbox import mdp
from dex_supermimic.assets.unbox_scene import CARTON_H as H, CARTON_L, CARTON_W

MODE = sys.argv[1] if len(sys.argv) > 1 else "full"  # full | majors | idle
import os
CURL3 = float(os.environ.get("CURL3", 1.2)); CURL4 = float(os.environ.get("CURL4", 0.6)); YAWS = float(os.environ.get("YAWS", -1))
ONLY = os.environ.get("ONLY") or None
SEAM_Y = float(os.environ.get("SEAM_Y", 0.0))
cfg = load_env_cfg("Dex-Unbox-Wuji2"); cfg.scene.num_envs = 1
cfg.episode_length_s = float(os.environ.get("EP", 20.0))
for k in [k for k in cfg.events if k.startswith("carton_")]: cfg.events.pop(k)
cfg.events["reset_carton"].params = {"xy_range": 0.0, "yaw_range": 0.0, "major_rest_jitter": 0.0}
cfg.observations["actor"].enable_corruption = False
env = ManagerBasedRlEnv(cfg, device="cuda:0")
dev = env.device; dt = env.step_dt; N = int(cfg.episode_length_s / dt)
SIDES = ("right", "left")
hand = {s: env.scene[s] for s in SIDES}
wj = {s: hand[s].find_joints(["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"], preserve_order=True)[0] for s in SIDES}
fj = {s: hand[s].find_joints([".*_finger.*"], preserve_order=True) for s in SIDES}
tip_sites = {s: hand[s].find_sites([f"{s}_finger{k}_tip" for k in (2, 3)], preserve_order=True)[0] for s in SIDES}
palm = {s: hand[s].find_bodies([f"{s}_palm_link"])[0][0] for s in SIDES}
RAKE = {"finger1_joint1": 0.3, "finger1_joint2": -1.2, "finger1_joint3": 1.2, "finger1_joint4": 1.0,
        **{f"finger{f}_joint1": 1.45 for f in range(2, 4)}, **{f"finger{f}_joint1": 1.55 for f in range(4, 6)}, **{f"finger{f}_joint2": 0.0 for f in range(2, 6)},
        **{f"finger{f}_joint3": CURL3 for f in range(2, 4)}, **{f"finger{f}_joint4": CURL4 for f in range(2, 4)},
        **{f"finger{f}_joint3": 2.0 for f in range(4, 6)}, **{f"finger{f}_joint4": 1.5 for f in range(4, 6)}}
default = {s: hand[s].data.default_joint_pos[0, fj[s][0]] for s in SIDES}
rake = {s: torch.tensor([RAKE[n.split("_", 1)[1]] for n in fj[s][1]], device=dev) for s in SIDES}

def tip(s):
    return (hand[s].data.site_pos_w[0, tip_sites[s]].mean(0) - env.scene.env_origins[0])

def lerp(a, b, u): u = min(1.0, max(0.0, u)); return [x + (y - x) * u for x, y in zip(a, b)]

def arc_y(hinge_y, sgn, r, phi):  # major flap hinge at y=hinge_y, closed flap points toward -sgn... returns (y, z)
    return hinge_y + sgn * r * math.cos(phi), H + r * math.sin(phi)

def _major(s, t, seam_y, z_in, yaw=None, x0=None, phi0=5.0):
    sg = -1.0 if s == "right" else 1.0
    x0 = sg * 0.05 if x0 is None else x0; yaw = -YAWS * math.pi / 2 if yaw is None else yaw  # same yaw both: left is an x-mirror (fingers -y), right fingers +y
    hy = sg * CARTON_W / 2; r = 0.040
    arc = lambda phi: [x0, *arc_y(hy, -sg, r, phi)]
    top = [x0, seam_y, H + 0.10]
    if t < 1.0: return lerp(top, [x0, seam_y, H + 0.06], t), yaw
    # descend 1.2 s + 0.4 s dwell: the wrist servo lags the tip target by 1-2 cm (probe 2026-12-08)
    if t < 2.2: return lerp([x0, seam_y, H + 0.06], [x0, seam_y, z_in], (t - 1.0) / 1.2), yaw
    if t < 2.6: return [x0, seam_y, z_in], yaw
    if t < 3.2: return lerp([x0, seam_y, z_in], arc(math.radians(phi0)), (t - 2.6) / 0.6), yaw
    if t < 5.7: return arc(math.radians(phi0 + (155 - phi0) * (t - 3.2) / 2.5)), yaw
    return lerp(arc(math.radians(155)), [x0, sg * 0.10, H + 0.14], (t - 5.7) / 0.7), yaw


def _minor(s, t):
    sg = -1.0 if s == "right" else 1.0
    yaw = -YAWS * math.pi / 2
    hx = sg * CARTON_L / 2; rm = 0.045
    marc = lambda phi: [hx - sg * rm * math.cos(phi), 0.0, H + rm * math.sin(phi)]
    ins = [sg * 0.02, 0.0, H + 0.06]
    if t < 0.8: return lerp([sg * 0.12, 0.0, H + 0.15], ins, t / 0.8), yaw
    if t < 1.5: return lerp(ins, [sg * 0.02, 0.0, H - 0.01], (t - 0.8) / 0.7), yaw
    if t < 2.1: return lerp([sg * 0.02, 0.0, H - 0.01], marc(math.radians(-10)), (t - 1.5) / 0.6), yaw
    if t < 4.6: return marc(math.radians(-10 + 165 * (t - 2.1) / 2.5)), yaw
    return lerp(marc(math.radians(155)), [sg * 0.12, 0.0, H + 0.15], (t - 4.6) / 1.0), yaw


# Sequential majors (a simultaneous descent presses the other major shut, see EXPERIMENTS): right first through
# the 30 deg seam; left second, entering on the right's (now open) side under its closed flap; then both minors.
T_R, T_L, T_M = 1.0, 7.6, 14.2


def plan(s, t):
    sg = -1.0 if s == "right" else 1.0
    yaw = -YAWS * math.pi / 2
    if s == "right":
        if t < T_R: return lerp([sg * 0.05, 0.0, H + 0.14], [sg * 0.05, 0.0, H + 0.10], t / T_R), yaw
        if t < T_R + 6.4: return _major(s, t - T_R, 0.0, H - 0.005)
        # park well away so the left hand can work near the centre (at x=-5 cm the hands collided, 2026-12-08)
        if t < T_M: return lerp([sg * 0.05, sg * 0.10, H + 0.14], [-0.17, -0.06, H + 0.15], (t - T_R - 6.4) / 1.0), yaw
    else:
        # left pushes its closed flap from the open (-y) side: fingers +y, i.e. yaw -pi/2 for the mirrored hand
        if t < T_L: return [sg * 0.05, -0.06, H + 0.14], YAWS * math.pi / 2
        if t < T_M - 1.0: return _major(s, t - T_L, -0.032, H - 0.012, yaw=YAWS * math.pi / 2, x0=0.015, phi0=-12.0)  # closed flap: start the arc below the rim, else the tips ride up onto it; inside the minor edges (|x| < 4.5 cm): at x=5 cm the closed minor flap blocked the descent
    if MODE == "majors" or t < T_M: return None, yaw
    return _minor(s, t - T_M)


HOLD = {}


def action(t):
    a = torch.zeros(1, env.action_manager.total_action_dim, device=dev); o = 0
    for s in SIDES:
        q = hand[s].data.joint_pos[0, wj[s]]
        des, yaw = plan(s, t)
        if MODE == "idle" or ONLY not in (None, s): des, yaw = None, 0.0
        d = torch.zeros(6, device=dev)
        if des is None and MODE != "idle": des = HOLD.setdefault(s, tip(s).tolist())
        elif des is not None: HOLD.pop(s, None)
        if des is not None:
            d[:3] = (torch.tensor(des, device=dev) - tip(s)) / 0.006
        d[5] = (yaw - q[5]) / 0.03; d[3] = (0 - q[3]) / 0.03; d[4] = (0 - q[4]) / 0.03
        a[0, o:o + 6] = d.clamp(-1, 1); o += 6
        fin = rake[s] if (MODE != "idle" and ONLY in (None, s) and t > 0.3) else default[s]
        a[0, o:o + 20] = ((fin - default[s]) / 1.5).clamp(-1, 1); o += 20
    return a

env.reset(); ret = 0.0; terms = {k: 0.0 for k in env.reward_manager.active_terms}; log = []
for i in range(N):
    t = i * dt
    _, r, te, tr, _ = env.step(action(t))
    ret += r.item()
    for j, k in enumerate(env.reward_manager.active_terms): terms[k] += env.reward_manager._step_reward[0, j].item() * dt
    if i % 25 == 0 or te.any():
        fa = [round(math.degrees(x), 0) for x in mdp.flap_angles(env)[0].tolist()]
        log.append(dict(t=round(t, 2), flaps=fa, disp_mm=round(mdp.carton_disp_penalty(env)[0].item() * 1000, 1),
                        tilt_deg=round(math.degrees(mdp.carton_tilt(env)[0].item()), 1),
                        tipR=[round(v, 3) for v in tip("right").tolist()], tipL=[round(v, 3) for v in tip("left").tolist()],
                        tipsR=[[round(v, 3) for v in p] for p in (hand["right"].data.site_pos_w[0, tip_sites["right"]] - env.scene.env_origins[0]).tolist()],
                        palmR=[round(v, 3) for v in (hand["right"].data.body_link_pos_w[0, palm["right"]] - env.scene.env_origins[0]).tolist()]))
    if abs(t - float(os.environ.get("PROBE", -1))) < 1e-6:
        print("PROBE palmL", [round(v, 3) for v in (hand["left"].data.body_link_pos_w[0, palm["left"]] - env.scene.env_origins[0]).tolist()], "tipL", [round(v, 3) for v in tip("left").tolist()], "palmR", [round(v, 3) for v in (hand["right"].data.body_link_pos_w[0, palm["right"]] - env.scene.env_origins[0]).tolist()], "tipR", [round(v, 3) for v in tip("right").tolist()])
        print("PROBE left wrist q", [round(v, 3) for v in hand["left"].data.joint_pos[0, wj["left"]].tolist()])
        m = env.sim.mj_model; dd = env.sim.data
        nc = int(torch.as_tensor(dd.nacon).reshape(-1)[0].item())
        g1 = torch.as_tensor(dd.contact.geom)[:nc].cpu().numpy()
        import mujoco
        names = set()
        for a1, a2 in g1:
            n1 = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, int(a1)) or str(m.geom_bodyid[a1]); n2 = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, int(a2)) or str(m.geom_bodyid[a2])
            if "left" in n1 + n2: names.add((n1, n2))
        print("PROBE left contacts", sorted(names))
    if te.any(): break
for l in log: print(l)
print(f"MODE {MODE}: return {ret:.2f}; final flaps deg {[round(math.degrees(x)) for x in mdp.flap_angles(env)[0].tolist()]}; "
      f"all_open {bool(mdp.all_open(env)[0])}; terminated {bool(te.any())}")
print("terms", {k: round(v, 2) for k, v in terms.items() if abs(v) > 0.005})
