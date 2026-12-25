"""
What a page of this machine asks about AI apps: which ones can decide a task here, what the person allowed, and
the start of a task one of them decides.

A request that changes anything is taken only from a browser on this machine, from a page this program served,
that carries the mark this program gave that browser and the token made from it. A page chooses for how long a
grant holds and nothing else: the scope is the one in `grants.py`, and a request with a field outside the short
list here is refused whole. Nothing a page sends reaches the AI app: no instruction, no command, no path.

Standard library only.
"""

import hashlib
import hmac
import os
import re
import secrets
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from .. import paths
from . import controller, grants, probe
from .adapters import codex

COOKIE, HEADER = "cyberstudio_browser", "X-CyberStudio-Token"
# What a request for a task that an AI app decides may carry. Anything else is refused, not ignored.
FIELDS = ("level", "c", "circle_mm", "start_run", "body", "key", "context_id", "controller", "mode", "rollouts")
_MARK = re.compile(r"[0-9a-f]{32}")
_HERE = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
_NAMES = ("127.0.0.1", "localhost", "::1")


class Denied(Exception):
    """A request that is not acted on. `status` is the HTTP status, `code` says why in one word."""

    def __init__(self, status: int, code: str, say: str) -> None:
        super().__init__(say)
        self.status, self.code, self.say = status, code, say


