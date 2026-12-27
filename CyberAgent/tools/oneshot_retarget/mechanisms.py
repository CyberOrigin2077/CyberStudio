"""Independently replay the switch, seating and four-body assembly mechanisms.

Initialize the fingers once. The only inputs at subsequent integration steps
are the commanded forearm motion and saved actuator controls.
"""

import re

import mujoco as mj
import numpy as np

from . import stack_guard as guard
from .common import require

STACK_NAMES = ("box0", "box1", "box2", "lid")


class StackSensor:
    """Measure one real post-mj_step sample without changing model or data.

    Force components are signed world-Z forces on the target body. Full hand
    normal loads retain the original object-to-hand scope; self and opposite
    hand contacts remain covered by the unchanged native collision checks.
    """

    def __init__(self, model, names):
        require(tuple(names) == STACK_NAMES, "Expected the complete four-body stack")
        self.roots = np.array([model.body(name).id for name in names], int)
        joints = model.body_jntadr[self.roots]
        require(
            np.all(model.body_jntnum[self.roots] == 1)
            and np.all(model.jnt_type[joints] == mj.mjtJoint.mjJNT_FREE),
            "Four separate passive free roots required",
        )
        self.q = model.jnt_qposadr[joints, None] + np.arange(7)
        self.v = model.jnt_dofadr[joints, None] + np.arange(6)
        self.owner = tree_owner(model, self.roots)[model.geom_bodyid]
        self.hand = np.full(model.ngeom, -1, int)
        self.forbidden = np.zeros(model.ngeom, bool)
        for geom in np.flatnonzero(model.geom_contype == 4):
            body = int(model.geom_bodyid[geom])
            name = model.body(body).name or ""
            require(name.startswith(("left_", "right_")), "Unknown stack hand")
            self.hand[geom] = int(name.startswith("right_"))
            label = (name + " " + (model.geom(int(geom)).name or "")).lower()
            self.forbidden[geom] = "forearm" in label or "wrist" in label
        fingers = model.actuator_trnid[:, 0].astype(int)
        self.fq = model.jnt_qposadr[fingers]
        self.limits = model.jnt_range[fingers]
        self.limited = model.jnt_limited[fingers].astype(bool)

    def sample(self, model, data):
        """Call exactly after an actual integration tick; no cached loads enter."""
        normal = np.zeros((2, 4))
        vertical = np.zeros((2, 4))
        between = np.zeros((4, 4))
        environment = np.zeros(4)
        hand_peak = np.zeros(2)
        bad = np.zeros(2)
        hand_environment = np.zeros(2)
        wrench = np.zeros(6)
        for ci, contact in enumerate(data.contact):
            a, b = map(int, contact.geom)
            ka, kb = int(self.owner[a]), int(self.owner[b])
            ha, hb = int(self.hand[a]), int(self.hand[b])
            mj.mj_contactForce(model, data, ci, wrench)
            amount = max(0.0, float(wrench[0]))
            world_z = float(wrench[:3] @ contact.frame.reshape(3, 3)[:, 2])
            if ka >= 0 and kb >= 0:
                if ka != kb:
                    between[ka, kb] += world_z
                    between[kb, ka] -= world_z
                continue
            if ka >= 0 or kb >= 0:
                k, other, force = (ka, b, -world_z) if ka >= 0 else (kb, a, world_z)
                h = int(self.hand[other])
                if h >= 0:
                    normal[h, k] += amount
                    vertical[h, k] += force
                    hand_peak[h] += amount
                    if self.forbidden[other]:
                        bad[h] += amount
                elif model.geom_contype[other] == 2:
                    environment[k] += force
                continue
            # Environmental hand loads are forbidden independently of anatomy.
            if ha >= 0 and model.geom_contype[b] == 2:
                hand_environment[ha] += amount
                bad[ha] += amount
            elif hb >= 0 and model.geom_contype[a] == 2:
                hand_environment[hb] += amount
                bad[hb] += amount
        overstep = 0.0
        if self.limited.any():
            q = data.qpos[self.fq][self.limited]
            limits = self.limits[self.limited]
            overstep = float(
                np.degrees(
                    np.maximum(0, np.maximum(limits[:, 0] - q, q - limits[:, 1])).max()
                )
            )
        return dict(
            poses=data.qpos[self.q].copy(),
            linearVelocityMps=data.qvel[self.v[:, :3]].copy(),
            angularVelocityRadps=data.qvel[self.v[:, 3:]].copy(),
            handObjectNormalN=normal,
            handObjectVerticalN=vertical,
            objectObjectVerticalN=between,
            supportVerticalN=environment,
            peakHandNormalN=hand_peak,
            peakHandForbiddenNormalN=bad,
            handEnvironmentNormalN=hand_environment,
            overlapMm=float(max(0, -data.contact.dist.min() * 1000))
            if data.ncon
            else 0.0,
            jointOverstepDeg=overstep,
        )


