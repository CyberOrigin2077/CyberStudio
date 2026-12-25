"""
Scoring a policy on a physics level, and everything that follows from a score: the certificate, its check by
re-run, the replay of one rollout, and a small search for people and agents who want a starting point.

A score is a grid. Every row is one fingertip friction, from grippy to slippery; every column is one start of the
object. A cell holds when the piece is lifted, stays with the hand and is set down in place. The points are the
cells that hold.

Needs numpy and mujoco. Call `level.require_physics()` first; the functions here assume it passed.
"""

import hashlib
import json
import math
import platform
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..certs import agent_block
from ..paths import HOME
from . import policy as policies
from .level import EVIDENCE, Level, PlayError, load_level

CERT_SCHEMA = "cyberstudio.play-cert/v1"
REPLAY_SCHEMA = "cyberstudio.play-replay/v1"
SEARCH_DEFAULT, SEARCH_MAX = 600, 3000        # rollouts one search may spend

Factory = Callable[[], Callable[[Any], Any]]   # makes the policy function of one rollout
_ENVS: Dict[str, Any] = {}
# One simulation is shared by the whole process, and the page and the MCP endpoint call from several threads.
_LOCK = threading.Lock()


def _env(level: Level):
    """One simulation per level and process. Building it parses the model, which takes longer than a rollout."""
    from . import sim
    key = level.fingerprint()
    if key not in _ENVS:
        _ENVS.clear()
        _ENVS[key] = sim.LevelEnv(level)
    return _ENVS[key]


def _rollout(level: Level, policy: Any, scenario: Any, record: bool = False) -> Dict[str, Any]:
    from . import sim
    with _LOCK:
        return sim.rollout(_env(level), policy, scenario, record=record)


def _factory(level: Level, doc: Dict[str, Any]) -> Factory:
    steps = int(level.doc["control"]["steps"]) + int(level.doc["control"]["settle_steps"])
    return lambda: policies.compile_policy(doc, steps)


def normalize(level: Level, doc: Any) -> Dict[str, Any]:
    c = level.doc["control"]
    return policies.normalize(doc, c["joints"], int(level.doc["observation"]["size"]), int(c["steps"]) + int(c["settle_steps"]))


def judge(raw: Dict[str, Any], checks: Dict[str, Any]) -> Dict[str, bool]:
    """The three checks of a level on what one rollout did."""
    lifted = raw["lift_m"] >= checks["lifted"]["lift_min_fraction"] * raw["lift_ref_m"]
    carried = (raw["error_max_while_held_m"] <= checks["carried"]["error_max_m"]
               and raw["turn_max_while_held_rad"] <= math.radians(checks["carried"]["turn_max_deg"]))
    placed = raw["final_xy_m"] <= checks["placed"]["final_xy_max_m"] and raw["final_speed_m_s"] <= checks["placed"]["final_speed_max_m_s"]
    return {"lifted": bool(lifted), "carried": bool(carried), "placed": bool(placed), "ok": bool(lifted and carried and placed)}


def _cell(raw: Dict[str, Any], verdict: Dict[str, bool], pad: float, start: int) -> Dict[str, Any]:
    return {
        "pad_friction": pad, "start": start, **verdict,
        "lift_mm": round(raw["lift_m"] * 1000, 1), "error_max_mm": round(raw["error_max_while_held_m"] * 1000, 1),
        "turn_max_deg": round(math.degrees(raw["turn_max_while_held_rad"]), 1),
        "final_xy_mm": round(raw["final_xy_m"] * 1000, 1), "final_speed_mm_s": round(raw["final_speed_m_s"] * 1000, 1), "contact_agreement": round(raw["contact_agreement"], 3),
        "peak_force_n": round(max(raw["peak_force_n"]), 1),
    }


