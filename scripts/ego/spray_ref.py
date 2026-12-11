"""ego 触觉流程跑通（3204-2 喷瓶段，右手单手拿起-举着-放回，113-124 s）。
1) 触觉计划：右手指腹接触段 -> 抓取 [t_on, t_off]
2) 物体位姿（触觉门控，ego 计划改进 1）：抓取前静止；抓取中刚性跟随右手（相对位姿在 t_on 定）；松开后静止
   瓶子几何是估计值（未量）：瓶身圆柱 r 3.3 cm 高 17 cm，喷头盒 4x3x6 cm，握在喷头；t_on 时瓶身竖直
3) 重定向：cyberDex 右手（浮动手腕，铰链放宽）逐帧最小二乘拟合 5 个指尖 + 掌面朝向（弱）
4) 检查：指尖到瓶子表面的有符号距离 vs 触觉（该接触时贴着、不该接触时离开、穿模深度）
输出 ~/dexhand/ego_tactile/3204-2/spray_ref.npz + spray_check.png"""
import sys, json, numpy as np, mujoco as mj
sys.path.insert(0, "/home/youxin/dexhand/ego_tactile/3204-2")
from chanmap import remap
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation as Rot
from dex_supermimic.assets.cyberdex import get_floating_cyberdex_spec
D = "/home/youxin/dexhand/ego_tactile/3204-2/"
T0, T1 = 113.0, 124.0
H = np.load(D + "hands_world.npz"); T = H["T"]; m = (T >= T0) & (T <= T1); T = T[m]; P = H["R"][m]
# ---- 1) 触觉：每指是否接触（相对底噪 >10 倍且 >10^4.3），插到手跟踪帧
z = remap(np.load(D + "tac.npz")); a = z["r"]; tt = (a[:, 0] - z["t0"]) / 1e9; v = np.log10(np.abs(a[:, 1:12]) + 1)
base = np.median(v[(tt > 1) & (tt < 6)], 0); on = (v - base > 1.0) & (v > 4.3)
C = np.stack([np.interp(T, tt, on[:, k].astype(float)) > 0.5 for k in range(11)], 1)   # (N,11)
grasp = C[:, :5].any(1)
k = np.nonzero(grasp)[0]; segs = np.split(k, np.nonzero(np.diff(k) > 9)[0] + 1); g = max(segs, key=len)
i_on, i_off = g[0], g[-1]; print(f"抓取（指腹）{T[i_on]:.2f}-{T[i_off]:.2f} s")
def sdf(p, R, o):  # 瓶子有符号距离（圆柱 + 喷头盒），p (n,3)
    q = (p - o) @ R; r = np.linalg.norm(q[:, :2], axis=1)
    dr, dz = r - RB, np.abs(q[:, 2] - HB / 2) - HB / 2
    cyl = np.minimum(np.maximum(dr, dz), 0) + np.linalg.norm(np.c_[np.maximum(dr, 0), np.maximum(dz, 0)], axis=1)
    qb = np.abs(q - [0, 0, HB + HEAD[2]]) - HEAD; box = np.minimum(qb.max(1), 0) + np.linalg.norm(np.maximum(qb, 0), axis=1)
    return np.minimum(cyl, box)
# ---- 2) 物体位姿
def hframe(p):
    f = p[9] - p[0]; f /= np.linalg.norm(f); s = p[17] - p[5]; s -= f * (f @ s); s /= np.linalg.norm(s); return np.stack([f, s, np.cross(f, s)], 1), p[0]
RB, HB = 0.033, 0.17; HEAD = np.array([0.02, 0.015, 0.03])                  # 瓶身半径/高，喷头半尺寸
used = [j for j in range(5) if C[i_on:i_on + 15, j].any()] or [0, 1]
head_c = P[i_on][[4, 8, 12, 16, 20]][used].mean(0)                          # 喷头中心 ≈ 抓取时接触指尖的中心
Ob = np.eye(3); ob = head_c - np.array([0, 0, HB + HEAD[2]])                # 瓶底中心（竖直）
Rh, oh = hframe(P[i_on]); rel_R = Rh.T @ Ob; rel_p = Rh.T @ (ob - oh)
# 触觉约束求瓶子在手里的位姿（6 自由度，抓取全程刚性）：接触的指尖贴瓶面、没接触的离开 >=5 mm、
# 所有手部关键点不穿模；先验：t_on 时瓶身竖直（弱）
OPT = True
if OPT:
    gi = np.arange(i_on, i_off + 1, 3); HF = [hframe(P[i]) for i in gi]
    # 只解平移 + 绕竖直轴的转角：t_on 时瓶子竖立在桌上（视频），6 自由度会把瓶子放斜 41° 插进桌面（2026-12-11 第一版）
    Rh0, _ = hframe(P[i_on])
    def unpack(x): return Rh0.T @ Rot.from_rotvec([0, 0, x[3]]).as_matrix(), rel_p + x[:3]
    def loss(x):
        Rr, pr = unpack(x); out = []
        for (Rh_, oh_), i in zip(HF, gi):
            d = sdf(P[i], Rh_ @ Rr, oh_ + Rh_ @ pr); dt = d[[4, 8, 12, 16, 20]]; c = C[i, :5]
            out += [np.where(c, dt, 0) * 3, np.where(~c, np.maximum(0, 0.005 - dt), 0), np.maximum(0, -d) * 5]
        return np.concatenate(out)
    l0 = np.linalg.norm(loss(np.zeros(4))); r = least_squares(loss, np.zeros(4)); rel_R, rel_p = unpack(r.x)
    print("触觉约束求位姿：平移修正 %.1f cm，转 %.0f°，残差 %.4f -> %.4f" % (np.linalg.norm(r.x[:3]) * 100, np.degrees(abs(r.x[3])), l0, np.linalg.norm(r.fun)))
