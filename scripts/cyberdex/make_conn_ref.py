"""phaseC C1+C2: stitch cut -> transition -> flap into one reference for the connect scene (Dex-Track-Conn).

1. Targets: ref_conn_cut.npz targets, a scripted transition (after the demo 10.7-13.2 s: the right hand lowers the knife
   beside the carton's -x end on the person's side and opens the fingers (G4), then rises to the flap start; the left hand keeps
   holding until the knife is down, then opens, lifts and turns palm-down to the flap start), ref_conn_flap.npz targets.
2. Replay the targets in the connect scene (one env, play cfg, 2 N, zero residual, clock = one step per step,
   no terminations) and record the generic reference from the simulation.
Env: OUT (default data/ref_conn.npz), DROP (knife tip drop point, carton frame x,y; default -0.20,0.13), VIDEO (mp4).
Prints the checks: carton displacement, knife-left distance, cut fraction, flap angles, where the knife landed."""
import json, os
import numpy as np, torch, mujoco
import dex_supermimic.tasks.unbox, dex_supermimic.tasks.track  # noqa
from dex_supermimic.assets import cyberdex as cdx
from dex_supermimic.tasks.track import track_mdp as tm, objects
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um
from dex_supermimic.tasks.unbox.cut_env_cfg import _START
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv

D = tm.DATA
C = dict(np.load(D / "ref_conn_cut.npz")); F = dict(np.load(D / "ref_conn_flap.npz"))
DROP = [float(v) for v in os.environ.get("DROP", "-0.20,0.13").split(",")]
NT = 32


def ease(a, b, n):
    s = (1 - np.cos(np.linspace(0, np.pi, n + 1)[1:])) / 2
    return a[None] + s[:, None] * (b - a)[None]


# --- right: knife tip -> drop point (FK of the connect right hand; slides only, orientation kept)
spec = cdx.get_connect_cyberdex_spec("right"); m = spec.compile(); d = mujoco.MjData(m)
names = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"] + \
        [f"right_finger{f}_joint{j}" for f in range(1, 6) for j in range(1, 6 if f == 1 else 5)]
qa = np.array([m.jnt_qposadr[m.joint(n).id] for n in names])
K_ = cdx.get_knife_entity_spec().compile(); tip_local = K_.site("knife_tip").pos.copy()


def knife_tip(q):
    d.qpos[qa] = q; mujoco.mj_kinematics(m, d); b = m.body("right_forearm").id
    return d.xpos[b] + d.xmat[b].reshape(3, 3) @ tip_local + np.array(_START["right"])


R0 = C["q_right"][-1].astype(np.float64)
obj_end = C["obj_pose"][-1, :3]
drop = obj_end + np.array([DROP[0], DROP[1], 0.0]); drop[2] = 0.015
R1 = R0.copy(); R1[2] += 0.04
R2 = R1.copy(); R2[:3] += drop - knife_tip(R1)
R1b = R1.copy(); R1b[:3] = (R1[:3] + R2[:3]) / 2; R1b[2] = R1[2]     # move out above, then down
R5 = F["q_right"][0].astype(np.float64)
# G4 (2026-12-10, knife held by contact): at the drop point the fingers open (15 steps) and the knife falls onto the table
R2o = R2.copy(); R2o[6:] = 0.0
R2b = R2o.copy(); R2b[:3] += np.array([0.0, 0.0, 0.06])
right = np.concatenate([ease(R0, R1, 15), ease(R1, R1b, 30), ease(R1b, R2, 35), np.repeat(R2[None], 5, 0), ease(R2, R2o, 30),
                        np.repeat(R2o[None], 10, 0), ease(R2o, R2b, 20), ease(R2b, R5, 40)])
REL = 15 + 30 + 35 + 5           # transition step at which the fingers start to open (held flag -> 0)
# --- left: hold until the knife is down, open + lift, turn palm-down above the flap start, descend
L0 = C["q_left"][-1].astype(np.float64); L5 = F["q_left"][0].astype(np.float64)
L1 = L0.copy(); L1[6:] = 0.0; L1[2] += 0.03; L1[0] += 0.02
L2 = L5.copy(); L2[2] += 0.05
# release = the cut reference's clamp approach backwards: open in place, then up and away. The grip stiffness stays on
# until the fingers are open (2026-12-10: with normal stiffness the opening fingers swept the carton 8-16 mm).
L0o = L0.copy(); L0o[6:] = 0.0
LOPEN = int(__import__("os").environ.get("LOPEN", 30)); LSTART = REL + 30
# release = the cut reference's clamp closing (finger targets k 375..425, wrist still) played backwards at the same
# stiffness, then straight up. (2026-12-10 tried: open in place / open while lifting / away in +x, with and without
# unloading the squeeze first and thumb first: 3-20 mm, the opening fingers swept the end wall or a flap)
# first unload the hold (wrist pressed ~1 cm down and fingers squeezing): all targets -> the actual state, 20 steps
Lu = C["qs_left"][-1].astype(np.float64)
CLO = C["q_left"][375:426, 6:][::-1]
Lrel = np.repeat(Lu[None], len(CLO), 0); Lrel[:, 6:] = CLO
Lrel = np.concatenate([ease(L0, Lu, 20), Lrel])
L1 = Lrel[-1].copy(); L1[2] += float(os.environ.get("LUP", 0.05)); L1[0] += float(os.environ.get("LAWAY", 0.0))
LOPEN = len(CLO); LSTART = REL + 30
left = np.concatenate([np.repeat(L0[None], LSTART, 0), Lrel, ease(Lrel[-1], L1, 30), ease(L1, L2, 100), ease(L2, L5, 50)])
STIFF_END = LSTART + LOPEN + 30 + 10
n = max(len(right), len(left))
right = np.concatenate([right, np.repeat(right[-1:], n - len(right), 0)])
left = np.concatenate([left, np.repeat(left[-1:], n - len(left), 0)])
print("transition", n, "steps (%.1f s), knife released at +%d" % (n * 0.02, REL), "| drop tip target", drop.round(3),
      "fk tip at R2", knife_tip(R2).round(3))