def stack_evidence(model, c, controls, reference_qpos, plan_frames):
    """Independently integrate every tick to derive the four-body task evidence."""
    sensor = StackSensor(model, c["names"])
    stride = int(controls["stride"])
    n = int(c["n"])
    _check_stack_registration(model, sensor, c["stackRegistration"])
    reference_qpos = np.asarray(reference_qpos)
    require(
        reference_qpos.shape == (n * stride, model.nq),
        "Full post-step stack reference required",
    )
    data = mj.MjData(model)
    data.qpos[model.jnt_qposadr[model.actuator_trnid[:, 0]]] = controls["initial"]
    joints = np.array(
        [model.joint(side + "_base_free").id for side in ("left", "right")]
    )
    wq = model.jnt_qposadr[joints, None] + np.arange(7)
    wv = model.jnt_dofadr[joints, None] + np.arange(6)
    actual = np.zeros_like(reference_qpos)
    frames, ticks = [], []
    handoff = int(c["stackRegistration"]["phases"]["transferHands"][0])
    for step in range(n * stride):
        data.qpos[wq] = controls["wrist"][step]
        data.qvel[wv] = controls["velocity"][step]
        data.ctrl[:] = controls["ctrl"][step]
        mj.mj_step(model, data)
        actual[step] = data.qpos
        ticks.append(sensor.sample(model, data))
        if (step + 1) % stride == 0:
            frame = step // stride
            frames.append(
                guard.aggregate_samples(
                    ticks, allowed_root=0 if plan_frames[frame] < handoff else 2
                )
            )
            ticks = []
    signals = {key: np.asarray([row[key] for row in frames]) for key in frames[0]}
    return guard.verify_replay(
        c,
        signals,
        np.asarray(plan_frames, int),
        reference_qpos=reference_qpos,
        replayed_qpos=actual,
        stride=stride,
    )


def _check_stack_registration(model, sensor, registration):
    require(
        np.allclose(
            registration["bodyMassKg"],
            model.body_subtreemass[sensor.roots],
            rtol=0,
            atol=1e-12,
        ),
        "Stack mass metadata differs from the actual model",
    )
    gravity = np.asarray(registration["gravityMps2"], float)
    require(
        np.allclose(gravity, model.opt.gravity, rtol=0, atol=1e-12)
        if gravity.shape == (3,)
        else gravity.shape == ()
        and abs(abs(float(gravity)) - np.linalg.norm(model.opt.gravity)) <= 1e-12,
        "Stack gravity metadata differs from the actual model",
    )


def tree_owner(model, roots):
    owner = np.full(model.nbody, -1, int)
    owner[roots] = np.arange(len(roots))
    for body in range(1, model.nbody):
        if owner[body] < 0:
            owner[body] = owner[model.body_parentid[body]]
    return owner


def scene_support_ids(model, description):
    """Bind optional support metadata to actual static collision geometry."""
    require(isinstance(description, dict), "sceneSupports must be an object")
    require(
        isinstance(description.get("summary"), str) and description["summary"].strip(),
        "sceneSupports summary",
    )
    names = description.get("geoms")
    require(
        isinstance(names, list)
        and names
        and all(isinstance(v, str) and v for v in names)
        and len(names) == len(set(names))
        and "floor" in names,
        "sceneSupports named geoms including floor",
    )
    actual = np.flatnonzero((model.geom_contype == 2) & (model.geom_bodyid == 0))
    require(
        set(names) == {model.geom(int(g)).name for g in actual},
        "sceneSupports differs from worldbody contype=2 geometry",
    )
    return np.array([model.geom(name).id for name in names], int)


