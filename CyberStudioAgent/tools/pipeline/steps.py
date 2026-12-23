"""
The 22 steps of recording F501, each with the policy that was trained for it, turned into what the screens read.

  python steps.py --package <F501_22> --ego <ego_full.mp4> --moved <comparison.csv>

  <package>    the delivered training package: 02_summary, 03_training, 05_motion, 06_render/clean/refs, 07_continuity/eval
  <moved>      evidence/comparison.csv of the whole-body package: the runs with the chair or the glasses somewhere else. Left out, what is there is kept

Writes the chain of the run for CyberMemory, and cyberstudio/web/assets/f501/: steps.json, and for each step the person's clip with as many frames as
the motion that hands.py writes, so that one clock drives both. Every number is read from the package; the wording is here.
Needs numpy, scipy and ffmpeg.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

OUT = Path(__file__).resolve().parents[2] / "cyberstudio" / "web" / "assets" / "f501"
MEMORY = Path(__file__).resolve().parents[2] / "cyberstudio" / "memory" / "chains"
STEP_S = 0.033216      # one frame of the recording, in seconds
LEAD = 129             # the recording shown in the Studio starts this many frames into the camera file
LIMIT_MM = 10.0        # what the automatic check allows

# key in the package: name, what is moved, what differs from the recording or is taken for granted
STEPS = {
    "receiver": ("Pick up the phone", "receiver", ""),
    "igniter": ("Light the candles", "lighter", "Ten training runs, about 13 hours in all, never got through this step. What plays is the planned motion."),
    "chair": ("Move the chair", "chair", "The chair starts 6 cm from where it stood in the recording. Its mass, 5 kg, is assumed."),
    "box": ("Carry the box", "gift box", "The policy carries one box with its lid. The person carried a stack of three."),
    "gunon": ("Glue gun on", "glue gun", ""),
    "boxpull": ("Pull the box closer", "gift box", ""),
    "lidlift": ("Open the lid", "lid", "The box is fixed in place; only the lid moves."),
    "tbase": ("Take out the base", "base", "Starts and ends with the piece in the hand, so reaching for it and setting it down are not tested."),
    "tgreen": ("Take out the tree", "tree", "Starts with the piece already in the hand."),
    "tsmall": ("Take out the topper", "topper", "Starts with the piece already in the hand."),
    "tboxaside": ("Set the box aside", "empty box", ""),
    "tglue1": ("Glue the tree", "tree", ""),
    "tfit": ("Fit the topper", "tree", ""),
    "tglue2": ("Aim at the base", "base", "Three training runs, about 6.5 hours in all, stayed over the limit. What plays is the planned motion."),
    "s0016": ("Join tree and base", "tree", "The tree starts 10 cm higher than in the recording."),
    "tboxmove": ("Bring the box back", "empty box", ""),
    "s0018": ("Put the tree in", "tree", ""),
    "lid": ("Close the lid", "lid", "The box is fixed in place; only the lid moves."),
    "boxall": ("Move the full box", "gift box", "The box is empty in this run and ends on a support block."),
    "bottle": ("Pass the wine bottle", "bottle", "The largest error, 23.2 mm, is the bounce when the bottle lands. The bottle is passed from hand to hand."),
    "igniter2": ("Put the lighter back", "lighter", ""),
    "gunoff": ("Glue gun off", "glue gun", ""),
}
# The second object of a step, which has a path to follow too. The error and the limit on the screens are about the first one.
SECOND = {"tglue1": "glue gun", "tfit": "topper", "s0016": "base"}
# Why a step does not run on into the next one without a reset.
BREAKS = {
    1: "the receiver drifts before the step ends", 2: "the lighter drifts before the chair is reached", 7: "the base and the lid overlap by about 20 mm where the next step starts",
    8: "the base is never set down, and the tree is not reached for", 9: "the topper starts off its support", 10: "the empty box starts in the air",
    11: "nothing holds the box while the hands regrasp", 12: "the glue gun drifts first", 13: "the glue gun has no support", 14: "the tree drifts before the next step starts",
    15: "the empty box drifts before the next step starts", 16: "the tree has no support, and the box ends 102 mm from where step 17 has it",
    19: "in a run over both steps the bottle is lost when it changes hands",
    20: "in a run over both steps the bottle is lost when it changes hands",
}
# Success share from the start of the path and from starts along the reference, at the round that was kept. From the evaluation logs.
# Steps over the limit, looked at again by an agent: recording and replay side by side at eight moments, and the error of every frame.
REVIEW = {
    "tgreen": "Over the limit in the first frames only. The tree stays in the hand to the end.",
    "tfit": "Over the limit in the first two frames only. The topper sits on the tree at the end.",
    "s0016": "Over the limit for 20 of 361 frames, around the moment the upper hand lets go. Tree and base end together.",
    "bottle": "Over the limit for 56 of 659 frames, mostly when the bottle lands. It changes hands without falling and ends upright.",
    "igniter2": "Over the limit for 100 of 386 frames, while the lighter is held at the cake. It is never dropped and is put back on the table.",
}

SUCCESS = {"chair": (1, 1), "box": (1, 1), "lidlift": (1, 1), "tbase": (1, 1), "tgreen": (1, 1), "tsmall": (1, .998), "tboxaside": (1, .996), "tglue1": (1, .998), "tfit": (1, .959),
           "s0016": (1, .975), "tboxmove": (1, 1), "s0018": (1, 1), "lid": (1, 1), "boxall": (1, 1), "igniter2": (1, .957), "receiver": (1, 1), "gunon": (1, 1), "boxpull": (1, 1), "gunoff": (1, 1),
           "igniter": (0, .012), "tglue2": (.871, 1)}

# Two policies were taken up again from earlier runs. The minutes of those runs up to that point, from the event files in 03_training/other_runs:
# one run of 1,000 rounds for the box, three runs of 5,999, 9,800 and 12,400 rounds for the bottle.
BEFORE = {"tboxaside": 16.1, "bottle": 343.0}
# The runs over several steps, from 02_summary/replay.csv and the README of the package (21 to 22): the largest error from the start of the path,
# the largest over all starts that ran through, and how many of them did.
JOINED = [{"steps": [3, 7], "peak_mm": 17.9, "worst_mm": 17.9, "starts": [9, 9]}, {"steps": [17, 19], "peak_mm": 38.5, "worst_mm": 49.1, "starts": [8, 9]},
          {"steps": [21, 22], "peak_mm": 14.0, "worst_mm": 37.6, "starts": [9, 9]}]
JOIN_LIMIT_MM = 50     # a joined run was stopped only when something was this far off

# The whole-body runs: the person's window in frames of the camera file, and what each pair of hands did.
BODY = [
    {"id": "ignite", "name": "Light three candles", "frames": [343, 1222], "steps": "Pick up the lighter, light three candles, walk to the table, put it down",
     "hands": {"cyberdex": {"figure": "3 / 3", "what": "candles lit, 15.8, 17.4 and 20.2 s into the run", "note": "The hand touches the table briefly when it lets go of the lighter.",
                           "moved": ["warn", "lighter 5 mm to one side works, 10 mm does not"], "policy": ["warn", "one candle only, in another run"]},
               "wuji2": {"figure": "3 / 3", "what": "candles lit, 18.6, 21.2 and 23.7 s into the run", "note": "The lighter ends on the round table."}}},
    {"id": "chair", "name": "Pull out the chair", "frames": [1222, 1515], "steps": "Take both armrests, pull the chair back, let go",
     "hands": {"cyberdex": {"figure": "35.9 cm", "what": "the chair is pulled back, held by both hands", "note": "The chair, its mass and its friction are assumed."},
               "wuji2": {"figure": "35.2 cm", "what": "the chair is pulled back", "note": "Joint limits and self-contact are still open in this run."}},
     "moved": "chair", "recipe": {"place_mm": 10, "mass_friction_pct": 15, "runs_needed": 3, "unseen": 3}},
    {"id": "boxes", "name": "Carry boxes, open one", "frames": [1515, 2850], "steps": "Carry the stack to the table, sit down, open the top box",
     "hands": {"cyberdex": {"figure": "3 boxes", "what": "carried about 1.03 m, then the lid comes off", "note": "It ends holding the lid. The first box bounces briefly when it lands.",
                           "moved": ["bad", "tried, no moved start works yet"]},
               "wuji2": {"figure": "3 boxes", "what": "carried about 1.05 m, then the lid comes off", "note": "It ends holding the lid. The first box bounces briefly when it lands."}}},
    {"id": "wine", "name": "Pour two glasses", "frames": [5910, 6585], "steps": "Pass the bottle to the other hand and pour twice",
     "hands": {"cyberdex": {"figure": "40 + 24 mL", "what": "poured into two glasses", "note": "The drops are estimated as they fall. Liquid in the bottle is not simulated."},
               "wuji2": {"figure": "45 + 18 mL", "what": "poured into two glasses", "note": "The drops are estimated as they fall. Liquid in the bottle is not simulated."}},
     "moved": "wine"},
]


def moved_of(path: Path, key: str) -> dict:
    """The runs with a thing moved, played back from the start. Some places were turned as well, and are only counted.
    `how` says what made a place work: the control as it was or with feedback, planning again, or moving the robot's own start along with the chair."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in list(csv.reader(f))[1:] if r[0].startswith(key)]
    # Columns: 0 number, 1 result of the first planning, 2 result now, 3-5 x, y and turn of the chair or glass A, 6-8 the same of glass B, 12 method.
    # Column 1 reads "passed" or "not passed" in Chinese, two or three characters; runs numbered 40 and up were added later and have no first result.
    def value(r, column):
        return float(r[column] or 0)

    def works(r):
        return r[12] not in ("rejected", "preflight")   # failed while it ran, or refused before it started

    how = {"kept": ("reuse", "feedback"), "planned": ("pour_ik",), "start_moved": ("chair_frame",)}
    assert all(r[12] in sum(how.values(), ()) for r in rows if works(r))
    again = [r for r in rows if int(r[0][len(key):]) < 40]
    turned = [r for r in rows if value(r, 5) or value(r, 8)]
    straight = [r for r in rows if r not in turned]
    things = {"chair": {"Chair": 3}, "wine": {"Glass A": 3, "Glass B": 6}}[key]
    return {"range_mm": 30, "things": list(things), "places": [[*(value(r, c + axis) for c in things.values() for axis in (0, 1)), int(works(r))] for r in straight],
            "turned": {"of": len(turned), "work": sum(map(works, turned))}, "all": {"of": len(rows), "work": sum(map(works, rows))},
            "how": {k: sum(r[12] in names for r in rows) for k, names in how.items()},
            "again": {"of": len(again), "before": sum(len(r[1]) == 2 for r in again), "after": sum(map(works, again))}}


