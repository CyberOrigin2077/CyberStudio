"""D2: close the cyberdex right hand on the pull-knife (index straight on the back, thumb untouched), check the knife
in the world at wrist hinges 0 (should be 35 deg down along +x), render 3 views."""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from PIL import Image
from dex_supermimic.assets import cyberdex as cd
s = cd.get_right_pullknife_cyberdex_spec()
for n in ("knife_handle", "knife_blade"):
    g = s.geom(n); g.contype, g.conaffinity = 1 | cd.KNIFE_BIT, 1 | cd.KNIFE_BIT
m = s.compile(); d = mujoco.MjData(m); m.opt.gravity[:] = 0
for a in range(m.nu):
    j = m.actuator_trnid[a, 0]; n = m.joint(j).name
    if "finger" not in n: continue
    lo, hi = m.jnt_range[j]; k = int(n[-1]); f = int(n.split("finger")[1][0])
    d.ctrl[a] = 0.0 if (f == 1 or f == 2 or k == 2) else (lo if abs(lo) > abs(hi) else hi)
for _ in range(1500): mujoco.mj_step(m, d)
pose = {m.joint(j).name: round(float(d.qpos[m.jnt_qposadr[j]]), 3) for j in range(m.njnt) if "finger" in m.joint(j).name}
print("POSE", pose)
tip = d.site_xpos[m.site("knife_tip").id]; mid = d.site_xpos[m.site("knife_mid").id]; root = d.xpos[m.body("right_forearm").id]
hg = m.geom("knife_handle").id; ax = d.geom_xmat[hg].reshape(3, 3)[:, 0]
print("knife axis world", ax.round(3), "tilt below horizontal %.1f deg" % np.degrees(np.arcsin(-ax[2])), "| tip - forearm root (cm)", ((tip - root) * 100).round(1))
r = mujoco.Renderer(m, 480, 640); imgs = []
for az, el in [(90, -5), (0, -5), (180, -70)]:
    cam = mujoco.MjvCamera(); cam.lookat[:] = (root + tip) / 2; cam.distance = 0.4; cam.azimuth = az; cam.elevation = el
    r.update_scene(d, cam); imgs.append(r.render())
Image.fromarray(np.concatenate(imgs, 1)).save("/tmp/pullknife.png"); print("saved")
