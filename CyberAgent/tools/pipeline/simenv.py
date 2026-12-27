"""
The physics side of the chain: one floating-wrist CyberDex hand, the object and its supports, in CPU MuJoCo.

The controller is the CyberMimic one: joint position servos follow the reference, and a policy may add a small
residual to each target. Contact is read per finger and for the palm, with the same site names the glove
annotation uses, so recorded touch and simulated contact can be compared frame by frame.

Simulator settings (5 ms step, 4 steps per action, elliptic cones, stiffened finger and wrist servos) are the ones
of `CyberMimic/src/dex_supermimic/tasks/ego/spray.py`.
"""

from __future__ import annotations

import sys
import warnings
from dataclasses import dataclass
from typing import Dict, Optional

import mujoco as mj
import numpy as np

import f501
from retarget import CYBERMIMIC_SRC, cyberdex_spec

SITES = f501.FINGERS + ("palm",)                 # what the simulation can tell apart; the glove's six palm sites map to "palm"
DECIMATION = 4
TIMESTEP = 0.005
SETTLE_S = 0.8                                   # the hand holds its last target this long after the reference ends
ACTION_SCALE = {"wrist_t": 0.005, "wrist_r": 0.03, "finger": 0.3}
OBJECT_MASS, OBJECT_MU = 0.05, 0.8               # assumed: the piece was not weighed and its friction was not measured
CONTACT_MIN_N = 0.02                             # a touch lighter than this is not counted as contact
WRIST_KP_SCALE, WRIST_KV_SCALE = 30.0, 5.0       # the wrist servo of the replay: stiff enough to reach a plain position target


def hand_spec(side: str, hand_base, wrist_kp: float = WRIST_KP_SCALE, wrist_kv: float = WRIST_KV_SCALE):
    """The floating hand with the servo gains the replay runs on. `wrist_kp=1, wrist_kv=1` keeps the wrist servo of
    the hand model, which lags a plain position target and needs an action reference to follow it."""
    if str(CYBERMIMIC_SRC) not in sys.path:
        sys.path.insert(0, str(CYBERMIMIC_SRC))
    from dex_supermimic.assets import cyberdex as cdx
    spec = cyberdex_spec(side)
    spec.body("wrist_base").pos = hand_base
    cdx._scale_finger_servos(spec, cdx.LEFT_CLAMP_KP_SCALE, cdx.LEFT_CLAMP_FORCE_SCALE)
    for a in spec.actuators:                                         # the stiff wrist is the one of spray.py
        if a.name.startswith("wrist_"):
            a.gainprm[0] *= wrist_kp; a.biasprm[1] *= wrist_kp; a.biasprm[2] *= wrist_kv
            a.forcerange = [a.forcerange[0] * wrist_kp, a.forcerange[1] * wrist_kp]
    spec.option.timestep = TIMESTEP
    spec.option.integrator = mj.mjtIntegrator.mjINT_IMPLICITFAST     # mjlab's default; the stiff servos diverge under Euler
    return spec


@dataclass
class Scenario:
    """What may vary between rollouts."""
    dxy: tuple = (0.0, 0.0)      # object start offset, metres
    mass: float = OBJECT_MASS
    mu: float = OBJECT_MU
    tip_mu: Optional[float] = None   # sliding friction of every hand geom; None keeps the hand model's values


