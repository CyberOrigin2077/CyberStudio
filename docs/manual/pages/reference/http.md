---
summary: Every address the local app answers, with its arguments and what it returns.
note: {routes} addresses the local app answers
nav: HTTP addresses
kind: reference
source: CyberAgent/cyberstudio/server.py
---
# HTTP addresses

`cyberstudio run` starts a local app on `http://127.0.0.1:8791`. It serves the screens, and it answers the addresses on this page with JSON. The pages of the app use these addresses, and so can a script.

<!-- generate: routes -->

> [!WARNING]
> The app has no password. On `127.0.0.1` only programs on your machine reach it. With `--host 0.0.0.0` or a tunnel, anyone who can reach the address can drive the hands and read and write the files of these bodies. Do not expose it on a public address.

## How it answers

- An answer is JSON. An error is JSON with an `error` in plain words, and the status says what kind: `400` for a request that cannot be done as asked, `404` for something that is not there, `409` with a `code` when a task is already running (`busy`) or a key already names another request (`key_conflict`), `503` with `physics_missing` when `numpy` and `mujoco` are not installed.
- A `GET` reads. A `POST` takes a JSON body and may write under the home folder of this copy.
- Addresses that act for a person on this machine (starting, stopping and resuming a task, keeping a version, going back) check where the request comes from. A page of another site is answered with `403`.
- Most addresses that work on a body take `body`, the name of the body. Left out, it is `Adam`.

## Screens

| Address | Screen |
|---|---|
| `/` | The Pipeline screen |
| `/try` | The first screen: one grasp and its verdict |
| `/play` | The physics level |
| `/attributes` | The hand attributes |
| `/challenges`, `/objects/challenge` | Task catalogue and local object trials |
| `/physics/pour-study` | The Pour, a synchronized camera and render comparison |
| `/mimic/bench` | CyberHand-Bench demonstration browser |
| `/workspace` | The workspace of a body |
| `/data`, `/scene` | CyberData: the library and the room |
| `/scribe` | CyberScribe |
| `/pinch`, `/fit`, `/slide`, `/physics`, `/physics/recordings`, `/measure` | CyberPhysics |
| `/mimic` | CyberMimic |
| `/memory` | CyberMemory |
| `/arena`, `/replay` | The arena, and the teacher replay |
| `/manual/` | This manual. An app started from a checkout builds it when a page is first asked for. `CYBERSTUDIO_MANUAL` names a copy you built yourself. An app with neither answers with a page that links to the manual online |

A screen also answers with a slash at its end, `/try/` as well as `/try`, so a link written for the static copy opens in the local app too.

## The physics level

