// Written by `python -m cyberstudio.vocab` from cyberstudio/vocab.py. Change the words there, not here.
// One set of words for what a result rests on and for what a button does, on every page.
(function () {
  const V = {
    "evidence": {
      "keyframes": {
        "label": "KEYFRAME PREVIEW",
        "name": "keyframe preview",
        "tone": "none",
        "say": "A motion shown pose by pose. No physics: nothing checked that the object follows."
      },
      "practice": {
        "label": "PRACTICE MODEL",
        "name": "practice model",
        "tone": "none",
        "say": "A simplified model for practice. No physics, and the numbers are synthetic."
      },
      "recorded": {
        "label": "RECORDED SIMULATION",
        "name": "recorded simulation",
        "tone": "sim",
        "say": "A physics simulation that was run earlier and is replayed. Nothing is computed now."
      },
      "computed": {
        "label": "SIMULATED JUST NOW",
        "name": "simulated just now",
        "tone": "calc",
        "say": "A physics simulation run now, on this machine."
      },
      "real": {
        "label": "MEASURED ON A REAL HAND",
        "name": "measured on a real hand",
        "tone": "real",
        "say": "Measured on a physical hand. The flow is built to reach it, and no result has it yet."
      }
    },
    "levels": {
      "keyframe_preview": "keyframes",
      "kinematic_reference": "keyframes",
      "surrogate": "practice",
      "teacher_replay": "recorded",
      "physics_rollout": "recorded",
      "policy_evaluation": "recorded",
      "real_hardware": "real"
    },
    "stage": {
      "now": "SIMULATION STAGE",
      "next": "NEXT: REAL ROBOT",
      "label": "SIMULATION STAGE · NEXT: REAL ROBOT",
      "short": "in simulation",
      "say": "Today this runs in simulation. The flow is built to end on a real robot, and that step comes next."
    },
    "retold": [
      [
        "Simulation only. Nothing here was run on a real hand.",
        "Runs in simulation today. The real hand is the step this is built for."
      ],
      [
        "Simulation only.",
        "In simulation."
      ]
    ],
    "verbs": {
      "replay": {
        "label": "Replay",
        "say": "Show a run that already exists. Nothing is computed."
      },
      "simulate": {
        "label": "Simulate",
        "say": "Run the physics now, on this machine."
      },
      "judge": {
        "label": "Judge again",
        "say": "Hold the same run against another standard. The hand does not move."
      },
      "search": {
        "label": "Search",
        "say": "Try candidates inside a budget you allow."
      },
      "keep": {
        "label": "Keep the new version",
        "say": "The next task starts from it. The version before is not deleted."
      },
      "back": {
        "label": "Go back one version",
        "say": "Restore the version that was kept before."
      },
      "again": {
        "label": "Try again",
        "say": "Start a new task from the version that is kept."
      },
      "export": {
        "label": "Export",
        "say": "Write a file on this machine. Nothing is sent."
      },
      "check": {
        "label": "Check",
        "say": "Read a package, and play it again here only when asked."
      },
      "copy": {
        "label": "Copy link",
        "say": "Put a link on the clipboard. Nothing is sent."
      }
    },
    "real_test": {
      "label": "Export real-robot test package",
      "noun": "real-robot test package",
      "say": "Written on this machine. A real-robot lab is not connected yet, so nothing was sent or scheduled."
    }
  };
  const kind = id => V.evidence[id] || V.evidence[V.levels[id]] || V.evidence.practice;
  // The chip text of a kind, with what follows it after a centred dot.
  const label = (id, ...more) => [kind(id).label, ...more.filter(Boolean)].join(' · ');
  // A sentence of a level file as it is shown: the same facts, with the stage in today's words.
  const said = text => V.retold.reduce((t, [old, now]) => t.split(old).join(now), text);
  window.Vocab = { ...V, kind, label, said, tone: id => kind(id).tone, verb: id => V.verbs[id].label };
})();
