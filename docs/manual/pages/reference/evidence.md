---
summary: The seven levels a number can carry, from a drawing to a real hand, and what to say before quoting one.
note: The seven levels a number can carry
nav: Evidence levels
kind: reference
source: docs/IN_DEPTH.md
---
# Evidence levels

Every number in CyberStudio carries the kind of evidence behind it. The levels are one table, used by every screen, command, tool and file. A number without its level is not a result.

> [!IMPORTANT]
> A practice-model number is never reported as physics. A simulation is never reported as a robot. A demonstration's success is never reported as a policy's success. The highest level, a real hand, is what the flow is built to reach. It has no record yet.

<!-- include: docs/IN_DEPTH.md#evidence-levels noheading -->

## Where the level shows up

| Place | How it says the level |
|---|---|
| A command | The first line of a report, for example `Evidence: surrogate · Parametric stand-in for practice. No physics.` |
| A certificate | The field `evidence`, which `cyberstudio verify` repeats |
| An MCP tool | In the answer, with the number. The handshake carries the rules for quoting it |
| A screen | A label next to the number, such as `RECORDED SIMULATION` or `physics_rollout` |
| The arena | One board per evidence level. Levels are never mixed on one board |

The levels in the code are `EVIDENCE_LEVELS`, returned by `GET /api/meta`.