# --- stitched targets (q), held flag, filler for the other keys (not used: no clock gate, no terminations)
Kc, Kf = len(C["t"]), len(F["t"])
q = {"right": np.concatenate([C["q_right"], right, F["q_right"]]), "left": np.concatenate([C["q_left"], left, F["q_left"]])}
K = len(q["right"])
held = np.r_[np.ones(Kc + REL), np.zeros(K - Kc - REL)]            # knife in the hand (tool tracked)
stiff = np.r_[np.ones(Kc + STIFF_END), np.zeros(K - Kc - STIFF_END)]  # grip stiffness on (adapter internal flag)
fill = lambda key: np.concatenate([C[key], np.repeat(C[key][-1:], n, 0), F[key] if key in F else np.repeat(C[key][-1:], Kf, 0)])
ostate = fill("obj_state"); ostate[Kc:Kc + n, 1:3] = 0.0; ostate[Kc + STIFF_END:Kc + n, 1:3] = 0.5   # (recording: any value > 0.01 starts the spring-up)   # majors spring up once the left hand is off
internal = np.concatenate([C["obj_internal"], np.repeat(C["obj_internal"][-1:], n, 0), F["obj_internal"]]); internal[:, NT + 4] = stiff
# re-anchor the flap segment on where the carton actually is after the transition (2026-12-10: the left release leaves
# it a few mm off; the flap reference expects it at its start, the standalone flap task shifts by the carton xy at reset).
# FLAP_DXY = carton xy displacement at the flap start, printed by a first run ("re-anchor FLAP_DXY=...").
FDXY = np.array([float(v) for v in os.environ.get("FLAP_DXY", "0,0").split(",")])
for h in ("left", "right"):
    q[h][Kc + n:, 0:2] += FDXY
tgt = dict(t=np.arange(K) * 0.02, q_left=q["left"], q_right=q["right"], qs_left=q["left"], qs_right=q["right"],
           obj_internal=internal, obj_pose=fill("obj_pose"), obj_state=ostate,
           wrist_l=fill("wrist_l"), wrist_r=fill("wrist_r"), tips_l=fill("tips_l"), tips_r=fill("tips_r"),
           contact_l=np.zeros((K, 5), bool), contact_r=np.zeros((K, 5), bool), tool_pts=fill("tool_pts"),
           meta=json.dumps({**json.loads(str(C["meta"])), "contact_hands": ["left", "right"]}))
np.savez(D / "_conn_targets.npz", **tgt)

# --- replay in the connect scene, record
tm.P.gate = 1e9
cfg = load_env_cfg("Dex-Track-ConnFlap", play=True); cfg.scene.num_envs = 1; cfg.auto_reset = False
cfg.events["track_load"].params["file"] = "_conn_targets.npz"; cfg.episode_length_s = (K + 10) * 0.02
cfg.terminations = {k: v for k, v in cfg.terminations.items() if k in ("nan_guard",)}
cfg.events["reset_carton"].params["xy_range"] = 0.0   # record at the nominal carton position (the replay shifts by the carton xy)
if os.environ.get("VIDEO"):
    cfg.viewer.width, cfg.viewer.height = 960, 540
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array" if os.environ.get("VIDEO") else None)
env.reset(); A = env.action_manager.total_action_dim; z = torch.zeros(1, A, device=env.device)
org = env.scene.env_origins[0]
E = {h: env.scene[h] for h in ("left", "right")}
pid = {h: E[h].find_bodies([f"{h}_palm_link"])[0][0] for h in E}
tid = {h: E[h].find_sites([f"{h}_finger{i}_tip" for i in range(1, 6)], preserve_order=True)[0] for h in E}
kn = env.scene["knife"]; ks = kn.find_sites(["knife_tip", "knife_mid"], preserve_order=True)[0]
car = env.scene["carton"]
rec = {k: [] for k in ("qs_left", "qs_right", "wrist_l", "wrist_r", "tips_l", "tips_r", "contact_l", "contact_r",
                       "obj_pose", "obj_state", "obj_internal", "tool_pts")}
frames = []; kdist = []


