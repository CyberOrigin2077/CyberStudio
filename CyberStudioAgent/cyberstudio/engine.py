"""
Bimanual Virtual CyberDex (2 x 23-DoF) kinematics, tactile telemetry and the
"Assembling Christmas" practice loop: 12 stages, 7 policies, no reset.

The practice loop is a small parametric surrogate (Cross-Entropy Method over a
6-D policy vector per policy, plus a hand-off model between policies). It is
not a physics simulator: its numbers are evidence level "surrogate" and nothing
more. Zero external dependencies (Python 3.8+ stdlib).
"""

import hashlib
import json
import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .skillpack import hub_fingerprint, load_hub

# Canonical CyberDex v1 23-DoF joint specification (J0-J22, q in R^23).
# Sign conventions match the articulated right-hand model; the left hand is its mirror.
JOINT_SPECS = [
    ("J0",  "Wrist",  "Flex/Ext",      -45.0,  45.0),
    ("J1",  "Wrist",  "Deviation",     -30.0,  30.0),
    ("J2",  "Thumb",  "CMC Rotation",  -90.0,   0.0),
    ("J3",  "Thumb",  "CMC Abduction", -55.0,   5.0),
    ("J4",  "Thumb",  "MCP Flexion",   -20.0,  55.0),
    ("J5",  "Thumb",  "MCP Abduction", -20.0,  25.0),
    ("J6",  "Thumb",  "IP Flexion",    -65.0,  15.0),
    ("J7",  "Index",  "MCP Flexion",   -80.0,  15.0),
    ("J8",  "Index",  "MCP Abduction", -20.0,  20.0),
    ("J9",  "Index",  "PIP Flexion",   -10.0,  95.0),
    ("J10", "Index",  "DIP Flexion",   -75.0,  10.0),
    ("J11", "Middle", "MCP Flexion",   -80.0,  15.0),
    ("J12", "Middle", "MCP Abduction", -18.0,  18.0),
    ("J13", "Middle", "PIP Flexion",   -95.0,  10.0),
    ("J14", "Middle", "DIP Flexion",   -75.0,  10.0),
    ("J15", "Ring",   "MCP Flexion",   -80.0,  15.0),
    ("J16", "Ring",   "MCP Abduction", -18.0,  18.0),
    ("J17", "Ring",   "PIP Flexion",   -10.0,  95.0),
    ("J18", "Ring",   "DIP Flexion",   -75.0,  10.0),
    ("J19", "Little", "MCP Flexion",   -80.0,  15.0),
    ("J20", "Little", "MCP Abduction", -20.0,  20.0),
    ("J21", "Little", "PIP Flexion",   -95.0,  10.0),
    ("J22", "Little", "DIP Flexion",   -75.0,  10.0),
]

TACTILE_CHANNELS = [
    "thumb_tip", "index_tip", "middle_tip", "ring_tip", "pinky_tip",
    "palm_0", "palm_1", "palm_2", "palm_3", "palm_4", "palm_5",
]

HANDS = ("right", "left")


def _finger(mcp: float, abd: float, pip: float, dip: float, pip_sign: int) -> List[float]:
    return [-mcp, abd, pip_sign * pip, -dip]


def make_pose(wrist, thumb, index, middle, ring, little) -> List[float]:
    """Build a 23-DoF pose from flexion-positive human-readable angles (degrees).

    The model's PIP joints alternate sign between fingers (index/ring positive,
    middle/little negative); this helper hides that.
    """
    rot, t_abd, t_mcp, t_mcp_abd, t_ip = thumb
    return (
        [wrist[0], wrist[1], -rot, -t_abd, t_mcp, t_mcp_abd, -t_ip]
        + _finger(*index, 1) + _finger(*middle, -1) + _finger(*ring, 1) + _finger(*little, -1)
    )


_TOOL_FINGERS = dict(middle=(58, 0, 74, 36), ring=(60, 0, 76, 38), little=(62, 0, 76, 40))
_BASE_HOLD = dict(
    thumb=(38, 22, 16, 4, 18), index=(28, 2, 36, 16), middle=(30, 0, 38, 18),
    ring=(26, -2, 34, 16), little=(22, -3, 30, 14),
)

