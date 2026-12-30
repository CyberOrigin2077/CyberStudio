# CyberStudio in depth

This is the long form of the [README](../README.md): every module, every screen and every number of the run so far, with the evidence behind each. The [manual](https://cyberorigin2077.github.io/CyberStudio/manual/) is built from this text, so the two cannot drift apart. Read the manual for one page at a time, and this file to search everything at once.

<details>
<summary><b>Contents</b></summary>

- [One challenge, three ways](#one-challenge-three-ways): the shortest way in, on the web, on your machine and with an agent
- [The pipeline](#the-pipeline): what each module is for
  - [01 · CyberData](#01--cyberdata) · [02 · CyberScribe](#02--cyberscribe) · [03 · The learning loop](#03--the-learning-loop) ([CyberPhysics](#cyberphysics), [CyberMimic](#cybermimic)) · [04 · CyberMemory](#04--cybermemory) · [05 · Deploy](#05--deploy)
- [The run so far](#the-run-so-far): one recording, in numbers
- [Milestones](#milestones): [shipped](#shipped) · [next, then, later](#next-then-later)
- [What you can do today](#what-you-can-do-today)
- [Quick start](#quick-start): [look](#1-look-without-installing-anything) · [run](#2-run-it-on-a-laptop) · [connect an agent](#3-connect-an-agent) · [play the physics level](#4-play-the-physics-level) · [read the hand attributes](#5-read-the-hand-attributes)
- [The modules in depth](#the-modules-in-depth)
  - [CyberData](#cyberdata-the-recording-and-its-room): the recording and its room
  - [CyberScribe](#cyberscribe-annotate-cut-by-touch-move-onto-cyberdex): annotate, cut by touch, move onto CyberDex
  - [CyberPhysics](#cyberphysics-learn-the-physical-parameters): [Pinch](#pinch-the-measure-of-the-module) · [Friction fit](#friction-fit-one-parameter-from-one-recording) · [Play](#play-the-physics-level) · [Plate slide](#plate-slide-the-same-method-on-an-object) · [Objects](#objects-ten-interactive-scenes-and-a-ledger-of-every-value) · [Attributes](#attributes-which-ways-of-taking-an-object-work) · [In-hand](#in-hand-four-moves-from-63-bytes-each) · [Diag](#diag-material-probes)
  - [CyberMimic](#cybermimic-learn-a-policy-for-each-step): [Hands](#hands-22-steps-one-policy-each) · [Chain](#chain-the-person-and-the-hands-on-one-clock) · [Whole body](#whole-body-a-planned-control-not-a-policy) · [the training code](#the-training-code)
  - [CyberMemory](#cybermemory-keep-what-was-learned): what the runs left behind
  - [Deploy](#deploy-the-step-everything-is-built-for): the last step, not built yet
- [For agents](#for-agents): [connect](#connect-an-agent) · [a body](#a-body-is-a-folder) · [practice](#practice-assembling-christmas) · [certificates](#certificates-anyone-can-re-run) · [arena](#arena) · [teacher replay](#teacher-replay) · [skill packages](#skill-packages) · [the physics level, for an agent](#the-physics-level-for-an-agent) · [sharing](#sharing-a-result) · [tools and commands](#tools-and-commands)
- [Evidence levels](#evidence-levels)
- [What works today, and what does not](#what-works-today-and-what-does-not)
- [Under the hood](#under-the-hood): [how the parts fit](#how-the-parts-fit) · [data contracts](#data-contracts) · [repository layout](#repository-layout)
- [Tests](#tests) · [Hardware notes](#hardware-notes) · [Questions people ask](#questions-people-ask) · [License](../README.md#license) · [Acknowledgments](../README.md#acknowledgments)

</details>

## One challenge, three ways

The shortest way in is one challenge, `pinch-2-1`: one simulated CyberDex hand, one piece, and a 40 mm circle the piece has to end in. The web page, a local install and an agent over MCP open the same challenge: the same conditions, the same scoring, and the same two grips that ship with it. `reference` fails it and `random-search` passes it.

**1. On the web, nothing to install.** Open **https://cyberorigin2077.github.io/CyberStudio/try/?c=pinch-2-1**. The page replays the recorded simulation of both grips. For the one that fails it names the first check that fails and stands on that moment. It simulates nothing in your browser.

**2. On your machine.** Python 3.11 or newer, a laptop processor, no GPU. The package alone runs on Python 3.9. The simulation uses MuJoCo 4.2.0, which is built for Python 3.11 and newer.

```bash
git clone https://github.com/CyberOrigin2077/CyberStudio.git
cd CyberStudio
pip install "./CyberAgent[physics]"                          # the package, with numpy and mujoco for the simulation
cyberstudio doctor                                           # checks this machine and says what is missing; read-only
cyberstudio play explain reference --challenge pinch-2-1     # why the reference fails, and at which step
cyberstudio play pack reference --challenge pinch-2-1        # the failing run as a package: 63 simulations
cyberstudio play pack random-search --challenge pinch-2-1    # the passing run as a package
cyberstudio verify pinch-2-1.de9e9295dd75.challenge.zip      # play it again and compare: it fails the same way
cyberstudio verify pinch-2-1.9ed3b8933ebc.challenge.zip      # play it again and compare: it passes the same way
cyberstudio run --open                                       # the app; the challenge is at http://127.0.0.1:8791/try?c=pinch-2-1
```

A package is a `.challenge.zip` of five JSON documents: the conditions, the policy as data, the score on the whole grid, the explanation, and a manifest with the software it was made with and the hash of every file. It holds no code and nothing in it is executed. `play pack` writes it into the folder you are in and sends it nowhere. Whoever you hand it to runs the same `cyberstudio verify` line and reads `reproduced`, `differs`, `not_checked` or `refused`, with the reason in words. A result is repeatable on one MuJoCo release, so a package names the release it was made with and is checked on the same one.

**3. With an agent.** The MCP server is early access; what was checked in each client is under [Connect an agent](#connect-an-agent).

```bash
cyberstudio connect claude-code           # add the server to Claude Code; --remove takes it out again
cyberstudio connect claude-code --check   # how far Claude Code is from running a task here
```

Then say to the agent: *"Use CyberStudio: improve pinch-2-1 with a budget of 300 simulations, then tell me how it ended."* The task runs inside that budget and ends by itself. What the agent gets back holds the score before and after, the first check that still fails for each version, and a link that opens the same trial on the page from step 2. A version that is no better is never kept in place of the one you had.

**If a step fails**

| You see | Do this |
|---|---|
| `cyberstudio: command not found` | The install went to a Python whose scripts are not on your `PATH`. `python3 -m cyberstudio doctor` runs the same program |
| A line that says `numpy` and `mujoco` are missing | The line gives the install command for the Python that runs CyberStudio, and so does `cyberstudio doctor`. `play explain` on the two grips that ship, and reading a package with `cyberstudio verify`, need neither |
| `pip` stops while building `mujoco` (`MUJOCO_PATH environment variable is not set`) | This Python is older than 3.11. MuJoCo 4.2.0 has no build for it, so `pip` tried to compile one. Make an environment with Python 3.11 or newer and run the same `pip install` line there |
| `Port 8791 is already in use` | `cyberstudio run --port 8800 --open`. `cyberstudio doctor` says what holds the port |
| `cyberstudio verify` says `differs` | The numbers played here do not match the package. The reply says whether the software differs on the two sides. Another MuJoCo release can resolve a contact differently: the reply names both releases and the command that installs the one the package was made with. The runs that ship were recorded with MuJoCo 4.2.0, and `cyberstudio doctor` warns when this machine has another release |
| `cyberstudio verify` says the package could not be checked here | The MuJoCo release on this machine did not play the level. An older release cannot read its model. The reply gives the command that installs the release the package was made with |
| `cyberstudio verify` says `refused` | The file is not a package, a document is missing or was edited, the policy is code, or it was made for another version of the level. The reply says which |

What each word on these screens means (recorded simulation, simulated just now, practice model, keyframe preview, measured on a real hand) is under [Evidence levels](#evidence-levels).

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## The pipeline

The screen above is the first one CyberStudio opens. Read it from left to right. A recording of a person comes in at **CyberData**. **CyberScribe** turns it into steps a hand can follow. The **learning loop** in the middle works out the physics and the policies, side by side. **CyberMemory** keeps what was learned. **Deploy** is where it reaches a real hand.

Three things on it are worth a second look:

- **Each card carries one number and one dot.** The number comes from the run so far. The dot says how that run stands: done, done with a caveat, failed, or no result yet. Today two modules are done, three are done with a caveat, and one has no result.
- **The middle is a loop, and physics comes first.** CyberPhysics hands CyberMimic the friction it fitted. CyberMimic hands back 20 policies, and where they fail.
- **The dashed line turns the flow into a circle.** What CyberMemory keeps comes back to the next annotation.

Each module is there because the one after it cannot do its work without it. This is what each one is for.

### 01 · CyberData

**One recording, followed all the way.**

A hand learns a task from the way a person does it, so the first thing that has to hold is the record of the person. CyberData files each recording under the scene people work in, keeps its five streams (head camera, body, hands, touch and labels) on one clock, and rebuilds the room as a 3D twin. Every later module points back at a frame of this recording, so a number further down the flow can be traced to something a person did. The library goes for depth before breadth: one session goes through every module before a second one is added, so that each module is tested by what the next one needs.

| Takes in | Hands on | Views | Today |
|---|---|---|---|
| Recordings of people at work | One recording filed under its scene type, five streams on one clock, and a 3D twin of its room | Library · Scene | 1 recording followed through the flow, of 6 scene types |

**Without it,** a result further down has nothing to be checked against. More in [CyberData, in depth](#cyberdata-the-recording-and-its-room).

### 02 · CyberScribe

**Touch decides the cut.**

A recording of four minutes is one long motion, and no policy learns that in one piece. CyberScribe turns it into steps. The glove says where a contact starts and where it ends, so a step begins and ends with a touch and does not depend on what the camera can see. Touch also finds more: 298 labelled actions with the tactile signal, against 103 from vision alone. The motion is then moved onto CyberDex. For the pinch that the physics module follows, it comes with a contact plan: which pads touch, when and where. That plan is what the learning loop is measured against.

| Takes in | Hands on | Views | Today |
|---|---|---|---|
| The recording and its tactile signal | Labels, contact events, sub-clips cut by touch, and the motion moved onto CyberDex with a contact plan | CyberScribe, with the tabs Labels and To CyberDex | 39 sub-clips cut by touch, 22 steps moved onto CyberDex |

**Without it,** the cut would follow the camera, and the hand would get a motion with no statement of where it has to touch. More in [CyberScribe, in depth](#cyberscribe-annotate-cut-by-touch-move-onto-cyberdex).

### 03 · The learning loop

CyberPhysics and CyberMimic carry the same number because they are one step, done side by side, with physics first. Two things cross between them, and the screen draws both. Down goes the fingertip friction that CyberPhysics fitted. Up come the policies that CyberMimic trained, and where they fail.

#### CyberPhysics

**Physics before policy.**

A policy trained in simulation is only as good as the simulation's physics: it learns whatever friction and mass the simulation was given. CyberPhysics asks one question of every value the simulation uses: where does it come from? It measures the simulation against one recorded grasp, fits the fingertip friction at which the replay carries the piece, keeps a ledger of 939 values with the origin of each, tries 24 named ways of taking an object on 16 objects, and probes materials against numbers known before the run. It also files its own failure. At the hand model's friction the recorded pinch does not lift its piece, and the pipeline says so.

| Takes in | Hands on | Views | Today |
|---|---|---|---|
| The motion on CyberDex, the glove signal, and the scenes with their objects | Fitted parameters for CyberMimic, a ledger of every value with its origin, and a matrix of which grasps work | Pinch · Objects · Attributes · Diag | Fingertip friction fitted from 0.3 to at least 0.7, in simulation |

**Without it,** a policy can pass in a simulation whose numbers nobody has asked about. More in [CyberPhysics, in depth](#cyberphysics-learn-the-physical-parameters).

#### CyberMimic

**One step, one policy.**

A reference is only a motion until something has shown that the object follows. CyberMimic takes the 22 steps of the recording as references for two CyberDex hands and learns one policy for each, in physics simulation. Then it puts the person and the policy on one clock, measures how far the object is from its path, and reports where one step does not run on into the next. Those failures are what goes back to CyberPhysics.

| Takes in | Hands on | Views | Today |
|---|---|---|---|
| The 22 steps as references, and the parameters CyberPhysics fitted | One policy per step, how it passed, and where the chain breaks | Hands · Whole body · Chain | 20 of 22 steps have a trained policy. 7 of the 21 joins between steps hold without a reset |

**Without it,** nothing has shown that a simulated hand can do what the person did. More in [CyberMimic, in depth](#cybermimic-learn-a-policy-for-each-step).

### 04 · CyberMemory

**What is kept comes back.**

Every run teaches something the next run should not have to learn again: where to cut, which grip to change, what to check first. CyberMemory keeps it in two forms. Experience is written as procedures an agent can follow: when it applies, what to check, what to change, when to accept. The chain keeps the decisions that led from the recording to the trained steps. Each deposit is a file with a schema, and one that does not validate is not returned as memory. So far the corrections behind the rules came from people. The test of this module is how many of them a second recording no longer needs.

| Takes in | Hands on | Views | Today |
|---|---|---|---|
| What CyberPhysics and CyberMimic found, and the corrections made on the way | Procedures and a chain of decisions that the next annotation can read | CyberMemory | 18 rules in 3 procedures, and 1 chain of decisions |

**Without it,** every correction is paid for again on the next recording. More in [CyberMemory, in depth](#cybermemory-keep-what-was-learned).

### 05 · Deploy

**Not built, and drawn that way.**

The flow ends on a real CyberDex hand, and that is what every module before it is for. The step is not built yet: the screen draws it as an empty card, and the number of steps run on a real hand is 0.

**Without it,** what was learned stays in simulation. That is where the project stands today, and this step is where it is headed.

### Two rules that run through every module

- **A number carries its evidence.** A practice-model number is never reported as physics, a simulation is never reported as a robot, and a demonstration's success is never reported as a policy's success. The [seven levels](#evidence-levels) are one table, used by every screen, command and file.
- **Anyone can run it again.** Practice runs and physics rollouts write certificates. `cyberstudio verify` plays them again and compares.

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## The run so far

One recording has gone through the flow. A person sets a Christmas table: opens a gift box, takes out a small tree, fits its topper, passes a wine bottle. Four minutes, recorded once, with a head camera, body and hand tracking, and a CyberGlove on each hand. This is what comes out at the other end.

<p align="center">
  <img src="readme/hero-chain.gif" width="100%" alt="A person joins a small tree to its base; next to it two CyberDex hands do the same step in simulation">
</p>

<p align="center"><sub>Left: the person, recorded once. Right: two CyberDex hands driven by the policy trained for this step, in simulation, on the same clock.</sub></p>

These are the numbers of that run, each with the kind of evidence behind it.

| What | Number | Evidence |
|---|---|---|
| Recording | 1, of 4 minutes, five streams on one clock | Recorded |
| Labels | 23 subtasks · 298 actions with touch, 103 from vision alone | Recorded and labelled |
| Sub-clips cut by touch | 39 | Computed from the glove signal |
| Steps moved onto two CyberDex hands | 22 | Computed, no physics |
| Steps with a trained policy | 20 of 22 | Recorded runs of policies trained outside this repository, in simulation |
| Joins between steps that hold without a reset | 7 of 21 | Simulation |
| Fingertip friction | 0.3 → at least 0.7 | A fit in simulation to one recorded grasp |
| Values in the parameter ledger | 939, of which 62 are fits and 27 measurements | Listed with their origin |
| Hand attributes | 24 ways × 16 objects = 384 cells, 128 could be tried · 834 of 2,560 trials held | CPU simulation, one machine |
| Physics level | 63 cells · the recording alone holds 6 | CPU simulation, re-run by `verify` |
| Rules kept in memory | 18, in 3 procedures | Written from the corrections of people |
| Steps run on a real CyberDex hand | 0 | None |

## Milestones

The plan has no dates. A milestone is done when its number has moved and someone else can check it.

```mermaid
flowchart LR
    S["Shipped<br/><br/>The flow on one recording<br/>The agent side<br/>Physics you can check<br/>The physics level<br/>Hand attributes"]
    N["Next<br/><br/>Policies anyone can run again<br/>The two open steps<br/>A longer chain"]
    T["Then<br/><br/>More parameters from recordings<br/>A second recording<br/>Training launched by the agent"]
    L["Later<br/><br/>Calibrated touch<br/>A real CyberDex hand<br/>A hosted arena"]
    S --> N --> T --> L
    style S stroke:#48e08e,stroke-width:2px
    style L stroke-dasharray: 5 5
```

### Shipped

In the order it was built. The last row is the newest.

| Milestone | What it put in the repository | Read on |
|---|---|---|
| **The flow on one real recording** | Five modules as screens, from CyberData to CyberMemory: the room as a 3D twin, the cut by touch into 39 sub-clips, the pinch followed touch by touch, 22 steps with the recorded runs of 20 policies, three procedures in memory. A static copy of every screen is published from this repository | [The modules in depth](#the-modules-in-depth) · [live](https://cyberorigin2077.github.io/CyberStudio/) |
| **The agent side** | One package on the Python standard library: a command line, a 3D workspace, an MCP server, 9 skill packages, practice with certificates anyone can re-run, arena season 0, and plugins for three agent clients | [For agents](#for-agents) |
| **Physics you can check** | Ten interactive scenes with a ledger of 939 values and the origin of each, ten material probes with their checks, the friction fit over 900 rollouts, and the plate study that tries the method on an object | [Objects](#objects-ten-interactive-scenes-and-a-ledger-of-every-value) · [Diag](#diag-material-probes) · [Friction fit](#friction-fit-one-parameter-from-one-recording) · [Plate slide](#plate-slide-the-same-method-on-an-object) |
| **The physics level** | The one place where a policy of your own meets contact physics: the recorded pinch on a simulated CyberDex hand, scored on 63 cells on a laptop processor, with certificates, a replay page, clips to send, a board that plays every entry again, and thirteen MCP tools for an agent. The mechanics of one public board are in the package. That board is not open yet | [Play](#play-the-physics-level) · `cyberstudio play` · [live](https://cyberorigin2077.github.io/CyberStudio/play/) |
| **Hand attributes** · newest | A matrix of 24 named ways for one CyberDex hand to take an object, each tried on 16 objects in CPU MuJoCo: close, lift 120 mm, hold one second, 20 trials per cell. A cell that cannot be tried says why. Any cell runs again on your machine from the screen or the command line | [Attributes](#attributes-which-ways-of-taking-an-object-work) · `cyberstudio attributes` · [live](https://cyberorigin2077.github.io/CyberStudio/attributes/) |

### Next, then, later

Each milestone is tied to a number, and the number is where it stands today.

| When | Milestone | The number it moves |
|---|---|---|
| Next | **Make the trained steps re-runnable.** Publish the weights and the evaluation for the 20 policies, so that anyone can run them and file the result as `policy_evaluation`. This also puts the first entries on the arena's physics board | Policies anyone can run again from this repository: 0 of 20 |
| Next | **Close the two open steps.** Lighting the candles and aiming the glue gun have no policy yet | Steps with a trained policy: 20 of 22 |
| Next | **Lengthen the chain** toward the whole recording in one go | Joins that hold without a reset: 7 of 21 |
| Then | **More parameters from recordings.** A recorded lift constrains an object's mass together with the fingertip friction | Mass and sliding-friction values that come from a recording and not from a prior: 1 of 23 · 1 of 29 |
| Then | **A second recording.** It tests whether what CyberMemory keeps from the first one reduces the corrections a person has to make | Recordings followed through the whole flow: 1 |
| Then | **Training launched by the agent,** with the fitted parameters fed back into it, so that the loop between CyberPhysics and CyberMimic closes without a person in between | Corrections that still came from a person: all of them |
| Later | **Calibrated glove readings** | Contact becomes force |
| Later | **The first step on a real CyberDex hand** | Steps run on a physical CyberDex hand: 0 |
| Later | **A hosted arena with held-back seeds** | The first season that counts, on physics evidence only |

The whole plan, with what makes each item done and how a number is allowed to move, is in [`MILESTONES.md`](../MILESTONES.md).

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## What you can do today

The repository holds three things: the flow as screens, the agent side (a command line, an MCP server with 28 tools, a practice loop, an arena, a physics level and the hand attributes), and CyberMimic, the training code. The first two run on a laptop with Python 3.9 or newer. The third needs Linux and an NVIDIA GPU.

| You want to | Start here | It needs |
|---|---|---|
| Walk the flow from the recording to memory, with every 3D scene and every download | The [live demo](https://cyberorigin2077.github.io/CyberStudio/) | A browser |
| Run the same screens yourself, plus the workspace, the arena and the MCP endpoint | [Run it on a laptop](#2-run-it-on-a-laptop) | One `pip install`, no third-party packages, no GPU |
| Give an AI agent the hands | [Connect an agent](#3-connect-an-agent) | The Claude or ChatGPT desktop app, Claude Code, Codex or Gemini CLI |
| Write a policy and score it in contact physics | [Play the physics level](#4-play-the-physics-level) | `numpy` and `mujoco`, on a laptop processor |
| Read which grasps work at all for one CyberDex hand | [Read the hand attributes](#5-read-the-hand-attributes) | Nothing to read the matrix. `numpy` and `mujoco` to run a cell again |
| Check where every simulation value comes from | [Objects](#objects-ten-interactive-scenes-and-a-ledger-of-every-value), the Parameters tab | A browser |
| Train a policy in physics | [The training code](#the-training-code) | Linux with an NVIDIA GPU |

## Quick start

### 1. Look, without installing anything

The screens of the flow are published as a static copy: **https://cyberorigin2077.github.io/CyberStudio/**

The copy has the same screens, 3D scenes, recordings and downloads as the local app. The physics level and the hand attributes are in it without their simulation: they show the rollouts and the matrix that ship, and say how to run them on your own machine. It has no workspace, no arena and no MCP endpoint, because those change files on disk.

| Start here | What you see |
|---|---|
| [One task](https://cyberorigin2077.github.io/CyberStudio/try/) | One hand, one piece, one circle: watch two recorded grips under the same conditions, then change the circle and see the same motion judged again |
| [Pipeline](https://cyberorigin2077.github.io/CyberStudio/) | The five modules and the state of the run |
| [Scene](https://cyberorigin2077.github.io/CyberStudio/scene/) | The recorded person walking through a 3D twin of the room |
| [Pinch](https://cyberorigin2077.github.io/CyberStudio/pinch/) | One grasp in three panes on one clock: video, hand twin, CyberDex in simulation |
| [Objects](https://cyberorigin2077.github.io/CyberStudio/physics/recordings/) | Ten interactive scenes, stepped in your browser |
| [Attributes](https://cyberorigin2077.github.io/CyberStudio/attributes/) | The matrix of ways to take an object |
| [Chain](https://cyberorigin2077.github.io/CyberStudio/measure/) | The person and the trained policy, step by step |
| [Manual](https://cyberorigin2077.github.io/CyberStudio/manual/) | Tutorials, a guide to each module, and a reference written from the code |

### 2. Run it on a laptop

Five minutes, no GPU. The package is Python standard library only and needs Python 3.9 or newer.

```bash
git clone https://github.com/CyberOrigin2077/CyberStudio.git
cd CyberStudio
pip install ./CyberAgent
cyberstudio init             # creates a body and prints the MCP config for your agent
cyberstudio run --open       # http://127.0.0.1:8791: the Pipeline screen; the 3D workspace is at /workspace
cyberstudio practice         # practice the 12-stage chain once and write a certificate
cyberstudio doctor           # check this machine; read-only
```

Without installing: `cd CyberAgent && python3 run.py run --open`.

The manual has tutorials, a guide to each module and a reference written from the code. It is [online](https://cyberorigin2077.github.io/CyberStudio/manual/) with the live demo. An app started from a checkout, as in the line above, serves it at `/manual/`, and every screen has a **Docs** button that opens the page about it. To build the manual on its own: `python3 docs/manual/build.py --serve 8830`.

`cyberstudio practice --seed 42` prints a report like this one. The numbers come from the practice model, and the report says so on its third line.

```text
[Adam · CyberStudio Morning Report]
Body: Virtual 2 x CyberDex v1 (23-DoF per hand), in simulation
Skill: Assembling Christmas (12 stages, no reset) (`assembling-christmas`)
Evidence: surrogate · Parametric stand-in for practice. No physics. Numbers are synthetic.
Full run, 12 stages, no reset (20,880 practice trials):
  R1 Original starts: 1/256 (0.4%)
  R2 Actual hand-offs: 28/256 (10.9%)
  R3 Hand-offs + realigned motion: 228/256 (89.1%)
  R4 More training: 232/256 (90.6%)
  Randomized start: 218/256 (85.2%)
Where it broke: Each policy passes on its own (100.0-100.0%), but `assemble-tree` drops from 100.0% to 7.5%
once it starts from what `glue-base` leaves behind. Training from actual hand-offs with a realigned
reference lifts the full chain from 0.4% to 89.1% on the same budget.
Gate: PASS · surrogate gate (practice model only; not evidence for physics or real hardware)
```

### 3. Connect an agent

```bash
cyberstudio connect          # which AI apps are on this machine; writes nothing
cyberstudio connect all      # add the server to Claude, ChatGPT and Claude Code, and say what was written
```

Each app keeps a copy of its settings file as it was, and `--remove` undoes the change. Other routes are under [Connect an agent](#connect-an-agent). The MCP server is early access: what was checked in each client, and what was not, is listed there.

### 4. Play the physics level

One part asks for two more packages: the [physics level](#play-the-physics-level), where a policy of your own moves the hand in a contact simulation.

```bash
pip install numpy mujoco           # or: pip install "./CyberAgent[physics]"
cyberstudio play                   # the level: what a policy sees, what it moves, how it is scored
cyberstudio play search            # a first policy by random search, written to policy.json
cyberstudio play run policy.json   # score it: 63 rollouts, a certificate, and where each one failed
cyberstudio verify <certificate>   # play a certificate again and compare
```

The two packages must be in the Python that runs CyberStudio. An installed copy has an environment of its own, and `cyberstudio doctor` prints the command for it.

### 5. Read the hand attributes

```bash
cyberstudio attributes                                            # the matrix that ships, as a table; needs nothing installed
cyberstudio attributes cell bottle-cap tripod.top.narrow.centre   # run one cell again here, a few seconds (needs numpy and mujoco)
cyberstudio run --open                                            # then open /attributes
```

<details>
<summary><b>As an agent plugin, with no install step</b></summary>

The folder `CyberAgent/` is also an agent plugin: one MCP server, two skill files, nothing to `pip install`. It needs `python3` (3.9 or newer) on the `PATH`.

```bash
claude plugin marketplace add /path/to/CyberStudio && claude plugin install cyberstudio@cyberstudio   # Claude Code
codex plugin marketplace add /path/to/CyberStudio && codex plugin add cyberstudio@cyberstudio         # Codex
gemini extensions link /path/to/CyberStudio/CyberAgent                                          # Gemini CLI
```

A plugin keeps its bodies in `~/.cyberstudio`, so every client on the machine sees the same ones.

</details>

<details>
<summary><b>From the installer archive, with no network</b></summary>

`python3 packaging/build.py` writes four files into `CyberAgent/dist/`: the wheel, its source distribution, a `.mcpb` bundle for the Claude desktop app, and an installer archive. Unzip the archive and run `sh install.sh`, or double-click `Install CyberStudio.command` on a Mac. It needs Python 3.9 or newer and no network. The program goes to `~/.cyberstudio/venv` and the command to `~/.local/bin/cyberstudio`. `sh install.sh --uninstall` removes both and keeps your bodies.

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

What was checked for each route, and what was not, is in [`CyberAgent/README.md`](../CyberAgent/README.md#connect-an-agent).

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## The modules in depth

All screens sit in one shell. The title bar is the process: Pipeline, then the modules in order, each marked by how the run stands there (done, done with a caveat, failed, not run). Under it, the bar of the module you are in lists its views. A badge on the right of that bar says what kind of evidence the screen shows, and the bar along the bottom keeps the key to the colours: recorded, computed here, simulation, not run.

What has gone through the flow so far is one recording of 4 minutes, in two ways: cut into 22 steps with a policy trained for each, and one three-finger pinch of 1.46 s followed touch by touch. Each module below says what it shows, and under **Limits** what it does not. Read the limits before quoting anything from a screen.

### CyberData: the recording and its room

CyberData files recordings by the scene people work in. Six scene types are listed: the festive craft table, the laboratory, the supermarket, home storage, the hotel and factory logistics. One of them, the festive craft table, holds the recording that is followed through the flow. The other five are marked as coming soon.

The recording carries five streams on one clock:

| Stream | What it is |
|---|---|
| Head camera | First-person video, 960 × 600, 30 frames a second |
| Body | 22 joints and the body surface |
| Hands | 21 landmarks on each hand |
| Touch | 2 × 11 tactile channels from two CyberGloves: five finger pads and six palm sites on each hand |
| Labels | 23 subtasks and 298 actions, and what each hand is doing |

<p align="center">
  <img src="readme/data.jpg" width="49%" alt="The CyberData library: scene types on the left, the recording and its streams on the right">
  <img src="readme/scene.gif" width="49%" alt="The recorded body walking through a 3D twin of the room">
</p>

The **Scene** view replays the recording in its room. The recorded body and hands move through a 3D twin of the room, its furniture and the eight objects the person handles, with the 23 subtasks on the timeline and the head camera beside it. For each subtask the screen says how long it lasts, how many actions it holds with touch and from vision alone, which objects move in the twin, and which step of CyberMimic it became.

> **Limits**
> - The person is recorded. The room was modelled to match the recording. It was not scanned.
> - How each object pose was obtained is not recorded, so the poses count as part of the twin and not as measured.
> - One recording, of one person, in one scene type.

**Screens:** Library `/data` ([live](https://cyberorigin2077.github.io/CyberStudio/data/)) · Scene `/scene` ([live](https://cyberorigin2077.github.io/CyberStudio/scene/))<br>
**Code:** [`cyberstudio/web/data.html`](../CyberAgent/cyberstudio/web/data.html), [`scene.html`](../CyberAgent/cyberstudio/web/scene.html), [`tools/pipeline/room.py`](../CyberAgent/tools/pipeline/room.py)

### CyberScribe: annotate, cut by touch, move onto CyberDex

CyberScribe is the annotation panel. It plays the video with the pose overlay, the labels, the 3D pose, a timeline with contact events and pressure for each hand, and the tactile map.

![CyberScribe: video with pose overlay, labels, 3D pose, the timeline with contact events, and the tactile map](readme/scribe.jpg)

- **It cuts by touch.** The recording becomes 39 sub-clips. Each one is a stretch in which one hand touches something. The glove decides where a sub-clip starts and ends, so the cut does not depend on what the camera can see. A sub-clip is named after the hand and its first frame: `L02761` is the left hand, frame 2761.
- **Touch finds more than vision does.** With the tactile signal the recording has 298 labelled actions. From vision alone it has 103. The screen shows both rows on one timeline, so the difference can be read action by action.
- **It moves the motion onto the hand.** The **To CyberDex** tab shows one sub-clip retargeted onto CyberDex, with its contact plan: which pads touch, when, and where.

The recording, its tactile signal and its labels are real. Contact events, the sub-clips and the retargeted motion were computed here.

> **Limits**
> - The glove gives contact-related readings, not calibrated forces.
> - The thresholds that turn a reading into "touching" are uncalibrated, and slip is never reported.
> - Moving a motion onto the hand is geometry. Nothing at this stage has checked that the object follows.

**Screens:** CyberScribe `/scribe` ([live](https://cyberorigin2077.github.io/CyberStudio/scribe/))<br>
**Code:** [`cyberstudio/web/scribe.html`](../CyberAgent/cyberstudio/web/scribe.html), [`tools/pipeline/annotate.py`](../CyberAgent/tools/pipeline/annotate.py), [`retarget.py`](../CyberAgent/tools/pipeline/retarget.py), [`export_web.py`](../CyberAgent/tools/pipeline/export_web.py)

One command runs the whole chain for the pinch, in about 50 s on a CPU. It needs numpy, scipy and mujoco. The app itself needs none of these: it only reads what the run writes.

```bash
cd CyberAgent/tools/pipeline
PYTHONPATH=. python run.py --ego <ego_full.mp4> --video   # load, annotate, retarget, replay, measure, fit, twin, deposit
```

### CyberPhysics: learn the physical parameters

A policy trained in simulation is only as good as the simulation's physics. CyberPhysics asks one question of every value the simulation uses: where does it come from? It answers it in four views. **Pinch** measures the simulation against one recorded grasp. **Objects** lets you handle ten scenes and lists every value behind them. **Attributes** tries named grasps on every object. **Diag** probes materials against numbers known before the run. A fifth view, **In-hand**, is about the hand and not about a value: four moves that turn a piece the hand already holds, with no feedback, in simulation. Three more pages open from the views: **Friction fit** and **Play** from Pinch, and **Plate slide** from Objects.

#### Pinch: the measure of the module

One episode, a three-finger pinch of 1.46 s, in three panes on one clock: the head-camera video with the readout of the 11 glove sites, the person's hand as a 3D twin with the glove sites on it, and CyberDex in simulation.

<p align="center">
  <img src="readme/pinch.gif" width="80%" alt="The recorded hand as a 3D twin and CyberDex replaying the same pinch in simulation">
</p>

<p align="center"><sub>The recorded hand as a 3D twin (left) and CyberDex replaying the same motion in simulation (right), first with the hand model's friction and then with the fitted one.</sub></p>

Below the panes, the screen compares glove contact with simulated contact for each site, splits the gap into its three hops, and lists the gates the run passed.

| Hop | What can go wrong there |
|---|---|
| Recording → hand twin | The tracked hand is placed in the scene with a residual distance |
| Hand twin → CyberDex | The retargeted pads do not land where the person's pads did |
| CyberDex → the object | The simulated contact does not agree with what the glove felt |

<p align="center">
  <img src="readme/pinch-model.jpg" width="49%" alt="Pinch with the hand model's friction of 0.3: contact agreement 0.79, the piece is not lifted">
  <img src="readme/pinch-fitted.jpg" width="49%" alt="Pinch with the fitted friction of 0.7: contact agreement 0.98, the piece is carried and placed">
</p>

<p align="center"><sub>Left: fingertip friction 0.3, the hand model's value. The pads touch on time, and the piece is left behind. Right: friction 0.7, fitted. The piece is carried and placed.</sub></p>

What the run found:

- The pads touch the piece when the glove says they do, within 10 ms, and the grasp holds while the hand is still: over three seconds the piece drifts 1.4 mm.
- With the hand model's friction of 0.3, the piece is left behind once the hand moves. It is not lifted, carried or placed. Contact agreement is 0.79. **The pipeline files this run as a failure**, with the gates it passed and the ones it did not.
- A switch on the screen replays the same motion with the fitted friction of 0.7. From the start of its path the piece is then carried and set down, and contact agreement is 0.98.

> **Limits**
> - No policy was trained for the pinch. What plays is the retargeted reference followed by joint servos in CPU MuJoCo.
> - The hand twin is the recorded hand pose played back. It is not simulated and shows no force. The glove signal on it is raw: each site is scaled to its own peak, so it says when a site touches, not how hard.
> - The object's mass is assumed, and the gift box the piece comes out of is not simulated.

#### Friction fit: one parameter from one recording

The reference is replayed over a grid of twelve fingertip frictions and eight object masses, from 9 starts each: 900 rollouts, about 40 s on a CPU. The score is what the recording can check: the piece is carried, and the pads touch when the glove says.

![The friction fit: a grid of fingertip friction and object mass, each cell with how many of 9 starts carry the piece](readme/fit.jpg)

| | Hand model | Fitted |
|---|---|---|
| Fingertip friction | 0.3 | at least 0.7 |
| Starts that carry the piece, at the assumed mass of 50 g | 0 of 9 | 6 of 9 |
| Contact agreement, mean over the starts | 0.80 | 0.90 |
| Object error while held, mean over the starts | 101 mm | 41 mm |

The fitted value is what CyberPhysics hands to CyberMimic. The other 3 starts are left for a policy.

> **Limits**
> - The fit is a fit in simulation to this one recording. The value 0.7 is a lower bound at the assumed mass, not a measured friction of the CyberDex pads.
> - Friction and mass trade off against each other, and this recording cannot tell them apart. A lighter piece mostly needs less friction.
> - The run is still filed as a failure, because the replay at the hand model's own friction is the gate.

#### Play: the physics level

*A policy of your own, in contact physics.*

`cyberstudio play` takes the pinch above, the same recording on the same simulated CyberDex hand, and lets a policy of your own correct it. At each of 333 control steps the policy sees 18 numbers and adds a value between -1 and 1 to each of the 27 joint targets. The simulation is MuJoCo on the processor of your machine. No GPU, no training.

![The level: the score grid on the left, one rollout in 3D with its contact forces over time, and the policy on the right](readme/play.jpg)

| | |
|---|---|
| A rollout | 333 control steps of 20 ms: the recording at half speed, then a hold. The piece is pinned in its box until the step at which the recording shows it leaving |
| A policy sees | 18 numbers: a constant, where the person's glove reads a touch on each finger at this step, which of those touches the simulation is missing, where the recording has the piece minus where it is, and four bumps that mark the time. It does not see where the piece started |
| A policy returns | 27 numbers between -1 and 1, one per joint, added to the joint target and scaled per joint |
| The score | 63 cells: fingertip friction 0.8, 0.6, 0.4, 0.3, 0.2, 0.15 and 0.1 by nine starts of the piece, 2 mm apart. A cell counts when the piece is lifted to 80% of the recorded height, stays within 30 mm of the recorded path and within 30° of how the recording holds it, and ends at rest within 40 mm of where the recording sets it down |
| The reference alone | 6 of 63, and 0 of 9 at the hand model's friction of 0.3 |
| A random search of 1,500 rollouts, shipped with the level | 17 of 63 |

```bash
cyberstudio play                             # the level: what a policy sees, what it moves, how it is scored
cyberstudio play info --json                 # the same as data: every entry of the observation and every joint
cyberstudio play search [--rollouts 600]     # a first policy by random search, written to policy.json
cyberstudio play run policy.json             # score it: 63 rollouts, a certificate, and where each one failed
cyberstudio play clip policy.json            # one rollout as a short video you can send
cyberstudio play submit policy.json --author <name>   # enter it on this machine's board
cyberstudio play board                       # the board; every entry is played again
```

`cyberstudio play` opens with the score of the recording alone, nothing added:

```text
The reference alone, nothing added
  friction   start 1 2 3 4 5 6 7 8 9
      0.80         · ■ · · · · ■ ■ ·   3/9
      0.60         · ■ · · · · ■ ■ ·   3/9
      0.40         · · · · · · · · ·   0/9
      0.30         · · · · · · · · ·   0/9
      0.20         · · · · · · · · ·   0/9
      0.15         · · · · · · · · ·   0/9
      0.10         · · · · · · · · ·   0/9

  6 of 63 points
```

- **A policy is data or code.** As data it is a `cyberstudio.policy/v1` document: a `schedule` (open loop: joint offsets at chosen steps, interpolated), a `linear` map or a small `mlp` (feedback on the observation), or a `sum` of these. It is read and never executed, so an agent, the page and the board all accept it. As code it is a Python file with `def policy(observation)`, which only the command line runs.
- **A score can be checked.** Each run writes a certificate with the policy, a hash of the level's code and files, the grid, every cell and the versions it was made with. `cyberstudio verify <certificate>` plays it again and compares.
- **The page replays any cell.** `/play` lists the runs of this machine and plays one rollout in 3D: the hand and the piece, the contact force on each pad, the height of the piece, and its distance from the recording. It can also score the policy in its text box and search for one.
- **One cell opens as one task.** `/try` shows a single cell of the level with the hand, the piece and the circle it has to end in. Two recorded grips play under the same friction, start and rules: one fails, one passes. The circle can then be made stricter, and the same motion is judged again without moving the hand. What is replayed, what is judged again and what is simulated now are named on the page, and listed in [`docs/SURFACES.md`](SURFACES.md).
- **Every result has one next step.** Where a run fails, the moment is marked on the track and one click stands on it. After both grips were watched they can be put side by side, with what each one measured next to what it is held against. The main button is always the one step the page offers next. A recording that is missing is not shown as a failure, and one cell that passes is not called a skill.
- **A failure is explained from what was measured.** The page, `cyberstudio play explain` and the MCP tool `explain_physics_run` give the same explanation: the three checks next to what each is held against, the first one that fails, and the step where it breaks, with a link that opens the page on that step. A possible cause is marked as a guess and names what it rests on. What a rollout does not sample is listed as not available and is never filled in.
- **A result can be checked on another machine.** `cyberstudio play pack` exports one result as a challenge package: a `.challenge.zip` of five JSON documents and no code. `cyberstudio verify <file>` reads it, plays the policy again and says `reproduced`, `differs` or `refused`, with the reason. Nothing in a package is executed, and exporting one sends nothing.
- **A challenge can be handed on.** A copied link holds the cell, the grip and the circle. Whoever opens it sees the same run, and what they change is their own: the link that was sent stays as it is. The same challenge opens on the level screen and is carried to the workspace, which says plainly that it runs another task. The last visit is kept in the browser, with no account and no promise across devices. A browser without 3D gets pictures of the same recorded run.

  ![The first screen: the hand, the piece and the target circle on the left; on the right the same run failing a 10 mm circle of your own while the level still passes it](readme/try.jpg)

- **The board cannot be typed into.** An entry is played again on 12 starts drawn from a seed derived from the policy, at all seven frictions, so a score cannot be written in and the public starts cannot be learned by heart.
- **One public board, not open yet.** The package can judge a level in one place: an entry is an issue, a workflow plays it on trials drawn from a secret, and `cyberstudio play submit policy.json --public` sends one. It was run end to end in a private repository only. How it works is in the [package README](../CyberAgent/README.md#the-public-board).

> **Limits**
> - One recording of one person and one object, in simulation. A policy that scores well has learned this grasp, not grasping.
> - The mass and friction of the piece are assumed, and the servo gains of the hand are placeholders.
> - The starts are public, so a policy can be tuned to them. The board you score on is local, and the public one is not open yet.
> - The same policy gives the same result every time on one machine. Whether two machines agree to the last cell has not been checked, so a certificate records what it was made with.
> - The numbers above were measured on the machine that built the level. In our own short searches nothing passed at friction 0.15 or below. Whether a policy exists there is an open question.

#### Plate slide: the same method on an object

A pilot of the Pinch method on an object. A person slides a plate on a table for 26 s. In 41 frames the plate coasts with no glove near it. The friction fitted to those frames is 0.30.

![Plate slide: the head camera, the tracked plate, the glove signal of each hand, and the fit replayed in MuJoCo](readme/slide.jpg)

The fit is then replayed in MuJoCo with the plate alone, let go at the tracked speed of each sample, for 41 frictions from 0.10 to 0.50. The simulated plate is nearest the 21 samples used for the fit at 0.30 and nearest the 20 held out at 0.28. At 0.30 it slows by 2.96 m/s², where the rule μ·g gives 2.94.

> **Limits**
> - **The simulated plate does not stay on its table.** While it slides it is off the table in 93 of 100 steps and hops up to 2.5 mm. The scene file replays the recorded motion; it is not yet a plate that slides by itself, and the screen says so.
> - A plate slows the same at any mass, so this recording cannot find the mass, which stays a prior.
> - The friction is that of this plate on this table in one recording, with low confidence: a hand force that the tracking does not see can be in the samples.

#### Objects: ten interactive scenes and a ledger of every value

**Bench** holds ten interactive CyberDex scenes: pour, scoop, flask, water bottle, bread, eggplant, lunch box, spatula, plate and keys. Drag an object to lift and carry it. Release it to let it fall. Each scene has a guided interaction, a ten-second reference against the original camera and tactile recording, and its objects and its full simulation as downloads.

<p align="center">
  <img src="readme/objects.gif" width="100%" alt="Four bench scenes: water poured into a tray, a slice of bread folded, a lunch box lid lifted, a bottle cap turned">
</p>

<p align="center"><sub>Four of the ten bench scenes: fluid, a deformable slice, a lid, a cap. Rigid bodies are stepped in the browser by MuJoCo WebAssembly.</sub></p>

| Kind | Scenes | How it is stepped |
|---|---|---|
| Rigid and fluid | Dispenser, ladle, flask, water bottle | Rigid bodies in MuJoCo WebAssembly at 2 ms. The liquid model integrates volume, moving free surfaces and outflow, and updates the load on each vessel |
| Deformable | Bread, eggplant | Bread is a tetrahedral XPBD mesh. The eggplant has compliant sections and can be sliced along ten registered interfaces |
| Rigid | Lunch box, spatula, plate, keys | MuJoCo WebAssembly, with the fitted and assigned properties of the scene |

The **Parameters** tab is the ledger. It lists every value of a scene's run with where it comes from (fit, measured, derived, prior or numerical), its confidence and its evidence. Its first row is about the hand and not about the scene: the fingertip friction fitted in Pinch, under the same labels.

![The parameter ledger of the bread scene: each value with its origin, confidence and evidence](readme/parameters.jpg)

Of the 939 values of the ten scenes, 62 are fits and 27 are measurements, most of them shape and motion. **22 of the 23 mass values and 28 of the 29 sliding-friction values are priors.** The ledger says so on purpose: it shows exactly which numbers a recording has to pin down next. A mass that is still a prior is marked as open to the Pinch method, because a recorded lift would constrain it together with the fingertip friction.

**Salon** holds six things of the Christmas room close up: a lighter, a Santa jar, a gift box, a snowman, a sofa and a tree. Take, pinch or stroke them.

<p align="center">
  <img src="readme/salon.gif" width="60%" alt="A CyberDex hand strokes and then pinches a plush snowman">
</p>

The scenes and the ledger are also data. `GET /api/physics/objects?scene=pour` returns a full scene with its objects, dynamics, run settings and replay instructions, and `&body=dispenser` narrows it to one portable object. `GET /api/physics/parameters?scene=pour` returns the ledger of that run as JSON, and without `scene` all ten.

> **Limits**
> - On the bench the grip is assisted. It does not measure force closure and does not show an autonomous policy.
> - The liquid model does not solve all fluid forces on the vessel walls.
> - In the Salon a small rigid-body solver in the page moves the object, not MuJoCo, and no force is measured. The sofa and the tree were made light enough for one hand, so their masses are not real ones.

#### Attributes: which ways of taking an object work

*The newest view.* Attributes asks a plainer question than the level: which ways of taking an object work for one CyberDex hand at all. An attribute is one named way for a hand to act on an object. The first layer is `pick`: take the object from a table, lift it and hold it. A pick attribute is named `shape.approach.axis.region`.

| Part | Values |
|---|---|
| shape | `pinch2` (thumb and index), `tripod` (thumb, index, middle) or `pinch5` (thumb and four fingers) |
| approach | `top`, down onto the object, or `side`, in along the table |
| axis | the fingers close across the `narrow` or the `wide` width of the object |
| region | at the `centre` of mass, or near one `end` |

That is 3 × 2 × 2 × 2 = 24 attributes. Each is tried on the 16 distinct rigid objects of the scenes in Objects, and nothing is tuned per object.

![Attributes: the matrix of 16 objects by 24 attributes, one cell open with a picture of its rollout, and the sums below](readme/attributes.jpg)

<p align="center">
  <img src="readme/attributes.gif" width="100%" alt="Four rollouts of the matrix: a tripod on a bottle cap, a tripod on a flask, five fingers on a ladle, five fingers on a spatula">
</p>

<p align="center"><sub>Four cells that hold: a tripod on a bottle cap and on a flask, five fingers on a ladle and on a spatula. One floating hand, CPU MuJoCo.</sub></p>

How a cell is scored:

- **One cell** is one attribute on one object. The hand comes in, closes, lifts 120 mm and holds for one second.
- **A trial counts as held** when the object rose with the hand, is off the table, and neither slipped in the hand nor was still moving at the end of the hold.
- **A cell is 20 trials:** four pad frictions (0.3, 0.5, 0.7 and 1.0), each from five starts a few millimetres off.
- **Every cell is scored twice:** with the default settings, and with the best of nine settings of depth and squeeze, which a search picks on five other starts.
- **A cell that cannot be tried says why**, and is not counted as a failure.

<details>
<summary><b>The matrix that ships, as <code>cyberstudio attributes</code> prints it</b></summary>

The command needs nothing installed.

```text
Held, of 20 trials per cell
                Pinch 2                  Tripod                   Pinch 5
                top         side         top         side         top         side
                NC NE WC WE NC NE WC WE  NC NE WC WE NC NE WC WE  NC NE WC WE NC NE WC WE
  Bottle         6 14  w  w  t  0  w  w  15 14  w  w  t  0  w  w   8  9  w  w  t  t  w  w   41.2%
  Bottle cap     7  0  6  0  t  t  t  t  18  0 18  0  t  t  t  t  16  t 17  t  t  t  t  t   41.0%
  Box            b  b  w  w  t  0  w  w   b  b  w  w  t  1  w  w   b  b  w  w  t  t  w  w    2.5%
  Box lid        0  0  w  w  f  f  f  f   0  0  w  w  f  f  f  f   t  t  w  w  f  f  f  f    0.0%
  Key blade      f  f  f  f  f  f  f  f   f  f  f  f  f  f  f  f   f  f  f  f  f  f  f  f    none
  Key ring       f  f  f  f  f  f  f  f   f  f  f  f  f  f  f  f   f  f  f  f  f  f  f  f    none
  Basin          w  w  w  w  w  w  w  w   w  w  w  w  w  w  w  w   w  w  w  w  w  w  w  w    none
  Flask          b  1  b  0  0 10  0 10  10  3 12  2  8  8 10 10  11  7 11  6  2  4  6  6   31.1%
  Closure       18  0 18  0  t  t  t  t  19  0 15  0  t  t  t  t  16  4 14 10  t  t  t  t   47.5%
  Protector     17  0 16  0  t  t  t  t  16  2 15  1  t  t  t  t  13  5 15 12  t  t  t  t   46.7%
  Tube           5  5  6  4  7  6  5  7   7  6  9  9  3  4  3  5   9 11  8  3  3  6  4  8   29.8%
  Plate          b  b  b  b  t  t  t  t   b  b  b  b  t  t  t  t   t  b  t  b  t  t  t  t    none
  Tray           b  b  w  w  t  b  w  w   b  b  w  w  t  1  w  w   b  b  w  w  t  0  w  w    2.5%
  Dispenser      9  0  4  0  2  0  4  5  10  b 11  1  4  8  2  0  12  0 14  5  5  3  5  1   22.8%
  Ladle         13  0  w  b  t  0  w  -  14  0  w  b  t  t  w  -  20  t  w  b  t  t  w  -   39.2%
  Spatula        8  b  w  -  t  t  w  w   5  b  w  -  t  t  w  w  13  b  w  -  t  t  w  w   43.3%
  Columns: N narrow or W wide axis, C centre or E end. Not applicable: w wider than the hand
  opens, t the hand would be in the table, f too flat for the fingers to close on, b the open hand
  would start inside the object, - nothing to close on at that place.
```

</details>

What the matrix that ships says (made on one machine, MuJoCo 4.2.0):

| | Default settings | After the search |
|---|---|---|
| Trials held, of 2,560 | 604 (23.6%) | 834 (32.6%) |
| At pad friction 0.3 · 0.5 · 0.7 · 1.0, of 640 each | 22 · 109 · 197 · 276 | 46 · 172 · 272 · 344 |
| Cells that hold in at least half of their trials | 23 | 38 |
| Cells that never hold | 36 | 29 |

- **128 of the 384 cells could be tried.** The other 256 say why not: the object is wider than the hand opens (81), the hand would be in the table (77), the object is too flat for the fingers to close on (60), the open hand would start inside the object (32), or there is nothing to close on at that place (6). Four objects have no cell at all: the key blade, the key ring, the basin and the plate.
- **From the top and at the centre works best.** After the search, 58% of the trials from the top at the centre of mass hold, against 17% from the top near an end and 20% from the side. The single best attribute is `tripod.top.narrow.centre`: 114 of its 200 trials hold.
- **More fingers hold more.** Two fingers hold 24% of their trials, three hold 33%, five hold 41%.
- **Friction decides.** At pad friction 0.3 only 7% of the trials hold, at 1.0 it is 54%. This is the same quantity the Pinch view fits.
- **Where the trials end**, after the search: 834 held, 905 lost while lifting, 691 with no grip after closing, 84 knocked on the way in, and 46 that move in the hand.
- **The search is a first pass.** It made 50 cells better and 9 worse on the starts it did not see. It is a pass over nine settings, not an optimiser.

The screen draws the matrix: one row per object, one column per attribute, the number of trials held in each cell. A cell opens with a picture of the end of one rollout, or a short clip for eight of them, with its counts by pad friction, where its trials ended and the setting the search kept. **Run it again here** plays the cell on your machine and says whether the counts are those of the matrix that ships.

```bash
cyberstudio attributes --json                                     # the matrix as data: every cell with its counts
cyberstudio attributes cell bottle-cap tripod.top.narrow.centre   # run one cell again here, a few seconds
cyberstudio attributes cell <object> <attribute> --search         # search its settings again as well, about 20 s
cyberstudio attributes matrix --out pick.json                     # the whole matrix again, a few minutes with one process per core
```

The same over HTTP: `GET /api/attributes/pick`, and `POST /api/attributes/cell` with `{"object": ..., "attribute": ..., "search": false}`.

> **Limits**
> - **In simulation.** The same picks on a real hand are the step that follows.
> - **The servo gains are placeholders.** The fingers close to a position, not to a force. Grip forces of tens of newtons on objects of a few grams are a sign of that.
> - **The pad friction is swept, not measured.** It stands in for the whole hand.
> - **A floating left hand with no arm**, rigid objects, an ideal table. Reach and arm collisions are not checked.
> - **Held is judged for one second.** Longer holds and carrying are not tested.
> - **One layer, one hand, sixteen objects.** Placing, object on object and two hands are not in yet, and no skill is deposited from a cell.
> - The same cell gives the same counts every time on one machine. Whether another processor or MuJoCo version does has not been checked. The matrix carries a hash of the code and files that made it, and the command and the screen say when a copy differs from it.

#### In-hand: four moves from 63 bytes each

Four moves in which one CyberDex hand turns a piece it already holds: a ball and a cube on the open hand, a rod across the curled fingers, and a knob on a panel. Every finger joint is sent `offset + a·sin(ωt) + b·cos(ωt)` with one frequency for the whole hand. That is three numbers per joint, one byte each, 63 bytes per move, and nothing is fed back.

![In-hand: the film of the run that is measured, the 63 bytes of its controller, the turns and the joint targets on one clock, and where the move stops working](readme/inhand.jpg)

The screen plays the 20 s run that is measured. The film, the bytes with what each joint is sent at that moment, the turns of the piece and the lean of its axis run on one clock. The pane on the right lists the entry checks and the conditions under which the move stops working.

| Move | What turns | Turns in 20 s | Where it stops working |
|---|---|---|---|
| Spin a ball | a 76 mm ball on the open hand, about the vertical | 13.95 | friction 0.4, a ball 3 mm smaller, the palm tilted 5 degrees toward the fingertips or 10 degrees toward the wrist |
| Turn a cube | a 50 mm cube on the open hand, about the vertical, on the same face | 3.25 | friction 0.5 and below and a cube 2 mm smaller: the cube stays but hardly turns |
| Roll a rod | a rod 28 mm thick across the curled fingers, about its own length | 22.00 | a rod 1 mm smaller, the palm tilted 5 degrees toward the wrist or toward the fingertips |
| Turn a knob | a 60 mm knob on a panel, against 0.03 N m of friction in its bearing | 11.06 | nowhere in the conditions measured |

A move gets in when, from the piece at rest, from 10 random starts within 3 mm, and at friction 0.9, 1.1 and 1.3, a run of 20 s keeps the piece and turns it at least twice. The cube and the rod must also keep their axis within 20 degrees of where it started.

```bash
cd CyberAgent/tools/physics
python inhand.py                  # measure every committed controller, fail if one does not pass
python inhand.py roll --search    # find the controller of a move again with CMA-ES, about two hours
python inhand.py --page           # write the films and the file of the screen again (needs ffmpeg)
```

> **Limits**
> - **In simulation.** Nothing here was run on a CyberDex hand.
> - **The servo gains and the joint ranges of the hand model are placeholders**, and the wrist is ideal.
> - **The mass and the friction of every piece are assumed.**
> - **Open loop.** The controller reads no joint angle, no touch and no camera, so it cannot bring back a piece that has moved away.
> - **The 63 numbers fit their scene.** They were found by CMA-ES on this simulator. A new search gives a controller of the same kind, not the same bytes.
> - The sphere rotation, the form of the controller and the measures follow [revo3-heuristic-learning](https://github.com/DavidLXu/revo3-heuristic-learning) (MIT), which spins a ball on another hand. None of its code or models is used.
#### Diag: material probes

Ten recorded probes in which one CyberDex hand touches rigid and soft matter. The page draws the hand, the objects, every contact force as an arrow with its friction cone, how far each point of a soft body has moved, and the forces over time.

![Diag: the index fingertip dragged over three materials, with contact forces and friction cones](readme/diag.jpg)

<details>
<summary><b>The six kinds of probe, in two settings</b></summary>

| Probe | Chemistry lab | Christmas living room | What it shows |
|---|---|---|---|
| Friction strip | PTFE, brushed stainless steel, nitrile rubber mat | Coated wrapping paper, varnished oak, wool felt | The fingertip is pressed down with 2 N and dragged across three materials. The friction force steps at each boundary, the normal force does not |
| Soft press | Silicone stopper, damp sponge | Plush toy | The fingertip presses a soft block with a force ramp, holds and lets go. The block dents, bulges and springs back |
| Carton flap | | Corrugated carton | The fingertip pushes a flap open about its crease and lets go. The flap stays where it is left |
| Pinch, lift, let slide | Borosilicate glass block | Gift box | Thumb against two fingers. The hand lifts the object, then the thumb force is ramped down until friction can no longer carry the weight |
| Bend a foam slice | both scenes | both scenes | A slice clamped at one end sags under its own weight, is pushed down about 9 mm by a fingertip and springs back |
| Pinch and bend a foam slice | both scenes | both scenes | Thumb against two fingers pinch an upright slice with 0.5 N and carry the pinch 8 mm to each side |

</details>

Every probe ends with checks that compare the simulation with a number known before the run:

- the friction coefficient read back from the contact forces, against the material table;
- the weight of an object, against the contact forces that carry it;
- the stiffness of each soft block, against Young's modulus × area / height;
- the thumb force at which a pinched object starts to slide, against weight / (2 × friction coefficient);
- the sag of the clamped foam slice and its bending stiffness, against beam theory.

The tests fail if any check in the committed recordings did not pass.

> **Limits**
> - A passing check shows that the simulation is consistent with the numbers it was given. It does not show that it matches a real object.
> - The material values are typical handbook values, not measurements on our objects. The foam slice is marked assumed.
> - The probes are a fixed script, not a learned policy. The wrist is an ideal scripted rig, and the finger servo gains are placeholders.

**Screens:** Pinch `/pinch` ([live](https://cyberorigin2077.github.io/CyberStudio/pinch/)) · Friction fit `/fit` ([live](https://cyberorigin2077.github.io/CyberStudio/fit/)) · Play `/play` ([live](https://cyberorigin2077.github.io/CyberStudio/play/)) · Plate slide `/slide` ([live](https://cyberorigin2077.github.io/CyberStudio/slide/)) · Objects `/physics/recordings` ([live](https://cyberorigin2077.github.io/CyberStudio/physics/recordings/)) · Attributes `/attributes` ([live](https://cyberorigin2077.github.io/CyberStudio/attributes/)) · In-hand `/inhand` ([live](https://cyberorigin2077.github.io/CyberStudio/inhand/)) · Diag `/physics` ([live](https://cyberorigin2077.github.io/CyberStudio/physics/))<br>
**Code:** [`tools/pipeline/simenv.py`](../CyberAgent/tools/pipeline/simenv.py), [`twin.py`](../CyberAgent/tools/pipeline/twin.py) and [`identify.py`](../CyberAgent/tools/pipeline/identify.py) for the pinch and its fit; [`cyberstudio/play/`](../CyberAgent/cyberstudio/play/) for the level; [`cyberstudio/attributes/`](../CyberAgent/cyberstudio/attributes/) and [`tools/attributes/build.py`](../CyberAgent/tools/attributes/build.py) for the matrix; [`tools/physics/`](../CyberAgent/tools/physics/) for the probes, the materials, the hand model, the plate study and the in-hand moves; [`cyberstudio/web/assets/physics/live/`](../CyberAgent/cyberstudio/web/assets/physics/live/) for the interactive scenes

### CyberMimic: learn a policy for each step

CyberMimic takes the 22 steps of the recording as references for two CyberDex hands and learns one policy per step. It works with the parameters CyberPhysics fitted, and gives back how each policy passed and where the chain breaks.

#### Hands: 22 steps, one policy each

Each step plays in a 3D room that can be turned, with the policy that was trained for it, how long the training took, and its training curve. The list ends with the pinch that was only replayed.

<p align="center">
  <img src="readme/hands.gif" width="49%" alt="Two CyberDex hands take a small tree out of a gift box, seen from above">
  <img src="readme/mimic-hands.jpg" width="49%" alt="The Hands view: the list of 22 steps, the 3D room, and the training curve of the selected step">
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

![The Chain view: the recorded person, CyberDex in simulation, the 22 steps, and the object error against the 10 mm limit](readme/mimic-chain.jpg)

**The recording does not run through in one go.** 7 of the 21 joins between steps hold without a reset. The longest run without a reset is steps 3 to 7. A joined run is also less exact than a single step: the object was up to 17.9 mm off in steps 3 to 7, 49.1 mm in steps 17 to 19, and 37.6 mm in steps 21 to 22.

#### Whole body: a planned control, not a policy

Four whole-body tasks in the same 3D room: light three candles, pull out the chair, carry boxes, pour two glasses.

<p align="center">
  <img src="readme/body.gif" width="70%" alt="A humanoid robot takes both armrests of a chair and pulls it back from a table">
</p>

> **Limits, for all three views**
> - The policies were trained outside this repository, one per step. **The weights are not here**, so nothing can be trained or run again from this repository yet.
> - What plays is one recorded run per policy in physics simulation: two CyberDex hands without arms, with assumed masses and friction. The simulation runs at half the person's speed and is shown at the person's speed.
> - The automatic check was tightened while the project ran, so early steps passed an earlier version of it.
> - The four whole-body tasks are a control found by search and played back in physics. No policy drives them, and the tries that work for the chair and the glasses are not a success rate for any place.
> - The room is scenery. Only the hands, or the robot, and what they handle come from a simulation.

**Screens:** Hands `/mimic` ([live](https://cyberorigin2077.github.io/CyberStudio/mimic/)) · Whole body `/mimic#body` ([live](https://cyberorigin2077.github.io/CyberStudio/mimic/#body)) · Chain `/measure` ([live](https://cyberorigin2077.github.io/CyberStudio/measure/))

#### The training code

[`CyberMimic/`](../CyberMimic/) is the physics training and evaluation code. It runs on Linux with an NVIDIA GPU, on [mjlab](https://github.com/mujocolab/mjlab) and [MuJoCo Warp](https://github.com/google-deepmind/mujoco_warp).

| Task family | What it trains |
|---|---|
| `Dex-Track-*` | Two CyberDex hands tracking a reference: cut the tape of a carton, put the knife down, open the four flaps |
| `Dex-Ego-Spray` | One CyberDex hand following a person's recorded hand on a spray bottle |
| `Dex-Lunchbox-*`, `Dex-Unbox-*` | Lift, carry, place and unbox tasks |
| `hand1-reorient`, `hand2-reorient`, `hand2-pen-spin` | In-hand cube reorientation and pen spinning, from the upstream project |

The laptop package does not launch training. `cyberstudio plan <skill>` prints the exact commands, and `cyberstudio ingest-eval` reads the evaluator's output back in and files it next to the skill with its evidence level. A run with a named checkpoint is recorded as `policy_evaluation`. A run without one is the zero-residual reference and is recorded as `teacher_replay`. Details are in [`CyberMimic/README.md`](../CyberMimic/README.md).

### CyberMemory: keep what was learned

CyberMemory keeps two kinds of things from the runs.

- **Experience.** Procedures, each written as: when it applies, what the agent checks, what it changes, when it accepts, with an example before and after.
- **Chain of thought.** The decisions that led from the recording to the 22 trained steps, and the rules that came out of them.

![CyberMemory: a procedure with its findings, each with what the agent checks, changes and accepts](readme/memory.jpg)

| Procedure | Rules | An example it keeps |
|---|---|---|
| Make a trainable motion | 10 | Cut where the object rests. A cut that began with the object in the air went from 0% to 100% success once it was cut from rest to rest |
| Fix a step that will not train | 5 | Change the grip, not the force: four fingers around a light part took a step from 0% to 98% of test runs that still hold |
| From hands to the whole body | 3 | Plan the feet while the hands keep their contact, so that the feet lift and do not slide |

<details>
<summary><b>The ten rules of "Make a trainable motion"</b></summary>

| When | Then |
|---|---|
| A long recording is cut into steps | Cut where the object rests on something |
| A step seems to need two moving objects at once | Check whether they move together or in turn, and cut where the first one stops |
| The object is a tool with a working part | Name the finger and the part it works |
| Two hands carry a box | Check that the contacts can push it up: fingers under an edge, thumbs from the side |
| Something is taken out of a container | Check where it starts inside, lift it past the rim, and only then move sideways |
| A hand twists while it follows an object | Find the release in the video and let the hand leave there |
| An object waits between two steps | Keep it still until the next contact |
| Something in the video changes and no hand explains it | Look for the finger that caused it |
| A tool works on a second object | Check the working end of the tool against that object too |
| Steps are trained on a motion that has not been tested | Check every frame for overlap first |

</details>

A deposit is a file with a schema (`cyberstudio.memory.skill/v1`, `cyberstudio.memory.chain/v1`). One that does not validate is listed as a problem and is not returned as memory. A skill whose gates did not all pass cannot be deposited as a success: the validator refuses it.

> **Limits**
> - The procedures are written the way CyberMemory is meant to work. **The corrections behind them came from people** while the project ran.
> - Every rule rests on one recording so far.

**Screens:** CyberMemory `/memory` ([live](https://cyberorigin2077.github.io/CyberStudio/memory/))<br>
**Code:** [`cyberstudio/cybermemory.py`](../CyberAgent/cyberstudio/cybermemory.py), [`cyberstudio/memory/`](../CyberAgent/cyberstudio/memory/)

### Deploy: the step everything is built for

Deployment on the real CyberDex hand is the last step of the flow, and the one every module before it works toward. It is not built yet, and the screens draw it as a placeholder.

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## For agents

`cyberstudio` gives an AI agent two Virtual CyberDex hands, a skill hub, a practice loop, a report it can hand back to you, certificates anyone can re-run, a stage-level arena, a physics level where a policy of its own moves a hand in a contact simulation, and a matrix of grasps it can read and run again. It is one Python package with no third-party dependencies. Only the physics level and the hand attributes need `numpy` and `mujoco`.

<p align="center">
  <img src="readme/bench.gif" width="49%" alt="Two CyberDex hands open a carton and assemble a small tree on a cutting mat">
  <img src="readme/workspace.jpg" width="49%" alt="The workspace page: chat on the left, the 3D hands in the middle, the practice panel on the right">
</p>

The workspace page (`/workspace`) opens with a three-step guide: watch the task, let the hands practice, read the result. Every result is also said in one plain sentence, above the numbers. Tool calls and the page share one state file, so an agent's `play_stage` or `move_hand` call shows up in the browser.

### Connect an agent

| Route | How | Checked on macOS |
|---|---|---|
| Claude desktop app | `cyberstudio connect claude`, or double-click the `.mcpb` bundle | The entry starts a server that completes a handshake, lists its tools and practices. Not loaded in the app itself |
| ChatGPT desktop app and Codex | `cyberstudio connect chatgpt` | Codex reads the entry, and one model session through it adopted a body, practiced and answered with the rate and its evidence level. The desktop app reads the same file and was not clicked through |
| Claude Code | `cyberstudio connect claude-code`, or install the plugin | Listed as Connected. No model session was run |
| Gemini CLI | `gemini extensions link <path>/CyberAgent` | Linked, server Connected, skill listed. No model session was run |
| Any MCP client | `cyberstudio mcp` over stdio, or `http://127.0.0.1:8791/mcp` while `cyberstudio run` is up | The official MCP inspector lists and calls the tools over HTTP |

Windows and Linux were not tested. The MCP server is early access: treat the table above as the extent of what is known to work.

The handshake carries the rules for quoting a number, so a client that never loads the skill file still gets them. Each tool says whether it only reads, and none deletes anything, so an app that asks before a change can tell the two apart.

> [!WARNING]
> **The `/mcp` address has no password.** On `127.0.0.1` only programs on your machine reach it, and a web page from another site is turned away. With `--host 0.0.0.0` or a tunnel, anyone who can reach the address can drive the hands and read the files of these bodies. Do not expose it on a public address.

### A body is a folder

An agent adopts a body by name. A body is a folder that people can read and edit.

```text
workspaces/adam/
├── BODY.yaml                  embodiment, joint limits, tactile semantics
├── MEMORY.md                  practice log and failure diagnoses, human-editable
├── state.json                 live state shared by the MCP server and the web page
├── clips/                     recorded clips, watermark burned in
└── skills/assembling-christmas/
    ├── SKILL.md
    ├── policy.json
    ├── chain_report.json      per-round results and hand-off diagnosis
    └── eval_cert.json         practice certificate
```

State is kept in `CYBERSTUDIO_HOME`. If that is not set, a source checkout keeps it next to `run.py`, and an installed package or a plugin uses `~/.cyberstudio`.

### Practice: Assembling Christmas

Two hands turn a sealed carton into a standing Christmas tree in 12 stages without a reset, using 7 policies.

| Group | Stages | Policies |
|---|---|---|
| Unbox | 01 Grab knife · 02 Cut tape · 03 Stow knife · 04 Open box · 05 Pour parts · 06 Push box | `cut-tape`, `open-box`, `lift-box`, `pour-parts`, `tidy-up` |
| Glue | 07 Grab glue gun · 08 Glue base · 09 Stow glue gun | `glue-base` |
| Assemble | 10 Mount tree · 11 Press & hold · 12 Release & check | `assemble-tree` |

Each policy passes on its own. The chain breaks because a policy starts from whatever the previous one left behind. Practice shows the failure and the fix, round by round:

| Round | What changes |
|---|---|
| R1 · Original starts | Train each policy from its demonstration start, then run all 12 stages back to back |
| R2 · Actual hand-offs | Train from the states the previous policy really leaves behind |
| R3 · Hand-offs and realigned motion | Also realign the reference motion to those states, on the same budget |
| R4 · More training | Followed by a re-test from a randomized start |

After a practice the agent gets the round table, the stage where the chain broke, what stays open, and a request for the help a person could give. It writes the diagnosis into `MEMORY.md`, so the next practice starts from it.

> **Limits**
> - **Practice runs on a surrogate**, a parametric practice model with no physics. It reproduces the structure of the hand-off problem so that the agent loop, the diagnosis, the memory and the reports can be exercised in seconds.
> - Its success rates are synthetic. The gate and the certificate describe that surrogate run only.
> - The 3D hands in the workspace are a keyframe motion preview. The hand model is the real CyberDex geometry. The props are stand-ins, and the room is a backdrop.
> - The practice cost shown in the workspace is an illustrative compute budget, not a price.

### Certificates anyone can re-run

Every practice writes `eval_cert.json` with the backend, the evidence level, the seed, the settings, a hash of the practice model and skill definitions, and a hash of the result. `cyberstudio verify` re-runs the practice and fails if the result differs or if a number printed on the certificate was edited.

```bash
cyberstudio practice --seed 42               # a fixed seed repeats the run exactly
cyberstudio verify workspaces/adam/skills/assembling-christmas/eval_cert.json
```

Attribution on a certificate has two parts with different standing:

- The **skill author and version** come from the skill package. `verify` compares them with the package.
- The **agent that directed the run** is the client name from the MCP handshake and the model the agent says it is. It is marked as declared, is not checked, and is left out of the result hash, so the same seed gives the same result whoever runs it.

### Arena

Each of the seven policies and the full chain has its own board. A model or a person does not have to solve the whole task to take part: they can enter one stage group and be compared on it.

![The arena: the board of the full chain, the form to enter, and the rules](readme/arena.jpg)

1. **The environment scores, not the submitter.** Every score on a board is recomputed from the entry's own settings each time the board is built.
2. **Nobody picks the evaluation seed.** It is derived from the season and the entry's settings.
3. **Real hand-offs.** A policy starts from what the previous policy actually leaves behind.
4. **Listed once.** A second entry with identical settings is refused, whoever submits it.
5. **One evidence level per board.** Practice-model scores and physics evaluations are never ranked together.
6. **Noise is a tie.** Each row shows its 95% noise band, and a gap smaller than the noise is marked as tied with the leader.
7. **Attribution is declared.** The arena shows author and model as the submitter declared them, and does not check them.

Season 0 runs on the practice model and carries no ranking weight. It exists to test the mechanics. The physics board is empty. Rules, the entry format and the known limits are in [`docs/ARENA.md`](ARENA.md).

### Teacher replay

`cut-tape`, `open-box` and the first part of the chain carry a recorded reference from CyberMimic. The page draws only what was recorded: the carton, its four flaps, the 32 tape cells, the knife, the wrist frames, and the fingertips coloured by contact.

![Teacher replay: a knife cutting the tape of a carton, with the recorded object state and contact flags](readme/replay.jpg)

> **Limits**
> - These are states recorded from a scripted or teacher controller in a physics simulation. It is not a trained policy.
> - Stages 05 to 12 have no recorded reference yet.

### Skill packages

A skill is a folder with a manifest. CyberHub is a folder of such folders. A package says which evidence levels it can back, and the validator enforces it.

![The skill hub in the workspace: each skill with its stages, its evidence badges and its physics task](readme/hub.jpg)

| Skill | Kind | Evidence it can back | Physics task |
|---|---|---|---|
| `assembling-christmas` | task, all 12 stages | `keyframe_preview`, `surrogate`, `teacher_replay` | `Dex-Track-Conn` |
| `cut-tape` | policy | `keyframe_preview`, `surrogate`, `teacher_replay` | `Dex-Track-ConnCut` |
| `open-box` | policy | `keyframe_preview`, `surrogate`, `teacher_replay` | `Dex-Track-ConnFlap` |
| `lift-box`, `pour-parts`, `tidy-up`, `glue-base`, `assemble-tree` | policy | `keyframe_preview`, `surrogate` | none yet |
| `spray-bottle` | policy | `kinematic_reference` | `Dex-Ego-Spray` |

`spray-bottle` is not part of the chain: its reference is a person's recorded right hand moved onto CyberDex, so it has a reference replay and a training plan, and no practice. The format, and how to add a skill, is in [`docs/SKILL_PACKAGE.md`](SKILL_PACKAGE.md).

### The physics level, for an agent

An agent has the [physics level](#play-the-physics-level) as thirteen MCP tools: six to read the level, score a policy and enter the board, three to run a task inside a budget a person gave, one to explain a run, one to keep a version or go back when the person says so, and two to export a challenge package and to check one. It reads the level, writes a policy as data, scores it, and gets back one line per failed cell, so it can read what went wrong and write the next policy. Over MCP it can read the public board and get the link of an entry. It cannot post one: a person sends it.

For an agent that has a shell and its own chat, memory and schedule, [`skills/cyberstudio-hand/SKILL.md`](../CyberAgent/skills/cyberstudio-hand/SKILL.md) is the level as one skill file: read the level, write a policy, score it, record a clip, send it. It uses the `cyberstudio play` commands and nothing else of the package. It was tried once, in one agent, on macOS.

### Sharing a result

- **A clip of a rollout.** `cyberstudio play clip` records one rollout as a short video: the recording alone on the left, the same rollout with the policy on the right, the word SIMULATION on every picture and the verdict of the level on the last one. `--grams`, or a `--friction` the level does not score, makes the clip a what-if, and the picture and the caption say that it is not part of any score.
- **A clip of a practice.** **Record clip** in the workspace plays the full run and saves a 1280 × 720 video, with the result panel and a PRACTICE MODEL watermark burned into every frame.
- **The report.** `cyberstudio report` and the `get_morning_report` tool return the report text, its evidence level and the files that go with it. Send them through any channel.
- **A challenge package.** `cyberstudio play pack` writes one result of the physics level as a file that another machine checks with `cyberstudio verify`. It is exported, not sent: you hand the file on yourself.
- **A real-robot test package is a local file.** **Export real-robot test package** writes it into the folder of the body. A lab is not connected yet, so nothing is sent anywhere.

### Tools and commands

<details>
<summary><b>The 28 MCP tools</b></summary>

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
| `export_real_eval` | Export a real-robot test package: a local file. Nothing is sent anywhere |
| `open_workspace` | Start the local 3D page if it is not running and return its address |
| `get_arena` | The arena's rules, known limits, units and boards |
| `submit_to_arena` | Enter a unit with the settings the body last practiced. The environment scores them |
| `get_physics_level` | The physics level: what a policy sees and moves, the policy format, the score grid, a policy to start from, the limits |
| `run_physics_policy` | Score a policy written as data: the points, the grid, the check that failed in each cell, a certificate |
| `search_physics_policy` | A first policy by random search, returned as data to read and improve |
| `get_physics_board` | This machine's board for the level. Every entry is played again. `public` reads the public board instead |
| `submit_physics_policy` | Enter a policy on that board. With `public` it returns the link of an entry and posts nothing |
| `record_physics_clip` | One rollout as a short video file, with a still and a caption to send with it |
| `start_physics_task` | Start a search inside a budget on one challenge. The budget is the person's to give |
| `get_physics_task` | A task's state, why it ended, what it spent, and both versions under the same conditions |
| `stop_physics_task` | Stop the running task. What it finished is kept, and it can go on inside the same grant |
| `explain_physics_run` | One version on one challenge: the three checks, the first one that fails, the step where it breaks, and the possible causes, each marked as a guess |
| `keep_physics_version` | Keep the version a task found, or go back one, when the person says so. A version that is no better is refused |
| `pack_physics_challenge` | Export one result as a challenge package, a file on this machine. Nothing is sent |
| `check_physics_challenge` | Check a package someone handed over: read it, and play it again here when asked. Nothing in it is executed |

The thirteen physics tools do not use a body. The ones that simulate need `numpy` and `mujoco` in the Python that runs the server, and say so when they are missing.

</details>

<details>
<summary><b>The command line</b></summary>

```bash
cyberstudio                                  # on a terminal: the interactive session
cyberstudio init                             # create a body and print the MCP config
cyberstudio run --open                       # the screens, the workspace and /mcp on http://127.0.0.1:8791
cyberstudio practice                         # the 12-stage chain; writes a certificate
cyberstudio practice --skill glue-base       # one policy
cyberstudio practice --seed 42               # a fixed seed repeats the run exactly
cyberstudio verify <certificate.json>        # re-run a practice or a physics level from its certificate and compare
cyberstudio verify <file.challenge.zip>      # check a challenge package: read it, play it again here, compare
cyberstudio play [run|search|explain|pack|clip|board|submit]   # the physics level: a policy of your own, in CPU simulation
cyberstudio attributes [cell|matrix]         # hand attributes: named ways to take an object, tried in CPU simulation
cyberstudio report                           # the latest report as text
cyberstudio skill list | info <id> | validate
cyberstudio backends                         # which practice backends work on this machine
cyberstudio plan cut-tape                    # commands for physics training with CyberMimic
cyberstudio ingest-eval --skill cut-tape --log eval.log --checkpoint <name>
cyberstudio arena rules | board | submit | verify | add
cyberstudio mcp                              # MCP server over stdio
cyberstudio connect [app]                    # add this copy to Claude, ChatGPT or Claude Code
cyberstudio connect claude-code --check      # how far it got: installed, configured, starts, connected, can execute
cyberstudio doctor                           # check this machine; read-only
cyberstudio completion zsh | bash            # shell completion
```

Written to a terminal, these commands print aligned tables with a little colour. Written to a pipe or a file they print plain text, and `--json` output never changes.

</details>

<details>
<summary><b>The interactive session</b></summary>

`cyberstudio` on a terminal opens a prompt on one body.

```text
Adam assembling-christmas › /practice --seed 7
Adam assembling-christmas › /arena board chain
Adam assembling-christmas › where does it break?
```

Slash commands run the same things as the command line (`/status`, `/skills`, `/practice`, `/report`, `/verify`, `/plan`, `/arena`, `/web`, `/doctor`). Plain text goes to the body chat that the workspace page uses. Tab completes commands and skill ids.

</details>

<details>
<summary><b>The HTTP addresses of the local app</b></summary>

| Address | What it answers |
|---|---|
| `/mcp` | The 28 tools over HTTP, one JSON reply per request |
| `GET /api/flow` | How the run stands at each module, and what CyberPhysics and CyberMimic exchange |
| `GET /api/memory` | The deposits of CyberMemory that validate, and the problems of those that do not |
| `GET /api/physics/parameters`, `/api/physics/objects` | The ledger and the scene downloads |
| `GET /api/play/level`, `/api/play/replay`, `/api/play/board` | The level, one rollout for the page, the board |
| `GET /api/play/challenge` | The cells of the level that can be opened as one task, or one of them by reference. A reference this copy cannot open is answered with the reason |
| `GET /api/events`, `POST /api/events` | What visitors did on the first screen, as counts and three rates, and one event to add. An event is a name and values from fixed lists. It is written to a file in the home folder and sent nowhere |
| `GET /api/play/exact` | The end of one version in one cell at full precision, for a recorded number that reads on the line of a circle. One simulation |
| `GET /api/play/explain` | Why one version fails one challenge: the checks, the first one that fails, the step, and the possible causes, each marked as a guess |
| `POST /api/play/run`, `/api/play/search`, `/api/play/submit` | Score a policy written as data, search for one, enter one |
| `POST /api/play/pack`, `/api/play/pack/check` | One result as a challenge package to save, and a package someone handed over: read, and played again only when asked |
| `GET /api/play/task/plan`, `GET /api/play/task`, `POST /api/play/task`, `/task/stop`, `/task/resume` | A task with a budget on one challenge: what it would do, its state, start it, stop it, go on. It searches the cell of the goal or the whole grid (`mode`). In the cell it may only shift the wrist at the release, reads the verdict from the measured numbers and measures the version that passes a second time. One task runs at a time (`409`, `code: busy`), the same key with another goal or budget is refused (`409`, `code: key_conflict`), and a repeated start with the same key returns the same task |
| `GET /api/play/attempts`, `POST /api/play/keep`, `/api/play/undo` | The runs of one challenge on this machine, keep one as the version to start from, go back. A version its task found to be no better is refused |
| `GET /api/connect/check` | How far one client got, in five steps: installed, configured, starts, connected, can execute |
| `GET /api/agent/targets`, `POST /api/agent/grant`, `/api/agent/revoke` | Whether a session of Codex can be started on this machine to decide the rounds of a task, what this browser allowed it, and taking that back. A change is taken from a page of this program in a browser on this machine, with its cookie and token. The scope is fixed by the program: 300 simulations, 6 model requests and 600 seconds for a task |
| `GET /api/attributes/pick`, `POST /api/attributes/cell` | The matrix with its sums, and one cell run again |
| `GET /api/arena`, `POST /api/arena/submit` | The boards, and an entry |

</details>

Everything else about this part (what was checked in each client, the public board, the static copy, the packages) is in [`CyberAgent/README.md`](../CyberAgent/README.md).

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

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
| `real_hardware` | Measured on a physical robot | None yet: the flow is built to reach it |

On the screens, in the chat and on what you hand on, these seven levels are shown as five kinds, in the same words everywhere. The words are kept in one file, [`cyberstudio/vocab.py`](../CyberAgent/cyberstudio/vocab.py).

| Shown as | Meaning | Levels |
|---|---|---|
| `KEYFRAME PREVIEW` | A motion shown pose by pose. No physics: nothing checked that the object follows | `keyframe_preview`, `kinematic_reference` |
| `PRACTICE MODEL` | A simplified model for practice. No physics, and the numbers are synthetic | `surrogate` |
| `RECORDED SIMULATION` | A physics simulation that was run earlier and is replayed. Nothing is computed now | `teacher_replay`, `physics_rollout`, `policy_evaluation` |
| `SIMULATED JUST NOW` | A physics simulation run now, on this machine | `physics_rollout`, when a page or a command runs it in front of you |
| `MEASURED ON A REAL HAND` | Measured on a physical hand | `real_hardware`. No result has it yet |

The buttons use one set of verbs as well: replay, simulate, judge again, search, keep the new version, go back one version, try again, export, check, copy link. A file written on your machine is exported. Nothing in this version sends a result anywhere, so the entry that prepares a test on a physical hand is called **Export real-robot test package**, and it writes a local file.

### Before you quote a number

- Say the level with the number. "89% on the practice model" and "89%" are different statements.
- A practice-model number is not a physics number. A simulation number is not a robot number.
- A fit is a fit to one recording. Say which recording, and what was assumed.
- When a screen says what a result rests on, that is part of the result. Quote it with the result.

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## What works today, and what does not

The left column runs today. The right column is what a reader could expect next to it and will not find.

| Works today | Not built yet |
|---|---|
| The flow on one real recording, from CyberData to CyberMemory, as screens and as a static copy | More than one recording; the weights in this repository; a real hand |
| One-command workspace, command line and MCP server | Launching physics training from the workspace |
| Agent plugin for Claude Code, Codex and Gemini CLI (install and server start checked) | A full model session in each client; Windows and Linux |
| Skill packages loaded from a file registry, with validation | Running a trained policy in the browser or on the laptop |
| Practice certificates that anyone can re-run and check | Cloud training backend |
| One physics level that runs a policy of your own on a laptop processor, with a replay page, clips and certificates | More levels; the public board opened, with entries from outside the team; a check that two machines agree |
| A matrix of 24 ways for one hand to take 16 objects, with every cell re-runnable on a laptop | Placing, object on object and two hands; a skill deposited from a cell; a measured pad friction |
| Arena skeleton: a board per policy and for the chain, scored by the environment | Physics entries, contact-level rules, a hosted arena with held-back seeds |
| Teacher replay drawn from recorded simulation states | Teacher references for stages 05 to 12 |
| Interactive physics scenes with a ledger of every parameter and its origin | Material values measured on real objects; probes driven by a policy |

### Not yet verified

- The path from `cyberstudio plan` to `cyberstudio ingest-eval` has not been run end to end on a GPU. Only the command generation and the log parsing are checked.
- The install was checked in a fresh virtual environment on one machine, not on a clean machine.
- The plugins were checked on macOS for install and server start. One full model session was run, through Codex. Windows and Linux are not checked.
- A physics rollout gives the same result every time on one machine. Whether two machines agree has not been checked.
- Every rule in CyberMemory rests on one recording.

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## Under the hood

### How the parts fit

```mermaid
flowchart TB
    A["AI agent<br/>desktop app, plugin, any MCP client"] -- "MCP over stdio or HTTP /mcp" --> C
    H["Person<br/>browser, terminal"] -- "HTTP, command line" --> C
    subgraph C["cyberstudio: one package, Python standard library only"]
        direction LR
        B["Bodies<br/>BODY.yaml, MEMORY.md,<br/>certificates, clips"]
        K["CyberHub<br/>9 skill packages"]
        Q["Practice, report,<br/>certificates, arena"]
        L["Physics level and<br/>hand attributes<br/>(numpy + mujoco)"]
        W["Screens of the flow<br/>and CyberMemory"]
    end
    C -. "prints the commands, reads the log back in" .-> G["CyberMimic<br/>training and evaluation<br/>Linux, NVIDIA GPU"]
```

- **One package, no dependencies.** `cyberstudio` runs on the Python standard library alone: the server, the MCP protocol, the practice model, the validators, even the `.npz` reader. Only stepping a contact simulation asks for `numpy` and `mujoco`.
- **The app serves what the tools wrote.** `tools/pipeline/` turns a recording into the files the screens read. The app needs none of the tools' dependencies.
- **Everything is a file with a schema.** Skills, certificates, policies, levels, entries and memory deposits are JSON documents with a named schema, and each has a validator.
- **The static copy is the same screens.** `packaging/pages.py` writes the screens of the flow as plain files, and a workflow publishes them to GitHub Pages on every push to `main` that touches `CyberAgent/`.
- **English only.** A test fails if a file in `CyberAgent/` holds text in another script.

The full description is in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md).

### Data contracts

| Schema | What it is |
|---|---|
| `cyberstudio.skill/v1`, `cyberstudio.hub/v1` | A skill package, and the hub that lists them |
| `cyberstudio.ref/v1` | Recorded teacher states of a skill |
| `cyberstudio.cert/v1` | What is needed to repeat a practice run |
| `cyberstudio.eval/v1` | A physics evaluation parsed from a log |
| `cyberstudio.memory.skill/v1`, `cyberstudio.memory.chain/v1` | The deposits of CyberMemory |
| `cyberstudio.level/v1` | One physics level: the model, the recorded joint targets, the score grid and its checks |
| `cyberstudio.policy/v1` | A policy written as data. Read, never executed |
| `cyberstudio.play-cert/v1`, `cyberstudio.play-entry/v1` | One scored run of the level, and one board entry |
| `cyberstudio.hand-attributes/v1` | The matrix of hand attributes, with every cell and a hash of the code that made it |
| `cyberstudio.arena-season/v1`, `cyberstudio.arena-entry/v1` | An arena season, and one entry |

### Repository layout

```text
CyberStudio/
├── CyberAgent/                  the laptop package: screens, command line, MCP server (Python standard library only)
│   ├── cyberstudio/             the package
│   │   ├── web/                 every screen, and the recordings and 3D assets they draw
│   │   ├── hub/                 CyberHub: the bundled skill packages
│   │   ├── memory/              CyberMemory deposits: procedures and chains
│   │   ├── backends/            practice backends: surrogate, and the plan for CyberMimic
│   │   ├── play/                the physics level: its model, the rollout, policies, certificates, the boards
│   │   ├── attributes/          hand attributes: what is tried, the scene of one object, the grasp, the matrix
│   │   └── seasons/             arena seasons and their baseline entries
│   ├── tools/pipeline/          from a recording to the files the screens read (needs numpy, scipy, mujoco)
│   ├── tools/physics/           the material probes, the hand model, the plate study
│   ├── tools/attributes/        writes the matrix, a picture of every cell and the clips
│   ├── skills/                  the skill files an agent reads
│   ├── packaging/               the installer, the desktop bundle, the static copy
│   └── tests/                   unit, browser, package and static-copy suites
├── CyberMimic/                  physics training and evaluation (Linux, NVIDIA GPU)
├── docs/                        architecture, skill package format, arena, what each surface can do, the manual, and the pictures of this page
├── MILESTONES.md                the plan
├── LICENSE                      Apache-2.0, for code and the CyberDex hand model
├── LICENSE-DATA                 CC BY 4.0, for data, media and documentation
└── NOTICE                       what each licence covers, what is not licensed, and third-party material
```

<p align="right"><a href="#cyberstudio-in-depth">Back to top ↑</a></p>

## Tests

```bash
cd CyberAgent
python3 -m unittest discover -s tests        # about 350 tests, about 20 seconds; a few minutes where numpy and mujoco are installed
CYBERSTUDIO_HOME=$(mktemp -d) cyberstudio run --port 8791 &
node tests/e2e_ui.js                         # 297 browser checks; needs Chrome and Node 22+
python3 packaging/build.py && python3 tests/e2e_package.py   # 65 checks: install the built packages into an empty home and exercise them
python3 packaging/pages.py --base /CyberStudio --serve 8800 &
node tests/e2e_pages.js                      # 106 browser checks on the static copy
```

| Suite | What it covers |
|---|---|
| Unit | The hub, practice, certificates, the arena, the plugin, MCP over stdio and HTTP, `connect`, packaging, the static copy, the command-line session, the physics recordings, the physics level and its public board, the hand attributes, the memory deposits, and an English-only guard. Where `numpy` and `mujoco` are installed, the level and one cell of the matrix are played too |
| Browser | Every screen of the flow and of the agent side, in a headless Chrome: it practices, records a clip, submits an arena entry, scores a policy and runs a cell again, so point it at a throwaway home as above |
| Package | Unpacks the installer archive into an empty home, installs, compares the installed files with the source tree, practices, serves every page and `/mcp`, connects the desktop apps into that empty home, uninstalls, and starts the `.mcpb` bundle the way its manifest says |
| Static copy | The published screens, served the way a static host does |

The numbers the package README states about the hand attributes are tied to the matrix by a test, so the text cannot drift from the data.

## Hardware notes

- **CyberDex** has 23 degrees of freedom per hand: 21 finger joints and a 2-DoF wrist, `J0` to `J22`. The physics model replaces the wrist with a 6-DoF floating base, so references carry 27 values per hand.
- **CyberGlove** has 11 channels per hand at 200 Hz. Its readings are signed 24-bit raw contact-related observations, never calibrated forces. Tactile values shown in the workspace are simulated.

## Questions people ask

**Do I need a GPU?** No, not for anything in the laptop package: the screens, the agent side, the physics level and the hand attributes run on a processor. Only training with CyberMimic needs Linux and an NVIDIA GPU.

**Is there a real robot behind any of this?** That is where it is headed. The person in the video is real, and the hand model is the geometry of the real CyberDex hand. Today what a robot does here runs in simulation, and the [evidence table](#evidence-levels) says so in its last row. Running on a physical hand is the last step of the flow, and it is on the [roadmap](#next-then-later).

**Can I run the 20 trained policies?** Not yet. They were trained outside this repository and the weights are not here. Making them re-runnable is the first item of [what comes next](#next-then-later). What you can run today is the practice model, the physics level, the hand attributes and the interactive scenes.

**What do I need to install?** Python 3.9 or newer. The package itself has no third-party dependencies. `numpy` and `mujoco` are needed only where a contact simulation is stepped, and that part needs Python 3.11 or newer. The browser checks need Chrome and Node 22 or newer.

**Which systems does it run on?** It was built and checked on macOS. Windows and Linux were not tested for the laptop package. CyberMimic targets Linux.

**Why does a result I get differ from a number on this page?** The practice model gives the same result for the same seed on any machine. A physics rollout gives the same result every time on one machine, and whether another processor or MuJoCo version resolves every contact the same way has not been checked. A certificate records what it was made with, and `verify` says so when the versions differ.

**Does anything leave my machine?** Bodies, practice records, certificates and tickets are files in the home folder. A report is sent only when you ask for it. An entry on the public board is posted by a person, never by an agent.

**How do I give credit?** Write "CyberStudio, by CyberOrigin", link to this repository, and say whether you changed the material. See [License](../README.md#license) for what is covered.
