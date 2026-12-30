---
screen: /pinch
summary: Asks of every value in the simulation where it comes from, fits what it can from the recording, and maps which grasps work at all.
note: Where every value of the simulation comes from
nav: CyberPhysics
kind: guide
source: docs/IN_DEPTH.md
---
# CyberPhysics: physics before policy

A policy trained in simulation is only as good as the simulation's physics: it learns whatever friction and mass the simulation was given. CyberPhysics asks one question of every value the simulation uses: where does it come from? It measures the simulation against one recorded grasp, fits the fingertip friction at which the replay carries the piece, keeps a ledger of 939 values with the origin of each, tries 24 named ways of taking an object on 16 objects, and probes materials against numbers known before the run. It also files its own failure: at the hand model's friction the recorded pinch does not lift its piece.

| Takes in | Hands on | Screens | Today |
|---|---|---|---|
| The motion on CyberDex, the glove signal, and the scenes with their objects | Fitted parameters for CyberMimic, a ledger of every value with its origin, and a matrix of which grasps work | `/pinch`, `/fit`, `/slide`, `/physics`, `/attributes`, `/inhand`, `/measure`, `/play` | Fingertip friction fitted from 0.3 to at least 0.7, in simulation |

> [!NOTE]
> **Without it,** a policy can pass in a simulation whose numbers nobody has asked about.

Two tutorials use this module: [Score a policy of your own](../tutorials/first-policy.md) and [Read the hand attributes](../tutorials/attributes.md).

<!-- include: docs/IN_DEPTH.md#cyberphysics-learn-the-physical-parameters noheading -->

## In the package

| Where | What |
|---|---|
| [`cyberstudio.play.level`](../reference/python/cyberstudio.play.level.md) | A physics level: one recorded grasp, its score grid and its fingerprint |
| [`cyberstudio.play.sim`](../reference/python/cyberstudio.play.sim.md) | The level in CPU MuJoCo: a floating-wrist CyberDex hand follows the reference, a policy adds a small residual |
| [`cyberstudio.play.policy`](../reference/python/cyberstudio.play.policy.md) | The policy format: data, never code |
| [`cyberstudio.play.run`](../reference/python/cyberstudio.play.run.md) | Scoring, the certificate and its check, the replay and the random search |
| [`cyberstudio.play.challenge`](../reference/python/cyberstudio.play.challenge.md) | One cell of the level as something a person can open and hand on |
| [`cyberstudio.play.task`](../reference/python/cyberstudio.play.task.md), [`play.attempts`](../reference/python/cyberstudio.play.attempts.md) | A search inside a budget, and the index of every attempt with the version that is kept |
| [`cyberstudio.play.board`](../reference/python/cyberstudio.play.board.md), [`play.public`](../reference/python/cyberstudio.play.public.md) | The local board, and the mechanics of the public one |
| [`cyberstudio.attributes`](../reference/python/cyberstudio.attributes.md) | Hand attributes: `spec`, `shapes`, `grasp`, `scene`, `matrix`, `catalog` |

MCP tools: the [physics level](../reference/mcp.md#physics-level) and [tasks with a budget](../reference/mcp.md#tasks-with-a-budget). Commands: [`cyberstudio play`](../reference/cli.md#cyberstudio-play) and [`cyberstudio attributes`](../reference/cli.md#cyberstudio-attributes).
