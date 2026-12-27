"""Measured four-body stack stages shared by live guards and independent replay.

This module depends only on NumPy. Contact arrays must come from the current
MuJoCo integration, never declared topology, target proximity, or old results.
``objectObjectVerticalN[source, target]`` is the signed world-Z force exerted on
the target. A force graph is sampled at every physics tick before aggregation.
The caller retains all native dynamics, torque, pose, and publication checks.
The 80 N peak retains the original object-to-hand-only scope. Forbidden peaks
cover wrist/forearm and hand-to-environment contacts; ``allowed_root`` adds
stage-specific wrong-object peaks before force averaging.
"""

import numpy as np

SCHEMA = "christmas_four_body_stack_v1"
NAMES = ("box0", "box1", "box2", "lid")
CONTACT_N = 0.05
SUPPORT_N = 0.01
POSITION_M = 0.020
SLIP_M = 0.025
STABLE_MPS = 0.15
STABLE_RADPS = 0.5
DWELL = 2
EDGES = ((0, 1), (1, 2), (2, 3))
SHAPES = {
    "poses": (4, 7),
    "linearVelocityMps": (4, 3),
    "angularVelocityRadps": (4, 3),
    "handObjectNormalN": (2, 4),
    "handObjectVerticalN": (2, 4),
    "objectObjectVerticalN": (4, 4),
    "supportVerticalN": (4,),
    "peakHandNormalN": (2,),
    "peakHandForbiddenNormalN": (2,),
    "handEnvironmentNormalN": (2,),
    "overlapMm": (),
    "jointOverstepDeg": (),
}
PHASES = (
    "firstGrasp",
    "firstTransport",
    "firstSettle",
    "firstRelease",
    "transferHands",
    "secondGrasp",
    "secondLift",
    "secondTransport",
    "secondPlace",
    "secondRelease",
)


def _array(value, shape, name):
    result = np.asarray(value, dtype=float)
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError(f"Invalid measured {name}: expected finite {shape}")
    return result


def support_graph(poses, vertical, environment):
    """Build source-to-target edges only from upward measured contact forces."""
    poses = _array(poses, (4, 7), "poses")
    vertical = _array(vertical, (4, 4), "objectObjectVerticalN")
    environment = _array(environment, (4,), "supportVerticalN")
    if not np.allclose(vertical, -vertical.T, rtol=1e-7, atol=1e-8):
        raise ValueError("Object contact forces must be signed and antisymmetric")
    above = poses[None, :, 2] > poses[:, None, 2] + 0.001
    graph = np.zeros((5, 5), dtype=bool)
    graph[:4, :4] = (vertical > SUPPORT_N) & above
    graph[4, :4] = environment > SUPPORT_N
    return graph


def grounded_objects(graph):
    """Return contact reachability from the real static environment node."""
    graph = np.asarray(graph)
    if graph.shape != (5, 5) or graph.dtype != np.bool_:
        raise ValueError("Expected a boolean five-node measured support graph")
    reached = np.array([False, False, False, False, True])
    for _ in range(4):
        reached |= (graph & reached[:, None]).any(axis=0)
    return reached[:4]


def _sample(row):
    result = {key: _array(row[key], shape, key) for key, shape in SHAPES.items()}
    norms = np.linalg.norm(result["poses"][:, 3:], axis=1)
    if np.any(np.abs(norms - 1.0) > 1e-3):
        raise ValueError("Measured object quaternions are not normalized")
    for key in (
        "handObjectNormalN",
        "peakHandNormalN",
        "peakHandForbiddenNormalN",
        "handEnvironmentNormalN",
        "overlapMm",
        "jointOverstepDeg",
    ):
        if np.any(result[key] < -1e-9):
            raise ValueError(f"Negative measured magnitude: {key}")
    return result


