"""
A task with a budget: let a search try to do better on one challenge, and say exactly how it ended.

A person gives three things once: the goal (this piece inside this circle, in this cell of the level), what may
change (the policy, nothing else), and a budget in simulations. Inside that grant the task measures the version it
starts from, tries candidates, checks the best one again under the same conditions, and stops for one of these
reasons:

  goal_reached       a candidate meets the goal
  already_met        the version it started from already meets the goal; nothing was searched
  candidates_tried   every candidate that was allowed was tried
  budget_reached     the simulations of the grant are used up
  stopped            a person stopped it, or the program that ran it stopped (then `interrupted` is true)
  error              the program failed; this is not a result of the hand

A task climbs one of two things, and says which before it is allowed. `cell` is the cell of the goal alone: a
candidate shifts the wrist a little around the release and is one simulation there, read at full precision, so a
circle a person set steers the search (goal_solver has the rules, goal_evidence what is kept). It goes in rounds,
and each round is decided from what the round before measured. `grid` is the score of the level: every candidate
is simulated down the grid and kept when it carries
the piece in more cells. Either way the whole grid is measured before the search and again on the best
candidate, so what a version gained and lost in other cells is said. Not said, a goal with a circle of a
person's own is searched in its cell, and a goal with the circle of the level on the grid.

Every simulation counts against the budget: the first measurement, the candidates, the checks of the goal and the
final check of the best candidate. A task that is stopped keeps what it had finished and can go on later inside
the same grant, from the same place: stopping and going on gives the result an unbroken run would have given.

A task runs in a thread of the program that started it. It goes on when the page is closed and stops when that
program stops. Its state is a file, so a page that is opened again finds it, and another program can stop it.

Needs numpy and mujoco, like every score of a level.
"""

import contextlib
import hashlib
import json
import os
import random
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..agent_bridge import controller as bridge
from ..agent_bridge import grants
from ..certs import agent_block
from ..paths import HOME
from . import attempts
from . import challenge as challenges
from . import explain as explaining
from . import goal_evidence as evidence
from . import goal_solver as solver
from . import policy as policies
from . import run as play_run
from .level import Level, PlayError

SCHEMA = "cyberstudio.task/v1"
DEFAULT_ROLLOUTS, MAX_ROLLOUTS = 600, play_run.SEARCH_MAX
OFFERED = (300, 600, 1500)
# What a search climbs. `cell` is the cell of the goal alone, so it sees the circle a person set; `grid` is the
# score of the level, which is judged with the circle of the level and so cannot see another one.
MODES = {
    "cell": {"label": "Solve my challenge",
             "say": "Every candidate shifts the wrist a little around the release and is simulated once, in the cell of the goal, read at full "
                    f"precision. At most {solver.ROUNDS} rounds of at most {solver.ROUND_MAX} candidates; each round is decided from what the one before "
                    "measured. The first candidate that meets the goal ends the search and is measured again. The whole grid is measured before "
                    "and after, so what the new version costs in other cells is said."},
    "grid": {"label": "Improve across the grid",
             "say": "Every candidate is simulated down the grid and is kept when it carries the piece in more cells. The circle of the goal is "
                    "only checked on a candidate that was kept, so a circle of your own does not steer the search."},
}
# What a task that solves one cell is offered: it never spends more than two grids, two checks and four rounds.
OFFERED_CELL = (300,)
EXITS = ("goal_reached", "already_met", "candidates_tried", "budget_reached", "stopped", "error")
STATES = ("running", "completed", "no_improvement", "stopped", "error")
MAY_CHANGE = "the policy only: one offset on the joint targets, held from the first touch to the release"
RUNS_IN = ("It runs inside the CyberStudio program on this machine. Closing the page does not stop it; "
           "stopping that program does, and then it can go on from what was finished.")
# Matched whole, with fullmatch: `$` would also let a line break through at the end.
_ID = re.compile(r"t-[0-9a-f]{10}")
_KEY = re.compile(r"[A-Za-z0-9._-]{8,64}")
# Told apart from another program with the same process id after a restart.
BOOT = secrets.token_hex(4)
STALE_S = 30.0
_THREADS: Dict[str, threading.Thread] = {}
_GATE = threading.RLock()


class Busy(PlayError):
    """Another task is running on this machine. `task` is its id."""

    def __init__(self, message: str, task: str) -> None:
        super().__init__(message)
        self.task = task


class Conflict(PlayError):
    """The key of a request already names another request. `task` is the task that key started."""
    code = "key_conflict"

    def __init__(self, message: str, task: str) -> None:
        super().__init__(message)
        self.task = task


class _Stop(Exception):
    pass


@contextlib.contextmanager
def _gate(level: Level):
    """One program at a time decides whether a task may start: a lock in this process, and a lock file that every
    program with the same home waits for. Without the file two programs could each see no task and each start one."""
    with _GATE:
        where = folder(level.id)
        where.mkdir(parents=True, exist_ok=True)
        with open(where / ".lock", "a+") as handle:
            try:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)   # released when the file is closed
            except ImportError:   # no such lock on this system: the lock of this process is what is left
                pass
            yield


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def folder(level_id: str) -> Path:
    return HOME / "play" / level_id / "tasks"


def _file(level_id: str, task_id: str, kind: str = "json") -> Path:
    if not _ID.fullmatch(str(task_id or "")):
        raise PlayError("A task id looks like t-0123456789.")
    return folder(level_id) / f"{task_id}.{kind}"


def _write(target: Path, doc: Dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, target)   # a reader never sees half a file


def _read(target: Path) -> Optional[Dict[str, Any]]:
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def grid_size(level: Level) -> int:
    spec = level.doc["score"]
    return len(spec["pad_friction"]) * len(spec["starts_mm"])


def minimum(level: Level, mode: str = "grid") -> int:
    """The smallest budget a task can use: the first measurement, the final check, and room for a few candidates."""
    return 2 * grid_size(level) + 2 + solver.ROUND_MAX if mode == "cell" else 3 * grid_size(level) + 11


def mode_of(mode: Any, circle: float, official: float) -> str:
    """What a task climbs. Not said, it is the cell of the goal when the circle is a person's own, because the
    score of the grid is judged with the circle of the level and cannot see another one."""
    if mode in (None, ""):
        return "cell" if circle < official else "grid"
    if str(mode) not in MODES:
        raise PlayError('mode is "cell" (the cell of the goal) or "grid" (the whole grid).')
    return str(mode)



def _circle(level: Level, circle_mm: Any) -> Tuple[float, float]:
    official = level.doc["score"]["checks"]["placed"]["final_xy_max_m"] * 1000.0
    if circle_mm is None or circle_mm == "":
        return official, official
    try:
        circle = float(circle_mm)
    except (TypeError, ValueError, OverflowError):
        raise PlayError("circle_mm must be a number.") from None
    if not challenges.CIRCLE_MM["min"] <= circle <= official:
        raise PlayError(f"The circle of a goal is between {challenges.CIRCLE_MM['min']:g} and {official:g} mm.")
    return circle, official


def _mm(value: float) -> str:
    return f"{value:g}"


_EXACT: Dict[str, Dict[str, Any]] = {}


def exact(level: Level, challenge: Any, run: Any = None) -> Dict[str, Any]:
    """One version in one cell, measured once at full precision. A rollout that is kept holds one decimal, so a
    number that reads on the line of a circle is placed by this measurement and never by the rounded one. It is
    one simulation; the same question asked again while this program runs is answered from the first."""
    at = attempts.where(level, challenge)
    name = str(run or attempts.kept(level, at["id"])["run"])
    policy = solver.parent(level, play_run.policy_of(level, name))
    key = f"{level.fingerprint()}:{at['id']}:{policies.sha256(policy)}"
    fresh = key not in _EXACT
    if fresh:
        t = solver.trial(level, solver.measure(level, policy, at), _circle(level, None)[0], "exact")
        _EXACT[key] = {"final_xy_mm": round(t["final_xy_m"] * 1000.0, 3), "final_speed_mm_s": round(t["final_speed_m_s"] * 1000.0, 3),
                       "lifted": t["lifted"], "carried": t["carried"], "settled": t["settled"]}
    return {"challenge": at["id"], "ref": at["ref"], "run": name, **_EXACT[key], "simulations": 1 if fresh else 0}


