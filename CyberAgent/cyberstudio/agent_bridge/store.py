"""
The one file the grants, the reservations and the turns are written in.

A small SQLite file under the home of this installation. Every writer on this machine, whichever program it is,
goes through it, so two of them cannot both take the last of a daily amount, and one turn is written once.

Standard library only.
"""

import contextlib
import sqlite3
import time
from typing import Any, Dict, Iterator, List, Optional

from .. import paths

_TABLES = (
    "CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, target TEXT NOT NULL, browser TEXT NOT NULL, account TEXT NOT NULL, level TEXT NOT NULL, "
    "kind TEXT NOT NULL, scope TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, revoked REAL, used INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS holds (id TEXT PRIMARY KEY, grant_id TEXT NOT NULL, target TEXT NOT NULL, day TEXT NOT NULL, task TEXT UNIQUE, "
    "rollouts INTEGER NOT NULL, requests INTEGER NOT NULL, used_rollouts INTEGER, used_requests INTEGER, made REAL NOT NULL, settled REAL)",
    "CREATE TABLE IF NOT EXISTS turns (task TEXT NOT NULL, epoch INTEGER NOT NULL, revision INTEGER NOT NULL, op TEXT NOT NULL, asked REAL NOT NULL, "
    "ended REAL, outcome TEXT, decision TEXT, seconds REAL, tokens INTEGER, PRIMARY KEY (task, epoch, revision, op))",
)


@contextlib.contextmanager
def write() -> Iterator[sqlite3.Connection]:
    """One short transaction that holds the file for writing from its first statement."""
    root = paths.home() / "agent"
    root.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(root / "bridge.sqlite"), timeout=15.0, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")
        for sql in _TABLES:
            con.execute(sql)
        yield con
        con.execute("COMMIT")
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def rows(sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
    with write() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


# -- the turns of a task ---------------------------------------------------------------------------------------------
def turn_begin(task: str, epoch: int, revision: int, op: str) -> bool:
    """Write down that the model is about to be asked. False when this very turn was written before: it is not
    asked a second time."""
    with write() as con:
        try:
            con.execute("INSERT INTO turns (task, epoch, revision, op, asked) VALUES (?, ?, ?, ?, ?)", (task, int(epoch), int(revision), op, time.time()))
        except sqlite3.IntegrityError:
            return False
    return True


def turn_end(task: str, epoch: int, revision: int, op: str, outcome: str, decision: Optional[str] = None, seconds: Optional[float] = None, tokens: Optional[int] = None) -> None:
    with write() as con:
        con.execute("UPDATE turns SET ended = ?, outcome = ?, decision = ?, seconds = ?, tokens = ? WHERE task = ? AND epoch = ? AND revision = ? AND op = ?",
                    (time.time(), outcome, decision, seconds, tokens, task, int(epoch), int(revision), op))


def turns(task: str) -> List[Dict[str, Any]]:
    return rows("SELECT * FROM turns WHERE task = ? ORDER BY asked", (task,))
