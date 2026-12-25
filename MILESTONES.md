# CyberStudio roadmap

> Give your AI a body.

This is the plan for CyberStudio. It has no dates. Work is listed as **Now**, **Next**, **Then** and **Later**, and each item is tied to a number in the table below. An item is done when its number has moved and someone else can check it.

CyberStudio goes from a real recording, through simulation, to a real hand. Today everything a robot does in it runs in simulation, and nothing was measured on a physical robot yet. The first step on a real CyberDex hand is under [Later](#later).

## The numbers the project measures itself by

This is the baseline. The [README](README.md#the-run-so-far) shows the same run with the evidence behind each number, and its [milestones](README.md#milestones) are a short form of this page.

| What | Measure | Today |
|---|---|---|
| Data | Recordings followed through the whole flow | 1, of 6 scene types |
| CyberScribe | Sub-clips cut by touch · actions found with touch against vision alone | 39 · 298 against 103 |
| CyberPhysics | Mass and sliding-friction values that come from a recording and not from a prior | 1 of 23 · 1 of 29 |
| CyberMimic, single steps | Steps with a trained policy · passed by the automatic check | 20 of 22 · 15 |
| CyberMimic, chain | Joins that hold without a reset · longest run without a reset | 7 of 21 · 5 steps |
| Reproducibility | Policies that anyone can run again from this repository | 0 of 20 |
| CyberMemory | Rules kept · corrections that still came from a person | 18 · all of them |
| Real hand | Steps run on a physical CyberDex hand | 0 |

Next to these, the agent side has its own measures:

| Measure | Definition | Today |
|---|---|---|
| Certificates reproduced independently | A second person re-runs a certificate on their own machine with `cyberstudio verify` and gets the same result | Checked on one machine only |
| Time from install to first certificate | Median time on a new machine from getting the code to the first practice certificate | Not measured on a clean machine |
| Skills with physics evidence | Skill packages with at least one `policy_evaluation` record | 0 of 9 |
| Agent clients connected | Clients where the plugin installs and the server connects | 3 |

## How a number is allowed to move

- A number carries its evidence level. A practice-model result never moves a physics number, and a simulation result never moves the real-hand number.
- A step counts as trained when its policy passes the automatic check, or when a person passes it and the screen says so.
- A result counts as reproducible when the files needed to run it again are in this repository and a second person has run them.
- When a number gets worse, the table says so.

## Now: what is in the repository

The flow, on one real recording:

- [x] CyberData: the library of scene types, and the recording replayed in a 3D twin of its room
- [x] CyberScribe: the annotation panel, the cut by touch into 39 sub-clips, and one sub-clip moved onto CyberDex with its contact plan
- [x] CyberPhysics: the pinch followed touch by touch, the friction fit over 900 rollouts, the plate-slide pilot, ten interactive scenes with a ledger of 939 values, six close-up objects, ten material probes with their checks, and a matrix of 24 hand attributes tried on 16 objects
- [x] CyberMimic: 22 steps as references for two CyberDex hands, 20 of them with a trained policy shown as a recorded run, the chain view against the person, and four whole-body tasks as planned controls
- [x] CyberMemory: three procedures and one chain of decisions, as files with a schema that is validated
- [x] A static copy of all screens, published from this repository

The agent side:

- [x] One package, `cyberstudio`, on the Python standard library only: command line, local 3D workspace, MCP server over stdio and HTTP with 28 tools
- [x] Skill package format and file registry (CyberHub), 9 packages, all validated
- [x] Practice backends: `surrogate` runs, `mimic` prints the exact training commands and reads evaluation logs back in
- [x] Certificates with seed, settings, code hash and result hash, and `cyberstudio verify` to re-run them
- [x] Certificates name the skill author and version (checked) and the directing agent (declared)
- [x] Arena season 0: a board per policy and for the chain, scored by the environment, on the practice model
- [x] Teacher replay drawn only from recorded simulation states
- [x] One physics level, `cyberstudio play`: a policy of your own on the recorded pinch, in MuJoCo on a laptop processor, with a certificate that can be re-run, a replay page, clips and a local board. The mechanics of one public board are in the package; that board is not open yet. Needs `numpy` and `mujoco`
- [x] Hand attributes, `cyberstudio attributes`: 24 named ways for one CyberDex hand to take an object, each tried on 16 objects in MuJoCo on a laptop processor, 20 trials per cell, as a matrix with a screen of its own. A cell that cannot be tried says why, and any cell runs again on your machine. Reading the matrix needs nothing; running a cell needs `numpy` and `mujoco`
- [x] Plugins for Claude Code, Codex and Gemini CLI, a desktop bundle, an offline installer, and `cyberstudio connect`
- [x] Tests: 445 unit tests, 333 browser checks and 9 more with the stand-in for Codex, 108 browser checks on the static copy, 65 package checks
- [x] Licences: Apache-2.0 for code and the CyberDex hand model, CC BY 4.0 for data, media and documentation, with the exceptions listed in [`NOTICE`](NOTICE)

## Next

| Item | Number it moves | Done when |
|---|---|---|
| **Make the trained steps re-runnable.** Publish the weights and the evaluation for the 20 policies | Reproducibility, 0 of 20 | A second person runs a policy from this repository and files the result as `policy_evaluation` |
| **First entries on the physics board** of the arena | Skills with physics evidence, 0 of 9 | The board has an entry that the arena scored from a physics evaluation |
| **Close the two open steps**: lighting the candles and aiming the glue gun | Steps with a trained policy, 20 of 22 | Both pass the automatic check, or are passed by a person and marked so |
| **Lengthen the chain** | Joins that hold, 7 of 21 | More joins hold without a reset, with the object error of each joined run reported |
| **Walk through the install on a clean machine**, on macOS, Linux and Windows | Time from install to first certificate | The median is measured and written here |

## Then

| Item | Number it moves | Done when |
|---|---|---|
| **More parameters from recordings.** A recorded lift constrains an object's mass together with the fingertip friction | Mass and sliding friction from a recording, 1 of 23 and 1 of 29 | The ledger marks the new values as fits, with their evidence |
| **A second recording**, from another scene type | Recordings through the flow, 1 | It passes through all four modules, and the corrections a person had to make are counted against the first recording |
| **Training launched by the agent**, with the fitted parameters fed back into it | Corrections that came from a person | One step is trained, evaluated and deposited without a person in between |
| **Teacher references for stages 05 to 12** of the Assembling Christmas chain | Stages with a recorded reference, 3 of 12 | The replay page plays all 12 stages from recorded states |
| **Success judged by contact**, not by position alone | Arena rules | Knocking the carton over no longer counts as opening it |

## Later

| Item | Number it moves | Done when |
|---|---|---|
| **Calibrated glove readings** | Contact becomes force | A reading is reported in newtons with its calibration |
| **Deploy: the first step on a real CyberDex hand** | Real hand, 0 | One step has a `real_hardware` record next to its simulation record |
| **A hosted arena** with held-back seeds, and the first season that counts | Arena | Season 1 accepts physics evidence only and has an entry from outside the team |
| **CyberHub accepts skill packages from outside** | Skills in the hub, 9 | A package from an outside author is in the registry, and its author is named on every certificate |
| **A trained policy replayed on a laptop** | Reproducibility | A policy runs in physics on a CPU from this repository |

## Not yet verified

- The path from `cyberstudio plan` to `cyberstudio ingest-eval` has not been run end to end on a GPU. Only the command generation and the log parsing are checked.
- The policies shown on the screens were trained outside this repository. Their weights are not here.
- The install was checked in a fresh virtual environment on one machine, not on a clean machine.
- The plugins were checked on macOS for install and server start. One full model session was run, through Codex. Windows and Linux are not checked.
- Arena season 0 runs on the practice model. The best settings are public and most single-policy boards reach 100%. It tests the mechanics and nothing else.
- The arena runs on the local machine, so repeated entries with nearby settings can farm the noise. Rankings will count only on a hosted arena with held-back seeds.
- The author and the directing agent of an arena entry are declared by whoever enters and are not checked.
- A physics entry would be scored from a parsed log. The arena does not re-run it yet.
- Every rule in CyberMemory rests on one recording.

## Open decisions

1. The tasks and the rules of season 1.
2. Where the hosted arena runs.
3. The status of the material that is not licensed yet (see [`NOTICE`](NOTICE)).
