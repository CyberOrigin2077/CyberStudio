"""
The seven things the chat can do on a physics challenge: reproduce, explain, improve, compare, keep, undo, stop.

`act` takes a challenge and a message that was already read (see cyberstudio/intent.py) and does exactly one of
them. Each answer says what was run, in simulations, and what was not. A cause that was not measured is written as
a guess. Nothing here starts a task without a budget from the person.
"""

from typing import Any, Dict, List, Optional, Tuple

from .. import vocab
from ..intent import WHAT
from . import attempts, task
from . import explain as explaining
from . import challenge as challenges
from . import run as play_run
from .level import EVIDENCE, Level, PlayError, load_level, physics_ready

ORDER = ("lifted", "carried", "placed")
NAMES = {"lifted": "Lifted", "carried": "Carried", "placed": "Placed"}


def what_lines() -> List[str]:
    """The things the chat does on a challenge, one line each, as the reply lists them."""
    return [f"• {text}" for text in WHAT.values()]


def _official(level: Level) -> float:
    return level.doc["score"]["checks"]["placed"]["final_xy_max_m"] * 1000.0


def _label(run: str) -> str:
    return "the person's grasp, copied as it is" if run == attempts.ORIGINAL else f"run `{run}`"


def violations(level: Level, cell: Dict[str, Any], circle_mm: Optional[float] = None) -> List[Dict[str, str]]:
    """The checks one rollout fails, in the order the level asks them, each with the numbers that were measured."""
    checks = level.doc["score"]["checks"]
    circle = _official(level) if circle_mm is None else float(circle_mm)
    verdict = challenges.judge(cell, checks, circle)
    out = []
    if not verdict["lifted"]:
        out.append({"check": "lifted", "say": f"the piece rose {cell['lift_mm']:g} mm, less than {checks['lifted']['lift_min_fraction'] * 100:g}% of the height the recording lifts it to"})
    if not verdict["carried"]:
        far, turn = checks["carried"]["error_max_m"] * 1000.0, checks["carried"]["turn_max_deg"]
        parts = ([f"it was up to {cell['error_max_mm']:g} mm from where the recording has it (limit {far:g} mm)"] if cell["error_max_mm"] > far else []) + \
                ([f"it turned up to {cell['turn_max_deg']:g} degrees (limit {turn:g})"] if cell["turn_max_deg"] > turn else [])
        out.append({"check": "carried", "say": " and ".join(parts) or "it left the hand between the first touch and the release"})
    if not verdict["placed"]:
        fast = checks["placed"]["final_speed_max_m_s"] * 1000.0
        parts = ([f"it ends {cell['final_xy_mm']:g} mm from the centre (circle {circle:g} mm)"] if cell["final_xy_mm"] > circle else []) + \
                ([f"it is still moving at {cell['final_speed_mm_s']:g} mm/s (limit {fast:g})"] if cell["final_speed_mm_s"] > fast else [])
        out.append({"check": "placed", "say": " and ".join(parts)})
    return out


def _cell_line(level: Level, cell: Dict[str, Any], circle_mm: Optional[float] = None) -> str:
    verdict = challenges.judge(cell, level.doc["score"]["checks"], _official(level) if circle_mm is None else circle_mm)
    yes = lambda ok: "yes" if ok else "no"
    return (f"lifted {yes(verdict['lifted'])}, carried {yes(verdict['carried'])}, ends {cell['final_xy_mm']:g} mm from the centre: "
            f"{'the goal is met' if verdict['ok'] else 'the goal is not met'}")


def measured(level: Level, found: Dict[str, Any], run: str) -> Tuple[Optional[Dict[str, Any]], str, Optional[Dict[str, Any]]]:
    """What is known about one version in the cell of a challenge: the cell, where the numbers come from, and the
    attempt, when it was scored on this machine. Reads only: nothing is simulated."""
    here = level.fingerprint()
    try:
        rid = attempts.run_id(level, run)
    except PlayError:
        rid = None
    row = next((r for r in attempts.attempts(level, challenge=found["id"], limit=400) if r["policy"]["run"] == rid and r.get("level_sha256") == here), None)
    if row:
        return row["report"]["cell"], f"measured on this machine (attempt `{row['id']}`)", row
    shipped = next((r for r in found["runs"] if r["id"] == run), None)
    if shipped:
        return shipped["cell"], "from the rollout recorded when the level was made, not computed now", None
    return None, "not scored on this machine yet", None


def _action(found: Dict[str, Any], intent: str, **more: Any) -> Dict[str, Any]:
    return {"type": "physics", "intent": intent, "challenge": found["ref"], "simulations": 0, "task": None, "needs": None,
            "links": {"try": found["links"]["try"], "play": found["links"]["play"]}, **more}


def _needs_physics() -> Optional[str]:
    ready, missing = physics_ready()
    return None if ready else missing


