"""Close-up of the cyberdex right hand holding the pull knife at RIGHT_PULL_GRIP_POSE (as in the env), plus which
hand links are within 3 mm of the handle (env: knife and hand do NOT collide, the knife is welded to the forearm)."""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from PIL import Image
from dex_supermimic.assets import cyberdex as cd
m = cd.get_right_pullknife_cyberdex_spec().compile(); d = mujoco.MjData(m)
for n, v in cd.RIGHT_PULL_GRIP_POSE.items(): d.qpos[m.jnt_qposadr[m.joint(n).id]] = v
mujoco.mj_forward(m, d); h = m.geom("knife_handle").id
near = {}
for g in range(m.ngeom):
    b = m.body(m.geom_bodyid[g]).name
    if m.geom_contype[g] & 1 and b.startswith("right_") and "knife" not in b:
        dist = mujoco.mj_geomDistance(m, d, h, g, 0.05, None); near[b] = min(near.get(b, 1), dist)
print("links within 3 mm of the handle:", sorted(k for k, v in near.items() if v < 0.003))
print("thumb links distance (mm):", {k: round(v * 1000) for k, v in near.items() if "finger1" in k})
print("index links distance (mm):", {k: round(v * 1000) for k, v in near.items() if "finger2" in k})
r = mujoco.Renderer(m, 480, 640); imgs = []; root = d.xpos[m.body("right_forearm").id]; c = d.geom_xpos[h]
for az, el in [(90, -10), (0, -10), (200, -50)]:
    cam = mujoco.MjvCamera(); cam.lookat[:] = c; cam.distance = 0.28; cam.azimuth = az; cam.elevation = el
    r.update_scene(d, cam); imgs.append(r.render())
Image.fromarray(np.concatenate(imgs, 1)).save("/tmp/grip_closeup.png"); print("saved")
