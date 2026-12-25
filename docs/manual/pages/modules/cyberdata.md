---
screen: /data
summary: The recording of a person and a 3D twin of its room. Every later module points back at a frame of it.
note: One recording, five streams, a 3D twin of its room
nav: CyberData
kind: guide
source: docs/IN_DEPTH.md
---
# CyberData: one recording, followed all the way

A hand learns a task from the way a person does it, so the first thing that has to hold is the record of the person. CyberData files each recording under the scene people work in, keeps its five streams (head camera, body, hands, touch and labels) on one clock, and rebuilds the room as a 3D twin. The library goes for depth before breadth: one session goes through every module before a second one is added.

| Takes in | Hands on | Screens | Today |
|---|---|---|---|
| Recordings of people at work | One recording filed under its scene type, five streams on one clock, and a 3D twin of its room | `/data` (Library), `/scene` (Scene) | 1 recording followed through the flow, of 6 scene types |

> [!NOTE]
> **Without it,** a result further down has nothing to be checked against.

<!-- include: docs/IN_DEPTH.md#cyberdata-the-recording-and-its-room noheading -->

## In the package

| Where | What |
|---|---|
| `cyberstudio/web/data.html`, `scene.html` | The Library and the Scene screens |
| `cyberstudio/web/assets/` | What the screens replay and draw |
| [`cyberstudio.server`](../reference/python/cyberstudio.server.md) | Serves the screens, and `GET /api/media` for large recordings kept outside the package |

The recording is data, not code: this module has no Python of its own beyond what serves it. The [data contracts](../reference/formats.md) say what each file holds.
