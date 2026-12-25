"""
One explanation of one rollout, for every place that shows a result: the first screen, the chat, an agent over MCP,
the command line and a challenge package.

An explanation keeps three kinds of statement apart:

  measured   a number a rollout produced, next to the limit it is held against, and the step it was read at
  a guess    a possible cause. Nothing in a rollout measures why a check fails, so every cause is written as a guess
             and names the measurements it rests on
  not here   something a reader may look for that a rollout does not sample. It is listed as unavailable and
             never filled in

The first check that fails is located: the step of the rollout, the time on its clock, and a link that opens the
first screen on that step. A check that keeps one largest value has no step, and says so.

Standard library only. The step is read from a rollout that was recorded step by step: one that ships with the
screens, or one played now (one simulation, and the explanation says that it was run).
"""

import json
from typing import Any, Dict, List, Optional, Tuple

from ..paths import WEB_ROOT
from . import challenge as challenges
from .level import EVIDENCE, Level, PlayError, physics_ready

SCHEMA = "cyberstudio.explain/v1"
ORDER = ("lifted", "carried", "placed")
NAMES = {"lifted": "Lifted", "carried": "Carried", "placed": "In the circle"}
# What a reader may look for and a rollout does not hold.
NOT_SAMPLED = (
    {"field": "pad_slip", "what": "how fast the piece slides on the pads", "why": "not sampled in a rollout"},
    {"field": "friction_margin", "what": "how close each contact is to sliding", "why": "not sampled in a rollout"},
    {"field": "turn_by_step", "what": "the turn of the piece step by step", "why": "kept as one largest value"},
    {"field": "joint_torque", "what": "the torque at the joints", "why": "not sampled in a rollout"},
)
NO_ROLLOUT = "no rollout of this version is recorded step by step here"
FINGERS = ("thumb", "index", "middle", "ring", "little")


def far(mm: float) -> str:
    """A distance as it is said: past a metre in metres, because a piece that rolls off the table keeps falling."""
    return f"{mm / 1000.0:.1f} m" if mm >= 1000 else f"{mm:g} mm"


def limits(level: Level, circle_mm: Optional[float] = None) -> Dict[str, float]:
    """What a rollout of this level is held against, in the units a cell is measured in."""
    checks, ref = level.doc["score"]["checks"], level.reference()["object"]
    z0 = float(ref[0][2])
    official = checks["placed"]["final_xy_max_m"] * 1000.0
    return {
        "lift_need_mm": round((max(float(row[2]) for row in ref) - z0) * 1000.0 * checks["lifted"]["lift_min_fraction"], 1),
        "error_max_mm": checks["carried"]["error_max_m"] * 1000.0, "turn_max_deg": float(checks["carried"]["turn_max_deg"]),
        "circle_mm": official if circle_mm is None else float(circle_mm), "official_mm": official,
        "rest_mm_s": checks["placed"]["final_speed_max_m_s"] * 1000.0,
    }


def circle_of(level: Level, circle_mm: Any) -> Optional[float]:
    """The circle a request names, or None for the one of the level."""
    if circle_mm is None or circle_mm == "":
        return None
    official = level.doc["score"]["checks"]["placed"]["final_xy_max_m"] * 1000.0
    try:
        circle = float(circle_mm)
    except (TypeError, ValueError):
        raise PlayError("circle_mm must be a number.") from None
    if not challenges.CIRCLE_MM["min"] <= circle <= official:
        raise PlayError(f"The circle is between {challenges.CIRCLE_MM['min']:g} and {official:g} mm.")
    return circle


