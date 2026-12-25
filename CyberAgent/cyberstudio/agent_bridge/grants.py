"""
What the person at this machine allowed a session of an AI app to do, and how much of it is left today.

A grant is given in the page of the local app, for one AI app, one browser, one account of that app and one
version of the level. Its scope is fixed here, not sent by a page: one cell, the wrist at the release, 300
simulations, 6 model requests and 600 seconds for a task, one task at a time. It is for one task, or for seven days.

A task takes its whole amount out of the day before it starts, and gives back what it did not use when it ends.

Standard library only.
"""

import json
import secrets
import time
from typing import Any, Callable, Dict, List, Optional

from . import store

SCOPE = {"mode": "cell", "may_change": "release.wrist_xy", "rollouts": 300, "model_requests": 6, "seconds": 600, "tasks_at_once": 1}
DAILY = {"rollouts": 900, "model_requests": 18}
DAYS = 7
KINDS = {"once": "Only this time", "days": f"This scope for {DAYS} days"}
# A reservation that never got its task is given back after this long.
ORPHAN_S = 120.0


class Refused(Exception):
    """A grant that is not there, or an amount that is not left. `code` says which."""

    def __init__(self, code: str, say: str) -> None:
        super().__init__(say)
        self.code, self.say = code, say


def _day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


def _utc(t: Optional[float]) -> Optional[str]:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else None


def _left(con: Any, target: str, now: float) -> Dict[str, int]:
    """What is left of the day: the amounts of the day, less what ended tasks used and what running ones hold."""
    used = con.execute("SELECT COALESCE(SUM(CASE WHEN settled IS NULL THEN rollouts ELSE used_rollouts END), 0), "
                       "COALESCE(SUM(CASE WHEN settled IS NULL THEN requests ELSE used_requests END), 0) FROM holds WHERE target = ? AND day = ?", (target, _day(now))).fetchone()
    return {"rollouts": max(0, DAILY["rollouts"] - int(used[0])), "model_requests": max(0, DAILY["model_requests"] - int(used[1]))}


def _find(con: Any, target: str, browser: str) -> Optional[Dict[str, Any]]:
    row = con.execute("SELECT * FROM grants WHERE target = ? AND browser = ? ORDER BY created DESC LIMIT 1", (target, browser)).fetchone()
    return dict(row) if row else None


def _state(g: Optional[Dict[str, Any]], account: Optional[str], level: str, now: float) -> str:
    if g is None:
        return "none"
    if g["revoked"]:
        return "revoked"
    if g["kind"] == "once" and g["used"]:
        return "used"
    if now >= g["expires"]:
        return "expired"
    if account is not None and g["account"] != account:
        return "account_changed"
    if g["level"] != level:
        return "level_changed"
    return "active"


def state(target: str, browser: str, account: Optional[str], level: str, now: Optional[float] = None) -> Dict[str, Any]:
    """The grant this browser holds for this AI app, and what is left of the day. Nothing is changed."""
    now = time.time() if now is None else now
    with store.write() as con:
        g, left = _find(con, target, browser), _left(con, target, now)
    st = _state(g, account, level, now)
    return {"state": st, "id": g["id"] if g and st == "active" else None, "kind": g["kind"] if g and st == "active" else None,
            "expires_utc": _utc(g["expires"]) if g and st == "active" else None, "scope": dict(SCOPE), "daily": dict(DAILY), "left_today": left,
            "enough_today": left["rollouts"] >= SCOPE["rollouts"] and left["model_requests"] >= SCOPE["model_requests"], "kinds": dict(KINDS)}


