import os, sys
os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from PIL import Image
from dex_supermimic.assets.lunchbox_scene import (
    get_floating_hand2_spec, get_lunchbox_spec, get_table_spec, WRIST_JOINTS, LUNCHBOX_HALF_SIZE)

world = mujoco.MjSpec()
world.option.timestep = 0.005
world.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
world.option.impratio = 10
world.worldbody.add_light(pos=[0.3, -0.4, 1.2], dir=[-0.2, 0.3, -1], diffuse=[0.8, 0.8, 0.8])
world.worldbody.add_light(pos=[-0.4, 0.4, 1.0], dir=[0.3, -0.3, -1], diffuse=[0.4, 0.4, 0.4])
world.attach(get_table_spec(), frame=world.worldbody.add_frame(pos=[0, 0, 0]), prefix="table/")
world.attach(get_floating_hand2_spec(), frame=world.worldbody.add_frame(pos=[-0.07, 0, 0.16]), prefix="robot/")
world.attach(get_lunchbox_spec(), frame=world.worldbody.add_frame(pos=[0, 0, LUNCHBOX_HALF_SIZE[2] + 0.001]), prefix="box/")
m = world.compile(); d = mujoco.MjData(m)
print("nq", m.nq, "nv", m.nv, "nu", m.nu, "ngeom", m.ngeom)
jn = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, i) for i in range(m.njnt)]
print("joints:", jn[:8], "...", len(jn))
an = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_ACTUATOR, i) for i in range(m.nu)]
print("actuators:", an[:2], an[-6:])
# hold everything at current position and let box settle
mujoco.mj_forward(m, d)
for _ in range(400):
    d.ctrl[:] = 0.0
    for i, a in enumerate(an):
        j = m.actuator_trnid[i, 0]
        d.ctrl[i] = d.qpos[m.jnt_qposadr[j]] if "wrist" in a else d.ctrl[i]
    mujoco.mj_step(m, d)
bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "box/lunchbox")
pid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "robot/right_palm_link")
print("box pos after 2s", d.xpos[bid].round(4), "palm pos", d.xpos[pid].round(4), "wrist drift", np.abs(d.qpos[:6]).max().round(5))
pn = d.xmat[pid].reshape(3, 3)[:, 1]
print("palm normal (world)", pn.round(3), "-> should be ~(0,0,-1)")
print("hand+wrist mass", round(float(m.body_subtreemass[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, 'robot/wrist_base')]), 3))
r = mujoco.Renderer(m, 480, 640)
cam = mujoco.MjvCamera()
out = []
for az, el in ((90, -10), (135, -35)):
    cam.lookat[:] = [0.0, 0.0, 0.06]; cam.distance = 0.55; cam.azimuth = az; cam.elevation = el
    r.update_scene(d, cam); out.append(r.render())
Image.fromarray(np.concatenate(out, axis=1)).save("/tmp/m0_scene.png")
print("saved /tmp/m0_scene.png")
