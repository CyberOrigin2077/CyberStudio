"""spray_ref.npz 可视化：cyberDex 右手 + 瓶子（圆柱+喷头盒）在几个时刻的渲染，并标出哪部分被碰到。"""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, mujoco as mj, imageio
from scipy.spatial.transform import Rotation as Rot
from dex_supermimic.assets.cyberdex import get_floating_cyberdex_spec
D = os.path.expanduser("~/dexhand/ego_tactile/3204-2/"); z = np.load(D + "spray_ref.npz"); T = z["T"]
RB, HB, hx, hy, hz = z["bottle"]
spec = get_floating_cyberdex_spec("right", hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})
spec.body("wrist_base").pos = z["wrist_base"]
b = spec.worldbody.add_body(name="bottle", mocap=True)
b.add_geom(type=mj.mjtGeom.mjGEOM_CYLINDER, size=[RB, HB / 2, 0], pos=[0, 0, HB / 2], rgba=[.7, .85, 1, .5], contype=0, conaffinity=0)
b.add_geom(type=mj.mjtGeom.mjGEOM_BOX, size=[hx, hy, hz], pos=[0, 0, HB + hz], rgba=[1, 1, 1, .8], contype=0, conaffinity=0)
zt = float(z["obj_p"][0, 2]); spec.worldbody.add_geom(type=mj.mjtGeom.mjGEOM_BOX, size=[.4, .4, .005], pos=[z["obj_p"][0, 0], z["obj_p"][0, 1], zt - .005], rgba=[.6, .45, .3, 1])
spec.worldbody.add_light(pos=[0, 0, 3], dir=[0, 0, -1])
md = spec.compile(); dd = mj.MjData(md)
adr = [md.jnt_qposadr[md.joint(str(n)).id] for n in z["joint_names"]]
r = mj.Renderer(md, 480, 480); cam = mj.MjvCamera(); cam.distance = 0.45; cam.elevation = -25
imgs = []
for t in (114.0, 115.5, 118.0, 120.5, 122.3, 123.5):
    i = int(np.argmin(abs(T - t))); dd.qpos[adr] = z["qpos"][i]; dd.mocap_pos[0] = z["obj_p"][i]
    dd.mocap_quat[0] = Rot.from_matrix(z["obj_R"][i]).as_quat(scalar_first=True); mj.mj_forward(md, dd)
    cam.lookat[:] = z["obj_p"][i] + z["obj_R"][i] @ [0, 0, HB]; cam.azimuth = 200
    r.update_scene(dd, cam); imgs.append(r.render())
imageio.imwrite(D + "spray_view.png", np.concatenate([np.concatenate(imgs[:3], 1), np.concatenate(imgs[3:], 1)], 0))
print("ok", D + "spray_view.png")
