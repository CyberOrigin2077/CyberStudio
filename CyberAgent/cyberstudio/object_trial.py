"""Library picks, scored by the fixed Wuji Hand 2.2 evaluator on this computer."""
from datetime import datetime, timezone
from importlib import metadata
import hashlib
import json
import logging
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
import re
import threading
import time
from uuid import uuid4

from .attributes import catalog, library, picking, spec
from .paths import HOME
from .play.level import physics_ready

HAND = "Wuji Hand 2.2"
OBJECTS = library.ITEMS  # Exactly the same slugs as the object viewer.
SETTINGS = picking.PAIRS
SCHEMA = "cyberstudio.object-pick/v1"
_BOARD_LOCK = threading.Lock()
_AUTO_LOCK = threading.Lock()
_LOG = logging.getLogger(__name__)
_ASSET_ERRORS = (OSError, ValueError, TypeError, IndexError, KeyError, RuntimeError,
                 ArithmeticError, zipfile.BadZipFile, ET.ParseError)


def inventory():
    """Package-level eligibility only. Check table geometry on demand."""
    objects = [library.public(item) for item in OBJECTS.values()]
    return dict(library=True, hand=HAND, protocol=library.PROTOCOL, objects=objects,
                total=len(objects), available=sum(int(o["available"]) for o in objects))


def _required_slug(value):
    if type(value) is not str or value not in OBJECTS:
        raise ValueError("Select an object from the local library.")
    return value


def _one(q, key, default=None):
    values = q.get(key, [default])
    if type(values) is not list or len(values) != 1:
        raise ValueError(f"Use one {key}.")
    return values[0]


def _options(slug):
    item = OBJECTS[_required_slug(slug)]
    if item["issue"]:
        return [], item["issue"]
    if not physics_ready()[0]:
        return [], "physics"
    try:
        choices, issue = picking.options(slug)
        return choices, issue or ("" if choices else "grasp")
    except ImportError:
        return [], "physics"
    except _ASSET_ERRORS as exc:
        _LOG.warning("Invalid pick asset %s (%s)", slug, type(exc).__name__)
        return [], "invalid"


def _grasp_options(slug):
    return _options(slug)[0]


def _version(slug):
    """A model, judge or MuJoCo update starts a new local board."""
    _required_slug(slug)
    try:
        engine = metadata.version("mujoco")
    except metadata.PackageNotFoundError:
        engine = "unavailable"
    key = (library.PROTOCOL, catalog.fingerprint(), library.digest(slug), engine)
    return hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()


def _folder(slug):
    return HOME / "object-trials" / "v1" / _version(slug) / slug