def aggregate_samples(samples, allowed_root=None):
    """Aggregate actual physics ticks without inventing simultaneous support.

    Positions and velocities use the final integrated tick. Forces use tick
    means; peak quantities use maxima. Required support paths and stack edges
    must be present on every tick, rather than only in the averaged force graph.
    ``allowed_root`` is the actually executed stage root (0 or 2); it catches a
    short wrong-object contact that a frame mean could otherwise conceal.
    """
    rows = [_sample(row) for row in samples]
    if not rows:
        raise ValueError("No integrated physics samples")
    if allowed_root not in (None, 0, 2):
        raise ValueError("Unknown direct stack grasp root")
    result = {}
    for key in SHAPES:
        values = np.array([row[key] for row in rows])
        if key in ("poses", "linearVelocityMps", "angularVelocityRadps"):
            result[key] = values[-1].copy()
        elif key.startswith("peak") or key in ("overlapMm", "jointOverstepDeg"):
            result[key] = values.max(axis=0)
        else:
            result[key] = values.mean(axis=0)
    if allowed_root is not None:
        wrong = [k for k in range(4) if k != allowed_root]
        wrong_peak = np.max(
            [row["handObjectNormalN"][:, wrong].sum(axis=1) for row in rows], axis=0
        )
        result["peakHandForbiddenNormalN"] = np.maximum(
            result["peakHandForbiddenNormalN"], wrong_peak
        )
    graphs = [
        support_graph(
            row["poses"], row["objectObjectVerticalN"], row["supportVerticalN"]
        )
        for row in rows
    ]
    result["objectGroundedEveryStep"] = np.all(
        [grounded_objects(graph) for graph in graphs], axis=0
    )
    result["stackEdgesEveryStep"] = np.all(
        [[graph[a, b] for a, b in EDGES] for graph in graphs], axis=0
    )
    return result


def observation(signals, frame):
    """Select a measured frame from a replay signal bundle."""
    keys = (*SHAPES, "objectGroundedEveryStep", "stackEdgesEveryStep")
    return {key: np.asarray(signals[key])[frame] for key in keys}


def validate_observation(row):
    result = _sample(row)
    for key, shape in (
        ("objectGroundedEveryStep", (4,)),
        ("stackEdgesEveryStep", (3,)),
    ):
        value = np.asarray(row[key])
        if value.shape != shape or value.dtype != np.bool_:
            raise ValueError(f"Missing tick-resolved boolean support evidence: {key}")
        result[key] = value
    graph = support_graph(
        result["poses"],
        result["objectObjectVerticalN"],
        result["supportVerticalN"],
    )
    if np.any(result["objectGroundedEveryStep"] & ~grounded_objects(graph)):
        raise ValueError("Tick-resolved grounding contradicts measured mean forces")
    if np.any(
        result["stackEdgesEveryStep"] & ~np.array([graph[a, b] for a, b in EDGES])
    ):
        raise ValueError("Tick-resolved stack edges contradict measured mean forces")
    return result


def _angles(poses, targets):
    a, b = poses[:, 3:], targets[:, 3:]
    a = a / np.linalg.norm(a, axis=1)[:, None]
    b = b / np.linalg.norm(b, axis=1)[:, None]
    return np.degrees(2.0 * np.arccos(np.clip(np.abs((a * b).sum(1)), 0.0, 1.0)))