POSES: Dict[str, List[float]] = {
    "open": [0.0] * 23,
    "grasp": [8, 5, -22, -10, 12, 4, -16, -30, 2, 43, -22, -32, 0, -45, -25, -33, -2, 48, -26, -35, -3, -48, -27],
    "tripod_pinch": [6, 2, -48, -26, 22, 6, -24, -42, -5, 56, -28, -40, 4, -52, -24, -12, -4, 18, -10, -10, -5, -16, -8],
    "delicate_grasp": [4, 1, -38, -20, 16, 4, -18, -26, 2, 34, -16, -28, 0, -36, -18, -26, -2, 36, -18, -24, -3, -34, -16],
    "peace": [4, 0, -58, -32, 24, 6, -32, -4, 12, 6, -4, -4, -12, -6, -4, -66, -2, 82, -46, -70, -3, -84, -48],
    # Assembling Christmas: tool hand
    "tool_grip": make_pose((10, 0), (40, 22, 22, 5, 30), (55, 0, 70, 35), **_TOOL_FINGERS),
    "tool_cut": make_pose((24, -14), (40, 22, 22, 5, 30), (55, 0, 70, 35), **_TOOL_FINGERS),
    "gun_grip": make_pose((8, -4), (42, 24, 20, 6, 24), (12, 0, 16, 8), **_TOOL_FINGERS),
    "trigger_pull": make_pose((8, -4), (42, 24, 20, 6, 24), (30, 0, 60, 30), **_TOOL_FINGERS),
    "tree_pinch": [6, 2, -48, -26, 22, 6, -24, -42, -5, 56, -28, -40, 4, -52, -24, -12, -4, 18, -10, -10, -5, -16, -8],
    "press_hold": make_pose((22, 0), (50, 28, 24, 6, 26), (46, -4, 58, 30), (44, 3, 54, 26), (18, -4, 22, 12), (14, -5, 18, 10)),
    # Assembling Christmas: box handling and the support hand
    "flat_brace": make_pose((12, 0), (10, 8, 4, 0, 4), (8, 3, 10, 5), (8, 0, 10, 5), (8, -3, 10, 5), (8, -6, 10, 5)),
    "flap_hook": make_pose((6, 0), (20, 18, 8, 2, 8), (18, 0, 62, 34), (18, 0, 62, 34), (18, 0, 62, 34), (18, 0, 60, 32)),
    "flap_lift": make_pose((-18, 0), (20, 18, 8, 2, 8), (10, 0, 48, 26), (10, 0, 48, 26), (10, 0, 48, 26), (10, 0, 46, 24)),
    "box_hold": make_pose((4, 0), (30, 30, 10, 4, 10), (22, 6, 28, 14), (22, 0, 28, 14), (22, -5, 28, 14), (22, -9, 26, 12)),
    "box_tilt": make_pose((30, 12), (30, 30, 10, 4, 10), (22, 6, 28, 14), (22, 0, 28, 14), (22, -5, 28, 14), (22, -9, 26, 12)),
    "push_flat": make_pose((-18, 0), (8, 6, 4, 0, 4), (4, 2, 6, 3), (4, 0, 6, 3), (4, -2, 6, 3), (4, -4, 6, 3)),
    "push_through": make_pose((-34, 6), (8, 6, 4, 0, 4), (4, 2, 6, 3), (4, 0, 6, 3), (4, -2, 6, 3), (4, -4, 6, 3)),
    "base_hold": make_pose((6, 0), **_BASE_HOLD),
}

# ---------------------------------------------------------------------------
# Assembling Christmas: from a sealed carton to a standing tree, no reset.
# The task, its stages and its seven policies are skill packages in the hub
# (cyberstudio/hub/<id>/skill.json). Nothing about them is defined in code.
# ---------------------------------------------------------------------------
TASK_ID = "assembling-christmas"
HUB = load_hub()


def _skill_view(pkg) -> dict:
    """The flat view of a package the workspace, the server and the web page read."""
    m = pkg.manifest
    sur = m.get("surrogate") or {}
    ref = m.get("reference")
    view = {
        "id": m["id"], "kind": m["kind"], "version": m.get("version", "0.0.0"), "author": m.get("author"),
        "name": m["name"],
        "category": m.get("category", ""), "embodiment": m["embodiment"].get("label", m["embodiment"]["robot"]),
        "reset_mode": m.get("mode", "Simulation"), "description": m["description"],
        "stages": list(m.get("stages", [])), "failure_modes": list(m.get("failure_modes", [])),
        "tactile_focus": list(m.get("tactile_focus", [])),
        "target_params": list(sur.get("target_params", [0.6] * 6)), "landing": dict(sur.get("landing", {})),
        "evidence": pkg.evidence(),
        "reference": {k: ref[k] for k in ("evidence", "covers_stages", "note", "sha256") if k in ref} if ref else None,
        "training": m.get("training"),
    }
    if m["kind"] == "task":
        view["policies"] = list(m["policies"])
    return view


CYBERHUB_SKILLS: Dict[str, dict] = {sid: _skill_view(pkg) for sid, pkg in HUB.items()}
# A skill that is neither the task nor one of its policies stands alone: it has a reference and a training task,
# but no stages on the bench and no practice model.
for _sid, _view in CYBERHUB_SKILLS.items():
    _view["standalone"] = _sid != TASK_ID and _sid not in CYBERHUB_SKILLS[TASK_ID]["policies"]

# The right hand is the tool hand and the left hand steadies the box and the base.
STAGES: List[dict] = [dict(s) for s in HUB[TASK_ID].manifest["stage_defs"]]
for _i, _st in enumerate(STAGES):
    _st["idx"] = _i + 1
    assert len(_st["right"]) == len(_st["left"]), _st["id"]
    assert all(p in POSES for p in _st["right"] + _st["left"]), _st["id"]
STAGE_BY_ID: Dict[str, dict] = {s["id"]: s for s in STAGES}
STAGE_IDS: List[str] = [s["id"] for s in STAGES]

