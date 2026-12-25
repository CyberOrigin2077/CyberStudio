---
summary: Tutorials, guides and reference for CyberStudio, an open workbench that turns one recording of a person at work into skills for a pair of CyberDex hands.
nav: Overview
kind: home
---
# CyberStudio Manual

> [!STATUS]
> **From a real recording, through simulation, to a real hand.** That is the path CyberStudio is built for. Today the robot side runs in simulation, with physics fitted to the recording where it can be. The step onto a physical hand comes last and is not built yet, so every number in this manual says what kind of evidence it is.

<div class="track three">
<a href="modules/cyberdata.md" class="done"><i>Real · recorded</i><b>A person at work</b><span>One recording, five streams on one clock, and a 3D twin of the room.</span></a>
<a href="modules/cyberphysics.md" class="done"><i>Simulation · running today</i><b>CyberDex in physics</b><span>The motion moved onto the hand, physics fitted to the recording, one policy per step.</span></a>
<a href="project/milestones.md#later" class="later"><i>Real · not built yet</i><b>A real CyberDex hand</b><span>The step every other one is for. It is on the roadmap, with the number it moves.</span></a>
</div>

<!-- generate: stats -->

## Pick where to start

<div class="cards">
<a href="tutorials/first-screen.md"><i>No install · 2 minutes</i><b>See one grasp, and change its verdict</b><span>One hand, one piece, one circle, in the browser. The shortest way to see what the project measures.</span></a>
<a href="start/quickstart.md"><i>Laptop · 5 minutes</i><b>Run it on your own machine</b><span>Install one package, make a body, open the screens, practice once and read the report.</span></a>
<a href="tutorials/first-policy.md"><i>Laptop · 10 minutes</i><b>Score a policy of your own</b><span>Search for a first policy, score it on 63 cells of contact physics, and check its certificate.</span></a>
<a href="tutorials/connect-agent.md"><i>Agent · 10 minutes</i><b>Give your AI agent the hands</b><span>Connect Claude Code, check the connection in five steps, and hand it one task with a budget.</span></a>
<a href="reference/index.md"><i>Look something up</i><b>Reference</b><span>Every MCP tool, every command, every HTTP address and every function of the package, written from the code.</span></a>
<a href="project/milestones.md"><i>Where it stands</i><b>Milestones</b><span>What is shipped, what comes next, the number each milestone moves, and why it matters.</span></a>
</div>

## What CyberStudio is

CyberStudio takes one recording of a person at work and turns it, step by step, into skills for a pair of CyberDex hands. The recording is filed, annotated, cut by touch, moved onto the hand, replayed in physics and trained as one policy per step. What was learned on the way is kept for the next recording.

It is five modules in a row, and each one is there because the one after it cannot do its work without it.

| Module | What it does | Guide |
|---|---|---|
| **CyberData** | Files one recording of a person, its five streams on one clock, and a 3D twin of the room | [CyberData](modules/cyberdata.md) |
| **CyberScribe** | Labels the recording, cuts it into steps where a touch starts and ends, and moves the motion onto CyberDex | [CyberScribe](modules/cyberscribe.md) |
| **CyberPhysics** | Asks of every value in the simulation where it comes from, and fits what it can from the recording | [CyberPhysics](modules/cyberphysics.md) |
| **CyberMimic** | Learns one policy per step in physics simulation, and reports where one step does not run on into the next | [CyberMimic](modules/cybermimic.md) |
| **CyberMemory** | Keeps what the runs taught, as procedures an agent can follow | [CyberMemory](modules/cybermemory.md) |

Next to the flow sits **CyberAgent**, the part an AI agent holds: a command line, a local app with every screen, and an MCP server. It is one Python package on the standard library, and it is what most of this manual teaches. [CyberAgent](modules/cyberagent.md) is its guide.

## How the manual is organised

The manual keeps four kinds of pages apart, because a reader comes to each with a different need.

| Part | You come here to | It is written |
|---|---|---|
| [Get started](start/install.md) | Get it running and learn the words | By hand, with commands that were run |
| [Tutorials](tutorials/index.md) | Learn by doing one small thing from start to end | By hand. Every command was run on one laptop and its output is quoted |
| [Modules](modules/index.md) | Understand one part: what it takes in, what it hands on, what it found | From the same text as `docs/IN_DEPTH.md` of the repository, so the two cannot drift apart |
| [Reference](reference/index.md) | Look up a tool, a command, an address or a function | From the code, each time the manual is built |
| [Project](project/milestones.md) | Know what is done, what is next and what is not verified | From the roadmap and `docs/IN_DEPTH.md` |

Press <kbd>/</kbd> anywhere to search all of it.

## What this manual does not claim

- The tutorials were run on one laptop with macOS. Windows and Linux were not tested.
- A number quoted from a command is one run on that laptop. It is an example of what the command prints, not a benchmark.
- The reference lists what the code has. Where a function has no description in the source yet, the page says so and shows its signature.
