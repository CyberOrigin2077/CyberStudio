"""
The decisions of one task, made by a session of an AI app.

A task asks here for the next round and gets back one decision in the form its own search uses, or one of two
signals: the task was stopped, or it has to pause and say why. The model is asked only what the task itself
could not settle: a goal that is met, a budget that is used up and a round limit are decided before it is asked.

What is counted: every request to the model, the one correction included. What is refused: a decision that is
not in the form, a reason that does not agree with the measurement, a request for a tool. After a refusal there
is one correction; after that the task pauses. It never goes on with a search of its own instead.

Standard library only.
"""

import json
import threading
import time
from typing import Any, Callable, Dict, Optional

from . import grants, store
from .adapters import codex

ADAPTERS = {codex.ID: codex}
_SESSIONS: Dict[str, Any] = {}
_LOCK = threading.Lock()
# A test puts its own way to start a session here: a function of the target that returns an opened session.
OPENER: Optional[Callable[[str], Any]] = None


class Pause(Exception):
    """The task cannot go on by itself. `code` is kept as its `detail_code`, `say` is what the page shows."""

    def __init__(self, code: str, say: str) -> None:
        super().__init__(say)
        self.code, self.say = code, say


class Stopped(Exception):
    """A stop was asked while the model was deciding."""


def alias(target: Any) -> str:
    mod = ADAPTERS.get(str(target))
    return mod.NAME if mod else str(target)


