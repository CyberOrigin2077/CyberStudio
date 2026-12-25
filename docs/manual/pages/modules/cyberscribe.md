---
screen: /scribe
summary: Labels the recording, cuts it into steps where a touch starts and ends, and moves the motion onto CyberDex with a contact plan.
note: Labels, steps cut by touch, motion onto CyberDex
nav: CyberScribe
kind: guide
source: docs/IN_DEPTH.md
---
# CyberScribe: touch decides the cut

A recording of four minutes is one long motion, and no policy learns that in one piece. CyberScribe turns it into steps. The glove says where a contact starts and where it ends, so a step begins and ends with a touch and does not depend on what the camera can see. The motion is then moved onto CyberDex, and for the pinch that the physics module follows it comes with a contact plan: which pads touch, when and where.

| Takes in | Hands on | Screens | Today |
|---|---|---|---|
| The recording and its tactile signal | Labels, contact events, sub-clips cut by touch, and the motion moved onto CyberDex with a contact plan | `/scribe`, with the tabs Labels and To CyberDex | 39 sub-clips cut by touch, 22 steps moved onto CyberDex |

> [!NOTE]
> **Without it,** the cut would follow the camera, and the hand would get a motion with no statement of where it has to touch.

<!-- include: docs/IN_DEPTH.md#cyberscribe-annotate-cut-by-touch-move-onto-cyberdex noheading -->

## In the package

| Where | What |
|---|---|
| `cyberstudio/web/scribe.html` | The annotation panel, the cut by touch and the retargeting view |
| [`cyberstudio.engine`](../reference/python/cyberstudio.engine.md) | The 23 joints of a CyberDex hand, their limits and the preset poses |

The labels, the contact events and the retargeted motion ship as files that the screen replays. They were computed outside this package.
