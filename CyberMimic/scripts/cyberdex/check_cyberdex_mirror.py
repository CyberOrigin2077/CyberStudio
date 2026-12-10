"""D0 check: left (mirrored) vs right cyberdex: same joint angles -> mirrored body/site positions; joint names,
limits and actuators identical; thumb on +z (right) / -z (left); fingers flex toward +y."""
from pathlib import Path
import mujoco, numpy as np
R = Path(__file__).resolve().parents[2] / "src/dex_supermimic/assets/resources/cyberdex_v1/mjcf"
mr = mujoco.MjModel.from_xml_path(str(R / "right.xml")); ml = mujoco.MjModel.from_xml_path(str(R / "left.xml"))
dr, dl = mujoco.MjData(mr), mujoco.MjData(ml)
M = np.diag([1, 1, -1.0])
assert [mr.joint(i).name.replace("right_", "") for i in range(mr.njnt)] == [ml.joint(i).name.replace("left_", "") for i in range(ml.njnt)]
assert np.allclose(mr.jnt_range, ml.jnt_range) and np.allclose(mr.actuator_gainprm, ml.actuator_gainprm)
rng = np.random.default_rng(0); err = 0
for _ in range(50):
    q = rng.uniform(mr.jnt_range[:, 0], mr.jnt_range[:, 1])
    dr.qpos[:] = q; dl.qpos[:] = q; mujoco.mj_forward(mr, dr); mujoco.mj_forward(ml, dl)
    err = max(err, np.abs(dr.xpos @ M.T - dl.xpos).max(), np.abs(dr.site_xpos @ M.T - dl.site_xpos).max())
print(f"mirror error over 50 random poses: {err*1000:.4f} mm")
dr.qpos[:] = 0; mujoco.mj_forward(mr, dr)
tip = lambda m, d, s: d.site_xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, s)]
print("right tips at zero (thumb..little):", [np.round(tip(mr, dr, f"right_finger{k}_tip"), 3).tolist() for k in range(1, 6)])
q = np.zeros(mr.njnt)
for k in range(2, 6):
    for j, v in ((1, 1.0), (3, 1.0), (4, 0.6)):
        jn = f"right_finger{k}_joint{j}"; jid = mr.joint(jn).id; lo, hi = mr.jnt_range[jid]
        q[jid] = np.clip(v, lo, hi) if hi > 0 else np.clip(-v, lo, hi)
dr.qpos[:] = q; mujoco.mj_forward(mr, dr)
print("index tip after flex (should move toward +y):", np.round(tip(mr, dr, "right_finger2_tip"), 3).tolist())
