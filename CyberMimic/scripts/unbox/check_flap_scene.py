"""F0 checks for Dex-Flap-Cyberdex (CPU MuJoCo on the compiled task model): start contacts, hold, minor blocked by
the majors, 90 deg holds, hand orientation (palm normal down, thumbs)."""
import os
import numpy as np, mujoco, torch
import dex_supermimic.tasks.unbox  # noqa: F401
from mjlab.envs import ManagerBasedRlEnv
from mjlab.tasks.registry import load_env_cfg
from dex_supermimic.assets.unbox_scene import FLAP_NAMES, CARTON_H

cfg = load_env_cfg(os.environ.get("TASK", "Dex-Flap-Cyberdex"), play=True); cfg.scene.num_envs = 1
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
m = env.sim.mj_model; d = mujoco.MjData(m)
d.qpos[:] = env.sim.data.qpos[0].cpu().numpy(); mujoco.mj_forward(m, d)
q0 = d.qpos.copy()
def owner(g):
    n = m.body(m.geom_bodyid[g]).name
    return n.split("/")[0] if "/" in n else n
def contacts():
    out = {}
    for c in d.contact[:d.ncon]:
        k = tuple(sorted((owner(c.geom1), owner(c.geom2)))); out[k] = round(min(out.get(k, 1), c.dist) * 1000, 2)
    return out
def ctrl_hold():
    for i in range(m.nu):
        d.ctrl[i] = d.qpos[m.jnt_qposadr[m.actuator_trnid[i, 0]]]
fq = {n: m.jnt_qposadr[m.joint("carton/" + n + "_hinge").id] for n in FLAP_NAMES}
fd = {n: m.jnt_dofadr[m.joint("carton/" + n + "_hinge").id] for n in FLAP_NAMES}
croot = m.jnt_qposadr[m.joint("carton/carton_joint").id]
def flaps(): return {n[5:]: round(float(np.degrees(d.qpos[q])), 1) for n, q in fq.items()}
def run(sec, torque=None):
    for _ in range(int(sec / m.opt.timestep)):
        d.qfrc_applied[:] = 0
        for n, tq in (torque or {}).items(): d.qfrc_applied[fd[n]] = tq
        mujoco.mj_step(m, d)
def reset(angles=None):
    mujoco.mj_resetData(m, d); d.qpos[:] = q0
    for n, a in (angles or {}).items(): d.qpos[fq[n]] = np.radians(a)
    mujoco.mj_forward(m, d); ctrl_hold()

print(f"timestep {m.opt.timestep}, nq {m.nq}, nu {m.nu}; carton z {d.qpos[croot+2]*1000:.1f} mm, flaps {flaps()}")
print("0 start contacts (min dist mm):", contacts())
for s in ("right", "left"):
    R = d.body(f"{s}/{s}_palm_link").xmat.reshape(3, 3)
    th = d.site(f"{s}/{s}_finger1_tip").xpos; ix = d.site(f"{s}/{s}_finger2_tip").xpos; pa = d.body(f"{s}/{s}_palm_link").xpos
    print(f"0 {s}: palm {np.round(pa*100,1)} cm, palm -y (palm side) in world {np.round(-R[:,1],2)}, fingers +x in world {np.round(R[:,0],2)}, "
          f"thumb tip {np.round(th*100,1)}, index tip {np.round(ix*100,1)}")
reset(); p0 = d.qpos[croot:croot+3].copy()
pal0 = {s: d.body(f"{s}/{s}_palm_link").xpos.copy() for s in ("right", "left")}
run(3.0)
print(f"1 hold 3 s: carton drift mm {np.round((d.qpos[croot:croot+3]-p0)*1000,2)}, flaps {flaps()}, palm drift mm",
      {s: np.round((d.body(f'{s}/{s}_palm_link').xpos - pal0[s])*1000, 2).tolist() for s in pal0})
for maj in (30, 100):
    reset({"flap_major_py": maj, "flap_major_ny": maj}); run(0.6, {"flap_minor_px": 0.03, "flap_minor_nx": 0.03})
    print(f"2 majors at {maj} deg, minors pushed 0.03 Nm 0.6 s: flaps {flaps()}")
for a in (90, 120):
    reset({n: a for n in FLAP_NAMES}); p0 = d.qpos[croot:croot+3].copy(); run(3.0)
    print(f"3 all four released at {a} deg, 3 s: flaps {flaps()}, carton drift mm {np.round((d.qpos[croot:croot+3]-p0)*1000,2)}")
reset(); run(0.5, {"flap_major_py": 0.03})
print(f"4 major_py pushed 0.03 Nm from rest 0.5 s: flaps {flaps()}")
for s in ("right", "left"):
    reset(); z0 = {k: d.site(f"{s}/{s}_finger{k}_tip").xpos.copy() for k in (2, 3)}
    for j in range(m.njnt):
        n = m.joint(j).name
        if n.startswith(f"{s}/{s}_finger") and not n.startswith(f"{s}/{s}_finger1"):
            lo, hi = m.jnt_range[j]; d.qpos[m.jnt_qposadr[j]] = 0.3 * (lo if abs(lo) > abs(hi) else hi)
    mujoco.mj_forward(m, d)
    print(f"5 {s}: fingers 2-5 at 30% of the far joint limit -> index/middle tip move mm",
          {k: np.round((d.site(f'{s}/{s}_finger{k}_tip').xpos - z0[k]) * 1000, 1).tolist() for k in z0})