class HandObjectEnv:
    def __init__(self, ref: Dict[str, np.ndarray], meta: dict, side: str, commands: Optional[np.ndarray] = None,
                 wrist_kp: float = WRIST_KP_SCALE, wrist_kv: float = WRIST_KV_SCALE) -> None:
        """`commands` is an action reference, (K, joints): what to send the servos at each step so that the hand
        reaches the reference. Without it the reference itself is sent. It holds for the wrist gains it was made for."""
        self.side, self.ref, self.meta = side, ref, meta
        c = side[0]
        self.q_ref = np.asarray(ref[f"q_{side}"], float)
        self.commands = self.q_ref if commands is None else np.asarray(commands, float)
        if self.commands.shape != self.q_ref.shape:
            raise ValueError(f"commands are {self.commands.shape}, the reference is {self.q_ref.shape}")
        self.contact_ref = np.asarray(ref[f"contact_{c}"], bool)
        self.tips_ref = np.asarray(ref[f"tips_{c}"], float)
        self.obj_ref = np.asarray(ref["obj_pose"], float)
        self.K = len(self.q_ref)
        self.settle = int(round(SETTLE_S / (TIMESTEP * DECIMATION)))

        spec = hand_spec(side, meta["hand_base"], wrist_kp, wrist_kv)
        verts = np.asarray(meta["object_vertices"], float)
        p0 = self.obj_ref[0, :3]; table = float(meta["table_top_z"])
        spec.add_mesh(name="object_mesh", uservert=verts.ravel().tolist())
        body = spec.worldbody.add_body(name="object", pos=p0.tolist(), quat=self.obj_ref[0, 3:].tolist())
        body.add_freejoint(name="object_free")
        body.add_geom(name="object", type=mj.mjtGeom.mjGEOM_MESH, meshname="object_mesh", mass=OBJECT_MASS,
                      friction=[OBJECT_MU, 0.005, 0.0001], condim=4, rgba=[0.95, 0.62, 0.72, 1.0])
        spec.worldbody.add_geom(name="table", type=mj.mjtGeom.mjGEOM_BOX, size=[0.6, 0.6, 0.02], pos=[p0[0], p0[1], table - 0.02],
                                friction=[OBJECT_MU, 0.005, 0.0001], rgba=[0.2, 0.27, 0.24, 1.0])
        # The piece starts propped inside a gift box that is not simulated. It is pinned where it rests until the step
        # at which the recording shows it leaving the box; from then on only the fingers and gravity act on it.
        holder = spec.worldbody.add_body(name="holder", mocap=True, pos=p0.tolist(), quat=self.obj_ref[0, 3:].tolist())
        pin = spec.add_equality(name="pin", type=mj.mjtEq.mjEQ_WELD, objtype=mj.mjtObj.mjOBJ_BODY)
        pin.name1, pin.name2 = "object", "holder"
        pin.data[:11] = [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1]             # the two frames coincide
        moved = np.linalg.norm(self.obj_ref[:, :3] - p0, axis=1) > 0.0005
        self.k_unpin = int(np.argmax(moved)) if moved.any() else self.K
        spec.option.iterations, spec.option.ls_iterations = 10, 20
        spec.option.impratio = 10; spec.option.cone = mj.mjtCone.mjCONE_ELLIPTIC
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model = spec.compile()
        self.spec = spec                                             # level.py writes the scene out from it
        m = self.model; self.data = mj.MjData(m)

        self.hand_qadr = np.array([m.jnt_qposadr[j] for j in range(m.njnt) if m.joint(j).name != "object_free"])
        self.hand_dadr = np.array([m.jnt_dofadr[j] for j in range(m.njnt) if m.joint(j).name != "object_free"])
        names = [m.joint(j).name for j in range(m.njnt) if m.joint(j).name != "object_free"]
        self.joint_names = names
        # ctrl index for every reference joint, and the residual scale of each
        self.ctrl_of = np.array([next(i for i in range(m.nu) if m.joint(m.actuator_trnid[i, 0]).name == n) for n in names])
        self.scale = np.array([ACTION_SCALE["wrist_t"] if n.startswith("wrist_t") else ACTION_SCALE["wrist_r"] if n.startswith("wrist_r")
                               else ACTION_SCALE["finger"] for n in names])
        self.lo, self.hi = m.jnt_range[[m.joint(n).id for n in names]].T
        self.obj_qadr = m.jnt_qposadr[m.joint("object_free").id]; self.obj_body = m.body("object").id
        self.obj_geom = m.geom("object").id
        self.pin = m.equality("pin").id
        self.tip_sites = [m.site(f"{side}_finger{k}_tip").id for k in range(1, 6)]
        # which contact site each hand geom belongs to
        self.geom_site = np.full(m.ngeom, -1)
        root = {m.body(f"{side}_finger{k}_link1").id: k - 1 for k in range(1, 6)}
        for g in range(m.ngeom):
            b = m.geom_bodyid[g]
            if b == self.obj_body or m.body(b).name == "world":
                continue
            while b > 0 and b not in root:
                b = m.body_parentid[b]
            self.geom_site[g] = root.get(b, 5)                        # anything of the hand that is not a finger counts as palm
        self._force = np.zeros(6)

    # -- one episode -----------------------------------------------------------------------------------------------
    def reset(self, sc: Scenario = Scenario()) -> None:
        m, d = self.model, self.data
        mj.mj_resetData(m, d)
        d.qpos[self.hand_qadr] = self.q_ref[0]
        p = self.obj_ref[0, :3].copy(); p[:2] += sc.dxy
        d.qpos[self.obj_qadr:self.obj_qadr + 3] = p; d.qpos[self.obj_qadr + 3:self.obj_qadr + 7] = self.obj_ref[0, 3:]
        d.mocap_pos[0] = p; d.mocap_quat[0] = self.obj_ref[0, 3:]
        d.eq_active[self.pin] = 1
        if not hasattr(self, "_inertia0"):
            self._inertia0 = m.body_inertia[self.obj_body].copy()
            self._tip_mu0 = m.geom_friction[:, 0].copy()
        if (sc.mass, sc.mu, sc.tip_mu) != getattr(self, "_physics", None):
            m.body_mass[self.obj_body] = sc.mass
            m.body_inertia[self.obj_body] = self._inertia0 * (sc.mass / OBJECT_MASS)
            m.geom_friction[self.obj_geom, 0] = sc.mu
            hand = self.geom_site >= 0
            m.geom_friction[hand, 0] = self._tip_mu0[hand] if sc.tip_mu is None else sc.tip_mu
            # The solver scales constraints by the inverse weights computed from the masses, so they are computed
            # again; without this a piece of another mass blows up the moment the pin comes off.
            mj.mj_setConst(m, d)
            mj.mj_resetData(m, d)
            d.qpos[self.hand_qadr] = self.q_ref[0]
            d.qpos[self.obj_qadr:self.obj_qadr + 3] = p; d.qpos[self.obj_qadr + 3:self.obj_qadr + 7] = self.obj_ref[0, 3:]
            d.mocap_pos[0] = p; d.mocap_quat[0] = self.obj_ref[0, 3:]
            d.eq_active[self.pin] = 1
            self._physics = (sc.mass, sc.mu, sc.tip_mu)
        d.ctrl[self.ctrl_of] = self.q_ref[0]
        mj.mj_forward(m, d)
        self.dxy = np.array(sc.dxy)

    def contacts(self):
        """(6,) contact flag and (6,) normal force in newtons between the object and each site of the hand."""
        m, d = self.model, self.data
        force = np.zeros(6); buf = np.zeros(6)
        for i in range(d.ncon):
            c = d.contact[i]
            if c.geom1 == self.obj_geom:
                s = self.geom_site[c.geom2]
            elif c.geom2 == self.obj_geom:
                s = self.geom_site[c.geom1]
            else:
                continue
            if s < 0:
                continue
            mj.mj_contactForce(m, d, i, buf)
            force[s] += max(buf[0], 0.0)
        return force > CONTACT_MIN_N, force

    def step(self, k: int, action: Optional[np.ndarray] = None, hold: bool = False):
        """Advance one control step toward reference step k (clamped to the last one), with an optional residual.
        `hold` asks for the pose of step k and no motion: a command carries the push that keeps the hand moving,
        so a hand that is to stay where it is gets the reference pose itself. The same holds past the last step."""
        m, d = self.model, self.data
        target = (self.q_ref[min(k, self.K - 1)] if hold or k >= self.K else self.commands[k]).copy()
        if action is not None:
            target += self.scale * np.clip(action, -1.0, 1.0)
        d.ctrl[self.ctrl_of] = np.clip(target, self.lo, self.hi)
        if k >= self.k_unpin:
            d.eq_active[self.pin] = 0
        on = np.zeros(6, bool); force = np.zeros(6)
        for _ in range(DECIMATION):
            mj.mj_step(m, d)
            c, f = self.contacts(); on |= c; force = np.maximum(force, f)
        return on, force

    def object_pose(self) -> np.ndarray:
        return self.data.qpos[self.obj_qadr:self.obj_qadr + 7].copy()

    def tips(self) -> np.ndarray:
        return self.data.site_xpos[self.tip_sites].copy()

    def hand_q(self) -> np.ndarray:
        return self.data.qpos[self.hand_qadr].copy()

    def ref_object(self, k: int) -> np.ndarray:
        p = self.obj_ref[min(k, self.K - 1)].copy(); p[:2] += self.dxy
        return p