def evaluate(level: Level, factory: Optional[Factory] = None, starts_m: Optional[Sequence[Sequence[float]]] = None) -> Dict[str, Any]:
    """Every start on every friction of the level. `factory` None is the reference with nothing added."""
    from . import sim
    spec = level.doc["score"]
    starts = [tuple(s) for s in starts_m] if starts_m is not None else [(x / 1000.0, y / 1000.0) for x, y in spec["starts_mm"]]
    ladder = [float(f) for f in spec["pad_friction"]]
    clock = time.time()
    cells, grid = [], []
    for pad in ladder:
        row = []
        for i, start in enumerate(starts):
            try:
                raw = _rollout(level, factory() if factory else None, sim.Scenario(dxy=start, pad_friction=pad))
            except PlayError:
                raise
            except Exception as exc:                      # a policy written as code can fail in any way
                raise PlayError(f"The policy failed during a rollout: {type(exc).__name__}: {exc}") from exc
            verdict = judge(raw, spec["checks"])
            cells.append(_cell(raw, verdict, pad, i))
            row.append(int(verdict["ok"]))
        grid.append(row)
    failed = {name: sum(1 for c in cells if not c[name]) for name in ("lifted", "carried", "placed")}
    return {
        "points": sum(map(sum, grid)), "of": len(ladder) * len(starts), "pad_friction": ladder,
        "starts_mm": [[round(s[0] * 1000, 3), round(s[1] * 1000, 3)] for s in starts],
        "grid": grid, "by_friction": [sum(row) for row in grid], "failed_checks": failed, "cells": cells,
        "rollouts": len(cells), "seconds": round(time.time() - clock, 2),
    }


def baseline(level: Level) -> Dict[str, Any]:
    """What the reference scores with nothing added. Written into level.json when the level is made."""
    got = evaluate(level)
    return {"what": "zero residual: the hand follows the reference as it is", **{k: got[k] for k in ("points", "of", "grid", "by_friction")}}

# -- what is kept on this machine, by name -------------------------------------------------------------------------
_RUN_ID = re.compile(r"^[0-9a-f]{12}$")
_ENTRY_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def _named(folder: Path, name: str) -> Optional[Path]:
    """The file of that name among the files of a folder. The name can come from a request, so it is compared
    with what is there and never made into a path."""
    return next((path for path in sorted(folder.glob("*.json")) if path.stem == name), None) if folder.is_dir() else None


