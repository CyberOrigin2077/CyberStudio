"""
The public board of a level: one ranking that everyone enters, judged in one place.

An entry is a policy written as data. It arrives as an issue in the repository of the board. A workflow there plays
it on trials nobody outside the judge can compute, writes one row to a branch that holds nothing but the board, and
answers on the issue. The ranking is rebuilt from the rows every time.

Reading the board and preparing an entry need the standard library only. Judging needs numpy and mujoco.
"""

import calendar
import hashlib
import hmac
import json
import os
import random
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..certs import agent_block
from ..paths import HOME
from . import board as local
from .level import EVIDENCE, Level, PlayError, list_levels, load_level

BOARD_SCHEMA = "cyberstudio.public-board/v1"
ROW_SCHEMA = "cyberstudio.public-row/v1"
DEFAULT_REPO = "CyberOrigin2077/CyberStudio"
BRANCH = "board-data"                      # holds the rows and the ranking, and nothing else
TITLE = "[entry]"                          # an issue whose title starts with this is an entry
DAILY = 3                                  # entries one account may make in 24 hours
MAX_ISSUE = 65536                          # characters GitHub takes in an issue: the size an entry can have
MAX_BODY = 4 * MAX_ISSUE                   # bytes of an issue the judge reads
MAX_LINK = 7000                            # characters of a link a browser and GitHub still take
SECRET_ENV = "CYBERSTUDIO_BOARD_SECRET"

RULES = [
    {"id": "one-judge",
     "text": "One judge plays every entry: a workflow of the repository of the board. A score written in an entry is never used."},
    {"id": "same-trials",
     "text": "Every entry is judged on the same trials. They are drawn from a secret only the judge holds, so nobody can tune a policy to them."},
    {"id": "held-back",
     "text": "The trials are the public frictions on starts that are not the public ones, and held-back trials whose friction and whose weight of the piece are drawn inside ranges the level states."},
    {"id": "data-only",
     "text": "An entry carries its policy as data. Nothing in an entry is executed."},
    {"id": "listed-once",
     "text": "The same policy is listed once. A second entry with an identical policy is refused, whoever submits it."},
    {"id": "daily-limit",
     "text": f"An account enters at most {DAILY} times in 24 hours."},
    {"id": "noise-is-a-tie",
     "text": "A gap smaller than the sampling noise is a tie. Each row shows its 95% noise band. Among equal scores the earlier entry is listed first."},
    {"id": "attribution",
     "text": "The account is the GitHub account that opened the issue. The author name and the directing model are declared by the submitter and are not checked."},
]

LIMITS = [
    {"text": "In simulation, on one recorded grasp of one person. A place on this board is a simulation result, and the real hand is the test that follows."},
    {"text": "Entries are public, policy included. Anyone can copy one and change a digit; the copy is a new entry, listed after the one it came from when the scores are equal."},
    {"text": "The daily limit is per account. Nothing stops one person from using several accounts."},
    {"text": "Every entry gets a handful of numbers back. Over many entries they say something about the trials, so the secret is changed from time to time, and every row is judged again when it is."},
    {"text": "The machine of the judge decides. Another processor or MuJoCo version can resolve a contact differently, so the same policy can score a little differently at home."},
]

_ROW_KEYS = {"rank", "entry_id", "account", "success_rate_pct", "noise_pp", "successes", "trials", "by_friction", "held_back"}
_ACCOUNT = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?$")
_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.S)


def repo() -> str:
    return os.environ.get("CYBERSTUDIO_BOARD_REPO") or DEFAULT_REPO


def board_url(level_id: str) -> str:
    return os.environ.get("CYBERSTUDIO_BOARD_URL") or f"https://raw.githubusercontent.com/{repo()}/{BRANCH}/{level_id}/board.json"


def where(level_id: str) -> Dict[str, Any]:
    """Where the public board of a level is, and how an entry gets there. Nothing is fetched."""
    return {"repository": repo(), "branch": BRANCH, "url": board_url(level_id), "daily_limit": DAILY,
            "enter": "cyberstudio play submit policy.json --public", "read": "cyberstudio play board --public"}


