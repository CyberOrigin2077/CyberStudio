---
summary: What is shipped, what comes next, the number each milestone moves, and why each one matters.
note: Shipped, next, and the number each one moves
nav: Milestones
kind: project
source: MILESTONES.md
---
# Milestones

The plan has no dates. Work is listed as **Shipped**, **Next**, **Then** and **Later**, and each item is tied to a number. A milestone is done when its number has moved and someone else can check it.

> [!STATUS]
> The flow goes from a real recording, through simulation, to a real hand. Today everything a robot does in CyberStudio runs in simulation. The last number in the first table below is 0, and it is the one every other number is for.

<div class="track">
<a href="#shipped" class="done"><i>Shipped</i><b>5 milestones</b><span>The flow on one recording · The agent side · Physics you can check · The physics level · Hand attributes</span></a>
<a href="#next" class="next"><i>Next</i><b>5 items</b><span>Policies anyone can run again · Physics entries · The two open steps · A longer chain · A clean install</span></a>
<a href="#then" class="then"><i>Then</i><b>5 items</b><span>More parameters from recordings · A second recording · Training launched by the agent</span></a>
<a href="#later" class="later"><i>Later</i><b>5 items</b><span>Calibrated touch · A real CyberDex hand · A hosted arena</span></a>
</div>

## The numbers the project measures itself by

This is the baseline. Every milestone below names the row it moves.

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

The agent side has its own measures:

| Measure | Definition | Today |
|---|---|---|
| Certificates reproduced independently | A second person re-runs a certificate on their own machine with `cyberstudio verify` and gets the same result | Checked on one machine only |
| Time from install to first certificate | Median time on a new machine from getting the code to the first practice certificate | Not measured on a clean machine |
| Skills with physics evidence | Skill packages with at least one `policy_evaluation` record | 0 of 9 |
| Agent clients connected | Clients where the plugin installs and the server connects | 3 |

### How a number is allowed to move

- A number carries its evidence level. A practice-model result never moves a physics number, and a simulation result never moves the real-hand number.
- A step counts as trained when its policy passes the automatic check, or when a person passes it and the screen says so.
- A result counts as reproducible when the files needed to run it again are in this repository and a second person has run them.
- When a number gets worse, the table says so.

## Shipped

In the order it was built. Each one says what it put in the repository, what it is worth, and where to try it.

<div class="mile done">

### 1 · The flow on one real recording

**What it put in the repository.** Five modules as screens, from CyberData to CyberMemory: the room as a 3D twin, the cut by touch into 39 sub-clips, the pinch followed touch by touch, 22 steps with the recorded runs of 20 policies, three procedures in memory. A static copy of every screen is published from the repository.

**Why it matters.** It is the proof that the modules fit together on something real. One recording went all the way through before a second was added, so each module was tested by what the next one needed, and a number at the end can be traced back to a frame of a person at work.

**What it does not show.** One recording. The policies were trained outside this repository, and the screens play recorded runs.