# Seven policies, in execution order. Each one hands the scene to the next.
POLICY_ORDER: List[str] = list(CYBERHUB_SKILLS[TASK_ID]["policies"])
# Numbers shown on screen in the "CyberAgent - Assembling Christmas" demo.
# They come from that demo's own simulation runs, not from this package.
DEMO_REFERENCE = {
    "source": "CyberAgent - Assembling Christmas (simulation only, known object poses, assisted box flaps)",
    "end_to_end_original_starts": "3.9% (10 / 256)",
    "actual_handoffs_same_motion": "7.8% (20 / 256)",
    "actual_handoffs_realigned_motion": "69.9% (179 / 256)",
    "fixed_start_after_more_training": "87.5% (224 / 256)",
    "randomized_start": "72.7% (186 / 256)",
}

# Reusable methods the agent keeps after it has fixed the chain.
SAVED_METHODS = {
    "handoff-train": "Train each policy from the states the previous policy actually leaves behind.",
    "ref-warp": "Realign the reference motion to each new starting state before tracking it.",
}


def task_meta() -> dict:
    owners = {sid: [p for p in POLICY_ORDER if sid in CYBERHUB_SKILLS[p]["stages"]] for sid in STAGE_IDS}
    return {
        "id": TASK_ID,
        "request": "Can two hands unbox, glue and assemble a Christmas tree without a reset?",
        "stages": [
            {"id": s["id"], "idx": s["idx"], "group": s["group"], "label": s["label"], "policies": owners[s["id"]]}
            for s in STAGES
        ],
        "policies": POLICY_ORDER,
        "objects": ["Box", "Utility knife", "Glue gun", "Base", "Tree"],
        "demo_reference": DEMO_REFERENCE,
    }


def clamp_joints(q: List[float]) -> Tuple[List[float], List[str]]:
    """Enforce CyberDex v1 23-DoF joint limits."""
    out = []
    warnings = []
    for idx, val in enumerate(q[:23]):
        jid, seg, _, lo, hi = JOINT_SPECS[idx]
        c = max(lo, min(hi, float(val)))
        if abs(c - val) > 0.01:
            warnings.append(f"{jid} ({seg}) clamped from {val:.1f} to {c:.1f} deg")
        out.append(round(c, 2))
    while len(out) < 23:
        out.append(0.0)
    return out, warnings


def simulate_tactile_raw_adc(q: List[float], focus_channels: Optional[List[str]] = None) -> Dict[str, int]:
    """
    Simulated signed 24-bit raw ADC tactile contact observations for one hand.
    These are raw contact-related observations, not calibrated forces.
    """
    flex_scores = {
        "thumb_tip":  min(1.0, (abs(q[2]) / 65.0 + abs(q[4]) / 45.0 + abs(q[6]) / 45.0) / 2.2),
        "index_tip":  min(1.0, (abs(q[7]) / 55.0 + abs(q[9]) / 65.0) / 1.7),
        "middle_tip": min(1.0, (abs(q[11]) / 55.0 + abs(q[13]) / 65.0) / 1.7),
        "ring_tip":   min(1.0, (abs(q[15]) / 55.0 + abs(q[17]) / 65.0) / 1.7),
        "pinky_tip":  min(1.0, (abs(q[19]) / 55.0 + abs(q[21]) / 65.0) / 1.7),
    }
    avg_finger = sum(flex_scores.values()) / 5.0
    readings: Dict[str, int] = {}
    focus = set(focus_channels or [])
    for ch in TACTILE_CHANNELS:
        base_preload = 14200 if "tip" in ch else 11800
        if ch in flex_scores:
            load = flex_scores[ch]
        else:
            load = max(0.0, avg_finger - 0.15) * (0.9 if ch in ("palm_0", "palm_1", "palm_4") else 0.65)
        boost = 1.25 if ch in focus else 0.9
        readings[ch] = int(base_preload + load * boost * 38000)
    return readings


def _interpolate(keys: List[List[float]], steps_per_seg: int, gait_scale: float) -> List[List[float]]:
    frames: List[List[float]] = []
    for s in range(len(keys) - 1):
        p0, p1 = keys[s], keys[s + 1]
        for step in range(steps_per_seg):
            w = 0.5 - 0.5 * math.cos(math.pi * step / float(steps_per_seg))
            q = [(p0[i] + (p1[i] - p0[i]) * w) * (1.0 if i < 2 else gait_scale) for i in range(23)]
            frames.append(clamp_joints(q)[0])
    return frames


def build_stage_trajectory(stage_ids: List[str], steps_per_seg: int = 10, gait_scale: float = 1.0) -> dict:
    """Two synchronized 23-DoF trajectories (right, left) plus the frame span of each stage."""
    right: List[List[float]] = []
    left: List[List[float]] = []
    track: List[dict] = []
    prev_r = prev_l = POSES["open"]
    first = STAGE_IDS.index(stage_ids[0]) if stage_ids else 0
    if first > 0:
        prev_r = POSES[STAGES[first - 1]["right"][-1]]
        prev_l = POSES[STAGES[first - 1]["left"][-1]]
    for sid in stage_ids:
        st = STAGE_BY_ID[sid]
        start = len(right)
        keys_r = [prev_r] + [POSES[n] for n in st["right"]]
        keys_l = [prev_l] + [POSES[n] for n in st["left"]]
        right += _interpolate(keys_r, steps_per_seg, gait_scale)
        left += _interpolate(keys_l, steps_per_seg, gait_scale)
        prev_r, prev_l = keys_r[-1], keys_l[-1]
        track.append({"stage_id": sid, "start": start, "end": len(right) - 1})
    right.append(clamp_joints(prev_r)[0])
    left.append(clamp_joints(prev_l)[0])
    if track:
        track[-1]["end"] = len(right) - 1
    return {"right": right, "left": left, "stage_track": track}


