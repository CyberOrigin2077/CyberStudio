# CyberStudio

**Give your AI a body.**

CyberStudio takes one recording of a person at work and turns it, step by step, into skills for a pair of CyberDex hands. An AI agent works in the loop from annotation to memory, and every number it reports says what kind of evidence it is.

[![Code: Apache-2.0](https://img.shields.io/badge/code-Apache--2.0-48e08e)](LICENSE)
[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-48e08e)](LICENSE-DATA)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](CyberStudioAgent/pyproject.toml)
[![Evidence: simulation only](https://img.shields.io/badge/evidence-simulation%20only-e0a948)](#evidence-levels)
[![Live demo](https://img.shields.io/badge/live%20demo-open-8fe3b4)](https://cyberorigin2077.github.io/CyberStudio/)

**[Live demo](https://cyberorigin2077.github.io/CyberStudio/)** · [Quick start](#quick-start) · [The flow](#the-flow-module-by-module) · [For agents](#for-agents) · [Where it stands](#where-it-stands-and-what-comes-next) · [License](#license)

<p align="center">
  <img src="docs/readme/hero-chain.gif" width="100%" alt="A person joins a small tree to its base; next to it two CyberDex hands do the same step in simulation">
</p>

<p align="center"><sub>Left: a person, recorded once. Right: two CyberDex hands driven by the policy trained for this step, in simulation, on the same clock.</sub></p>

> [!IMPORTANT]
> **Everything a robot does here is simulation.** Nothing was measured on a physical robot. The video of the person is the recording the work starts from. It is source material, not a robot result.

## Contents

- [What is in the repository](#what-is-in-the-repository)
- [Quick start](#quick-start)
- [The flow, module by module](#the-flow-module-by-module): [CyberData](#01--cyberdata) · [CyberScribe](#02--cyberscribe) · [CyberPhysics](#03--cyberphysics) · [CyberMimic](#03--cybermimic) · [CyberMemory](#04--cybermemory) · [Deploy](#05--deploy)
- [For agents](#for-agents): [connect](#connect-an-agent) · [the physics level](#the-physics-level) · [practice](#practice-assembling-christmas) · [arena](#arena) · [tools and commands](#tools-and-commands)
- [Evidence levels](#evidence-levels)
- [Where it stands, and what comes next](#where-it-stands-and-what-comes-next)
- [Repository layout](#repository-layout) · [Tests](#tests) · [Hardware notes](#hardware-notes) · [License](#license) · [Acknowledgments](#acknowledgments)

## What is in the repository

A person sets a Christmas table: opens a gift box, takes out a small tree, fits its topper, passes a wine bottle. The session is recorded once, with a head camera, body and hand tracking, and a CyberGlove on each hand. Everything here starts from that one recording.

| Part | What it is | Runs on |
|---|---|---|
| [The flow](#the-flow-module-by-module) | Five modules that take the recording to trained steps and kept experience. Each has its own screen | A laptop, or the [live demo](https://cyberorigin2077.github.io/CyberStudio/) |
| [The agent side](#for-agents) | What an AI agent talks to: a command line, an MCP server, a practice loop with certificates, an arena, and one physics level | A laptop, Python 3.9 or newer |
| [CyberMimic](#the-training-code) | The physics training and evaluation code | Linux with an NVIDIA GPU |

The first screen draws the five modules as one graph, with the state of the run so far.

![The Pipeline screen: five modules as one graph, with the state of the run](docs/readme/pipeline.jpg)

| # | Module | What it does | Where the run stands |
|---|---|---|---|
| 01 | [CyberData](#01--cyberdata) | Files recordings by the scene people work in | 1 recording followed through the flow, of 6 scene types |
| 02 | [CyberScribe](#02--cyberscribe) | Annotates the recording, cuts it by touch, moves the motion onto CyberDex | 39 sub-clips cut by touch, 22 steps moved onto the hands |
| 03 | [CyberPhysics](#03--cyberphysics) | Learns the physical parameters the simulation needs | Fingertip friction fitted from 0.3 to at least 0.7, in simulation |
| 03 | [CyberMimic](#03--cybermimic) | Learns a policy for each step from the references | 20 of 22 steps have a trained policy |
| 04 | [CyberMemory](#04--cybermemory) | Keeps the experience and the chain of decisions | 3 procedures and 1 chain of decisions, 18 rules |
| 05 | [Deploy](#05--deploy) | Runs the result on a real CyberDex hand | Not built |

CyberPhysics and CyberMimic are one step done side by side, with CyberPhysics first. CyberPhysics hands CyberMimic the parameters it fitted. CyberMimic hands back the policies and where they fail. Both deposit into CyberMemory, and what CyberMemory keeps comes back to the next annotation.

## Quick start

### 1. Look, without installing anything

The screens of the flow are published as a static copy: **https://cyberorigin2077.github.io/CyberStudio/**

The copy has the same screens, 3D scenes, recordings and downloads as the local app. It has no workspace, no arena and no MCP endpoint, because those change files on disk.

### 2. Run it on a laptop

Five minutes, no GPU. The package is Python standard library only and needs Python 3.9 or newer.

```bash
git clone https://github.com/CyberOrigin2077/CyberStudio.git
cd CyberStudio
pip install ./CyberStudioAgent
cyberstudio init             # creates a body and prints the MCP config for your agent
cyberstudio run --open       # http://127.0.0.1:8791: the Pipeline screen; the 3D workspace is at /workspace
cyberstudio practice         # practice the 12-stage chain once and write a certificate
```

Without installing: `cd CyberStudioAgent && python3 run.py run --open`.

### 3. Connect an agent

```bash
cyberstudio connect          # which AI apps are on this machine; writes nothing
cyberstudio connect all      # add the server to Claude, ChatGPT and Claude Code, and say what was written
```

Each app keeps a copy of its settings file as it was, and `--remove` undoes the change. Other routes are under [Connect an agent](#connect-an-agent).

### 4. Play the physics level

One part asks for two more packages: the [physics level](#the-physics-level), where a policy of your own moves the hand in a contact simulation.

```bash
pip install numpy mujoco
cyberstudio play search            # a first policy by random search, written to policy.json
cyberstudio play run policy.json   # score it: 63 rollouts, a certificate, and where each one failed
```

The two packages must be in the Python that runs CyberStudio. An installed copy has an environment of its own, and `cyberstudio doctor` prints the command for it.

<details>
<summary><b>As an agent plugin, with no install step</b></summary>

```bash
claude plugin marketplace add /path/to/CyberStudio && claude plugin install cyberstudio@cyberstudio   # Claude Code
codex plugin marketplace add /path/to/CyberStudio && codex plugin add cyberstudio@cyberstudio         # Codex
gemini extensions link /path/to/CyberStudio/CyberStudioAgent                                          # Gemini CLI
```

</details>

<details>
<summary><b>Physics training, on Linux with an NVIDIA GPU</b></summary>

```bash
cyberstudio plan cut-tape    # prints the exact commands below for a skill
cd CyberMimic && uv sync
uv run python scripts/lunchbox/train.py Dex-Track-ConnCut --env.scene.num-envs 2048
TASK=Dex-Track-ConnCut CKPT=<checkpoint.pt> MODES=nominal,train N=1024 \
  uv run python scripts/cyberdex/eval_track.py | tee eval.log
cyberstudio ingest-eval --skill cut-tape --log eval.log --checkpoint <checkpoint.pt>
```

</details>

What was checked for each route, and what was not, is in [`CyberStudioAgent/README.md`](CyberStudioAgent/README.md#connect-an-agent).

## The flow, module by module

All screens sit in one shell. The title bar is the process: Pipeline, then the modules in order, each marked by how the run stands there (done, done with a caveat, failed, not run). Under it, the bar of the module you are in lists its views.

What has gone through the flow so far is one recording of 4 minutes, in two ways: cut into 22 steps with a policy trained for each, and one three-finger pinch of 1.46 s followed touch by touch. Each module below says what it shows, and under **Limits** what it does not.

### 01 · CyberData

*The recording and the room it was made in.*

CyberData files recordings by the scene people work in. Six scene types are listed. One of them, the festive craft table, holds the recording that is followed through the flow. The other five are marked as coming soon.

The recording carries five streams on one clock:

| Stream | What it is |
|---|---|
| Head camera | First-person video, 960 × 600, 30 frames a second |
| Body | 22 joints and the body surface |
| Hands | Hand landmarks for both hands |
| Touch | 2 × 11 tactile channels from two CyberGloves |
| Labels | 23 subtasks and 298 actions |

<p align="center">
  <img src="docs/readme/data.jpg" width="49%" alt="The CyberData library: scene types on the left, the recording and its streams on the right">
  <img src="docs/readme/scene.gif" width="49%" alt="The recorded body walking through a 3D twin of the room">
</p>

The **Scene** view replays the recording in its room. The recorded body and hands move through a 3D twin of the room, its furniture and the eight objects the person handles, with the subtasks on the timeline and the head camera beside it.

> **Limits**
> - The person is recorded. The room was modelled to match the recording. It was not scanned.
> - How each object pose was obtained is not recorded, so the poses count as part of the twin and not as measured.

**Screens:** Library `/data` ([live](https://cyberorigin2077.github.io/CyberStudio/data/)) · Scene `/scene` ([live](https://cyberorigin2077.github.io/CyberStudio/scene/))<br>
**Code:** [`cyberstudio/web/data.html`](CyberStudioAgent/cyberstudio/web/data.html), [`scene.html`](CyberStudioAgent/cyberstudio/web/scene.html), [`tools/pipeline/room.py`](CyberStudioAgent/tools/pipeline/room.py)

### 02 · CyberScribe

*Annotate, cut by touch, move onto CyberDex.*

CyberScribe is the annotation panel. It plays the video with the pose overlay, the labels, the 3D pose, a timeline with contact events and pressure for each hand, and the tactile map.

![CyberScribe: video with pose overlay, labels, 3D pose, the timeline with contact events, and the tactile map](docs/readme/scribe.jpg)

- **It cuts by touch.** The recording becomes 39 sub-clips. Each one is a stretch in which one hand touches something. The glove decides where a sub-clip starts and ends, so the cut does not depend on what the camera can see.
- **Touch finds more than vision does.** With the tactile signal the recording has 298 labelled actions. From vision alone it has 103. The screen shows both rows on one timeline.
- **It moves the motion onto the hand.** The **To CyberDex** tab shows one sub-clip retargeted onto CyberDex, with its contact plan: which pads touch, when, and where.

The recording, its tactile signal and its labels are real. Contact events, the sub-clips and the retargeted motion were computed here.

> **Limits**
> - The glove gives contact-related readings, not calibrated forces.
> - The thresholds that turn a reading into "touching" are uncalibrated, and slip is never reported.

**Screens:** CyberScribe `/scribe` ([live](https://cyberorigin2077.github.io/CyberStudio/scribe/))<br>
**Code:** [`cyberstudio/web/scribe.html`](CyberStudioAgent/cyberstudio/web/scribe.html), [`tools/pipeline/annotate.py`](CyberStudioAgent/tools/pipeline/annotate.py), [`retarget.py`](CyberStudioAgent/tools/pipeline/retarget.py), [`export_web.py`](CyberStudioAgent/tools/pipeline/export_web.py)

One command runs the whole chain for the pinch, in about 50 s on a CPU:

```bash
cd CyberStudioAgent/tools/pipeline
PYTHONPATH=. python run.py --ego <ego_full.mp4> --video   # load, annotate, retarget, replay, measure, fit, twin, deposit
```

### 03 · CyberPhysics

*Learn the physical parameters.*

A policy trained in simulation is only as good as the simulation's physics. CyberPhysics asks one question of every value the simulation uses: where does it come from? It has three views: Pinch, Objects and Diag.

#### Pinch: the measure of the module

One episode, a three-finger pinch of 1.46 s, in three panes on one clock: the head-camera video with the readout of the glove sites, the person's hand as a 3D twin with the glove sites on it, and CyberDex in simulation.

<p align="center">
  <img src="docs/readme/pinch.gif" width="80%" alt="The recorded hand as a 3D twin and CyberDex replaying the same pinch in simulation">
</p>

<p align="center"><sub>The recorded hand as a 3D twin (left) and CyberDex replaying the same motion in simulation (right), first with the hand model's friction and then with the fitted one.</sub></p>

Below the panes, the screen compares glove contact with simulated contact for each site, splits the gap into its three hops (recording to twin, twin to CyberDex, CyberDex to the object), and lists the gates the run passed.

<p align="center">
  <img src="docs/readme/pinch-model.jpg" width="49%" alt="Pinch with the hand model's friction of 0.3: contact agreement 0.79, the piece is not lifted">
  <img src="docs/readme/pinch-fitted.jpg" width="49%" alt="Pinch with the fitted friction of 0.7: contact agreement 0.98, the piece is carried and placed">
</p>

<p align="center"><sub>Left: fingertip friction 0.3, the hand model's value. The pads touch on time, and the piece is left behind. Right: friction 0.7, fitted. The piece is carried and placed.</sub></p>

What the run found:

- The pads touch the piece when the glove says they do, within 10 ms, and the grasp holds while the hand is still.
- With the hand model's friction of 0.3, the piece is left behind once the hand moves. Contact agreement is 0.79. **The pipeline files this run as a failure**, with the gates it passed and the ones it did not.
- **Friction fit.** The reference is replayed over a grid of fingertip friction and object mass, from 9 starts each: 900 rollouts, about 40 s on a CPU. At the assumed mass of 50 g, friction 0.3 carries the piece from 0 of 9 starts and 0.7 carries it from 6 of 9.

> **Limits**
> - No policy was trained for the pinch. What plays is the retargeted reference followed by joint servos in CPU MuJoCo.
> - The fit is a fit in simulation to this one recording. The value 0.7 is a lower bound at the assumed mass, not a measured friction of the CyberDex pads. Friction and mass trade off against each other, and this recording cannot tell them apart.
> - The hand twin is the recorded hand pose played back. It is not simulated and shows no force.

#### Plate slide: the same method on an object

A pilot of the Pinch method on an object. A person slides a plate on a table for 26 s. In 41 frames the plate coasts with no glove near it. The friction fitted to those frames is 0.30.

![Plate slide: the head camera, the tracked plate, the glove signal of each hand, and the fit replayed in MuJoCo](docs/readme/slide.jpg)

The fit is then replayed in MuJoCo with the plate alone. The simulated plate is nearest the 21 samples used for the fit at 0.30 and nearest the 20 held out at 0.28.

> **Limits**
> - **The simulated plate does not stay on its table.** While it slides it is off the table in 93 of 100 steps.
> - A plate slows the same at any mass, so this recording cannot find the mass, which stays a prior.

#### Objects: ten interactive scenes and a ledger of every value

**Bench** holds ten interactive CyberDex scenes: pour, scoop, flask, water bottle, bread, eggplant, lunch box, spatula, plate and keys. Drag an object to lift and carry it. Release it to let it fall. Each scene offers its objects and its full simulation as downloads.

<p align="center">
  <img src="docs/readme/objects.gif" width="100%" alt="Four bench scenes: water poured into a tray, a slice of bread folded, a lunch box lid lifted, a bottle cap turned">
</p>

<p align="center"><sub>Four of the ten bench scenes: fluid, a deformable slice, a lid, a cap. Rigid bodies are stepped in the browser by MuJoCo WebAssembly.</sub></p>

The **Parameters** tab is the ledger. It lists every value of a scene's run with where it comes from (fit, measured, derived, prior or numerical), its confidence and its evidence.

![The parameter ledger of the bread scene: each value with its origin, confidence and evidence](docs/readme/parameters.jpg)

Of the 939 values of the ten scenes, 62 are fits and 27 are measurements, most of them shape and motion. **22 of the 23 mass values and 28 of the 29 sliding-friction values are priors.** The ledger says so on purpose: it shows exactly which numbers a recording has to pin down next.

**Salon** holds six things of the Christmas room close up: a lighter, a Santa jar, a gift box, a snowman, a sofa and a tree. Take, pinch or stroke them.

<p align="center">
  <img src="docs/readme/salon.gif" width="60%" alt="A CyberDex hand strokes and then pinches a plush snowman">
</p>

> **Limits**
> - On the bench the grip is assisted. It does not measure force closure and does not show an autonomous policy.
> - In the Salon a small rigid-body solver in the page moves the object, not MuJoCo, and no force is measured.

#### Diag: material probes

Ten recorded probes in which one CyberDex hand touches rigid and soft matter: a friction strip across three materials, soft blocks pressed and released, a carton flap, a pinch that is loosened until the object slides, and a foam slice that is bent and pinched.

![Diag: the index fingertip dragged over three materials, with contact forces and friction cones](docs/readme/diag.jpg)

Every probe ends with checks that compare the simulation with a number known before the run: the friction coefficient read back from the contact forces, the weight of an object against the forces that carry it, the stiffness of a soft block against Young's modulus × area / height. The tests fail if any check in the committed recordings did not pass.

> **Limits**
> - A passing check shows that the simulation is consistent with the numbers it was given. It does not show that it matches a real object.
> - The material values are typical handbook values, not measurements on our objects.

**Screens:** Pinch `/pinch` ([live](https://cyberorigin2077.github.io/CyberStudio/pinch/)) · Friction fit `/fit` ([live](https://cyberorigin2077.github.io/CyberStudio/fit/)) · Plate slide `/slide` ([live](https://cyberorigin2077.github.io/CyberStudio/slide/)) · Objects `/physics/recordings` ([live](https://cyberorigin2077.github.io/CyberStudio/physics/recordings/)) · Diag `/physics` ([live](https://cyberorigin2077.github.io/CyberStudio/physics/))<br>
**Code:** [`tools/pipeline/simenv.py`](CyberStudioAgent/tools/pipeline/simenv.py), [`twin.py`](CyberStudioAgent/tools/pipeline/twin.py) and [`identify.py`](CyberStudioAgent/tools/pipeline/identify.py) for the pinch and its fit; [`tools/physics/`](CyberStudioAgent/tools/physics/) for the probes, the materials, the hand model and the plate study; [`cyberstudio/web/assets/physics/live/`](CyberStudioAgent/cyberstudio/web/assets/physics/live/) for the interactive scenes

### 03 · CyberMimic

*Learn a policy for each step.*

CyberMimic takes the 22 steps of the recording as references for two CyberDex hands and learns one policy per step. It has three views: Hands, Chain and Whole body.

#### Hands: 22 steps, one policy each

Each step plays in a 3D room that can be turned, with the policy that was trained for it, how long the training took, and its training curve.

<p align="center">
  <img src="docs/readme/hands.gif" width="49%" alt="Two CyberDex hands take a small tree out of a gift box, seen from above">
  <img src="docs/readme/mimic-hands.jpg" width="49%" alt="The Hands view: the list of 22 steps, the 3D room, and the training curve of the selected step">
</p>

| | |
|---|---|
| Steps with a trained policy | **20 of 22.** Lighting the candles and aiming the glue gun have none. For those two the screen plays the planned motion and says so |
| How they passed | 15 passed the automatic check. 5 stayed over its 10 mm limit, were passed by a person, and were reviewed again by an agent from recording and replay |
| Training time | One GPU per step: 8 minutes for the fastest, 29 for the median, 7.7 hours for the longest (the wine bottle, which took four runs) |

<details>
<summary><b>All 22 steps</b></summary>

| # | Step | Policy | Passed |
|---|---|---|---|
| 1 | Pick up the phone | yes | automatic check |
| 2 | Light the candles | none yet | |
| 3 | Move the chair | yes | automatic check |
| 4 | Carry the box | yes | automatic check |
| 5 | Glue gun on | yes | automatic check |
| 6 | Pull the box closer | yes | automatic check |
| 7 | Open the lid | yes | automatic check |
| 8 | Take out the base | yes | automatic check |
| 9 | Take out the tree | yes | by a person |
| 10 | Take out the topper | yes | automatic check |
| 11 | Set the box aside | yes | automatic check |
| 12 | Glue the tree | yes | automatic check |
| 13 | Fit the topper | yes | by a person |
| 14 | Aim at the base | none yet | |
| 15 | Join tree and base | yes | by a person |
| 16 | Bring the box back | yes | automatic check |
| 17 | Put the tree in | yes | automatic check |
| 18 | Close the lid | yes | automatic check |
| 19 | Move the full box | yes | automatic check |
| 20 | Pass the wine bottle | yes | by a person |
| 21 | Put the lighter back | yes | by a person |
| 22 | Glue gun off | yes | automatic check |

</details>

#### Chain: the person and the hands on one clock

The 22 steps in the order of the recording. The person is on the left, CyberDex driven by the trained policy is on the right, both on one clock. Below them the screen plots how far the object is from its path against the 10 mm limit, how each policy passed, and which steps run on into the next without a reset.

![The Chain view: the recorded person, CyberDex in simulation, the 22 steps, and the object error against the 10 mm limit](docs/readme/mimic-chain.jpg)

**The recording does not run through in one go.** 7 of the 21 joins between steps hold without a reset. The longest run without a reset is steps 3 to 7. A joined run is also less exact than a single step: the object was up to 17.9 mm off in steps 3 to 7, 49.1 mm in steps 17 to 19, and 37.6 mm in steps 21 to 22.

#### Whole body: a planned control, not a policy

Four whole-body tasks in the same 3D room: light three candles, pull out the chair, carry boxes, pour two glasses.

<p align="center">
  <img src="docs/readme/body.gif" width="70%" alt="A humanoid robot takes both armrests of a chair and pulls it back from a table">
</p>

> **Limits, for all three views**
> - The policies were trained outside this repository, one per step. **The weights are not here**, so nothing can be trained or run again from this repository yet.
> - What plays is one recorded run per policy in physics simulation: two CyberDex hands without arms, with assumed masses and friction. The simulation runs at half the person's speed and is shown at the person's speed.
> - The four whole-body tasks are a control found by search and played back in physics. No policy drives them.
> - The room is scenery. Only the hands, or the robot, and what they handle come from a simulation.

**Screens:** Hands `/mimic` ([live](https://cyberorigin2077.github.io/CyberStudio/mimic/)) · Whole body `/mimic#body` ([live](https://cyberorigin2077.github.io/CyberStudio/mimic/#body)) · Chain `/measure` ([live](https://cyberorigin2077.github.io/CyberStudio/measure/))

#### The training code

[`CyberMimic/`](CyberMimic/) is the physics training and evaluation code. It runs on Linux with an NVIDIA GPU, on [mjlab](https://github.com/mujocolab/mjlab) and [MuJoCo Warp](https://github.com/google-deepmind/mujoco_warp).

| Task family | What it trains |
|---|---|
| `Dex-Track-*` | Two CyberDex hands tracking a reference: cut the tape of a carton, put the knife down, open the four flaps |
| `Dex-Ego-Spray` | One CyberDex hand following a person's recorded hand on a spray bottle |
| `Dex-Lunchbox-*`, `Dex-Unbox-*` | Lift, carry, place and unbox tasks |
| `hand1-reorient`, `hand2-reorient`, `hand2-pen-spin` | In-hand cube reorientation and pen spinning, from the upstream project |

The laptop package does not launch training. `cyberstudio plan <skill>` prints the exact commands, and `cyberstudio ingest-eval` reads the evaluator's output back in and files it next to the skill with its evidence level. Details are in [`CyberMimic/README.md`](CyberMimic/README.md).

### 04 · CyberMemory

*Keep what was learned.*

CyberMemory keeps two kinds of things from the runs.

- **Experience.** Procedures, each written as: when it applies, what the agent checks, what it changes, when it accepts, with an example before and after. There are three: make a trainable motion, fix a step that will not train, and go from hands to the whole body.
- **Chain of thought.** The decisions that led from the recording to the 22 trained steps, and the rules that came out of them.

![CyberMemory: a procedure with its findings, each with what the agent checks, changes and accepts](docs/readme/memory.jpg)

An example of what is kept: *cut where the object rests.* A long recording is cut into steps for training. If a cut begins with the object in the air, the object falls at once and the step cannot be learned. Cutting from rest to rest took that step from 0% to 100% success.

A deposit is a file with a schema (`cyberstudio.memory.skill/v1`, `cyberstudio.memory.chain/v1`). One that does not validate is listed as a problem and is not returned as memory.

> **Limits**
> - The procedures are written the way CyberMemory is meant to work. **The corrections behind them came from people** while the project ran.
> - Every rule rests on one recording so far.

**Screens:** CyberMemory `/memory` ([live](https://cyberorigin2077.github.io/CyberStudio/memory/))<br>
**Code:** [`cyberstudio/cybermemory.py`](CyberStudioAgent/cyberstudio/cybermemory.py), [`cyberstudio/memory/`](CyberStudioAgent/cyberstudio/memory/)

### 05 · Deploy

*Not built.*

Deployment on the real CyberDex hand is the last step of the flow. It is not built, and the screens draw it as a placeholder. Nothing in this repository ran on a real hand.

## For agents

`cyberstudio` gives an AI agent two Virtual CyberDex hands, a skill hub, a practice loop, a report it can hand back to you, certificates anyone can re-run, a stage-level arena, and one physics level where a policy of its own moves a hand in a contact simulation. It is one Python package with no third-party dependencies. Only the physics level needs `numpy` and `mujoco`.

<p align="center">
  <img src="docs/readme/bench.gif" width="49%" alt="Two CyberDex hands open a carton and assemble a small tree on a cutting mat">
  <img src="docs/readme/workspace.jpg" width="49%" alt="The workspace page: chat on the left, the 3D hands in the middle, the practice panel on the right">
</p>

### Connect an agent

| Route | How |
|---|---|
| Claude desktop app | `cyberstudio connect claude`, or double-click the `.mcpb` bundle |
| ChatGPT desktop app and Codex | `cyberstudio connect chatgpt` |
| Claude Code | `cyberstudio connect claude-code`, or install the plugin |
| Gemini CLI | `gemini extensions link <path>/CyberStudioAgent` |
| Any MCP client | `cyberstudio mcp` over stdio, or `http://127.0.0.1:8791/mcp` while `cyberstudio run` is up |

The `/mcp` address has no password. On `127.0.0.1` only programs on your machine reach it. Do not expose it on a public address.

### The physics level

*A policy of your own, in contact physics.*

`cyberstudio play` takes the pinch of the [Pinch view](#pinch-the-measure-of-the-module), the same recording on the same simulated CyberDex hand, and lets a policy of your own correct it. At each of 333 control steps the policy sees 18 numbers and adds a value between -1 and 1 to each of the 27 joint targets. The simulation is MuJoCo on the processor of your machine. No GPU, no training.

![The level: the score grid on the left, one rollout in 3D with its contact forces over time, and the policy on the right](docs/readme/play.jpg)

```bash
pip install numpy mujoco                     # the only two packages the level needs
cyberstudio play                             # the level: what a policy sees, what it moves, how it is scored
cyberstudio play search                      # a first policy by random search, written to policy.json
cyberstudio play run policy.json             # score it: 63 rollouts, a certificate, and where each one failed
cyberstudio run --open                       # then open /play to watch any rollout
```

- **The score is a grid.** Seven fingertip frictions, from 0.8 down to 0.1, by nine starts of the piece 2 mm apart: 63 cells. A cell counts when the piece is lifted, stays within 30 mm of the recorded path and does not turn more than 30° in the fingers while it is carried, and is set down within 40 mm. The reference with nothing added holds 6 cells and none at the hand model's friction of 0.3.
- **A policy is data or code.** As data it is a `cyberstudio.policy/v1` document (a schedule, a linear map, a small network, or a sum of these). It is read and never executed, so an agent, the page and the board all accept it. As code it is a Python file with `def policy(observation)`, which only the command line runs.
- **A score can be checked.** Each run writes a certificate with the policy, the level's hash and every cell. `cyberstudio verify <certificate>` plays it again and compares.
- **An agent has the same level** as six MCP tools, and gets back one line per failed cell, so it can read what went wrong and write the next policy.
- **One public board, not open yet.** The package can judge a level in one place: an entry is an issue, a workflow plays it on trials drawn from a secret, and `cyberstudio play submit policy.json --public` sends one. It was run end to end in a private repository only. How it works is in the [package README](CyberStudioAgent/README.md#the-public-board).

> **Limits**
> - One recording of one person and one object, in simulation. A policy that scores well has learned this grasp, not grasping.
> - The mass and friction of the piece are assumed, and the servo gains of the hand are placeholders.
> - The starts are public, so a policy can be tuned to them. The board you score on is local, and the public one is not open yet.
> - The same policy gives the same result every time on one machine. Whether two machines agree to the last cell has not been checked, so a certificate records what it was made with.
> - The numbers above were measured on the machine that built the level. In our own short searches nothing passed at friction 0.15 or below. Whether a policy exists there is an open question.

### Practice: Assembling Christmas

Two hands turn a sealed carton into a standing Christmas tree in 12 stages without a reset, using 7 policies.

| Group | Stages | Policies |
|---|---|---|
| Unbox | 01 Grab knife · 02 Cut tape · 03 Stow knife · 04 Open box · 05 Pour parts · 06 Push box | `cut-tape`, `open-box`, `lift-box`, `pour-parts`, `tidy-up` |
| Glue | 07 Grab glue gun · 08 Glue base · 09 Stow glue gun | `glue-base` |
| Assemble | 10 Mount tree · 11 Press & hold · 12 Release & check | `assemble-tree` |

Each policy passes on its own. The chain breaks because a policy starts from whatever the previous one left behind. Practice shows the failure and the fix, round by round: train from the original starts, then from the actual hand-offs, then with the reference motion realigned to them, then with more training.

> **Limits**
> - **Practice runs on a surrogate**, a parametric practice model with no physics. It reproduces the structure of the hand-off problem so that the agent loop, the diagnosis, the memory and the reports can be exercised in seconds.
> - Its success rates are synthetic.

### Certificates anyone can re-run

Every practice writes `eval_cert.json` with the backend, the evidence level, the seed, the settings, a hash of the practice model and skill definitions, and a hash of the result. `cyberstudio verify` re-runs the practice and fails if the result differs or if a number printed on the certificate was edited.

A certificate also names the skill author and version, which `verify` checks against the skill package, and the agent that directed the run, which is declared and not checked.

### Arena

Each of the seven policies and the full chain has its own board. The environment recomputes every score from the entry's settings, with a seed nobody picks, and refuses identical settings a second time. Practice-model scores and physics evaluations are never ranked together.

![The arena: the board of the full chain, the form to enter, and the rules](docs/readme/arena.jpg)

Season 0 runs on the practice model and carries no ranking weight. It exists to test the mechanics. The physics board is empty. Rules, the entry format and the known limits are in [`docs/ARENA.md`](docs/ARENA.md).

### Teacher replay

`cut-tape`, `open-box` and the first part of the chain carry a recorded reference from CyberMimic. The page draws only what was recorded: the carton, its four flaps, the 32 tape cells, the knife, the wrist frames, and the fingertips coloured by contact.

![Teacher replay: a knife cutting the tape of a carton, with the recorded object state and contact flags](docs/readme/replay.jpg)

> **Limits**
> - These are states recorded from a scripted or teacher controller in a physics simulation. It is not a trained policy.
> - Stages 05 to 12 have no recorded reference yet.

### Skill packages

A skill is a folder with a manifest. CyberHub is a folder of such folders. The bundled hub holds nine: the task, its seven policies, and `spray-bottle`. A package says which evidence levels it can back, and the validator enforces it. The format is in [`docs/SKILL_PACKAGE.md`](docs/SKILL_PACKAGE.md).

### Tools and commands

<details>
<summary><b>The 21 MCP tools</b></summary>

| Tool | What it does |
|---|---|
| `adopt_body` | Create or switch to a named body |
| `get_body_status` | Joint angles for both hands, simulated tactile state, practice history, budget used |
| `move_hand` | Drive `left`, `right` or `both` hands to a preset pose or 23 custom joint angles |
| `play_stage` | Replay one stage, one group or the whole chain |
| `list_cyberhub_skills` | The skills in the hub, with the evidence each one can back |
| `install_skill` | Install the task or one policy into the body |
| `practice_skill` | Practice, diagnose the hand-offs, update the memory file, write the report and the certificate |
| `read_physical_memory` | Read `BODY.yaml` and `MEMORY.md` |
| `get_morning_report` | The latest report as text, with its evidence level and attachments |
| `send_morning_report` | Send that report through an optional chat channel |
| `plan_physics_training` | The CyberMimic commands that train and evaluate a skill in physics simulation |
| `submit_real_eval` | Write a local ticket. Nothing is sent anywhere |
| `open_workspace` | Start the local 3D page if it is not running and return its address |
| `get_arena` | The arena's rules, known limits, units and boards |
| `submit_to_arena` | Enter a unit with the settings the body last practiced. The environment scores them |
| `get_physics_level` | The physics level: what a policy sees and moves, the policy format, the score grid, a policy to start from, the limits |
| `run_physics_policy` | Score a policy written as data: the points, the grid, the check that failed in each cell, a certificate |
| `search_physics_policy` | A first policy by random search, returned as data to read and improve |
| `get_physics_board` | This machine's board for the level. Every entry is played again. `public` reads the public board instead |
| `submit_physics_policy` | Enter a policy on that board. With `public` it returns the link of an entry and posts nothing |
| `record_physics_clip` | One rollout as a short video file, with a still and a caption to send with it |

</details>

The handshake carries the rules for quoting a number, so a client that never loads the skill file still gets them. Each tool says whether it only reads, and none deletes anything.

<details>
<summary><b>The command line</b></summary>

```bash
cyberstudio                                  # on a terminal: the interactive session
cyberstudio practice                         # the 12-stage chain; writes a certificate
cyberstudio practice --skill glue-base       # one policy
cyberstudio practice --seed 42               # a fixed seed repeats the run exactly
cyberstudio verify <eval_cert.json>          # re-run a certificate and compare
cyberstudio play [run|search|clip|board|submit]   # the physics level: a policy of your own, in CPU simulation
cyberstudio attributes [cell|matrix]         # hand attributes: named ways to take an object, tried in CPU simulation
cyberstudio report                           # the latest report as text
cyberstudio skill list | info <id> | validate
cyberstudio plan cut-tape                    # commands for physics training with CyberMimic
cyberstudio ingest-eval --skill cut-tape --log eval.log --checkpoint <name>
cyberstudio arena rules | board | submit | verify | add
cyberstudio connect [app]                    # add this copy to Claude, ChatGPT or Claude Code
cyberstudio doctor                           # check this machine; read-only
```

</details>

Everything else about this part (the interactive session, the files of a body, sharing a clip, the static copy, the packages) is in [`CyberStudioAgent/README.md`](CyberStudioAgent/README.md). How the parts fit together is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Evidence levels

Every number and every motion in CyberStudio carries one of these labels. A weaker level is never reported as a stronger one, and a demonstration's success is never reported as a policy's success.

| Level | Meaning | Available today |
|---|---|---|
| `keyframe_preview` | Scripted keyframes for illustration. No physics | The hands in the agent workspace |
| `surrogate` | A parametric practice model. No physics. Its numbers are synthetic | The 8 skills of the Assembling Christmas chain |
| `kinematic_reference` | A person's recorded motion moved onto the robot hand. No physics: nothing has checked that the object follows | `spray-bottle` |
| `teacher_replay` | States recorded from a scripted or teacher controller in a physics simulation. Not a trained policy | `cut-tape`, `open-box`, stages 02 to 04 of the chain, the pinch, and the material probes |
| `physics_rollout` | A policy anyone supplies, or a scripted grasp, run in a CPU physics simulation and re-run by whoever checks it | The level `pinch` of `cyberstudio play`, and the matrix of `cyberstudio attributes` |
| `policy_evaluation` | A trained policy run on its own in a physics simulation | The path exists (`plan`, `ingest-eval`), and no result is checked in through it. The screens of the flow show recorded runs of 20 policies that were trained outside this repository |
| `real_hardware` | Measured on a physical robot | None |

## Where it stands, and what comes next

These are the numbers the project measures itself by. They are the baseline. Each of them points at the work that moves it.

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

### What comes next

| When | What | Why |
|---|---|---|
| Next | **Make the trained steps re-runnable** | Publish the weights and the evaluation for the 20 policies, so that anyone can run them and file the result as `policy_evaluation`. This also puts the first entries on the arena's physics board |
| Next | **Close the two open steps** | Lighting the candles and aiming the glue gun have no policy yet |
| Next | **Lengthen the chain** | Move the joins that hold from 7 of 21 toward the whole recording in one go |
| Then | **More parameters from recordings** | A recorded lift constrains an object's mass together with the fingertip friction. The ledger shows which values are still priors |
| Then | **A second recording** | It tests whether what CyberMemory keeps from the first one reduces the corrections a person has to make |
| Then | **Training launched by the agent** | With the fitted parameters fed back into it, the loop between CyberPhysics and CyberMimic closes without a person in between |
| Later | Calibrated glove readings | Contact becomes force |
| Later | The first step on a real CyberDex hand | Deploy |
| Later | A hosted arena with held-back seeds | The first season that counts, on physics evidence only |

The longer plan is in [`MILESTONES.md`](MILESTONES.md).

### What works today and what is not built

| Works today | Not built yet |
|---|---|
| The flow on one real recording, from CyberData to CyberMemory, as screens and as a static copy | More than one recording; the weights in this repository; a real hand |
| One-command workspace, command line and MCP server | Launching physics training from the workspace |
| Agent plugin for Claude Code, Codex and Gemini CLI (install and server start checked) | A full model session in each client; Windows and Linux |
| Skill packages loaded from a file registry, with validation | Running a trained policy in the browser or on the laptop |
| Practice certificates that anyone can re-run and check | Cloud training backend |
| One physics level that runs a policy of your own on a laptop processor, with a replay page and certificates | More levels; the public board opened, with entries from outside the team; a check that two machines agree |
| Arena skeleton: a board per policy and for the chain, scored by the environment | Physics entries, contact-level rules, a hosted arena with held-back seeds |
| Teacher replay drawn from recorded simulation states | Teacher references for stages 05 to 12 |
| Interactive physics scenes with a ledger of every parameter and its origin | Material values measured on real objects; probes driven by a policy |

## Repository layout

```text
CyberStudio/
├── CyberStudioAgent/            the laptop package: screens, command line, MCP server (Python standard library only)
│   ├── cyberstudio/             the package
│   │   ├── web/                 every screen, and the recordings and 3D assets they draw
│   │   ├── hub/                 CyberHub: the bundled skill packages
│   │   ├── memory/              CyberMemory deposits: procedures and chains
│   │   ├── backends/            practice backends: surrogate, and the plan for CyberMimic
│   │   ├── play/                the physics level: its model, the rollout, policies, certificates, the boards
│   │   └── seasons/             arena seasons and their baseline entries
│   ├── tools/pipeline/          from a recording to the files the screens read (needs numpy, scipy, mujoco)
│   ├── tools/physics/           the material probes, the hand model, the plate study
│   ├── packaging/               the installer, the desktop bundle, the static copy
│   └── tests/                   unit, browser, package and static-copy suites
├── CyberMimic/                  physics training and evaluation (Linux, NVIDIA GPU)
├── docs/                        architecture, skill package format, arena, and the pictures of this page
├── MILESTONES.md                the plan
├── LICENSE                      Apache-2.0, for code and the CyberDex hand model
├── LICENSE-DATA                 CC BY 4.0, for data, media and documentation
└── NOTICE                       what each licence covers, what is not licensed, and third-party material
```

## Tests

```bash
cd CyberStudioAgent
python3 -m unittest discover -s tests        # about 260 tests, about 15 seconds; about two minutes where numpy and mujoco are installed and the physics level is played too
CYBERSTUDIO_HOME=$(mktemp -d) cyberstudio run --port 8791 &
node tests/e2e_ui.js                         # 174 browser checks; needs Chrome and Node 22+
python3 packaging/build.py && python3 tests/e2e_package.py   # 65 checks: install the built packages into an empty home and exercise them
python3 packaging/pages.py --base /CyberStudio --serve 8800 &
node tests/e2e_pages.js                      # 70 browser checks on the static copy
```

The unit suite covers the hub, practice, certificates, the arena, the plugin, MCP over stdio and HTTP, `connect`, packaging, the static copy, the command-line session, the physics recordings, the physics level and its public board, the memory deposits and an English-only guard. The browser run practices, records a clip and submits an arena entry, so point it at a throwaway home as above.

## Hardware notes

- **CyberDex** has 23 degrees of freedom per hand: 21 finger joints and a 2-DoF wrist, `J0` to `J22`. The physics model replaces the wrist with a 6-DoF floating base, so references carry 27 values per hand.
- **CyberGlove** has 11 channels per hand at 200 Hz. Its readings are signed 24-bit raw contact-related observations, never calibrated forces. Tactile values shown in the workspace are simulated.

## License

CyberStudio is open source, so that others can build on it.

| What | Licence |
|---|---|
| Code, and the CyberDex hand model | [Apache License 2.0](LICENSE) |
| Data, media and documentation | [Creative Commons Attribution 4.0](LICENSE-DATA) |

Three things in the repository are **not** covered yet, and no licence is granted for them: the video and pictures that show the recorded person, the recorded body surface, and the Christmas room models. They are here so that the screens work. The names and logos of CyberOrigin, CyberStudio and CyberDex are not licensed either. Third-party code and models keep their own licences. The full list, with paths, is in [`NOTICE`](NOTICE).

## Acknowledgments

CyberStudio builds on the work of others: [MuJoCo](https://github.com/google-deepmind/mujoco), [MuJoCo Warp](https://github.com/google-deepmind/mujoco_warp) and [mjlab](https://github.com/mujocolab/mjlab) for simulation, [three.js](https://threejs.org) for the 3D screens, [SuperMimic](https://supermimic.github.io/) and the projects credited in [`CyberMimic/README.md`](CyberMimic/README.md#acknowledgments) for the training code, the Apollo robot model and the Wuji hand models for the whole-body tasks, [Poly Haven](https://polyhaven.com) for the table texture, and the Inter and JetBrains Mono typefaces.
