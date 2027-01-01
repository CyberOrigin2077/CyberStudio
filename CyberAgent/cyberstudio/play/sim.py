"""
One level in CPU MuJoCo: a floating-wrist CyberDex hand follows the reference, a policy may add a small residual to
every joint target, and the object does whatever the contacts make it do.

The controller, the contact reading and the simulator settings are those of `tools/pipeline/simenv.py`, which is
where the level was made. Here the model comes from one XML file, so nothing outside this package is needed.

Needs numpy and mujoco. Import this module only after `level.require_physics()`.
"""

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

import mujoco as mj
import numpy as np

from .level import Level

SITES = ("thumb", "index", "middle", "ring", "little", "palm")   # what the simulation can tell apart
OBS_SIZE = 18


@dataclass(frozen=True)
class Scenario:
    """What may vary between rollouts. None keeps the value of the level."""
    dxy: Tuple[float, float] = (0.0, 0.0)      # object start offset, metres
    pad_friction: Optional[float] = None       # sliding friction of every geom of the hand
    mass: Optional[float] = None               # object mass, kilograms


class LevelEnv:
    def __init__(self, level: Level) -> None:
        self.level = level
        c, ref = level.doc["control"], level.reference()
        self.side = level.doc["hand"]
        self.q_ref = np.asarray(ref["q"], float)
        self.contact_ref = np.asarray(ref["contact"], bool)
        self.tips_ref = np.asarray(ref["tips"], float)
        self.obj_ref = np.asarray(ref["object"], float)
        self.K = len(self.q_ref)
        self.settle = int(c["settle_steps"])
        self.steps = self.K + self.settle
        self.decimation = int(c["decimation"])
        self.contact_min_n = float(c["contact_min_n"])
        self.mass0 = float(level.doc["object"]["mass_kg"])

        self.model = m = mj.MjModel.from_xml_string(level.model_xml())
        self.data = mj.MjData(m)
        hand_joints = [j for j in range(m.njnt) if m.joint(j).name != "object_free"]
        self.joint_names = [m.joint(j).name for j in hand_joints]
        if self.joint_names != list(c["joints"]):
            raise ValueError("The model of the level and its level.json name different joints.")
        self.hand_qadr = np.array([m.jnt_qposadr[j] for j in hand_joints])
        self.ctrl_of = np.array([next(i for i in range(m.nu) if m.joint(m.actuator_trnid[i, 0]).name == n) for n in self.joint_names])
        scale = c["action_scale"]
        self.scale = np.array([scale["wrist_t"] if n.startswith("wrist_t") else scale["wrist_r"] if n.startswith("wrist_r") else scale["finger"]
                               for n in self.joint_names])
        self.lo, self.hi = m.jnt_range[hand_joints].T
        self.obj_qadr = m.jnt_qposadr[m.joint("object_free").id]
        self.obj_dadr = m.jnt_dofadr[m.joint("object_free").id]
        self.obj_body = m.body("object").id
        self.obj_geoms = frozenset(int(g) for g in np.flatnonzero(m.geom_bodyid == self.obj_body))
        self.pin = m.equality("pin").id
        self.tip_sites = [m.site(f"{self.side}_finger{k}_tip").id for k in range(1, 6)]
        # The bodies of the hand in the order the replay page draws them, and the contact site each geom belongs to.
        self.hand_bodies = [b for b in range(1, m.nbody) if m.body(b).name not in ("object", "holder")]
        self.geom_site = np.full(m.ngeom, -1)
        root = {m.body(f"{self.side}_finger{k}_link1").id: k - 1 for k in range(1, 6)}
        for g in range(m.ngeom):
            b = m.geom_bodyid[g]
            if b == self.obj_body or m.body(b).name == "world":
                continue
            while b > 0 and b not in root:
                b = m.body_parentid[b]
            self.geom_site[g] = root.get(b, 5)                 # anything of the hand that is not a finger counts as palm
        moved = np.linalg.norm(self.obj_ref[:, :3] - self.obj_ref[0, :3], axis=1) > 0.0005
        self.k_unpin = int(np.argmax(moved)) if moved.any() else self.K
        self._inertia0 = m.body_inertia[self.obj_body].copy()
        self._pad_mu0 = m.geom_friction[:, 0].copy()
        self._physics: Optional[tuple] = None
        self.dxy = np.zeros(2)

    # -- one episode -----------------------------------------------------------------------------------------------
    def _place(self, p: np.ndarray) -> None:
        d = self.data
        mj.mj_resetData(self.model, d)
        d.qpos[self.hand_qadr] = self.q_ref[0]
        d.qpos[self.obj_qadr:self.obj_qadr + 3] = p
        d.qpos[self.obj_qadr + 3:self.obj_qadr + 7] = self.obj_ref[0, 3:]
        d.mocap_pos[0] = p
        d.mocap_quat[0] = self.obj_ref[0, 3:]
        d.eq_active[self.pin] = 1

    def reset(self, sc: Scenario = Scenario()) -> None:
        m, d = self.model, self.data
        p = self.obj_ref[0, :3].copy()
        p[:2] += sc.dxy
        mass = self.mass0 if sc.mass is None else float(sc.mass)
        if (mass, sc.pad_friction) != self._physics:
            m.body_mass[self.obj_body] = mass
            m.body_inertia[self.obj_body] = self._inertia0 * (mass / self.mass0)
            hand = self.geom_site >= 0
            m.geom_friction[hand, 0] = self._pad_mu0[hand] if sc.pad_friction is None else float(sc.pad_friction)
            # The solver scales constraints by inverse weights computed from the masses, so they are computed again;
            # without this a piece of another mass blows up the moment the pin comes off.
            mj.mj_setConst(m, d)
            self._physics = (mass, sc.pad_friction)
        self._place(p)
        d.ctrl[self.ctrl_of] = self.q_ref[0]
        mj.mj_forward(m, d)
        self.dxy = np.array(sc.dxy, float)

    def contacts(self):
        """(6,) contact flag and (6,) normal force in newtons between the object and each site of the hand."""
        m, d = self.model, self.data
        force = np.zeros(6)
        buf = np.zeros(6)
        for i in range(d.ncon):
            c = d.contact[i]
            if c.geom1 in self.obj_geoms:
                s = self.geom_site[c.geom2]
            elif c.geom2 in self.obj_geoms:
                s = self.geom_site[c.geom1]
            else:
                continue
            if s < 0:
                continue
            mj.mj_contactForce(m, d, i, buf)
            force[s] += max(buf[0], 0.0)
        return force > self.contact_min_n, force

    def step(self, k: int, action: Optional[np.ndarray] = None):
        """Advance one control step toward reference step k (clamped to the last one), with an optional residual."""
        m, d = self.model, self.data
        target = self.q_ref[min(k, self.K - 1)].copy()
        if action is not None:
            target += self.scale * np.clip(action, -1.0, 1.0)
        d.ctrl[self.ctrl_of] = np.clip(target, self.lo, self.hi)
        if k >= self.k_unpin:
            d.eq_active[self.pin] = 0
        on = np.zeros(6, bool)
        force = np.zeros(6)
        for _ in range(self.decimation):
            mj.mj_step(m, d)
            c, f = self.contacts()
            on |= c
            force = np.maximum(force, f)
        return on, force

    def object_pose(self) -> np.ndarray:
        return self.data.qpos[self.obj_qadr:self.obj_qadr + 7].copy()

    def object_speed(self) -> float:
        return float(np.linalg.norm(self.data.qvel[self.obj_dadr:self.obj_dadr + 3]))

    def tips(self) -> np.ndarray:
        return self.data.site_xpos[self.tip_sites].copy()

    def ref_object(self, k: int) -> np.ndarray:
        p = self.obj_ref[min(k, self.K - 1)].copy()
        p[:2] += self.dxy
        return p

    def observe(self, k: int, sim_contact: np.ndarray) -> np.ndarray:
        """What a policy sees at step k. The layout is in level.json under `observation`."""
        kk = min(k, self.K - 1)
        ref_c = self.contact_ref[kk].astype(float) if k < self.K else np.zeros(5)
        miss = ref_c - sim_contact[:5].astype(float)
        err = (self.ref_object(kk)[:3] - self.object_pose()[:3]) / 0.02
        phase = k / self.steps
        clock = np.exp(-((phase - np.array([0.125, 0.375, 0.625, 0.875])) / 0.18) ** 2)
        return np.concatenate([[1.0], ref_c, miss, np.clip(err, -3, 3), clock])

    def _contact_detail(self):
        """Per site: where the object presses on the hand, and the normal force on the hand, for the replay page."""
        m, d = self.model, self.data
        at = np.zeros((6, 3))
        push = np.zeros((6, 3))
        total = np.zeros(6)
        buf = np.zeros(6)
        for i in range(d.ncon):
            c = d.contact[i]
            if c.geom1 in self.obj_geoms:
                s, sign = self.geom_site[c.geom2], 1.0
            elif c.geom2 in self.obj_geoms:
                s, sign = self.geom_site[c.geom1], -1.0
            else:
                continue
            if s < 0:
                continue
            mj.mj_contactForce(m, d, i, buf)
            fn = max(buf[0], 0.0)
            at[s] += fn * np.asarray(c.pos)
            push[s] += fn * sign * np.asarray(c.frame[:3])
            total[s] += fn
        hit = total > self.contact_min_n
        at[hit] /= total[hit, None]
        at[~hit] = 0.0
        push[~hit] = 0.0
        return at, push


