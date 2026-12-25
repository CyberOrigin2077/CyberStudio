"""
What a search of one cell measured, in the form it is kept and handed on.

A task that solves one cell keeps three measurements apart: the version it started from, the best candidate, and
that candidate measured a second time. It keeps one line for every round: what was decided, from which
measurement, how many candidates ran, and which measurement was the best before and after. Whoever decides the
next round is given an observation made from these and from nothing else.

Standard library only. Nothing here simulates.
"""

from typing import Any, Dict, List

from . import goal_solver as solver

SCHEMA = "cyberstudio.goal-evidence/v1"
# unverified: the best candidate was measured once. verified_simulation: measured twice, and the two agree.
# inconclusive: measured twice, and the two disagree; such a version cannot be kept.
STATUS = ("unverified", "verified_simulation", "inconclusive")
_SHOWN = ("trial_id", "final_xy_m", "lifted", "carried", "settled")


def new() -> Dict[str, Any]:
    return {"schema": SCHEMA, "status": "unverified", "allowed": solver.ALLOWED, "baseline": None, "best": None, "last_trial": None, "confirmed": None, "rounds": []}


def trial_id(rollouts: int) -> str:
    """A measurement is named by the simulation of the task it was: the 64th is trial_0064."""
    return f"trial_{int(rollouts):04d}"


def stall(rounds: List[Dict[str, Any]]) -> int:
    """How many rounds in a row, counted from the last, brought no step forward."""
    n = 0
    for row in reversed(rounds):
        if row["progress"]:
            break
        n += 1
    return n


def observation(doc: Dict[str, Any], ev: Dict[str, Any], room: int) -> Dict[str, Any]:
    """What a decision is made from: the goal, three measurements, and what is left. Nothing else of the task,
    and nothing of the machine, is in it."""
    show = lambda t: {k: t[k] for k in _SHOWN}
    last = ev["rounds"][-1]["step_scale"] if ev["rounds"] else "none"
    return {"task_id": doc["id"], "epoch": int(doc.get("epoch") or 1), "revision": int(doc.get("revision") or 1), "round": len(ev["rounds"]) + 1,
            "circle_mm": doc["goal"]["circle_mm"], "official_mm": doc["goal"]["official_mm"],
            "baseline": show(ev["baseline"]), "best": show(ev["best"]), "last_trial": show(ev["last_trial"] or ev["baseline"]),
            "remaining_search": max(0, int(room)), "rounds_left": max(0, solver.ROUNDS - len(ev["rounds"])), "used": int(doc["spent"]["rollouts"]), "last_step": last,
            "allowed": solver.ALLOWED}


def report(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The few lines of a finished task a reader checks first. Not the record of the task: that is the task itself."""
    ev = doc.get("evidence") or {}
    show = lambda t: {k: t[k] for k in _SHOWN} if t else None
    r = doc.get("result") or {}
    return {"id": doc["id"], "state": doc["state"], "exit": doc["exit"], "detail_code": doc.get("detail_code"), "evidence_status": ev.get("status"),
            "controller": doc.get("controller"), "objective": doc.get("objective"),
            "goal": {"circle_mm": doc["goal"]["circle_mm"], "official_mm": doc["goal"]["official_mm"]}, "start": {"run": doc["start"]["run"]},
            "spent": dict(doc["spent"]), "model_requests": int(doc.get("model_requests") or 0),
            "baseline": show(ev.get("baseline")), "best": show(ev.get("best")), "confirmed": show(ev.get("confirmed")), "rounds": list(ev.get("rounds") or []),
            "result": {k: r.get(k) for k in ("goal_met", "improved", "points_before", "points_after", "gained", "lost")}}