# ---------------------------------------------------------------------------
# Surrogate practice model
# ---------------------------------------------------------------------------
SUCCESS_MARGIN = 0.56
TRACK_WEIGHT = 1.45      # cost of executing a motion that does not fit the actual start state
REFERENCE_WEIGHT = 1.15  # cost of straying from the reference motion the policy is asked to track
WARP_CURVATURE = 0.9     # part of the start-state effect a first-order realignment does not capture
TRIAL_NOISE = 0.055
CHAIN_RUNS = 256
COST_PER_SIM_TRIAL_USD = 0.0002   # illustrative cloud-simulation price used for the budget guard


class BudgetExceeded(ValueError):
    """A practice run would cost more than the budget allows."""


def _unit_vector(tag: str, dim: int) -> List[float]:
    rng = random.Random(int(hashlib.sha256(tag.encode("utf-8")).hexdigest()[:12], 16))
    v = [rng.gauss(0.0, 1.0) for _ in range(dim)]
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _norm(v: List[float]) -> float:
    return math.sqrt(sum(x * x for x in v))


class _PolicyModel:
    """How well a 6-D policy vector does from a 2-D start-state offset.

    `delta` is the policy vector relative to the one that is ideal at the
    demonstrated start (offset 0). A start offset x moves the ideal vector by
    G x plus a small second-order term.
    """

    def __init__(self, skill_id: str) -> None:
        self.skill_id = skill_id
        self.g1 = _unit_vector(skill_id + ":g1", 6)
        self.g2 = _unit_vector(skill_id + ":g2", 6)
        self.h = _unit_vector(skill_id + ":h", 6)
        landing = CYBERHUB_SKILLS[skill_id].get("landing", {})
        self.landing_dir = _unit_vector(skill_id + ":landing", 2)
        self.landing_shift = float(landing.get("shift", 0.0))
        self.landing_spread = float(landing.get("spread", 0.05))
        self.tip_prob = float(landing.get("tip_prob", 0.0))

    def margin(self, delta: List[float], x: List[float], warp: bool, rng: random.Random) -> float:
        gx = [self.g1[i] * x[0] + self.g2[i] * x[1] for i in range(6)]
        r2 = x[0] * x[0] + x[1] * x[1]
        ideal = [gx[i] + WARP_CURVATURE * r2 * self.h[i] for i in range(6)]
        if warp:
            applied = [delta[i] + gx[i] for i in range(6)]
            reference = gx
        else:
            applied = delta
            reference = [0.0] * 6
        track_err = _norm([applied[i] - ideal[i] for i in range(6)])
        ref_err = _norm([applied[i] - reference[i] for i in range(6)])
        return 1.0 - TRACK_WEIGHT * track_err - REFERENCE_WEIGHT * ref_err + rng.gauss(0.0, TRIAL_NOISE)

    def sample_landing(self, rng: random.Random, spread_scale: float = 1.0) -> List[float]:
        s = self.landing_spread * spread_scale
        return [self.landing_shift * self.landing_dir[k] + rng.gauss(0.0, s) for k in range(2)]


_MODELS: Dict[str, _PolicyModel] = {sid: _PolicyModel(sid) for sid in POLICY_ORDER}


def _demo_start(rng: random.Random, spread: float = 0.02) -> List[float]:
    return [rng.gauss(0.0, spread), rng.gauss(0.0, spread)]


def _handoff_start(skill_id: str, rng: random.Random, spread_scale: float = 1.0, first_spread: float = 0.02) -> List[float]:
    """Start state a policy actually receives: what the previous policy left behind."""
    k = POLICY_ORDER.index(skill_id)
    if k == 0:
        return _demo_start(rng, first_spread)
    return _MODELS[POLICY_ORDER[k - 1]].sample_landing(rng, spread_scale)