class NotOpen(PlayError):
    """The board has not been published yet."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _seconds(stamp: Any) -> float:
    try:
        return float(calendar.timegm(time.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ")))
    except ValueError:
        return 0.0


def _plain(value: Any, limit: int = 60) -> str:
    """Declared text as it may be written into an issue comment: nothing that mentions, links or formats."""
    return re.sub(r" +", " ", re.sub(r"[^A-Za-z0-9 ._:/()+-]+", " ", str(value or ""))).strip()[:limit]


# -- the trials -------------------------------------------------------------------------------------------------------
def _key(level: Level, secret: str, what: str) -> str:
    return hmac.new(secret.encode("utf-8"), f"{what}|{level.id}|{level.fingerprint()}".encode("utf-8"), hashlib.sha256).hexdigest()


def trials(level: Level, secret: str) -> List[Dict[str, Any]]:
    """What every entry of a level is played on. The same secret gives the same trials; without it they cannot be
    computed. They change with the level, so a changed level is never judged on trials an old one gave away."""
    spec = level.doc["score"]["public"]
    rng = random.Random(int(_key(level, secret, "trials")[:32], 16))
    box = float(spec["start_box_mm"]) / 1000.0
    start = lambda: (round(rng.uniform(-box, box), 6), round(rng.uniform(-box, box), 6))
    starts = [start() for _ in range(int(spec["starts"]))]
    out = [{"dxy": s, "pad_friction": float(f), "mass_kg": None, "row": i} for i, f in enumerate(level.doc["score"]["pad_friction"]) for s in starts]
    held = spec["held_back"]
    for _ in range(int(held["trials"])):
        out.append({"dxy": start(), "pad_friction": round(rng.uniform(*held["pad_friction"]), 3), "mass_kg": round(rng.uniform(*held["mass_kg"]), 4), "row": None})
    return out


def trials_id(level: Level, secret: str) -> str:
    """A name for one set of trials. It changes with the secret and with the level, and gives neither away."""
    return _key(level, secret, "name")[:8]


def judge(level: Level, policy: Dict[str, Any], secret: str) -> Dict[str, Any]:
    """Play a policy on the trials of the judge. The answer says how many held, by public friction and for the
    held-back trials together. It does not say which."""
    from . import run, sim
    if not secret:
        raise PlayError(f"The judge needs its secret, in {SECRET_ENV}. Without it the trials could be computed by anyone.")
    factory = run._factory(level, policy)
    ladder = [float(f) for f in level.doc["score"]["pad_friction"]]
    rows, held, plan = [0] * len(ladder), 0, trials(level, secret)
    for t in plan:
        try:
            raw = run._rollout(level, factory(), sim.Scenario(dxy=t["dxy"], pad_friction=t["pad_friction"], mass=t["mass_kg"]))
        except PlayError:
            raise
        except Exception as exc:
            raise PlayError(f"The policy failed during a rollout: {type(exc).__name__}: {exc}") from exc
        if run.judge(raw, level.doc["score"]["checks"])["ok"]:
            if t["row"] is None:
                held += 1
            else:
                rows[t["row"]] += 1
    n_held = sum(1 for t in plan if t["row"] is None)
    done = sum(rows) + held
    return {
        "successes": done, "trials": len(plan), "success_rate_pct": round(100.0 * done / len(plan), 1), "noise_pp": local._noise_pp(done, len(plan)),
        "pad_friction": ladder, "by_friction": rows, "starts": int(level.doc["score"]["public"]["starts"]),
        "held_back": {"successes": held, "trials": n_held}, "trials_id": trials_id(level, secret), "made_with": run.made_with(),
    }


# -- the rows and the ranking ----------------------------------------------------------------------------------------
def _rows_dir(data: Path, level_id: str) -> Path:
    return Path(data) / level_id / "entries"


def read_rows(data: Path, level_id: str) -> List[Dict[str, Any]]:
    out = []
    folder = _rows_dir(data, level_id)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(row, dict) and row.get("schema") == ROW_SCHEMA and row.get("level") == level_id:
            out.append(row)
    return out


def ranking(level: Level, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The board as it is published: the rows judged on this level and on the trials in use, best first. Rows judged
    on an earlier version of the level or on earlier trials are counted and not ranked. The policies stay in the
    row files."""
    here = level.fingerprint()
    current = [r for r in rows if r.get("level_sha256") == here]
    in_use = max(current, key=lambda r: r["judged_utc"])["trials_id"] if current else ""
    listed = [{k: v for k, v in r.items() if k not in ("policy", "schema")} for r in current if r["trials_id"] == in_use]
    listed.sort(key=lambda r: (-r["success_rate_pct"], r["entered_utc"], r["entry_id"]))
    for i, row in enumerate(listed):
        row["rank"] = i + 1
        row["tied_with_leader"] = listed[0]["success_rate_pct"] - row["success_rate_pct"] <= (listed[0]["noise_pp"] ** 2 + row["noise_pp"] ** 2) ** 0.5
    spec = level.doc["score"]["public"]
    return {
        "schema": BOARD_SCHEMA, "level": {k: level.doc[k] for k in ("id", "title", "task")}, "level_sha256": here,
        "evidence": EVIDENCE, "evidence_meaning": level.doc["evidence_meaning"], "scoring": spec["what"],
        "trials": len(level.doc["score"]["pad_friction"]) * int(spec["starts"]) + int(spec["held_back"]["trials"]), "trials_id": in_use,
        "pad_friction": level.doc["score"]["pad_friction"], "starts": int(spec["starts"]),
        "rows": listed, "entries": len(listed), "earlier_entries": len(rows) - len(listed),
        "rules": RULES, "limits": LIMITS, "repository": repo(), "daily_limit": DAILY, "updated_utc": _now(),
    }


