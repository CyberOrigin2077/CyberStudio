---
summary: Tutorials, guides and reference for CyberStudio, an open workbench that turns one recording of a person at work into skills for a pair of CyberDex hands.
note: Where the project stands, and every page of the manual in one tree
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

## The manual on one page

New here? Start with [One task on the first screen](tutorials/first-screen.md): a browser, two minutes, nothing to install. To run it on your own machine, go to the [Quick start](start/quickstart.md). Press <kbd>/</kbd> anywhere to search every page.

<!-- generate: map -->

The five parts are kept apart because a reader comes to each with a different need. Get started and the tutorials are written by hand, and every command in them was run. The module guides share their text with `docs/IN_DEPTH.md` of the repository. The reference is read from the code each time the manual is built.

## What CyberStudio is

CyberStudio takes one recording of a person at work and turns it, step by step, into skills for a pair of CyberDex hands. Each module is there because the one after it cannot do its work without it. What was learned on the way is kept for the next recording.

```tree
One recording of a person at work
  [CyberData](modules/cyberdata.md)  Files the recording, its five streams on one clock, and a 3D twin of the room
  [CyberScribe](modules/cyberscribe.md)  Labels it, cuts it into steps where a touch starts and ends, and moves the motion onto CyberDex
  [CyberPhysics](modules/cyberphysics.md)  Asks of every value in the simulation where it comes from, and fits what it can from the recording
  [CyberMimic](modules/cybermimic.md)  Learns one policy per step in physics simulation, and reports where one step does not run on into the next
  [CyberMemory](modules/cybermemory.md)  Keeps what the runs taught, as procedures an agent can follow
  [A real CyberDex hand](project/milestones.md#later)  The step every other one is for. Not built yet
[CyberAgent](modules/cyberagent.md)  Next to the flow, the part an AI agent holds: a command line, a local app with every screen, and an MCP server
```

CyberAgent is one Python package on the standard library, and it is what most of this manual teaches.

## What this manual does not claim

- The tutorials were run on one laptop with macOS. Windows and Linux were not tested.
- A number quoted from a command is one run on that laptop. It is an example of what the command prints, not a benchmark.
- The reference lists what the code has. Where a function has no description in the source yet, the page says so and shows its signature.