def reproduce(level: Level, found: Dict[str, Any], source: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    missing = _needs_physics()
    if missing:
        return {"reply": f"Nothing was run: {missing}", "action": _action(found, "reproduce", error="physics_missing")}
    kept = attempts.kept(level, found["id"])
    before, _, _ = measured(level, found, kept["run"])
    got = attempts.scored(level, play_run.policy_of(level, kept["run"]), source=source, challenge=found["id"])
    cell, score = got["attempt"]["report"]["cell"], got["score"]
    same = "no earlier score of this version to compare with" if before is None else \
        "the same numbers as the last score of this version" if all(before[k] == cell[k] for k in ("lift_mm", "final_xy_mm", "error_max_mm")) else \
        f"not the same as the last score of this version (it ended {before['final_xy_mm']:g} mm from the centre then)"
    reply = "\n".join([
        f"Reproduced `{found['ref']}` with {_label(kept['run'])}: {score['rollouts']} simulations on this machine, just now.",
        f"• In this cell: {_cell_line(level, cell)}.",
        f"• Whole grid: {score['points']} of {score['of']}.",
        f"• Against before: {same}.",
        f"• Watch it: /play?run={got['run']}&c={found['ref']}",
        f"• Evidence: `{EVIDENCE}`, in simulation. Attempt `{got['attempt']['id']}` is in the index of this machine.",
    ])
    return {"reply": reply, "action": _action(found, "reproduce", simulations=score["rollouts"], run=got["run"], attempt=got["attempt"]["id"])}


def explain(level: Level, found: Dict[str, Any], circle_mm: Any = None, run: Any = None) -> Dict[str, Any]:
    """Which check fails first, where in the rollout, and what may be behind it. The explanation is the one every
    surface shows (see play/explain.py): measured numbers, guesses marked as guesses, and what is not available.
    `run` is the grip a page had on show when it asked; without one it is the version kept."""
    run = str(run or attempts.kept(level, found["id"])["run"])
    try:
        doc = explaining.for_run(level, found["id"], run, circle_mm)
    except PlayError as exc:
        return {"reply": f"There is nothing to explain yet: {exc} Say \"reproduce\" first. Nothing was run.", "action": _action(found, "explain")}
    first = doc["first_violation"]
    lines = [f"What was observed with {_label(run)} in {doc['say'][0]}"]
    lines += ["• " + (line.replace(f": {first['name']}:", f": **{first['name']}**:", 1) if first and line.startswith("First check") else line) for line in doc["say"][1:]]
    if first:
        lines.insert(-1, "• What can change: the policy only. Say \"improve with at most 600 simulations\" to search for a better one inside that budget.")
    return {"reply": "\n".join(lines), "action": _action(found, "explain", simulations=doc["simulations"], first_violation=first["check"] if first else None,
                                                        located=first["located"] if first else None, frame=doc["frame"], guesses=len(doc["causes"]))}


def keep(level: Level, found: Dict[str, Any], source: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Keep the version the last task found, when it is better. A version that is no better is never kept in
    place of the one a person had, and the one before is never deleted."""
    now = attempts.kept(level, found["id"])
    last = _last(level, found["id"])
    if not last or not last.get("best"):
        why = "no task has run on it yet" if not last else f"task `{last['id']}` found no version that was checked on the whole grid"
        return {"reply": f"Nothing was kept on `{found['ref']}`: {why}. The version kept is still {_label(now['run'])}. "
                         "Say \"improve with at most 600 simulations\" to look for a better one.", "action": _action(found, "keep", changed=False, kept=now["run"], offers=offers(level, found["id"], last))}
    r, best = last["result"] or {}, last["best"]
    if not r.get("improved"):
        return {"reply": f"Nothing was kept on `{found['ref']}`: task `{last['id']}` found no better version, so the one you had stays: {_label(now['run'])}. "
                         "Nothing was overwritten. Say \"improve with at most 600 simulations\" to try again.",
                "action": _action(found, "keep", changed=False, kept=now["run"], task=last["id"], open=_open(found, last["id"]), offers=offers(level, found["id"], last))}
    got = attempts.keep(level, found["id"], best["run"], source=source, task=last["id"])
    lost = len(r.get("lost") or [])
    reply = (f"Run `{best['run']}` is already the version kept on `{found['ref']}`. Nothing was changed." if not got["changed"] else "\n".join([
        f"Kept run `{best['run']}` on `{found['ref']}`, the version task `{last['id']}` found. Nothing was simulated.",
        f"• Grid: {last['baseline']['points']} of {last['baseline']['of']} before, {best['points']} of {best['of']} now" + (f", and {lost} cell{'s' if lost != 1 else ''} it held before {'are' if lost != 1 else 'is'} lost." if lost else "."),
        f"• In this cell: {_cell_line(level, best['cell'], last['goal']['circle_mm'])}.",
        "• A new task starts from this version. The one before was not deleted: say \"undo\" to go back to it.",
        f"• The same trial, with both versions to watch: {_open(found, last['id'])}",
    ]))
    return {"reply": reply, "action": _action(found, "keep", changed=got["changed"], kept=got["run"], task=last["id"], open=_open(found, last["id"]), offers=offers(level, found["id"], last))}


def _open(found: Dict[str, Any], task_id: str) -> str:
    """The link that opens one finished task again on the first screen: its two versions, and what to do with them."""
    return f"{found['links']['try']}&task={task_id}"


def _last(level: Level, challenge: str) -> Optional[Dict[str, Any]]:
    """The last task on a challenge that ended with a version of its own, checked on the whole grid. Comparing and
    keeping read the same one, so the version that is kept is the one that was shown. A later task that was
    stopped before it found anything does not hide it. With no such task, the last one that ended."""
    ended = [t for t in task.tasks(level, challenge=challenge) if t["state"] != "running" and t.get("baseline")]
    return next((t for t in ended if t.get("best")), ended[0] if ended else None)


def offers(level: Level, challenge: str, last: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """What a person can do with the two versions of a task, in the words of `vocab.VERBS`. A page turns each
    into a button that sends the same intent. Keeping is offered only for a version that is better."""
    now = attempts.kept(level, challenge)
    verb = lambda name, intent, say: {"intent": intent, "label": vocab.VERBS[name]["label"], "say": say, "what": vocab.VERBS[name]["say"]}
    out = []
    if last and (last.get("result") or {}).get("improved") and last.get("best") and now["run"] != last["best"]["run"]:
        out.append(verb("keep", "keep", "keep the new version"))
    if not now["original"]:
        out.append(verb("back", "undo", "undo"))
    out.append(verb("again", "improve", "improve it"))
    return out

def compare(level: Level, found: Dict[str, Any]) -> Dict[str, Any]:
    kept = attempts.kept(level, found["id"])
    last = _last(level, found["id"])
    last = last if last and last.get("best") else None
    lines = [f"Compared in `{found['ref']}`: same level version, same start, same fingertip friction, same checks. Only the policy differs. Nothing was run for this answer."]
    extra: Dict[str, Any] = {}
    if last:
        a, b, r = last["baseline"], last["best"], last["result"] or {}
        lines += [f"• Before ({_label(last['start']['run'])}): {_cell_line(level, a['cell'])}. Grid {a['points']} of {a['of']}.",
                  f"• After (run `{b['run']}`, task `{last['id']}`): {_cell_line(level, b['cell'])}. Grid {b['points']} of {b['of']}.",
                  f"• Cells gained: {len(r.get('gained') or [])}. Cells lost: {len(r.get('lost') or [])}.",
                  "• Source: both were measured on this machine by that task."]
        extra = {"task": last["id"], "before": a["run"], "after": b["run"], "open": _open(found, last["id"])}
        lines.append(f"• The same trial, with both versions to watch: {_open(found, last['id'])}")
    else:
        pair = (attempts.ORIGINAL, kept["run"]) if not kept["original"] else ((found["pair"]["first"], found["pair"]["other"]) if found.get("pair") else None)
        cells = [(run, *measured(level, found, run)[:2]) for run in pair] if pair else []
        if not pair or any(c[1] is None for c in cells):
            return {"reply": f"There are no two versions to compare on `{found['ref']}` yet. Say \"improve with at most 600 simulations\" to look for another one. Nothing was run.",
                    "action": _action(found, "compare")}
        for name, (run, cell, where) in zip(("Before", "After"), cells):
            lines.append(f"• {name} ({_label(run)}): {_cell_line(level, cell)}. Source: {where}.")
        extra = {"before": cells[0][0], "after": cells[1][0]}
    lines.append(f"• Kept now: {_label(kept['run'])}." + ("" if not last or (last["result"] or {}).get("improved") else " The last task found no better version, so nothing replaces it."))
    return {"reply": "\n".join(lines), "action": _action(found, "compare", offers=offers(level, found["id"], last), **extra)}


def improve(level: Level, found: Dict[str, Any], limits: Dict[str, Any], source: Optional[Dict[str, Any]], key: Any = None,
            goal: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """`goal` is what the page had on show when it asked: the grip to start from and the circle. A circle the
    message itself says wins over it. The plan and the task read the same two, so what was proposed is what runs."""
    missing = _needs_physics()
    if missing:
        return {"reply": f"Nothing was run: {missing}", "action": _action(found, "improve", error="physics_missing")}
    goal = goal or {}
    circle = goal.get("circle_mm") if limits.get("circle_mm") in (None, "") else limits["circle_mm"]
    start_run = goal.get("run") or None
    try:
        if limits.get("rollouts") in (None, ""):
            plan = task.plan(level, found["id"], circle_mm=circle, candidates=limits.get("candidates"), start_run=start_run)
            offers = ", ".join(f"{o['rollouts']} (about {o['about_s']} s here)" for o in plan["offered"])
            given = [o["rollouts"] for o in plan["offered"]]
            example = task.DEFAULT_ROLLOUTS if task.DEFAULT_ROLLOUTS in given or not given else given[0]
            reply = "\n".join([
                f"I can look for a better policy on `{found['ref']}`, and I need a budget from you first. Nothing was run.",
                f"• {plan['say']}",
                f"• Give a budget in simulations: {offers}. For example: \"improve with at most {example} simulations\".",
                f"• {plan['runs_in']}",
            ])
            return {"reply": reply, "action": _action(found, "improve", needs="grant", plan=plan)}
        got = task.start(level, found["id"], limits["rollouts"], circle_mm=circle, candidates=limits.get("candidates"), start_run=start_run, source=source, key=key)
    except task.Busy as exc:
        return {"reply": f"Nothing was started: {exc}", "action": _action(found, "improve", error="busy", task=exc.task)}
    except PlayError as exc:
        return {"reply": f"Nothing was started: {exc}", "action": _action(found, "improve", error="refused")}
    if got["deduped"]:
        reply = (f"Task `{got['id']}` on `{found['ref']}` was already {'running' if got['state'] == 'running' else 'made by this request'}, so a second one was not started. "
                 f"It has used {got['spent']['rollouts']} of {got['grant']['rollouts']} simulations.")
    else:
        reply = "\n".join([
            f"Started task `{got['id']}` on `{found['ref']}`, inside this grant and nothing more.",
            f"• {got['say']}",
            f"• {got['runs_in']}",
            "• Say \"stop\" to stop it. What it finished is kept, and it can go on inside the same grant.",
        ])
    return {"reply": reply, "action": _action(found, "improve", task=got["id"], deduped=got["deduped"], state=got["state"])}


def undo(level: Level, found: Dict[str, Any], source: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    got = attempts.undo(level, found["id"], source=source)
    if not got["changed"]:
        reply = f"Nothing to undo on `{found['ref']}`: the version kept is {_label(got['run'])}, and no other was kept before it. Nothing was changed."
    else:
        reply = (f"Went back on `{found['ref']}`: the version kept is {_label(got['run'])} again. Run `{got['left']}` was not deleted; "
                 "it stays in the index and can be kept again. Nothing was simulated.")
    last = _last(level, found["id"])
    more = {"task": last["id"], "open": _open(found, last["id"])} if last and last.get("best") else {}
    return {"reply": reply, "action": _action(found, "undo", changed=got["changed"], kept=got["run"], offers=offers(level, found["id"], last), **more)}


def stop(level: Level, found: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Stop the task that runs on this machine, whichever challenge it is on."""
    now = task.running(level)
    action = {"type": "physics", "intent": "stop", "challenge": found["ref"] if found else None, "simulations": 0, "task": None, "needs": None}
    if not now:
        return {"reply": "No task is running on this machine, so nothing was stopped.", "action": action}
    got = task.stop(level, now["id"])
    reply = (f"Asked task `{got['id']}` on `{got['challenge']}` to stop, after {got['spent']['rollouts']} of {got['grant']['rollouts']} simulations. "
             "It finishes the simulation it is in, checks the best candidate it has, and stops. What it finished is kept.")
    return {"reply": reply, "action": {**action, "task": got["id"], "challenge": got["ref"]}}


def act(found: Dict[str, Any], parsed: Dict[str, Any], source: Optional[Dict[str, Any]] = None, key: Any = None,
        goal: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Do the one thing a message asks for on a challenge. `parsed` comes from `intent.parse`. `goal` holds the grip
    (`run`) and the circle (`circle_mm`) the page had on show; explaining and improving read them."""
    level = load_level(found["level"])
    intent = parsed["intent"]
    goal = goal or {}
    try:
        if intent == "reproduce":
            return reproduce(level, found, source)
        if intent == "explain":
            said = parsed["constraints"].get("circle_mm")
            return explain(level, found, goal.get("circle_mm") if said is None else said, goal.get("run"))
        if intent == "keep":
            return keep(level, found, source)
        if intent == "compare":
            return compare(level, found)
        if intent == "improve":
            return improve(level, found, parsed["constraints"], source, key, goal)
        if intent == "undo":
            return undo(level, found, source)
        if intent == "stop":
            return stop(level, found)
    except PlayError as exc:
        return {"reply": f"That did not work, and nothing was changed: {exc}", "action": _action(found, intent or "none", error="failed")}
    raise ValueError(f"Not one of the seven: {intent}")