**Try it.** [Open the live copy](https://cyberorigin2077.github.io/CyberStudio/), or read the [module guides](../modules/index.md).

</div>

<div class="mile done">

### 2 · The agent side

**What it put in the repository.** One package on the Python standard library: a command line, a 3D workspace, an MCP server, 9 skill packages, practice with certificates anyone can re-run, arena season 0, and plugins for three agent clients.

**Why it matters.** It makes the flow something an AI agent can hold, with tools and not screenshots. A result an agent produces comes with a certificate that a stranger can play again, which is the difference between a claim and a result.

**What it does not show.** Practice and the arena run on a practice model with no physics. Their numbers test the mechanics and nothing else.

**Try it.** [Quickstart](../start/quickstart.md), then [Practice, verify, enter the arena](../tutorials/practice-and-verify.md). Guide: [CyberAgent](../modules/cyberagent.md).

</div>

<div class="mile done">

### 3 · Physics you can check

**What it put in the repository.** Ten interactive scenes with a ledger of 939 values and the origin of each, ten material probes with their checks, the friction fit over 900 rollouts, and the plate study that tries the method on an object.

**Why it matters.** A policy learns whatever physics the simulation was given. This milestone asks of every value where it comes from, and says which they are: 62 fits and 27 measurements among 939. It also files a failure: at the hand model's friction the recorded pinch does not lift its piece.

**What it does not show.** The fits are fits in simulation to one recorded grasp. Measuring on a real hand is the step that follows.

**Try it.** Guide: [CyberPhysics](../modules/cyberphysics.md).

</div>

<div class="mile done">

### 4 · The physics level

**What it put in the repository.** The one place where a policy of your own meets contact physics: the recorded pinch on a simulated CyberDex hand, scored on 63 cells on a laptop processor, with certificates, a replay page, clips to send, a board that plays every entry again, and MCP tools for an agent. On top of it: a first screen with one grasp and one verdict, challenges that can be handed on as a link, and a search that tries inside a budget a person gave.

**Why it matters.** It is the first number in the project that a visitor can change and a stranger can check, on a laptop, in seconds. The recording alone holds 6 of 63 cells, so there is room to do better, and every attempt says which check failed in which cell.

**What it does not show.** One grasp, one hand, CPU simulation. The mechanics of one public board are in the package, and that board is not open yet.

**Try it.** [See one grasp](../tutorials/first-screen.md), [Score a policy of your own](../tutorials/first-policy.md), [Let the program try inside a budget](../tutorials/budgeted-task.md).

</div>

<div class="mile done">

### 5 · Hand attributes · newest

**What it put in the repository.** A matrix of 24 named ways for one CyberDex hand to take an object, each tried on 16 objects in CPU MuJoCo: close, lift 120 mm, hold one second, 20 trials per cell. A cell that cannot be tried says why. Any cell runs again on your machine from the screen or the command line.

**Why it matters.** Before asking whether a policy can learn a grasp, it says which grasps the hand and the object allow at all. 128 of 384 cells could be tried, and 834 of 2,560 trials held. The other 256 cells are not failures: they are geometry, and the matrix keeps the two apart.

**What it does not show.** Picking up from a table only. The servo gains are placeholders, and the pad friction is swept, not measured.

**Try it.** [Read the hand attributes](../tutorials/attributes.md).

</div>

## Next

<div class="mile next">

### Make the trained steps re-runnable

Publish the weights and the evaluation for the 20 policies.

| Number it moves | Done when |
|---|---|
| Reproducibility: 0 of 20 | A second person runs a policy from this repository and files the result as `policy_evaluation` |

**Why it matters.** Today the strongest result of the project, 20 trained steps, is the one a reader cannot check. This turns a recorded run into a result.

</div>

<div class="mile next">

### First entries on the physics board of the arena

| Number it moves | Done when |
|---|---|
| Skills with physics evidence: 0 of 9 | The board has an entry that the arena scored from a physics evaluation |

**Why it matters.** Season 0 ranks settings of a practice model. A board that counts needs physics evidence on it.

</div>

<div class="mile next">

### Close the two open steps

Lighting the candles and aiming the glue gun have no policy yet.

| Number it moves | Done when |
|---|---|
| Steps with a trained policy: 20 of 22 | Both pass the automatic check, or are passed by a person and marked so |

**Why it matters.** A chain is as long as its missing step allows.

</div>

<div class="mile next">

### Lengthen the chain

| Number it moves | Done when |
|---|---|
| Joins that hold without a reset: 7 of 21 | More joins hold without a reset, with the object error of each joined run reported |

**Why it matters.** A step that works from its own start proves little. The task is the whole recording in one go, and the joins are where it breaks.

</div>

<div class="mile next">

### Walk through the install on a clean machine

On macOS, Linux and Windows.

| Number it moves | Done when |
|---|---|
| Time from install to first certificate | The median is measured and written down |

**Why it matters.** Every tutorial in this manual was run on one laptop. A stranger's first ten minutes decide whether anything else is read.

</div>

## Then

<div class="mile then">

### More parameters from recordings

A recorded lift constrains an object's mass together with the fingertip friction.

| Number it moves | Done when |
|---|---|
| Mass and sliding friction from a recording: 1 of 23 and 1 of 29 | The ledger marks the new values as fits, with their evidence |

**Why it matters.** One fitted value is a method shown once. The ledger has 939 values, and most are priors.

</div>

<div class="mile then">

### A second recording

From another scene type.

| Number it moves | Done when |
|---|---|
| Recordings through the flow: 1 | It passes through all four modules, and the corrections a person had to make are counted against the first recording |

**Why it matters.** It is the test of CyberMemory: whether what was kept from the first recording reduces the corrections on the second.

</div>

<div class="mile then">

### Training launched by the agent

With the fitted parameters fed back into it.

| Number it moves | Done when |
|---|---|
| Corrections that came from a person: all of them | One step is trained, evaluated and deposited without a person in between |

**Why it matters.** It closes the loop between CyberPhysics and CyberMimic. Until then a person carries every result across.

</div>

<div class="mile then">

### Teacher references for stages 05 to 12

Of the Assembling Christmas chain.

| Number it moves | Done when |
|---|---|
| Stages with a recorded reference: 3 of 12 | The replay page plays all 12 stages from recorded states |

</div>

<div class="mile then">

### Success judged by contact

Not by position alone.

| Number it moves | Done when |
|---|---|
| Arena rules | Knocking the carton over no longer counts as opening it |

</div>

## Later

<div class="mile later">

### Calibrated glove readings

| Number it moves | Done when |
|---|---|
| Contact becomes force | A reading is reported in newtons with its calibration |

</div>

<div class="mile later">

### Deploy: the first step on a real CyberDex hand

| Number it moves | Done when |
|---|---|
| Real hand: 0 | One step has a `real_hardware` record next to its simulation record |

**Why it matters.** It is what every module before it is for. The flow is drawn with this step empty so that it does not read as finished.

</div>

<div class="mile later">

### A hosted arena with held-back seeds

And the first season that counts.

| Number it moves | Done when |
|---|---|
| Arena | Season 1 accepts physics evidence only and has an entry from outside the team |

</div>

<div class="mile later">

### CyberHub accepts skill packages from outside

| Number it moves | Done when |
|---|---|
| Skills in the hub: 9 | A package from an outside author is in the registry, and its author is named on every certificate |

</div>

<div class="mile later">

### A trained policy replayed on a laptop

| Number it moves | Done when |
|---|---|
| Reproducibility | A policy runs in physics on a CPU from this repository |

</div>

## Not yet verified

<!-- include: MILESTONES.md#not-yet-verified noheading -->

## Open decisions

<!-- include: MILESTONES.md#open-decisions noheading -->
