# Surfaces: where a visitor meets CyberStudio, and what each place can do

This page is an audit, written with the first screen (`/try`). For every place a person can meet CyberStudio it says what can be seen there, what can be changed, what is computed, what can be handed on, and whether a real hand moves. Where something is missing, the page says so.

Everything on these screens is simulation. No real hand is moved by anything in this repository.

## The places

| Place | Built from | What a visitor can see | What can be changed | What is computed | What can be handed on | Real hardware |
|---|---|---|---|---|---|---|
| The CyberOrigin website | Another repository. Nothing here writes to it | Not part of this audit | Not part of this audit | Not part of this audit | Not part of this audit | None |
| The static copy, `https://cyberorigin2077.github.io/CyberStudio/` | [`CyberAgent/packaging/pages.py`](../CyberAgent/packaging/pages.py), published by [`.github/workflows/pages.yml`](../.github/workflows/pages.yml) on a push to `main` that touches `CyberAgent/**` | Every screen of the flow, the first screen `/try/`, the level `/play/`, with the rollouts and the matrix that were made on the machine that built them | On `/try/`: which of the two recorded grips plays, and the size of the target circle. Nothing is stored | The object scenes step in the browser. The level and the hand attributes are not simulated: the copy has no program behind it | A link to a challenge, `/try/?c=<reference>&run=<run>`. The circle you chose is not in the link | None |
| The local app, `cyberstudio run` | [`CyberAgent/cyberstudio/server.py`](../CyberAgent/cyberstudio/server.py), the same screen files | The same screens, and the ones that write to disk: the workspace, the arena, the teacher replay | The same on `/try`. On `/play`: the policy. On `/attributes`: which cell runs again. In the workspace: the body and its practice | With numpy and mujoco installed: a grip run again on `/try`, a policy scored or searched on `/play`, a cell of the matrix. Without them the screens replay what ships and say what to install | A link, which opens on the same machine only. A certificate of a scored policy, which `cyberstudio verify` plays again. A clip of one rollout | `submit_real_eval` writes a ticket to a folder of this machine. No lab is connected and nothing is sent |
| The command line and MCP | [`CyberAgent/cyberstudio/cli.py`](../CyberAgent/cyberstudio/cli.py), [`mcp_server.py`](../CyberAgent/cyberstudio/mcp_server.py) | The same data as text or JSON | The same as the local app | The same as the local app | The same files | The same ticket, nothing more |

The first screen was added without moving anything: the Pipeline stays at `/`, and `/try` is one link away from it in both directions.

## The first screen

`/try` shows one hand, one piece and one circle, and asks one question: can you get this piece inside the circle?

![The first screen: the first grip fails, the other passes, then the circle is made stricter and the same run fails while the hand stays still](readme/try.gif)

A visitor does three different things there, and the page names each one.

| What the visitor does | What happens | What the page says | Where it works |
|---|---|---|---|
| Watches a grip, or switches to the other one | A rollout that was made with the level is replayed. Nothing is computed | `RECORDED SIMULATION`. The list of changes says "The hand moved" | Everywhere |
| Changes the target circle | The same rollout is judged again from the numbers that were measured in it. The hand, the piece and the clock stay where they are, and nothing is asked of any server | "Only the standard changed. The hand did not move." The verdict of the level stays on the page beside your own | Everywhere |
| Runs the grip again | The same policy is simulated now, on the machine that runs the app. The page then says whether every measured number matches the recording | `SIMULATED JUST NOW · THIS MACHINE` | The local app with numpy and mujoco |

The verdict is held back until the run was watched to its end, or skipped to its end. The circle cannot be changed before that.

A circle of your own changes no score. The level judges with its own 40 mm circle, and that verdict is shown next to yours for as long as the two differ. One click puts the circle of the level back.

On a phone the hand comes first, the verdict follows it, and the next step stays within reach at the bottom of the window:

![The first screen on a phone: watching the first grip, the other grip passing, and the same run failing a 10 mm circle of your own](readme/try-phone.jpg)

## A challenge and its reference

A challenge is one cell of the physics level: one fingertip friction and one start of the piece. It is described by [`cyberstudio/play/challenge.py`](../CyberAgent/cyberstudio/play/challenge.py) and answered at `GET /api/play/challenge`. The static copy carries the same answer as a file.

A reference is `<level>-<rung>-<start>`, with `@<version>` after it when the link was made with one version of the level. The version is the start of the hash a certificate of that level carries. `/try?c=<reference>` and `/play?c=<reference>` open the same cell.

A reference that cannot be opened is refused with the reason. It is never replaced by another task.

| Reason | When |
|---|---|
| `format` | The text is not a reference |
| `level` | This copy has no level of that name |
| `cell` | The level has no such cell, or this copy holds no rollout of it |
| `version` | The link was made with another version of the level, so the conditions and the scores may differ |

A run the link names and this copy lacks is said on the page, and the task stays the same.

## What is missing

- **One pair.** Rollouts ship for two cells of the 63. One cell has two rollouts that end differently under the same friction, start and rules: the recorded grasp copied as it is, which fails, and the same grasp with one correction found by random search, which passes. The other cell has one rollout, so the page shows it and says that there is no comparison. Every other cell can be played on your own machine and is refused on the first screen.
- **No action of your own on the first screen.** A visitor chooses between two recorded grips. A policy of your own, or of your agent, runs on the Play screen of the local app, not here.
- **One thing to change.** Only the target circle. The friction, the start and the other two checks are fixed on this screen.
- **The link does not carry the circle.** A link opens the challenge and the run with the circle of the level.
- **No real hand.** The mass and the friction of the piece are assumed. The rollouts were made on one machine with one version of MuJoCo. Whether two machines agree to the last digit has not been checked, which is why the page compares a run made now with the recording and says what it finds.
- **The website.** The first screen is not on the CyberOrigin website. Putting it there is a change in another repository.
