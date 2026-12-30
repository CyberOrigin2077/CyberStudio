---
summary: Five modules in a row, the agent side next to them, and the screen each one opens. Start here to find the guide for the part you work on.
note: The flow in one tree: what each module takes in, hands on and has reached
nav: Overview
kind: guide
---
# Modules

CyberStudio is a flow. A recording of a person comes in at one end, and what was learned stays at the other. Each module is there because the one after it cannot do its work without it.

## The flow

```tree
[CyberData](cyberdata.md)  One recording, followed all the way
  Takes in  Recordings of people at work
  Hands on  One recording filed under its scene type, five streams on one clock, and a 3D twin of its room
  Screens  `/data`, `/scene`
  Today  1 recording followed through the flow, of 6 scene types
[CyberScribe](cyberscribe.md)  Touch decides the cut
  Takes in  The recording and its tactile signal
  Hands on  Labels, contact events, sub-clips cut by touch, and the motion moved onto CyberDex with a contact plan
  Screens  `/scribe`
  Today  39 sub-clips cut by touch, 22 steps moved onto CyberDex
[CyberPhysics](cyberphysics.md)  Physics before policy
  Takes in  The motion on CyberDex, the glove signal, and the scenes with their objects
  Hands on  Fitted parameters for CyberMimic, a ledger of every value with its origin, and a matrix of which grasps work
  Screens  `/pinch`, `/fit`, `/slide`, `/physics`, `/attributes`, `/inhand`, `/measure`
  Today  Fingertip friction fitted from 0.3 to at least 0.7, in simulation
[CyberMimic](cybermimic.md)  One step, one policy
  Takes in  The 22 steps as references, and the parameters CyberPhysics fitted
  Hands on  One policy per step, how it passed, and where the chain breaks
  Screens  `/mimic`
  Today  20 of 22 steps have a trained policy. 7 of the 21 joins hold without a reset
[CyberMemory](cybermemory.md)  What is kept comes back
  Takes in  What the two before it found, and the corrections made on the way
  Hands on  Procedures and a chain of decisions that the next annotation can read
  Screens  `/memory`
  Today  18 rules in 3 procedures, and 1 chain of decisions
[Deploy](cybermemory.md#deploy-the-step-everything-is-built-for)  The last step, not built yet
  Takes in  Everything before it
  Hands on  A step on a real CyberDex hand
  Screens  An empty card
  Today  Not built. Steps run on a real hand: 0
```

CyberPhysics and CyberMimic are one step, done side by side, with physics first. Down goes the fingertip friction that CyberPhysics fitted. Up come the policies that CyberMimic trained, and where they fail.

## Next to the flow

```tree
[CyberAgent](cyberagent.md)  The part an AI agent holds: a body as a folder, practice, certificates, the arena, the MCP tools and the command line
[The first screen](first-screen.md)  Where a visitor meets CyberStudio: one grasp on `/try`, the level, the workspace, and what each place can and cannot do
[Arena](arena.md)  Boards scored by the environment: the units, the seven rules, the entry file and the known limits
[Skill packages](skill-packages.md)  The one format shared by teacher production, training, replay and the workspace
```

## Two rules that run through every module

- **A number carries its evidence.** A practice-model number is never reported as physics, a simulation is never reported as a robot, and a demonstration's success is never reported as a policy's success. The [seven levels](../reference/evidence.md) are one table, used by every screen, command and file.
- **Anyone can run it again.** Practice runs and physics rollouts write certificates. `cyberstudio verify` plays them again and compares.

## How a module guide is written

Each guide starts with what the module takes in and hands on, then goes through its screens in depth, with the numbers of the run so far and the evidence behind each. The in-depth text is the same text as `docs/IN_DEPTH.md` of the repository, pulled in when the manual is built, so the two cannot drift apart. At the end, each guide names the files of the package that belong to the module.