def allow(target: str, browser: str, account: str, level: str, kind: str, now: Optional[float] = None) -> Dict[str, Any]:
    """Write a grant down. The scope is the one of this program; a caller chooses only for how long."""
    if kind not in KINDS:
        raise Refused("kind", "A grant is for one task (once) or for seven days (days).")
    now = time.time() if now is None else now
    gid = "g-" + secrets.token_hex(6)
    with store.write() as con:
        # One grant for a browser and an AI app: the one before is closed.
        con.execute("UPDATE grants SET revoked = ? WHERE target = ? AND browser = ? AND revoked IS NULL", (now, target, browser))
        con.execute("INSERT INTO grants (id, target, browser, account, level, kind, scope, created, expires) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (gid, target, browser, account, level, kind, json.dumps(SCOPE, sort_keys=True), now, now + (DAYS * 86400.0 if kind == "days" else 900.0)))
    return {"id": gid, "kind": kind}


def revoke(target: str, browser: Optional[str] = None, now: Optional[float] = None) -> List[str]:
    """Close the grant of this browser, or every grant of this AI app. The tasks that run on them are returned:
    whoever revokes stops them."""
    now = time.time() if now is None else now
    with store.write() as con:
        sql, args = ("SELECT id FROM grants WHERE target = ? AND revoked IS NULL" + (" AND browser = ?" if browser else ""), (target, browser) if browser else (target,))
        ids = [r[0] for r in con.execute(sql, args).fetchall()]
        tasks: List[str] = []
        for gid in ids:
            con.execute("UPDATE grants SET revoked = ? WHERE id = ?", (now, gid))
            tasks += [r[0] for r in con.execute("SELECT task FROM holds WHERE grant_id = ? AND settled IS NULL AND task IS NOT NULL", (gid,)).fetchall()]
    return tasks


def hold(target: str, browser: str, account: str, level: str, now: Optional[float] = None) -> Dict[str, Any]:
    """Take the amount of one task out of the day, under the grant this browser holds. Raises Refused when there
    is no grant in force, when the day has too little left, or when a task already holds a reservation."""
    now = time.time() if now is None else now
    with store.write() as con:
        g = _find(con, target, browser)
        st = _state(g, account, level, now)
        if st != "active":
            raise Refused("grant_" + st, {"none": "Nothing was allowed from this browser yet.", "revoked": "The grant was taken back.", "used": "The grant was for one task, and that task was started.",
                                          "expired": "The grant ran out.", "account_changed": "The grant was given for another account of the AI app.",
                                          "level_changed": "The grant was given for another version of the level."}[st] + " Allow it again to go on.")
        con.execute("UPDATE holds SET settled = ?, used_rollouts = 0, used_requests = 0 WHERE task IS NULL AND settled IS NULL AND made < ?", (now, now - ORPHAN_S))
        if con.execute("SELECT 1 FROM holds WHERE target = ? AND settled IS NULL", (target,)).fetchone():
            raise Refused("busy", "A task of this AI app is under way. One at a time.")
        left = _left(con, target, now)
        if left["rollouts"] < SCOPE["rollouts"] or left["model_requests"] < SCOPE["model_requests"]:
            raise Refused("day_used_up", f"Too little is left of today's amounts: {left['rollouts']} of {DAILY['rollouts']} simulations and {left['model_requests']} of "
                                         f"{DAILY['model_requests']} model requests. A task takes {SCOPE['rollouts']} and {SCOPE['model_requests']}.")
        hid = "h-" + secrets.token_hex(6)
        con.execute("INSERT INTO holds (id, grant_id, target, day, rollouts, requests, made) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (hid, g["id"], target, _day(now), SCOPE["rollouts"], SCOPE["model_requests"], now))
        if g["kind"] == "once":
            con.execute("UPDATE grants SET used = 1 WHERE id = ?", (g["id"],))
    return {"id": hid, "grant": g["id"], "kind": g["kind"], "deadline": now + SCOPE["seconds"]}


def bind(hold_id: str, task: str) -> None:
    """Say which task a reservation belongs to. One task, one reservation."""
    with store.write() as con:
        con.execute("UPDATE holds SET task = ? WHERE id = ? AND task IS NULL", (task, hold_id))


def release(hold_id: str, now: Optional[float] = None) -> None:
    """Give a reservation back whole: its task was never started. A grant for one task is free again."""
    with store.write() as con:
        row = con.execute("SELECT grant_id FROM holds WHERE id = ? AND settled IS NULL", (hold_id,)).fetchone()
        if row:
            con.execute("UPDATE holds SET settled = ?, used_rollouts = 0, used_requests = 0 WHERE id = ?", (time.time() if now is None else now, hold_id))
            con.execute("UPDATE grants SET used = 0 WHERE id = ? AND kind = 'once'", (row[0],))


def settle(task: str, rollouts: int, requests: int, now: Optional[float] = None) -> None:
    """A task ended: what it used stays taken out of its day, the rest goes back. Written once."""
    with store.write() as con:
        con.execute("UPDATE holds SET settled = ?, used_rollouts = MIN(rollouts, ?), used_requests = MIN(requests, ?) WHERE task = ? AND settled IS NULL",
                    (time.time() if now is None else now, max(0, int(rollouts)), max(0, int(requests)), task))


def reconcile(ended: Callable[[str], Optional[Dict[str, int]]]) -> None:
    """Close the reservations of tasks that ended while nobody settled them, as when the program was stopped.
    `ended(task)` gives what the task used, or None while it still runs."""
    for h in store.rows("SELECT task FROM holds WHERE settled IS NULL AND task IS NOT NULL"):
        used = ended(h["task"])
        if used is not None:
            settle(h["task"], used.get("rollouts", 0), used.get("model_requests", 0))


def of_task(task: str) -> Optional[Dict[str, Any]]:
    got = store.rows("SELECT * FROM holds WHERE task = ?", (task,))
    return got[0] if got else None