class _SwitchObserver:
    """Causal passive-button continuity model with explicit latch hypotheses."""

    def __init__(self, model, joint, geom, initial):
        self.model, self.joint, self.geom = model, joint, geom
        self.low, high = map(float, model.jnt_range[joint])
        self.travel = high - self.low
        self.initial = self.latched = initial
        self.closed = False
        self.previous = self.low
        self.work = self.on = self.off = 0.0
        self.last_time = None
        self.edges = self.cycles = self.steps = 0
        self.peak_stroke = self.peak_normal = self.overtravel = 0.0
        self.events = []

    def sample(self, time_s, q, normal, frame):
        dt = float(self.model.opt.timestep)
        if self.last_time is not None:
            require(
                abs(time_s - self.last_time - dt) <= max(1e-10, dt * 1e-7),
                "Discontinuous switch samples",
            )
        self.last_time = time_s
        self.steps += 1
        self.work += normal * max(0.0, q - self.previous)
        self.previous = q
        self.peak_stroke = max(self.peak_stroke, q - self.low)
        self.peak_normal = max(self.peak_normal, normal)
        self.overtravel = max(self.overtravel, self.low - q, q - self.low - self.travel)
        fraction = (q - self.low) / self.travel
        press = fraction >= 0.7 and normal >= 0.02 and self.work >= 1e-6
        self.on = self.on + dt if press else 0.0
        self.off = self.off + dt if fraction <= 0.2 else 0.0
        stamp = dict(time_s=float(time_s), frame=int(frame))
        if not self.closed and self.on + 1e-12 >= 0.02:
            self.closed = True
            self.edges += 1
            self.latched = None if self.latched is None else not self.latched
            self.events.append(
                dict(
                    stamp,
                    kind="loaded_mechanical_contact_closed",
                    stroke_m=float(q - self.low),
                    normal_n=float(normal),
                    contact_press_work_j=float(self.work),
                    relay_latched=self.latched,
                )
            )
        elif self.closed and self.off + 1e-12 >= 0.02:
            self.closed = False
            self.cycles += 1
            self.work = 0.0
            self.events.append(
                dict(
                    stamp,
                    kind="mechanical_contact_reopened",
                    stroke_m=float(q - self.low),
                    relay_latched=self.latched,
                )
            )

    def summary(self):
        return dict(
            events=self.events,
            relay_rising_edges=self.edges,
            completed_press_release_cycles=self.cycles,
            complete_cycle=bool(self.cycles == self.edges == 1 and not self.closed),
            mechanical_contact_closed=self.closed,
            initial_relay_hypothesis=self.initial,
            final_relay_hypothesis=self.latched,
            peak_stroke_m=float(self.peak_stroke),
            button_travel_m=float(self.travel),
            peak_button_finger_normal_n=float(self.peak_normal),
            peak_button_limit_overtravel_m=float(max(0.0, self.overtravel)),
            continuous_samples=True,
            substeps=self.steps,
            electrical=dict(
                branch_connected=self.latched,
                supply_voltage_v=None,
                current_a=None,
                load_voltage_v=None,
                load_power_w=None,
            ),
            gates=dict(
                press_fraction=0.7,
                release_fraction=0.2,
                loaded_normal_n=0.02,
                positive_contact_press_work_j=1e-6,
                debounce_s=0.02,
            ),
        )


