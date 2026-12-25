"""
One set of words for what a result rests on, and for what a button does. Every screen, the chat, an agent over MCP,
the command line and a challenge package take them from here, so the same thing is not called by two names.

Evidence: five kinds, from the weakest to the strongest. A result names exactly one.

  keyframes   a motion shown pose by pose; no physics
  practice    a simplified model for practice; no physics, the numbers are synthetic
  recorded    a physics simulation that was run earlier and is replayed; nothing is computed now
  computed    a physics simulation run now, on this machine
  real        measured on a physical hand; the kind the flow is built to reach, and no result has it yet

Stage: where the work stands, said the same way everywhere. The flow is built to end on a real robot, and today
the robot side runs in simulation. A surface names the stage and where it leads.

Verbs: what an action does, in the words its button uses. A file written on this machine is exported. Nothing in
this version sends a result anywhere, so there is no verb for that.

`web/assets/vocab.js` is this module written out for the pages. `python -m cyberstudio.vocab` rewrites it, and a
test fails when the two differ.
"""

import json
from typing import Any, Dict

from .paths import WEB_ROOT

EVIDENCE: Dict[str, Dict[str, str]] = {
    "keyframes": {"label": "KEYFRAME PREVIEW", "name": "keyframe preview", "tone": "none",
                  "say": "A motion shown pose by pose. No physics: nothing checked that the object follows."},
    "practice": {"label": "PRACTICE MODEL", "name": "practice model", "tone": "none",
                 "say": "A simplified model for practice. No physics, and the numbers are synthetic."},
    "recorded": {"label": "RECORDED SIMULATION", "name": "recorded simulation", "tone": "sim",
                 "say": "A physics simulation that was run earlier and is replayed. Nothing is computed now."},
    "computed": {"label": "SIMULATED JUST NOW", "name": "simulated just now", "tone": "calc",
                 "say": "A physics simulation run now, on this machine."},
    "real": {"label": "MEASURED ON A REAL HAND", "name": "measured on a real hand", "tone": "real",
             "say": "Measured on a physical hand. The flow is built to reach it, and no result has it yet."},
}

# The evidence levels a skill package may declare (`skillpack.EVIDENCE_LEVELS`), each filed under one kind.
LEVELS: Dict[str, str] = {
    "keyframe_preview": "keyframes", "kinematic_reference": "keyframes", "surrogate": "practice",
    "teacher_replay": "recorded", "physics_rollout": "recorded", "policy_evaluation": "recorded", "real_hardware": "real",
}

VERBS: Dict[str, Dict[str, str]] = {
    "replay": {"label": "Replay", "say": "Show a run that already exists. Nothing is computed."},
    "simulate": {"label": "Simulate", "say": "Run the physics now, on this machine."},
    "judge": {"label": "Judge again", "say": "Hold the same run against another standard. The hand does not move."},
    "search": {"label": "Search", "say": "Try candidates inside a budget you allow."},
    "keep": {"label": "Keep the new version", "say": "The next task starts from it. The version before is not deleted."},
    "back": {"label": "Go back one version", "say": "Restore the version that was kept before."},
    "again": {"label": "Try again", "say": "Start a new task from the version that is kept."},
    "export": {"label": "Export", "say": "Write a file on this machine. Nothing is sent."},
    "check": {"label": "Check", "say": "Read a package, and play it again here only when asked."},
    "copy": {"label": "Copy link", "say": "Put a link on the clipboard. Nothing is sent."},
}

# Where the work stands. A surface says the stage and where it leads, in these words.
STAGE = {"now": "SIMULATION STAGE", "next": "NEXT: REAL ROBOT", "label": "SIMULATION STAGE · NEXT: REAL ROBOT",
         "short": "in simulation",
         "say": "Today this runs in simulation. The flow is built to end on a real robot, and that step comes next."}

# The one name of the action that prepares a test on a physical hand. It writes a file here and sends nothing.
REAL_TEST = {"label": "Export real-robot test package", "noun": "real-robot test package",
             "say": "Written on this machine. A real-robot lab is not connected yet, so nothing was sent or scheduled."}

# A level file is hashed into every certificate, so its sentences stay as they were written. Where one of them is
# shown, what it says about the stage is said in today's words. The longer sentence comes first.
RETOLD = [
    ["Simulation only. Nothing here was run on a real hand.", "Runs in simulation today. The real hand is the step this is built for."],
    ["Simulation only.", "In simulation."],
]


def said(text: str) -> str:
    """A sentence of a level file as it is shown: the same facts, with the stage in today's words."""
    for old, new in RETOLD:
        text = text.replace(old, new)
    return text


def kind_of(level: str) -> str:
    """The kind a declared evidence level is filed under."""
    return LEVELS.get(level, "practice")


def label(kind: str, *more: str) -> str:
    """The chip text of a kind, with what follows it after a centred dot."""
    return " · ".join([EVIDENCE[kind]["label"], *[m for m in more if m]])


def document() -> Dict[str, Any]:
    """The words as one document: the kinds of evidence, the levels filed under them, the stage, the verbs and the real-robot test."""
    return {"evidence": EVIDENCE, "levels": LEVELS, "stage": STAGE, "retold": RETOLD, "verbs": VERBS, "real_test": REAL_TEST}


def javascript() -> str:
    """This module as the file the pages load."""
    body = json.dumps(document(), indent=2, ensure_ascii=False)
    return (
        "// Written by `python -m cyberstudio.vocab` from cyberstudio/vocab.py. Change the words there, not here.\n"
        "// One set of words for what a result rests on and for what a button does, on every page.\n"
        "(function () {\n"
        f"  const V = {body.replace(chr(10), chr(10) + '  ')};\n"
        "  const kind = id => V.evidence[id] || V.evidence[V.levels[id]] || V.evidence.practice;\n"
        "  // The chip text of a kind, with what follows it after a centred dot.\n"
        "  const label = (id, ...more) => [kind(id).label, ...more.filter(Boolean)].join(' · ');\n"
        "  // A sentence of a level file as it is shown: the same facts, with the stage in today's words.\n"
        "  const said = text => V.retold.reduce((t, [old, now]) => t.split(old).join(now), text);\n"
        "  window.Vocab = { ...V, kind, label, said, tone: id => kind(id).tone, verb: id => V.verbs[id].label };\n"
        "})();\n"
    )


if __name__ == "__main__":
    path = WEB_ROOT / "assets" / "vocab.js"
    path.write_text(javascript(), encoding="utf-8")
    print(f"Wrote {path}")
