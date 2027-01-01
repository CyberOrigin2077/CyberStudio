"""A fresh, tool-free local model session. No stored strategies or scoring offsets are sent."""
from __future__ import annotations

import json

from . import codex_play


class Session(codex_play.IsolatedSession):
    def __init__(self):
        super().__init__()
        from .free_sim import BOUNDS
        self.instructions = (
            "You are designing open-loop actions for a simulated Wuji left hand picking up a ladle. "
            "Use only this task geometry and your own measured trials from this session. No tools, files, "
            "network calls, or executable code. Return exactly four distinct candidates each round. "
            "For each provide a short action label in Chinese and English saying what the pose is testing. "
            "Do not predict results or include reasoning in the labels.")
        props={k:{"type":"number"} for k in BOUNDS}
        props["sign"]={"type":"integer","enum":[-1,1]}
        props["fingers"]=codex_play.array({"type":"integer","enum":[0,1,2,3,4]})
        candidate=codex_play.obj(dict(params=codex_play.obj(props),note={"type":"string"},note_en={"type":"string"}))
        self.schema=codex_play.obj({"candidates":codex_play.array(candidate)})


def observation(c):
    obs={key:c[key] for key in ("id","params","status")}
    if c['status']!='ok':
        obs['reason']=c['reason_en']
        return obs
    trials=c['trials']
    obs.update(held=c['score']['held'],clean=c['score']['clean'],failures=c['score']['stages'],
               best_peak=max(t['peak_mm'] for t in trials),mean_final=round(sum(t['rise_mm'] for t in trials)/len(trials),1),
               best_min_during_hold=max(t['min_hold_mm'] for t in trials),
               fully_airborne_in_hold=sum(t['hold_table_samples']==0 for t in trials),
               latest_touch=max((t['contact_end_s'] or 0) for t in trials),
               best_contact_samples=max(t['hold_contact_samples'] for t in trials))
    return obs


def question(geometry, history, round_no, budget, practice):
    context={k:geometry[k] for k in ("object","mass_g","com_mm","coordinates","geometry_columns","surface","bounds")}
    evidence=[observation(c) for r in history for c in r['candidates']]
    return (
        "Round %d of %d. Find a reliable grip anywhere on the object. Choose 4 candidates. "
        "No reference solution is provided. The table is at Z=0. The ladle has a shallow hollow bowl "
        "and a long thin handle. The table below gives cross sections of its resting collision model in mm. "
        "Wuji starts open above the table. Set the pad midpoint x_mm,y_mm,z_mm. Fingers are a list starting "
        "with thumb 0 and any nonempty subset of 1 index,2 middle,3 ring,4 little. "
        "yaw_deg controls the closing axis, 0 along X, +90 along Y; sign flips thumb side. "
        "tilt_deg inclines the approach from vertical about the closing axis. span_mm sets "
        "the opposing pad separation at touch. The hand starts 24 mm wider then closes. "
        "closure=1 targets 3 mm remaining gap; below 1 is weaker and above 1 adds closing travel up to joint limits. "
        "Choose the wrist lift_mm and horizontal travel dx_mm,dy_mm. Deliberate pushing is allowed. "
        "The wrist follows phased targets: approach, close, lift by 2.88s and hold through 4s. "
        "Pass if during the final second the object stays off the table, the object centre rises >=96 mm, "
        "contact persists, drift is <10 mm and final relative speed <20 mm/s. End turn <=30 degrees is secondary. "
        "Try a variety of contact locations, axes and grip spans, then refine based on measured failures and contacts. "
        "Reject repeats. Avoid penetration and throwing. Practice conditions use four frictions and two starts. "
        "The eventual evaluation will use different offsets. Keep note and note_en short, e.g. an action and intended "
        "physical effect, without success claims.\n" % (round_no,budget)
        +json.dumps(dict(geometry=context,practice_offsets_mm=practice,previous=evidence),separators=(',',':')))