def _switch_replay(model, controls, joint, geom, initial, disabled):
    """Fresh integration; only native wrists and finger ctrl are prescribed."""
    stride = int(controls["stride"])
    wrist, velocity, control = [
        np.asarray(controls[k], float) for k in ("wrist", "velocity", "ctrl")
    ]
    steps = len(wrist)
    require(
        stride > 0
        and steps > 0
        and steps % stride == 0
        and wrist.shape == (steps, 2, 7)
        and velocity.shape == (steps, 2, 6)
        and control.shape == (steps, model.nu)
        and np.shape(controls["initial"]) == (model.nu,),
        "Switch controller shapes",
    )
    require(
        all(
            np.isfinite(a).all()
            for a in (wrist, velocity, control, controls["initial"])
        ),
        "Nonfinite switch controls",
    )
    roots = np.array(
        [model.joint(side + "_base_free").id for side in ("left", "right")]
    )
    wi = model.jnt_qposadr[roots, None] + np.arange(7)
    wv = model.jnt_dofadr[roots, None] + np.arange(6)
    fi = model.jnt_qposadr[model.actuator_trnid[:, 0]]
    data = mj.MjData(model)
    data.qpos[:] = model.qpos0
    data.qpos[fi] = controls["initial"]
    observer = _SwitchObserver(model, joint, geom, initial)
    affinity = model.geom_conaffinity.copy()
    finger_geoms = set()
    for g in np.flatnonzero(model.geom_contype == 4):
        body = int(model.geom_bodyid[g])
        while body:
            if re.fullmatch(
                r"(?:left|right)_finger[1-5]_link[1-5]", model.body(body).name or ""
            ):
                finger_geoms.add(int(g))
                break
            body = int(model.body_parentid[body])
    peak_hand = external = 0.0
    finite = True
    wrench = np.zeros(6)
    try:
        if disabled:
            model.geom_conaffinity[model.geom_contype == 1] &= ~4
            model.geom_conaffinity[model.geom_contype == 4] &= ~1
        for step in range(steps):
            data.qpos[wi] = wrist[step]
            data.qvel[wv] = velocity[step]
            data.ctrl[:] = control[step]
            mj.mj_step(model, data)
            if not (
                np.isfinite(data.qpos).all()
                and np.isfinite(data.qvel).all()
                and np.isfinite(data.qacc).all()
            ):
                finite = False
                break
            external = max(
                external,
                float(np.max(abs(data.qfrc_applied))),
                float(np.max(abs(data.xfrc_applied))),
            )
            normal = total = 0.0
            for i, contact in enumerate(data.contact):
                a, b = map(int, contact.geom)
                types = model.geom_contype[[a, b]]
                if set(map(int, types)) != {1, 4}:
                    continue
                mj.mj_contactForce(model, data, i, wrench)
                amount = max(0.0, float(wrench[0]))
                total += amount
                if a == geom and b in finger_geoms or b == geom and a in finger_geoms:
                    normal += amount
            peak_hand = max(peak_hand, total)
            observer.sample(
                float(data.time),
                float(data.qpos[model.jnt_qposadr[joint]]),
                normal,
                step // stride,
            )
    finally:
        model.geom_conaffinity[:] = affinity
    warnings = {
        mj.mjtWarning(i).name: int(w.number)
        for i, w in enumerate(data.warning)
        if w.number
    }
    return dict(
        observer.summary(),
        disabled_hand_object_collision=bool(disabled),
        finite=finite,
        complete_clock=bool(
            abs(data.time - steps * model.opt.timestep) < 1e-7
            and observer.steps == steps
        ),
        no_warnings=not warnings,
        warnings=warnings,
        peak_hand_object_normal_n=float(peak_hand),
        peak_external_input=float(external),
        no_external_inputs=external == 0,
        collision_filters_restored=bool(
            np.array_equal(model.geom_conaffinity, affinity)
        ),
    )