def block(target: str, hold: Dict[str, Any], account: Dict[str, Any], model: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """What a task keeps about the session that decides it. Made by the program that checked the grant."""
    now = time.time() if now is None else now
    return {"target": target, "alias": alias(target), "grant": hold["grant"], "hold": hold["id"], "account": account.get("id"), "plan": account.get("plan"), "model": model,
            "started": now, "deadline": float(hold["deadline"]), "requests_max": grants.SCOPE["model_requests"], "seconds_max": grants.SCOPE["seconds"], "turns": [], "ready": False}


def _session(doc: Dict[str, Any], event: Callable[..., None], save: Callable[[], None]) -> Any:
    agent = doc["agent"]
    with _LOCK:
        session = _SESSIONS.get(doc["id"])
    if session is not None:
        return session
    doc["progress"]["phase"] = "connecting"
    event(doc, "connecting", f"Starting a session of {agent['alias']} for this task.")
    save()
    try:
        if OPENER is not None:
            session = OPENER(agent["target"])
        else:
            session = ADAPTERS[agent["target"]].Session()
            session.open()
    except codex.AdapterError as exc:
        raise Pause("agent_" + exc.code, f"{agent['alias']} could not be started for this task: {exc.say}") from None
    if session.info.get("account", {}).get("id") != agent["account"]:
        session.close()
        raise Pause("account_changed", f"{agent['alias']} is logged in with another account than the one this was allowed for. Nothing was asked.")
    with _LOCK:
        _SESSIONS[doc["id"]] = session
    if not agent["ready"]:
        agent["ready"], agent["model"] = True, session.info.get("model") or agent.get("model")
        event(doc, "agent_ready", f"A session of {agent['alias']} that belongs to this task is started: no tools, no files, no network, and it is not kept.")
        save()
    return session


def release(task_id: str) -> None:
    """End the session of a task, when the task ends or stops."""
    with _LOCK:
        session = _SESSIONS.pop(task_id, None)
    if session is not None:
        try:
            session.close()
        except Exception:
            pass


def overtime(doc: Dict[str, Any], now: Optional[float] = None) -> bool:
    agent = doc.get("agent")
    return bool(agent) and (time.time() if now is None else now) >= float(agent["deadline"])


def _fits(decision: Dict[str, Any], seen: Dict[str, Any]) -> Optional[str]:
    """A reason that does not agree with what was measured, in words, or None. The model's word is a proposal:
    whether the goal is met is measured, never taken from it."""
    if decision["action"] == "finish" and decision["reason"] == "target_reached":
        return "The goal is not met: the last measurements say so. Finish only with a reason the measurements agree with, or run a round."
    if decision["action"] == "finish" and decision["reason"] == "budget_limit" and int(seen["remaining_search"]) >= 1:
        return f"The budget is not used up: {seen['remaining_search']} candidates are left. Finish with plateau, or run a round."
    return None


def decide(doc: Dict[str, Any], seen: Dict[str, Any], check: Callable[[Any, Dict[str, Any]], Dict[str, Any]], stop: Callable[[], bool],
           event: Callable[..., None], save: Callable[[], None]) -> Dict[str, Any]:
    """One decision for the round `seen` describes. Raises Pause or Stopped."""
    agent = doc["agent"]
    name, limit = agent["alias"], int(agent["requests_max"])
    if overtime(doc):
        raise Pause("time_limit", f"The {agent['seconds_max']} seconds this task was allowed have passed.")
    if int(doc["model_requests"]) >= limit:
        raise Pause("request_limit", f"All {limit} model requests of this task are used.")
    session = _session(doc, event, save)
    key = (doc["id"], int(doc["epoch"]), int(seen["revision"]))
    text, said, last = json.dumps(seen, separators=(",", ":"), sort_keys=True), None, None
    row = {"round": seen["round"], "observed": seen["last_trial"]["trial_id"], "revision": seen["revision"], "requests": 0, "seconds": 0.0, "tokens": 0, "decision": None}
    for attempt in ("decide", "correct"):
        if int(doc["model_requests"]) >= limit:
            raise Pause("request_limit", f"All {limit} model requests of this task are used, and the last answer could not be used: {said}")
        if not store.turn_begin(*key, attempt):
            raise Pause("turn_unknown", f"A request to {name} for this round was under way when the program stopped. Whether it was answered is not known, so nothing more is asked.")
        # The request is counted before it is sent: a turn that never answers was still asked.
        doc["model_requests"] = int(doc["model_requests"]) + 1
        row["requests"] += 1
        doc["progress"]["phase"] = "awaiting_decision"
        event(doc, "decision_requested", f"Asked {name} for round {seen['round']}: it was given {seen['last_trial']['trial_id']} and the best measurement so far."
              if attempt == "decide" else f"Asked {name} once more: {said}", round=seen["round"], observed=seen["last_trial"]["trial_id"])
        save()
        left = max(5.0, min(120.0, float(agent["deadline"]) - time.time()))
        try:
            got, cost = session.decide(text if attempt == "decide" else f"The last answer cannot be used: {said} Answer again for the same measurements with one object that fits the schema.\n{text}",
                                       stop=stop, timeout=left)
        except codex.AdapterError as exc:
            store.turn_end(*key, attempt, exc.code)
            if exc.code == "stopped":
                raise Stopped() from None
            if exc.code != "malformed":
                agent["turns"].append({**row, "outcome": exc.code})
                raise Pause("agent_" + exc.code, f"{name} gave no decision for round {seen['round']}: {exc.say}"
                            + (" Whether the request was billed is not known." if exc.asked is None else "")) from None
            said, last = exc.say, "malformed"
            continue
        row["seconds"] = round(row["seconds"] + float(cost.get("seconds") or 0.0), 2)
        row["tokens"] += int((cost.get("usage") or {}).get("totalTokens") or 0)
        try:
            decision = check(got, seen)
            wrong = _fits(decision, seen)
        except Exception as exc:   # the form is checked by the task; whatever it says is the reason
            decision, wrong = None, str(exc)
        if wrong:
            store.turn_end(*key, attempt, "invalid", json.dumps(got, sort_keys=True)[:600] if isinstance(got, (dict, list)) else None, cost.get("seconds"))
            said, last = wrong, "invalid"
            continue
        store.turn_end(*key, attempt, "accepted", json.dumps(decision, sort_keys=True), cost.get("seconds"), row["tokens"])
        row["decision"] = decision
        agent["turns"].append({**row, "outcome": "accepted"})
        return decision
    agent["turns"].append({**row, "outcome": last})
    raise Pause("model_invalid", f"{name} gave no decision that can be used for round {seen['round']}, also after one correction: {said}")
