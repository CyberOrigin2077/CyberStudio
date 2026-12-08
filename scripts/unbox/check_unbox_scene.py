"""U0 scene: table plane + carton + right/left floating Wuji Hand 2 (exact x-mirror pair). CPU checks."""
import sys; sys.path.insert(0, "scripts/unbox")
import numpy as np, mujoco
from carton_scene import get_carton_spec, CARTON_H, FLAP_NAMES
from dex_supermimic.assets.lunchbox_scene import get_floating_hand2_spec
import warnings; warnings.filterwarnings("ignore")
HAND_Z = 0.30
def build():
    s = mujoco.MjSpec(); s.compiler.degree = False; s.option.timestep = 0.002
    s.worldbody.add_geom(name="table", type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, .01], friction=[.4, .005, .0001], priority=2)
    s.attach(get_carton_spec(), frame=s.worldbody.add_frame(pos=[0, 0, .001]), prefix="")
    s.attach(get_floating_hand2_spec("right"), frame=s.worldbody.add_frame(pos=[-0.22, 0, HAND_Z]), prefix="R_")
    s.attach(get_floating_hand2_spec("left"), frame=s.worldbody.add_frame(pos=[0.22, 0, HAND_Z]), prefix="L_")
    return s.compile()
m = build(); d = mujoco.MjData(m)
print(f"nq {m.nq} nu {m.nu} ngeom {m.ngeom}")
def bodyroot(g):
    n = m.body(m.geom_bodyid[g]).name
    return "R" if n.startswith("R_") else "L" if n.startswith("L_") else "carton" if ("carton" in n or "flap" in n) else "table"
def ctrl_hold():
    for i in range(m.nu):
        j = m.actuator_trnid[i, 0]; d.ctrl[i] = d.qpos[m.jnt_qposadr[j]]
def contacts():
    out = {}
    for c in d.contact[:d.ncon]:
        k = tuple(sorted((bodyroot(c.geom1), bodyroot(c.geom2)))); out[k] = min(out.get(k, 1), c.dist)
    return out
mujoco.mj_forward(m, d); ctrl_hold()
print("1 start contacts:", contacts())
w0 = {h: d.body(f"{h}_right_palm_link" if h == "R" else f"{h}_left_palm_link").xpos.copy() for h in "RL"}
for _ in range(1000): mujoco.mj_step(m, d)
print("1 hold 2 s: palm drift mm", {h: np.round((d.body(f"{h}_{'right' if h=='R' else 'left'}_palm_link").xpos - w0[h]) * 1000, 2).tolist() for h in "RL"},
      " carton mm", np.round(d.qpos[:3] * 1000, 2).tolist())
pr, pl = d.body("R_right_palm_link").xpos, d.body("L_left_palm_link").xpos
print("1 mirror check: R palm", np.round(pr, 4), " L palm", np.round(pl, 4))
# 2 drive both hands toward each other above the carton -> must collide, not pass through
ai = {m.actuator(i).name: i for i in range(m.nu)}
start = {h: d.ctrl[ai[f"{h}_wrist_tx_actuator"]] for h in "RL"}
mind = 1.0
for k in range(1500):
    a = min(1, k / 1000)
    d.ctrl[ai["R_wrist_tx_actuator"]] = start["R"] + 0.30 * a
    d.ctrl[ai["L_wrist_tx_actuator"]] = start["L"] - 0.30 * a
    mujoco.mj_step(m, d); c = contacts(); mind = min(mind, c.get(("L", "R"), 1))
gapx = d.body("L_left_palm_link").xpos[0] - d.body("R_right_palm_link").xpos[0]
print(f"2 hands pushed together: hand-hand contact seen {mind < 1}, deepest {mind*1000:.1f} mm, palm x-gap now {gapx*100:.1f} cm")
# 3 hand into the carton top: lower right hand onto closed flaps -> contacts with carton, depth small
mujoco.mj_resetData(m, d); mujoco.mj_forward(m, d); ctrl_hold()
d.ctrl[ai["R_wrist_tx_actuator"]] += 0.22
dz = 0.0; mind = 1.0
for k in range(2500):
    d.ctrl[ai["R_wrist_tz_actuator"]] = -min(0.25, 0.25 * k / 1500)
    mujoco.mj_step(m, d); mind = min(mind, contacts().get(("R", "carton"), 1))
print(f"3 right hand pressed down onto flaps: deepest hand-carton penetration {mind*1000:.1f} mm, palm z {d.body('R_right_palm_link').xpos[2]*100:.1f} cm, "
      f"flaps {[round(float(d.qpos[m.jnt_qposadr[m.joint(n+'_hinge').id]]),3) for n in FLAP_NAMES]}, carton drift mm {np.round(d.qpos[:3]*1000,1).tolist()}")
# 4 fingertip size vs seam
ids = [g for g in range(m.ngeom) if m.geom_bodyid[g] == m.body("R_right_finger2_tip_sensor").id and m.geom_contype[g]]
print("4 index tip collision geom aabb half-size mm", np.round(m.geom_aabb[ids[0]][3:] * 1000, 1).tolist(), "; seam between majors = 2 mm")
