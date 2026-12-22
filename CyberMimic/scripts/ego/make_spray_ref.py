"""spray_ref_fix.npz（30 fps，世界=首帧地面）-> tasks/track/data/ref_spray.npz（50 Hz，env 坐标：瓶子初始位置在原点、桌面 z=0）。
运动学参考：qs = q（物理回放拿不起来，残差 RL 去补）；接触 = 触觉（抓取段内 >50% 时间接触的手指，整段固定，同 spray_regrasp.py）。"""
import json, os, numpy as np, mujoco as mj
from scipy.spatial.transform import Rotation as Rot, Slerp
from dex_supermimic.assets.cyberdex import get_floating_cyberdex_spec
from dex_supermimic.tasks.ego import track_mdp as tm
D = os.path.expanduser("~/dexhand/ego_tactile/3204-2/"); z = np.load(D + "spray_ref_fix.npz")
import os; SLOW = float(os.environ.get("SLOW", 2))   # 参考放慢（零残差原速：空中手跟不上，k 34 就手偏离，2026-12-11）
T = (z["T"] - z["T"][0]) * SLOW; DT = 0.02; t = np.arange(0, T[-1], DT); K = len(t)
SHIFT = z["obj_p"][0].copy()                                   # 瓶底初始中心 -> 原点，桌面 z = 0
# 关节轨迹平滑：逐帧 IK 的关节角有跳变（k 40-80 手指一步 0.25 rad、手腕 rx 0.12 rad = 12 / 6 rad/s），伺服跟不上 -> 零残差 k 68 手偏离
from scipy.ndimage import gaussian_filter1d
SIG = float(os.environ.get("SIG", 3))   # 帧（30 fps），3 = 0.1 s
Qs = gaussian_filter1d(z["qpos"], SIG, axis=0, mode="nearest")
Q = np.stack([np.interp(t, T, Qs[:, j]) for j in range(Qs.shape[1])], 1)
OP = np.stack([np.interp(t, T, z["obj_p"][:, j]) for j in range(3)], 1) - SHIFT
OQ = Slerp(T, Rot.from_matrix(z["obj_R"]))(t).as_quat(scalar_first=True)
G = np.interp(t, T, z["grasp"].astype(float)) > 0.5
C = z["contact"][:, :5]; used = C[z["grasp"]].mean(0) > 0.5
contact = np.zeros((K, 5), bool); contact[G] = used
spec = get_floating_cyberdex_spec("right", hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})
base = z["wrist_base"] - SHIFT; spec.body("wrist_base").pos = base
md = spec.compile(); dd = mj.MjData(md)
jn = [str(n) for n in z["joint_names"]]
assert jn == [md.joint(j).name for j in range(md.njnt)], "joint order must equal the entity order"
sid = [md.site(f"right_finger{k}_tip").id for k in range(1, 6)]; bid = md.body("right_palm_link").id
tips, wrist = np.zeros((K, 5, 3)), np.zeros((K, 7))
for k in range(K):
    dd.qpos[:] = Q[k]; mj.mj_kinematics(md, dd); tips[k] = dd.site_xpos[sid]; wrist[k, :3] = dd.xpos[bid]; wrist[k, 3:] = dd.xquat[bid]
meta = dict(object="rigid_bottle", clock="object_in_contact", obj_state=["none"], tool=None, tool_hand=None, tool_pts=[], contact_hands=["right"],
            bottle=[float(x) for x in z["bottle"]], mass=0.25, mu=0.8, hand_base=[float(x) for x in base],
            frame="env: bottle start at origin, table top z=0; wrist = palm_link pose [pos, quat wxyz]",
            contact="glove tactile per finger (fingers in contact >50% of the grasp, fixed over the grasp)",
            slow=SLOW, smooth_sigma_frames=SIG, source="3204-2 113-124 s, spray_ref_fix.npz (tactile-gated object pose, retarget, tactile-constrained re-solve); bottle size ESTIMATED")
out = tm.DATA / "ref_spray.npz"
np.savez(out, t=t, q_right=Q.astype(np.float32), qs_right=Q.astype(np.float32), wrist_r=wrist, tips_r=tips, contact_r=contact,
         obj_pose=np.c_[OP, OQ], obj_state=np.zeros((K, 1)), obj_internal=np.zeros((K, 1), np.float32), tool_pts=np.zeros((K, 0, 3)), meta=json.dumps(meta))
print(out, K, "steps", f"{t[-1]:.1f} s; grasp steps {G.sum()}, contact fingers {np.nonzero(used)[0] + 1}; hand base {base.round(3)}; bottle lift max {OP[:, 2].max()*100:.1f} cm")
