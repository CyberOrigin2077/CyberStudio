"""D2: map the demo left-hand hold onto the cyberdex LEFT hand (kinematic IK, carton = static box).
Demo (carton frame, D1): palm faces the +x end face, wrist outside the end; thumb tip on the +y side face near the top
edge, index..little tips on the -y side face. Variables: wrist 6 DoF (hinges 0 = demo orientation) + 21 finger joints.
Cost: tips -> face targets (demo x/z, y on the face + 7 mm pad), penetration of any hand geom into the carton,
small priors (wrist rotation, joints). Output: wrist pose + finger joints (demo/left_grip_cyberdex.npz) and a render."""
import os; os.environ.setdefault("MUJOCO_GL", "egl")
import mujoco, numpy as np
from scipy.optimize import least_squares
from PIL import Image
from dex_supermimic.assets import cyberdex as cd
from dex_supermimic.assets.unbox_scene import CARTON_L, CARTON_W, CARTON_H
Lt = np.load("demo/left_targets.npz"); rows = np.array(Lt["R_rows"]); rows_c = np.stack([rows[0], rows[1], -rows[2]])  # cyber left: z = -thumb
hs = cd.get_floating_cyberdex_spec("left", attach_quat=cd._quat(rows_c.T))
spec = mujoco.MjSpec(); spec.compiler.degree = False; spec.meshdir = hs.meshdir; spec.assets = dict(hs.assets)
spec.worldbody.add_geom(name="carton", type=mujoco.mjtGeom.mjGEOM_BOX, size=[CARTON_L / 2, CARTON_W / 2, CARTON_H / 2], pos=[0, 0, -CARTON_H / 2], rgba=(0.7, 0.5, 0.3, 1))
fr = spec.worldbody.add_frame(pos=Lt["wrist"]); spec.attach(hs, frame=fr, prefix="")
m = spec.compile(); d = mujoco.MjData(m)
box = m.geom("carton").id
hand = [g for g in range(m.ngeom) if m.geom_contype[g] & 1 and g != box]
wj = [m.joint(n).id for n in ("wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz")]
fj = [j for j in range(m.njnt) if "finger" in m.joint(j).name]
qa = np.array([m.jnt_qposadr[j] for j in wj + fj]); lo = np.r_[[-0.15] * 3, [-0.5] * 3, m.jnt_range[fj, 0]]; hi = np.r_[[0.15] * 3, [0.5] * 3, m.jnt_range[fj, 1]]
PAD = 0.007; W2 = CARTON_W / 2
tgt = {1: [Lt["thumb"][0], W2 + PAD, min(Lt["thumb"][2], -0.01)]}
for k, n in zip((2, 3, 4, 5), ("index", "middle", "ring", "little")):
    tgt[k] = [min(Lt[n][0], CARTON_L / 2 - 0.01), -W2 - PAD, min(Lt[n][2], -0.01)]
sites = {k: m.site(f"left_finger{k}_tip").id for k in tgt}
def res(q):
    d.qpos[qa] = q; mujoco.mj_kinematics(m, d); mujoco.mj_collision(m, d) if False else None
    r = [ (d.site_xpos[sites[k]] - tgt[k]) * (1.0 if k == 1 else 0.6) for k in tgt]
    mujoco.mj_forward(m, d)
    pen = [min(0.0, mujoco.mj_geomDistance(m, d, g, box, 0.05, None)) * 20 for g in hand]
    return np.r_[np.concatenate(r), pen, 0.02 * q[3:6], 0.003 * q[6:]]
q0 = np.zeros(len(qa)); best = None
for trial in range(6):
    x0 = q0 if trial == 0 else np.clip(q0 + np.random.default_rng(trial).normal(0, 0.3, len(qa)) * (hi - lo) / 4, lo, hi)
    r = least_squares(res, x0, bounds=(lo, hi), diff_step=1e-3, max_nfev=400)
    if best is None or r.cost < best.cost: best = r
q = best.x; res(q)
err = {k: round(float(np.linalg.norm(d.site_xpos[sites[k]] - tgt[k])) * 100, 1) for k in tgt}
pen = min(mujoco.mj_geomDistance(m, d, g, box, 0.05, None) for g in hand)
wp = d.xpos[m.body("left_forearm").id]
print("tip errors (cm)", err, "| deepest penetration %.1f mm" % (min(pen, 0) * 1000), "| wrist (forearm root) carton frame cm", (wp * 100).round(1),
      "| wrist rot (deg)", np.degrees(q[3:6]).round(0), "| demo wrist", (Lt["wrist"] * 100).round(1))
np.savez("demo/left_grip_cyberdex.npz", q=q, names=[m.joint(j).name for j in wj + fj], tip_err_cm=list(err.values()), wrist_rows=rows_c)
r_ = mujoco.Renderer(m, 480, 640); imgs = []
for az, el in [(0, -30), (90, -30), (180, -80)]:
    cam = mujoco.MjvCamera(); cam.lookat[:] = [0.07, 0, -0.02]; cam.distance = 0.45; cam.azimuth = az; cam.elevation = el
    r_.update_scene(d, cam); imgs.append(r_.render())
Image.fromarray(np.concatenate(imgs, 1)).save("/tmp/left_grip.png"); print("saved")
