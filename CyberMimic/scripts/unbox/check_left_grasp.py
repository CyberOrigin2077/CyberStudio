"""U0 check: M0 scripted grasp with SIDE=right|left. Left = exact x-mirror of the right setup (hand x, box x, yaws negated)."""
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
SIDE = os.environ.get("SIDE", "right"); SG = 1.0 if SIDE == "right" else -1.0
YAW = float(os.environ.get("YAW", 0.0)) * SG  # rotate box AND wrist yaw together by YAW (rad) about the wrist axis

world = mujoco.MjSpec()
world.option.timestep = 0.005
world.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
world.option.impratio = 10
world.option.iterations = 10
world.option.ls_iterations = 20
world.worldbody.add_light(pos=[0.3, -0.4, 1.2], dir=[-0.2, 0.3, -1], diffuse=[0.8] * 3)
world.attach(get_table_spec(), frame=world.worldbody.add_frame(), prefix="table/")
HAND0 = np.array([SG * WX, 0.0, 0.20])
world.attach(get_floating_hand2_spec(SIDE), frame=world.worldbody.add_frame(pos=HAND0), prefix="robot/")
box = get_lunchbox_spec(mass=BOX_MASS)
box.geom("lunchbox_geom").friction = [BOX_MU, 0.005, 0.0001]
byaw = SG * np.pi / 2 + YAW
yawq = [np.cos(byaw / 2), 0, 0, np.sin(byaw / 2)]
rel = -HAND0[:2]; c_, s_ = np.cos(YAW), np.sin(YAW)
bxy = HAND0[:2] + np.array([c_ * rel[0] - s_ * rel[1], s_ * rel[0] + c_ * rel[1]])
world.attach(box, frame=world.worldbody.add_frame(pos=[bxy[0], bxy[1], LUNCHBOX_HALF_SIZE[2] + 0.001], quat=yawq), prefix="box/")
m = world.compile(); d = mujoco.MjData(m)

act = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_ACTUATOR, i).split("/")[-1].replace("_actuator", ""): i for i in range(m.nu)}
OPEN = {**{f"{SIDE}_finger{f}_joint{j}": 0.0 for f in range(2, 6) for j in range(1, 5)},
        f"{SIDE}_finger1_joint1": -0.3, f"{SIDE}_finger1_joint2": -1.2, f"{SIDE}_finger1_joint3": 0.0, f"{SIDE}_finger1_joint4": 0.0}
CLOSED = {**{f"{SIDE}_finger{f}_joint1": 1.1 for f in range(2, 6)}, **{f"{SIDE}_finger{f}_joint3": 1.3 for f in range(2, 6)},
          **{f"{SIDE}_finger{f}_joint4": 0.9 for f in range(2, 6)}, **{f"{SIDE}_finger{f}_joint2": 0.0 for f in range(2, 6)},
          f"{SIDE}_finger1_joint1": 1.0, f"{SIDE}_finger1_joint2": -0.4, f"{SIDE}_finger1_joint3": 0.9, f"{SIDE}_finger1_joint4": 0.8}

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
d.qpos[m.jnt_qposadr[m.actuator_trnid[act["wrist_rz"], 0]]] = YAW
mujoco.mj_forward(m, d)
r = mujoco.Renderer(m, 360, 480) if RENDER else None
cam = mujoco.MjvCamera(); cam.lookat[:] = [0, 0, 0.08]; cam.distance = 0.5; cam.azimuth = 150; cam.elevation = -20
frames, log, hand_box_mu, table_box_mu = [], [], set(), set()
T = 6.5
for step in range(int(T / m.opt.timestep)):
    t = step * m.opt.timestep
    z, fing = targets(t)
    d.ctrl[act["wrist_tz"]] = z - HAND0[2]
    d.ctrl[act["wrist_rz"]] = YAW
    for k, v in fing.items(): d.ctrl[act[k]] = v
    mujoco.mj_step(m, d)
    for c in d.contact[: d.ncon]:
        pair = {c.geom1, c.geom2}
        if box_geom in pair:
            (table_box_mu if table_geom in pair else hand_box_mu).add(round(float(c.friction[0]), 3))
    if step % 20 == 0: log.append((round(t, 2), round(float(d.xpos[bid][2]), 4)))
    if r and any(abs(t - x) < 1e-9 for x in (0.0, 1.2, 2.6, 4.6, 6.4)):
        r.update_scene(d, cam); frames.append(r.render())
h0 = LUNCHBOX_HALF_SIZE[2]
z_end = float(d.xpos[bid][2]); z_lift = max(z for tt, z in log if 4.5 <= tt <= 6.5)
ok = z_end - h0 > 0.07
print(json.dumps(dict(side=SIDE, box_mu=BOX_MU, mass=BOX_MASS, WX=WX, WZ=WZ, box_height_end_cm=round((z_end - h0) * 100, 2),
                      yaw=YAW, lifted=ok, hand_box_contact_mu=sorted(hand_box_mu), table_box_contact_mu=sorted(table_box_mu),
                      box_xy_end=d.xpos[bid][:2].round(3).tolist(), box_xy_start=bxy.round(3).tolist())))
if frames:
    Image.fromarray(np.concatenate(frames, axis=1)).save(f"/tmp/u0_grasp_{SIDE}_mu{BOX_MU}.png")