def write_ranking(level: Level, data: Path) -> Dict[str, Any]:
    out = ranking(level, read_rows(data, level.id))
    path = Path(data) / level.id / "board.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return out


def _row(level: Level, policy: Dict[str, Any], entry_id: str, score: Dict[str, Any], account: str, issue: Optional[int],
         author: Any, agent: Any, baseline: str = "", entered: str = "") -> Dict[str, Any]:
    now = _now()
    return {
        "schema": ROW_SCHEMA, "level": level.id, "level_sha256": level.fingerprint(), "entry_id": entry_id, "evidence": EVIDENCE,
        "account": account, "issue": issue, "baseline": bool(baseline), "label": baseline,
        "author": local._text(author.get("name") if isinstance(author, dict) else author) or account,
        "agent": agent_block(agent if isinstance(agent, dict) else None, via=""),
        "policy_kind": policy["kind"], "policy": policy, **score, "entered_utc": entered or now, "judged_utc": now,
    }


def _save(data: Path, row: Dict[str, Any]) -> Path:
    folder = _rows_dir(data, row["level"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{row['entry_id']}.json"
    path.write_text(json.dumps(row, indent=1) + "\n", encoding="utf-8")
    return path


def judge_baselines(level: Level, data: Path, secret: str) -> int:
    """The entries that ship with a level are on its board from the first day, judged like any other. Returns how
    many were judged now: those not yet there for this version of the level and these trials."""
    here, name, done = level.fingerprint(), trials_id(level, secret), 0
    held = {r["entry_id"]: r for r in read_rows(data, level.id)}
    for path in sorted((level.dir / "entries").glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        policy, entry_id = local._policy(level, doc)
        old = held.get(entry_id, {})
        if old.get("level_sha256") == here and old.get("trials_id") == name:
            continue
        _save(data, _row(level, policy, entry_id, judge(level, policy, secret), "CyberStudio", None, doc.get("author"), doc.get("agent"),
                         baseline=local._text(doc.get("label"), 120) or path.stem, entered=old.get("entered_utc", "")))
        done += 1
    return done


def rejudge(level: Level, data: Path, secret: str) -> Dict[str, Any]:
    """Judge every row again: after the level changed, or after the secret did. Who entered what and when stays;
    the numbers are replaced. A policy the level no longer takes keeps its old row, which is then not ranked."""
    here, name, done, kept = level.fingerprint(), trials_id(level, secret), 0, 0
    for row in read_rows(data, level.id):
        if row.get("level_sha256") == here and row.get("trials_id") == name:
            continue
        try:
            policy, entry_id = local._policy(level, {"schema": local.ENTRY_SCHEMA, "level": level.id, "policy": row.get("policy")})
            score = judge(level, policy, secret)
        except PlayError:
            kept += 1
            continue
        fresh = {**row, **score, "policy": policy, "level_sha256": here, "judged_utc": _now()}
        if entry_id != row["entry_id"]:                 # the level names a policy differently now: the old file goes
            (_rows_dir(data, level.id) / f"{row['entry_id']}.json").unlink(missing_ok=True)
            fresh["entry_id"] = entry_id
        _save(data, fresh)
        done += 1
    board = write_ranking(level, data)
    return {"rejudged": done, "left_as_they_were": kept, "entries": board["entries"], "trials_id": board["trials_id"]}


# -- an entry arrives ------------------------------------------------------------------------------------------------
def read_entry(body: str) -> Dict[str, Any]:
    """The entry inside the text of an issue: the first fenced block that is a JSON object, or the text itself."""
    if len(body.encode("utf-8")) > MAX_BODY:
        raise PlayError(f"The issue is larger than {MAX_BODY // 1024} KB.")
    for text in [m.group(1) for m in _FENCE.finditer(body)] + [body]:
        try:
            doc = json.loads(text)
        except ValueError:
            continue
        if isinstance(doc, dict):
            return doc
    raise PlayError("No entry found. An entry is a JSON object in a ```json block; `cyberstudio play submit policy.json --public` writes one.")


def intake(body: str, account: str, issue: int, data: Path, secret: str, now: Optional[float] = None) -> Dict[str, Any]:
    """Everything the judge does with one issue: read the entry, refuse what the rules refuse, play it, write its row
    and the ranking. Returns what to answer on the issue. Never raises for a bad entry: that is an answer too."""
    data = Path(data)

    def refused(reason: str) -> Dict[str, Any]:
        return {"accepted": False, "reason": reason, "row": None,
                "reply": f"**Not entered.** {reason}\n\nNothing was added to the board."}

    if not secret:
        raise PlayError(f"The judge needs its secret, in {SECRET_ENV}. Without it the trials could be computed by anyone.")
    if not _ACCOUNT.match(str(account or "")):
        return refused("The account that opened the issue could not be read.")
    try:
        doc = read_entry(body or "")
        if doc.get("schema") != local.ENTRY_SCHEMA:
            raise PlayError(f"Not a {local.ENTRY_SCHEMA} entry.")
        if str(doc.get("level")) not in list_levels():
            raise PlayError(f"The entry names no level of this board. Levels: {', '.join(list_levels())}.")
        level = load_level(str(doc["level"]))
        policy, entry_id = local._policy(level, doc)
    except PlayError as exc:
        return refused(str(exc))
    judge_baselines(level, data, secret)
    rows = read_rows(data, level.id)
    here, name = level.fingerprint(), trials_id(level, secret)
    same = next((r for r in rows if r["entry_id"] == entry_id and r.get("level_sha256") == here and r.get("trials_id") == name), None)
    if same:
        where = f"issue #{same['issue']}" if same.get("issue") else "a baseline of the level"
        return refused(f"This policy is already on the board as entry `{entry_id}` by {same['account']} ({where}). An entry is listed once.")
    clock = time.time() if now is None else now
    recent = [r for r in rows if r.get("account") == account and not r.get("baseline") and clock - _seconds(r.get("entered_utc")) < 86400]
    if len(recent) >= DAILY:
        wait = 86400 - (clock - min(_seconds(r["entered_utc"]) for r in recent))
        return refused(f"@{account} has entered {len(recent)} times in the last 24 hours, and {DAILY} is the limit. The next entry is taken in about {max(1, round(wait / 3600))} hours.")
    try:
        score = judge(level, policy, secret)
    except PlayError as exc:
        return refused(str(exc))
    row = _row(level, policy, entry_id, score, account, int(issue), doc.get("author"), doc.get("agent"))
    _save(data, row)
    board = write_ranking(level, data)
    placed = next(r for r in board["rows"] if r["entry_id"] == entry_id)
    per = ", ".join(f"{f:g}: {n}/{score['starts']}" for f, n in zip(score["pad_friction"], score["by_friction"]))
    tied = ", tied with the leader" if placed["tied_with_leader"] and placed["rank"] > 1 else ""
    declared = _plain(row["agent"]["model"])                # inside a code span a bare address does not become a link
    reply = "\n".join([
        f"**Judged.** Entry `{entry_id}` by @{account}: **{score['successes']} of {score['trials']}** trials carried "
        f"({score['success_rate_pct']}% ± {score['noise_pp']} pp). Place **{placed['rank']} of {board['entries']}**{tied}.",
        "",
        f"- Public frictions, on starts of the judge: {per}",
        f"- Held-back trials (friction and weight not published): {score['held_back']['successes']}/{score['held_back']['trials']}",
        f"- Model, as declared: {'`' + declared + '`' if declared else 'not declared'}",
        "",
        f"{LIMITS[0]['text']} The board is `{level.id}/board.json` on the `{BRANCH}` branch; `cyberstudio play board --public` prints it.",
    ])
    return {"accepted": True, "reason": "", "row": row, "rank": placed["rank"], "of": board["entries"], "reply": reply}


# -- entering, from a machine that is not the judge --------------------------------------------------------------------
def entry_text(level: Level, policy: Any, author: str = "", agent: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The title and the text of the issue that enters a policy. Nothing here is posted."""
    doc = {"schema": local.ENTRY_SCHEMA, "level": level.id, "policy": policy}
    normal, entry_id = local._policy(level, doc)
    doc.update({"policy": normal, "author": {"name": local._text(author), "declared": True}, "agent": agent_block(agent)})
    body = "\n".join([
        f"An entry for the public board of level `{level.id}`. The policy is data: nothing in it is executed.",
        "The judge reads the block below, plays the policy and answers here.", "",
        "```json", json.dumps(doc, separators=(",", ":")), "```", ""])
    if len(body) > MAX_ISSUE:
        raise PlayError(f"This policy is {len(body) // 1024} KB as text. An entry travels as a GitHub issue, which takes {MAX_ISSUE // 1024} KB.")
    title = f"{TITLE} {level.id} {entry_id}"
    link = f"https://github.com/{repo()}/issues/new?" + urllib.parse.urlencode({"title": title, "body": body})
    return {"entry_id": entry_id, "level": level.id, "repository": repo(), "title": title, "body": body, "link": link if len(link) <= MAX_LINK else ""}


def enter(level: Level, policy: Any, author: str = "", agent: Optional[Dict[str, Any]] = None, post: bool = True) -> Dict[str, Any]:
    """Enter a policy on the public board. With the GitHub command line signed in, the issue is opened from here.
    Without it, or with `post` False, the answer holds a link that opens the same issue filled in, for a person to send."""
    out = entry_text(level, policy, author, agent)
    try:
        judged = fetch(level.id)
    except NotOpen as exc:
        raise NotOpen(f"{exc} Nothing was posted: an entry made now would wait for a judge that is not there.") from exc
    same = next((r for r in judged["rows"] if r["entry_id"] == out["entry_id"]), None) if judged.get("level_sha256") == level.fingerprint() else None
    if same:
        raise PlayError(f"This policy is already on the public board as entry {out['entry_id']} by {same['account']}. An entry is listed once. Nothing was posted.")
    out["note"] = "" if judged.get("level_sha256") == level.fingerprint() else (
        "The board judges another version of this level than the copy on this machine. The judge plays the entry on its own version; update CyberStudio to practise on the same one.")
    folder = HOME / "play" / level.id / "outbox"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{out['entry_id']}.md"
    path.write_text(out["body"], encoding="utf-8")
    out.update({"file": str(path), "posted": False, "issue": "", "problem": ""})
    gh = shutil.which("gh") if post else None
    if gh:
        try:
            ran = subprocess.run([gh, "issue", "create", "--repo", out["repository"], "--title", out["title"], "--body-file", str(path)],
                                 capture_output=True, text=True, timeout=120)
            if ran.returncode == 0 and ran.stdout.strip():
                out.update({"posted": True, "issue": ran.stdout.strip().splitlines()[-1]})
            else:
                out["problem"] = (ran.stderr or ran.stdout).strip()[-300:]
        except (OSError, subprocess.SubprocessError) as exc:
            out["problem"] = str(exc)[-300:]
    out["say"] = (
        f"Entered: {out['issue']}. The judge answers on that issue, usually within a few minutes." if out["posted"] else
        "Not posted from here. Open the link and press the green button: it is the same issue, filled in." if out["link"] else
        f"Not posted from here, and the policy is too long for a link. Open a new issue in {out['repository']} with the title above and the text of the file.")
    return out


def fetch(level_id: str, timeout: float = 8.0) -> Dict[str, Any]:
    """The published board of a level, as the judge last wrote it."""
    where = board_url(level_id)
    try:
        if re.match(r"^https?://", where):
            with urllib.request.urlopen(urllib.request.Request(where, headers={"User-Agent": "cyberstudio"}), timeout=timeout) as answer:
                text = answer.read(4 * 1024 * 1024).decode("utf-8")
        else:
            text = Path(where).read_text(encoding="utf-8")
        board = json.loads(text)
    except (urllib.error.HTTPError, FileNotFoundError) as exc:
        if isinstance(exc, FileNotFoundError) or exc.code == 404:
            raise NotOpen(f"The public board of level `{level_id}` is not open yet: nothing is published at {where}.") from exc
        raise PlayError(f"The public board could not be read from {where}: {exc}") from exc
    except (OSError, ValueError) as exc:
        raise PlayError(f"The public board could not be read from {where}: {exc}") from exc
    if not isinstance(board, dict) or board.get("schema") != BOARD_SCHEMA:
        raise PlayError(f"{where} is not a {BOARD_SCHEMA} file.")
    rows = board.get("rows")
    if not isinstance(rows, list) or not all(isinstance(r, dict) and _ROW_KEYS <= set(r) and isinstance(r["held_back"], dict) for r in rows) \
            or not {"level", "level_sha256", "scoring", "pad_friction", "starts", "limits"} <= set(board):
        raise PlayError(f"This version of CyberStudio cannot read the board at {where}. Update CyberStudio.")
    return {**board, "source": where}