These need no body. The ones that simulate need `numpy` and `mujoco`. All of them take `level`; left out, it is the one level that ships.

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/play/level` | | The level: what a policy sees and moves, the policy format, the score grid, the runs kept here |
| `GET /api/play/challenge` | `c` | Without `c`, the cells that can be opened as one challenge. With `c`, that challenge. A reference this copy cannot open is answered with `404` and the reason, never with another challenge |
| `GET /api/play/policy` | `run` | The policy of a run kept here, as data. Without `run`, the reference: a policy that changes nothing |
| `GET /api/play/replay` | `run`, `start`, `rung` | One rollout to watch: the frames, the checks and the verdict, at one start and one rung of the friction ladder |
| `GET /api/play/exact` | `c`, `run` | The end of one version in one cell at full precision: `final_xy_mm` and `final_speed_mm_s` to three decimals, and the checks that hold. A rollout that is kept holds one decimal, so a number that reads on the line of a circle is placed by this. One simulation, answered from memory when asked again (`simulations` is then 0). Without `run`, the version that is kept |
| `GET /api/play/explain` | `c`, `run`, `circle` | Why one version fails one challenge: the three checks, the first one that fails, the step where it breaks, the possible causes marked as guesses, and what a rollout does not sample. Without `run`, the version that is kept |
| `GET /api/play/board` | | The board of this machine. Every entry is played again |
| `GET /api/play/public` | | The public board, or where it would be and why it cannot be read |
| `GET /api/play/attempts` | `c`, `body` | Every score made here for a challenge, and the version that is kept |
| `POST /api/play/run` | `policy` or `run`, `c` | Score a policy written as data on the whole grid. Returns the run, the score and the file of its certificate |
| `POST /api/play/search` | `rollouts`, `seed`, `policy` or `run`, `c` | A random search for a policy, at most 1,500 rollouts, then a score of what it found |
| `POST /api/play/submit` | `policy` or `run`, `author`, `public` | Enter a policy on the board of this machine. With `public`, return the link of an entry and post nothing |
| `POST /api/play/pack` | `c`, `run`, `circle_mm` | One result as a challenge package: the name of the file, its hash and its bytes in `data_base64`, for the page to save. A version with no score here yet is scored first. Nothing is sent |
| `POST /api/play/pack/check` | `data_base64`, `rerun` | Check a package someone handed over. It is read first; with `rerun` the policy is played again here. `state` is `reproduced`, `differs`, `not_checked` or `refused`, with `reason`, `say` and the steps. Nothing in a package is executed |

## Tasks with a budget

A task is a search inside a grant, on one challenge. One runs at a time on a machine. [Let the program try inside a budget](../tutorials/budgeted-task.md) walks through these.

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/play/task/plan` | `c`, `rollouts`, `candidates`, `circle_mm`, `start_run`, `body`, `mode`, `controller` | What a task would do, said before it is allowed: the goal, what may change, where it starts, what it searches (`mode` is `cell` or `grid`, `objective` is `cell_v1` or `grid_v1`), who decides (`controller` is `search`: a fixed rule of this program, not an agent; or `codex`: a session of Codex on this machine, in `cell` with 300 simulations only), the budgets on offer, for `cell` the most it can spend (`spend`), and `context_id`, a short name for this goal and this controller. Nothing runs |
| `GET /api/play/task` | `id`, or `c` and `body`; `after_seq` with `id` alone | One task by its id, or the last task of a challenge with the task that is running now and the version that is kept. With both `id` and `c`, that task of that challenge, and for a finished one the steps on offer: keep the new version, go back one version, try again. With `id` and `after_seq`, also the events numbered after it (`events`, `next_seq`, `has_more`, and `gap` when events between are no longer kept) |
| `POST /api/play/task` | `c`, `rollouts`, `key`, `candidates`, `circle_mm`, `seed`, `start_run`, `body`, `mode`, `context_id` | Start a task. The same `key` returns the same task and starts nothing. `409` with `code: key_conflict` and `task` when that key already started a task with another goal or budget. With `context_id`, refused when the goal is no longer the one the plan named. `409` with `code: busy` and `busy` when a task for another goal is running: another challenge, or this one with another circle, start or `mode`. A task in the cell of the goal also says `evidence_status` (`verified_simulation`, `inconclusive` or `unverified`), `detail_code` when it paused (`scope_limit`: the grip it started from fails before the release) and `evidence`, the measurements of every round. With `controller: codex` the request is taken only from a page of this program in a browser on this machine that holds a grant (see `/api/agent/grant`): it carries `c`, `circle_mm`, `start_run`, `body`, `key`, `context_id` and nothing else, and `403` says what is missing. Such a task says `agent` (who decided, the model, the requests used of 6), `model_requests`, and when it paused `pause_reason` |
| `POST /api/play/task/stop` | `id` | Stop a running task. What it finished is kept |
| `POST /api/play/task/resume` | `id` | Go on inside the same grant, with what is left of it |
| `POST /api/play/keep` | `c`, `run`, `task`, `body` | Make one run the version this challenge starts from. With `task`, a version that task found to be no better is refused |
| `POST /api/play/undo` | `c`, `body` | Go back one version. The one before was not deleted |

## Hand attributes

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/attributes/pick` | | The matrix that ships, with its sums and the reason for every cell that could not be tried |
| `POST /api/attributes/cell` | `object`, `attribute`, `search` | One cell run again on this machine, next to the counts that ship. Needs `numpy` and `mujoco` |

## Local challenges and experiments

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/experiments` | `task`, `q`, `limit` or an exact `name` | Lists saved local results or reads a single record. No model or simulation runs. |
| `GET /api/handbench/board` | `task` from A1 to A5 or `all` | Reads the local known-layout board, evaluator readiness and instructions to paste into Codex. Starts no job. |
| `GET /api/handbench/report` | `run` from a board row | Downloads the local submission summary and evaluator receipts as JSON. Only the local evaluation runner creates entries. |
| `GET /api/object-trial` | `object`, optionally `experiment` | Available grasps and previously saved trials for one supported object. |
| `POST /api/object-trial` | Local object trial form | Tests the chosen settings or searches the allowed settings on this machine. |
| `GET /api/codex-play` | `id` or `check=1` | Shows session status or checks local Codex availability. |
| `POST /api/codex-play` | One-session consent and the selected challenge, seed, model and rounds, or a stop request | Starts or stops a local Pinch policy session. Uses the signed-in model service. Board entry is separate. |

