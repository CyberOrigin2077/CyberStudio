"""喷瓶参考的物理回放：手腕 6 + 手指 21 位置伺服跟踪 spray_ref.npz 的 qpos（30 fps 线性插值），瓶子为自由刚体。
看瓶子是否被拿起、跟住参考、放回。环境变量：MASS(kg, 0.25) MU(瓶摩擦 0.8) SQZ(抓取时手指额外弯曲 rad, 0)
FGAIN(手指力上限倍数, 1)；VIDEO=1 输出 mp4。"""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np, mujoco as mj
from scipy.spatial.transform import Rotation as Rot
from dex_supermimic.assets.cyberdex import get_floating_cyberdex_spec
g = lambda k, d: float(os.environ.get(k, d))
D = os.path.expanduser("~/dexhand/ego_tactile/3204-2/"); z = np.load(D + os.environ.get("REF", "spray_ref.npz")); T = (z["T"] - z["T"][0]) * g("SLOW", 1)
RB, HB, hx, hy, hz = z["bottle"]; OP, OR, Q, G = z["obj_p"], z["obj_R"], z["qpos"], z["grasp"]
spec = get_floating_cyberdex_spec("right", hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})
spec.body("wrist_base").pos = z["wrist_base"]; spec.option.timestep = 0.002
import dex_supermimic.assets.cyberdex as cdx
cdx._scale_finger_servos(spec, g("KP", 1), g("FGAIN", 1))   # 同拆箱抓握时的做法（holding_stiffness 默认 x10）
b = spec.worldbody.add_body(name="bottle", pos=OP[0], quat=Rot.from_matrix(OR[0]).as_quat(scalar_first=True))
b.add_freejoint()
mu = g("MU", 0.8); M = g("MASS", 0.25)
b.add_geom(type=mj.mjtGeom.mjGEOM_CYLINDER, size=[RB, HB / 2, 0], pos=[0, 0, HB / 2], mass=M * 0.85, friction=[mu, .005, .0001], rgba=[.7, .85, 1, .6])
b.add_geom(type=mj.mjtGeom.mjGEOM_BOX, size=[hx, hy, hz], pos=[0, 0, HB + hz], mass=M * 0.15, friction=[mu, .005, .0001], rgba=[1, 1, 1, 1])
zt = OP[0, 2]; c = OP[[0, -1], :2].mean(0)
spec.worldbody.add_geom(type=mj.mjtGeom.mjGEOM_BOX, size=[.5, .5, .01], pos=[c[0], c[1], zt - .01], rgba=[.6, .45, .3, 1], friction=[.8, .005, .0001])
spec.worldbody.add_light(pos=[c[0], c[1], 3], dir=[0, 0, -1])
md = spec.compile(); dd = mj.MjData(md)
jn = [str(n) for n in z["joint_names"]]; adr = [md.jnt_qposadr[md.joint(n).id] for n in jn]
act = [next(a for a in range(md.nu) if md.actuator_trnid[a, 0] == md.joint(n).id) for n in jn]
flex = np.array([("finger" in n and n.endswith(("joint3", "joint4", "joint5")) and "finger1" not in n) or n.endswith("finger1_joint5") for n in jn])
sgn = np.sign(np.median(Q[G][:, flex] - Q[0][flex], 0))   # 抓取时各弯曲关节的方向
bj = md.jnt_qposadr[md.joint(md.body("bottle").jntadr[0]).id] if False else md.jnt_qposadr[md.body_jntadr[md.body("bottle").id]]
dd.qpos[adr] = Q[0]; mj.mj_forward(md, dd)
SQZ = g("SQZ", 0); dt = md.opt.timestep; n = int(T[-1] / dt)
KINW = os.environ.get('KINW') == '1'; wv = [md.jnt_dofadr[md.joint(n).id] for n in jn[:6]]; qprev = Q[0]
rec = []; frames = []; tipe = []
sid = [md.site(f'right_finger{k}_tip').id for k in range(1, 6)]; dk = mj.MjData(md)
if os.environ.get("VIDEO") == "1":
    r = mj.Renderer(md, 360, 480); cam = mj.MjvCamera(); cam.distance = .7; cam.elevation = -20; cam.azimuth = 200; cam.lookat[:] = [c[0], c[1], zt + .15]
