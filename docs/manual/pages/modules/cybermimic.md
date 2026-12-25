---
screen: /mimic
summary: Learns one policy per step in physics simulation, puts the person and the policy on one clock, and reports where one step does not run on into the next.
note: One policy per step, and where the chain breaks
nav: CyberMimic
kind: guide
source: docs/IN_DEPTH.md
---
# CyberMimic: one step, one policy

A reference is only a motion until something has shown that the object follows. CyberMimic takes the 22 steps of the recording as references for two CyberDex hands and learns one policy for each, in physics simulation. Then it puts the person and the policy on one clock, measures how far the object is from its path, and reports where one step does not run on into the next. Those failures are what goes back to CyberPhysics.

| Takes in | Hands on | Screens | Today |
|---|---|---|---|
| The 22 steps as references, and the parameters CyberPhysics fitted | One policy per step, how it passed, and where the chain breaks | `/mimic`, with the tabs Hands, Whole body and Chain | 20 of 22 steps have a trained policy. 7 of the 21 joins between steps hold without a reset |

> [!NOTE]
> **Without it,** nothing has shown that a simulated hand can do what the person did.

> [!IMPORTANT]
> The policies shown on the screens were trained outside this repository, and their weights are not here. What the screens play are recorded runs. Making the trained steps re-runnable is the first item of the [next milestone](../project/milestones.md#next).

<!-- include: docs/IN_DEPTH.md#cybermimic-learn-a-policy-for-each-step noheading -->

## In the package

| Where | What |
|---|---|
| `cyberstudio/web/mimic.html` | The Hands, Whole body and Chain views |
| [`cyberstudio.backends.mimic`](../reference/python/cyberstudio.backends.mimic.md) | Prints the exact training and evaluation commands, and reads an evaluation log back in |
| [`cyberstudio.backends.base`](../reference/python/cyberstudio.backends.base.md) | What a practice backend is, and what its numbers are evidence of |

Commands: [`cyberstudio plan`](../reference/cli.md#cyberstudio-plan), [`cyberstudio ingest-eval`](../reference/cli.md#cyberstudio-ingest-eval) and [`cyberstudio backends`](../reference/cli.md#cyberstudio-backends). The path from `plan` to `ingest-eval` has not been run end to end on a GPU: only the command generation and the log parsing are checked.
