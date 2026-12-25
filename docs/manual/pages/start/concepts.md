---
summary: The dozen words the rest of the manual uses, each with what it is and where it lives.
note: The dozen words every other page uses
---
# Concepts

## The flow

Five modules take one recording to something the Studio remembers. CyberPhysics and CyberMimic are one step done side by side, with physics first: CyberPhysics hands CyberMimic the friction it fitted, and CyberMimic hands back policies and where they fail. A deployment step on a real CyberDex hand comes after. It is not built, and every screen draws it that way.

Two rules run through every module:

- **A number carries its evidence.** A practice-model number is never reported as physics, and a simulation is never reported as a robot.
- **Anyone can run it again.** Practice runs and physics rollouts write certificates, and `cyberstudio verify` plays them again and compares.

## Evidence level

Every number and every motion carries one of seven labels. A weaker level is never reported as a stronger one.

| Level | In one line |
|---|---|
| `keyframe_preview` | Scripted keyframes for illustration. No physics |
| `surrogate` | A parametric practice model. No physics, synthetic numbers |
| `kinematic_reference` | A person's motion moved onto the hand. Nothing has checked that the object follows |
| `teacher_replay` | States recorded from a scripted controller in a physics simulation. Not a trained policy |
| `physics_rollout` | A policy anyone supplies, run in a CPU physics simulation and re-run by whoever checks it |
| `policy_evaluation` | A trained policy run on its own in a physics simulation |
| `real_hardware` | Measured on a physical robot. None today |

The full table, with what is available at each level, is in [Evidence levels](../reference/evidence.md).

## Body

Two simulated CyberDex hands, 23 degrees of freedom each, and a folder: `BODY.yaml` for the embodiment, `MEMORY.md` for the practice log, `state.json` for the live state the page and the MCP server share, and the skills it has installed. An agent adopts a body by name. See [A body is a folder](../modules/cyberagent.md#a-body-is-a-folder).

## Skill and CyberHub

A skill is a folder with a manifest. It is either a **task** (the 12-stage chain) or a **policy** (one stage group). The manifest says which evidence levels the skill can back, and a validator enforces it. CyberHub is a folder of such folders, nine today. See [Skill packages](../modules/skill-packages.md).

## Practice and backend

Practice trains a skill and writes a report, a diagnosis into `MEMORY.md`, and a certificate. A **backend** does the training. `surrogate` is a practice model on the standard library that runs in seconds. `mimic` plans a CyberMimic run on a GPU machine and reads its evaluation back in.

## Certificate

A file that holds everything needed to repeat a run: the backend, the evidence level, the seed, the settings, a hash of the code that produced it, and a hash of the result. `cyberstudio verify <file>` repeats the run and compares. The agent that directed a run is on the certificate as declared, not checked, and is left out of the result hash, so the same seed gives the same result whoever runs it.

## Physics level

The one place where a policy of your own meets contact physics. A simulated CyberDex hand takes a small piece out of its box with three fingers, carries it and sets it down, following one recorded grasp of a person. It runs in MuJoCo on a laptop processor.

| Word | Meaning |
|---|---|
| **Level** | The task, its scene and its scoring. One today, `pinch` |
| **Cell** | One fingertip friction and one start of the piece. The level has 7 frictions and 9 starts: 63 cells |
| **Check** | A cell passes when the piece is **lifted**, **carried** and **placed**, each against the recording |
| **Policy** | A small correction to every joint target, written as data and never executed as code by the page or the server |
| **Run** | One policy scored on all 63 cells, kept with its certificate under a 12-character id |
| **Challenge** | One cell, opened as a task of its own. Its reference is `pinch-<rung>-<start>`, with `@<version>` when it was made with one version of the level |
| **Board** | The runs entered on this machine, each played again when the board is built |

## Task with a budget

A search that tries to do better on one challenge, inside a number of simulations a person allowed once. It measures the version it starts from, tries candidates, checks the best one again on the whole grid, and names how it ended: `goal_reached`, `already_met`, `candidates_tried`, `budget_reached`, `stopped` or `error`. It never keeps a version by itself. See the tutorial [Let the program try inside a budget](../tutorials/budgeted-task.md).

## Hand attribute

A named way for one hand to take an object, for example a tripod grasp from the top with a narrow opening. Each of the 24 attributes is tried on 16 objects, 20 trials per cell. A cell that cannot be tried says why. See [Read the hand attributes](../tutorials/attributes.md).

## Arena

A board per policy and one for the chain. The environment scores every entry again from the entry's own settings, and nobody picks the evaluation seed. Season 0 runs on the practice model and carries no ranking weight. See [Arena](../modules/arena.md).

## MCP server

The way an AI agent holds all of the above: a set of tools over the Model Context Protocol, on stdio (`cyberstudio mcp`) or over HTTP (`/mcp` while `cyberstudio run` is up). Each tool says whether it only reads. Being connected is not a result: a task says itself how it ended. See [MCP tools](../reference/mcp.md).

## The surfaces

| Surface | What it is | What it can do |
|---|---|---|
| The static copy | Every screen, published as files | Replays what was recorded. Simulates nothing, writes nothing |
| The local app | `cyberstudio run` | Everything the static copy does, plus simulation, the workspace, the arena and `/mcp` |
| The command line | `cyberstudio` | Everything, as text or `--json` |
| The MCP server | `cyberstudio mcp`, `/mcp` | The same things as tools for an agent |

The same challenge opens on all four. [Surfaces](../modules/first-screen.md) says what each place can and cannot do.
