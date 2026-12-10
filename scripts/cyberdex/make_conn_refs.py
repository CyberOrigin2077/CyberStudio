"""phaseC C0: re-express ref_cut2.npz and ref_flap.npz for the connect scene (hand=cyberdex_connect): wrist hinge angles
on the shared bases (cyberdex.connect_base), wrist slides for the connect start positions, object internal for the
carton_tape_flaps_knife adapter (knife pose from forward kinematics of the right forearm while held).
Writes data/ref_conn_cut.npz and data/ref_conn_flap.npz (flap: knife parked on the table, released)."""
import json, numpy as np, mujoco
from dex_supermimic.assets import cyberdex as c
from dex_supermimic.tasks.track import track_mdp as tm
from dex_supermimic.tasks.unbox.cut_env_cfg import _START
from dex_supermimic.tasks.unbox.flap_env_cfg import FLAP_START

D = tm.DATA
NEW = {s: c.connect_base(s) for s in ("left", "right")}


def convert(R, old_base, old_start):
    out = {}
    for h in ("left", "right"):
        for k in (f"q_{h}", f"qs_{h}"):
            q = R[k].astype(np.float64).copy()
            q[:, 3:6] = c.base_change_hinges(q[:, 3:6], old_base[h], NEW[h])
            q[:, 0:3] += np.array(old_start[h]) - np.array(_START[h])
            out[k] = q.astype(np.float32)
    lim = max(np.abs(out[f"q_{h}"][:, 3:5]).max() for h in ("left", "right"))
    print("  max |rx|,|ry| after conversion %.2f rad (range 1.4)" % lim)
    return out


def knife_poses(q_right):
    """Knife body pose (env frame) = right_forearm pose, by FK of the connect right hand placed at _START."""
    spec = c.get_connect_cyberdex_spec("right"); m = spec.compile(); d = mujoco.MjData(m)
    qa = np.array([m.jnt_qposadr[m.joint(n).id] for n in ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]
                   + [f"right_finger{f}_joint{j}" for f in range(1, 6) for j in range(1, 6 if f == 1 else 5)]])
    bid = m.body("right_forearm").id; P = np.zeros((len(q_right), 7))
    for i, q in enumerate(q_right):
        d.qpos[qa] = q; mujoco.mj_kinematics(m, d)
        P[i, :3] = d.xpos[bid] + np.array(_START["right"]); P[i, 3:] = d.xquat[bid]
    return P


def regrip(q):
    """G1: right wrist (6) so that the held v3 knife has the same world pose as the welded v2 knife had (forearm' =
    forearm . M^-1, M = cyberdex.knife3_transform); fingers: target = RIGHT_KNIFE3_GRIP_TARGET, state = GRIP_Q.
    Returns (q targets, q states, palm pose (env frame), tips (env frame))."""
    from scipy.optimize import least_squares
    spec = c.get_connect_cyberdex_spec("right"); m = spec.compile(); d = mujoco.MjData(m)
    fn = [f"right_finger{f}_joint{j}" for f in range(1, 6) for j in range(1, 6 if f == 1 else 5)]
    wa = [m.jnt_qposadr[m.joint(n).id] for n in ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]]
    fa_ = [m.jnt_qposadr[m.joint(n).id] for n in fn]
    G = np.array([c.RIGHT_KNIFE3_GRIP_Q[n] for n in fn]); Tg = np.array([c.RIGHT_KNIFE3_GRIP_TARGET[n] for n in fn])
    bid = m.body("right_forearm").id; pal = m.body("right_palm_link").id
    tips = [m.site(f"right_finger{i}_tip").id for i in range(1, 6)]
    Rt, t = c.knife3_transform(); off = np.array(_START["right"])

    def fk(w, fing):
        d.qpos[:] = 0; d.qpos[wa] = w; d.qpos[fa_] = fing; mujoco.mj_kinematics(m, d)
        return d.xpos[bid].copy(), d.xmat[bid].reshape(3, 3).copy()
    qt, qs = q.copy(), q.copy(); palm = np.zeros((len(q), 7)); tp = np.zeros((len(q), 5, 3)); prev = q[0, :6].copy(); worst = 0
    for i in range(len(q)):
        po, Ro = fk(q[i, :6], q[i, 6:]); Rn = Ro @ Rt.T; pn = po - Rn @ t
        res = lambda w: np.r_[(fk(w, G)[0] - pn) * 10, (fk(w, G)[1] - Rn).ravel()]
        sol = least_squares(res, prev); prev = sol.x; worst = max(worst, np.abs(sol.fun).max())
        qt[i, :6] = qs[i, :6] = sol.x; qt[i, 6:] = Tg; qs[i, 6:] = G
        fk(sol.x, G); palm[i, :3] = d.xpos[pal] + off; palm[i, 3:] = d.xquat[pal]; tp[i] = d.site_xpos[tips] + off
    print("  regrip: fit residual max %.1e | max |rx|,|ry| %.2f rad" % (worst, np.abs(qt[:, 3:5]).max()))
    return qt.astype(np.float32), qs.astype(np.float32), palm.astype(np.float32), tp.astype(np.float32)


common = dict(object="carton_tape_flaps_knife", obj_state=["cut_fraction", "open_flap_major_py", "open_flap_major_ny",
              "open_flap_minor_px", "open_flap_minor_nx"], tool="knife", tool_hand="right", tool_entity="knife",
              frame="env (world minus env origin); wrist = palm_link pose [pos, quat wxyz]")

# --- cut: knife held throughout, flaps closed
R = dict(np.load(D / "ref_cut2.npz")); print("cut", R["t"].shape)
out = {**R, **convert(R, c.CUT_BASE, _START)}
out["q_right"], out["qs_right"], out["wrist_r"], out["tips_r"] = regrip(out["qs_right"].astype(np.float64))
K = len(R["t"]); kp = knife_poses(out["qs_right"])
out["obj_internal"] = np.concatenate([R["obj_internal"], np.zeros((K, 4)), np.ones((K, 1)), kp], 1).astype(np.float32)
out["obj_state"] = np.concatenate([R["obj_state"], np.zeros((K, 4))], 1).astype(np.float32)
m = json.loads(str(R["meta"])); out["meta"] = json.dumps({**m, **common, "contact_hands": ["left"], "source": m.get("source", "") + " -> make_conn_refs.py"})
np.savez(D / "ref_conn_cut.npz", **out)
print("  knife pose frame 0", kp[0].round(3), "| fk tool check: knife body z range", kp[:, 2].min().round(3), kp[:, 2].max().round(3))

# --- flap: tape cut, knife released and parked on the table (no tool tracking)
R = dict(np.load(D / "ref_flap.npz")); print("flap", R["t"].shape)
out = {**R, **convert(R, c.FLAP_BASE, FLAP_START)}
K = len(R["t"]); park = np.tile([-0.30, 0.30, 0.03, 1, 0, 0, 0], (K, 1))
out["obj_internal"] = np.concatenate([np.ones((K, 32)), R["obj_internal"], np.zeros((K, 1)), park], 1).astype(np.float32)
out["obj_state"] = np.concatenate([np.ones((K, 1)), R["obj_state"]], 1).astype(np.float32)
m = json.loads(str(R["meta"]))
meta = {**m, **common, "contact_hands": ["left", "right"], "source": m.get("source", "") + " -> make_conn_refs.py"}
for k in ("tool", "tool_hand", "tool_entity"):
    meta.pop(k)
out["meta"] = json.dumps(meta)
np.savez(D / "ref_conn_flap.npz", **out)
print("saved ref_conn_cut.npz, ref_conn_flap.npz")