OR, OP = np.zeros((len(T), 3, 3)), np.zeros((len(T), 3))
for i in range(len(T)):
    j = min(max(i, i_on), i_off); Rh, oh = hframe(P[j]); OR[i] = Rh @ rel_R; OP[i] = oh + Rh @ rel_p
print("桌面高度估计（瓶底 z）抓前 %.3f m，放回后 %.3f m" % (OP[0, 2], OP[-1, 2]))
# ---- 3) 重定向
spec = get_floating_cyberdex_spec("right", hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})
spec.body("wrist_base").pos = P[:, 0].mean(0)
md = spec.compile(); dd = mj.MjData(md)
WN = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]
jn = WN + [md.joint(j).name for j in range(md.njnt) if "finger" in md.joint(j).name]
adr = np.array([md.jnt_qposadr[md.joint(n).id] for n in jn]); lim = md.jnt_range[[md.joint(n).id for n in jn]].copy()
sid = [md.site(f"right_finger{k}_tip").id for k in range(1, 6)]; bid = md.body("right_palm_link").id
dd.qpos[:] = 0; mj.mj_kinematics(md, dd); R0 = dd.xmat[bid].reshape(3, 3).copy(); tip0 = dd.site_xpos[sid].copy()
F0 = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float).T                 # 同 demo_flap.py 右手
x = np.zeros(len(jn)); Q, err = [], []
for i in range(len(T)):
    Fd, _ = hframe(P[i]); Rt = Fd @ F0.T @ R0; tgt = P[i][[4, 8, 12, 16, 20]]; xp = x.copy()
    def res(q):
        dd.qpos[adr] = q; mj.mj_kinematics(md, dd)
        return np.r_[((dd.site_xpos[sid] - tgt) * [[3], [3], [1.5], [1], [1]]).ravel() * 10, (dd.xmat[bid].reshape(3, 3) - Rt).ravel() * 0.3, (q - xp) * 0.05]
    if i == 0:   # 先只解手腕
        x[3:6] = Rot.from_matrix(Rt @ R0.T).as_euler("xyz")
    x = least_squares(res, np.clip(x, lim[:, 0] + 1e-6, lim[:, 1] - 1e-6), bounds=(lim[:, 0], lim[:, 1]), max_nfev=200 if i else 2000).x
    dd.qpos[adr] = x; mj.mj_kinematics(md, dd); Q.append(x.copy()); err.append(np.linalg.norm(dd.site_xpos[sid] - tgt, axis=1))
Q, err = np.array(Q), np.array(err)
# ---- 4) 检查
TIPS = np.zeros((len(T), 5, 3))
for i in range(len(T)):
    dd.qpos[adr] = Q[i]; mj.mj_kinematics(md, dd); TIPS[i] = dd.site_xpos[sid]
dR = np.array([sdf(TIPS[i], OR[i], OP[i]) for i in range(len(T))])           # 机器人指尖
dH = np.array([sdf(P[i][[4, 8, 12, 16, 20]], OR[i], OP[i]) for i in range(len(T))])  # 人手指尖
NM = ["拇指", "食指", "中指", "无名指", "小指"]
print("重定向指尖误差中位数 (mm):", (np.median(err, 0) * 1000).round(1), " 最大", (err.max(0) * 1000).round(0))
g = np.zeros(len(T), bool); g[i_on:i_off + 1] = True
for nm_, d_ in (("人手", dH), ("机器人", dR)):
    print(f"[{nm_}] 抓取中、触觉说接触：距瓶面中位数 (mm)", [f"{NM[j]}{np.median(d_[g & C[:, j], j])*1000:.0f}" if (g & C[:, j]).sum() > 5 else f"{NM[j]}-" for j in range(5)])
    print(f"[{nm_}] 抓取中、触觉说没接触：", [f"{NM[j]}{np.median(d_[g & ~C[:, j], j])*1000:.0f}" if (g & ~C[:, j]).sum() > 5 else f"{NM[j]}-" for j in range(5)])
    print(f"[{nm_}] 穿模 >5 mm 的帧比例 %.1f%%，最深 %.0f mm" % ((d_ < -0.005).any(1).mean() * 100, -d_.min() * 1000))
np.savez(D + "spray_ref.npz", T=T, qpos=Q, joint_names=np.array(jn), wrist_base=P[:, 0].mean(0), obj_R=OR, obj_p=OP, contact=C, grasp=g,
         tip_err=err, d_robot=dR, d_human=dH, bottle=np.r_[RB, HB, HEAD], notes=np.array("world=first_frame_floor; bottle geometry estimated"))
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
fig, ax = plt.subplots(5, 1, figsize=(12, 11), sharex=True)
for j in range(5):
    ax[j].plot(T, dH[:, j] * 100, label="人手 human"); ax[j].plot(T, dR[:, j] * 100, label="robot")
    ax[j].fill_between(T, -5, 15, where=C[:, j], color="orange", alpha=.3, label="tactile contact")
    ax[j].axhline(0, color="k", lw=.5); ax[j].set_ylim(-5, 15); ax[j].set_ylabel(f"f{j+1} cm")
ax[0].legend(fontsize=7); ax[-1].set_xlabel("t (s)"); plt.tight_layout(); plt.savefig(D + "spray_check.png", dpi=80)