def rows(level: Level, cell: Dict[str, Any], circle_mm: Optional[float] = None) -> List[Dict[str, Any]]:
    """The three checks of the level on one rollout: what was measured, and what it is held against."""
    lim = limits(level, circle_mm)
    verdict = challenges.judge(cell, level.doc["score"]["checks"], lim["circle_mm"])
    turned = cell["error_max_mm"] <= lim["error_max_mm"] and cell["turn_max_deg"] > lim["turn_max_deg"]
    moving = cell["final_speed_mm_s"] > lim["rest_mm_s"] and cell["final_xy_mm"] <= lim["circle_mm"]
    what = level.doc["score"]["checks"]
    return [
        {"check": "lifted", "name": NAMES["lifted"], "ok": verdict["lifted"], "field": "lift_mm", "value": cell["lift_mm"], "unit": "mm",
         "limit": lim["lift_need_mm"], "got": f"rose {cell['lift_mm']:g} mm", "held": f"needs {lim['lift_need_mm']:.0f} mm", "what": what["lifted"]["what"]},
        {"check": "carried", "name": NAMES["carried"], "ok": verdict["carried"], "what": what["carried"]["what"],
         **({"field": "turn_max_deg", "value": cell["turn_max_deg"], "unit": "deg", "limit": lim["turn_max_deg"],
             "got": f"turned {cell['turn_max_deg']:.0f} degrees", "held": f"limit {lim['turn_max_deg']:g} degrees"} if turned else
            {"field": "error_max_mm", "value": cell["error_max_mm"], "unit": "mm", "limit": lim["error_max_mm"],
             "got": f"{far(cell['error_max_mm'])} off the recorded path", "held": f"limit {lim['error_max_mm']:g} mm"})},
        {"check": "placed", "name": NAMES["placed"], "ok": verdict["placed"], "what": what["placed"]["what"],
         **({"field": "final_speed_mm_s", "value": cell["final_speed_mm_s"], "unit": "mm/s", "limit": lim["rest_mm_s"],
             "got": f"still moving at {cell['final_speed_mm_s']:.0f} mm/s", "held": f"limit {lim['rest_mm_s']:g} mm/s"} if moving else
            {"field": "final_xy_mm", "value": cell["final_xy_mm"], "unit": "mm", "limit": lim["circle_mm"],
             "got": f"ends {far(cell['final_xy_mm'])} from the centre", "held": f"circle {lim['circle_mm']:g} mm"})},
    ]


