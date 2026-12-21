"""One record per research attempt, whoever ran it.

A platform job, a local ``./research`` run, a ``./remote`` run on the training server and the
agent's own report all land in the same append-only file. The dashboard and the final review read
only this file, so an attempt that is not here did not happen as far as the user can see.

Records describe what was tried. They never decide acceptance: formal verification keeps its own
frozen criteria and only copies its verdict here.
"""
from __future__ import annotations

import datetime
import fcntl
import json
from pathlib import Path

from . import env as E

SCHEMA = "CyberStudio.Attempt.v1"
WHERE = ("local", "server", "platform-job")
# What produced the actions. Neural-network RL, searched feedback laws and open-loop optimisation are
# kept apart so a searched controller is never reported as a trained network, or the reverse.
METHODS = ("rl-neural", "policy-search", "feedback-controller", "trajectory-optimization",
           "kinematic", "analysis", "other")
SOURCES = ("agent", "colleague-method", "colleague-archive", "platform")
EVIDENCE = ("human", "kinematic", "sim-server", "sim-local", "replay-archived")
STATES = ("pass", "fail", "not_reached", "unknown")
STATUS = ("running", "finished", "failed", "stopped")
CURVES = ("training", "search", "episode")
FIELDS = {"id", "parent", "where", "status", "title", "reason", "method", "method_detail",
          "control_source", "evidence", "command", "scripts", "config", "task", "seeds", "result",
          "curves", "cost", "artifacts", "role", "delegation_id", "job_id", "remote_run",
          "started", "finished", "exit_code", "note", "verdict", "extra", "step", "segment", "phenomenon", "review"}
# Where on the recommended route an attempt sits (playbook.py). Short ids; whether a step id exists is checked
# by each entry point, never here, so a record never depends on the route content.
TEXT = {"step": 8, "segment": 16, "phenomenon": 300}


def path(root=None):
    return Path(root or E.home()) / "attempts.jsonl"


def new_id():
    return "att-" + E.make_id()


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def clean_route(fields):
    """Tidy step / segment / phenomenon before an entry point writes them, so a malformed tag never stops a run.
    A too long phenomenon is cut to its limit; a step or segment that is not a short string is left out.
    Returns (fields, notes): one line per change, for the entry point to show. ``_check`` stays the last check."""
    out, notes = dict(fields), []
    for key in ("step", "segment"):
        value = out.get(key)
        if value is not None and (not isinstance(value, str) or len(value) > TEXT[key]):
            out.pop(key)
            notes.append(f"{key} 要是不超过 {TEXT[key]} 个字符的短标记（如 {'S3' if key == 'step' else '推'}），这次没写进记录")
    value = out.get("phenomenon")
    if value is not None:
        value = value if isinstance(value, str) else str(value)
        if len(value) > TEXT["phenomenon"]:
            notes.append(f"phenomenon 超过 {TEXT['phenomenon']} 个字符，记录里只留前 {TEXT['phenomenon']} 个")
            value = value[:TEXT["phenomenon"]]
        out["phenomenon"] = value
    return out, notes


def _check(fields):
    unknown = set(fields) - FIELDS
    if unknown:
        raise ValueError("尝试记录没有这些字段：" + ", ".join(sorted(unknown)))
    for key, allowed in (("where", WHERE), ("method", METHODS), ("control_source", SOURCES),
                         ("evidence", EVIDENCE), ("status", STATUS)):
        if fields.get(key) is not None and fields[key] not in allowed:
            raise ValueError(f"{key} 只能是 {'/'.join(allowed)}")
    result = fields.get("result")
    if result is not None:
        if not isinstance(result, dict):
            raise ValueError("result 是对象")
        for step in result.get("funnel", []):
            if step.get("state") not in STATES:
                raise ValueError("验收漏斗每一项的 state 只能是 " + "/".join(STATES))
    for key, most in TEXT.items():
        value = fields.get(key)
        if value is not None and (not isinstance(value, str) or len(value) > most):
            raise ValueError(f"{key} 是不超过 {most} 个字符的字符串")
    review = fields.get("review")
    if review is not None:
        if not isinstance(review, dict) or not isinstance(review.get("checks"), list):
            raise ValueError("review 是对象：{checks: [{name, state, note}], images: [路径]}")
        for c in review["checks"]:
            if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not c["name"]:
                raise ValueError("复看的每项检查要写 name")
            if c.get("state") not in STATES:
                raise ValueError("复看每项检查的 state 只能是 " + "/".join(STATES))
        images = review.get("images")
        if images is not None and (not isinstance(images, list) or not all(isinstance(i, str) for i in images)):
            raise ValueError("review.images 是图片路径的列表")
    for curve in fields.get("curves") or []:
        if curve.get("kind") not in CURVES or not curve.get("path"):
            raise ValueError("曲线要写 kind（training/search/episode）和 path")
    json.dumps(fields, allow_nan=False, default=lambda v: v.tolist())


def _write(line, root):
    file = path(root)
    file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(line, ensure_ascii=False, allow_nan=False, default=lambda v: v.tolist())
    with file.open("a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(text + "\n")
            f.flush()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def start(root=None, **fields):
    """Open an attempt and return its id. ``where`` and ``method`` are required."""
    if not fields.get("where") or not fields.get("method"):
        raise ValueError("新尝试至少要写 where 和 method")
    fields.setdefault("id", new_id())
    fields.setdefault("status", "running")
    fields.setdefault("control_source", "agent")
    fields.setdefault("started", now())
    _check(fields)
    _write(dict(schema=SCHEMA, op="start", at=now(), **fields), root)
    return fields["id"]


def update(aid, root=None, **fields):
    """Add or replace fields of an existing attempt. Earlier lines are never rewritten."""
    if "id" in fields:
        raise ValueError("不能改尝试编号")
    _check(fields)
    if fields.get("status") in ("finished", "failed", "stopped"):
        fields.setdefault("finished", now())
    _write(dict(schema=SCHEMA, op="update", at=now(), id=aid, fields=fields), root)


def load(root=None):
    """Merged attempts in the order they were opened. Unreadable lines are reported, not skipped silently."""
    file = path(root)
    merged, order, broken = {}, [], 0
    if not file.is_file():
        return []
    for raw in file.read_text(encoding="utf-8").splitlines():
        try:
            line = json.loads(raw)
        except json.JSONDecodeError:
            broken += 1
            continue
        if line.get("op") == "start":
            if not isinstance(line.get("id"), str):
                broken += 1
                continue
            body = {k: v for k, v in line.items() if k not in ("schema", "op", "at")}
            if body["id"] not in merged:
                order.append(body["id"])
            merged[body["id"]] = body
        elif line.get("op") == "update" and line.get("id") in merged:
            merged[line["id"]].update(line.get("fields", {}))
    out = [merged[i] for i in order]
    if broken:
        out.append(dict(id="att-unreadable", status="failed", where="local", method="other",
                        note=f"attempts.jsonl 有 {broken} 行无法解析"))
    return out


def get(aid, root=None):
    for a in load(root):
        if a["id"] == aid:
            return a
    raise KeyError(aid)
