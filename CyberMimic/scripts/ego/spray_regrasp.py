"""抓取段按触觉重解手（Ego2Real 第 1 步的机器人手版本）。spray_ref.npz -> spray_ref_fix.npz
逐帧最小二乘（手指 21 + 手腕 6，热启动）：
  - 抓取中：触觉接触的手指（抓取段 >50% 时间接触，整段固定）末节到瓶子距离 = -SQ（默认 0.5 mm，轻压）
  - 所有帧：24 个手部碰撞体到瓶子距离 >= 0（接触的末节除外）；抓取前后 0.5 s 要求 >= 3 mm
  - 正则：贴近原参考（手腕平移 1 cm ≈ 手指 0.2 rad 的代价），帧间平滑"""
import os, numpy as np, mujoco as mj
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation as Rot
from dex_supermimic.assets.cyberdex import get_floating_cyberdex_spec
D = os.path.expanduser("~/dexhand/ego_tactile/3204-2/"); z = dict(np.load(D + "spray_ref.npz")); T = z["T"]
RB, HB, hx, hy, hz = z["bottle"]; SQ = float(os.environ.get("SQ", 0.0005))
spec = get_floating_cyberdex_spec("right", hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})
spec.body("wrist_base").pos = z["wrist_base"]
b = spec.worldbody.add_body(name="bottle", mocap=True)
b.add_geom(name="b_body", type=mj.mjtGeom.mjGEOM_CYLINDER, size=[RB, HB / 2, 0], pos=[0, 0, HB / 2])
b.add_geom(name="b_head", type=mj.mjtGeom.mjGEOM_BOX, size=[hx, hy, hz], pos=[0, 0, HB + hz])
md = spec.compile(); dd = mj.MjData(md)
jn = [str(n) for n in z["joint_names"]]; adr = np.array([md.jnt_qposadr[md.joint(n).id] for n in jn]); lim = md.jnt_range[[md.joint(n).id for n in jn]]
HG = [g for g in range(md.ngeom) if (md.geom_contype[g] | md.geom_conaffinity[g]) and md.body(md.geom_bodyid[g]).name.startswith("right")]
BG = [md.geom("b_body").id, md.geom("b_head").id]
tipb = ["right_finger1_link5"] + [f"right_finger{k}_link4" for k in range(2, 6)]
tipg = [next(g for g in HG if md.body(md.geom_bodyid[g]).name == n) for n in tipb]
C, G = z["contact"][:, :5], z["grasp"]
used = np.nonzero((C[G].mean(0) > 0.5))[0]; print("抓取用的手指（触觉 >50%）:", used + 1)
idx = np.nonzero(G)[0]; i_on, i_off = idx[0], idx[-1]; near = np.zeros(len(T), bool); near[max(0, i_on - 15):i_off + 16] = True
fr = np.zeros(6)
def dist(g1, g2): return mj.mj_geomDistance(md, dd, g1, g2, 0.05, fr)
Q0 = z["qpos"]; Q = Q0.copy(); x = Q0[0].copy()
W = np.r_[[100.0] * 3, [5.0] * 3, [1.0] * (len(jn) - 6)] * 0.05      # 手腕平移 1 cm 代价 = 手指 0.2 rad
for i in np.nonzero(near)[0]:
    dd.mocap_pos[0] = z["obj_p"][i]; dd.mocap_quat[0] = Rot.from_matrix(z["obj_R"][i]).as_quat(scalar_first=True)
    grasp = G[i]; clr = 0.0 if grasp else 0.003; xp = x.copy() if i > np.nonzero(near)[0][0] else Q0[i].copy()
    def res(q):
        dd.qpos[adr] = q; mj.mj_kinematics(md, dd)
        out = []
        for g in HG:
            if grasp and g in [tipg[u] for u in used]: continue
            d = min(dist(g, bg) for bg in BG); out.append(max(0.0, clr - d) * 300)
        if grasp:
            for u in used: out.append((min(dist(tipg[u], bg) for bg in BG) + SQ) * 300)
        return np.r_[out, (q - Q0[i]) * W, (q - xp) * 0.1]
    x = least_squares(res, np.clip(xp, lim[:, 0] + 1e-6, lim[:, 1] - 1e-6), bounds=(lim[:, 0], lim[:, 1]), max_nfev=60, diff_step=1e-3).x
    Q[i] = x
# 检查
pen, tipd = [], []
for i in range(len(T)):
    dd.mocap_pos[0] = z["obj_p"][i]; dd.mocap_quat[0] = Rot.from_matrix(z["obj_R"][i]).as_quat(scalar_first=True)
    dd.qpos[adr] = Q[i]; mj.mj_kinematics(md, dd)
    pen.append(min(min(dist(g, bg) for bg in BG) for g in HG)); tipd.append([min(dist(g, bg) for bg in BG) for g in tipg])
pen, tipd = np.array(pen), np.array(tipd)
dw = np.linalg.norm(Q[:, :3] - Q0[:, :3], axis=1)
print("抓取中接触手指末节到瓶面 中位 (mm):", {int(u + 1): round(float(np.median(tipd[G, u]) * 1000), 1) for u in used})
print("最深穿模 抓取中 %.1f mm / 全程 %.1f mm；手腕平移改动 中位 %.1f / 最大 %.1f cm；手指关节改动 中位 %.2f rad" %
      (-pen[G].min() * 1000, -pen.min() * 1000, np.median(dw[near]) * 100, dw.max() * 100, np.median(np.abs(Q[near, 6:] - Q0[near, 6:]))))
z["qpos"] = Q; z["qpos_orig"] = Q0; np.savez(D + "spray_ref_fix.npz", **z)