def switch_evidence(model, c, ctrl):
    """Recompute a loaded press/rebound cycle and its identical-control ablation.

    ``number`` is 5/22; ``names`` lists passive objects. Optional
    ``switchInitialLatched`` explicitly supplies bool/None. Its default is an
    on/off semantic hypothesis, never a measured electrical initial condition.
    """
    number = int(c["number"])
    require(number in (5, 22), "Switch evidence is scoped to clips 05 and 22")
    initial = c.get("switchInitialLatched", number == 22)
    require(
        initial is None or type(initial) is bool, "Explicit switch initial hypothesis"
    )
    joint = mj.mj_name2id(model, mj.mjtObj.mjOBJ_JOINT, "v115_power_press")
    geom = mj.mj_name2id(model, mj.mjtObj.mjOBJ_GEOM, "v115_power_button_contact")
    require(
        joint >= 0 and geom >= 0 and model.nu in (42, 46),
        "Missing passive switch mechanism",
    )
    require(
        model.jnt_type[joint] == mj.mjtJoint.mjJNT_SLIDE
        and model.jnt_limited[joint]
        and np.isfinite(model.jnt_range[joint]).all()
        and np.diff(model.jnt_range[joint])[0] > 0
        and model.jnt_stiffness[joint] > 0
        and model.dof_damping[model.jnt_dofadr[joint]] >= 0
        and joint not in model.actuator_trnid[:, 0],
        "Switch must be an unactuated spring-return slide",
    )
    owner = tree_owner(model, np.array([model.body(name).id for name in c["names"]]))
    require(
        owner[model.jnt_bodyid[joint]] >= 0
        and owner[model.geom_bodyid[geom]] >= 0
        and model.geom_contype[geom] == 1,
        "Switch is not owned by a passive object",
    )
    enabled = _switch_replay(model, ctrl, joint, geom, initial, False)
    disabled = _switch_replay(model, ctrl, joint, geom, initial, True)

    def valid(item):
        return all(
            item[k]
            for k in (
                "finite",
                "complete_clock",
                "no_warnings",
                "no_external_inputs",
                "collision_filters_restored",
            )
        )

    causal = bool(
        valid(enabled)
        and valid(disabled)
        and enabled["complete_cycle"]
        and disabled["completed_press_release_cycles"] == 0
        and disabled["relay_rising_edges"] == 0
        and disabled["peak_hand_object_normal_n"] == 0
        and disabled["peak_stroke_m"] < 0.2 * disabled["button_travel_m"]
    )
    expected = number == 5
    state = bool(
        causal
        and type(initial) is bool
        and initial is not expected
        and enabled["final_relay_hypothesis"] is expected
        and not enabled["mechanical_contact_closed"]
    )
    return dict(
        schema="christmas_switch_evidence_v1",
        number=number,
        initialRelayHypothesis=initial,
        expectedFinalRelayHypothesis=expected,
        initialStateObserved=False,
        actualDeviceCalibrated=False,
        topology="Normally-open passive momentary contact; debounced rising-edge latching relay hypothesis",
        enabled=enabled,
        disabled=disabled,
        motionNeedsContact=causal,
        powerStateModelled=state,
        scope="Mechanical contact and model continuity only. Voltage, current, load, heating and actual device circuit are unmeasured. Moving-object 50 mm acceptance is unchanged.",
    )


