"""
The search of one cell: shift the wrist a little around the release, and measure where the piece ends.

A task that is asked to solve one cell of a level may change two numbers of the policy it starts from, and only
in one place: the targets of the two wrist translations, in a short window around the step at which the recording
lets go. Outside that window, and on every other joint, a candidate is the version it came from, and that is
checked step by step before it is simulated. The friction of the fingertips, the piece and the checks are never
changed.

A search goes in rounds. A round is one decision: from which version (the one the task started from, or the best
one so far), in which pattern (each axis in turn, or points around), with which step (small or medium), and how
many candidates. The decision is a small object with a fixed set of fields, so that whoever makes it, a rule here
or a model later, can ask for nothing else. Every candidate of a round is one simulation in the cell of the goal.

What is measured is read at full precision. A verdict is made by the checks of the level on the raw numbers of the
rollout, once with the circle of the level and once with the circle of the goal. A number rounded for a screen
never decides a verdict.

Needs numpy and mujoco to measure. Everything else here is plain arithmetic.
"""

import copy
import math
import random
from typing import Any, Dict, List, Optional, Tuple

from . import policy as policies
from . import run as play_run
from .level import Level, PlayError

ALLOWED = "release.wrist_xy"
AXES = ("wrist_tx", "wrist_ty")
# The window, in control steps before and after the release.
BEFORE, AFTER = 8, 4
# How far a round may shift the wrist targets, in the units of an action (1 is the full range of a joint target).
SCALES = {"small": 0.08, "medium": 0.20}
DIRECTIONS = {"axis": "each wrist axis in turn, both ways", "local": "points around it"}
PARENTS = {"baseline": "the version the task started from", "best": "the best version so far"}
ROUNDS, ROUND_MAX = 4, 40
SEARCH_MAX = ROUNDS * ROUND_MAX
# Two measurements of one policy under the same conditions agree when they end this close to each other.
TOLERANCE_M = 0.0001
# While the goal is not met, a version is better only when the piece ends at least this much closer.
PROGRESS_M = 0.0001
MAY_CHANGE = ("the policy only, in one place: the targets of the two wrist translations, "
              f"from {BEFORE} control steps before the release to {AFTER} after it")
WHO = ("CyberStudio's own fixed rule: each wrist axis in turn, then points around the best version. "
       "It reads what was measured and follows the rule. It is not an agent.")
_FIELDS = ("action", "parent", "phase", "group", "direction", "step_scale", "candidates", "reason")
_REASONS = {"run_round": ("placement_offset",), "finish": ("target_reached", "plateau", "budget_limit"), "ask_user": ("scope_limit",)}


def axes(level: Level) -> Tuple[int, int]:
    """Where the two wrist translations are among the joints of the level. Refused when one is missing or twice there."""
    joints = list(level.doc["control"]["joints"])
    if any(joints.count(name) != 1 for name in AXES):
        raise PlayError(f"This level does not name each of {AXES[0]} and {AXES[1]} once, so the wrist cannot be shifted at the release.")
    return joints.index(AXES[0]), joints.index(AXES[1])


def window(level: Level) -> Tuple[int, int, int]:
    """The first step of the window, its peak (the release) and its last step. A candidate differs from the
    version it came from only strictly between the first and the last."""
    c = level.doc["control"]
    last = int(c["steps"]) + int(c["settle_steps"]) - 1
    peak = int(level.doc["timeline"]["release_step"])
    lo, hi = max(0, peak - BEFORE), min(last, peak + AFTER)
    if not lo < peak < hi:
        raise PlayError("The release of this level leaves no room for a window around it.")
    return lo, peak, hi


