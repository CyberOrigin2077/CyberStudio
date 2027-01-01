"""Local browser API for free grasp practice, recorded poses and frozen policies."""
from __future__ import annotations

import json
import logging
import re

from . import free_grasp as game
from .agent_bridge import web as guard

LOG = logging.getLogger(__name__)
ROOT = "/api/free-grasp"
POLICY_LIMIT = 256 * 1024
JOB = re.compile(r"fg-[a-f0-9]{16}")
CANDIDATE = re.compile(r"r[1-9][0-9]?-[1-4]|final")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


def _require(ok):
    if not ok:
        raise game.Problem("请检查挑战参数。", "Check the challenge parameters.")


def _unique(pairs):
    value = dict(pairs)
    _require(len(value) == len(pairs))
    return value


def _read_body(handler):
    # Bound the allocation before reading. Leave room for the import envelope.
    raw_size = handler.headers.get("Content-Length", "")
    _require(raw_size.isascii() and raw_size.isdecimal() and len(raw_size) <= 10)
    size = int(raw_size)
    if size > POLICY_LIMIT + 4096:
        raise game.Problem("策略文件不能超过 256 KiB。", "Policies must fit within 256 KiB.", 413)
    try:
        raw = handler.rfile.read(size)
        _require(len(raw) == size)
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise game.Problem("请使用有效的 JSON。", "Use valid JSON.") from None


def _validate(payload):
    _require(type(payload) is dict)
    action = payload.get("action")
    if action in ("stop", "evaluate", "submit"):
        _require(set(payload) == {"action", "id"} and isinstance(payload["id"], str) and JOB.fullmatch(payload["id"]))
        return
    _require(action in ("start", "start-code", "import"))
    name = payload.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise game.Problem("昵称以英文或数字开头，限 32 个英文字符、数字、短横线或下划线。",
                           "Use up to 32 letters, numbers, hyphens or underscores. Start with a letter or number.")
    if action in ("start", "start-code"):
        if action == "start-code":
            _require(set(payload) == {"action", "name", "model", "consent"})
            _require(payload["consent"] == "code-session")
        else:
            _require(set(payload) == {"action", "name", "model", "rounds", "consent"})
            _require(payload["consent"] == "one-session")
            _require(type(payload["rounds"]) is int and 1 <= payload["rounds"] <= 8)
        model = payload["model"]
        _require(isinstance(model, str) and model.strip() and model.isprintable() and len(model)<=128)
    else:
        _require(set(payload) == {"action", "name", "policy"} and type(payload["policy"]) is dict)
        try:
            size = len(json.dumps(payload["policy"], allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode())
        except (ValueError, TypeError, RecursionError):
            raise game.Problem("请检查策略的 JSON 格式。", "Check the JSON policy.") from None
        if size > POLICY_LIMIT:
            raise game.Problem("策略文件不能超过 256 KiB。", "Policies must fit within 256 KiB.", 413)


def api(handler, path, qs, payload=None):
    send = handler._send_json
    addr, headers = handler.client_address[0], handler.headers
    try:
        guard.reader(addr, headers)
        if path not in (ROOT, ROOT + "/motion", ROOT + "/policy", ROOT + "/kit", ROOT + "/source"):
            return send({"error": "找不到这个页面。", "error_en": "Page not found."}, status=404)
        if handler.command == "POST":
            if path != ROOT:
                return send({"error": "该文件只支持读取。", "error_en": "This file is read-only."},
                            status=405, headers={"Allow": "GET"})
            _require(not qs and headers.get_content_type() == "application/json")
            mark = guard.writer(addr, headers)
            if payload is None:
                payload = _read_body(handler)
            _validate(payload)
            jid = game.action(mark, payload)
            state = game.state(jid)
            return send(dict(state, header=guard.HEADER, token=guard.token(mark)))

        _require(handler.command == "GET" and all(len(v) == 1 for v in qs.values()))
        query = {key: values[0] for key, values in qs.items()}
        jid = query.get("id")
        if "id" in query:
            _require(isinstance(jid, str) and JOB.fullmatch(jid))
        if path == ROOT + "/kit":
            _require(not query)
            return handler._serve_file(game.practice_kit(), download=True)
        if path in (ROOT + "/motion", ROOT + "/policy", ROOT + "/source"):
            if path.endswith("/motion"):
                _require(set(query) == {"id", "candidate"} and CANDIDATE.fullmatch(query["candidate"]))
                file = game.motion(jid, query["candidate"])
            else:
                _require(set(query) == {"id"})
                file = game.source_file(jid) if path.endswith("/source") else game.policy_file(jid)
            if not file.is_absolute() or file.is_symlink() or not file.is_file():
                raise game.Problem("找不到这份记录。", "This record is unavailable.", 404)
            return handler._serve_file(file, download=not path.endswith("/motion"))

        _require(path == ROOT and (not query or set(query) == {"id"} or query == {"check": "1"}))
        mark = guard.mark_of(headers.get("Cookie"))
        extra = {}
        if not mark:
            cookie = guard.new_mark()
            mark = cookie["mark"]
            extra["Set-Cookie"] = cookie["header"]
        state = dict(game.state(jid))
        if "check" in query:
            info = dict(game.probe(mark))
            if "version" in info:
                info["codex_version"] = info.pop("version")
            state.update(info)
        return send(dict(state, header=guard.HEADER, token=guard.token(mark)), headers=extra)
    except guard.Denied as exc:
        return send({"error": "请从本机挑战页重试。", "error_en": "Retry on the local challenge page."}, status=exc.status)
    except game.Problem as exc:
        return send({"error": exc.zh, "error_en": exc.en}, status=exc.status)
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception:
        LOG.exception("Free grasp request failed")
        return send({"error": "无法完成请求，请稍后重试。", "error_en": "Could not complete the request. Try again."}, status=500)