def policy_of(level: Level, name: Any) -> Optional[Dict[str, Any]]:
    """The policy behind a name the page or an agent uses: `reference` for none, the id of a run kept on this
    machine, or the name of an entry that ships with the level. Only policies written as data have a name here."""
    name = str(name or "reference")
    if name == "reference":
        return None
    try:
        kept = _named(runs_dir(level.id), name) if _RUN_ID.match(name) else None
        if kept:
            policy = json.loads(kept.read_text(encoding="utf-8"))["policy"]
            if policy.get("form") != "data":
                raise PlayError("That run is a policy written as code. It runs from the command line only: cyberstudio play run policy.py")
            return policy["document"]
        bundled = _named(level.dir / "entries", name) if _ENTRY_NAME.match(name) else None
        if bundled:
            return json.loads(bundled.read_text(encoding="utf-8"))["policy"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PlayError(f"Run '{name}' cannot be read: {exc}") from exc
    raise PlayError(f"No run '{name}' on this machine.")


def local_runs(level: Level, limit: int = 40) -> List[Dict[str, Any]]:
    """The certificates kept on this machine for a level, newest first. Reads files; needs no physics."""
    folder = runs_dir(level.id)
    files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
    here, out = level.fingerprint(), []
    for path in files[:limit]:
        try:
            cert = json.loads(path.read_text(encoding="utf-8"))
            policy, score = cert["policy"], cert["score"]
            doc = policy.get("document") or {}
            out.append({
                "run": path.stem, "points": int(score["points"]), "of": int(score["of"]), "grid": score["grid"], "by_friction": score["by_friction"],
                "form": policy.get("form", "data"), "kind": doc.get("kind") or "python", "note": str(doc.get("note") or policy.get("file") or "")[:120],
                "agent": cert.get("agent"), "created_utc": cert.get("created_utc"), "same_level": cert.get("level_sha256") == here, "file": str(path),
            })
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def overview(level: Level) -> Dict[str, Any]:
    """The level, the examples that ship with it and the runs kept here: what the page opens with."""
    from . import public
    return {**level.summary(), "examples": level.doc.get("examples") or [], "runs": local_runs(level),
            "search": {"default_rollouts": SEARCH_DEFAULT, "max_rollouts": SEARCH_MAX, "rollout_ms": 40}, "public_board": public.where(level.id)}


def made_with() -> Dict[str, str]:
    import mujoco
    import numpy
    return {"mujoco": mujoco.__version__, "numpy": numpy.__version__, "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.machine()}"}


def _result_sha(level_sha: str, policy_sha: str, grid: List[List[int]]) -> str:
    text = json.dumps({"level": level_sha, "policy": policy_sha, "grid": grid}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def runs_dir(level_id: str) -> Path:
    return HOME / "play" / level_id / "runs"


def play(level: Level, doc: Optional[Dict[str, Any]] = None, python_file: Optional[str] = None,
         agent: Optional[Dict[str, Any]] = None, save: bool = True) -> Dict[str, Any]:
    """Score one policy and write its certificate. `doc` is a policy as data, `python_file` one as code; with
    neither the reference is played as it is."""
    if python_file:
        source = Path(python_file).read_text(encoding="utf-8")
        factory = policies.load_python(python_file, level.summary())
        policy = {"form": "python", "file": Path(python_file).name, "sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(), "source": source}
    else:
        doc = normalize(level, doc if doc is not None else policies.zero(level.doc["control"]["joints"]))
        factory = _factory(level, doc)
        policy = {"form": "data", "sha256": policies.sha256(doc), "document": doc}
    score = evaluate(level, factory)
    level_sha = level.fingerprint()
    base = level.doc.get("baseline") or {}
    cert = {
        "schema": CERT_SCHEMA, "level": level.id, "level_sha256": level_sha, "evidence": EVIDENCE,
        "evidence_meaning": level.doc["evidence_meaning"], "policy": policy,
        "score": {k: score[k] for k in ("points", "of", "pad_friction", "starts_mm", "grid", "by_friction")},
        "baseline": {"points": base.get("points"), "of": base.get("of")},
        "result_sha256": _result_sha(level_sha, policy["sha256"], score["grid"]),
        "made_with": made_with(), "agent": agent_block(agent), "created_utc": _now(), "limits": level.doc["limits"],
    }
    out = {"run": policy["sha256"][:12], "level": level.id, "score": score, "baseline": cert["baseline"], "certificate": cert, "file": None}
    if save:
        folder = runs_dir(level.id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{out['run']}.json"
        path.write_text(json.dumps(cert, indent=1) + "\n", encoding="utf-8")
        out["file"] = str(path)
    return out


def verify_cert(cert: Dict[str, Any], trust_code: bool = False) -> Dict[str, Any]:
    """Play the policy of a certificate again and compare the grid. A policy written as code is only run when the
    caller says the code is trusted."""
    if not isinstance(cert, dict) or cert.get("schema") != CERT_SCHEMA:
        return {"ok": False, "reason": f"Not a {CERT_SCHEMA} certificate."}
    policy, stated = cert.get("policy") or {}, cert.get("score") or {}
    try:
        level = load_level(str(cert.get("level")))
        if policy.get("form") == "python":
            if not trust_code:
                return {"ok": False, "needs_trust": True, "level": level.id,
                        "reason": "The policy of this certificate is Python code, and checking it means running that code on this machine. "
                                  "Read it first; if you trust it, verify again with --trust-code."}
            scope: Dict[str, Any] = {"__name__": "cyberstudio_policy"}
            exec(compile(str(policy.get("source") or ""), "<certificate>", "exec"), scope)
            maker = scope.get("make_policy")
            factory: Factory = (lambda: maker(level.summary())) if callable(maker) else (lambda: scope["policy"])
            policy_sha = hashlib.sha256(str(policy.get("source") or "").encode("utf-8")).hexdigest()
        else:
            doc = normalize(level, policy.get("document"))
            factory, policy_sha = _factory(level, doc), policies.sha256(doc)
        score = evaluate(level, factory)
    except (PlayError, KeyError, TypeError, ValueError) as exc:
        return {"ok": False, "reason": f"The certificate cannot be re-run: {exc}"}
    level_sha = level.fingerprint()
    same_level = cert.get("level_sha256") == level_sha
    same_grid = stated.get("grid") == score["grid"]
    edited = [key for key in ("points", "of", "by_friction", "pad_friction") if key in stated and stated[key] != score[key]] if same_grid else []
    if same_grid and policy.get("sha256") != policy_sha:
        edited.append("policy.sha256")
    if same_grid and same_level and cert.get("result_sha256") != _result_sha(level_sha, policy_sha, score["grid"]):
        edited.append("result_sha256")
    here = made_with()
    out = {
        "ok": same_grid and not edited, "level": level.id, "points": score["points"], "of": score["of"],
        "stated_points": stated.get("points"), "same_level": same_level, "evidence": EVIDENCE,
        "policy_form": policy.get("form", "data"), "made_with": cert.get("made_with"), "checked_with": here,
        "agent": cert.get("agent"), "agent_checked": False,
    }
    if not same_grid:
        other = (cert.get("made_with") or {}) != here
        out["reason"] = (
            "The level here differs from the one the certificate was made on." if not same_level else
            "The grid differs. The certificate was made with another MuJoCo version or machine, where contacts can resolve differently."
            if other else "Same level and same software, different grid: the certificate was edited.")
    elif edited:
        out["edited_fields"] = edited
        out["reason"] = f"The run reproduces, but these fields on the certificate do not match it: {', '.join(edited)}."
    return out


def replay(level: Level, doc: Optional[Dict[str, Any]], start: int = 0, pad_friction: Optional[float] = None) -> Dict[str, Any]:
    """One rollout as the replay page draws it: where every link of the hand and the piece are at every step, in
    the frame of the page (the table under the piece at its start is the origin)."""
    import numpy as np
    from . import sim
    spec = level.doc["score"]
    if not 0 <= start < len(spec["starts_mm"]):
        raise PlayError(f"start must be between 0 and {len(spec['starts_mm']) - 1}.")
    pad = float(spec["pad_friction"][0] if pad_friction is None else pad_friction)
    if not 0.01 <= pad <= 5.0:
        raise PlayError("pad_friction must be between 0.01 and 5.")
    dxy = (spec["starts_mm"][start][0] / 1000.0, spec["starts_mm"][start][1] / 1000.0)
    doc = normalize(level, doc) if doc is not None else None
    env = _env(level)
    raw = _rollout(level, _factory(level, doc)() if doc else None, sim.Scenario(dxy=dxy, pad_friction=pad), record=True)
    rec = raw.pop("record")
    origin = np.array(level.doc["scene"]["origin"], float)
    n = env.steps
    reference = np.stack([env.ref_object(k) for k in range(n)])
    reference[:, :3] -= origin
    focus = 0.5 * (env.tips_ref.mean(1) + env.obj_ref[:, :3]) - origin
    focus = np.stack([np.convolve(np.pad(focus[:, a], 20, mode="edge"), np.ones(41) / 41, mode="valid") for a in range(3)], 1)
    focus = np.concatenate([focus, np.repeat(focus[-1:], n - len(focus), 0)])
    pose, obj = rec["pose"].copy(), rec["object"].copy()
    pose[:, :, :3] -= origin
    obj[:, :3] -= origin
    at = np.where(np.abs(rec["contact_point"]).sum(-1, keepdims=True) > 0, rec["contact_point"] - origin, 0.0)
    flat = lambda a: [round(float(x), 5) for x in np.asarray(a, float).ravel()]
    verdict = judge(raw, spec["checks"])
    z0 = float(env.obj_ref[0, 2])
    return {
        "schema": REPLAY_SCHEMA, "level": level.id, "start": start, "start_mm": spec["starts_mm"][start], "pad_friction": pad,
        "steps": n, "step_s": level.doc["control"]["step_s"], "bodies": len(env.hand_bodies), "verdict": verdict,
        "cell": _cell(raw, verdict, pad, start),
        "pose": flat(pose), "object": flat(obj), "contact_point": flat(at), "contact_force": flat(rec["contact_force"]),
        "reference": flat(reference), "focus": flat(focus),
        "force_n": [[round(float(x), 2) for x in rec["force"][:, s]] for s in range(6)],
        "object_z_mm": {"simulation": [round(float(z - z0) * 1000, 1) for z in rec["object"][:, 2]],
                        "reference": [round(float(env.ref_object(k)[2] - z0) * 1000, 1) for k in range(n)]},
        "object_error_mm": [round(float(e) * 1000, 1) for e in rec["object_error"]],
        "layout": {"pose": "steps x bodies x 7: position xyz, quaternion wxyz", "object": "steps x 7", "contact_point": "steps x 6 sites x 3",
                   "contact_force": "steps x 6 sites x 3, newtons on the hand", "reference": "steps x 7", "focus": "steps x 3"},
    }


# -- a starting point: random search over one offset ---------------------------------------------------------------
def _template(level: Level) -> Dict[str, Any]:
    """A schedule that is zero until just before the first touch and after the release, and holds one offset between."""
    t, joints = level.doc["timeline"], level.doc["control"]["joints"]
    steps = [max(0, t["first_touch_step"] - 20), t["first_touch_step"] + 6, t["release_step"], t["release_step"] + 26]
    return {"schema": policies.POLICY_SCHEMA, "kind": "schedule", "knots": [{"step": s, "action": [0.0] * len(joints)} for s in steps]}


def _moved(doc: Dict[str, Any]) -> List[int]:
    """The knots a search changes: all of them, except a first or last knot that is all zeros and so marks where
    the offset fades in or out."""
    knots = doc["knots"]
    keep = list(range(len(knots)))
    if len(knots) > 2:
        if not any(knots[-1]["action"]):
            keep.pop()
        if not any(knots[0]["action"]):
            keep.pop(0)
    return keep


def _fitness(level: Level, doc: Dict[str, Any], budget: int) -> Tuple[float, int, bool]:
    """Points, plus a little for almost lifting and almost holding, counted down the frictions until a whole row
    fails. Cheaper than the full grid, and only used to compare candidates of a search. The last value is False
    when the budget ran out first."""
    from . import sim
    spec, factory = level.doc["score"], _factory(level, doc)
    total, used = 0.0, 0
    for pad in spec["pad_friction"]:
        passed, near = 0, 0.0
        for x, y in spec["starts_mm"]:
            if used >= budget:
                return total, used, False
            raw = _rollout(level, factory(), sim.Scenario(dxy=(x / 1000.0, y / 1000.0), pad_friction=float(pad)))
            used += 1
            passed += int(judge(raw, spec["checks"])["ok"])
            near += (0.3 * min(raw["lift_m"] / raw["lift_ref_m"], 1.0) + 0.2 * math.exp(-raw["error_max_while_held_m"] / 0.03)
                     + 0.2 * math.exp(-raw["turn_max_while_held_rad"] / math.radians(spec["checks"]["carried"]["turn_max_deg"])))
        total += passed + near / len(spec["starts_mm"])
        if passed == 0:
            break
    return total, used, True


def search(level: Level, rollouts: int = SEARCH_DEFAULT, seed: int = 0, start: Optional[Dict[str, Any]] = None,
           on_progress: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """Random search: add the same random change to the offset of a schedule, keep it when the hand carries the piece
    on more of the grid. It stops when `rollouts` are spent. Returns the best policy found; `play` scores it.

    This is a starting point, not a solver: it knows nothing about the hand, and it tunes to the public starts."""
    rollouts = max(1, min(int(rollouts), SEARCH_MAX))
    best = normalize(level, start) if start is not None else _template(level)
    if best["kind"] != "schedule":
        raise PlayError("The search continues from a schedule policy, or starts from none.")
    rng = random.Random(int(seed))
    n = len(level.doc["control"]["joints"])
    clock = time.time()
    best_fit, used, _ = _fitness(level, best, rollouts)
    first_fit, sigma, tried, kept = best_fit, 0.25, 0, 0
    history = [{"rollouts": used, "fitness": round(best_fit, 3)}]
    while used < rollouts:
        change = [rng.gauss(0.0, sigma) for _ in range(n)]
        cand = json.loads(json.dumps(best))
        for i in _moved(cand):
            cand["knots"][i]["action"] = [round(max(-1.0, min(1.0, a + d)), policies.DIGITS) for a, d in zip(cand["knots"][i]["action"], change)]
        fit, spent, complete = _fitness(level, cand, rollouts - used)
        used += spent
        if not complete:                   # cut short by the budget: it saw fewer cells than the best one
            break
        tried += 1
        if fit > best_fit:
            best, best_fit, kept = cand, fit, kept + 1
            sigma = min(0.5, sigma * 1.2)
            history.append({"rollouts": used, "fitness": round(fit, 3)})
            if on_progress:
                on_progress({"rollouts": used, "of": rollouts, "fitness": round(fit, 3)})
        else:
            sigma = max(0.03, sigma * 0.93)
    best["note"] = f"random search, seed {int(seed)}, {used} rollouts"
    return {
        "policy": best, "rollouts": used, "candidates": tried, "kept": kept,
        "fitness": {"start": round(first_fit, 3), "best": round(best_fit, 3)}, "history": history[-12:],
        "seconds": round(time.time() - clock, 1),
        "what": "Random search over one offset held from the first touch to the release. A starting point: it tunes to the public starts.",
    }