def parent(level: Level, doc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The schedule a search starts from. The reference alone is the schedule that adds nothing."""
    if doc is None:
        return play_run.normalize(level, policies.zero(level.doc["control"]["joints"]))
    out = play_run.normalize(level, doc)
    if out["kind"] != "schedule":
        raise PlayError("The search continues from a schedule policy, or from the reference alone.")
    return out


def _at(knots: List[Dict[str, Any]], step: int) -> List[float]:
    """What a schedule asks for at one step: between knots a straight line, before the first and after the last held."""
    if step <= knots[0]["step"]:
        return list(knots[0]["action"])
    for a, b in zip(knots, knots[1:]):
        if step <= b["step"]:
            w = (step - a["step"]) / (b["step"] - a["step"])
            return [x + w * (y - x) for x, y in zip(a["action"], b["action"])]
    return list(knots[-1]["action"])


def shifted(level: Level, base: Dict[str, Any], dx: Any, dy: Any) -> Dict[str, Any]:
    """`base` with a triangle added to the two wrist targets: nothing at the ends of the window, (dx, dy) at the
    release. The knots of `base` are kept. Raises PlayError when the shift is not allowed or the result is not a
    policy; a candidate that is refused is never simulated."""
    for value in (dx, dy):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise PlayError("A shift of the wrist is two finite numbers.")
    if math.hypot(dx, dy) > max(SCALES.values()) + 1e-9:
        raise PlayError(f"A shift of the wrist is at most {max(SCALES.values()):g} of the range of a joint target.")
    ix, iy = axes(level)
    lo, peak, hi = window(level)
    knots = {k["step"]: list(k["action"]) for k in base["knots"]}
    for step in (lo, peak, hi):
        knots.setdefault(step, _at(base["knots"], step))
    if len(knots) > policies.MAX_KNOTS:
        raise PlayError(f"This version already has too many knots to add a window to it (at most {policies.MAX_KNOTS}).")
    for step, action in knots.items():
        if lo < step < hi:
            w = (step - lo) / (peak - lo) if step <= peak else (hi - step) / (hi - peak)
            action[ix] = max(-1.0, min(1.0, action[ix] + w * dx))
            action[iy] = max(-1.0, min(1.0, action[iy] + w * dy))
    out = play_run.normalize(level, {"schema": policies.POLICY_SCHEMA, "kind": "schedule", "knots": [{"step": s, "action": knots[s]} for s in sorted(knots)]})
    within(level, base, out)
    return out


def within(level: Level, base: Dict[str, Any], child: Dict[str, Any]) -> None:
    """Raises when `child` differs from `base` outside the window, or on a joint other than the two wrist
    translations. Compared at every control step, to the last digit a policy is written with."""
    ix, iy = axes(level)
    lo, _, hi = window(level)
    c = level.doc["control"]
    slack = 4 * 10 ** -policies.DIGITS
    for step in range(int(c["steps"]) + int(c["settle_steps"])):
        a, b = _at(base["knots"], step), _at(child["knots"], step)
        for j, (x, y) in enumerate(zip(a, b)):
            if abs(x - y) > slack and (j not in (ix, iy) or not lo < step < hi):
                raise PlayError(f"A candidate may differ only on the wrist translations between steps {lo} and {hi}; this one differs on "
                                f"{c['joints'][j]} at step {step}.")


def offsets(direction: str, step_scale: str, count: int, seed: int, round_no: int) -> List[Tuple[float, float]]:
    """The shifts one round tries, in the order it tries them. The same request gives the same list. `axis` walks
    out along each axis both ways; `local` draws points inside a disc, from the seed, the round and the number of
    the candidate."""
    if direction not in DIRECTIONS or step_scale not in SCALES or not 1 <= int(count) <= ROUND_MAX:
        raise PlayError("A round names a direction, a step and between 1 and 40 candidates.")
    radius, out, seen = SCALES[step_scale], [], set()
    per = max(1, math.ceil(count / 4))
    i = 0
    while len(out) < count and i < 8 * count:
        if direction == "axis":
            reach = radius * (i // 4 + 1) / per
            x, y = ((reach, 0.0), (-reach, 0.0), (0.0, reach), (0.0, -reach))[i % 4]
        else:
            rng = random.Random(f"{int(seed)}:{int(round_no)}:{i}")
            reach, turn = radius * math.sqrt(rng.random()), 2.0 * math.pi * rng.random()
            x, y = reach * math.cos(turn), reach * math.sin(turn)
        i += 1
        point = (round(x, policies.DIGITS), round(y, policies.DIGITS))
        if point != (0.0, 0.0) and point not in seen and math.hypot(*point) <= radius + 1e-9:
            seen.add(point)
            out.append(point)
    return out


# -- measuring -------------------------------------------------------------------------------------------------------
def measure(level: Level, doc: Dict[str, Any], at: Dict[str, Any], record: bool = False) -> Dict[str, Any]:
    """One simulation of one cell, with the raw numbers of the rollout. A new policy function for every call."""
    from . import sim
    x, y = at["start_mm"]
    return play_run._rollout(level, play_run._factory(level, doc)(), sim.Scenario(dxy=(x / 1000.0, y / 1000.0), pad_friction=float(at["pad_friction"])), record=record)


def judged(level: Level, raw: Dict[str, Any], circle_mm: float) -> Dict[str, Dict[str, bool]]:
    """The checks of the level on the raw numbers: with the circle of the level, and with the circle of the goal.
    The two share nothing that can be changed."""
    checks = level.doc["score"]["checks"]
    own = copy.deepcopy(checks)
    own["placed"]["final_xy_max_m"] = float(circle_mm) / 1000.0
    return {"official": play_run.judge(raw, checks), "personal": play_run.judge(raw, own)}


def trial(level: Level, raw: Dict[str, Any], circle_mm: float, trial_id: str, **more: Any) -> Dict[str, Any]:
    """One measurement as a task keeps it: unrounded, with each check of the level said on its own."""
    v = judged(level, raw, circle_mm)
    settled = bool(raw["final_speed_m_s"] <= level.doc["score"]["checks"]["placed"]["final_speed_max_m_s"])
    return {"trial_id": trial_id, "final_xy_m": float(raw["final_xy_m"]), "final_speed_m_s": float(raw["final_speed_m_s"]),
            "lift_m": float(raw["lift_m"]), "error_max_while_held_m": float(raw["error_max_while_held_m"]),
            "turn_max_while_held_rad": float(raw["turn_max_while_held_rad"]),
            "lifted": v["personal"]["lifted"], "carried": v["personal"]["carried"], "settled": settled,
            "ok": v["personal"]["ok"], "official_ok": v["official"]["ok"], "official_placed": v["official"]["placed"], **more}


def hard(t: Dict[str, Any]) -> bool:
    """Whether the checks a shift at the release is not meant to touch hold: lifted, carried, at rest."""
    return bool(t["lifted"] and t["carried"] and t["settled"])


def regressed(new: Dict[str, Any], base: Dict[str, Any]) -> bool:
    """A candidate that breaks a check the version it came from held is refused, however close the piece ends."""
    return any(base[k] and not new[k] for k in ("lifted", "carried", "settled"))


def _key(t: Dict[str, Any]) -> Tuple[int, float, float, int]:
    return (0 if t["ok"] else 1, t["final_xy_m"], float(t.get("change") or 0.0), int(t.get("index") or 0))


def better(new: Dict[str, Any], old: Dict[str, Any]) -> bool:
    """The goal first, then the piece closer to the centre, then the smaller change, then the earlier candidate."""
    return _key(new) < _key(old)


def progress(new: Dict[str, Any], old: Dict[str, Any]) -> bool:
    """Whether `new` counts as a step forward: it meets the goal and `old` did not, or the piece ends at least a
    tenth of a millimetre closer."""
    if new["ok"] != old["ok"]:
        return bool(new["ok"])
    return old["final_xy_m"] - new["final_xy_m"] >= PROGRESS_M


def agree(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Whether two measurements of one policy say the same: the same checks hold, and the piece ends in the same place."""
    return (all(a[k] == b[k] for k in ("lifted", "carried", "settled", "ok"))
            and abs(a["final_xy_m"] - b["final_xy_m"]) <= TOLERANCE_M)


# -- deciding a round ------------------------------------------------------------------------------------------------
def check(decision: Any, observation: Dict[str, Any]) -> Dict[str, Any]:
    """A decision in the one form a task acts on, or PlayError with the reason. Whoever decides, this is what is
    allowed: one of three actions, the fixed fields, and no more candidates than the grant has room for."""
    if not isinstance(decision, dict) or sorted(decision) != sorted(_FIELDS):
        raise PlayError(f"A decision has exactly these fields: {', '.join(_FIELDS)}.")
    d = dict(decision)
    if (d["action"] not in _REASONS or d["parent"] not in PARENTS or d["phase"] != "release" or d["group"] != "wrist_xy"
            or d["direction"] not in DIRECTIONS or d["step_scale"] not in SCALES or d["reason"] not in _REASONS[d["action"]]):
        raise PlayError("A decision names an action, a parent, a direction and a step from the allowed ones, with a reason that fits the action.")
    n = d["candidates"]
    if isinstance(n, bool) or not isinstance(n, int):
        raise PlayError("candidates is a whole number.")
    if d["action"] == "run_round":
        if not 1 <= n <= min(ROUND_MAX, int(observation["remaining_search"])):
            raise PlayError(f"A round runs between 1 and {min(ROUND_MAX, int(observation['remaining_search']))} candidates now.")
    elif n != 0:
        raise PlayError("A decision that runs nothing asks for 0 candidates.")
    return d


def decide(observation: Dict[str, Any], rounds: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The rule CyberStudio's own search follows. First each wrist axis in turn from the version the task started
    from, with medium steps. After a round that got closer, small steps around the best version; after one that
    did not, medium steps around it."""
    fixed = {"phase": "release", "group": "wrist_xy"}
    room = min(ROUND_MAX, int(observation["remaining_search"]))
    if room < 1:
        return {**fixed, "action": "finish", "parent": "best", "direction": "local", "step_scale": "small", "candidates": 0, "reason": "budget_limit"}
    if not rounds:
        return {**fixed, "action": "run_round", "parent": "baseline", "direction": "axis", "step_scale": "medium", "candidates": room, "reason": "placement_offset"}
    step = "small" if rounds[-1]["progress"] else "medium"
    return {**fixed, "action": "run_round", "parent": "best", "direction": "local", "step_scale": step, "candidates": room, "reason": "placement_offset"}