def rollout(env: HandObjectEnv, policy=None, sc: Scenario = Scenario(), record: bool = False) -> dict:
    """Play the reference once. `policy(obs) -> residual action` or None for zero residual."""
    env.reset(sc)
    K, n = env.K, env.K + env.settle
    contact = np.zeros((n, 6), bool); force = np.zeros((n, 6)); obj = np.zeros((n, 7)); obj_err = np.zeros(n); tip_err = np.zeros(n)
    q = np.zeros((n, len(env.hand_qadr))) if record else None
    act_cost = 0.0; sim_c = np.zeros(6, bool)
    for k in range(n):
        kk = min(k, K - 1)
        action = None
        if policy is not None:
            action = policy(observe(env, k, sim_c))
            act_cost += float(np.mean(np.square(action)))
        sim_c, f = env.step(k, action)
        contact[k], force[k] = sim_c, f
        obj[k] = env.object_pose()
        obj_err[k] = np.linalg.norm(obj[k, :3] - env.ref_object(kk)[:3])
        shift = np.r_[env.dxy, 0.0]
        tip_err[k] = np.linalg.norm(env.tips() - (env.tips_ref[kk] + shift), axis=1).mean()
        if record:
            q[k] = env.hand_q()
    ref_c = np.zeros((n, 5), bool); ref_c[:K] = env.contact_ref
    held = ref_c[:K].any(1)
    z0 = env.obj_ref[0, 2]; lift_ref = env.obj_ref[:, 2].max() - z0
    k_rel = int(np.flatnonzero(held)[-1]) if held.any() else K - 1
    lifted = bool((obj[:K, 2][held] - z0).max() >= 0.5 * lift_ref) if held.any() else False
    carried = bool(obj_err[k_rel] <= 0.03)
    placed = bool(np.linalg.norm(obj[-1, :2] - env.ref_object(K - 1)[:2]) <= 0.04)
    agree = (contact[:, :5] == ref_c)
    out = {
        "success": lifted and carried and placed, "lifted": lifted, "carried": carried, "placed": placed,
        "object_error_mm": {"mean_while_held": float(obj_err[:K][held].mean() * 1000) if held.any() else 0.0,
                            "at_release": float(obj_err[k_rel] * 1000), "final_xy": float(np.linalg.norm(obj[-1, :2] - env.ref_object(K - 1)[:2]) * 1000)},
        "tip_error_mm": float(tip_err[:K].mean() * 1000),
        "contact_agreement": float(agree.mean()),
        "contact_agreement_per_finger": agree.mean(0).tolist(),
        "action_cost": act_cost / n,
        "reward": float(np.mean(np.exp(-(obj_err / 0.03) ** 2) + 0.5 * np.exp(-(tip_err / 0.03) ** 2) + 0.5 * agree.mean(1))
                        - 0.05 * act_cost / n),
        "peak_force_n": force.max(0).tolist(),
    }
    if record:
        out.update({"contact": contact, "force": force, "object": obj, "q": q, "ref_contact": ref_c, "object_err": obj_err})
    return out