def grab():
    for h in E:
        c = h[0]
        rec[f"qs_{h}"].append(E[h].data.joint_pos[0].cpu().numpy())
        rec[f"wrist_{c}"].append(np.r_[(E[h].data.body_link_pos_w[0, pid[h]] - org).cpu().numpy(), E[h].data.body_link_quat_w[0, pid[h]].cpu().numpy()])
        rec[f"tips_{c}"].append((E[h].data.site_pos_w[0, tid[h]] - org).cpu().numpy())
        rec[f"contact_{c}"].append(tm.contact(env, h)[0].cpu().numpy())
    rec["obj_pose"].append(np.r_[(car.data.root_link_pos_w[0] - org).cpu().numpy(), car.data.root_link_quat_w[0].cpu().numpy()])
    rec["obj_state"].append(env._tr_obj.state(env)[0].cpu().numpy())
    k = int(env._tr_k[0])
    rec["obj_internal"].append(np.r_[env._tape[0].float().cpu().numpy(), um.flap_angles(env)[0].cpu().numpy(), stiff[min(k, K - 1)],
                                     (kn.data.root_link_pos_w[0] - org).cpu().numpy(), kn.data.root_link_quat_w[0].cpu().numpy()])
    rec["tool_pts"].append((kn.data.site_pos_w[0, ks] - org).cpu().numpy())
    kdist.append(float(cm.left_knife_dist(env)[0]))


grab()
DBG = os.environ.get("DBG")
if DBG:
    import mujoco as _mj
    mm = env.sim.mj_model; cg = {g for g in range(mm.ngeom) if mm.body(mm.geom_bodyid[g]).name.startswith("carton")}
    def who(g):
        nm = mm.body(mm.geom_bodyid[g]).name
        return nm.split("/")[0] + ("." + nm.split("finger")[1][:1] if "finger" in nm else (".palm" if "palm" in nm else ""))
for s in range(K - 1):
    env.step(z); grab()
    if DBG and Kc - 5 <= s <= Kc + n:
        d0 = env.sim.data; nc = int(d0.nacon[0].item()) if hasattr(d0, "nacon") else 0
        g1 = d0.contact.geom[:nc, 0].cpu().numpy() if nc else []; g2 = d0.contact.geom[:nc, 1].cpu().numpy() if nc else []
        wl = d0.contact.worldid[:nc].cpu().numpy() if nc else []
        touch = sorted({who(b) if a in cg else who(a) for a, b, w in zip(g1, g2, wl) if w == 0 and ((a in cg) ^ (b in cg))})
        P_ = np.array(rec["obj_pose"])[-1, :2] * 1000
        if s % 4 == 0: print("DBG t+%d carton %s flaps %s touching %s" % (s - Kc, (P_ - np.array(rec["obj_pose"])[0, :2] * 1000).round(1), np.degrees(np.array(rec["obj_internal"])[-1, NT:NT + 2]).round(0), touch))
    if os.environ.get("VIDEO") and s % 2 == 0:
        frames.append(env.render())
out = {k: np.array(v, dtype=np.float32) for k, v in rec.items()}
out["contact_l"] = out["contact_l"] > 0.5; out["contact_r"] = out["contact_r"] > 0.5
out.update(t=np.arange(K) * 0.02, q_left=q["left"].astype(np.float32), q_right=q["right"].astype(np.float32))
out["tool_active"] = held > 0.5
meta = {**json.loads(str(C["meta"])), "contact_hands": ["left", "right"], "anchors": [Kc + n], "tool_active": "only while held (knife put down at step %d)" % (Kc + REL),
        "source": "make_conn_ref.py: ref_conn_cut + scripted transition (%d steps) + ref_conn_flap, replayed in the connect scene at 2 N" % n}
out["meta"] = json.dumps(meta)
P = np.array(rec["obj_pose"])[:, :3]; disp = np.linalg.norm(P[:, :2] - P[0, :2], axis=1)
print("re-anchor FLAP_DXY=%.5f,%.5f (carton xy at the flap start minus at the start; used %s)" % (*(P[Kc + n, :2] - P[0, :2]), FDXY.tolist()))
seg = {"cut": slice(0, Kc), "transition": slice(Kc, Kc + n), "flap": slice(Kc + n, K)}
for nm, sl in seg.items():
    print(f"{nm:10s} carton xy disp from start max {disp[sl].max()*1000:5.1f} mm | knife-left min {min(kdist[sl])*100:5.1f} cm")
fa = np.degrees(np.array(rec["obj_internal"])[:, NT:NT + 4])
print("cut fraction end of cut %.2f / end %.2f" % (np.array(rec["obj_state"])[Kc - 1, 0], np.array(rec["obj_state"])[-1, 0]),
      "| flap angles at flap start", fa[Kc + n].round(0), "end", fa[-1].round(0),
      "| knife landed at (carton frame)", (np.array(rec["obj_internal"])[Kc + n, NT + 5:NT + 8] - P[Kc + n]).round(3))
np.savez(os.environ.get("OUT", str(D / "ref_conn.npz")), **out); os.remove(D / "_conn_targets.npz")
print("saved", K, "steps")
if frames:
    import imageio; imageio.mimsave(os.environ["VIDEO"], frames, fps=25)
