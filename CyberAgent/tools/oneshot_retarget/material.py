"""Passive feed and wetting model for an instrumented spring lever.

The geometry and transmitted work are observable in the simulation. The melt
state, viscosity and surface tension are hypotheses. Report the hot, cold and
disconnected runs separately. Nothing here writes to the rigid-body model.
"""

import hashlib
from dataclasses import asdict, dataclass
from math import pi, sqrt

import mujoco as mj
import numpy as np

from .common import require
from .deposition import Deposition
from .interaction import vertices


@dataclass(frozen=True)
class Barrel:
    rod_radius: float
    stock_length: float
    roller_radius: float
    bore_radius: float
    outer_radius: float
    bore_length: float

    @classmethod
    def measure(cls, m, root):
        def mesh(name):
            i = m.mesh(name).id
            (g,) = np.flatnonzero(
                (m.geom_bodyid == root)
                & (m.geom_dataid == i)
                & (m.geom_type == mj.mjtGeom.mjGEOM_MESH)
            )
            return vertices(m, g)

        stick = np.ptp(mesh("internal_glue_stick"), axis=0)
        axis = stick.argmax()
        tip = mesh("brass_tip")
        end = tip[:, axis].max()
        section = np.delete(tip[tip[:, axis] > end - 1.0e-6], axis, axis=1)
        center = (section.min(0) + section.max(0)) * 0.5
        radii = np.linalg.norm(section - center, axis=1)
        require(
            0 < radii.min() < radii.max() and radii.max() < stick.min() / 2,
            "Missing annular outlet",
        )
        roller = np.ptp(mesh("feed_roller"), axis=0)
        return cls(
            float(stick.min() / 2),
            float(stick.max()),
            float(roller.min() / 2),
            float(radii.min()),
            float(radii.max()),
            float(np.ptp(tip[:, axis])),
        )


@dataclass(frozen=True)
class Material:
    viscosity_pas: float = 5.0
    tension_nm: float = 0.03
    density_kgm3: float = 1000.0


def flow(bore, trace, dt, material=Material(), *, molten, coupled=True, meeting=True):
    """Bound feed by new roller travel, available damping work and finite stock.

    Rollers engage once per stroke. A clutch can slip but cannot gain energy.
    A laminar circular bore dissipates R Q^2 plus the meniscus work P Q.
    Detached fluid is counted as lost. All volumes are cubic metres internally.
    """
    mu, gamma, rho = material.viscosity_pas, material.tension_nm, material.density_kgm3
    trace = np.asarray(trace, float)
    require(
        trace.ndim == 2
        and trace.shape[1] == 5
        and len(trace) > 0
        and np.isfinite(trace).all()
        and (trace >= 0).all()
        and np.isin(trace[:, 2], [0.0, 1.0]).all(),
        "Invalid physical trace",
    )
    require(
        all(type(flag) is bool for flag in (molten, coupled, meeting))
        and bore.bore_radius < bore.outer_radius < bore.rod_radius
        and all(
            np.isfinite(x) and x > 0
            for x in [mu, gamma, rho, dt, *asdict(bore).values()]
        ),
        "Invalid material or geometry",
    )
    r = bore.bore_radius
    area = pi * bore.rod_radius**2
    stock = area * bore.stock_length
    resistance = 8 * mu * bore.bore_length / (pi * r**4)
    meniscus = 2 * gamma / r
    # Characteristic viscous wetting time across one orifice.
    transfer = -np.expm1(-dt * gamma / (mu * r))
    remaining = stock
    drop = on_part = lost = total_work = used = 0.0
    fed_steps = wet_steps = 0
    for travel, budget, wet, tip_acc, part_acc in trace:
        if molten and coupled and travel > 0 and budget > 0:
            power = budget / dt
            rate = 2 * power / (meniscus + sqrt(meniscus**2 + 4 * resistance * power))
            feed = min(remaining, area * bore.roller_radius * travel, rate * dt)
            used += feed * (meniscus + resistance * feed / dt)
            total_work += budget
            remaining -= feed
            drop += feed
            fed_steps += int(feed > 0)
        if meeting and wet and drop > 0:
            amount = drop * transfer
            on_part += amount
            drop -= amount
            wet_steps += 1
        # Surface tension supports the pendant drop and the wet patch.
        # Model any unsupported mass conservatively as fully detached.
        if drop * rho * tip_acc > 2 * pi * bore.outer_radius * gamma:
            lost += drop
            drop = 0.0
        patch_radius = (1.5 * on_part / pi) ** (1.0 / 3.0)
        if on_part * rho * part_acc > 2 * pi * patch_radius * gamma:
            lost += on_part
            on_part = 0.0
    residual = abs(remaining + drop + on_part + lost - stock)
    require(
        residual <= 1e-14
        and used <= total_work + 1e-12
        and min(remaining, drop, on_part, lost) >= 0,
        "Material balance",
    )
    return dict(
        molten=molten,
        mechanicallyCoupled=coupled,
        meetsPart=meeting,
        viscosityPaS=mu,
        feedSteps=fed_steps,
        wetSteps=wet_steps,
        supplyMm=(stock - remaining) / area * 1000,
        totalFeedUl=(stock - remaining) * 1e9,
        tipUl=drop * 1e9,
        retainedUl=on_part * 1e9,
        lostUl=lost * 1e9,
        residualUl=residual * 1e9,
        availableWorkUJ=total_work * 1e6,
        hydraulicWorkUJ=used * 1e6,
        coversBore=bool(on_part >= 2 * pi * r**3 / 3.0),
    )