def _secret() -> bytes:
    """The key the tokens of this installation are made with. Written once, readable by this user only."""
    target = paths.home() / "agent" / "secret"
    for _ in range(2):
        try:
            return bytes.fromhex(target.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pass
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(secrets.token_bytes(32).hex())
    return bytes.fromhex(target.read_text(encoding="utf-8").strip())


def token(mark: str) -> str:
    return hmac.new(_secret(), mark.encode("ascii"), hashlib.sha256).hexdigest()[:40]


def mark_of(cookie: Optional[str]) -> Optional[str]:
    """The mark of the browser in a Cookie header, when it is one this program could have given."""
    for part in (cookie or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and _MARK.fullmatch(value):
            return value
    return None


def new_mark() -> Dict[str, str]:
    """A mark for a browser that has none, with the header that sets it: not readable by a script, sent to this
    address only, and never with a request another site makes."""
    mark = secrets.token_hex(16)
    return {"mark": mark, "header": f"{COOKIE}={mark}; Path=/; Max-Age={400 * 86400}; HttpOnly; SameSite=Strict"}


def _here(client: Any, host: Optional[str]) -> bool:
    try:
        name = urlparse("//" + (host or "")).hostname or ""
    except ValueError:
        return False
    return str(client) in _HERE and name in _NAMES


def reader(client: Any, headers: Any) -> None:
    """Raises unless a request that only reads comes from a browser on this machine, at an address of this machine."""
    if not _here(client, headers.get("Host")) or headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
        raise Denied(403, "not_local", "What an AI app may do here is shown to a page opened on this machine only.")


def writer(client: Any, headers: Any) -> str:
    """The mark of the browser a request that changes something comes from. Raises unless the request comes from
    this machine, from a page of this program, with the mark and the token of that browser."""
    origin, host = headers.get("Origin"), headers.get("Host")
    try:
        same = bool(origin) and urlparse(origin).netloc == (host or "") and urlparse(origin).scheme in ("http", "https")
    except ValueError:
        same = False
    if not _here(client, host) or not same:
        raise Denied(403, "not_local", "This is asked from a page of CyberStudio opened on this machine. Nothing was changed.")
    mark = mark_of(headers.get("Cookie"))
    if not mark or not hmac.compare_digest(str(headers.get(HEADER) or ""), token(mark)):
        raise Denied(403, "no_token", "This browser does not carry the token of this page. Reload the page and ask again. Nothing was changed.")
    return mark


def _settle(level: Any) -> None:
    """Close the reservations of tasks that ended while nobody settled them, as when the program was stopped."""
    from ..play import task
    from ..play.level import PlayError

    def ended(tid: str) -> Optional[Dict[str, int]]:
        try:
            t = task.get(level, tid)
        except PlayError:   # no such task: what it held stays taken out of its day
            return {"rollouts": grants.SCOPE["rollouts"], "model_requests": grants.SCOPE["model_requests"]}
        return None if t["state"] == "running" else {"rollouts": int(t["spent"]["rollouts"]), "model_requests": int(t.get("model_requests") or 0)}

    grants.reconcile(ended)


def targets(level: Any, mark: str) -> Dict[str, Any]:
    """The AI apps that can decide a task here, with what this browser was allowed. Asks no model anything."""
    doc = probe.target()
    account = doc.get("account") or {}
    _settle(level)
    grant = grants.state(codex.ID, mark, account.get("id") if doc["available"] else None, level.fingerprint())
    grant.pop("id", None)
    return {"targets": [{"id": doc["id"], "alias": doc["alias"], "available": doc["available"], "reason_code": doc["reason_code"], "reason": doc["reason"],
                         "version": doc["version"], "tested_versions": doc["tested_versions"], "model": doc.get("model"), "isolation": doc.get("isolation"),
                         "account": {"type": account.get("type"), "plan": account.get("plan")} if account else None, "grant": grant}],
            "token": token(mark), "header": HEADER}


def _target(payload: Dict[str, Any]) -> Dict[str, Any]:
    if str(payload.get("target") or payload.get("controller") or "") != codex.ID:
        raise Denied(400, "target", 'The AI app that can decide a task here is "codex".')
    doc = probe.target()
    if not doc["available"]:
        raise Denied(409, "agent_" + str(doc["reason_code"]), str(doc["reason"]))
    return doc


def allow(level: Any, mark: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Write down what the person at this machine allowed. The page says for how long, and nothing else."""
    if sorted(payload) != sorted(set(payload) & {"level", "target", "kind"}):
        raise Denied(400, "field", "A grant names the AI app and for how long. Its scope is not sent by a page.")
    doc = _target(payload)
    try:
        grants.allow(codex.ID, mark, doc["account"]["id"], level.fingerprint(), str(payload.get("kind") or ""))
    except grants.Refused as exc:
        raise Denied(400, exc.code, exc.say) from None
    return targets(level, mark)


def revoke(level: Any, mark: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Take back what this browser was allowed, and stop the task that runs on it."""
    from ..play import task
    from ..play.level import PlayError
    if str(payload.get("target") or "") != codex.ID:
        raise Denied(400, "target", 'The AI app that can decide a task here is "codex".')
    stopped = []
    for tid in grants.revoke(codex.ID, mark):
        try:
            if task.stop(level, tid).get("asked"):
                stopped.append(tid)
        except PlayError:
            pass
    return {**targets(level, mark), "stopped": stopped}


def start(level: Any, mark: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Start a task that an AI app decides, when this browser holds a grant for it and the day has room. The
    amount of the whole task is taken out of the day before the task is written, and given back when it never
    starts. Who decides is bound here, from the grant: a label in the request names nobody."""
    from ..play import task
    extra = sorted(set(payload) - set(FIELDS))
    if extra:
        raise Denied(400, "field", f"A task that an AI app decides takes these fields only: {', '.join(FIELDS)}. Refused: {', '.join(extra)[:120]}. Nothing was started.")
    if payload.get("mode") not in (None, "", "cell") or payload.get("rollouts") not in (None, "", grants.SCOPE["rollouts"]):
        raise Denied(400, "scope", f"A task that an AI app decides searches the cell of the goal with {grants.SCOPE['rollouts']} simulations. Nothing was started.")
    doc = _target(payload)
    ask = dict(circle_mm=payload.get("circle_mm"), start_run=payload.get("start_run"), body=payload.get("body"), mode="cell", controller=codex.ID)
    plan = task.plan(level, payload.get("c"), grants.SCOPE["rollouts"], **ask)
    if str(payload.get("context_id") or "") != plan["context_id"]:
        raise Denied(400, "context", "This request was not made from the plan that holds now: the circle, the grip or the level changed since. Nothing was started. Ask for the plan again.")
    # Asking twice starts one: the task this key started, or the one that runs for this very goal, is handed back.
    same, now = task.find(level, payload.get("key")), task.running(level)
    if same and same.get("context_id") == plan["context_id"]:
        return {**same, "deduped": True}
    if now and now.get("context_id") == plan["context_id"]:
        return {**task.get(level, now["id"]), "deduped": True}
    _settle(level)
    try:
        hold = grants.hold(codex.ID, mark, doc["account"]["id"], level.fingerprint())
    except grants.Refused as exc:
        raise Denied(403, exc.code, exc.say + " Nothing was started.") from None
    try:
        got = task.start(level, payload.get("c"), grants.SCOPE["rollouts"], key=payload.get("key"), context_id=plan["context_id"],
                         source={"via": "http", "client": "web-try"}, agent=controller.block(codex.ID, hold, doc["account"], doc.get("model")), **ask)
    except BaseException:
        grants.release(hold["id"])
        raise
    if got.get("deduped"):
        grants.release(hold["id"])
    return got
