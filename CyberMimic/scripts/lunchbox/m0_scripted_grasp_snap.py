"""M0 check: scripted top-down power grasp of the lunchbox in plain MuJoCo."""
import os, sys, json
os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from PIL import Image
from dex_supermimic.assets.lunchbox_scene import (
    get_floating_hand2_spec, get_lunchbox_spec, get_table_spec, LUNCHBOX_HALF_SIZE)

BOX_MU = float(sys.argv[1]) if len(sys.argv) > 1 else 0.8
BOX_MASS = float(sys.argv[2]) if len(sys.argv) > 2 else 0.15
WX, WZ = float(os.environ.get("WX", -0.05)), float(os.environ.get("WZ", 0.07))
RENDER = os.environ.get("RENDER", "1") == "1"

world = mujoco.MjSpec()
world.option.timestep = 0.005
world.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
world.option.impratio = 10
world.option.iterations = 10
world.option.ls_iterations = 20
world.worldbody.add_light(pos=[0.3, -0.4, 1.2], dir=[-0.2, 0.3, -1], diffuse=[0.8] * 3)
world.attach(get_table_spec(), frame=world.worldbody.add_frame(), prefix="table/")
HAND0 = np.array([WX, 0.0, 0.20])
world.attach(get_floating_hand2_spec(), frame=world.worldbody.add_frame(pos=HAND0), prefix="robot/")
box = get_lunchbox_spec(mass=BOX_MASS)
box.geom("lunchbox_geom").friction = [BOX_MU, 0.005, 0.0001]
yaw90 = [np.cos(np.pi / 4), 0, 0, np.sin(np.pi / 4)]
world.attach(box, frame=world.worldbody.add_frame(pos=[0, 0, LUNCHBOX_HALF_SIZE[2] + 0.001], quat=yaw90), prefix="box/")
m = world.compile(); d = mujoco.MjData(m)

act = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_ACTUATOR, i).split("/")[-1].replace("_actuator", ""): i for i in range(m.nu)}
OPEN = {**{f"right_finger{f}_joint{j}": 0.0 for f in range(2, 6) for j in range(1, 5)},
        "right_finger1_joint1": -0.3, "right_finger1_joint2": -1.2, "right_finger1_joint3": 0.0, "right_finger1_joint4": 0.0}
CLOSED = {**{f"right_finger{f}_joint1": 1.1 for f in range(2, 6)}, **{f"right_finger{f}_joint3": 1.3 for f in range(2, 6)},
          **{f"right_finger{f}_joint4": 0.9 for f in range(2, 6)}, **{f"right_finger{f}_joint2": 0.0 for f in range(2, 6)},
          "right_finger1_joint1": 1.0, "right_finger1_joint2": -0.4, "right_finger1_joint3": 0.9, "right_finger1_joint4": 0.8}

def lerp(a, b, s): return a + (b - a) * min(max(s, 0.0), 1.0)
def targets(t):
    # wrist z: approach 0-1s, hold, lift 3-4.5s; fingers close 1.5-2.5s
    z = lerp(0.20, WZ, t / 1.0) if t < 3.0 else lerp(WZ, WZ + 0.10, (t - 3.0) / 1.5)
    s = (t - 1.5) / 1.0
    fing = {k: lerp(OPEN[k], CLOSED[k], s) for k in OPEN}
    return z, fing

bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "box/lunchbox")
box_geom = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "box/lunchbox_geom")
table_geom = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "table/table_top")
for k, v in OPEN.items(): d.qpos[m.jnt_qposadr[m.actuator_trnid[act[k], 0]]] = v
mujoco.mj_forward(m, d)
r = mujoco.Renderer(m, 360, 480) if RENDER else None
cam = mujoco.MjvCamera(); cam.lookat[:] = [0, 0, 0.08]; cam.distance = 0.5; cam.azimuth = 150; cam.elevation = -20
frames, log, hand_box_mu, table_box_mu = [], [], set(), set()
T = 2.6
for step in range(int(T / m.opt.timestep)):
    t = step * m.opt.timestep
    z, fing = targets(t)
    d.ctrl[act["wrist_tz"]] = z - HAND0[2]
    for k, v in fing.items(): d.ctrl[act[k]] = v
    mujoco.mj_step(m, d)
    for c in d.contact[: d.ncon]:
        pair = {c.geom1, c.geom2}
        if box_geom in pair:
            (table_box_mu if table_geom in pair else hand_box_mu).add(round(float(c.friction[0]), 3))
    if step % 20 == 0: log.append((round(t, 2), round(float(d.xpos[bid][2]), 4)))
    if r and any(abs(t - x) < 1e-9 for x in (0.0, 1.2, 2.6, 4.6, 6.4)):
        r.update_scene(d, cam); frames.append(r.render())
import sys as _s
site = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, "robot/grasp_site")
R = d.site_xmat[site].reshape(3, 3); p = d.site_xpos[site]
box_q = d.xquat[bid].copy(); sq = np.zeros(4); mujoco.mju_mat2Quat(sq, R.flatten()); sqi = np.zeros(4); mujoco.mju_negQuat(sqi, sq); rel_q = np.zeros(4); mujoco.mju_mulQuat(rel_q, sqi, box_q)
finger = {k: round(float(d.qpos[m.jnt_qposadr[m.actuator_trnid[act[k], 0]]]), 4) for k in OPEN}
contacts = sorted({mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, (c.geom2 if c.geom1 == box_geom else c.geom1)) for c in d.contact[:d.ncon] if box_geom in (c.geom1, c.geom2)})
print("SNAP", json.dumps(dict(finger=finger, box_pos_in_grasp=(R.T @ (d.xpos[bid] - p)).round(4).tolist(), box_quat_in_grasp=rel_q.round(4).tolist(), box_height=round(float(d.xpos[bid][2]),4), box_vel=np.abs(d.cvel[bid]).max().round(4).item(), contacts=contacts)))
_s.exit(0)
h0 = LUNCHBOX_HALF_SIZE[2]
z_end = float(d.xpos[bid][2]); z_lift = max(z for tt, z in log if 4.5 <= tt <= 6.5)
ok = z_end - h0 > 0.07
print(json.dumps(dict(box_mu=BOX_MU, mass=BOX_MASS, WX=WX, WZ=WZ, box_height_end_cm=round((z_end - h0) * 100, 2),
                      lifted=ok, hand_box_contact_mu=sorted(hand_box_mu), table_box_contact_mu=sorted(table_box_mu),
                      box_xy_end=d.xpos[bid][:2].round(3).tolist())))
if frames:
    Image.fromarray(np.concatenate(frames, axis=1)).save(f"/tmp/m0_grasp_mu{BOX_MU}.png")