class Application:
    """Measure the lever, outlet and recipient on every integrated physics tick."""

    def __init__(self, m, workpiece, verbs, glove, stride):
        self.probe = Deposition(m, workpiece)
        self.count = 0
        self.stride = int(stride)
        require(
            self.stride > 0
            and self.stride == stride
            and len(verbs) * self.stride >= 3
            and np.shape(glove) == (len(verbs), 2)
            and np.asarray(glove).dtype == bool
            and self.probe.trigger >= 0
            and self.probe.nozzle >= 0,
            "Invalid dispensing clock or tool",
        )
        self.working = np.isin(verbs, ["apply", "squeeze"])
        self.glove = glove
        self.dt = m.opt.timestep
        self.bore = Barrel.measure(m, self.probe.gun)
        self.trigger = m.jnt_bodyid[self.probe.trigger]
        self.dof = m.jnt_dofadr[self.probe.trigger]
        self.damping = m.dof_damping[self.dof]
        self.arm = m.jnt_range[self.probe.trigger, 1]
        require(
            self.damping > 0
            and self.arm > 0
            and m.jnt_range[self.probe.trigger, 0] == 0,
            "Expected a damped lever with zero at rest",
        )
        self.peak = self.last = self.peak_normal = self.peak_torque = 0.0
        self.rows = np.empty((len(verbs) * self.stride, 3))
        self.positions = np.empty((len(self.rows), 2, 3))
        self.orientations = np.empty((len(self.rows), 3, 3))
        self.gravity = m.opt.gravity.copy()
        self.mass = min(
            m.body_subtreemass[self.probe.gun], m.body_subtreemass[self.probe.body]
        )
        self.wrench = np.zeros(6)
        self.loaded = 0
        self.frame = None

    def step(self, m, d):
        probe = self.probe
        frame = self.count // self.stride
        before = probe.loaded_steps
        probe.step(d, frame)
        trigger = probe.trigger
        angle = d.qpos[m.jnt_qposadr[trigger]]
        torque = normal = 0.0
        witnessed = False
        near = False
        for i, row in enumerate(d.contact):
            x, y = row.geom
            bodies = m.geom_bodyid[[x, y]]
            if self.trigger in bodies:
                hand = y if bodies[0] == self.trigger else x
                if m.geom_contype[hand] != 4:
                    continue
                mj.mj_contactForce(m, d, i, self.wrench)
                sign = 1 if bodies[1] == self.trigger else -1
                force = sign * (self.wrench[:3] @ row.frame.reshape(3, 3))
                moment = np.cross(row.pos - d.xanchor[trigger], force)
                torque += moment @ d.xaxis[trigger]
                normal += self.wrench[0]
                side = m.body(m.geom_bodyid[hand]).name.split("_")[0]
                if side in ("left", "right"):
                    witnessed |= (
                        self.glove[frame, int(side == "right")]
                        and self.wrench[0] >= probe.p.min_normal_n
                    )
            if probe.loaded_steps > before and {probe.owner[b] for b in bodies} == {
                probe.body,
                probe.gun,
            }:
                if (
                    np.linalg.norm(row.pos - d.site_xpos[probe.nozzle])
                    <= self.bore.outer_radius + 0.0005
                ):
                    mj.mj_contactForce(m, d, i, self.wrench)
                    near |= self.wrench[0] >= probe.p.min_normal_n
        self.peak_normal = max(normal, self.peak_normal)
        self.peak_torque = max(torque, self.peak_torque)
        # Do not treat oscillation against a stopped lever as new feed.
        if angle < 0.2 * self.arm:
            self.peak = 0.2 * self.arm
        threshold = self.arm * probe.p.trigger_fraction
        travel = max(0.0, angle - max(threshold, self.peak))
        self.peak = max(angle, self.peak)
        delta = angle - self.last
        self.last = angle
        # Only work already dissipated by the native viscous hinge is
        # available. The conservative return spring is never spent twice.
        work = min(
            max(0.0, torque) * max(0.0, delta), self.damping * delta**2 / self.dt
        )
        # Optical and glove data can corroborate the physical observation,
        # but cannot drive feed or turn a simulated contact on or off.
        if normal < probe.p.min_normal_n:
            work = 0.0
        wet = (
            near and probe.recorded and normal >= probe.p.min_normal_n and torque > 0.0
        )
        if wet and witnessed and self.working[frame]:
            self.loaded += 1
            if self.frame is None:
                self.frame = frame
        self.positions[self.count] = [d.site_xpos[probe.nozzle], d.xpos[probe.body]]
        self.orientations[self.count] = d.xmat[probe.body].reshape(3, 3)
        self.rows[self.count] = travel, work, wet
        self.count += 1

    def summary(self):
        require(self.count == len(self.rows), "Incomplete delivery observation")
        positions = self.positions.copy()
        if self.probe.patches:
            # The drop follows the contacted material point, including
            # tangential and centripetal acceleration when the part rotates.
            positions[:, 1] += (
                self.orientations @ self.probe.patches[0]["local_point_m"]
            )
        acc = np.diff(positions, n=2, axis=0) / self.dt**2
        demand = np.linalg.norm(acc - self.gravity, axis=-1)
        trace = np.column_stack(
            (self.rows, np.pad(demand, ((1, 1), (0, 0)), mode="edge"))
        )
        nominal = flow(self.bore, trace, self.dt, molten=True)
        controls = [
            flow(self.bore, trace, self.dt, molten=False),
            flow(self.bore, trace, self.dt, molten=True, coupled=False),
            flow(self.bore, trace, self.dt, molten=True, meeting=False),
        ]
        sensitivity = [
            flow(self.bore, trace, self.dt, Material(mu), molten=True)
            for mu in [2.5, 10.0]
        ]
        mechanics = self.probe.report()
        feed = np.flatnonzero((trace[:, 0] > 0) & (trace[:, 1] > 0))
        joint = np.flatnonzero(trace[:, 2])
        passed = bool(
            mechanics["patches"]
            and self.loaded
            and nominal["coversBore"]
            and all(x["coversBore"] for x in sensitivity)
            and all(x["retainedUl"] == 0.0 for x in controls)
        )
        return dict(
            steps=self.count,
            geometry=asdict(self.bore),
            hypothesis=asdict(Material()),
            mechanicalContact=mechanics,
            simultaneousSteps=self.loaded,
            firstJointFrame=self.frame,
            firstFeedS=float(feed[0] * self.dt) if feed.size else None,
            firstTransferOpportunityS=float(joint[0] * self.dt) if joint.size else None,
            traceSha256=hashlib.sha256(trace.astype("<f8").tobytes()).hexdigest(),
            peakAccelerationMps2=demand.max(0),
            maxTriggerNormalN=self.peak_normal,
            maxLeverTorqueNm=self.peak_torque,
            nominal=nominal,
            sensitivity=sensitivity,
            controls=controls,
            transferredMassFraction=nominal["retainedUl"]
            * 1e-9
            * Material().density_kgm3
            / self.mass,
            hotModelPassed=passed,
            actualExtrusionVerified=None,
        )