def rows_of(path: Path) -> list:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))[1:]


def object_error(package: Path, n: int, key: str):
    """Distance between the moved object and its reference, averaged over its key points, at each step of the record.
    Four steps have a second object; the largest error of that one comes back as well."""
    run = np.load(package / "05_motion" / f"{n:02d}_{key}.npz")
    ref = np.load(next((package / "06_render" / "clean" / "refs").glob(f"ref_*_{key}.npz")))
    meta = json.loads(str(run["meta"]))

    def points(pose, kp):
        return pose[:, None, :3] + np.einsum("nij,kj->nki", Rotation.from_quat(pose[:, [4, 5, 6, 3]]).as_matrix(), np.array(kp))

    def off(first, path, kp):
        x = run["q"][:, first:first + 7].astype(float)
        size = min(len(x), len(path))
        return np.linalg.norm(points(x[:size], kp) - points(path[:size], kp), axis=-1).mean(1) * 1000

    error, extras = off(54, ref["obj_pose"], meta["kp"]), meta.get("extras") or []
    assert len(extras) < 2
    return error, run["t_record"][:len(error)], meta, round(float(off(61, ref["obj1_pose"], extras[0]["kp"]).max()), 1) if extras else None


def per_frame(when, t, error) -> list:
    """The largest error while each frame is on show. The runs are recorded more often than the video, so a sample per frame would miss the peaks."""
    out = np.interp(when, t, error)
    np.maximum.at(out, np.abs(when[:, None] - t[None]).argmin(0), np.where((t > when[0] - STEP_S) & (t < when[-1] + STEP_S), error, 0))
    return [round(float(v), 2) for v in out]


