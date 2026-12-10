"""D0: where does the cyberdex right fist close (grip pose)? -> FIST_CENTER for the knife handle; render."""
import os
os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from PIL import Image
from dex_supermimic.assets import cyberdex as cd
spec = cd.get_right_knife_cyberdex_spec(); m = spec.compile(); d = mujoco.MjData(m)
for j, v in cd.RIGHT_GRIP_POSE.items():
    jid = m.joint(j).id; lo, hi = m.jnt_range[jid]; d.qpos[m.jnt_qposadr[jid]] = np.clip(v, lo, hi)
mujoco.mj_forward(m, d)
root = m.body("right_forearm").id; R = d.xmat[root].reshape(3, 3); p0 = d.xpos[root]
hf = lambda w: R.T @ (w - p0)
pts = [hf(d.xpos[m.body(f"right_finger{f}_link{k}").id]) for f in range(2, 6) for k in (3, 4)]
tips = [hf(d.site_xpos[m.site(f"right_finger{f}_tip").id]) for f in range(1, 6)]
print("finger middle/distal link origins (hand frame) mean", np.round(np.mean(pts, 0), 4), "min", np.round(np.min(pts, 0), 4), "max", np.round(np.max(pts, 0), 4))
print("tips (hand frame):", [np.round(t, 3).tolist() for t in tips])
palm = hf(d.xpos[m.body("right_palm_link").id]); print("palm link origin", np.round(palm, 3))
r = mujoco.Renderer(m, 480, 640); imgs = []
for az, el in [(0, -10), (90, -10), (180, -60)]:
    cam = mujoco.MjvCamera(); cam.lookat[:] = d.xpos[root] + R @ np.array([0.1, 0, -0.03]); cam.distance = 0.35; cam.azimuth = az; cam.elevation = el
    r.update_scene(d, cam); imgs.append(r.render())
Image.fromarray(np.concatenate(imgs, 1)).save("/tmp/cyberdex_knife.png"); print("saved")