def hold_test(env: HandObjectEnv, freeze_step: int, steps: int = 150, sc: Scenario = Scenario()) -> dict:
    """Stop the reference at `freeze_step`, a step at which every planned pad is pressing, let go of the pin and
    wait. Tells a grasp that cannot hold the piece at all from one that loses it only once the hand moves."""
    env.reset(sc)
    p0 = None
    for k in range(freeze_step + steps):
        _, force = env.step(min(k, freeze_step), hold=k >= freeze_step)
        if k >= freeze_step:
            env.data.eq_active[env.pin] = 0
            if p0 is None:
                p0 = env.object_pose()[:3]
    drift = float(np.linalg.norm(env.object_pose()[:3] - p0))
    return {"held": bool(drift < 0.01), "drift_mm": round(drift * 1000, 1), "seconds": round(steps * TIMESTEP * DECIMATION, 2),
            "force_n": {name: round(float(f), 2) for name, f in zip(SITES, force) if f > CONTACT_MIN_N},
            "what": "reference stopped at the last step before the lift, pin released, hand kept still"}


def render_video(env: HandObjectEnv, target, size=(640, 480), fps: int = 50, sc: Scenario = Scenario()) -> bool:
    """The zero-residual replay as a video, one frame per control step. False when no renderer or encoder is available.
    Contact points and contact forces are drawn, so the picture shows what the contact rows report."""
    import shutil
    import subprocess
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        renderer = mj.Renderer(env.model, size[1], size[0])
    except Exception:
        return False
    vis = env.model.vis
    vis.headlight.ambient[:], vis.headlight.diffuse[:], vis.headlight.specular[:] = 0.42, 0.78, 0.18
    vis.map.force = 0.006                                   # metres of arrow per newton
    vis.scale.contactwidth, vis.scale.contactheight, vis.scale.forcewidth = 0.012, 0.002, 0.004
    vis.rgba.contactforce[:] = [0.0, 0.78, 0.32, 1.0]
    vis.rgba.contactpoint[:] = [0.41, 0.93, 0.67, 1.0]
    option = mj.MjvOption()
    option.flags[mj.mjtVisFlag.mjVIS_CONTACTPOINT] = True
    option.flags[mj.mjtVisFlag.mjVIS_CONTACTFORCE] = True
    cam = mj.MjvCamera()
    cam.distance, cam.azimuth, cam.elevation = 0.36, 128.0, -20.0
    proc = subprocess.Popen([ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}",
                             "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p",
                             "-movflags", "+faststart", str(target)], stdin=subprocess.PIPE)
    env.reset(sc)
    look = None
    for k in range(env.K):
        env.step(k)
        # Keep the fingertips and the piece in view; the piece stays behind when the grasp fails.
        want = 0.5 * (env.tips().mean(axis=0) + env.object_pose()[:3]) + [0.0, 0.0, 0.025]
        look = want if look is None else 0.92 * look + 0.08 * want
        cam.lookat[:] = look
        renderer.update_scene(env.data, cam, scene_option=option)
        proc.stdin.write(renderer.render().tobytes())
    proc.stdin.close()
    return proc.wait() == 0

N_FEATURES = 18


def observe(env: HandObjectEnv, k: int, sim_contact: np.ndarray) -> np.ndarray:
    """What the residual policy sees: the glove's contact plan, where simulated contact disagrees with it,
    how far the object is from where it should be, and a coarse clock."""
    kk = min(k, env.K - 1)
    ref_c = env.contact_ref[kk].astype(float) if k < env.K else np.zeros(5)
    miss = ref_c - sim_contact[:5].astype(float)
    err = (env.ref_object(kk)[:3] - env.object_pose()[:3]) / 0.02
    phase = k / (env.K + env.settle)
    clock = np.exp(-((phase - np.array([0.125, 0.375, 0.625, 0.875])) / 0.18) ** 2)
    return np.concatenate([[1.0], ref_c, miss, np.clip(err, -3, 3), clock])