def _cem_train(
    model: _PolicyModel,
    start_sampler: Callable[[random.Random], List[float]],
    warp: bool,
    cem_rounds: int,
    trials: int,
    rng: random.Random,
    init: Optional[List[float]] = None,
    sigma0: float = 0.22,
) -> Tuple[List[float], List[float]]:
    """Cross-Entropy Method over the policy vector. One trial = one rollout from one sampled start."""
    mu = list(init) if init is not None else [rng.uniform(-0.3, 0.3) for _ in range(6)]
    sigma = [sigma0] * 6
    curve: List[float] = []
    for _ in range(cem_rounds):
        samples = []
        ok = 0
        for _ in range(trials):
            cand = [rng.gauss(mu[i], sigma[i]) for i in range(6)]
            m = model.margin(cand, start_sampler(rng), warp, rng)
            ok += 1 if m >= SUCCESS_MARGIN else 0
            samples.append((m, cand))
        samples.sort(key=lambda s: s[0], reverse=True)
        elites = [c for _, c in samples[: max(6, trials // 6)]]
        for i in range(6):
            vals = [e[i] for e in elites]
            new_mu = sum(vals) / len(vals)
            var = sum((v - new_mu) ** 2 for v in vals) / len(vals)
            mu[i] = 0.72 * new_mu + 0.28 * mu[i]
            sigma[i] = max(0.03, 0.75 * math.sqrt(var) + 0.25 * sigma[i])
        curve.append(round(100.0 * ok / trials, 1))
    return mu, curve


def _success_rate(model: _PolicyModel, delta: List[float], start_sampler, warp: bool, n: int, rng: random.Random) -> float:
    ok = sum(1 for _ in range(n) if model.margin(delta, start_sampler(rng), warp, rng) >= SUCCESS_MARGIN)
    return round(100.0 * ok / n, 1)


def _eval_chain(
    policies: Dict[str, List[float]],
    warp: bool,
    rng: random.Random,
    runs: int = CHAIN_RUNS,
    randomized: bool = False,
    recovery_demo: float = 0.0,
) -> dict:
    """Run the 7 policies back to back, `runs` times, with no reset in between."""
    spread_scale = 1.6 if randomized else 1.0
    first_spread = 0.10 if randomized else 0.02
    stage_done = [0] * len(STAGES)
    breaks: Dict[str, int] = {}
    tipped_fail = 0
    successes = 0
    for _ in range(runs):
        x = _demo_start(rng, first_spread)
        tipped = False
        done_stage_idx = -1
        failed_at: Optional[str] = None
        for sid in POLICY_ORDER:
            model = _MODELS[sid]
            stages = CYBERHUB_SKILLS[sid]["stages"]
            fail = model.margin(policies[sid], x, warp, rng) < SUCCESS_MARGIN
            if sid == "glue-base" and tipped and not fail:
                # A base on its side is out of reach unless the policy was trained on real
                # hand-offs with a realigned reference; recovery demos raise the odds further.
                recover = (0.35 + 0.6 * recovery_demo) if warp else 0.0
                if rng.random() > recover:
                    fail = True
                    tipped_fail += 1
            if fail:
                # Earlier stages of a multi-stage policy fail less often than its first contact.
                pick = rng.random()
                j = 0 if pick < 0.55 or len(stages) == 1 else (1 if pick < 0.85 or len(stages) == 2 else 2)
                failed_at = stages[j]
                done_stage_idx = max(done_stage_idx, STAGE_IDS.index(failed_at) - 1)
                break
            done_stage_idx = STAGE_IDS.index(stages[-1]) if sid != "lift-box" else done_stage_idx
            x = model.sample_landing(rng, spread_scale)
            if model.tip_prob and rng.random() < model.tip_prob * (1.4 if randomized else 1.0):
                tipped = True
        for i in range(done_stage_idx + 1):
            stage_done[i] += 1
        if failed_at is None:
            successes += 1
        else:
            breaks[failed_at] = breaks.get(failed_at, 0) + 1
    top_break = max(breaks.items(), key=lambda kv: kv[1])[0] if breaks else None
    return {
        "runs": runs,
        "successes": successes,
        "success_rate": round(100.0 * successes / runs, 1),
        "stage_done": stage_done,
        "breaks": breaks,
        "top_break_stage": top_break,
        "base_on_side_failures": tipped_fail,
    }


SURROGATE_GATE_PCT = 75.0
GATE_PASS = "PASS · surrogate gate (practice model only; not evidence for physics or real hardware)"
GATE_HOLD = "HOLD · surrogate gate (more practice or a CyberGlove recovery demo recommended)"


def code_fingerprint() -> str:
    """Hash of the practice model and the skill definitions a result was produced with."""
    h = hashlib.sha256()
    h.update(Path(__file__).read_bytes())
    h.update(hub_fingerprint().encode("ascii"))
    return h.hexdigest()


def result_digest(report: "PracticeReport") -> str:
    """Hash of everything a run decided. Timings, the body name and the wall clock are left out so that the same
    skill, settings and seed give the same digest on any machine."""
    def strip(rows):
        return [{k: v for k, v in r.items() if k != "elapsed_sec"} for r in rows]
    chain = None
    if report.chain:
        chain = {k: (strip(v) if k == "rounds" else v) for k, v in report.chain.items()}
    payload = {
        "skill": report.skill_id, "backend": report.backend, "seed": report.seed, "config": report.config,
        "history": strip(report.history), "best_params": report.best_params, "policies": report.policies, "chain": chain,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

@dataclass
class PracticeReport:
    skill_id: str
    skill_name: str
    body_name: str
    kind: str
    rounds: int
    total_sim_trials: int
    initial_success_rate: float
    final_success_rate: float
    improvement_pp: float
    estimated_cost_usd: float
    best_params: List[float]
    dominant_failure: str
    recommended_human_demo: str
    cyberphysics_fast_gate: str
    tactile_calibrated_force: bool
    history: List[dict]
    trajectory_frames: List[List[float]]
    trajectory_frames_left: List[List[float]]
    stage_track: List[dict]
    final_tactile_adc: Dict[str, int]
    final_tactile_adc_left: Dict[str, int]
    timestamp_utc: str
    cert_sha256: str
    chain: Optional[dict] = None
    policies: Dict[str, dict] = field(default_factory=dict)
    backend: str = "surrogate"
    evidence: str = "surrogate"
    seed: int = 0
    config: Dict[str, float] = field(default_factory=dict)
    code_sha256: str = ""
    result_sha256: str = ""


def _finish_report(
    skill_id: str, body_name: str, kind: str, history: List[dict], total_trials: int,
    best_params: List[float], dominant_failure: str, human_request: str, stage_ids: List[str],
    chain: Optional[dict] = None, policies: Optional[Dict[str, dict]] = None,
) -> PracticeReport:
    skill = CYBERHUB_SKILLS[skill_id]
    init_sr = history[0]["success_rate"]
    final_sr = history[-1]["success_rate"]
    gait_scale = 0.88 + 0.14 * min(1.0, final_sr / 100.0)
    traj = build_stage_trajectory(stage_ids, steps_per_seg=10, gait_scale=gait_scale)
    mid = len(traj["right"]) // 2
    focus = skill["tactile_focus"]
    fast_gate = GATE_PASS if final_sr >= SURROGATE_GATE_PCT else GATE_HOLD
    return PracticeReport(
        skill_id=skill_id,
        skill_name=skill["name"],
        body_name=body_name,
        kind=kind,
        rounds=len(history),
        total_sim_trials=total_trials,
        initial_success_rate=init_sr,
        final_success_rate=final_sr,
        improvement_pp=round(final_sr - init_sr, 1),
        estimated_cost_usd=round(total_trials * COST_PER_SIM_TRIAL_USD, 2),
        best_params=best_params,
        dominant_failure=dominant_failure,
        recommended_human_demo=human_request,
        cyberphysics_fast_gate=fast_gate,
        tactile_calibrated_force=False,
        history=history,
        trajectory_frames=traj["right"],
        trajectory_frames_left=traj["left"],
        stage_track=traj["stage_track"],
        final_tactile_adc=simulate_tactile_raw_adc(traj["right"][mid], focus),
        final_tactile_adc_left=simulate_tactile_raw_adc(traj["left"][mid], focus),
        timestamp_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        cert_sha256="",
        chain=chain,
        policies=policies or {},
    )


def run_policy_practice(
    skill_id: str, body_name: str, rounds: int, trials_per_round: int,
    human_demo_boost: float, rng: random.Random,
) -> PracticeReport:
    """Practice one of the seven policies on its own, from the states it really receives."""
    skill = CYBERHUB_SKILLS[skill_id]
    model = _MODELS[skill_id]
    spread = max(0.4, 1.0 - 0.5 * human_demo_boost)  # recovery demos narrow the start states to cover
    sampler = lambda r: _handoff_start(skill_id, r, spread)
    mu = [rng.uniform(-0.3, 0.3) for _ in range(6)]
    history: List[dict] = []
    total = 0
    sigma0 = 0.22
    for r in range(1, rounds + 1):
        t0 = time.monotonic()
        mu, _ = _cem_train(model, sampler, True, 1, trials_per_round, rng, init=mu, sigma0=sigma0)
        sigma0 = max(0.04, sigma0 * 0.6)
        rate = _success_rate(model, mu, sampler, True, 200, rng)
        total += trials_per_round + 200
        worst = max(range(6), key=lambda i: abs(mu[i]))
        history.append({
            "round_idx": r,
            "label": f"Round {r}",
            "sim_trials": trials_per_round + 200,
            "success_rate": rate,
            "dominant_failure": skill["failure_modes"][worst % len(skill["failure_modes"])],
            "elapsed_sec": round(time.monotonic() - t0, 3),
        })
    target = skill["target_params"]
    best = [round(max(0.0, min(1.0, target[i] + mu[i])), 4) for i in range(6)]
    failure = history[-1]["dominant_failure"]
    request = f"Record 3-5 CyberGlove (11-ch, 200 Hz) recovery demos for: {failure}"
    return _finish_report(skill_id, body_name, "policy", history, total, best, failure, request, skill["stages"])


def run_chain_practice(
    body_name: str, rounds: int, trials_per_round: int,
    human_demo_boost: float, rng: random.Random,
) -> PracticeReport:
    """
    Assembling Christmas, end to end. Four rounds:
      1. Train every policy from the demonstrated start, then run the chain.
      2. Diagnose the hand-offs and retrain from the states policies actually leave behind.
      3. Same, and also realign the reference motion to each start state.
      4. Keep the round-3 setup and train longer; test fixed and randomized starts.
    Rounds 1-3 use the same training budget, so the comparison is fair.
    """
    task = CYBERHUB_SKILLS[TASK_ID]
    cem_rounds = max(2, min(8, int(rounds)))
    trials = max(40, int(trials_per_round) // 2)
    budget_trials = cem_rounds * trials * len(POLICY_ORDER)
    total = 0
    history: List[dict] = []
    chain_rounds: List[dict] = []

    def train_all(sampler_for, warp: bool, n_rounds: int, init: Optional[Dict[str, List[float]]] = None):
        out = {}
        for sid in POLICY_ORDER:
            mu, _ = _cem_train(
                _MODELS[sid], sampler_for(sid), warp, n_rounds, trials, rng,
                init=(init or {}).get(sid), sigma0=0.08 if init else 0.22,
            )
            out[sid] = mu
        return out

    def add_round(label: str, policies, warp: bool, train_trials: int, note: str) -> dict:
        nonlocal total
        t0 = time.monotonic()
        res = _eval_chain(policies, warp, rng, recovery_demo=human_demo_boost)
        total += train_trials + res["runs"]
        top = res["top_break_stage"]
        top_label = STAGE_BY_ID[top]["label"] if top else "none"
        entry = {
            "round_idx": len(history) + 1,
            "label": label,
            "sim_trials": train_trials + res["runs"],
            "training_trials": train_trials,
            "success_rate": res["success_rate"],
            "chain_successes": res["successes"],
            "chain_runs": res["runs"],
            "dominant_failure": f"Chain most often breaks at stage {STAGE_BY_ID[top]['idx']:02d} {top_label}" if top else "No chain break observed",
            "note": note,
            "elapsed_sec": round(time.monotonic() - t0, 3),
        }
        history.append(entry)
        chain_rounds.append({**entry, "stage_done": res["stage_done"], "breaks": res["breaks"],
                             "base_on_side_failures": res["base_on_side_failures"]})
        return res

    demo_sampler = lambda sid: (lambda r: _demo_start(r))
    handoff_sampler = lambda sid: (lambda r: _handoff_start(sid, r))

    # Round 1: every policy trained from the demonstrated start.
    p1 = train_all(demo_sampler, False, cem_rounds)
    alone = {sid: _success_rate(_MODELS[sid], p1[sid], demo_sampler(sid), False, 200, rng) for sid in POLICY_ORDER}
    add_round("Original starts", p1, False, budget_trials,
              "Each policy passes on its own; the chain is run with no reset.")

    # CyberPhysics-Diag: compare each policy on its own start vs. the state it is actually handed.
    handoffs = []
    for k, sid in enumerate(POLICY_ORDER):
        after = _success_rate(_MODELS[sid], p1[sid], handoff_sampler(sid), False, 200, rng)
        handoffs.append({
            "policy": sid,
            "handed_over_by": POLICY_ORDER[k - 1] if k else "demonstrated start",
            "alone_pct": alone[sid],
            "after_handoff_pct": after,
            "drop_pp": round(alone[sid] - after, 1),
        })
    total += 2 * 200 * len(POLICY_ORDER)
    worst = max(handoffs, key=lambda h: h["drop_pp"])

    # Round 2: same budget, trained from actual hand-offs, original reference motion.
    p2 = train_all(handoff_sampler, False, cem_rounds)
    add_round("Actual hand-offs", p2, False, budget_trials,
              "Same training budget; start states now come from the previous policy.")

    # Round 3: same budget, actual hand-offs, reference motion realigned to each start.
    p3 = train_all(handoff_sampler, True, cem_rounds)
    add_round("Hand-offs + realigned motion", p3, True, budget_trials,
              "Same training budget; the reference motion is realigned to each start state.")

    # Round 4: keep the fix, train longer.
    extra_rounds = cem_rounds * 2
    p4 = train_all(handoff_sampler, True, extra_rounds, init=p3)
    fixed = add_round("More training", p4, True, extra_rounds * trials * len(POLICY_ORDER),
                      "Round-3 setup with a longer training run.")
    randomized = _eval_chain(p4, True, rng, randomized=True, recovery_demo=human_demo_boost)
    total += randomized["runs"]

    final_breaks = fixed["breaks"]
    if fixed["base_on_side_failures"] and fixed["base_on_side_failures"] >= max(final_breaks.values() or [0]) * 0.5:
        residual = "The base comes to rest on its side after the parts are poured and stays out of reach"
    elif fixed["top_break_stage"]:
        st = STAGE_BY_ID[fixed["top_break_stage"]]
        owner = next(s for s in POLICY_ORDER if st["id"] in CYBERHUB_SKILLS[s]["stages"])
        residual = CYBERHUB_SKILLS[owner]["failure_modes"][0]
    else:
        residual = task["failure_modes"][0]

    # 95% half-width for the difference between two success rates measured on CHAIN_RUNS runs each.
    p3r, p4r = history[2]["success_rate"] / 100.0, history[3]["success_rate"] / 100.0
    eval_noise_pp = round(196.0 * math.sqrt((p3r * (1 - p3r) + p4r * (1 - p4r)) / CHAIN_RUNS), 1)
    more_training_delta_pp = round(history[3]["success_rate"] - history[2]["success_rate"], 1)

    diagnosis = (
        f"Each policy passes on its own ({min(alone.values())}-{max(alone.values())}%), but `{worst['policy']}` drops from "
        f"{worst['alone_pct']}% to {worst['after_handoff_pct']}% once it starts from what `{worst['handed_over_by']}` leaves behind. "
        f"Training from actual hand-offs with a realigned reference lifts the full chain from "
        f"{history[0]['success_rate']}% to {history[2]['success_rate']}% on the same budget."
    )
    chain = {
        "task_id": TASK_ID,
        "runs_per_eval": CHAIN_RUNS,
        "stage_labels": [s["label"] for s in STAGES],
        "rounds": chain_rounds,
        "handoff_diagnosis": sorted(handoffs, key=lambda h: h["drop_pp"], reverse=True),
        "policy_alone_pct": alone,
        "same_budget_rounds": [1, 2, 3],
        "training_trials_per_same_budget_round": budget_trials,
        "fixed_start": {"successes": fixed["successes"], "runs": fixed["runs"], "success_rate": fixed["success_rate"]},
        "randomized_start": {"successes": randomized["successes"], "runs": randomized["runs"], "success_rate": randomized["success_rate"]},
        "residual_failure": residual,
        "more_training_delta_pp": more_training_delta_pp,
        "eval_noise_pp": eval_noise_pp,
        "saved_methods": SAVED_METHODS,
        "surrogate": True,
    }
    policies = {
        sid: {"params": [round(max(0.0, min(1.0, CYBERHUB_SKILLS[sid]["target_params"][i] + p4[sid][i])), 4) for i in range(6)],
              "alone_pct_round1": alone[sid]}
        for sid in POLICY_ORDER
    }
    best = policies["assemble-tree"]["params"]
    request = f"Record 3-5 CyberGlove (11-ch, 200 Hz) recovery demos for: {residual}"
    return _finish_report(TASK_ID, body_name, "task", history, total, best, diagnosis, request, STAGE_IDS,
                          chain=chain, policies=policies)


def _clamp_practice_args(rounds: int, trials_per_round: int) -> Tuple[int, int]:
    return max(2, min(12, int(rounds))), max(40, min(2000, int(trials_per_round)))


def _practice_skill(skill_id: str) -> dict:
    skill = CYBERHUB_SKILLS.get(skill_id)
    if not skill:
        raise ValueError(f"Unknown skill '{skill_id}'. Available: {list(CYBERHUB_SKILLS.keys())}")
    if skill["standalone"]:
        raise ValueError(
            f"'{skill_id}' is not part of the Assembling Christmas chain, so the practice model has nothing for it. "
            f"It carries a reference and a physics training task: `cyberstudio plan {skill_id}` prints the commands."
        )
    return skill


def estimate_practice(skill_id: str = TASK_ID, rounds: int = 4, trials_per_round: int = 240) -> dict:
    """Number of simulation trials a practice run will use, and what they cost. Known before the run starts."""
    skill = _practice_skill(skill_id)
    rounds, trials_per_round = _clamp_practice_args(rounds, trials_per_round)
    if skill["kind"] == "task":
        cem_rounds = max(2, min(8, rounds))
        trials = max(40, trials_per_round // 2)
        # Rounds 1-3 train once each and round 4 trains twice as long; five chain evaluations; two hand-off checks per policy.
        n = 5 * cem_rounds * trials * len(POLICY_ORDER) + 5 * CHAIN_RUNS + 2 * 200 * len(POLICY_ORDER)
    else:
        n = rounds * (trials_per_round + 200)
    return {"sim_trials": n, "cost_usd": round(n * COST_PER_SIM_TRIAL_USD, 2)}


def run_cem_practice(
    skill_id: str = TASK_ID,
    body_name: str = "Adam",
    rounds: int = 4,
    trials_per_round: int = 240,
    budget_usd: float = 15.0,
    human_demo_boost: float = 0.0,
    seed: Optional[int] = None,
) -> PracticeReport:
    """Practice the full Assembling Christmas chain, or one of its seven policies.

    The run is fully determined by (skill, rounds, trials_per_round, human_demo_boost, seed): the seed is drawn
    here when the caller gives none, and it is written into the report so the run can be repeated."""
    skill = _practice_skill(skill_id)
    rounds, trials_per_round = _clamp_practice_args(rounds, trials_per_round)
    est = estimate_practice(skill_id, rounds, trials_per_round)
    if est["cost_usd"] > float(budget_usd):
        raise BudgetExceeded(
            f"This practice needs about ${est['cost_usd']:.2f} ({est['sim_trials']:,} simulation trials), "
            f"more than the ${float(budget_usd):.2f} allowed for this run."
        )
    human_demo_boost = max(0.0, min(1.0, float(human_demo_boost)))
    seed = int(seed) if seed is not None else random.SystemRandom().randrange(1 << 32)
    rng = random.Random(seed)
    if skill["kind"] == "task":
        report = run_chain_practice(body_name, rounds, trials_per_round, human_demo_boost, rng)
    else:
        report = run_policy_practice(skill_id, body_name, rounds, trials_per_round, human_demo_boost, rng)
    report.seed = seed
    report.config = {"rounds": rounds, "trials_per_round": trials_per_round, "human_demo_boost": human_demo_boost}
    report.code_sha256 = code_fingerprint()
    report.result_sha256 = result_digest(report)
    report.cert_sha256 = report.result_sha256[:16]
    return report
