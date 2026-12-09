"""Where does the solved left grip put the palm, vs the demo? (carton frame: x along the length, +x = held end,
y across, z up, top face z = 0)"""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from dex_supermimic.assets import cyberdex as cd
from dex_supermimic.assets.unbox_scene import CARTON_L, CARTON_W, CARTON_H
Lt = np.load("demo/left_targets.npz"); G = np.load("demo/left_grip_cyberdex.npz")
print("carton L W H (cm)", CARTON_L * 100, CARTON_W * 100, CARTON_H * 100)
print("demo wrist (cm)", (Lt["wrist"] * 100).round(1), "| demo tips (cm):", {n: (Lt[n] * 100).round(1) for n in ("thumb", "index", "middle", "ring", "little")})
print("demo R_rows (rows = hand axes in carton frame?)\n", np.array(Lt["R_rows"]).round(2), "\nkeys", list(Lt.keys()))
rows = np.array(Lt["R_rows"]); rows_c = np.stack([rows[0], rows[1], -rows[2]])
hs = cd.get_floating_cyberdex_spec("left", attach_quat=cd._quat(rows_c.T))
spec = mujoco.MjSpec(); spec.compiler.degree = False; spec.meshdir = hs.meshdir; spec.assets = dict(hs.assets)
fr = spec.worldbody.add_frame(pos=Lt["wrist"]); spec.attach(hs, frame=fr, prefix="")
m = spec.compile(); d = mujoco.MjData(m)
names = list(G["names"]); q = G["q"]
for n, v in zip(names, q): d.qpos[m.jnt_qposadr[m.joint(n).id]] = v
mujoco.mj_kinematics(m, d)
for b in ("left_forearm", "left_palm_link"):
    i = m.body(b).id; R = d.xmat[i].reshape(3, 3)
    print(f"{b}: pos (cm) {(d.xpos[i]*100).round(1)} | body x axis {R[:,0].round(2)} y axis {R[:,1].round(2)} z axis {R[:,2].round(2)} (carton frame)")
tips = {k: (d.site_xpos[m.site(f'left_finger{k}_tip').id] * 100).round(1) for k in range(1, 6)}
print("solved tips (cm)", tips)
# palm normal: new left model palm side = -y of the forearm frame (cyberdex.py ANAT note)
i = m.body("left_forearm").id; R = d.xmat[i].reshape(3, 3)
print("palm normal (forearm -y) in carton frame", (-R[:, 1]).round(2), "| thumb side (forearm +z)", R[:, 2].round(2), "| finger direction (forearm +x?)", R[:, 0].round(2))
