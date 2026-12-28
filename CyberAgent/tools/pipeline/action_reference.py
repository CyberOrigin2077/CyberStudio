"""
Step 3b of the chain: from the kinematic reference to an action reference.

The kinematic reference says where every joint should be at the end of each control step. Sending those positions
straight to the position servos does not reach them: a servo pushes only once it has an error to push against, so
the hand trails its own reference, and trails further the faster it moves. The replay has hidden this until now by
playing the reference at half speed on a wrist servo thirty times stiffer than the hand model's.

An action reference is the command sequence that does reach the reference, on the servos as they are:

  1. Inverse dynamics. Over each control step take the mean reference position and velocity and the acceleration
     that joins the two ends, ask the model which joint forces that needs, and invert the servo law for the command.
  2. iLQR over the whole trajectory. The command stays constant across the simulator steps of a control step and the
     servo force saturates, which the first stage ignores. The second stage minimises the position and velocity error
     of every joint at the end of every control step, plus the second difference of the commands, with the commands
     boxed to the actuator range.

Both stages run on the hand alone with contacts off. What the object does to the hand is left to the residual policy.
The two stages are the action reference of LeanRetarget (arXiv:2612.40583).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Callable, Optional

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation as Rot

import simenv

DT = simenv.TIMESTEP * simenv.DECIMATION
# One unit of tracking error, per joint kind: each moves a fingertip by about a millimetre.
POS_UNIT = {"wrist_t": 0.001, "wrist_r": 0.005, "finger": 0.01}      # metres, radians, radians
VEL_HORIZON_S = DT           # a velocity error costs as much as the position error it builds up over one control step
SMOOTH_WEIGHT = 0.003        # second difference of the commands, in the position units above
FD_EPS = 1e-6


def joint_kind(name: str) -> str:
    return "wrist_t" if name.startswith("wrist_t") else "wrist_r" if name.startswith("wrist_r") else "finger"


class Hand:
    """The hand alone, contacts off: what the servos do to it over one control step."""

    def __init__(self, side: str, hand_base, wrist_kp: float = 1.0, wrist_kv: float = 1.0) -> None:
        spec = simenv.hand_spec(side, hand_base, wrist_kp, wrist_kv)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model = spec.compile()
        m = self.model
        m.opt.disableflags |= mj.mjtDisableBit.mjDSBL_CONTACT
        self.data = mj.MjData(m)
        self.side, self.wrist_kp, self.wrist_kv = side, wrist_kp, wrist_kv
        self.names = [m.joint(j).name for j in range(m.njnt)]
        self.nv, self.nu = m.nv, m.nu
        if not (m.nq == m.nv == m.nu == m.njnt):
            raise ValueError("the hand must have one position servo per single-axis joint")
        # everything below is in joint order, the order of the reference; the model lists its actuators differently
        self.ctrl_of = np.array([next(i for i in range(m.nu) if m.actuator_trnid[i, 0] == j) for j in range(m.njnt)])
        limited = m.actuator_ctrllimited[self.ctrl_of].astype(bool)
        self.lo = np.where(limited, m.actuator_ctrlrange[self.ctrl_of, 0], m.jnt_range[:, 0])
        self.hi = np.where(limited, m.actuator_ctrlrange[self.ctrl_of, 1], m.jnt_range[:, 1])
        self.gain = m.actuator_gainprm[self.ctrl_of, 0].copy()
        self.bias = m.actuator_biasprm[self.ctrl_of, :3].copy()
        self.unit = np.array([POS_UNIT[joint_kind(n)] for n in self.names])
        self.tip_sites = [m.site(f"{side}_finger{k}_tip").id for k in range(1, 6)]
        self.palm = m.body(f"{side}_palm_link").id
        self._A = np.zeros((2 * m.nv, 2 * m.nv)); self._B = np.zeros((2 * m.nv, m.nu))

    def reset(self, q: np.ndarray, v: Optional[np.ndarray] = None) -> None:
        m, d = self.model, self.data
        mj.mj_resetData(m, d)
        d.qpos[:] = q
        d.qvel[:] = 0.0 if v is None else v
        d.ctrl[self.ctrl_of] = q
        mj.mj_forward(m, d)

    def advance(self, u: np.ndarray, linearize: bool = False):
        """One control step under command `u`. With `linearize`, also how the state at its end changes with the
        state at its start (A) and with the command (B), by finite differences through every simulator step."""
        m, d = self.model, self.data
        d.ctrl[self.ctrl_of] = u
        A = B = None
        for _ in range(simenv.DECIMATION):
            if linearize:
                mj.mjd_transitionFD(m, d, FD_EPS, True, self._A, self._B, None, None)
                Bj = self._B[:, self.ctrl_of]
                A, B = (self._A.copy(), Bj) if A is None else (self._A @ A, self._A @ B + Bj)
            mj.mj_step(m, d)
        return A, B

    def state(self) -> np.ndarray:
        return np.concatenate([self.data.qpos, self.data.qvel])

    def rollout(self, U: np.ndarray, q0: np.ndarray, linearize: bool = False):
        """States after each command, from rest at q0: (K, 2 nv). With `linearize`, also A (K, 2nv, 2nv), B (K, 2nv, nu)."""
        K = len(U); n = 2 * self.nv
        X = np.zeros((K, n)); A = np.zeros((K, n, n)) if linearize else None; B = np.zeros((K, n, self.nu)) if linearize else None
        self.reset(q0)
        for k in range(K):
            a, b = self.advance(np.clip(U[k], self.lo, self.hi), linearize)
            if linearize:
                A[k], B[k] = a, b
            X[k] = self.state()
        return (X, A, B) if linearize else X

    def poses(self, Q: np.ndarray):
        """Fingertips (K, 5, 3), palm position (K, 3) and palm rotation (K, 3, 3) of joint positions Q."""
        m, d = self.model, self.data
        tips = np.zeros((len(Q), 5, 3)); pos = np.zeros((len(Q), 3)); rot = np.zeros((len(Q), 3, 3))
        for k, q in enumerate(Q):
            d.qpos[:] = q; mj.mj_kinematics(m, d)
            tips[k] = d.site_xpos[self.tip_sites]; pos[k] = d.xpos[self.palm]; rot[k] = d.xmat[self.palm].reshape(3, 3)
        return tips, pos, rot


def reference_velocity(q_ref: np.ndarray) -> np.ndarray:
    return np.gradient(q_ref, DT, axis=0)


def inverse_dynamics(hand: Hand, q_ref: np.ndarray, v_ref: Optional[np.ndarray] = None) -> np.ndarray:
    """Commands (K, joints) from the servo law turned around. Command k carries the hand from reference step k - 1
    to step k; the first one starts from rest at step 0, which is how the replay starts."""
    m, d = hand.model, hand.data
    v_ref = reference_velocity(q_ref) if v_ref is None else v_ref
    U = np.zeros_like(q_ref)
    q0, v0 = q_ref[0], np.zeros(hand.nv)
    for k in range(len(q_ref)):
        q1, v1 = q_ref[k], v_ref[k]
        q, v = 0.5 * (q0 + q1), 0.5 * (v0 + v1)
        d.qpos[:] = q; d.qvel[:] = v; d.qacc[:] = (v1 - v0) / DT
        mj.mj_inverse(m, d)
        # servo force = gain * u + bias0 + bias1 * q + bias2 * v
        U[k] = (d.qfrc_inverse - hand.bias[:, 0] - hand.bias[:, 1] * q - hand.bias[:, 2] * v) / hand.gain
        q0, v0 = q1, v1
    return np.clip(U, hand.lo, hand.hi)


def box_qp(H: np.ndarray, g: np.ndarray, lo: np.ndarray, hi: np.ndarray, x0: np.ndarray, iters: int = 30):
    """Minimise x.H.x / 2 + g.x inside a box by projected Newton steps (Tassa, Mansard and Todorov, ICRA 2014).
    Returns the minimiser, which coordinates are free, and whether H was positive definite on them."""
    x = np.clip(x0, lo, hi)
    value = lambda y: 0.5 * y @ H @ y + g @ y
    free = np.ones(len(x), bool); f = value(x)
    for _ in range(iters):
        grad = g + H @ x
        free = ~(((x <= lo) & (grad > 0)) | ((x >= hi) & (grad < 0)))
        if not free.any() or np.linalg.norm(grad[free]) < 1e-9 * max(1.0, np.linalg.norm(g)):
            break
        try:
            c = np.linalg.cholesky(H[np.ix_(free, free)])
        except np.linalg.LinAlgError:
            return x, free, False
        step = np.zeros(len(x))
        step[free] = -np.linalg.solve(c.T, np.linalg.solve(c, grad[free]))
        a = 1.0
        while a > 1e-8:
            y = np.clip(x + a * step, lo, hi); fy = value(y)
            if fy <= f + 0.1 * grad @ (y - x):
                break
            a *= 0.6
        if a <= 1e-8 or f - fy < 1e-12 * max(1.0, abs(f)):
            break
        x, f = y, fy
    return x, free, True


@dataclass
class Solve:
    U: np.ndarray                    # (K, joints) commands
    X: np.ndarray                    # (K, 2 joints) the states they reach, contacts off
    cost: list = field(default_factory=list)
    iterations: int = 0
    converged: bool = False


def tracking_cost(hand: Hand, X: np.ndarray, U: np.ndarray, q_ref: np.ndarray, v_ref: np.ndarray,
                  smooth: float = SMOOTH_WEIGHT) -> float:
    nv = hand.nv
    eq = (X[:, :nv] - q_ref) / hand.unit
    ev = (X[:, nv:] - v_ref) * VEL_HORIZON_S / hand.unit
    dd = (U[2:] - 2 * U[1:-1] + U[:-2]) / hand.unit
    return 0.5 * float(np.square(eq).sum() + np.square(ev).sum() + smooth * np.square(dd).sum())


def ilqr(hand: Hand, q_ref: np.ndarray, U0: np.ndarray, v_ref: Optional[np.ndarray] = None, iterations: int = 40,
         smooth: float = SMOOTH_WEIGHT, tol: float = 1e-4, on_iteration: Optional[Callable] = None) -> Solve:
    """Refine commands U0 over the whole trajectory. The state carries the two previous commands, so that the
    second difference of the commands is an ordinary stage cost."""
    v_ref = reference_velocity(q_ref) if v_ref is None else v_ref
    K, nv, nu = len(q_ref), hand.nv, hand.nu
    n = 2 * nv; nz = n + 2 * nu
    lo, hi = hand.lo, hand.hi
    w = np.concatenate([1.0 / hand.unit ** 2, (VEL_HORIZON_S / hand.unit) ** 2])     # tracking weights on [q, v]
    ws = smooth / hand.unit ** 2
    ref = np.concatenate([q_ref, v_ref], 1)
    x_start = np.concatenate([q_ref[0], np.zeros(nv)])
    cost_of = lambda X, U: tracking_cost(hand, X, U, q_ref, v_ref, smooth)

    U = np.clip(U0, lo, hi)
    X, A, B = hand.rollout(U, q_ref[0], linearize=True)
    cost = cost_of(X, U); out = Solve(U=U, X=X, cost=[cost])
    mu = 1e-6
    i1, i2 = slice(n, n + nu), slice(n + nu, nz)
    for it in range(iterations):
        # backward pass over z = [state before command k, command k-1, command k-2]. Stage k pays for the tracking
        # error of the state it starts from and for the second difference that command k closes.
        while True:
            Vz = np.zeros(nz); Vzz = np.zeros((nz, nz))
            Vz[:n] = w * (X[K - 1] - ref[K - 1]); Vzz[np.arange(n), np.arange(n)] = w
            kff = np.zeros((K, nu)); Kfb = np.zeros((K, nu, nz)); ok = True
            for k in range(K - 1, -1, -1):
                Fz = np.zeros((nz, nz)); Fu = np.zeros((nz, nu))
                Fz[:n, :n] = A[k]; Fz[i2, i1] = np.eye(nu)
                Fu[:n] = B[k]; Fu[i1] = np.eye(nu)
                lz = np.zeros(nz); lzz = np.zeros((nz, nz)); lu = np.zeros(nu); luu = np.zeros((nu, nu)); luz = np.zeros((nu, nz))
                if k >= 1:                                            # tracking of the state before command k
                    lz[:n] = w * (X[k - 1] - ref[k - 1]); lzz[np.arange(n), np.arange(n)] = w
                if k >= 2:
                    dd = ws * (U[k] - 2 * U[k - 1] + U[k - 2]); W = np.diag(ws)
                    lu = dd; lz[i1] += -2 * dd; lz[i2] += dd
                    luu = W; luz[:, i1] = -2 * W; luz[:, i2] = W
                    lzz[i1, i1] += 4 * W; lzz[i2, i2] += W; lzz[i1, i2] += -2 * W; lzz[i2, i1] += -2 * W
                Qz = lz + Fz.T @ Vz; Qu = lu + Fu.T @ Vz
                Qzz = lzz + Fz.T @ Vzz @ Fz; Quu = luu + Fu.T @ Vzz @ Fu; Quz = luz + Fu.T @ Vzz @ Fz
                Quu_reg = Quu + mu * np.diag(1.0 / hand.unit ** 2)
                step, free, good = box_qp(Quu_reg, Qu, lo - U[k], hi - U[k], kff[min(k + 1, K - 1)])
                if not good:
                    ok = False; break
                kff[k] = step
                if free.any():
                    Kfb[k][free] = -np.linalg.solve(Quu_reg[np.ix_(free, free)], Quz[free])
                Kk = Kfb[k]
                Vz = Qz + Kk.T @ Quu @ step + Kk.T @ Qu + Quz.T @ step
                Vzz = Qzz + Kk.T @ Quu @ Kk + Kk.T @ Quz + Quz.T @ Kk
                Vzz = 0.5 * (Vzz + Vzz.T)
            if ok:
                break
            mu = max(mu * 10, 1e-6)
            if mu > 1e6:
                return out
        # forward pass with a line search on the true dynamics
        accepted = False
        for alpha in (1.0, 0.5, 0.25, 0.125, 0.06, 0.03, 0.01):
            Un = np.zeros_like(U); Xn = np.zeros_like(X)
            hand.reset(q_ref[0])
            x_old = x_start; x_new = x_start
            for k in range(K):
                dz = np.zeros(nz); dz[:n] = x_new - x_old
                if k >= 1:
                    dz[i1] = Un[k - 1] - U[k - 1]
                if k >= 2:
                    dz[i2] = Un[k - 2] - U[k - 2]
                Un[k] = np.clip(U[k] + alpha * kff[k] + Kfb[k] @ dz, lo, hi)
                hand.advance(Un[k])
                x_old = X[k]; x_new = hand.state(); Xn[k] = x_new
            cn = cost_of(Xn, Un)
            if cn < cost:
                accepted = True
                break
        if not accepted:
            mu = max(mu * 10, 1e-6)
            if mu > 1e6:
                break
            continue
        gain = (cost - cn) / max(cost, 1e-12)
        U, cost = Un, cn
        X, A, B = hand.rollout(U, q_ref[0], linearize=True)
        mu = max(mu / 5, 1e-9)
        out.U, out.X = U, X; out.cost.append(cost); out.iterations = it + 1
        if on_iteration:
            on_iteration(it + 1, cost, alpha)
        if gain < tol:
            out.converged = True
            break
    return out


def tracking_error(hand: Hand, X: np.ndarray, q_ref: np.ndarray) -> dict:
    """How far the hand ends each control step from the kinematic reference: fingertips, palm, joints."""
    Q = X[:, :hand.nv]
    tips, pos, rot = hand.poses(Q); tips_r, pos_r, rot_r = hand.poses(q_ref)
    tip = np.linalg.norm(tips - tips_r, axis=2) * 1000
    palm = np.linalg.norm(pos - pos_r, axis=1) * 1000
    turn = np.degrees(Rot.from_matrix(np.einsum("kij,klj->kil", rot, rot_r)).magnitude())
    finger = [i for i, nm in enumerate(hand.names) if joint_kind(nm) == "finger"]
    r = lambda x: round(float(x), 2)
    return {"fingertip_mm": {"mean": r(tip.mean()), "max": r(tip.max())},
            "palm_mm": {"mean": r(palm.mean()), "max": r(palm.max())},
            "palm_deg": {"mean": r(turn.mean()), "max": r(turn.max())},
            "finger_joint_deg": {"rms": r(np.degrees(np.sqrt(np.square(Q[:, finger] - q_ref[:, finger]).mean())))},
            "steps": int(len(Q))}


def command_report(hand: Hand, U: np.ndarray, q_ref: np.ndarray) -> dict:
    """How far the commands sit from the reference, how rough they are, and how often they sit on a bound."""
    dd = np.abs(U[2:] - 2 * U[1:-1] + U[:-2]) / hand.unit
    off = np.abs(U - q_ref) / hand.unit
    at_bound = (U <= hand.lo + 1e-9) | (U >= hand.hi - 1e-9)
    return {"offset_from_reference_units": {"mean": round(float(off.mean()), 2), "max": round(float(off.max()), 1)},
            "second_difference_units": {"mean": round(float(dd.mean()), 2), "max": round(float(dd.max()), 1)},
            "at_bound_share": round(float(at_bound.mean()), 4),
            "unit": "one unit is %g mm of wrist travel, %g rad of wrist turn or %g rad of finger joint" % (
                POS_UNIT["wrist_t"] * 1000, POS_UNIT["wrist_r"], POS_UNIT["finger"])}


def build(ref: dict, meta: dict, side: str, wrist_kp: float = 1.0, wrist_kv: float = 1.0, iterations: int = 40,
          on_iteration: Optional[Callable] = None) -> dict:
    """The action reference of one kinematic reference, with the error of each stage against it.
    Returns the commands of both stages and a report; `commands` is what to send."""
    hand = Hand(side, meta["hand_base"], wrist_kp, wrist_kv)
    q_ref = np.asarray(ref[f"q_{side}"], float)
    if hand.nv != q_ref.shape[1]:
        raise ValueError(f"the reference has {q_ref.shape[1]} joints, the hand {hand.nv}")
    v_ref = reference_velocity(q_ref)
    U_id = inverse_dynamics(hand, q_ref, v_ref)
    sol = ilqr(hand, q_ref, U_id, v_ref, iterations=iterations, on_iteration=on_iteration)
    stages = {"position_target": np.clip(q_ref, hand.lo, hand.hi), "inverse_dynamics": U_id, "ilqr": sol.U}
    report = {"wrist_servo": {"kp_scale": wrist_kp, "kv_scale": wrist_kv}, "dt": DT,
              "ilqr": {"iterations": sol.iterations, "converged": sol.converged,
                       "cost": [round(c, 2) for c in (sol.cost[0], sol.cost[-1])]},
              "stages": {}}
    for name, U in stages.items():
        X = sol.X if name == "ilqr" else hand.rollout(U, q_ref[0])
        report["stages"][name] = {"tracking": tracking_error(hand, X, q_ref), "commands": command_report(hand, U, q_ref)}
    return {"commands": sol.U, "inverse_dynamics": U_id, "reached": sol.X[:, :hand.nv], "report": report, "joint_names": hand.names}


# ---------------------------------------------------------------------------------------------------------------------
# The study: the same reference, sent to the hand four ways, alone and with the piece.

SETUPS = (
    # id, wrist kp scale, wrist kv scale, stage, what
    ("stiff_wrist", simenv.WRIST_KP_SCALE, simenv.WRIST_KV_SCALE, "position_target",
     "the replay as it ships: the reference as the command, on a wrist servo %g times stiffer than the hand model's" % simenv.WRIST_KP_SCALE),
    ("position_target", 1.0, 1.0, "position_target", "the reference as the command, on the wrist servo of the hand model"),
    ("inverse_dynamics", 1.0, 1.0, "inverse_dynamics", "inverse dynamics, on the wrist servo of the hand model"),
    ("ilqr", 1.0, 1.0, "ilqr", "inverse dynamics, then iLQR, on the wrist servo of the hand model"),
)


WRIST_SWEEP = (1.0, 3.0, 10.0, simenv.WRIST_KP_SCALE)


PAD_FRICTION_CHECK = (0.2, 0.3, 0.5, 0.7, 1.0)


def replay(ref: dict, meta: dict, side: str, commands: Optional[np.ndarray], wrist_kp: float, wrist_kv: float, starts,
           pad_friction: Optional[float] = None) -> dict:
    """The replay with the piece and the table, no policy, from each start. Fingertip friction is the hand model's
    unless `pad_friction` says otherwise."""
    env = simenv.HandObjectEnv(ref, meta, side, commands=commands, wrist_kp=wrist_kp, wrist_kv=wrist_kv)
    hand = Hand(side, meta["hand_base"], wrist_kp, wrist_kv)                 # for the kinematics only
    q_ref = env.q_ref; tips_ref, palm_ref, _ = hand.poses(q_ref)
    touching = env.contact_ref.any(1)
    runs = [simenv.rollout(env, sc=simenv.Scenario(dxy=s, tip_mu=pad_friction), record=True) for s in starts]
    # The hand against its own reference, from the joint positions each step ends on. (The fingertip error of
    # `simenv.rollout` is measured against the piece's start and reads positions one simulator step old.)
    tip, palm = [], []
    for r in runs:
        tips, pos, _ = hand.poses(r["q"][:env.K])
        tip.append(np.linalg.norm(tips - tips_ref, axis=2).mean() * 1000)
        palm.append(np.linalg.norm(pos - palm_ref, axis=1)[touching] * 1000 if touching.any() else np.zeros(1))
    palm = np.concatenate(palm)
    mean = lambda f: round(float(np.mean([f(r) for r in runs])), 3)
    return {"starts": len(runs), "carried": int(sum(r["success"] for r in runs)), "lifted": int(sum(r["lifted"] for r in runs)),
            "fingertip_mm": round(float(np.mean(tip)), 2),
            "palm_mm_while_touching": {"mean": round(float(palm.mean()), 2), "max": round(float(palm.max()), 2)},
            "object_mm_while_held": mean(lambda r: r["object_error_mm"]["mean_while_held"]),
            "object_mm_at_the_end": mean(lambda r: r["object_error_mm"]["final_xy"]), "contact_agreement": mean(lambda r: r["contact_agreement"])}


def study(ref: dict, meta: dict, side: str, iterations: int = 40) -> tuple:
    """(report, arrays): every setup alone and with the piece, and the action reference for the hand model's wrist."""
    import identify
    built = {}
    rows = []
    for name, kp, kv, stage, what in SETUPS:
        if (kp, kv) not in built:
            built[(kp, kv)] = build(ref, meta, side, kp, kv, iterations)
        b = built[(kp, kv)]
        commands = {"position_target": None, "inverse_dynamics": b["inverse_dynamics"], "ilqr": b["commands"]}[stage]
        rows.append({"id": name, "what": what, "wrist_servo": {"kp_scale": kp, "kv_scale": kv},
                     "alone": b["report"]["stages"][stage]["tracking"], "commands": b["report"]["stages"][stage]["commands"],
                     "with_the_piece": replay(ref, meta, side, commands, kp, kv, identify.STARTS)})
    # What decides the outcome with the piece: the same action-reference recipe on wrists between the two above.
    sweep = []
    for kp in WRIST_SWEEP:
        kv = simenv.WRIST_KV_SCALE if kp == simenv.WRIST_KP_SCALE else round(float(np.sqrt(kp)), 2)     # same damping ratio
        if (kp, kv) not in built:
            built[(kp, kv)] = build(ref, meta, side, kp, kv, iterations)
        b = built[(kp, kv)]
        w = replay(ref, meta, side, b["commands"], kp, kv, identify.STARTS)
        sweep.append({"kp_scale": kp, "kv_scale": kv, "alone_fingertip_mm": b["report"]["stages"]["ilqr"]["tracking"]["fingertip_mm"]["mean"],
                      "carried": w["carried"], "starts": w["starts"], "palm_mm_while_touching": w["palm_mm_while_touching"]})
    own = built[(1.0, 1.0)]
    friction = [{"pad_friction": mu, **{k: v for k, v in replay(ref, meta, side, own["commands"], 1.0, 1.0, identify.STARTS, mu).items()
                                        if k in ("carried", "starts", "object_mm_while_held")}} for mu in PAD_FRICTION_CHECK]
    report = {
        "schema": "cyberstudio.action_reference/v1",
        "episode": meta.get("episode"), "hand": side, "steps": int(len(own["commands"])), "step_s": DT, "slow": meta.get("slow"),
        "evidence": "CPU MuJoCo, no policy, one recorded grasp",
        "what": ("The kinematic reference sent to the position servos four ways. `alone` is the hand with contacts off: how "
                 "far it ends each control step from the reference. `with_the_piece` is the replay with the piece and the "
                 "table from %d starts, at the hand model's friction." % len(identify.STARTS)),
        "ilqr": own["report"]["ilqr"],
        "weights": {"position_unit": POS_UNIT, "velocity_horizon_s": VEL_HORIZON_S, "smoothness": SMOOTH_WEIGHT},
        "setups": rows,
        "wrist_stiffness": {"what": "inverse dynamics and iLQR made for each wrist servo, replayed with the piece",
                            "rows": sweep},
        "pad_friction": {"what": "the last setup again at other fingertip frictions; the hand model's is %g" % identify.MODEL_PAD_FRICTION,
                         "rows": friction},
        "limits": [
            "Whether the piece is carried follows the stiffness of the wrist, not how closely the hand tracks: see "
            "`wrist_stiffness`. The action reference is what lets the softer wrist follow the reference at all.",
            "The counts are of 9 starts and move with small changes: see `pad_friction`. A piece this small is carried "
            "or lost on a fraction of a millimetre, and there is no policy to correct it.",
            "One recorded grasp of one small piece. Not a success rate for any other motion or object.",
            "The servo gains of the hand model are placeholders. An action reference holds for the gains it was made for; "
            "on the real hand it needs the measured actuator response.",
            "The action reference is made with contacts off. With the piece in the hand the servos meet forces it does not "
            "know, and nothing corrects for them: there is no policy.",
            "The object's motion in the reference is inferred from touch, not tracked.",
        ],
    }
    arrays = {"commands": own["commands"].astype(np.float32), "inverse_dynamics": own["inverse_dynamics"].astype(np.float32),
              "reached": own["reached"].astype(np.float32), "joint_names": np.array(own["joint_names"])}
    return report, arrays