## The flow and its data

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/flow` | | How the run stands at each module, and what CyberPhysics and CyberMimic exchange |
| `GET /api/memory` | | The deposits of CyberMemory that validate, and the problems of those that do not |
| `GET /api/physics/parameters` | | The ledger of parameters, as a download |
| `GET /api/physics/objects` | | The scenes and their objects, as a download |
| `GET /api/reference` | `skill`, `stride` | The teacher reference of a skill, drawn from recorded simulation states |
| `GET /api/media` | | The names of the large recordings kept outside the package, so a page can ask before it loads one |
| `GET /api/meta` | | The joints and their limits, the poses, the skills of the hub, the evidence levels, the backends, the version, and the MCP settings of this copy |

## A body

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/bodies` | | The names of the bodies on this machine |
| `GET /api/state` | `body` | The state of a body, the files it has, and where its folder is |
| `GET /api/report` | `body` | The latest practice report |
| `GET /api/file` | `body`, `path` | One file of a body. Without `path`, `MEMORY.md` |
| `POST /api/file` | `body`, `path`, `content` | Write one file of a body |
| `POST /api/adopt` | `name` | Make a body, or switch to it |
| `POST /api/pose` | `body`, `hand`, `pose` or `joints_deg` | Drive `left`, `right` or `both` hands to a named pose or to 23 joint angles |
| `POST /api/stage` | `body`, `stage` | Replay one stage, one group or the whole chain |
| `POST /api/skills/install` | `body`, `skill_id` | Install a skill package into a body |
| `POST /api/practice` | `body`, `skill_id`, `seed`, `rounds`, `trials_per_round`, `backend` | Practice. Writes the report, the memory and the certificate |
| `POST /api/ingest_eval` | `body`, `skill_id`, `log`, `checkpoint` | Read an evaluation log of a physics training back in |
| `POST /api/chat` | `body`, `message`, `challenge`, `intent`, `grant`, `key`, `carried` | The chat of the workspace. With a challenge it does seven things: reproduce, explain, improve, compare, keep, undo, stop. `carried` holds the grip and the circle that came with the challenge (`{"run": ..., "circle_mm": ...}`): explaining and improving read them |
| `POST /api/real_eval` | `body`, `skill_id`, `requester` | Export a real-robot test package: a local file. Nothing is sent anywhere |
| `POST /api/feishu_report` | `body`, `user_id` | Send the report through the optional chat channel, when one is set up on this machine |
| `GET /api/clip` | `body` | The last clip recorded for a body, as a download |
| `POST /api/clip` | `body`, `label` | Save a clip. The body of the request is the video itself, not JSON |

## Arena

| Address | Arguments | What it answers |
|---|---|---|
| `GET /api/arena` | `season`, `unit` | The boards, the rules and the known limits |
| `POST /api/arena/submit` | `body`, `unit`, `author` | Enter a unit with the settings the body last practiced. The environment scores them |

## Agents and events

| Address | Arguments | What it answers |
|---|---|---|
| `/mcp` | | The MCP tools over HTTP: `POST` a JSON-RPC request and get one JSON reply. `GET` and `DELETE` are answered as the protocol asks |
| `GET /api/connect/check` | `client` | How far one AI app got, in five steps: installed, configured, starts, connected, can execute. Without `client`, Claude Code |
| `GET /api/agent/targets` | | The AI apps this program can start a session of to decide the rounds of a task. Today one, Codex: `available`, and when not `reason_code` and `reason`; its version and the versions it was run against; the kind of account and the plan; what a started session holds (`isolation`); the grant of this browser with its `scope`, the amounts of a day and what is left of them. Asks no model anything. Answered to a browser on this machine only, and gives it the cookie and the `token` a change needs |
| `POST /api/agent/grant` | `target`, `kind` | Allow it from this browser, for one task (`once`) or for seven days (`days`). The scope is fixed by the program and is not sent: one cell, the wrist at the release, 300 simulations, 6 model requests and 600 seconds for a task, one task at a time, 900 simulations and 18 model requests a day. Needs the page's own origin, the cookie and the token in `X-CyberStudio-Token`; any other field is refused |
| `POST /api/agent/revoke` | `target` | Take back what this browser allowed, and stop the task that runs on it (`stopped`) |
| `GET /api/events` | | What was done on the first screen, as counts and rates, from the file of this machine |
| `POST /api/events` | an event | Note one event. An event is a name and values from fixed lists. See [Events](events.md) |

## Files

`/assets/...` serves the files of the screens. `/media/<name>` serves a large recording kept outside the package, by its file name only.