class StackSequence:
    """Stage evidence and advancement decisions for an existing live guard.

    Call ``decide(previous_observation, proposed_plan_frame, running_plan_frame)``
    before committing a command, then ``observe(actual, executed_plan_frame)``
    exactly once after integrating it. A recovery keeps the action clock still;
    the original physical/source clock and its total frame budget never change.
    """

    def __init__(self, c):
        registration = c.get("stackRegistration", {})
        if tuple(c["names"]) != NAMES or registration.get("schema") != SCHEMA:
            raise ValueError("Unregistered four-body stack task")
        self.n = int(c["n"])
        self.target = _array(c["target"], (self.n, 4, 7), "source targets").copy()
        if np.any(np.abs(np.linalg.norm(self.target[:, :, 3:], axis=2) - 1.0) > 1e-3):
            raise ValueError("Source target quaternions are not normalized")
        self.target.setflags(write=False)
        self.phases = {}
        for key in PHASES:
            pair = np.asarray(registration["phases"][key])
            if pair.shape != (2,) or not np.issubdtype(pair.dtype, np.integer):
                raise ValueError(f"Invalid source phase: {key}")
            if not 0 <= pair[0] <= pair[1] < self.n:
                raise ValueError(f"Source phase outside original clock: {key}")
            self.phases[key] = tuple(map(int, pair))
        self.handoff = self.phases["transferHands"][0]
        self.first_goal = self.target[self.handoff - 1]
        self.second_goal = self.target[-1]
        self.mass = _array(
            registration["bodyMassKg"], (4,), "native body masses"
        ).copy()
        self.mass.setflags(write=False)
        gravity = np.asarray(registration["gravityMps2"], dtype=float)
        if gravity.shape not in ((), (3,)):
            raise ValueError("Invalid native gravity shape")
        self.gravity = float(
            abs(gravity) if gravity.ndim == 0 else np.linalg.norm(gravity)
        )
        if (
            np.any(self.mass <= 0.0)
            or not np.isfinite(self.gravity)
            or self.gravity <= 0
        ):
            raise ValueError("Invalid native load budget")
        if not (
            self.phases["firstGrasp"][0]
            < self.phases["firstTransport"][0]
            < self.phases["firstRelease"][0]
            <= self.phases["firstRelease"][1]
            < self.handoff
            <= self.phases["secondGrasp"][0]
            <= self.phases["secondGrasp"][1]
            < self.phases["secondLift"][0]
            < self.phases["secondRelease"][0]
            <= self.phases["secondRelease"][1]
        ):
            raise ValueError("Inconsistent original stack phase ordering")
        self.bilateral = np.zeros(2, dtype=int)
        self.grasped = np.zeros(2, dtype=bool)
        self.lifted = np.zeros(2, dtype=bool)
        self.lift_dwell = np.zeros(2, dtype=int)
        self.grounded_dwell = np.zeros(4, dtype=int)
        self.released_dwell = 0
        self.completed = np.zeros(2, dtype=bool)
        self.lower_supported = True
        self.permitted_contacts = True
        self.safe = True
        self.last_plan = -1
        self.samples = 0
        self.events = []

    def root(self, plan_frame):
        return 0 if plan_frame < self.handoff else 2

    def _near(self, row, goal, objects):
        return bool(
            np.all(
                np.linalg.norm(row["poses"][objects, :3] - goal[objects, :3], axis=1)
                <= POSITION_M
            )
            and np.all(_angles(row["poses"][objects], goal[objects]) <= 25.0)
        )

    def _stable(self, row):
        return (np.linalg.norm(row["linearVelocityMps"], axis=1) < STABLE_MPS) & (
            np.linalg.norm(row["angularVelocityRadps"], axis=1) < STABLE_RADPS
        )

    def _safe(self, row):
        return bool(
            row["peakHandNormalN"].max() <= 80.0
            and row["overlapMm"] <= 1.5
            and row["jointOverstepDeg"] <= 0.5
        )

    def _allowed(self, row, root):
        wrong = [k for k in range(4) if k != root]
        return bool(
            row["peakHandForbiddenNormalN"].max() < CONTACT_N
            and row["handEnvironmentNormalN"].max() < CONTACT_N
            and row["handObjectNormalN"][:, wrong].sum(axis=1).max() < CONTACT_N
        )

    def observe(self, measured, plan_frame):
        """Record only the just-integrated physical state and measured contacts."""
        row = validate_observation(measured)
        if (
            not isinstance(plan_frame, (int, np.integer))
            or not 0 <= plan_frame < self.n
        ):
            raise ValueError("Invalid executed source frame")
        self.samples += 1
        self.last_plan = int(plan_frame)
        stage = int(plan_frame >= self.handoff)
        root = 0 if stage == 0 else 2
        both = bool(np.all(row["handObjectNormalN"][:, root] >= CONTACT_N))
        self.bilateral[stage] = self.bilateral[stage] + 1 if both else 0
        self.grasped[stage] |= self.bilateral[stage] >= DWELL
        grounded = row["objectGroundedEveryStep"] & self._stable(row)
        self.grounded_dwell = np.where(grounded, self.grounded_dwell + 1, 0)
        released = bool(row["handObjectNormalN"].sum(axis=1).max() < CONTACT_N)
        self.released_dwell = self.released_dwell + 1 if released else 0
        self.safe &= self._safe(row)
        self.permitted_contacts &= self._allowed(row, root)
        if stage:
            self.lower_supported &= bool(
                grounded[:2].all()
                and row["stackEdgesEveryStep"][0]
                and self._near(row, self.first_goal, [0, 1])
            )
        edges = row["stackEdgesEveryStep"]
        payload = slice(0, 4) if stage == 0 else slice(2, 4)
        reference = self.target[0, root, 2] if stage == 0 else self.first_goal[root, 2]
        raised = row["poses"][root, 2] - reference > 0.004
        bearing = row["handObjectVerticalN"][:, root].sum()
        bearing_minimum = 0.25 * self.mass[payload].sum() * self.gravity
        linked = bool(edges.all() if stage == 0 else edges[2])
        airborne = not bool(row["objectGroundedEveryStep"][root])
        loaded_lift = (
            both and linked and raised and airborne and bearing >= bearing_minimum
        )
        self.lift_dwell[stage] = self.lift_dwell[stage] + 1 if loaded_lift else 0
        self.lifted[stage] |= self.lift_dwell[stage] >= DWELL
        release_start = self.phases["firstRelease" if stage == 0 else "secondRelease"][
            0
        ]
        objects = list(range(4)) if stage == 0 else [2, 3]
        goal = self.first_goal if stage == 0 else self.second_goal
        done = bool(
            plan_frame >= release_start
            and self.grasped[stage]
            and self.lifted[stage]
            and self.released_dwell >= DWELL
            and np.all(self.grounded_dwell[objects] >= DWELL)
            and self._near(row, goal, objects)
            and linked
        )
        if done and not self.completed[stage]:
            self.completed[stage] = True
            self.events.append(
                {
                    "stage": stage + 1,
                    "planFrame": int(plan_frame),
                    "integratedFrame": self.samples - 1,
                    "event": "Measured grounded bilateral release",
                }
            )

    def decide(self, measured, proposal, running):
        """Block the next subaction until its preceding physical state exists."""
        if not 0 <= proposal < self.n or not -1 <= running < self.n:
            return "blocked", "Source clock outside original task", 0
        if measured is None:
            if proposal == 0 and running == -1:
                return "approach", "", 0
            return "blocked", "Missing physical stack observation", 0
        row = validate_observation(measured)
        stage = int(proposal >= self.handoff)
        root = 0 if stage == 0 else 2
        if not self.safe or not self._safe(row):
            return "blocked", "Original native safety limit", root
        if not self.permitted_contacts:
            return "blocked", "Forbidden stack hand contact", root
        if stage and not self.completed[0]:
            return (
                "recover",
                "First stack placement and bilateral release unconfirmed",
                0,
            )
        if stage and not self.lower_supported:
            return "blocked", "Lower boxes lost continuous table support", root
        grasp = self.phases["firstGrasp" if stage == 0 else "secondGrasp"]
        transport = self.phases["firstTransport" if stage == 0 else "secondLift"]
        release = self.phases["firstRelease" if stage == 0 else "secondRelease"]
        if proposal < grasp[0]:
            return "approach", "", root
        if proposal <= grasp[1]:
            return "contact", "", root
        if not self.grasped[stage]:
            return "recover", "Bilateral payload grasp not established", root
        goal = self.first_goal if stage == 0 else self.second_goal
        objects = list(range(4)) if stage == 0 else [2, 3]
        placed = bool(
            np.all(self.grounded_dwell[objects] >= DWELL)
            and self._near(row, goal, objects)
            and bool(
                row["stackEdgesEveryStep"].all()
                if stage == 0
                else row["stackEdgesEveryStep"][2]
            )
        )
        if proposal >= release[0]:
            if not self.lifted[stage]:
                return "recover", "No measured loaded lift for this stack stage", root
            if not placed:
                return "recover", "Waiting for stable support", root
            return "release", "", root
        if proposal < transport[0]:
            return "contact", "", root
        if placed and self.lifted[stage]:
            return "place", "", root
        if self.bilateral[stage] < DWELL:
            return "recover", "Stack payload grip lost", root
        edges = row["stackEdgesEveryStep"]
        if not bool(edges.all() if stage == 0 else edges[2]):
            return "recover", "Measured indirect payload support lost", root
        payload = slice(0, 4) if stage == 0 else slice(2, 4)
        required_bearing = 0.25 * self.mass[payload].sum() * self.gravity
        if (
            not row["objectGroundedEveryStep"][root]
            and row["handObjectVerticalN"][:, root].sum() < required_bearing
        ):
            return "recover", "Measured hand-borne payload load lost", root
        if running >= 0:
            lag = np.linalg.norm(
                row["poses"][objects, :3] - self.target[running, objects, :3], axis=1
            )
            if lag.max() > SLIP_M:
                return "recover", "Stack slipped from the original target path", root
            reference = (
                self.target[0, root, 2] if stage == 0 else self.first_goal[root, 2]
            )
            if (
                self.target[running, root, 2] - reference > 0.012
                and not self.lifted[stage]
            ):
                return "recover", "Load did not lift", root
        return "carry" if self.lifted[stage] else "lift", "", root

    def finish(self, measured, running):
        row = validate_observation(measured)
        checks = {
            "first_bilateral_grasp": bool(self.grasped[0]),
            "first_measured_loaded_lift": bool(self.lifted[0]),
            "first_grounded_bilateral_release": bool(self.completed[0]),
            "second_bilateral_grasp": bool(self.grasped[1]),
            "second_measured_loaded_lift": bool(self.lifted[1]),
            "second_grounded_bilateral_release": bool(self.completed[1]),
            "lower_boxes_continuously_grounded": bool(self.lower_supported),
            "permitted_hand_contacts": bool(self.permitted_contacts),
            "native_safety_limits": bool(self.safe and self._safe(row)),
            "second_release_clock_reached": running >= self.phases["secondRelease"][1],
            "final_grounded_release": bool(
                self.released_dwell >= DWELL
                and np.all(self.grounded_dwell >= DWELL)
                and self._near(row, self.second_goal, list(range(4)))
                and row["stackEdgesEveryStep"][[0, 2]].all()
            ),
        }
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "events": list(self.events),
        }