def powered_interval(rows):
    """Cross-check possible heater time. Gaps are unobserved, never measured heat.

    Only the post-seal instrumented switch transitions and source timestamps
    enter this diagnostic. Separate scenes do not share MuJoCo state.
    """
    transitions = []
    applications = []
    for r in sorted(rows, key=lambda x: x["sourceStartS"]):
        evidence = r["mechanismEvidence"]
        switch = evidence.get("switch", {})
        if switch.get("powerStateModelled") and r["handAndDynamics"]:
            for event in switch["enabled"]["events"]:
                if event["kind"] == "loaded_mechanical_contact_closed":
                    transitions.append(
                        (r["sourceStartS"] + event["time_s"], event["relay_latched"])
                    )
        packet = evidence.get("dispensing")
        if not packet or packet["firstFeedS"] is None:
            continue
        t = r["sourceStartS"] + packet["firstFeedS"]
        prior = [(a, b) for a, b in transitions if a < t]
        enabled = bool(prior and prior[-1][1])
        applications.append(
            dict(
                track=r["track"],
                modelOnBeforeFeed=enabled,
                possibleWarmupS=t - prior[-1][0] if enabled else None,
            )
        )
    return dict(
        relayTransitions=transitions,
        applications=applications,
        measuredTemperature=None,
        continuousPowerObserved=False,
    )