def _turn(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The angle in radians between two orientations, row by row. Both are quaternions, w first."""
    dot = np.abs(np.sum(a * b, axis=1)) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))
    return 2.0 * np.arccos(np.clip(dot, 0.0, 1.0))


Policy = Callable[[np.ndarray], np.ndarray]


def rollout(env: LevelEnv, policy: Optional[Policy] = None, sc: Scenario = Scenario(), record: bool = False) -> Dict[str, Any]:
    """Play the reference once. `policy(observation) -> action` adds a residual; None follows the reference as it is.

    The result holds what happened, not a verdict: `run.judge` turns it into the checks of the level."""
    env.reset(sc)
    K, n = env.K, env.steps
    contact = np.zeros((n, 6), bool)
    force = np.zeros((n, 6))
    obj = np.zeros((n, 7))
    obj_err = np.zeros(n)
    tip_err = np.zeros(n)
    nb = len(env.hand_bodies)
    pose = np.zeros((n, nb, 7)) if record else None
    at = np.zeros((n, 6, 3)) if record else None
    push = np.zeros((n, 6, 3)) if record else None
    act_cost = 0.0
    sim_c = np.zeros(6, bool)
    for k in range(n):
        kk = min(k, K - 1)
        action = None
        if policy is not None:
            action = np.asarray(policy(env.observe(k, sim_c)), float)
            if action.shape != (len(env.joint_names),) or not np.isfinite(action).all():
                raise ValueError(f"A policy must return {len(env.joint_names)} finite numbers; got shape {action.shape}.")
            act_cost += float(np.mean(np.square(np.clip(action, -1.0, 1.0))))
        sim_c, f = env.step(k, action)
        contact[k], force[k] = sim_c, f
        obj[k] = env.object_pose()
        obj_err[k] = np.linalg.norm(obj[k, :3] - env.ref_object(kk)[:3])
        shift = np.r_[env.dxy, 0.0]
        tip_err[k] = np.linalg.norm(env.tips() - (env.tips_ref[kk] + shift), axis=1).mean()
        if record:
            pose[k, :, :3] = env.data.xpos[env.hand_bodies]
            pose[k, :, 3:] = env.data.xquat[env.hand_bodies]
            at[k], push[k] = env._contact_detail()
    ref_c = np.zeros((n, 5), bool)
    ref_c[:K] = env.contact_ref
    held = ref_c[:K].any(1)
    z0 = float(env.obj_ref[0, 2])
    lift_ref = float(env.obj_ref[:, 2].max() - z0)
    k_rel = int(np.flatnonzero(held)[-1]) if held.any() else K - 1
    agree = contact[:, :5] == ref_c
    turn = _turn(obj[:K, 3:], env.obj_ref[:K, 3:])
    out: Dict[str, Any] = {
        "turn_max_while_held_rad": float(turn[held].max()) if held.any() else 0.0,
        "lift_m": float((obj[:K, 2][held] - z0).max()) if held.any() else 0.0,
        "lift_ref_m": lift_ref,
        "error_at_release_m": float(obj_err[k_rel]),
        "error_max_while_held_m": float(obj_err[:K][held].max()) if held.any() else 0.0,
        "error_mean_while_held_m": float(obj_err[:K][held].mean()) if held.any() else 0.0,
        "final_xy_m": float(np.linalg.norm(obj[-1, :2] - env.ref_object(K - 1)[:2])),
        "final_speed_m_s": env.object_speed(),
        "tip_error_m": float(tip_err[:K].mean()),
        "contact_agreement": float(agree.mean()),
        "action_cost": act_cost / n,
        "peak_force_n": [float(x) for x in force.max(0)],
        "reward": float(np.mean(np.exp(-(obj_err / 0.03) ** 2) + 0.5 * np.exp(-(tip_err / 0.03) ** 2) + 0.5 * agree.mean(1)) - 0.05 * act_cost / n),
    }
    if record:
        out["record"] = {"pose": pose, "object": obj, "contact_point": at, "contact_force": push, "contact": contact,
                         "force": force, "object_error": obj_err}
    return out