def curve_of(path: Path, minutes, count: int = 72) -> list:
    """The training curve, thinned: minutes against the smoothed share of episodes that reach the end."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        log = [(float(r["elapsed_s"]) / 60, float(r["success_share"] or 0)) for r in csv.DictReader(f)]
    t, v = np.array(log).T
    width = max(1, len(v) // 60)
    smooth = np.convolve(np.pad(v, (width - 1, 0), "edge"), np.ones(width) / width, "valid")
    grid = np.linspace(0, t[-1], count)
    return [[round(float(a), 2), round(float(b), 3)] for a, b in zip(grid, np.interp(grid, t, smooth))]


def encode(source: Path, out: Path, graph: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source), "-vf", graph, "-r", "30", "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "27",
                    "-pix_fmt", "yuv420p", "-g", "15", "-movflags", "+faststart", str(out)], check=True)


def chain_of(doc: dict) -> dict:
    """The run as CyberMemory keeps it: what was decided at each stage, the numbers behind it, and the rules that came out."""
    t, by = doc["totals"], {s["n"]: s for s in doc["steps"]}
    over = [s for s in doc["steps"] if s["policy"] and s["error_peak_mm"] >= doc["limit_mm"]]
    open_steps = [s for s in doc["steps"] if not s["policy"]]
    lifted = [n for n, why in BREAKS.items() if any(w in why for w in ("support", "in the air", "nothing holds", "never set down"))]
    steps = [
        ("data", "ok", "Take one recording from CyberData", "The same recording as the pinch, F501: a person lights candles, moves a chair, opens a gift box, glues a decoration and puts everything back.",
         {"recording": doc["recording"], "duration_s": 244.37}, "/data"),
        ("scribe", "ok", "Cut the recording into steps, one action each", "A step is one thing done. In steps 12, 13 and 15 a second object moves with the first. What lies between two steps is walking and reaching, and it is not part of any step. The steps are listed in CyberMimic; CyberScribe shows the same recording by subtask and by touch.",
         {"steps": t["steps"], "joins_between_steps": t["joins"]}, "/scribe"),
        ("scribe", "warn", "Move both hands onto CyberDex", "Every step gets a reference: the path of the object and of two CyberDex hands. Some differ from the recording: the chair starts 6 cm away, the tree in step 15 starts 10 cm higher, one box is carried where the person carried three, and the full box of step 19 is empty and ends on a support block.",
         {"hands": 2, "arms": "none", "differ_from_the_recording": "steps 3, 4, 15 and 19"}, "/mimic#step-4"),
        ("mimic", "warn", "Train one policy for each step", f"One policy per step, each on one GPU, checked every 200 rounds. {t['trained']} are kept: {t['automatic']} passed the project's automatic check, {t['by_person']} stayed over its {doc['limit_mm']:g} mm limit, by {min(s['error_peak_mm'] for s in over) - doc['limit_mm']:.1f} to {max(s['error_peak_mm'] for s in over) - doc['limit_mm']:.0f} mm. A person passed them while the project ran, and an agent reviewed each one again from recording and replay.",
         {"policies": t["trained"], "minutes_fastest": t["minutes_fastest"], "minutes_median": t["minutes_median"], "minutes_longest": t["minutes_longest"]}, "/mimic#hand"),
        ("mimic", "fail", "Light the candles", "Ten runs never got through this step. In the last one no episode reaches the end from the start of its path: the lighter's centre is 24 mm off and the points on it 58 mm.",
         {"runs": 10, "rounds_of_the_last_run": by[2]["rounds"], "reach_the_end": f"{SUCCESS['igniter'][0]:.0%}", "center_error_mm": 24.3, "error_mm": 57.7}, "/mimic#step-2"),
        ("mimic", "fail", "Aim the glue gun at the base", f"Three runs, the last of 6,000 rounds. From the start of its path {1 - SUCCESS['tglue2'][0]:.0%} of the episodes do not reach the end, and the base is 11.6 mm off with a limit of 10 mm, so no policy is kept.",
         {"runs": 3, "rounds_of_the_last_run": by[14]["rounds"], "hours_of_all_runs": 6.5, "reach_the_end": f"{SUCCESS['tglue2'][0]:.0%}", "error_mm": 11.6}, "/mimic#step-14"),
        ("physics", "warn", "Replay every policy against the person", f"Each policy runs once from the start of its path, on the clock of the recording. The error is the distance between the main object of the step and its path. {t['trained'] - len(over)} stay under {doc['limit_mm']} mm all the way. The second object of a step is not counted: the glue gun in step 12 is up to {by[12]['second']['error_peak_mm']} mm off.",
         {"followed_to_the_end": t["trained"], "under_10_mm": t["trained"] - len(over), "largest_error_of_the_main_object_mm": max(s["error_peak_mm"] for s in over), "in": "step 20, when the bottle lands"}, "/measure"),
        ("physics", "warn", "Run neighbouring steps without a reset", f"{t['joins_ok']} of {t['joins']} joins hold: steps 3 to 7 (after the change in decision 9), 17 to 19, and 21 to 22. The others stop because something drifts, or because the next step starts with an object that nothing holds. " +
         f"A joined run was stopped only above {JOIN_LIMIT_MM} mm: the object was up to {JOINED[0]['peak_mm']} mm off in steps 3 to 7, {JOINED[1]['worst_mm']} mm in steps 17 to 19 and {JOINED[2]['worst_mm']} mm in steps 21 to 22, more than when each step runs alone.",
         {"joins_that_hold": t["joins_ok"], "joins": t["joins"], "steps_in_the_three_runs": "{}, {} and {}".format(*(b - a + 1 for a, b in (j["steps"] for j in JOINED)))}, "/measure?step=3"),
        ("physics", "ok", "Move what is in the way", "In steps 3 to 7 the fingers hit the glue gun while they pulled the box closer. With the gun moved before the start, and the targets of its own step moved with it, the five steps run through, also from 8 starts shifted by up to 1 mm. No policy was trained again.",
         {"glue_gun_moved_mm": [40, 50], "starts_that_run_through": "9 of 9"}, "/measure?step=6"),
        ("memory", "ok", "Keep the policies and this chain", "The chain is kept as partly done: two steps have no policy, and the recording does not run through in one go. The weights stay with the training project and are not in this package.",
         {"policies": t["trained"], "outcome": "partial"}, "/memory#chains"),
    ]
    rules = [
        (4, "Every episode reaches the end", "Look at the error before stopping. Reaching the end only says that the object was never 50 mm off. Step 15 did so in every episode after 200 rounds, with the tree still 21.6 mm off."),
        (4, "A policy holds from the start of its path", "Test it from starts along the reference as well, and require both. Then require the same result twice in a row, 200 rounds apart."),
        (5, "An object turns while it is held", "Measure its error on points spread over it, not at its centre. The lighter was 24 mm off at the centre and 58 mm at its points."),
        (8, "The next step starts with an object in the air or in the hand", "Give it a support, or add the reach and the grasp, before joining the two steps. " + f"{len(lifted)} of the {t['joins'] - t['joins_ok']} joins that fail do so here."),
        (9, "Fingers hit something the step does not use", "Move it for the whole run before the start, and move the targets of its own step with it. The policies kept working without new training."),
    ]
    return {
        "schema": "cyberstudio.memory.chain/v1", "id": "f501-steps", "title": "22 steps from the recording to trained policies", "episode": f"{t['steps']} steps", "recording": doc["recording"],
        "hand": "both", "outcome": "partial", "skills": [],
        "steps": [{"n": i, "stage": a, "status": b, "what": c, "decision": d, "numbers": e, "link": f} for i, (a, b, c, d, e, f) in enumerate(steps, 1)],
        "rules": [{"id": f"R{i}", "from_step": n, "when": when, "then": then, "support": {"episodes": 1}} for i, (n, when, then) in enumerate(rules, 1)],
        "open": [f"Train the two steps that have no policy: {' and '.join(s['name'].lower() for s in open_steps)}.",
                 "Give the parts a support, or train reaching and grasping, so that more steps run on without a reset.",
                 "Land the wine bottle without the bounce, and keep hold of it when it changes hands.",
                 "Weigh the objects and measure the friction of the pads. Both are assumed in every step.",
                 "Run one step on a real CyberDex hand."],
        "written_by": "tools/pipeline/steps.py",
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--package", type=Path, required=True)
    p.add_argument("--ego", type=Path)
    p.add_argument("--moved", type=Path)
    a = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    table = rows_of(next((a.package / "02_summary").glob("22*.csv")))
    marks = np.load(a.package / "05_motion" / "full22_raw.npz")["segment"]
    log = (a.package / "07_continuity" / "eval" / "acceptance.log").read_text(encoding="utf-8")
    doc = []
    for row in table:
        n, key = int(row[0]), row[2]
        name, thing, note = STEPS[key]
        frames = np.where(marks == n)[0]
        error, t, meta, second = object_error(a.package, n, key)
        kept = [line for line in log.splitlines() if f"-{key}-" in line and "ACCEPTED" in line]
        rounds, seconds = row[14], row[19]
        trained = bool(rounds)
        curve = curve_of(a.package / "03_training" / f"{key}.csv", seconds)
        doc.append({
            "n": n, "id": key, "name": name, "object": thing, "note": note,
            "window_s": [round(float((frames[0] - LEAD) * STEP_S), 2), round(float((frames[-1] + 1 - LEAD) * STEP_S), 2)], "frames": len(frames),
            "policy": trained, "passed": None if not trained else "by a person" if any("by user" in line for line in kept) else "automatic",
            "review": REVIEW.get(key),
            "rounds": int(rounds) if trained else int(row[16]) + 1, "minutes": round(float(seconds if trained else row[18]) / 60, 1),
            "minutes_total": round(float(seconds if trained else row[18]) / 60 + BEFORE.get(key, 0), 1), "resumed_at": int(row[15]) or None, "curve": curve,
            "success": SUCCESS.get(key), "error_peak_mm": round(float(error.max()), 2) if trained else None,
            "error_mm": per_frame(frames * STEP_S, t, error) if trained else None,
            "second": {"object": SECOND[key], "error_peak_mm": second} if trained and second is not None else None,
            "mass_kg": round(float(meta["mass_total"]), 3), "friction": meta["mu"], "slow": meta["slow"],
        })
    for s in doc:   # whether the next step was started from where this one ended, without a reset
        s["runs_on"] = None if s is doc[-1] else s["n"] not in BREAKS
        s["break"] = BREAKS.get(s["n"])
    done = [s for s in doc if s["policy"]]
    linked = {n for s in doc if s["runs_on"] for n in (s["n"], s["n"] + 1)}
    minutes = sorted(s["minutes_total"] for s in done)
    assert {s["id"] for s in done if s["resumed_at"]} == set(BEFORE)
    body = [dict({k: v for k, v in b.items() if k != "frames"}, window_s=[round((f - LEAD) * STEP_S, 2) for f in b["frames"]]) for b in BODY]
    known = {b["id"]: b.get("moved") for b in json.loads((OUT / "steps.json").read_text(encoding="utf-8"))["body"]} if (OUT / "steps.json").is_file() else {}
    for b in body:
        if "moved" in b:
            b["moved"] = moved_of(a.moved, b["moved"]) if a.moved else known.get(b["id"])
    out = {"schema": "cyberstudio.f501.steps/v1", "recording": "F501", "step_s": STEP_S, "fps": 30, "limit_mm": LIMIT_MM, "steps": doc, "joined": {"limit_mm": JOIN_LIMIT_MM, "runs": JOINED}, "body": body,
           "totals": {"steps": len(doc), "trained": len(done), "automatic": sum(s["passed"] == "automatic" for s in done), "by_person": sum(s["passed"] == "by a person" for s in done),
                      "joins": len(doc) - 1, "joins_ok": sum(bool(s["runs_on"]) for s in doc), "linked": len(linked),
                      "minutes_fastest": minutes[0], "minutes_median": round(float(np.median(minutes)), 1), "minutes_longest": minutes[-1]}}
    (OUT / "steps.json").write_text(json.dumps(out, separators=(",", ":")) + "\n", encoding="utf-8")
    (MEMORY / "f501-steps.json").write_text(json.dumps(chain_of(out), indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out["totals"]), f"{(OUT / 'steps.json').stat().st_size / 1e3:.0f} kB")

    jobs = []
    for s in doc:
        frames = np.where(marks == s["n"])[0]
        if a.ego:
            jobs.append((a.ego, OUT / f"person-{s['n']:02d}.mp4", f"select='between(n,{frames[0] - LEAD},{frames[-1] - LEAD})',setpts=N/30/TB,scale=720:450"))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda j: encode(*j), jobs))
    for s in doc:
        clip = OUT / f"person-{s['n']:02d}.mp4"
        if clip.is_file():   # the stills of the robot, robot-NN.jpg, are pictures of the 3D view at 45% of the step
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(clip), "-frames:v", "1", "-vf", "scale=240:150", "-q:v", "5", str(clip.with_suffix(".jpg"))], check=True)


if __name__ == "__main__":
    main()