# -- a rollout step by step ------------------------------------------------------------------------------------------
def series_of(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The part of a recorded rollout an explanation reads. `doc` is what `run.replay` returns."""
    return {"steps": int(doc["steps"]), "step_s": float(doc["step_s"]), "object_z_mm": doc["object_z_mm"], "object_error_mm": doc["object_error_mm"],
            "force_n": doc["force_n"], "cell": doc["cell"]}


def shipped(level: Level, at: Dict[str, Any], run: str) -> Optional[Dict[str, Any]]:
    """The rollout of a version in a cell that ships with the screens, when there is one made under these conditions."""
    for item in challenges.kept(level):
        if (item["rung"], item["start"], item["run"]) != (at["rung"], at["start"], run):
            continue
        try:
            doc = json.loads((WEB_ROOT / "assets" / "play" / item["file"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("pad_friction") == at["pad_friction"] and doc.get("start") == at["start"]:
            return doc
    return None


def _touch(level: Level, series: Dict[str, Any]) -> Tuple[Optional[int], Optional[int]]:
    """The first and the last step at which a finger presses on the piece."""
    floor = float(level.doc["control"]["contact_min_n"])
    on = [k for k in range(series["steps"]) if any(series["force_n"][s][k] > floor for s in range(5))]
    return (on[0], on[-1]) if on else (None, None)


def facts(level: Level, cell: Dict[str, Any], series: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """What was measured, as sentences that each name their field. With a rollout recorded step by step there are
    more of them, and they carry the step they were read at."""
    out = [
        {"id": "lift", "about": "how far the piece rose", "field": "lift_mm", "value": cell["lift_mm"], "unit": "mm", "say": f"The piece rose {cell['lift_mm']:g} mm at most."},
        {"id": "path", "about": "how far it left the recorded path", "field": "error_max_mm", "value": cell["error_max_mm"], "unit": "mm", "say": f"While held it was up to {far(cell['error_max_mm'])} from where the recording has it."},
        {"id": "turn", "about": "how far it turned", "field": "turn_max_deg", "value": cell["turn_max_deg"], "unit": "deg", "say": f"While held it turned up to {cell['turn_max_deg']:g} degrees from how the recording holds it."},
        {"id": "end", "about": "where it ended", "field": "final_xy_mm", "value": cell["final_xy_mm"], "unit": "mm", "say": f"It ends {far(cell['final_xy_mm'])} from the centre of the circle, moving at {cell['final_speed_mm_s']:g} mm/s."},
        {"id": "force", "about": "the hardest press", "field": "peak_force_n", "value": cell["peak_force_n"], "unit": "N", "say": f"The hardest any part of the hand pressed on it was {cell['peak_force_n']:g} N."},
        {"id": "contacts", "about": "when the pads touch", "field": "contact_agreement", "value": cell["contact_agreement"], "unit": "share",
         "say": f"The pads touch and let go when the recording does in {cell['contact_agreement'] * 100:.0f}% of the pad readings."},
    ]
    if series:
        t, dt = level.doc["timeline"], series["step_s"]
        first, last = _touch(level, series)
        if last is None:
            out.append({"id": "touch", "about": "when the fingers press", "field": "force_n", "value": None, "unit": "step", "step": None, "say": "No finger presses on the piece at any step."})
        else:
            out.append({"id": "touch", "about": "when the fingers press", "field": "force_n", "value": last, "unit": "step", "step": last, "first_step": first,
                        "say": f"The fingers first press on the piece at {first * dt:.1f} s and last at {last * dt:.1f} s. The recording lets go at {t['release_step'] * dt:.1f} s."})
        peaks = [(name, max(series["force_n"][s])) for s, name in enumerate(FINGERS)]
        pressed = [f"{name} {peak:g} N" for name, peak in peaks if peak > float(level.doc["control"]["contact_min_n"])]
        out.append({"id": "fingers", "about": "the press of each finger", "field": "force_n", "value": {name: peak for name, peak in peaks}, "unit": "N",
                    "say": ("Hardest press by finger: " + ", ".join(pressed) + ".") if pressed else "No finger presses on the piece."})
    return out


def moments(level: Level, cell: Dict[str, Any], series: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """For each check, the step at which a rollout that fails it first breaks it. `located` is `step` when the step
    was read from the rollout, `end` for a check that is read at the end, and `unavailable` with the reason."""
    lim, t = limits(level), level.doc["timeline"]
    none = lambda why: {"step": None, "t_s": None, "located": "unavailable", "say": why}
    out: Dict[str, Dict[str, Any]] = {}
    if series:
        dt, zr, zs = series["step_s"], series["object_z_mm"]["reference"], series["object_z_mm"]["simulation"]
        k = next((i for i, z in enumerate(zr) if z >= lim["lift_need_mm"]), None)
        out["lifted"] = none("The recording never has the piece that high, so there is no moment to mark.") if k is None else {
            "step": k, "t_s": round(k * dt, 2), "located": "step",
            "say": f"At {k * dt:.1f} s the recording has the piece {lim['lift_need_mm']:.0f} mm up. In this run it is "
                   + ("below where it started." if zs[k] < 0 else f"{zs[k]:.0f} mm up.")}
        k = next((i for i in range(t["first_touch_step"], min(t["release_step"], series["steps"])) if series["object_error_mm"][i] > lim["error_max_mm"]), None)
        out["carried"] = none("The turn of the piece is kept as one largest value and not step by step, so there is no moment to mark.") if k is None else {
            "step": k, "t_s": round(k * dt, 2), "located": "step", "say": f"From {k * dt:.1f} s on the piece is more than {lim['error_max_mm']:g} mm off the recorded path."}
    else:
        why = f"The moment is read from a rollout step by step, and {NO_ROLLOUT}."
        out["lifted"], out["carried"] = none(why), none(why)
    last, dt = int(t["steps"]) - 1, float(level.doc["control"]["step_s"])
    out["placed"] = {"step": last, "t_s": round(last * dt, 2), "located": "end",
                     "say": f"At the end of the run the piece lies {far(cell['final_xy_mm'])} from the centre of the circle"
                            + (f", still moving at {cell['final_speed_mm_s']:.0f} mm/s." if cell["final_speed_mm_s"] > lim["rest_mm_s"] else ".")}
    return out


def causes(level: Level, check: str, cell: Dict[str, Any], series: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Possible causes of one failed check. Each is a guess: it says so, names the measurements it rests on, and
    names what would have to be measured to settle it."""
    lim, t = limits(level), level.doc["timeline"]
    guess = lambda say, rests_on, settle: {"status": "guess", "check": check, "say": say, "rests_on": rests_on, "would_settle": settle}
    early = None
    if series:
        _, last = _touch(level, series)
        if last is not None and last < t["release_step"] - 5:
            early = (t["release_step"] - last) * series["step_s"]
    out = []
    if check == "lifted":
        if cell["lift_mm"] <= 2.0:
            out.append(guess("The fingers may close beside the piece, or too lightly to take it: it hardly leaves its support.", ["lift", "force"], "pad_slip"))
        elif early is not None:
            out.append(guess(f"The grip may let go on the way up: the fingers lose the piece {early:.1f} s before the recording lets go. "
                             "At this fingertip friction the pads may not hold it once the hand moves.", ["touch", "lift"], "pad_slip"))
        else:
            out.append(guess("The piece may slide in the pads while it rises, so it stays below the height asked for.", ["lift", "path"], "pad_slip"))
    elif check == "carried":
        if cell["error_max_mm"] <= lim["error_max_mm"]:
            out.append(guess("The piece may turn about the line between the pads that hold it: two pads alone do not stop that turn.", ["turn", "fingers" if series else "force"], "turn_by_step"))
        elif early is not None:
            out.append(guess(f"The grip may let go on the way: the fingers lose the piece {early:.1f} s before the recording lets go.", ["touch", "path"], "pad_slip"))
        else:
            out.append(guess("The piece may slide in the pads while it is carried, and leave the path of the recording.", ["path", "force"], "pad_slip"))
    elif check == "placed":
        if cell["final_speed_mm_s"] > lim["rest_mm_s"]:
            out.append(guess("The piece may still roll after it is let go: the run ends before it comes to rest.", ["end"], "pad_slip"))
        else:
            out.append(guess("The hand may let go a little off the spot, or the piece may roll after the release.", ["end", "path"], "pad_slip"))
    return out


def by_check(level: Level, cell: Dict[str, Any], series: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What a page needs to explain a rollout under any circle: for each check, its moment and its possible
    causes. None of it depends on the circle, so the page only picks the first check that fails under its own."""
    marks = moments(level, cell, series)
    return {"schema": SCHEMA, "limits": limits(level), "facts": facts(level, cell, series),
            "by_check": {name: {"moment": marks[name], "causes": causes(level, name, cell, series)} for name in ORDER},
            "unavailable": unavailable(series), "located_from": "a rollout recorded step by step" if series else None}


def unavailable(series: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
    """What an explanation cannot give, each with the reason. A rollout never samples some fields, and a result
    without a rollout has no moment and no force by finger either. They are listed and never filled in."""
    out = [dict(item) for item in NOT_SAMPLED]
    if not series:
        out += [{"field": "moment", "what": "the step at which the piece is lost", "why": NO_ROLLOUT},
                {"field": "force_by_finger", "what": "the force of each finger", "why": NO_ROLLOUT}]
    return out


def build(level: Level, at: Dict[str, Any], run: str, cell: Dict[str, Any], source: str, circle_mm: Optional[float] = None,
          series: Optional[Dict[str, Any]] = None, simulations: int = 0) -> Dict[str, Any]:
    """The explanation of one version in one cell, under one circle."""
    lim = limits(level, circle_mm)
    table, known = rows(level, cell, lim["circle_mm"]), facts(level, cell, series)
    verdict = challenges.judge(cell, level.doc["score"]["checks"], lim["circle_mm"])
    marks = moments(level, cell, series)
    failed = next((row for row in table if not row["ok"]), None)
    tail = f"?c={at['ref']}&run={run}" + (f"&circle={lim['circle_mm']:g}" if lim["circle_mm"] != lim["official_mm"] else "")
    first = frame = None
    if failed:
        mark = marks[failed["check"]]
        first = {"check": failed["check"], "name": failed["name"], "field": failed["field"], "value": failed["value"], "unit": failed["unit"], "limit": failed["limit"],
                 "measured": f"{failed['got']} ({failed['held']})", "step": mark["step"], "t_s": mark["t_s"], "located": mark["located"], "moment": mark["say"]}
        if mark["step"] is not None:
            frame = {"step": mark["step"], "t_s": mark["t_s"], "open": f"/try{tail}&at={mark['step']}"}
    doc = {
        "schema": SCHEMA, "challenge": at["ref"], "id": at["id"], "run": run, "circle_mm": lim["circle_mm"], "official_mm": lim["official_mm"],
        "condition": {k: at[k] for k in ("rung", "start", "pad_friction", "start_mm")}, "verdict": verdict, "cell": cell,
        "source": source, "simulations": simulations, "evidence": EVIDENCE, "limits": lim, "checks": table,
        "first_violation": first, "frame": frame, "facts": known,
        "causes": causes(level, failed["check"], cell, series) if failed else [], "unavailable": unavailable(series),
        "data": {"watch": f"/try{tail}", "replay": f"/api/play/replay?run={run}&rung={at['rung']}&start={at['start']}",
                 "fields": "lift_mm, error_max_mm, turn_max_deg, final_xy_mm, final_speed_mm_s, peak_force_n and contact_agreement are the cell of this run in its certificate."},
    }
    # A cell is kept to one decimal. A distance that reads exactly on the circle is said as that, not as settled.
    doc["on_the_line"] = bool(verdict["lifted"] and verdict["carried"] and float(cell["final_xy_mm"]) == lim["circle_mm"])
    doc["say"] = lines(doc)
    return doc


def lines(doc: Dict[str, Any]) -> List[str]:
    """An explanation as sentences, in one order everywhere: the verdict, the first check that fails, where, what
    was measured, the guesses, what is not available, the source."""
    first, cond = doc["first_violation"], doc["condition"]
    under = f"the {doc['circle_mm']:g} mm circle" + (" of the level" if doc["circle_mm"] == doc["official_mm"] else " you set")
    out = [f"`{doc['challenge']}` (fingertip friction {cond['pad_friction']:g}, start {cond['start'] + 1}), under {under}: "
           + ("every check passes." if doc["verdict"]["ok"] else "the goal is not met.")]
    for row in doc["checks"]:
        out.append(f"{row['name']}: {'yes' if row['ok'] else 'no'}, {row['got']} ({row['held']}).")
    if doc.get("on_the_line"):
        out.append(f"On the line: this number is kept to one decimal, and {doc['cell']['final_xy_mm']:g} mm reads exactly on the {doc['circle_mm']:g} mm circle. "
                   "The verdict above is of the rounded number. A task measures the end at full precision before it decides, and so does `GET /api/play/exact`.")
    if first:
        out.append(f"First check that fails: {first['name']}: {first['measured']}.")
        out.append((f"Where: step {first['step']}, {first['t_s']:g} s. " if first["step"] is not None else "Where: not available. ") + first["moment"])
        if doc["frame"]:
            out.append(f"Open that moment: {doc['frame']['open']}")
    measured = [f["say"] for f in doc["facts"] if f["id"] in ("touch", "fingers")]
    if measured:
        out.append("Measured step by step: " + " ".join(measured))
    for cause in doc["causes"]:
        rests = ", ".join(f"{f['about']} ({f['field']})" for f in doc["facts"] if f["id"] in cause["rests_on"])
        out.append(f"A guess, not a finding: {cause['say']} It rests on {rests}; nothing here measured why.")
    out.append("Not available: " + "; ".join(f"{u['what']} ({u['why']})" for u in doc["unavailable"]) + ".")
    ran = "Nothing was run for this answer." if not doc["simulations"] else f"{doc['simulations']} simulation was run on this machine to read the steps."
    out.append(f"Source of the numbers: {doc['source']}. {ran} Evidence: `{doc['evidence']}`, in simulation.")
    return out



def for_run(level: Level, challenge: Any, run: Any = None, circle_mm: Any = None, compute: bool = True) -> Dict[str, Any]:
    """Explain a version in the cell of a challenge. `run` is what `run.policy_of` takes; without it the version
    that is kept. A rollout that ships with the screens is read; any other version is played once, when physics
    is installed and `compute` allows it. Without a rollout the explanation holds the numbers and says that the
    step is not available."""
    from . import attempts
    from . import run as play_run
    at = attempts.where(level, challenge)
    name = str(run or attempts.kept(level, at["id"])["run"])
    circle = circle_of(level, circle_mm)
    kept_doc = shipped(level, at, name)
    if kept_doc:
        return build(level, at, name, kept_doc["cell"], "the rollout recorded when the level was made, replayed and not computed now", circle, series_of(kept_doc))
    policy = play_run.policy_of(level, name)   # raises when this machine holds no such run
    if compute and physics_ready()[0]:
        got = play_run.replay(level, policy, start=at["start"], pad_friction=at["pad_friction"])
        return build(level, at, name, got["cell"], "one rollout played on this machine just now", circle, series_of(got), simulations=1)
    here = level.fingerprint()
    rid = attempts.run_id(level, name)
    row = next((r for r in attempts.attempts(level, challenge=at["id"], limit=400) if r["policy"]["run"] == rid and r.get("level_sha256") == here), None)
    if not row:
        raise PlayError(f"Run {name} was not scored in cell {at['id']} on this machine yet, so there is nothing to explain. Score it first.")
    return build(level, at, name, row["report"]["cell"], f"measured on this machine (attempt {row['id']})", circle)