def reference_at(hand: str, at: float, slow: float, out):
    """Retarget the episode again at another speed. Writes only into `out`, not into the files the Studio serves."""
    import annotate
    import f501
    import retarget
    surface = f501.load_surface(); _, _, touch = f501.load_signals(); words = f501.load_words(); scene = f501.load_scene()
    window = annotate.grasp_window(touch, hand, at)
    doc = annotate.build(words, touch, window)
    rt = retarget.run(surface, doc, scene, annotate.contact_matrix(doc, hand)[:, :5], slow=slow)
    path = out / ("ref_%s%05d_x%g.npz" % (hand[0].upper(), window["grasp_frames"][0], slow))
    retarget.write_reference(rt, scene, path)
    return path


def main() -> None:
    import argparse
    import json
    import time
    from pathlib import Path
    ap = argparse.ArgumentParser(description="The action reference of one kinematic reference, and what it changes in the replay.")
    ap.add_argument("--ref", type=Path, help="a reference written by run.py; default: the newest out/ref_<episode>.npz")
    ap.add_argument("--slow", type=float, help="retarget the episode again at this speed first (1 = the speed of the recording)")
    ap.add_argument("--hand", default="left", choices=("left", "right"))
    ap.add_argument("--at", type=float, default=92.4, help="with --slow: a moment inside the grasp, in recording seconds")
    ap.add_argument("--iterations", type=int, default=40)
    args = ap.parse_args()
    out = Path(__file__).resolve().parent / "out"
    out.mkdir(exist_ok=True)
    if args.slow is not None:
        path = reference_at(args.hand, args.at, args.slow, out)
    else:
        found = sorted(p for p in out.glob("ref_*.npz") if "_x" not in p.stem)
        path = args.ref or (found[-1] if found else None)
        if path is None:
            raise SystemExit("no reference in out/: run run.py first, or pass --slow to retarget the episode here")
    ref = dict(np.load(path, allow_pickle=True)); meta = json.loads(str(ref["meta"]))
    side = meta["contact_hands"][0]
    clock = time.time()
    report, arrays = study(ref, meta, side, args.iterations)
    report["reference"] = path.name; report["seconds"] = round(time.time() - clock, 1)
    stem = path.stem.replace("ref_", "action_", 1)
    np.savez(out / f"{stem}.npz", report=json.dumps(report), **arrays)
    (out / f"{stem}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"{path.name}: {report['steps']} steps of {DT:g} s, slowed x{meta.get('slow')}; iLQR {report['ilqr']['iterations']} iterations, {report['seconds']} s")
    print(f"{'':17s} | alone: fingertip mm   palm mm      palm deg    | with the piece: carried  fingertip mm  palm mm       object mm  contact")
    for r in report["setups"]:
        a, w = r["alone"], r["with_the_piece"]
        print(f"{r['id']:17s} | {a['fingertip_mm']['mean']:7.2f} / {a['fingertip_mm']['max']:5.2f}  {a['palm_mm']['mean']:6.2f} / {a['palm_mm']['max']:5.2f}"
              f"  {a['palm_deg']['mean']:5.2f} / {a['palm_deg']['max']:4.2f} | {w['carried']:>17d} of {w['starts']}  {w['fingertip_mm']:10.2f}"
              f"  {w['palm_mm_while_touching']['mean']:5.2f} / {w['palm_mm_while_touching']['max']:5.2f}  {w['object_mm_while_held']:9.1f}  {w['contact_agreement']:7.3f}")
    print("mean / max. Alone: over the trajectory. With the piece: palm against its reference while the glove reports touch.")
    print("wrist stiffness, action reference made for each: " + ", ".join(
        f"x{s['kp_scale']:g} carries {s['carried']} of {s['starts']}" for s in report["wrist_stiffness"]["rows"]))
    print("fingertip friction, last setup: " + ", ".join(
        f"{s['pad_friction']:g} carries {s['carried']} of {s['starts']}" for s in report["pad_friction"]["rows"]))
    print("Written:", out / f"{stem}.npz", "and .json")


if __name__ == "__main__":
    main()
