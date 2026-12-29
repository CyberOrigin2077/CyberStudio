"""Three isolated pick exercises, scored by Attributes. Local files only."""
from datetime import datetime, timezone
from functools import lru_cache
from importlib import metadata
import json
from pathlib import Path
import re
import threading
import time
from uuid import uuid4

from .attributes import catalog, spec
from .paths import HOME
from .play.level import physics_ready

# Public viewer slug -> exact Attributes row, label, starting grasp.
OBJECTS = {
    "bottle-cap": ("bottle-cap", "Bottle cap", "tripod.top.narrow.centre"),
    "pet-bottle": ("bottle", "PET bottle", "tripod.top.narrow.centre"),
    "spatula": ("spatula", "Spatula", "pinch5.top.narrow.centre"),
}
SETTINGS = {(round(d * 1000), round(s * 1000)): (d, s) for d, s in spec.SETTINGS}
SCHEMA = "cyberstudio.object-pick/v1"
_BOARD_LOCK = threading.Lock()


def _required_slug(value):
    if type(value) is not str or value not in OBJECTS:
        raise ValueError("Choose bottle-cap, pet-bottle or spatula.")
    return value


def _one(q, key, default=None):
    values = q.get(key, [default])
    if type(values) is not list or len(values) != 1:
        raise ValueError(f"Use one {key}.")
    return values[0]


@lru_cache(maxsize=3)
def _grasp_options(slug):
    model, _, starter = OBJECTS[slug]
    cells = next(o for o in catalog.load()["objects"] if o["id"] == model)["cells"]
    available = [a for a in spec.ATTRIBUTES if cells[a["id"]]["status"] == "run"]
    return sorted(available, key=lambda a: a["id"] != starter)


@lru_cache(maxsize=1)
def _version():
    try:
        engine = metadata.version("mujoco")
    except metadata.PackageNotFoundError:
        engine = "unavailable"
    # A change of model, evaluator, or engine starts a separate local board.
    return catalog.fingerprint() + "-" + re.sub(r"[^A-Za-z0-9.+_-]", "_", engine)


def _folder(slug):
    return HOME / "object-trials" / "v1" / _version() / slug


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
    if not isinstance(result, dict) or result.get("object") != slug or result.get("run") != run or result.get("version") != _version() or result.get("schema") != SCHEMA:
        raise ValueError("Run and evaluator do not match.")
    return result


def _score(slug, payload):
    if set(payload) != {"action", "object", "attribute", "depth_mm", "squeeze_mm"}:
        raise ValueError("Supply only action, object, attribute, depth_mm and squeeze_mm.")
    attr = next((a for a in _grasp_options(slug) if a["id"] == payload["attribute"]), None)
    if not attr:
        raise ValueError("Choose an available grasp for this object.")
    pair = payload["depth_mm"], payload["squeeze_mm"]
    if any(type(x) is not int for x in pair) or pair not in SETTINGS:
        raise ValueError("Use a listed depth and squeeze in whole millimetres.")
    ready, reason = physics_ready()
    if not ready:
        raise ValueError(reason)
    from .attributes import matrix
    model = OBJECTS[slug][0]
    start = time.monotonic()
    # Share the scene lock with the existing Attributes view. Calling _cell would also
    # score a baseline. Run exactly one requested plan on the same official 20 trials.
    with matrix._LOCK:
        scene, geo = matrix.scene_of(model)
        hand, families = matrix.hand()
        depth, squeeze = SETTINGS[pair]
        plan = matrix.plan(scene, hand, families, attr, geo, depth=depth, squeeze=squeeze)
        if plan["status"] != "ok":
            raise ValueError(f"This setting cannot start. {plan['reason']}. Try another depth or grasp.")
        trials = matrix._trials(scene, plan, spec.SCORE_STARTS_MM)
        score = matrix._summary(trials)
    run = uuid4().hex[:16]
    result = {
        "schema": SCHEMA, "version": _version(), "evidence": "sim", "engine": {"mujoco": matrix.mj.__version__},
        "run": run, "object": slug, "model": model, "attribute": attr["id"], "depth_mm": pair[0], "squeeze_mm": pair[1],
        "created_utc": datetime.now(timezone.utc).isoformat(), "seconds": round(time.monotonic() - start, 2),
        "score": score, "trials": trials,
    }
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


def handle(q, payload=None):
    """GET the protocol, local board and optional saved run. POST one score or local entry."""
    if not isinstance(q, dict) or set(q) - {"object", "run"}:
        raise ValueError("Supported query fields are object and run.")
    if payload is not None and (not isinstance(payload, dict) or q):
        raise ValueError("Send one JSON object without query fields.")
    slug = _required_slug(_one(q, "object", "bottle-cap") if payload is None else payload.get("object"))
    model, label, starter = OBJECTS[slug]
    data = {"schema": SCHEMA, "object": slug, "name": label, "model": model, "version": _version(), "evidence": "sim"}
    if payload is None:
        ready, missing = physics_ready()
        data.update(objects=[{"slug": k, "name": v[1]} for k, v in OBJECTS.items()],
                    attributes=_grasp_options(slug), physics_available=ready, physics_missing=missing,
                    example={"action": "score", "object": slug, "attribute": starter,
                             "depth_mm": round(1000 * spec.DEPTH), "squeeze_mm": round(1000 * spec.SQUEEZE)},
                    settings=[{"depth_mm": d, "squeeze_mm": s} for d, s in SETTINGS],
                    rules={"frictions": spec.PAD_FRICTION, "starts_mm": spec.SCORE_STARTS_MM,
                           "trials": len(spec.PAD_FRICTION) * len(spec.SCORE_STARTS_MM),
                           "lift_mm": round(spec.LIFT * 1000), "rise_min_mm": round(spec.LIFT * spec.RISE_SHARE * 1000),
                           "hold_s": dict(spec.PHASES)["hold"] * spec.STEP_S, "drift_below_mm": spec.DRIFT * 1000,
                           "speed_below_mm_s": spec.SPEED * 1000, "clean_max_deg": spec.TURN,
                           "rank_by": "held", "same_score": "shared rank", "scope": "local simulation"})
        if "run" in q:
            data["result"] = _read(slug, _one(q, "run"))
    elif payload.get("action") == "score":
        data["result"] = _score(slug, payload)
    elif payload.get("action") == "enter":
        data["result"], data["entry"], data["added"] = _enter(slug, payload)
    else:
        raise ValueError("Use action score or enter.")
    data["board"] = _board(slug)
    if payload is not None:
        from . import experiment_records
        experiment_records.refresh()
    return data
