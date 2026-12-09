"""Rebuilt cyberdex hands (2026-12-09: left = URDF, right = mirror, alignment limits + thumb zero): renders at zero,
half fist and fist (each finger joint at 50 / 85 % toward the range end farther from 0 = flexion end for the
asymmetric finger ranges), thumb at its new zero. Checks: palm side the fingers curl to (finger tips vs palm normal
in the hand frame), chirality (fingers x palm-normal vs thumb side), joint 0 inside ranges."""
import os
os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np, imageio
from pathlib import Path
R = Path("src/dex_supermimic/assets/resources/cyberdex_v1/mjcf")
rows = []
for side in ("left", "right"):
    m = mujoco.MjModel.from_xml_path(str(R / f"{side}.xml")); d = mujoco.MjData(m)
    fj = [j for j in range(m.njnt) if "finger" in m.joint(j).name]
    bad0 = [m.joint(j).name for j in fj if not (m.jnt_range[j, 0] - 1e-6 <= 0 <= m.jnt_range[j, 1] + 1e-6)]
    far = {j: (m.jnt_range[j, 0] if abs(m.jnt_range[j, 0]) > abs(m.jnt_range[j, 1]) else m.jnt_range[j, 1]) for j in fj}
    palm = m.body(f"{side}_palm_link").id
    imgs = []
    for frac in (0.0, 0.5, 0.85):
        d.qpos[:] = 0
        for j in fj:
            nm = m.joint(j).name
            if "finger1" in nm: continue  # thumb at its (new) zero
            if nm.endswith("joint2"): continue  # abduction stays 0
            d.qpos[m.jnt_qposadr[j]] = frac * far[j]
        mujoco.mj_forward(m, d)
        Rp = d.xmat[palm].reshape(3, 3); pp = d.xpos[palm]
        tips = {k: Rp.T @ (d.site_xpos[m.site(f"{side}_finger{k}_tip").id] - pp) for k in range(1, 6)}
        rows.append((side, frac, {k: (v * 100).round(1) for k, v in tips.items()}))
        r = mujoco.Renderer(m, 360, 360)
        # cameras placed along palm-frame directions: palm side (+z for the left hand), thumb side (+y), back of hand
        pz = 1.0 if side == "left" else -1.0
        for v in (np.array([0, 0, pz]), np.array([0, 1.0, 0]), np.array([0, 0, -pz])):
            w = Rp @ (v + np.array([0, 0, 0.001])); w /= np.linalg.norm(w); f = -w
            cam = mujoco.MjvCamera(); cam.lookat[:] = pp + Rp @ np.array([0.07, 0, 0]); cam.distance = 0.32
            cam.azimuth = np.degrees(np.arctan2(f[1], f[0])); cam.elevation = np.degrees(np.arcsin(np.clip(f[2], -0.99, 0.99)))
            r.update_scene(d, cam); imgs.append(r.render())
    print(side, "joints with 0 outside range:", bad0)
    imageio.imwrite(f"/tmp/hand_v2_{side}.png", np.vstack([np.hstack(imgs[i * 3:(i + 1) * 3]) for i in range(3)]))
for side, frac, t in rows:
    print(side, frac, "tips in palm frame (cm):", {k: list(v) for k, v in t.items()})
