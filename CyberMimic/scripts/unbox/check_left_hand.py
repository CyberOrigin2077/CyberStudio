"""Check the mirrored left hand against the right: same joint angles -> every body / site position mirrored
(x -> -x in the mount frame), same masses, mesh volumes positive and equal, both models compile."""
import numpy as np, mujoco, trimesh
from pathlib import Path
from wuji_description import ROOT
R = ROOT / "hand2" / "hand2_2" / "body"
L = Path(__file__).resolve().parents[2] / "src" / "dex_supermimic" / "assets" / "resources" / "wuji_hand2_left"
mr = mujoco.MjModel.from_xml_path(str(R / "mjcf" / "right.xml")); ml = mujoco.MjModel.from_xml_path(str(L / "mjcf" / "left.xml"))
dr, dl = mujoco.MjData(mr), mujoco.MjData(ml)
assert mr.nq == ml.nq and mr.nbody == ml.nbody and mr.nsite == ml.nsite and mr.nu == ml.nu, "size mismatch"
M = np.diag([-1., 1., 1.])
rng = np.random.default_rng(0); worst_b = worst_s = 0.0
for trial in range(200):
    q = np.array([rng.uniform(*mr.jnt_range[j]) for j in range(mr.njnt)])
    dr.qpos[:] = q; dl.qpos[:] = q
    mujoco.mj_kinematics(mr, dr); mujoco.mj_kinematics(ml, dl)
    worst_b = max(worst_b, np.abs(dl.xpos - dr.xpos @ M.T).max())
    worst_s = max(worst_s, np.abs(dl.site_xpos - dr.site_xpos @ M.T).max())
    # orientation: left frame = M R M
    for b in range(mr.nbody):
        Rr = dr.xmat[b].reshape(3, 3); Rl = dl.xmat[b].reshape(3, 3)
        assert np.abs(Rl - M @ Rr @ M).max() < 1e-9, f"orientation mismatch body {b}"
print(f"positions over 200 random poses: bodies max err {worst_b:.2e} m, sites {worst_s:.2e} m")
print("masses equal:", np.allclose(mr.body_mass, ml.body_mass), " total", mr.body_mass.sum().round(4))
vols = []
for p in sorted((R / "meshes" / "right").glob("*.STL")):
    a = trimesh.load(p, force="mesh", process=False); b = trimesh.load(L / "meshes" / "left" / ("l_" + p.name[2:]), force="mesh", process=False)
    vols.append((a.volume, b.volume))
v = np.array(vols)
print("mesh volumes: right all >0", bool((v[:, 0] > 0).all()), " left all >0", bool((v[:, 1] > 0).all()), " max rel diff", float(np.abs(v[:, 0] - v[:, 1]).max() / v[:, 0].max()))
print("joint names (left):", [ml.joint(j).name for j in range(4)], "... actuators", ml.nu, "excludes", ml.nexclude)