def _context(level: Level, at: Dict[str, Any], mode: str, circle: float, start: str, policy: Any, body: Any, controller: str = "search") -> str:
    """One short name for what a task is asked to do: this version of the level, this cell, this circle, this way
    to search, this starting version with its content, this body, and who decides its rounds when that is not the
    rule of this program. A plan says it, and a request that carries it is refused when what it asks for is no
    longer what the plan said. The budget and the key are not part of it."""
    ident = {"level": level.fingerprint(), "challenge": at["id"], "mode": mode, "circle_mm": float(circle), "start": start,
             "policy": policies.sha256(policy) if policy is not None else None, "body": body}
    if controller != "search":
        ident["controller"] = controller
    return "c-" + hashlib.sha256(json.dumps(ident, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def plan(level: Level, challenge: Any, rollouts: Any = None, circle_mm: Any = None, candidates: Any = None,
         start_run: Any = None, body: Any = None, mode: Any = None, controller: Any = None) -> Dict[str, Any]:
    """What a task would do, said before it is allowed: the goal, what may change, what it climbs, the budget,
    where it runs, and who decides its rounds. Nothing is simulated. Raises PlayError when the request cannot be
    met, with the reason."""
    at = attempts.where(level, challenge)
    circle, official = _circle(level, circle_mm)
    who = attempts.body_name(body)
    mode = mode_of(mode, circle, official)
    by = str(controller or "search")
    if by != "search" and by not in bridge.ADAPTERS:
        raise PlayError('controller is "search" (the rule of this program) or "codex".')
    if by != "search" and mode != "cell":
        raise PlayError('An AI app decides the rounds of a search in the cell of the goal only (mode "cell").')
    least, grid = minimum(level, mode), grid_size(level)
    if rollouts is None or rollouts == "":
        budget = None
    else:
        try:
            budget = int(rollouts)
        except (TypeError, ValueError, OverflowError):
            raise PlayError("rollouts must be a whole number.") from None
        if not least <= budget <= MAX_ROLLOUTS:
            raise PlayError(f"A budget is between {least} and {MAX_ROLLOUTS} simulations: the first measurement and the final check take {grid} each.")
        if by != "search" and budget != grants.SCOPE["rollouts"]:
            raise PlayError(f"A task that {bridge.alias(by)} decides has a budget of {grants.SCOPE['rollouts']} simulations.")
    cap = None
    if candidates not in (None, ""):
        try:
            cap = int(candidates)
        except (TypeError, ValueError, OverflowError):
            raise PlayError("candidates must be a whole number.") from None
        if not 1 <= cap <= 1000:
            raise PlayError("The number of candidates is between 1 and 1000.")
    start = str(start_run or attempts.kept(level, at["id"], who)["run"])
    doc = play_run.policy_of(level, start)   # raises when this machine holds no such run
    if doc is not None and play_run.normalize(level, doc)["kind"] != "schedule":
        raise PlayError("The search continues from a schedule policy, or from the reference alone.")
    if mode == "cell":   # refused here, before anything is allowed, when this level has no wrist to shift at a release
        solver.axes(level)
        solver.window(level)
    may_change = solver.MAY_CHANGE if mode == "cell" else MAY_CHANGE
    most = 2 * grid + 2 + solver.SEARCH_MAX
    ms = 48
    goal = {"kind": "cell", "challenge": at["id"], "ref": at["ref"], "rung": at["rung"], "start": at["start"], "pad_friction": at["pad_friction"],
            "start_mm": at["start_mm"], "circle_mm": circle, "official_mm": official,
            "say": f"the piece ends inside the {_mm(circle)} mm circle in cell {at['id']} (fingertip friction {at['pad_friction']:g}, start {at['start'] + 1}), lifted and carried"}
    from_what = ("the person's grasp, copied as it is" if start == attempts.ORIGINAL
                 else f"run {start}, the one you named" if start_run else f"the version kept for this challenge (run {start})")
    searches = (f"the cell of the goal, one simulation for each candidate, in at most {solver.ROUNDS} rounds of at most {solver.ROUND_MAX}; "
                f"it never spends more than {most}" if mode == "cell" else f"the whole grid, {_row(level)} to {grid} simulations for each candidate")
    say = (f"Goal: {goal['say']}. May change: {may_change}. Searches: {searches}. "
           + (f"Budget: at most {budget} simulations on this machine" if budget else "Budget: not given yet")
           + (f" and at most {cap} candidate{'s' if cap != 1 else ''}" if cap else "")
           + f", the first measurement and the final check included. Starts from: {from_what}. "
           + ("Nothing is sent anywhere." if by == "search" else
              f"Decided by: {bridge.alias(by)}, in a session started for this task, at most {grants.SCOPE['model_requests']} model requests in "
              f"{grants.SCOPE['seconds']} seconds. Each request sends the measurements of the round before to its provider."))
    return {
        "challenge": at["id"], "ref": at["ref"], "goal": goal, "may_change": may_change, "start": {"run": start, "what": from_what}, "body": who,
        "mode": mode, "objective": f"{mode}_v1", "controller": by, "searches": searches, "context_id": _context(level, at, mode, circle, start, doc, who, by),
        # What a task that solves one cell can spend at most, part by part. A budget is a ceiling, not a target.
        "spend": {"baseline": grid, "goal_checks": 2, "search": solver.SEARCH_MAX, "recheck": grid, "most": most} if mode == "cell" else None,
        "modes": [{"id": name, **MODES[name], "minimum": minimum(level, name)} for name in MODES],
        "grant": {"rollouts": budget, "candidates": cap, "where": "this machine"},
        "offered": [{"rollouts": n, "about_s": round(n * ms / 1000.0)} for n in (OFFERED_CELL if mode == "cell" else OFFERED) if least <= n <= MAX_ROLLOUTS],
        "minimum": least, "maximum": MAX_ROLLOUTS, "grid": grid, "rollout_ms": ms, "say": say, "runs_in": RUNS_IN,
        "who": (f"{bridge.alias(by)} decides each round from what the round before measured. This program runs the simulations and makes every verdict."
                if by != "search" else solver.WHO if mode == "cell" else "CyberStudio's own random search. A starting point, not a solver: it knows nothing about the hand."),
    }


# -- reading tasks ---------------------------------------------------------------------------------------------------
def _alive(doc: Dict[str, Any]) -> bool:
    owner = doc.get("owner") or {}
    if owner.get("pid") == os.getpid():
        thread = _THREADS.get(doc["id"])
        return owner.get("boot") == BOOT and thread is not None and thread.is_alive()
    try:
        os.kill(int(owner.get("pid") or -1), 0)
    except (OSError, ValueError, TypeError):
        return False
    return time.time() - float(doc.get("heartbeat") or 0) < STALE_S


def _row(level: Level, mode: str = "grid") -> int:
    """The fewest simulations one candidate can take: one row of the grid, or the one cell of the goal."""
    return 1 if mode == "cell" else len(level.doc["score"]["starts_mm"])


def _reserve(level: Level, mode: str = "grid") -> int:
    """What a task never spends on candidates: the final check of the best one on the whole grid, and one check of the goal."""
    return grid_size(level) + 1


def _mode(doc: Dict[str, Any]) -> str:
    """A task written before there were two ways to search climbed the grid."""
    return doc.get("mode") or "grid"


def _room(level: Level, doc: Dict[str, Any]) -> bool:
    """Whether the grant has enough left to go on: for one more candidate and the final check, or, in the cell of
    the goal, for the checks of a candidate it already has."""
    if doc.get("detail_code") == "scope_limit":
        return False   # what stopped it is the version it starts from, and going on would measure that again
    if doc.get("agent"):
        return False   # its session ended with it, and what it was allowed was settled: a new task needs a new start
    return _left(doc) >= _reserve(level, _mode(doc)) + (0 if _mode(doc) == "cell" else _row(level))


def _left(doc: Dict[str, Any]) -> int:
    return int(doc["grant"]["rollouts"]) - int(doc["spent"]["rollouts"])


def _settle(level: Level, doc: Dict[str, Any]) -> Dict[str, Any]:
    """A task that is written as running, while nothing runs it any more, was interrupted: the program stopped.
    It is written down as stopped, with what it had finished."""
    if doc.get("state") != "running" or _alive(doc):
        return doc
    with _GATE:
        fresh = _read(_file(level.id, doc["id"])) or doc
        if fresh.get("state") != "running" or _alive(fresh):
            return fresh
        _finish(level, fresh, "stopped", interrupted=True)
        return fresh


def _view(level: Level, doc: Dict[str, Any]) -> Dict[str, Any]:
    doc = _settle(level, doc)
    left = _left(doc)
    out = {k: v for k, v in doc.items() if k not in ("owner", "heartbeat", "key")}
    out["left"] = left
    out["mode"] = _mode(doc)
    out["objective"], out["controller"] = f"{_mode(doc)}_v1", doc.get("controller") or "search"
    out["evidence_status"] = (doc.get("evidence") or {}).get("status")
    out["seq"] = int(doc.get("seq") or 0)
    if doc.get("agent"):   # who decided, and what it cost. The grant, the reservation and the account stay in the file
        a = doc["agent"]
        out["agent"] = {"target": a["target"], "alias": a["alias"], "model": a.get("model"), "ready": bool(a.get("ready")),
                        "requests": int(doc.get("model_requests") or 0), "requests_max": a["requests_max"], "seconds_max": a["seconds_max"], "turns": list(a.get("turns") or [])}
    out["can_resume"] = doc["state"] == "stopped" and _room(level, doc)
    # A stop is heard between simulations. A measurement of the whole grid that has started is one call and ends first.
    out["stopping"] = doc["state"] == "running" and _file(level.id, doc["id"], "stop").exists()
    # Where the same trial opens again: the first screen, on this task, with both versions to watch.
    out["open"] = f"/try?c={doc['ref']}&task={doc['id']}"
    for which in ("baseline", "best"):
        if out.get(which):
            out[which] = {**out[which], "first_violation": _first(level, out[which]["cell"], doc["goal"]["circle_mm"])}
    return out


def _first(level: Level, cell: Dict[str, Any], circle: float) -> Optional[Dict[str, Any]]:
    """The first check a version fails under the circle of the goal, with what was measured. Read from the cell:
    nothing is simulated, so the step is not here. `explain.for_run` reads it from a rollout."""
    row = next((r for r in explaining.rows(level, cell, circle) if not r["ok"]), None)
    return {"check": row["check"], "name": row["name"], "measured": f"{row['got']} ({row['held']})"} if row else None


def keepable(level: Level, task_id: str, run: Any) -> None:
    """Raises when `run` is the version a task found and the task says it is no better than the one it started
    from. A version that is no better never takes the place of the one a person had."""
    doc = get(level, task_id)
    best = doc.get("best") or {}
    if best.get("run") == str(run or "") and doc.get("evidence_status") == "inconclusive":
        raise PlayError(f"Task {doc['id']} measured this version twice and the two measurements disagree, so it is not confirmed and cannot be kept. Nothing was changed.")
    if best.get("run") == str(run or "") and not (doc.get("result") or {}).get("improved"):
        raise PlayError(f"Task {doc['id']} found no better version than the one it started from, so nothing takes its place. Nothing was changed.")


def get(level: Level, task_id: str) -> Dict[str, Any]:
    doc = _read(_file(level.id, task_id))
    if not doc:
        raise PlayError(f"No task {task_id} on this machine.")
    return _view(level, doc)


def _all(level: Level) -> List[Dict[str, Any]]:
    where = folder(level.id)
    files = sorted((p for p in where.glob("t-*.json") if _ID.fullmatch(p.stem)), key=lambda p: p.stat().st_mtime, reverse=True) if where.is_dir() else []
    return [doc for doc in (_read(p) for p in files[:60]) if doc and doc.get("schema") == SCHEMA]


def tasks(level: Level, challenge: Any = None, body: Any = None, limit: int = 12, circle_mm: Any = None) -> List[Dict[str, Any]]:
    """The tasks kept on this machine, newest first. With a circle, only the ones whose goal is that circle."""
    cid = attempts.where(level, challenge)["id"] if challenge else None
    who = attempts.body_name(body)
    try:
        goal = None if circle_mm is None or circle_mm == "" else float(circle_mm)
    except (TypeError, ValueError, OverflowError):
        raise PlayError("circle_mm must be a number.") from None
    out = [d for d in _all(level) if (cid is None or d.get("challenge") == cid) and (body is None or d.get("body") == who)
           and (goal is None or abs(float((d.get("goal") or {}).get("circle_mm") or 0.0) - goal) < 1e-6)]
    return [_view(level, d) for d in sorted(out, key=lambda d: d.get("created", 0), reverse=True)[:max(1, int(limit))]]


def latest(level: Level, challenge: Any = None, body: Any = None, circle_mm: Any = None) -> Optional[Dict[str, Any]]:
    found = tasks(level, challenge, body, limit=1, circle_mm=circle_mm)
    return found[0] if found else None


def shown(level: Level, challenge: Any, body: Any = None, circle_mm: Any = None) -> Optional[Dict[str, Any]]:
    """The task a page that shows one circle is handed: the one that runs on this challenge now, so every page of
    the challenge can watch it and stop it, else the newest one whose goal is that circle. The result of one goal
    is never handed to a page of another."""
    cid, now = attempts.where(level, challenge)["id"], running(level)
    if now and now.get("challenge") == cid and (body is None or now.get("body") == attempts.body_name(body)):
        return _view(level, now)
    return latest(level, challenge, body, circle_mm)


def others(level: Level, challenge: Any, body: Any = None, skip: Any = None, limit: int = 6) -> List[Dict[str, Any]]:
    """The other tasks of a challenge, newest first: the goal each one had, how it ended and the link that opens it.
    A page that shows the task of one goal still names the rest."""
    rows = [t for t in tasks(level, challenge, body, limit=limit + 1) if t["id"] != skip][:limit]
    return [{"id": t["id"], "circle_mm": t["goal"]["circle_mm"], "state": t["state"], "exit": t.get("exit"),
             "met": bool(t.get("best") and t["best"]["verdict"]["ok"]), "improved": bool((t.get("result") or {}).get("improved")),
             "open": t["open"]} for t in rows]


def running(level: Level) -> Optional[Dict[str, Any]]:
    """The task that runs on this machine now, in this program or another one."""
    return next((d for d in (_settle(level, d) for d in _all(level) if d.get("state") == "running") if d.get("state") == "running"), None)


# -- one task from start to end --------------------------------------------------------------------------------------
def _event(doc: Dict[str, Any], what: str, say: str, **more: Any) -> None:
    # Every event of a task has a number, one more than the one before, so a reader can ask for what is new.
    doc["seq"] = int(doc.get("seq") or len(doc["events"])) + 1
    doc["events"].append({"seq": doc["seq"], "t": _now(), "what": what, "say": say, "rollouts": doc["spent"]["rollouts"], **more})
    doc["events"] = doc["events"][-60:]


def _save(level: Level, doc: Dict[str, Any]) -> None:
    doc["heartbeat"] = time.time()
    doc["updated_utc"] = _now()
    _write(_file(level.id, doc["id"]), doc)


def _verdict(level: Level, cell: Dict[str, Any], circle: float) -> Dict[str, bool]:
    return challenges.judge(cell, level.doc["score"]["checks"], circle)


def _version(level: Level, got: Dict[str, Any], at: Dict[str, Any], circle: float) -> Dict[str, Any]:
    """One scored version as a task keeps it: its run, its attempt in the index, the grid and the cell of the goal."""
    cell = attempts.cell_of(got["score"], at)
    return {"run": got["run"], "attempt": got["attempt"]["id"], "points": got["score"]["points"], "of": got["score"]["of"], "grid": got["score"]["grid"],
            "cell": cell, "verdict": _verdict(level, cell, circle),
            "official": _verdict(level, cell, level.doc["score"]["checks"]["placed"]["final_xy_max_m"] * 1000.0), "replay": got["attempt"]["replay"]["data"]}


def fitness(level: Level, doc: Dict[str, Any], budget: int, tick: Callable[[], None]) -> Tuple[float, bool]:
    """What `run._fitness` computes, with `tick` called after every simulation, so that the budget is counted as
    it is spent and a stop is heard at once. The second value is False when the budget ran out first."""
    import math
    from . import sim
    spec, factory = level.doc["score"], play_run._factory(level, doc)
    total, used = 0.0, 0
    for pad in spec["pad_friction"]:
        passed, near = 0, 0.0
        for x, y in spec["starts_mm"]:
            if used >= budget:
                return total, False
            raw = play_run._rollout(level, factory(), sim.Scenario(dxy=(x / 1000.0, y / 1000.0), pad_friction=float(pad)))
            used += 1
            tick()
            passed += int(play_run.judge(raw, spec["checks"])["ok"])
            near += (0.3 * min(raw["lift_m"] / raw["lift_ref_m"], 1.0) + 0.2 * math.exp(-raw["error_max_while_held_m"] / 0.03)
                     + 0.2 * math.exp(-raw["turn_max_while_held_rad"] / math.radians(spec["checks"]["carried"]["turn_max_deg"])))
        total += passed + near / len(spec["starts_mm"])
        if passed == 0:
            break
    return total, True


def _one_cell(level: Level, doc: Dict[str, Any], at: Dict[str, Any]) -> Dict[str, Any]:
    """One simulation of one cell, measured the way a score measures it."""
    from . import sim
    spec = level.doc["score"]
    x, y = at["start_mm"]
    raw = play_run._rollout(level, play_run._factory(level, doc)(), sim.Scenario(dxy=(x / 1000.0, y / 1000.0), pad_friction=float(at["pad_friction"])))
    return play_run._cell(raw, play_run.judge(raw, spec["checks"]), at["pad_friction"], at["start"])


def _compare(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The version the task started from and the best one it found, under the same conditions."""
    base, best = doc["baseline"], doc["best"]
    out = {"improved": False, "goal_met": bool(base and base["verdict"]["ok"]), "keep": "original", "run": base["run"] if base else doc["start"]["run"],
           "points_before": base["points"] if base else None, "points_after": None, "gained": [], "lost": [], "same": ["level version", "every start", "every fingertip friction", "the checks", "the circle of the goal"]}
    if not base or not best:
        return out
    rank = lambda v: (int(v["verdict"]["ok"]), v["points"])
    for r, (row_a, row_b) in enumerate(zip(base["grid"], best["grid"])):
        for s, (a, b) in enumerate(zip(row_a, row_b)):
            if a != b:
                out["gained" if b else "lost"].append([r, s])
    out["points_after"] = best["points"]
    # A task that searched the cell of the goal is judged there, on the two measurements at full precision, and
    # the points of the grid are said beside it. A task that searched the grid is judged by the goal, then its points.
    if _mode(doc) == "cell":
        ahead = bool(base.get("trial") and best.get("trial") and solver.progress(best["trial"], base["trial"])
                     and (doc.get("evidence") or {}).get("status") == "verified_simulation")
    else:
        ahead = rank(best) > rank(base)
    if ahead:
        out.update(improved=True, goal_met=bool(best["verdict"]["ok"]), keep="new", run=best["run"])
    return out


def _say(level: Level, doc: Dict[str, Any]) -> str:
    spent, grant, r = doc["spent"], doc["grant"], doc["result"]
    goal, tried = doc["goal"], doc["progress"]["candidates"]
    used = f"{spent['rollouts']} of {grant['rollouts']} simulations, the first measurement and the checks included"
    cands = f"{tried} candidate{'s' if tried != 1 else ''}"
    if r["improved"]:
        best = doc["best"]
        found = (f"The best version found scores {best['points']} of {best['of']} on the grid (it was {r['points_before']})"
                 + (f" and loses {len(r['lost'])} cell{'s' if len(r['lost']) != 1 else ''} it held before" if r["lost"] else "") + ". ")
        if _mode(doc) == "cell":
            was, now = _first(level, doc["baseline"]["cell"], goal["circle_mm"]), _first(level, best["cell"], goal["circle_mm"])
            there = ("passes every check" if not now else f"still fails the check \"{now['name']}\": {now['measured']}")
            found = (f"In the cell of the goal the best version found {there}" + (f". The one it started from failed the check \"{was['name']}\": {was['measured']}" if was else "")
                     + ". " + found.replace("The best version found scores", "On the whole grid it scores").replace(" on the grid (", " ("))
    elif doc["progress"]["kept"] and not doc["best"]:
        found = "A candidate looked better while searching and was not checked on the whole grid yet. The version you had is unchanged. "
    elif doc["progress"]["kept"]:
        found = "A candidate looked better while searching, and the check on the whole grid says it is not. The version you had is unchanged. "
    else:
        found = "No better version was found. The version you had is unchanged. "
    exit_, detail = doc["exit"], doc.get("detail_code")
    rounds = len((doc.get("evidence") or {}).get("rounds") or [])
    if detail == "inconclusive":
        ev = doc["evidence"]
        return (f"The best candidate was measured twice under the same conditions and the two measurements disagree: the piece ended "
                f"{ev['best']['final_xy_m'] * 1000.0:.2f} mm from the centre, then {ev['confirmed']['final_xy_m'] * 1000.0:.2f} mm. The result is not "
                f"confirmed, so nothing can be kept. The version you had is unchanged. It took {cands} and {used}.")
    if detail == "scope_limit":
        fails = _first(level, doc["baseline"]["cell"], goal["circle_mm"])
        return (f"The version this task started from fails before the release: the check \"{fails['name']}\" ({fails['measured']}). "
                f"This task may only shift the wrist at the release, and that cannot repair it, so nothing was searched. "
                f"Start from another grip. It took {used}.")
    if exit_ == "goal_reached":
        return f"The goal is met: {goal['say']}. It took {cands} and {used}. " + found
    if exit_ == "already_met":
        return f"The version this task started from already meets the goal, so nothing was searched. It took {used}."
    if exit_ == "candidates_tried" and detail in ("plateau", "round_limit"):
        why = ("Two rounds in a row brought the piece no closer, so the search ended" if detail == "plateau"
               else f"All {solver.ROUNDS} rounds were run")
        return f"{why}: {cands} in {rounds} round{'s' if rounds != 1 else ''}, {used}. " + found + ("" if r["goal_met"] else "The goal is not met.")
    if exit_ == "candidates_tried" and detail == "request_limit":
        return (f"All {doc['agent']['requests_max']} model requests of this task were used, so no further round was asked for: {cands} in {rounds} "
                f"round{'s' if rounds != 1 else ''}, {used}. " + found + ("" if r["goal_met"] else "The goal is not met."))
    if exit_ == "candidates_tried" and detail == "model_finish":
        return (f"{doc['agent']['alias']} ended the search after {rounds} round{'s' if rounds != 1 else ''}: it judged that another round would bring the piece "
                f"no closer. {cands}, {used}. " + found + ("" if r["goal_met"] else "The goal is not met."))
    if exit_ == "candidates_tried":
        return f"Every candidate that was allowed was tried: {cands}, {used}. " + found + ("" if r["goal_met"] else "The goal is not met.")
    if exit_ == "budget_reached":
        return f"The budget is used up: {used}, {cands} tried. " + found + ("" if r["goal_met"] else "The goal is not met.")
    if exit_ == "stopped" and doc.get("pause_reason") and not doc.get("interrupted"):
        return (f"Paused: {doc['pause_reason']} It took {used}, {cands} tried. What was finished is kept. " + found
                + "This task does not go on by itself: a new one needs a new start.")
    if exit_ == "stopped":
        lead = "The program that ran this task stopped" if doc.get("interrupted") else "Stopped by hand"
        left = _left(doc)
        return (f"{lead} after {used}, {cands} tried. What was finished is kept. " + found
                + (f"{left} simulations of this grant are left: the task can go on from here." if _room(level, doc)
                   else "A task that an AI app decides does not go on after a stop: a new one needs a new start." if doc.get("agent") else "The grant has too little left to go on."))
    return f"The task failed: {doc.get('error') or 'no message'}. This is a failure of the program, not a result of the hand. What was finished before is kept."


def _by(doc: Dict[str, Any]) -> str:
    """Who decided the rounds of a task, when it was not the rule of this program, and how often it was asked."""
    agent = doc.get("agent")
    if not agent:
        return ""
    n = int(doc.get("model_requests") or 0)
    return (f" The rounds were decided by {agent['alias']}: {n} model request{'s' if n != 1 else ''} of at most {agent['requests_max']}." if n
            else f" {agent['alias']} was not asked anything.")


def _close(doc: Dict[str, Any]) -> None:
    """End the session of a task that an AI app decided, and give back what it did not use of what it was allowed."""
    try:
        bridge.release(doc["id"])
        grants.settle(doc["id"], int(doc["spent"]["rollouts"]), int(doc.get("model_requests") or 0))
    except Exception:   # the task has ended either way; what is still held is settled when the grants are read next
        pass


def _finish(level: Level, doc: Dict[str, Any], exit_: str, interrupted: bool = False, error: str = "") -> None:
    doc["exit"], doc["interrupted"], doc["error"] = exit_, interrupted, error or None
    doc["result"] = _compare(doc)
    doc["state"] = ("stopped" if exit_ == "stopped" else "error" if exit_ == "error"
                    else "completed" if doc["result"]["improved"] or doc["result"]["goal_met"] else "no_improvement")
    doc["progress"]["phase"] = "done"
    doc["exit_say"] = (_say(level, doc).strip() + _by(doc)).strip()
    doc["finished_utc"] = _now()
    _event(doc, exit_, doc["exit_say"])
    _save(level, doc)
    try:
        _file(level.id, doc["id"], "stop").unlink()
    except OSError:
        pass


def _precise(version: Dict[str, Any], t: Dict[str, Any], circle: float) -> None:
    """Put one measurement at full precision in place of the rounded cell of a score: the verdicts of a task that
    solves one cell are made on what was measured, never on a number rounded for a screen."""
    version["trial"] = t
    version["cell"] = {**version["cell"], "final_xy_mm": round(t["final_xy_m"] * 1000.0, 3), "final_speed_mm_s": round(t["final_speed_m_s"] * 1000.0, 3)}
    placed = bool(t["settled"] and t["final_xy_m"] <= circle / 1000.0)
    version["verdict"] = {"lifted": t["lifted"], "carried": t["carried"], "placed": placed, "ok": t["ok"]}
    version["official"] = {"lifted": t["lifted"], "carried": t["carried"], "placed": t["official_placed"], "ok": t["official_ok"]}


def _run_cell(level: Level, doc: Dict[str, Any]) -> None:
    """A task that solves one cell: measure the version it starts from, decide a round, run it, and decide the
    next one from what was measured. The best candidate is measured a second time before the whole grid."""
    tid, grid = doc["id"], grid_size(level)
    at = attempts.where(level, doc["goal"]["challenge"])
    circle, spent, progress, ev = doc["goal"]["circle_mm"], doc["spent"], doc["progress"], doc["evidence"]
    source = {**doc["source"], "via": "task"}
    stop_file, ckpt_file = _file(level.id, tid, "stop"), _file(level.id, tid, "ckpt")
    mm = lambda t: f"{t['final_xy_m'] * 1000.0:.2f} mm"
    # The session of an AI app that decides the rounds, when this task has one. Without it the rule of this program decides.
    agent = doc.get("agent")

    def count(kind: str, n: int = 1) -> None:
        spent[kind] += n
        spent["rollouts"] += n
        progress["rollouts"] = spent["rollouts"]

    def late() -> None:
        # The time a session was allowed ends the task where it is: nothing more is measured, not even a second time.
        if agent and bridge.overtime(doc):
            raise bridge.Pause("time_limit", f"The {agent['seconds_max']} seconds this task was allowed have passed.")

    def decide(seen_by: Dict[str, Any]) -> Dict[str, Any]:
        if not agent:
            return solver.check(solver.decide(seen_by, ev["rounds"]), seen_by)
        try:
            return bridge.decide(doc, seen_by, solver.check, stop_file.exists, _event, lambda: _save(level, doc))
        except bridge.Stopped:
            raise _Stop() from None

    def one(policy: Dict[str, Any], kind: str, **more: Any) -> Dict[str, Any]:
        # A stop is heard before every simulation, not on a timer.
        if stop_file.exists():
            raise _Stop()
        late()
        raw = solver.measure(level, policy, at)
        count(kind)
        return solver.trial(level, raw, circle, evidence.trial_id(spent["rollouts"]), **more)

    def whole(policy: Any, role: str, parent: Optional[str] = None) -> Dict[str, Any]:
        # One call that cannot be stopped cell by cell. It is said to be under way, and a stop waits for it.
        if stop_file.exists():
            raise _Stop()
        late()
        progress["in_flight"] = grid
        _save(level, doc)
        got = attempts.scored(level, policy, source=source, challenge=at["id"], body=doc["body"], task=tid, role=role, parent=parent)
        progress["in_flight"] = 0
        count("baseline" if role == "baseline" else "recheck", grid)
        return _version(level, got, at, circle)

    start_doc = play_run.policy_of(level, doc["start"]["run"])
    base_policy = solver.parent(level, start_doc)
    reason, paused = None, None
    try:
        if doc["baseline"] is None:
            progress["phase"] = "baseline"
            doc["baseline"] = whole(start_doc, "baseline")
            b = doc["baseline"]
            _event(doc, "baseline", f"Measured the version it starts from on the whole grid: {b['points']} of {b['of']}.", run=b["run"])
            _save(level, doc)
        if ev["baseline"] is None:
            progress["phase"] = "measure"
            rounded = doc["baseline"]["cell"]
            t = one(base_policy, "goal_checks", change=0.0, index=0)
            if (t["lifted"], t["carried"]) != (rounded["lifted"], rounded["carried"]) or abs(t["final_xy_m"] * 1000.0 - rounded["final_xy_mm"]) > 0.15:
                ev.update(best={**t, "final_xy_m": rounded["final_xy_mm"] / 1000.0}, confirmed=t, status="inconclusive")
                doc["detail_code"] = "inconclusive"
                return _finish(level, doc, "error", error="two measurements of the version the task starts from disagree")
            _precise(doc["baseline"], t, circle)
            ev.update(baseline=t, best=t, last_trial=t)
            fails = _first(level, doc["baseline"]["cell"], circle)
            _event(doc, "measured", "Measured it once more in the cell of the goal, at full precision: "
                   + (f"the first check that fails is \"{fails['name']}\": {fails['measured']}. The piece ends {mm(t)} from the centre." if fails
                      else f"every check holds, the piece ends {mm(t)} from the centre, inside the {_mm(circle)} mm circle."), trial=t["trial_id"])
            _save(level, doc)
        base = ev["baseline"]
        if base["ok"]:
            ev["status"] = "verified_simulation"
            return _finish(level, doc, "already_met")
        if not solver.hard(base):
            doc["detail_code"] = "scope_limit"
            doc["pause_reason"] = "The version this task starts from fails before the release. Start from another grip."
            return _finish(level, doc, "stopped")

        ck = _read(ckpt_file) or {"best": None, "offset": [0.0, 0.0], "seen": [], "trials": [], "round": None, "kept": 0}
        while reason is None and not ev["best"]["ok"]:
            cur = ck["round"]
            if cur is None:
                if len(ev["rounds"]) >= solver.ROUNDS:
                    reason = "round_limit"
                    break
                if evidence.stall(ev["rounds"]) >= 2:
                    reason = "plateau"
                    break
                room = min(solver.SEARCH_MAX - spent["search"], _left(doc) - _reserve(level, "cell"))
                if room < 1:
                    reason = "budget_limit"
                    break
                seen_by = evidence.observation(doc, ev, room)
                try:
                    decision = decide(seen_by)
                except bridge.Pause as exc:
                    if exc.code == "time_limit":
                        raise
                    # No further round is asked for. The best candidate so far is still measured again below.
                    reason, paused = exc.code, None if exc.code == "request_limit" else exc
                    break
                if decision["action"] != "run_round" and agent:
                    asks = decision["action"] == "ask_user"
                    _event(doc, "decision_accepted", f"{agent['alias']} chose to " + ("ask you: what is wanted needs a change outside what this task may do."
                                                                                     if asks else "end the search: it expects no gain from another round."), round=seen_by["round"])
                    reason = "needs_user" if asks else "model_finish"
                    paused = bridge.Pause(reason, f"{agent['alias']} says the goal needs a change outside what this task may do, which is the wrist at the release.") if asks else None
                    break
                if decision["action"] != "run_round":
                    reason = decision["reason"]
                    break
                from_best = decision["parent"] == "best" and ck["best"] is not None
                cur = {"round": len(ev["rounds"]) + 1, "decision": decision, "observed": seen_by["last_trial"]["trial_id"],
                       "parent_policy": ck["best"] if from_best else base_policy, "parent_offset": ck["offset"] if from_best else [0.0, 0.0],
                       "parent_trial": (ev["best"] if from_best else base)["trial_id"], "next": 0, "done": 0, "refused": 0,
                       "best_before": ev["best"]["trial_id"], "progress": False}
                ck["round"] = cur
                doc["revision"] = int(doc.get("revision") or 1) + 1
                _event(doc, "decision_accepted" if agent else "round",
                       (f"{agent['alias']} chose round {cur['round']}" if agent else f"Round {cur['round']}") + f": up to {decision['candidates']} candidates from {solver.PARENTS['best' if from_best else 'baseline']} "
                                     f"({cur['parent_trial']}), {solver.DIRECTIONS[decision['direction']]}, {decision['step_scale']} steps. "
                                     f"Decided from {cur['observed']}: the piece ended {mm(seen_by['last_trial'])} from the centre.", round=cur["round"])
                _write(ckpt_file, ck)
            decision = cur["decision"]
            tries = solver.offsets(decision["direction"], decision["step_scale"], decision["candidates"], int(doc["seed"]), cur["round"])
            progress.update(phase="search", round=cur["round"])
            while cur["next"] < len(tries) and not ev["best"]["ok"]:
                if _left(doc) < _reserve(level, "cell") + 1 or spent["search"] >= solver.SEARCH_MAX:
                    reason = "budget_limit"
                    break
                dx, dy = tries[cur["next"]]
                cur["next"] += 1
                try:
                    cand = solver.shifted(level, cur["parent_policy"], dx, dy)
                except PlayError:
                    cur["refused"] += 1   # a candidate that is not allowed is not simulated
                    continue
                sha = policies.sha256(cand)
                if sha in ck["seen"]:
                    continue   # tried before in this task
                total = [round(cur["parent_offset"][0] + dx, policies.DIGITS), round(cur["parent_offset"][1] + dy, policies.DIGITS)]
                t = one(cand, "search", round=cur["round"], index=len(ck["trials"]) + 1, shift=[dx, dy], change=round((total[0] ** 2 + total[1] ** 2) ** 0.5, policies.DIGITS))
                ck["seen"].append(sha)
                ck["trials"].append(t)
                cur["done"] += 1
                ev["last_trial"] = t
                if solver.regressed(t, base):
                    t["refused"] = "a check that held before the release no longer holds"
                elif solver.better(t, ev["best"]):
                    forward = solver.progress(t, ev["best"])
                    cand["note"] = f"task {tid}, wrist shifted at the release, seed {int(doc['seed'])}, round {cur['round']}, candidate {t['index']}"
                    ck.update(best=cand, offset=total)
                    ev["best"] = t
                    if forward:
                        ck["kept"] += 1
                        cur["progress"] = True
                        _event(doc, "better", f"Candidate {t['index']} ({t['trial_id']}) ends {mm(t)} from the centre: "
                                              + (f"inside the {_mm(circle)} mm circle, every check holds." if t["ok"] else "closer, the goal is not met yet."),
                               candidate=t["index"], trial=t["trial_id"])
                progress.update(candidates=len(ck["trials"]), kept=ck["kept"], best_mm=round(ev["best"]["final_xy_m"] * 1000.0, 3))
                _write(ckpt_file, ck)
                _save(level, doc)
            ev["rounds"].append({"round": cur["round"], "parent": decision["parent"], "parent_trial": cur["parent_trial"], "observed": cur["observed"],
                                 "direction": decision["direction"], "step_scale": decision["step_scale"], "asked": decision["candidates"], "done": cur["done"],
                                 "refused": cur["refused"], "best_before": cur["best_before"], "best_after": ev["best"]["trial_id"], "progress": cur["progress"],
                                 "ended": "target_reached" if ev["best"]["ok"] else reason or "round_done", **({"by": agent["target"]} if agent else {})})
            ck["round"] = None
            doc["revision"] = int(doc.get("revision") or 1) + 1
            _write(ckpt_file, ck)
            _save(level, doc)
        if ev["best"]["ok"]:
            reason = "target_reached"

        if ck["best"] is not None and solver.progress(ev["best"], base):
            if ev["confirmed"] is None:
                progress["phase"] = "confirm"
                _save(level, doc)
                again = one(ck["best"], "goal_checks", change=ev["best"]["change"], index=ev["best"]["index"])
                ev["confirmed"] = again
                ev["status"] = "verified_simulation" if solver.agree(again, ev["best"]) else "inconclusive"
                _event(doc, "confirmed", f"Measured the best candidate again under the same conditions ({again['trial_id']}): {mm(again)} from the centre. "
                       + ("The two measurements agree." if ev["status"] == "verified_simulation" else "The two measurements disagree."), trial=again["trial_id"])
                _save(level, doc)
            if ev["status"] == "inconclusive":
                doc["detail_code"] = "inconclusive"
                return _finish(level, doc, "error", error="two measurements of the best candidate disagree")
            if doc["best"] is None:
                progress["phase"] = "recheck"
                doc["best"] = whole(ck["best"], "recheck", parent=doc["baseline"]["attempt"])
                _precise(doc["best"], ev["confirmed"], circle)
                best = doc["best"]
                _event(doc, "recheck", f"Measured it on the whole grid: {best['points']} of {best['of']} (the version it started from: {doc['baseline']['points']}).", run=best["run"])
    except _Stop:
        doc["detail_code"] = None
        if agent:   # whatever the session still sends belongs to an epoch that is over
            doc["epoch"] = int(doc.get("epoch") or 1) + 1
        return _finish(level, doc, "stopped")
    except bridge.Pause as exc:   # the time is up: what was finished is kept as it is, not measured again
        doc["detail_code"], doc["pause_reason"] = exc.code, exc.say
        return _finish(level, doc, "stopped")
    doc["detail_code"] = reason
    if paused is not None:
        doc["pause_reason"] = paused.say
        return _finish(level, doc, "stopped")
    _finish(level, doc, {"target_reached": "goal_reached", "budget_limit": "budget_reached"}.get(reason, "candidates_tried"))


def _run(level: Level, doc: Dict[str, Any]) -> None:
    if _mode(doc) == "cell":
        return _run_cell(level, doc)
    tid, grid, grant = doc["id"], grid_size(level), doc["grant"]
    reserve, row = _reserve(level), _row(level)
    at = attempts.where(level, doc["goal"]["challenge"])
    circle, spent, progress = doc["goal"]["circle_mm"], doc["spent"], doc["progress"]
    source = {**doc["source"], "via": "task"}
    stop_file, ckpt_file = _file(level.id, tid, "stop"), _file(level.id, tid, "ckpt")
    asked = lambda: stop_file.exists()
    last = [0.0]

    def tick(kind: str = "search") -> None:
        spent[kind] += 1
        spent["rollouts"] += 1
        progress["rollouts"] = spent["rollouts"]
        if time.time() - last[0] > 0.35:
            last[0] = time.time()
            _save(level, doc)
            if asked():
                raise _Stop()

    def whole(policy: Any, role: str, parent: Optional[str] = None) -> Dict[str, Any]:
        got = attempts.scored(level, policy, source=source, challenge=at["id"], body=doc["body"], task=tid, role=role, parent=parent)
        spent["baseline" if role == "baseline" else "recheck"] += grid
        spent["rollouts"] += grid
        progress["rollouts"] = spent["rollouts"]
        return _version(level, got, at, circle)

    def recheck(ck: Dict[str, Any]) -> None:
        """The best candidate on the whole grid, under the conditions the first measurement was made in."""
        if not ck.get("kept") or ck.get("checked") == policies.sha256(ck["best"]):
            return
        progress["phase"] = "recheck"
        _save(level, doc)
        doc["best"] = whole(ck["best"], "recheck", parent=doc["baseline"]["attempt"])
        ck["checked"] = policies.sha256(ck["best"])
        _write(ckpt_file, ck)
        best = doc["best"]
        _event(doc, "recheck", f"Checked again on the whole grid: {best['points']} of {best['of']} (the version it started from: {doc['baseline']['points']}). "
                               f"In the cell of the goal the piece ends {best['cell']['final_xy_mm']} mm from the centre.", run=best["run"])

    start_doc = play_run.policy_of(level, doc["start"]["run"])
    if doc["baseline"] is None:
        progress["phase"] = "baseline"
        _save(level, doc)
        doc["baseline"] = whole(start_doc, "baseline")
        base = doc["baseline"]
        _event(doc, "baseline", f"Measured the version it starts from: {base['points']} of {base['of']} on the grid. In the cell of the goal the piece rose "
                                f"{base['cell']['lift_mm']} mm and ends {base['cell']['final_xy_mm']} mm from the centre: {'inside' if base['verdict']['ok'] else 'the goal is not met'}.", run=base["run"])
        _save(level, doc)
        if base["verdict"]["ok"]:
            return _finish(level, doc, "already_met")
    if asked():
        return _finish(level, doc, "stopped")

    ck = _read(ckpt_file) or {}
    rng = random.Random()
    n = len(level.doc["control"]["joints"])
    exit_ = None
    try:
        progress["phase"] = "search"
        if "best_fit" not in ck:
            best = play_run.normalize(level, start_doc) if start_doc is not None else play_run._template(level)
            fit, complete = fitness(level, best, _left(doc) - reserve, tick)
            if not complete:
                exit_ = "budget_reached"
            else:
                rng.seed(int(doc["seed"]))
                ck = {"best": best, "best_fit": fit, "sigma": 0.25, "tried": 0, "kept": 0, "rng": rng.getstate(), "checked": None}
                _write(ckpt_file, ck)
        while exit_ is None:
            if grant["candidates"] is not None and ck["tried"] >= grant["candidates"]:
                exit_ = "candidates_tried"
                break
            allow = _left(doc) - reserve
            if allow < row:
                exit_ = "budget_reached"
                break
            state = ck["rng"]
            rng.setstate((state[0], tuple(state[1]), state[2]))
            change = [rng.gauss(0.0, ck["sigma"]) for _ in range(n)]
            cand = json.loads(json.dumps(ck["best"]))
            for i in play_run._moved(cand):
                cand["knots"][i]["action"] = [round(max(-1.0, min(1.0, a + d)), policies.DIGITS) for a, d in zip(cand["knots"][i]["action"], change)]
            fit, complete = fitness(level, cand, allow, tick)
            if not complete:
                exit_ = "budget_reached"
                break
            ck["tried"] += 1
            ck["rng"] = rng.getstate()
            met = False
            if fit > ck["best_fit"]:
                cand["note"] = f"task {tid}, random search, seed {int(doc['seed'])}, candidate {ck['tried']}"
                ck.update(best=cand, best_fit=fit, kept=ck["kept"] + 1, sigma=min(0.5, ck["sigma"] * 1.2))
                cell = _one_cell(level, cand, at)
                tick("goal_checks")
                met = _verdict(level, cell, circle)["ok"]
                _event(doc, "better", f"Candidate {ck['tried']} carries the piece on more of the grid. In the cell of the goal it rose {cell['lift_mm']} mm and ends "
                                      f"{cell['final_xy_mm']} mm from the centre: {'inside the ' + _mm(circle) + ' mm circle' if met else 'the goal is not met'}.", candidate=ck["tried"])
            else:
                ck["sigma"] = max(0.03, ck["sigma"] * 0.93)
            _write(ckpt_file, ck)
            progress.update(candidates=ck["tried"], kept=ck["kept"], best_fitness=round(ck["best_fit"], 3))
            if met:
                exit_ = "goal_reached"
    except _Stop:
        exit_ = "stopped"
    ck = _read(ckpt_file) or ck   # an unfinished candidate is dropped: going on draws it again
    if ck:
        progress.update(candidates=ck.get("tried", 0), kept=ck.get("kept", 0))
        recheck(ck)
    _finish(level, doc, exit_ or "stopped")


def _work(level: Level, task_id: str) -> None:
    doc = _read(_file(level.id, task_id))
    try:
        _run(level, doc)
    except Exception as exc:   # whatever goes wrong is an error of the task, said as one, and never a result
        _finish(level, doc, "error", error=f"{type(exc).__name__}: {exc}")
    finally:
        _THREADS.pop(task_id, None)
        if doc and doc.get("agent"):
            _close(doc)


def _launch(level: Level, doc: Dict[str, Any], wait: bool) -> None:
    doc["owner"] = {"pid": os.getpid(), "boot": BOOT}
    thread = threading.Thread(target=_work, args=(level, doc["id"]), name=f"cyberstudio-task-{doc['id']}", daemon=True)
    _THREADS[doc["id"]] = thread
    _save(level, doc)
    thread.start()
    if wait:
        thread.join()


def start(level: Level, challenge: Any, rollouts: Any, circle_mm: Any = None, candidates: Any = None, seed: Any = 0, start_run: Any = None,
          body: Any = None, source: Optional[Dict[str, Any]] = None, key: Any = None, wait: bool = False, mode: Any = None,
          context_id: Any = None, controller: Any = None, agent: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Start a task inside the grant it is given. A second request for the same goal while a task for it runs gets
    that task back, marked `deduped`: asking twice starts one. A request for another goal never gets the task of
    this one: it is refused while that task runs.

    `controller` and `agent` are for the one caller that checked what the person at this machine allowed an AI app
    to do: `agent` is the record `agent_bridge.controller.block` makes from a reservation. A label a request
    carries never names a controller."""
    if rollouts is None or rollouts == "":
        raise PlayError("A task needs a budget: say how many simulations it may spend.")
    p = plan(level, challenge, rollouts, circle_mm, candidates, start_run, body, mode, controller)
    if (p["controller"] != "search") != bool(agent) or (agent and agent.get("target") != p["controller"]):
        raise PlayError("A task that an AI app decides is started from the page of this machine, after it was allowed there. Nothing was started.")
    if context_id not in (None, "") and str(context_id) != p["context_id"]:
        raise PlayError("This request was made from a plan that no longer holds: the circle, the grip, the way to search or the level changed since. "
                        "Nothing was started. Ask for the plan again.")
    key = str(key) if key and _KEY.fullmatch(str(key)) else None
    # A task written before a goal had a name is taken for the same goal, as it was then.
    same_goal = lambda d: d.get("context_id") in (None, p["context_id"])
    with _gate(level):
        if key:
            same = next((d for d in _all(level) if d.get("key") == key), None)
            if same and not (same_goal(same) and int(same["grant"]["rollouts"]) == p["grant"]["rollouts"]):
                raise Conflict(f"This key already started task {same['id']} with another goal or budget. One key names one request. Nothing was started.", same["id"])
            if same:
                return {**_view(level, same), "deduped": True}
        busy = next((d for d in _all(level) if d.get("state") == "running" and _alive(d)), None)
        if busy:
            if busy["challenge"] == p["challenge"] and busy.get("body") == p["body"] and same_goal(busy):
                return {**_view(level, busy), "deduped": True}
            what = (f"task {busy['id']} is running on this challenge with another goal ({busy['goal']['say']})" if busy["challenge"] == p["challenge"]
                    else f"task {busy['id']} on challenge {busy['challenge']} is running")
            raise Busy(f"One task at a time on this machine: {what}. Stop it first, or wait for it.", busy["id"])
        try:
            seed = int(seed or 0)
        except (TypeError, ValueError, OverflowError):
            raise PlayError("seed must be a whole number.") from None
        doc = {
            "schema": SCHEMA, "id": "t-" + secrets.token_hex(5), "key": key, "level": level.id, "level_sha256": level.fingerprint(),
            "challenge": p["challenge"], "ref": p["ref"], "body": p["body"], "goal": p["goal"], "may_change": p["may_change"], "mode": p["mode"], "searches": p["searches"],
            "context_id": p["context_id"], "objective": p["objective"], "controller": p["controller"], "epoch": 1, "revision": 1, "model_requests": 0,
            "detail_code": None, "pause_reason": None, "evidence": evidence.new() if p["mode"] == "cell" else None, "agent": agent, "seq": 0,
            "start": p["start"], "seed": seed,
            "grant": {**p["grant"], "given_utc": _now()}, "source": agent_block(source), "say": p["say"], "runs_in": RUNS_IN, "who": p["who"],
            "state": "running", "exit": None, "exit_say": None, "interrupted": False, "error": None, "resumes": 0,
            "spent": {"rollouts": 0, "baseline": 0, "search": 0, "goal_checks": 0, "recheck": 0},
            "progress": {"phase": "baseline", "rollouts": 0, "of": p["grant"]["rollouts"], "candidates": 0, "kept": 0, "best_fitness": None},
            "baseline": None, "best": None, "result": None, "events": [], "created": time.time(), "created_utc": _now(), "updated_utc": _now(), "finished_utc": None,
        }
        _event(doc, "allowed", p["say"])
        if agent:   # the reservation names its task before the task can end
            grants.bind(agent["hold"], doc["id"])
        _launch(level, doc, wait=False)
    if wait:
        join(doc["id"])
    return {**get(level, doc["id"]), "deduped": False}


def find(level: Level, key: Any) -> Optional[Dict[str, Any]]:
    """The task a key started, if this machine holds one."""
    key = str(key) if key and _KEY.fullmatch(str(key)) else None
    same = next((d for d in _all(level) if d.get("key") == key), None) if key else None
    return _view(level, same) if same else None


def since(view: Dict[str, Any], after: Any) -> Dict[str, Any]:
    """The events of a task after number `after`, for a reader that keeps what it has. `gap` says that events
    between are no longer kept: then the reader takes the task as it is, not the events."""
    try:
        n = max(0, int(after))
    except (TypeError, ValueError, OverflowError):
        raise PlayError("after_seq must be a whole number.") from None
    numbered = [e for e in view["events"] if e.get("seq")]
    return {"events": [e for e in numbered if e["seq"] > n], "next_seq": int(view.get("seq") or 0), "has_more": False,
            "gap": bool(numbered) and numbered[0]["seq"] > n + 1}


def stop(level: Level, task_id: str) -> Dict[str, Any]:
    """Ask a task to stop. It finishes the simulation it is in, checks the best candidate it has, and stops.
    A task that already ended is returned as it is."""
    doc = get(level, task_id)
    if doc["state"] != "running":
        return {**doc, "asked": False}
    _file(level.id, task_id, "stop").write_text(_now(), encoding="utf-8")
    return {**get(level, task_id), "asked": True}


def resume(level: Level, task_id: str, wait: bool = False) -> Dict[str, Any]:
    """Go on with a stopped task inside the grant it was given: no new budget, the same seed, from the last
    candidate it had finished."""
    with _gate(level):
        doc = _read(_file(level.id, task_id))
        if not doc:
            raise PlayError(f"No task {task_id} on this machine.")
        doc = _settle(level, doc)
        if doc["state"] == "running":
            return {**_view(level, doc), "deduped": True}
        if doc["state"] != "stopped":
            raise PlayError(f"Task {task_id} ended ({doc['exit']}) and cannot go on. A new task needs a new grant.")
        if doc.get("agent"):
            raise PlayError(f"Task {task_id} was decided by {doc['agent']['alias']} and does not go on after a stop. A new task needs a new start.")
        if not _room(level, doc):
            raise PlayError(f"The grant of task {task_id} is used up: {doc['spent']['rollouts']} of {doc['grant']['rollouts']} simulations. A new task needs a new grant.")
        if doc["level_sha256"] != level.fingerprint():
            raise PlayError("The level changed since this task was started, so its results would not compare. A new task is needed.")
        busy = next((d for d in _all(level) if d.get("state") == "running" and _alive(d)), None)
        if busy:
            raise Busy(f"One task at a time on this machine: task {busy['id']} is running.", busy["id"])
        doc.update(state="running", exit=None, exit_say=None, interrupted=False, error=None, finished_utc=None, resumes=doc["resumes"] + 1)
        _event(doc, "resumed", f"Going on inside the same grant: {_left(doc)} of {doc['grant']['rollouts']} simulations are left.")
        _launch(level, doc, wait=False)
    if wait:
        join(task_id)
    return {**get(level, task_id), "deduped": False}


def join(task_id: str, timeout: Optional[float] = None) -> None:
    """Wait for a task of this program to end. For the command line and the tests."""
    thread = _THREADS.get(task_id)
    if thread is not None:
        thread.join(timeout)
