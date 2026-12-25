---
screen: /memory
summary: Keeps what the runs taught as procedures an agent can follow, and the chain of decisions that led from the recording to the trained steps.
note: What the runs taught, kept as procedures
nav: CyberMemory
kind: guide
source: docs/IN_DEPTH.md
---
# CyberMemory: what is kept comes back

Every run teaches something the next run should not have to learn again: where to cut, which grip to change, what to check first. CyberMemory keeps it in two forms. Experience is written as procedures an agent can follow: when it applies, what to check, what to change, when to accept. The chain keeps the decisions that led from the recording to the trained steps. Each deposit is a file with a schema, and one that does not validate is not returned as memory.

| Takes in | Hands on | Screens | Today |
|---|---|---|---|
| What CyberPhysics and CyberMimic found, and the corrections made on the way | Procedures and a chain of decisions that the next annotation can read | `/memory` | 18 rules in 3 procedures, and 1 chain of decisions |

> [!NOTE]
> **Without it,** every correction is paid for again on the next recording.

So far the corrections behind the rules came from people, and every rule rests on one recording. The test of this module is how many of those corrections a second recording no longer needs.

<!-- include: docs/IN_DEPTH.md#cybermemory-keep-what-was-learned noheading -->

<!-- include: docs/IN_DEPTH.md#deploy-the-step-everything-is-built-for -->

## In the package

| Where | What |
|---|---|
| [`cyberstudio.cybermemory`](../reference/python/cyberstudio.cybermemory.md) | Reads the deposits, validates each against its schema, and returns the ones that hold |
| `cyberstudio/web/memory.html` | The Memory screen |
| `GET /api/memory` | The deposits that validate, and the problems of those that do not. See the [HTTP reference](../reference/http.md) |

A body has a memory of its own as well: `MEMORY.md` in its folder, which practice adds to. That file is described under [CyberAgent](cyberagent.md#a-body-is-a-folder).
