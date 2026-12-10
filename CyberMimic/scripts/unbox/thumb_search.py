"""Kinematic search: left floating hand, wrist yaw +pi/2 (fingers -y), fingers curled down the -y wall.
Which thumb joint values put the thumb tip on the OTHER (+y) side of an 11 cm carton, below the top?
Output: thumb tip and palm-relative offsets (world), for choosing the hold pose."""
import itertools, numpy as np, mujoco
from dex_supermimic.assets.lunchbox_scene import get_floating_hand2_spec
m = get_floating_hand2_spec("left").compile(); d = mujoco.MjData(m)
q = lambda n: m.jnt_qposadr[m.joint(n).id]
d.qpos[q("wrist_rz")] = np.pi / 2
F = {"joint1": 1.2, "joint2": 0.0, "joint3": 1.0, "joint4": 0.6}
for f in range(2, 6):
    for k, v in F.items(): d.qpos[q(f"left_finger{f}_{k}")] = v
palm = m.body("left_palm_link").id; tt = m.site("left_finger1_tip").id
tips = [m.site(f"left_finger{f}_tip").id for f in range(2, 6)]
mujoco.mj_kinematics(m, d)
P = d.xpos[palm].copy()
print("finger tips rel palm (cm):", np.round((d.site_xpos[tips] - P) * 100, 1).tolist())
best = []
r = lambda j: np.linspace(*m.jnt_range[q(j) - 0 if False else m.joint(j).id], 7)
for a, b, c, e in itertools.product(*(np.linspace(*m.jnt_range[m.joint(f"left_finger1_joint{k}").id], 7) for k in (1, 2, 3, 4))):
    for k, v in zip((1, 2, 3, 4), (a, b, c, e)): d.qpos[q(f"left_finger1_joint{k}")] = v
    mujoco.mj_kinematics(m, d)
    rel = d.site_xpos[tt] - P
    best.append((rel[1], rel[2], rel[0], (a, b, c, e)))
best.sort(key=lambda x: -x[0])
print("max thumb +y reach (cm) with z (rel palm), x:")
for y, z, x, qq in best[:8]:
    print(f"  dy {y*100:5.1f} dz {z*100:5.1f} dx {x*100:5.1f}  q {np.round(qq, 2).tolist()}")
fy = (d.site_xpos[tips] - P)[:, 1].mean()
print(f"finger tips mean dy {fy*100:.1f} cm -> max thumb-to-finger span across y {(best[0][0]-fy)*100:.1f} cm (carton 11 cm + pads)")
print("thumb poses with tip at least 3 cm below the palm, max +y reach:")
for y, z, x, qq in sorted([b for b in best if b[1] < -0.03], key=lambda b: -b[0])[:6]:
    print(f"  dy {y*100:5.1f} dz {z*100:5.1f} dx {x*100:5.1f}  q {np.round(qq, 2).tolist()}")
