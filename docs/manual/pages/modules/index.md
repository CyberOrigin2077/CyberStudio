---
summary: Five modules in a row, the agent side next to them, and the screen each one opens. Start here to find the guide for the part you work on.
nav: Overview
kind: guide
---
# Modules

CyberStudio is a flow. A recording of a person comes in at one end, and what was learned stays at the other. Each module is there because the one after it cannot do its work without it.

<div class="flow">
<a href="cyberdata.md"><i>01</i><b>CyberData</b><span>One recording, followed all the way</span></a>
<a href="cyberscribe.md"><i>02</i><b>CyberScribe</b><span>Touch decides the cut</span></a>
<a href="cyberphysics.md"><i>03</i><b>CyberPhysics</b><span>Physics before policy</span></a>
<a href="cybermimic.md"><i>03</i><b>CyberMimic</b><span>One step, one policy</span></a>
<a href="cybermemory.md"><i>04</i><b>CyberMemory</b><span>What is kept comes back</span></a>
<a href="cybermemory.md#deploy-the-step-everything-is-built-for" class="open"><i>05</i><b>Deploy</b><span>The last step, not built yet</span></a>
</div>

## The flow

| Module | Takes in | Hands on | Screens | Today |
|---|---|---|---|---|
| [**CyberData**](cyberdata.md) | Recordings of people at work | One recording filed under its scene type, five streams on one clock, and a 3D twin of its room | `/data`, `/scene` | 1 recording followed through the flow, of 6 scene types |
| [**CyberScribe**](cyberscribe.md) | The recording and its tactile signal | Labels, contact events, sub-clips cut by touch, and the motion moved onto CyberDex with a contact plan | `/scribe` | 39 sub-clips cut by touch, 22 steps moved onto CyberDex |
| [**CyberPhysics**](cyberphysics.md) | The motion on CyberDex, the glove signal, and the scenes with their objects | Fitted parameters for CyberMimic, a ledger of every value with its origin, and a matrix of which grasps work | `/pinch`, `/fit`, `/slide`, `/physics`, `/attributes`, `/measure` | Fingertip friction fitted from 0.3 to at least 0.7, in simulation |
| [**CyberMimic**](cybermimic.md) | The 22 steps as references, and the parameters CyberPhysics fitted | One policy per step, how it passed, and where the chain breaks | `/mimic` | 20 of 22 steps have a trained policy. 7 of the 21 joins hold without a reset |
| [**CyberMemory**](cybermemory.md) | What the two before it found, and the corrections made on the way | Procedures and a chain of decisions that the next annotation can read | `/memory` | 18 rules in 3 procedures, and 1 chain of decisions |
| **Deploy** | Everything before it | A step on a real CyberDex hand | An empty card | Not built. Steps run on a real hand: 0 |

CyberPhysics and CyberMimic are one step, done side by side, with physics first. Down goes the fingertip friction that CyberPhysics fitted. Up come the policies that CyberMimic trained, and where they fail.

## Next to the flow

| Guide | What it covers |
|---|---|
| [**CyberAgent**](cyberagent.md) | The part an AI agent holds: a body as a folder, practice, certificates, the arena, the MCP tools and the command line |
| [**The first screen**](first-screen.md) | Where a visitor meets CyberStudio: one grasp on `/try`, the level, the workspace, and what each place can and cannot do |
| [**Arena**](arena.md) | Boards scored by the environment: the units, the seven rules, the entry file and the known limits |
| [**Skill packages**](skill-packages.md) | The one format shared by teacher production, training, replay and the workspace |

## Two rules that run through every module

- **A number carries its evidence.** A practice-model number is never reported as physics, a simulation is never reported as a robot, and a demonstration's success is never reported as a policy's success. The [seven levels](../reference/evidence.md) are one table, used by every screen, command and file.
- **Anyone can run it again.** Practice runs and physics rollouts write certificates. `cyberstudio verify` plays them again and compares.

## How a module guide is written

Each guide starts with what the module takes in and hands on, then goes through its screens in depth, with the numbers of the run so far and the evidence behind each. The in-depth text is the same text as `docs/IN_DEPTH.md` of the repository, pulled in when the manual is built, so the two cannot drift apart. At the end, each guide names the files of the package that belong to the module.