def _write(file: Path, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix("." + uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(value, allow_nan=False) + "\n", encoding="utf-8")
        tmp.replace(file)
    finally:
        if tmp.exists():
            tmp.unlink()


def _read(slug, run):
    if type(run) is not str or not re.fullmatch(r"[0-9a-f]{16}", run):
        raise ValueError("Use the run ID returned by Score.")
    try:
        result = json.loads((_folder(slug) / "runs" / f"{run}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Run unavailable for this object and evaluator on this machine.") from exc
    if not isinstance(result, dict) or result.get("object") != slug or result.get("run") != run or result.get("version") != _version(slug) or result.get("schema") != SCHEMA:
        raise ValueError("Run and evaluator do not match.")
    return result


def _score(slug, payload, *, search=None, recording=None):
    if set(payload) != {"action", "object", "attribute", "depth_mm", "squeeze_mm"}:
        raise ValueError("Supply only action, object, attribute, depth_mm and squeeze_mm.")
    ready, reason = physics_ready()
    if not ready:
        raise ValueError(reason)
    attr = next((a for a in _grasp_options(slug) if a["id"] == payload["attribute"]), None)
    if not attr:
        raise ValueError("Choose an available grasp for this object.")
    pair = payload["depth_mm"], payload["squeeze_mm"]
    if any(type(x) is not int for x in pair) or pair not in SETTINGS or list(pair) not in attr["pairs"]:
        raise ValueError("Use a listed depth and squeeze in whole millimetres.")
    from .attributes import matrix
    start = time.monotonic()
    with matrix._LOCK:
        scene, plan = picking.plan_for(slug, attr, pair)
        if plan["status"] != "ok":
            raise ValueError(f"This setting cannot start. {plan['reason']}. Try another depth or grasp.")
        if recording is None:
            trials = matrix._trials(scene, plan, spec.SCORE_STARTS_MM)
        else:
            from .object_motion import recorded_trials
            trials = recorded_trials(scene, plan, recording)
        score = matrix._summary(trials)
    run = uuid4().hex[:16]
    result = {
        "schema": SCHEMA, "version": _version(slug), "evidence": "sim", "engine": {"mujoco": matrix.mj.__version__},
        "run": run, "object": slug, "model": slug, "hand": HAND, "protocol": library.PROTOCOL, "attribute": attr["id"], "depth_mm": pair[0], "squeeze_mm": pair[1],
        "created_utc": datetime.now(timezone.utc).isoformat(), "seconds": round(time.monotonic() - start, 2),
        "score": score, "trials": trials,
    }
    if search is not None:
        result["search"] = search
    _write(_folder(slug) / "runs" / f"{run}.json", result)
    return result


def _board(slug):
    path = _folder(slug) / "board.json"
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Cannot read this local board.")
    return rows


def _enter(slug, payload):
    if set(payload) - {"action", "object", "run", "author"}:
        raise ValueError("A local entry accepts only a run ID, object and optional author.")
    author = payload.get("author", "")
    if type(author) is not str or len(author) > 48 or any(not c.isprintable() for c in author):
        raise ValueError("Use at most 48 printable characters for the author.")
    result = _read(slug, payload.get("run"))
    with _BOARD_LOCK:
        rows = _board(slug)
        key = ("attribute", "depth_mm", "squeeze_mm")
        existing = next((r for r in rows if all(r[k] == result[k] for k in key)), None)
        if existing:
            return result, existing, False
        row = {name: result[name] for name in (*key, "run", "created_utc")}
        row.update(author=author.strip() or "Anonymous", held=result["score"]["held"], clean=result["score"]["clean"])
        rows.append(row)
        rows.sort(key=lambda r: -r["held"])
        for n, item in enumerate(rows):
            item["rank"] = n + 1 if n == 0 or item["held"] != rows[n - 1]["held"] else rows[n - 1]["rank"]
        _write(_folder(slug) / "board.json", rows)
        return result, row, True


def _auto(requested):
    """Choose before evaluating. A failed or zero-hold run is still the final result."""
    ready, missing = physics_ready()
    if not ready:
        raise ValueError(missing)
    if requested != "auto":
        _required_slug(requested)
    skipped = []
    candidates = []
    def skip(slug, reason):
        zh, en = library.REASONS[reason]
        skipped.append(dict(object=slug, reason_code=reason, reason=zh, reason_en=en))

    for slug in OBJECTS if requested == "auto" else [requested]:
        issue = OBJECTS[slug]["issue"]
        if issue:
            skip(slug, issue)
            continue
        try:
            count = sum(1 for p in (_folder(slug) / "runs").glob("*.json") if p.is_file())
        except _ASSET_ERRORS:
            skip(slug, "invalid")
            continue
        candidates.append((count, slug))
    for count, slug in sorted(candidates):
        choices, issue = _options(slug)
        if issue:
            skip(slug, issue)
            continue
        try:
            winner, search = picking.search(slug, choices)
        except _ASSET_ERRORS as exc:
            _LOG.warning("Search unavailable %s (%s)", slug, type(exc).__name__)
            skip(slug, "invalid")
            continue
        search.update(requested=requested, object=slug, prior_runs=count, skipped=skipped)
        # No test result is used to select or discard an object.
        return slug, _score(slug, dict(action="score", object=slug, **winner), search=search)
    if requested != "auto" and skipped:
        raise ValueError(skipped[0]["reason_en"])
    _LOG.info("No suitable grasp for local selection: %s", skipped)
    raise ValueError("No suitable grasp in the current library.")


def _rules():
    return dict(frictions=spec.PAD_FRICTION, starts_mm=spec.SCORE_STARTS_MM,
                trials=len(spec.PAD_FRICTION) * len(spec.SCORE_STARTS_MM),
                lift_mm=round(spec.LIFT * 1000), rise_min_mm=round(spec.LIFT * spec.RISE_SHARE * 1000),
                hold_s=dict(spec.PHASES)["hold"] * spec.STEP_S, drift_below_mm=spec.DRIFT * 1000,
                speed_below_mm_s=spec.SPEED * 1000, clean_max_deg=spec.TURN,
                rank_by="held", same_score="shared rank", scope="local simulation")


def handle(q, payload=None, *, recording=None):
    """GET the protocol and saved results. POST a manual trial, local search or confirmed entry."""
    if not isinstance(q, dict) or set(q) - {"object", "run"}:
        raise ValueError("Supported query fields are object and run.")
    if payload is not None and (not isinstance(payload, dict) or q):
        raise ValueError("Send one JSON object without query fields.")
    result = None
    action = None if payload is None else payload.get("action")
    if action == "auto":
        if set(payload) != {"action", "object"}:
            raise ValueError("Automatic selection accepts only action and object.")
        with _AUTO_LOCK:
            slug, result = _auto(payload["object"])
    else:
        slug = _required_slug(_one(q, "object", "bottle-cap") if payload is None else payload.get("object"))
    item = OBJECTS[slug]
    issue = item["issue"]
    version = ""
    if not issue:
        try:
            version = _version(slug)
        except _ASSET_ERRORS:
            issue = "invalid"
    data = dict(schema=SCHEMA, object=slug, version=version, evidence="sim",
                hand=HAND, library=True, protocol=library.PROTOCOL)
    if payload is None:
        ready, missing = physics_ready()
        attrs, issue = ([], issue) if issue else _options(slug)
        data.update(objects=inventory()["objects"], attributes=attrs,
                    physics_available=ready and issue!="physics",
                    physics_missing=missing or (library.REASONS[issue][1] if issue else ""),
                    settings=[{"depth_mm": d, "squeeze_mm": s} for d, s in SETTINGS],
                    example={}, rules=_rules())
        if attrs:
            d,s = attrs[0]["pairs"][0]
            data["example"] = dict(action="score", object=slug, attribute=attrs[0]["id"],
                                   depth_mm=d, squeeze_mm=s)
        if "run" in q:
            data["result"] = _read(slug, _one(q, "run"))
    elif issue:
        raise ValueError(library.REASONS[issue][1])
    elif action == "score":
        data["result"] = (_score(slug, payload) if recording is None else
                          _score(slug, payload, recording=recording))
    elif action == "auto":
        data["result"] = result
    elif action == "enter":
        data["result"], data["entry"], data["added"] = _enter(slug, payload)
    else:
        raise ValueError("Use action score, auto or enter.")
    data.update(library.public(item, issue))
    data["board"] = _board(slug) if version else []
    if payload is not None:
        from . import experiment_records
        experiment_records.refresh()
    return data