class SeatingObserver:
    """Read a physical two-level load path from actual integrated substeps.

    The task is upright seating on a table. A sustained load with the hands
    withdrawn establishes passive support only, without a bond or snap rating.
    """

    def __init__(self, model, number, names, *, use_mass_centers=True):
        expected = {13: ("green", "small"), 15: ("green", "base")}
        require(
            number in expected and tuple(names) == expected[number],
            "Unexpected assembly",
        )
        self.number = number
        self.use_mass_centers = use_mass_centers
        self.top = 1 if number == 13 else 0
        self.bottom = 1 - self.top
        self.roots = np.array([model.body(n).id for n in names], int)
        self.owner = tree_owner(model, self.roots)[model.geom_bodyid]
        self.table = model.geom("v10_observed_worktable").id
        require(
            model.geom_bodyid[self.table] == 0 and model.geom_contype[self.table] == 2,
            "Expected a static worktable",
        )
        self.dofs = model.jnt_dofadr[model.body_jntadr[self.roots], None] + np.arange(6)
        self.weights = -float(model.opt.gravity[2]) * model.body_subtreemass[self.roots]
        require(np.all(self.weights > 0), "Nonpositive assembly weight")
        self.dt = float(model.opt.timestep)
        self.count = self.stable = self.peak_stable = 0
        self.saw_load = np.zeros(2, bool)
        self.peak_pair = self.peak_floor = self.pair = self.floor = 0.0
        self.bearing = self.grounded = False
        self.offset = self.tilt = 0.0
        self.hand = np.zeros(2)
        self.previously_separate = False

    def step(self, model, data):
        self.count += 1
        require(
            abs(data.time - self.dt * self.count) < 1e-7, "Assembly step discontinuity"
        )
        top, bottom = self.top, self.bottom
        above, below = self.roots[top], self.roots[bottom]
        delta = data.xpos[above] - data.xpos[below]
        self.offset = float(np.linalg.norm(delta[:2]))
        self.tilt = float(
            np.rad2deg(np.arccos(np.clip(np.min(data.xmat[self.roots, 8]), -1, 1)))
        )
        self.pair = self.floor = 0.0
        self.hand.fill(0)
        other_support = 0.0
        # A CAD pivot may lie exactly on the mating surface. Test the height
        # of the loaded interface against the two centers of mass. Continue
        # to use the modeled assembly axes for coaxiality and upright tilt.
        centers = data.xipos if self.use_mass_centers else data.xpos
        wrench = np.zeros(6)
        for i, contact in enumerate(data.contact):
            a, b = map(int, contact.geom)
            left, right = self.owner[a], self.owner[b]
            if left == right:
                continue
            mj.mj_contactForce(model, data, i, wrench)
            load = float(max(0.0, wrench[0]))
            if left >= 0 and right >= 0:
                # MuJoCo's contact normal points from geom 1 toward geom 2.
                nz = float(contact.frame[2]) * (1 if right == top else -1)
                if (
                    nz >= 0.70710678
                    and centers[below, 2] <= contact.pos[2] <= centers[above, 2]
                ):
                    self.pair += load * nz
                continue
            k, other = (right, a) if left < 0 else (left, b)
            if model.geom_contype[other] == 4:
                self.hand[k] += load
            elif other == self.table and k == bottom:
                self.floor += load * max(
                    0.0, float(contact.frame[2]) * (1 if left < 0 else -1)
                )
            elif model.geom_contype[other] == 2:
                other_support += load
        self.saw_load |= self.hand >= 0.05
        self.previously_separate |= bool(self.offset > 0.010 and self.pair < 0.01)
        self.peak_pair = max(self.peak_pair, self.pair)
        self.peak_floor = max(self.peak_floor, self.floor)
        self.bearing = bool(
            self.previously_separate
            and self.saw_load.all()
            and delta[2] > 0
            and self.offset <= 0.005
            and self.tilt <= 15
            and self.pair >= 0.5 * self.weights[top]
            and other_support < 0.01
        )
        self.grounded = bool(self.bearing and self.floor >= 0.5 * self.weights.sum())
        v = data.qvel[self.dofs]
        quiet = (
            np.linalg.norm(v[:, :3], axis=1).max() <= 0.02
            and np.linalg.norm(v[:, 3:], axis=1).max() <= 0.35
        )
        # Require uninterrupted contact through the actual end of the recording.
        seated = (
            self.grounded
            and self.hand.max() < 0.01
            and quiet
            and abs(self.pair - self.weights[top]) <= 0.25 * self.weights[top]
            and abs(self.floor - self.weights.sum()) <= 0.25 * self.weights.sum()
        )
        self.stable = self.stable + 1 if seated else 0
        self.peak_stable = max(self.stable, self.peak_stable)

    def summary(self):
        return dict(
            schema="passive_assembly_seating_com_v2"
            if self.use_mass_centers
            else "passive_assembly_seating_v1",
            number=self.number,
            steps=self.count,
            separateObserved=self.previously_separate,
            directLoadsObserved=self.saw_load.tolist(),
            topIndex=self.top,
            weightN=self.weights.tolist(),
            peakInterfaceN=self.peak_pair,
            peakTableN=self.peak_floor,
            finalInterfaceN=self.pair,
            finalTableN=self.floor,
            finalHandN=self.hand.tolist(),
            finalLateralMm=self.offset * 1000,
            finalTiltDeg=self.tilt,
            finalDwellS=self.stable * self.dt,
            longestDwellS=self.peak_stable * self.dt,
            complete=bool(self.stable * self.dt >= 0.10),
            scope="Gravity-supported upright assembly. The upper piece must transfer its weight through the lower piece to the table for the final 100 ms without hand assistance. No adhesive strength, permanent joint or material curing is inferred.",
        )