for s in range(n):
    t = s * dt; i = min(np.searchsorted(T, t), len(T) - 1); i0 = max(i - 1, 0); w = 0 if i == i0 else (t - T[i0]) / (T[i] - T[i0])
    q = (1 - w) * Q[i0] + w * Q[i]
    if SQZ and G[i]: q = q.copy(); q[flex] += SQZ * sgn
    dd.ctrl[act] = q
    if KINW:   # 诊断：手腕直接按参考走（理想手腕），只看手指抓取在物理上能不能成立
        dd.qpos[adr[:6]] = q[:6]; dd.qvel[wv] = (q[:6] - qprev[:6]) / dt
    qprev = q; mj.mj_step(md, dd)
    if os.environ.get('CONTACT_LOG') and abs(t - float(os.environ['CONTACT_LOG'])) < dt / 2:   # CONTACT_LOG
        bb = md.body('bottle').id; f6 = np.zeros(6); tot = np.zeros(3)
        for k in range(dd.ncon):
            cn = dd.contact[k]; b1, b2 = md.geom_bodyid[cn.geom1], md.geom_bodyid[cn.geom2]
            if bb in (b1, b2):
                mj.mj_contactForce(md, dd, k, f6); fw = cn.frame.reshape(3, 3).T @ f6[:3] * (1 if b2 == bb else -1); tot += fw
                print(f'  t={t:.2f} {md.body(b1 if b2 == bb else b2).name:22s} 法向力 {f6[0]:6.2f} N  世界力 {np.round(fw, 2)}  geom {md.geom(cn.geom2 if b2 == bb else cn.geom1).name}')
        print('  合力', tot.round(2), ' 需要托起 %.2f N' % (M * 9.81))
    if s % 10 == 0:
        p = dd.qpos[bj:bj + 3].copy(); Rb = Rot.from_quat(dd.qpos[bj + 3:bj + 7], scalar_first=True).as_matrix()
        pr = (1 - w) * OP[i0] + w * OP[i]; ang = np.degrees(np.arccos(np.clip((np.trace(Rb.T @ OR[i]) - 1) / 2, -1, 1)))
        dk.qpos[:] = dd.qpos; dk.qpos[adr] = q; mj.mj_kinematics(md, dk); tipe.append(np.linalg.norm(dd.site_xpos[sid] - dk.site_xpos[sid], axis=1))
        rec.append([t, *p, *(p - pr), ang, G[i]])
        if os.environ.get("VIDEO") == "1" and s % 33 == 0: r.update_scene(dd, cam); frames.append(r.render())
rec = np.array(rec); e = np.linalg.norm(rec[:, 4:7], axis=1); gm = rec[:, 8] > 0
lift = rec[:, 3].max() - OP[0, 2]; lift_ref = OP[:, 2].max() - OP[0, 2]
print(f"KINW {int(KINW)} KP {g('KP',1)} MASS {M} MU {mu} SQZ {SQZ} FGAIN {g('FGAIN',1)}: 瓶子最高抬起 {lift*100:.1f} cm（参考 {lift_ref*100:.1f}），"
      f"抓取中位置误差 中位 {np.median(e[gm])*100:.1f} / 最大 {e[gm].max()*100:.1f} cm，转角中位 {np.median(rec[gm,7]):.0f}°；"
      f"结束时离参考 {e[-1]*100:.1f} cm、倾斜 {rec[-1,7]:.0f}°")
tipe = np.array(tipe); print("手指尖跟踪误差 中位 (mm)", (np.median(tipe, 0) * 1000).round(0), " 抓取中", (np.median(tipe[gm], 0) * 1000).round(0), " 最大", (tipe.max(0) * 1000).round(0))
np.save(D + os.environ.get("REF", "spray_ref.npz")[:-4] + f"_phys_sqz{SQZ}_f{g('FGAIN',1)}.npy", rec)
if frames:
    import imageio; imageio.mimsave(D + os.environ.get("REF", "spray_ref.npz")[:-4] + f"_phys_sqz{SQZ}_f{g('FGAIN',1)}.mp4", frames, fps=15)
