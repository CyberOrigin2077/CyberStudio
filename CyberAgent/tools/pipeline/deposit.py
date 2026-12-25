"""
Step 6 of the chain: what is kept in CyberMemory after an episode has gone through.

  a skill    one hand and one object. No policy was trained here, so the skill is a mechanics module: the contact
             plan, the pinch geometry, the forces the simulation needed, and the reference. Its gates say what it
             passed, and a failed carry is recorded as a failure.
  a chain    the decisions of the whole run, each with the numbers behind it, and the rules that came out of it.

Every number is read from the run. Nothing here is typed in by hand except the wording.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from pathlib import Path

import f501

MEMORY = Path(__file__).resolve().parents[2] / "cyberstudio" / "memory"
SKILL_SCHEMA = "cyberstudio.memory.skill/v1"
CHAIN_SCHEMA = "cyberstudio.memory.chain/v1"
ONSET_TOLERANCE_S = 0.05


def deposit(rt, window: dict, scene: dict, meta: dict, compare: dict, ref_path: Path, segments: dict = None, fit: dict = None) -> dict:
    rep = rt.report; reg = rep["registration"]; creg = reg["contact_registration"]; check = rep["reference_check"]
    episode = meta["episode"]; hand = rt.side; fingers = window["fingers"]
    rows = {r["site"]: r for r in compare["rows"]}
    onset = {f: rows[f]["onset_error_s"] for f in fingers}
    hold = compare["static_hold"]; outcome = compare["outcome"]
    gates = {
        "contact_plan": bool(check["plan_match"] >= 0.999),
        "contact_onset": all(v is not None and abs(v) <= ONSET_TOLERANCE_S for v in onset.values()),
        "static_hold": bool(hold["held"]),
        "lift": outcome["lifted"], "carry": outcome["carried"], "place": outcome["placed"],
    }
    gates["fast_gate"] = bool(gates["lift"] and gates["carry"] and gates["place"])
    result = "success" if all(gates.values()) else "failure"
    first = min(rows[f]["glove"][0][0] for f in fingers)
    order = sorted(fingers, key=lambda f: rows[f]["glove"][0][0])
    mu = compare["assumed"]["fingertip_friction"]
    skill_id = f"three-finger-pinch-{scene['object']['name'].replace(' ', '-').replace('_', '-')}-{hand}"
    folder = MEMORY / "skills" / skill_id
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ref_path, folder / "reference.npz")
    sha = hashlib.sha256((folder / "reference.npz").read_bytes()).hexdigest()

    skill = {
        "schema": SKILL_SCHEMA, "id": skill_id,
        "name": "Three-finger pinch of a small part, taken out and set down",
        "kind": "mechanics_module",
        "embodiment": {"robot": "cyberdex-v1", "hand": hand, "dof": 23},
        "object": {"name": scene["object"]["name"], "class": "small rigid part", "mass_kg": compare["assumed"]["object_mass_kg"], "mass_assumed": True},
        "source": {"recording": "F501", "episode": episode, "window_s": window["window_s"], "grasp_s": window["grasp_s"],
                   "evidence": "real recording: head camera, body and hand tracking, two 11-site tactile gloves"},
        "evidence": compare["evidence"], "outcome": result, "gates": gates,
        "contact": {
            "sites": fingers, "onset_order": order,
            "onset_after_first_s": {f: round(rows[f]["glove"][0][0] - first, 3) for f in order},
            "held_s": round(window["grasp_s"][1] - window["grasp_s"][0], 3),
            "phases": ["approach", "close", "carry", "retreat"],
            "states_seen": ["touch", "stable", "release"],
            "note": "from the glove, which is not calibrated to force; slip cannot be read from it",
        },
        "mechanics": {
            "grasp": "Opposing pinch: thumb on one face, index and middle on the other",
            "object_pose": {"source": "solved from touch", "tilt_from_flat_deg": creg["tilt_from_flat_deg"],
                            "moved_mm": creg["object_moved_mm"], "plan_match": [creg["plan_match_before"], creg["plan_match_after"]]},
            "pinch_off_axis_deg": {"median": rep["pinch_off_axis_deg"]["tactile_median"], "max": rep["pinch_off_axis_deg"]["tactile_max"],
                                   "friction_cone_deg": round(math.degrees(math.atan(mu)), 1)},
            "press_depth_mm": rep["reference"]["press_mm"],
            "fingertip_friction": mu,
            "hold_force_n": hold["force_n"],
            "peak_force_n": {f: rows[f]["peak_force_n"] for f in fingers},
            "fingertip_error_mm": dict(zip(rep["fingertip_error_mm"]["order"], rep["fingertip_error_mm"]["tactile_median"])),
            "note": "forces are simulated, with an assumed mass and the hand model's friction; none was measured on hardware",
        },
        "reference": {"path": "reference.npz", "format": "cyberstudio.ref/v1", "sha256": sha, "steps": rep["reference"]["steps"],
                      "dt_s": rep["reference"]["dt"], "slow": rep["reference"]["slow"],
                      "lift_step": check["lift_step"], "release_step": check["release_step"]},
        "weights": None,
        "measured": {"contact_agreement": compare["agreement"], "onset_error_s": onset,
                     "object_error_mm": compare["object_error_mm"], "tip_error_mm": compare["tip_error_mm"],
                     "static_hold_drift_mm": hold["drift_mm"]},
        "retrieval": {"task": ["take out", "pinch", "set down"], "contact": " > ".join(order), "pads": len(fingers),
                      "object_class": "small rigid part", "hand": hand},
        "limits": [
            "No policy was trained. This is a mechanics module and a reference, not weights.",
            "The replay loses the piece once the hand moves, so the reference does not pass the Fast Gate.",
            "Object mass is assumed. Fingertip friction is the hand model's value.",
            "Not run on a real hand yet: that is the step that follows.",
        ],
        "written_by": "tools/pipeline/run.py",
    }
    fitted = (fit or {}).get("fitted")
    if fit:
        g = fit["grid"]; base = fit["baseline"]; n = g["starts"]
        skill["mechanics"]["fit"] = {
            "evidence": fit["evidence"], "at_mass_kg": base["mass_kg"], "starts": n,
            "fingertip_friction": {"model": base["pad_friction"], "needed": fitted["pad_friction"] if fitted else None},
            "carried_share": {"model": base["carried_share"], "fitted": fitted["carried_share"] if fitted else None},
            "contact_agreement": {"model": base["agreement"], "fitted": fitted["agreement"] if fitted else None},
            "note": "a fit in simulation to one recording; the friction of the real pads was not measured",
        }
        if fitted:
            skill["limits"][2] = (f"Object mass is assumed. Fingertip friction is the hand model's value; in simulation the piece is carried "
                                  f"only from {fitted['pad_friction']} up, and the real pads were not measured.")
    (folder / "skill.json").write_text(json.dumps(skill, ensure_ascii=False, indent=1), encoding="utf-8")

    tot = (segments or {}).get("totals", {})
    tips = rep["held_contact_travel_mm"]["recorded_fingertips"]
    slide = f"{min(tips.values())}-{max(tips.values())}"
    onset_ms = sorted(abs(round(v * 1000)) for v in onset.values())
    hold_force = ", ".join(f"{k} {v} N" for k, v in hold["force_n"].items())
    S = []
    def step(stage, status, what, decision, numbers=None, link=None):
        S.append({"n": len(S) + 1, "stage": stage, "status": status, "what": what, "decision": decision,
                  "numbers": numbers or {}, "link": link})
        return len(S)

    step("data", "ok",
         "Take one recording from CyberData",
         "F501 is the recording here that has head-camera video, body and hand tracking and both gloves on one clock.",
         {"frames": f501.FRAMES, "duration_s": round(f501.FRAMES * f501.STEP, 2), "tactile_channels": 2 * len(f501.SITES)}, "/data")
    step("scribe", "ok",
         "Annotate: labels and touch on one time axis",
         ("Labels are imported as CyberScribe wrote them. Contact events are read from each glove site with a hysteresis threshold, "
            "as touch, stable and release. Slip is left out because the gloves carry no shear and are not calibrated."),
         {"subtasks": tot.get("subtasks"), "actions": tot.get("actions"), "actions_vision_only": tot.get("actions_vision_only"),
          "threshold_on": compare["assumed"]["glove_threshold"]["on"], "threshold_off": compare["assumed"]["glove_threshold"]["off"]}, "/scribe")
    step("scribe", "ok",
         "Cut the recording into sub-clips by touch",
         (f"A sub-clip is a span in which any site of one hand is in contact. {episode} was chosen: one hand, {len(fingers)} pads, a small rigid part, no palm contact."),
         {"sub_clips": tot.get("episodes"), "episode": episode, "held_s": skill["contact"]["held_s"], "pads": fingers}, f"/scribe?clip={episode}")
    step("scribe", "warn",
         "Place the hand path in the scene",
         "The recorded palm path is registered to the published scene by one yaw and one shift. The residual is centimetre level, so the scene alone cannot say where the pads touch.",
         {"residual_median_mm": reg["residual_median_mm"], "residual_max_mm": reg["residual_max_mm"]})
    r_pose = step("scribe", "ok",
         "Solve where the object rests from touch",
         ("With the published resting pose the hand touches the piece when the glove does in only part of the frames. "
            "The pose is solved again so that the pads the glove reports are the pads that touch, with thumb and fingers opposed."),
         {"plan_match_before": creg["plan_match_before"], "plan_match_after": creg["plan_match_after"],
          "tilt_published_deg": creg["tilt_from_flat_deg"]["published"], "tilt_from_touch_deg": creg["tilt_from_flat_deg"]["from_touch"],
          "object_moved_mm": creg["object_moved_mm"]})
    r_ik = step("scribe", "ok",
         "Retarget to CyberDex with the contact plan",
         "Matching fingertip positions alone leaves the pinch off axis and misses contacts. The tactile solve presses the pads the glove says are pressing and keeps the others clear, at the cost of a few millimetres of fingertip position.",
         {"plan_match_plain": rep["contact_plan_match"]["plain"], "plan_match_tactile": rep["contact_plan_match"]["tactile"],
          "pinch_off_axis_plain_deg": rep["pinch_off_axis_deg"]["plain_median"], "pinch_off_axis_tactile_deg": rep["pinch_off_axis_deg"]["tactile_median"],
          "fingertip_error_mm_max": max(rep["fingertip_error_mm"]["tactile_median"])})
    r_ref = step("scribe", "warn",
         "Build the reference in phases",
         (f"Approach, close, carry, retreat. While the glove reports held contact the holding fingers are frozen and the piece moves with the palm. "
            f"The recorded fingertips moved {slide} mm over the piece during the hold; the reference does not reproduce that."),
         {"steps": rep["reference"]["steps"], "lift_step": check["lift_step"], "release_step": check["release_step"],
          "largest_joint_step_rad": check["largest_joint_step_rad"], "recorded_fingertip_travel_mm": tips})
    r_pin = step("mimic", "warn",
         "Replay the reference in simulation, no policy",
         "CPU MuJoCo, CyberDex joint servos follow the reference with zero residual. The gift box the piece sits in is not simulated, so the piece is pinned where it rests until the recorded lift.",
         {"unpin_step": compare["unpin_step"], "object_mass_kg": compare["assumed"]["object_mass_kg"], "fingertip_friction": mu}, "/mimic#pinch")
    r_meas = step("physics", "ok" if gates["fast_gate"] else "fail",
         "Measure simulated contact against the glove",
         (f"Same six sites, same clock. Every planned pad makes contact within {onset_ms[-1]} ms of the glove, and the grasp holds the piece when the hand is kept still. "
            + ("The piece is lifted, carried and set down." if gates["fast_gate"] else "Once the hand moves the piece is lost: it is not lifted, so the reference fails the Fast Gate.")),
         {"contact_agreement": compare["agreement"], "onset_error_ms": {f: round(v * 1000) for f, v in onset.items()},
          "static_hold_force": hold_force, "static_hold_drift_mm": hold["drift_mm"], "lifted": outcome["lifted"],
          "object_error_at_release_mm": compare["object_error_mm"]["at_release"]}, "/pinch")
    r_fit = None
    if fit:
        how = (f"The replay is run again over {len(g['pad_friction'])} values of fingertip friction and {len(g['mass_kg'])} of object mass, "
               f"from {n} starts each. ")
        if fitted:
            how += (f"At the assumed mass the piece is carried from a fingertip friction of {fitted['pad_friction']} up, in "
                    f"{round(fitted['carried_share'] * n)} of {n} starts, and in none at the hand model's {base['pad_friction']}. "
                    "Friction and mass trade off, so this is a lower bound on friction and not a measurement.")
        else:
            how += "No value on the grid carries the piece at the assumed mass."
        r_fit = step("physics", "warn" if fitted else "fail", "Fit fingertip friction and object mass to the recording", how,
                     {"rollouts": fit["rollouts"], "fingertip_friction_model": base["pad_friction"],
                      "fingertip_friction_needed": fitted["pad_friction"] if fitted else None, "at_mass_kg": base["mass_kg"],
                      "carried_share_model": base["carried_share"], "carried_share_fitted": fitted["carried_share"] if fitted else None,
                      "contact_agreement_model": base["agreement"], "contact_agreement_fitted": fitted["agreement"] if fitted else None}, "/fit")
    step("mimic", "not_run",
         "Train a residual policy",
         ((f"Not run. The reference alone carries the piece from {round(fitted['carried_share'] * n)} of {n} starts at the fitted friction and from none "
           f"at the hand model's. Holding it from every start is what a policy is for. No training was run here.") if fitted else
          "Not run. A policy on top of a reference that drops the piece would learn to repair the reference, so the hold is fixed first. GPU training was not available here."),
         {}, "/mimic#pinch")
    step("memory", "ok",
         "Deposit the skill and this chain",
         "Kept as a mechanics module with its gates, and filed as a failure at task level so that retrieval can tell it from a success.",
         {"skill": skill_id, "outcome": result}, "/memory")

    rules = [
        {"id": "R1", "from_step": r_pose,
         "when": "The published object pose makes the hand touch the object in under nine tenths of the frames the glove does",
         "then": "Solve the resting pose again from touch before retargeting. Touch is the tighter constraint on where the object is."},
        {"id": "R2", "from_step": r_ik,
         "when": "A grasp is retargeted to a hand with different proportions",
         "then": "Solve for the contact plan and an opposing pinch, and let fingertip positions drift a few millimetres. Positions alone do not reproduce contact."},
        {"id": "R3", "from_step": r_ref,
         "when": "The glove has no shear signal",
         "then": "Treat held contact as rigid with the hand, and report how far the recorded fingertips moved over the object as the part that is not explained."},
        {"id": "R4", "from_step": r_pin,
         "when": "A support in the recording is not in the simulation",
         "then": "Pin the object until the recorded lift and say so. Nothing before the lift is then evidence about the support."},
        {"id": "R5", "from_step": r_meas,
         "when": "Simulated contact starts and ends when the glove says",
         "then": "Do not read it as a working grasp. Check in order: contact plan, onset timing, static hold, then carry."},
        {"id": "R6", "from_step": r_meas,
         "when": "The static hold passes and the carry fails",
         "then": "Look at the hand's motion after the lift first: the wrist path, servo lag and the friction margin. Leave the grasp geometry alone until those are ruled out."},
    ]
    if r_fit and fitted:
        rules.append({"id": "R7", "from_step": r_fit,
                      "when": "The static hold passes, the carry fails, and friction and mass were assumed rather than measured",
                      "then": (f"Sweep friction and mass before changing the reference. Here the carry holds from a fingertip friction of "
                               f"{fitted['pad_friction']} up at {round(base['mass_kg'] * 1000)} g, and never at the model's {base['pad_friction']}.")})
    for rule in rules:
        rule["support"] = {"episodes": 1}
    chain = {
        "schema": CHAIN_SCHEMA, "id": f"f501-{episode}",
        "title": "One pinch from the recording to CyberDex in simulation",
        "episode": episode, "recording": "F501", "hand": hand, "outcome": result, "skills": [skill_id],
        "steps": S, "rules": rules,
        "open": ([
            f"Measure the friction of the real CyberDex pads. The fit asks for at least {fitted['pad_friction']} at {round(base['mass_kg'] * 1000)} g.",
            "Weigh the object.",
            "Train a residual policy so that the carry holds from every start, then evaluate it on its own.",
            "Run a second episode so that each rule rests on more than one case.",
        ] if fitted else [
            "Make the carry hold: check the wrist path after the lift, servo lag and the friction margin.",
            "Train a residual policy once the replay holds, then evaluate it on its own.",
            "Weigh the object and measure fingertip friction.",
            "Run a second episode so that each rule rests on more than one case.",
        ]),
        "written_by": "tools/pipeline/run.py",
    }
    chains = MEMORY / "chains"; chains.mkdir(parents=True, exist_ok=True)
    (chains / f"{chain['id']}.json").write_text(json.dumps(chain, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"skill": skill_id, "chain": chain["id"], "outcome": result, "gates": gates}