def verify_replay(
    c, signals, plan_frames=None, *, reference_qpos=None, replayed_qpos=None, stride=16
):
    """Validate independently re-integrated signals and the actual plan clock.

    Exact qpos arrays must be independently produced by the caller. Omitting
    either array cannot establish replay, even if contact-stage evidence passes.
    """
    sequence = StackSequence(c)
    if not isinstance(stride, (int, np.integer)) or stride <= 0:
        raise ValueError("Invalid original physics stride")
    count = len(np.asarray(signals["poses"]))
    if count == 0:
        raise ValueError("Empty independent replay")
    for key in (*SHAPES, "objectGroundedEveryStep", "stackEdgesEveryStep"):
        if len(np.asarray(signals[key])) != count:
            raise ValueError(f"Inconsistent independent signal clock: {key}")
    plan = np.arange(count) if plan_frames is None else np.asarray(plan_frames)
    if plan.shape != (count,) or not np.issubdtype(plan.dtype, np.integer):
        raise ValueError("Invalid independent plan clock")
    monotonic = bool(plan[0] == 0 and np.all(np.isin(np.diff(plan), [0, 1])))
    progression = True
    violations = []
    previous = None
    running = -1
    for frame, cursor in enumerate(plan):
        cursor = int(cursor)
        if not 0 <= cursor < sequence.n:
            raise ValueError("Replay plan frame outside original task")
        if cursor != running:
            phase, reason, _ = sequence.decide(previous, cursor, running)
            if phase in ("recover", "blocked"):
                progression = False
                if len(violations) < 20:
                    violations.append(
                        {"frame": frame, "planFrame": cursor, "reason": reason}
                    )
        previous = observation(signals, frame)
        sequence.observe(previous, cursor)
        running = cursor
    report = sequence.finish(previous, running)
    independent = False
    error = None
    if reference_qpos is not None and replayed_qpos is not None:
        a, b = np.asarray(reference_qpos), np.asarray(replayed_qpos)
        if (
            a.ndim == b.ndim == 2
            and a.shape == b.shape
            and a.shape[0] == sequence.n * stride
            and a.shape[1] > 0
            and np.isfinite(a).all()
            and np.isfinite(b).all()
        ):
            error = float(np.max(np.abs(a - b)))
            independent = error <= 1e-10
    report["checks"].update(
        complete_original_clock=count == sequence.n,
        monotonic_plan_clock=monotonic,
        physically_guarded_advancement=progression,
        exact_independent_replay=independent,
    )
    report.update(
        passed=all(report["checks"].values()),
        replayQposError=error,
        violations=violations,
        schema=SCHEMA,
    )
    return report


def check(c, signals, plan_frames=None):
    """Inspect stage evidence only; omit any claim of independent dynamics replay."""
    report = verify_replay(c, signals, plan_frames)
    report["evidencePassed"] = all(
        value
        for key, value in report["checks"].items()
        if key != "exact_independent_replay"
    )
    return report
