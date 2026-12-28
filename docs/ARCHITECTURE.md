# Architecture

## Components

```text
 agent (desktop app, plugin, MCP client) person (browser, terminal)
            │  MCP over stdio or HTTP /mcp        │  HTTP / CLI
            ▼                                     ▼
 ┌─────────────────────────────── CyberAgent ───────────────────────────────┐
 │  mcp_server.py   server.py + web/   cli.py                               │
 │        └──────────────┬─────────────────┘                                │
 │                 workspace.py     one folder per body: BODY.yaml,         │
 │                       │          MEMORY.md, state.json, skills/, clips/  │
 │          ┌────────────┼──────────────┐                                   │
 │   backends/        skillpack.py    report.py, certs.py, arena.py         │
 │   surrogate        hub/ (CyberHub)                                       │
 │   mimic ─ ─ ─ ─ ─ ─ plan + ingest only                                   │
 └──────│───────────────────────────────────────────────────────────────────┘
        ▼  commands a person runs on a GPU machine
   CyberMimic (mjlab + MuJoCo Warp + PPO)  ──  eval log  ──►  cyberstudio ingest-eval
```

The offline showcase of recorded whole-body skills is a separate repository, `CyberOrigin2077/CyberStudioWeb`. It shares the evidence rules below, and `tools/pipeline/room.py` reads its `human` clip to build the Scene view of CyberData. Nothing else is shared.

## CyberAgent modules

| Module | Role |
|---|---|
| `paths.py` | Where state lives: `CYBERSTUDIO_HOME`, else the source checkout, else `~/.cyberstudio`. A copy installed as a plugin always uses `~/.cyberstudio` |
| `skillpack.py` | Reads and validates skill packages and teacher references. Standard library only, including the `.npz` reader |
| `engine.py` | The surrogate practice model, the 12-stage chain, hand-off diagnosis, result hashing |
| `backends/` | `surrogate` runs locally. `mimic` writes the training plan and parses the evaluator's output |
| `workspace.py` | One body: files, practice records, certificates, clips, physics evaluations, local tickets |
| `certs.py` | Re-runs a certificate and compares the result, the printed numbers, and the skill author and version |
| `play/` | The physics level. `level.py` reads a level and hashes its code and files (standard library only, so the level can be described without physics). `sim.py` steps one rollout in MuJoCo, `policy.py` reads a policy written as data or loads one written as code, `run.py` scores a policy on the grid, writes and re-runs certificates and records a rollout for the page, `board.py` keeps the local board. Needs `numpy` and `mujoco`, which nothing else in the package does |
| `attributes/` | Hand attributes: named ways for one hand to take an object, each tried on every object of the package's scenes. `spec.py` holds what is tried and how it is scored, `catalog.py` reads the matrix that ships and counts it (both standard library only). `scene.py`, `shapes.py`, `grasp.py` and `matrix.py` build the scene of one object, solve the hand shapes, plan and roll out one grasp, and run a cell or the whole matrix; they need `numpy` and `mujoco` |
| `arena.py`, `seasons/` | Stage-level arena: entry files, scores recomputed from an entry's settings, boards per evidence level. See [ARENA.md](ARENA.md) |
| `report.py` | The practice report as text plus attachments, for any channel |
| `feishu.py` | Optional: sends the report through `lark-cli`. The recipient comes from an argument, `CYBERSTUDIO_FEISHU_USER_ID`, or an untracked `config.json` |
| `server.py`, `web/` | Local HTTP API and every screen: the pipeline (`/`), the screens of the flow with the views they open into (CyberPhysics: the pinch at `/pinch` with its friction fit at `/fit`, the objects at `/physics/recordings`, the material probes at `/physics`, the level at `/play`, the hand attributes at `/attributes`; CyberMimic: hands and whole body at `/mimic`, the chain at `/measure`), and three pages of the practice model that no screen links to (the bench at `/workspace`, `/replay`, `/arena`). Serves video in byte ranges, and files from `media/` in the home folder at `/media/<name>` (`/api/media` lists them) |
| `cybermemory.py`, `memory/` | CyberMemory: the deposited skills and chains, their validation, and the index `/api/memory` returns |
| `mcp_server.py` | 28 tools as JSON-RPC, over stdio and over HTTP (`/mcp` on the workspace server, one JSON reply per request, no password). Records the connected client's name from the handshake, sends the rules for quoting a number with it, and marks each tool as read-only or not |
| `connect.py` | `cyberstudio connect`: adds this copy's server to the Claude and ChatGPT desktop apps and to Claude Code. `--check` says in five steps how far one client got: installed, configured, starts, connected, can execute |
| `intent.py`, `play/chat.py` | What a chat message asks for on a physics challenge, read with a short fixed vocabulary (reproduce, explain, improve, compare, keep, undo, stop), and the answer to each. Nothing is started by a word the reader does not know |
| `play/task.py`, `play/attempts.py` | A task with a budget on one challenge: it measures the kept version, searches, checks the best candidate again and names how it ended. Its state is a file, so a page finds it after a refresh and another program can stop it. `attempts.py` lists the runs of one challenge and which one is kept |
| `play/explain.py`, `play/pack.py`, `play/software.py` | `explain.py` says why one version fails one challenge from what the rollout measured: the first check that fails, the step, the possible causes marked as guesses, and what is not sampled. `pack.py` writes one result as a challenge package (five JSON documents, no code) and checks one from another machine by reading it and playing the policy again. Nothing in a package is executed. `software.py` reads which MuJoCo release this machine has and which one recorded the runs that ship, so a difference is said with the command that installs the same one |
| `vocab.py` | One set of words for the five kinds of evidence a screen shows and for what a button does. `web/assets/vocab.js` is written from it |
| `cli.py` | The `cyberstudio` command |

## The flow

Five modules take one recording to something the Studio remembers. CyberPhysics (physical parameter learning) and CyberMimic (policy learning from references) are one step done side by side, CyberPhysics first: each hands the other what it has, and both deposit into CyberMemory. A deployment step on the CyberDex hand comes after; it is not built and is shown as a placeholder. Each module has a screen; all are served by `server.py` and sit in one shell: `web/assets/shell.css` and `flow.js` draw the title bar (the steps, each coloured from `/api/flow`, which says how the followed sub-clip stands there, what the two parallel modules exchange under `loop`, and that `deploy` is not built) and the bar of the current module with its views. `flow.css` holds the docked panes of the flow screens. The 3D pages (bench, teacher replay, material probes) load `shell.css` only and fill the room under the two bars.

| Stage | Screen | Reads | Written by |
|---|---|---|---|
| CyberData | `/data` | `web/assets/cyberdata.json` (scene types), `scribe-segments.json` | hand-written, `tools/pipeline/export_web.py` |
| CyberData · Scene | `/scene` | `web/assets/scene/f501-room.json` and `.bin` (`cyberstudio.scene/v1`): the room, furniture and objects of the showcase twin as meshes, the poses of the 11 bodies that move, the recorded 64 joints of the person, and which objects move in which subtask. `scribe-segments.json` for the subtasks | `tools/pipeline/room.py`, from the showcase's `human` clip |
| CyberScribe | `/scribe` | `web/assets/scribe/`: body and tactile signals, hand landmarks, labels, contact events, sub-clips, the retarget report | the recording bundle, `annotate.py`, `retarget.py`, `export_web.py` |
| CyberPhysics · Pinch | `/pinch` | `scribe-sim.json`: glove contact and simulated contact per site, forces, object height, gates. `scribe-twin.json` and `.bin`: the person's hand, the object and CyberDex in one frame and on one clock, drawn in the browser by `web/assets/twin.js` | `simenv.py`, `twin.py`, `export_web.py` |
| CyberPhysics · Friction fit | `/fit` | `scribe-fit.json` (`cyberstudio.physics_fit/v1`): the grid of fingertip friction and object mass, the baseline, the fitted value, and the replay at it | `identify.py` |
| CyberPhysics · Play | `/play` | `/api/play/level` (the level, the runs of this machine), `/api/play/replay` (one rollout of a policy written as data, simulated when asked), `/api/play/board`; it posts to `/api/play/run`, `/api/play/search` and `/api/play/submit`. The scene is the one of the Pinch screen, with the rollout written into it. Without `numpy` and `mujoco`, and in the static copy, it replays the rollouts in `web/assets/play/` | `cyberstudio/play/`, `tools/pipeline/level.py` |
| CyberPhysics · Attributes | `/attributes` | `/api/attributes/pick`: the matrix of `web/assets/attributes/pick.json` with its sums, and whether this machine can simulate. It posts to `/api/attributes/cell`, which runs one cell again and compares it with the shipped one. The pictures and clips of the cells are in `web/assets/attributes/`. Without `numpy` and `mujoco`, and in the static copy, it shows the matrix as it was made | `cyberstudio/attributes/`, `tools/attributes/build.py` |
| CyberPhysics · Objects | `/physics/recordings` | `web/assets/physics/live/`: per scene `data/SCENE.json` with its MuJoCo model and poses, `grips.json` (the grasp poses of the rig), `data/downloads.json` and `downloads/` (object and scene archives), `web/assets/physics/SCENE-parameters.json` (every value of the run with its origin, confidence and evidence, read through `/api/physics/parameters`), stepped in the browser by the MuJoCo WebAssembly runtime in `vendor/` | the delivered scene assets |
| CyberPhysics · Diag | `/physics` | `web/assets/physics/`: `lab.json.gz`, `xmas.json.gz`, and `soft.json.gz` (the deformable-object probes, listed under both scenes) | `tools/physics/build.py` |
| CyberMimic · Hands, Whole body | `/mimic` | `web/assets/f501/`: `steps.json`, `room.json` with `motion-NN.bin` (hands), `body.json` with `body-TASK-HANDS.bin` (whole body) and the clips of the person, `web/assets/salon/` (the room and `salon.js`, which draws both), `scribe-reference.json` and the replay of the pinch (last row of Hands) | `steps.py`, `hands.py`, `body.py`, `salon.py`, `simenv.py` |
| CyberMimic · Chain | `/measure` | `web/assets/f501/`: `steps.json` (`cyberstudio.f501.steps/v1`: per step the policy, how it passed, its training curve, the error per frame, whether it runs on into the next step), `room.json` and `room.bin` (hands and things, drawn in the room of `web/assets/salon/`), `motion-NN.bin` (camera and poses per frame), `person-NN.mp4` with the same number of frames | `steps.py`, `hands.py`, `salon.py` |
| CyberMemory | `/memory` | `/api/memory` | `deposit.py`, `steps.py`, validated by `cybermemory.py` |

`tools/pipeline/run.py` runs the eight steps (load, annotate, retarget, replay, measure, fit, twin, deposit) on one sub-clip. It needs numpy, scipy and mujoco and reads the CyberDex model from `CyberMimic/`. The package itself stays standard-library only: it serves what the run wrote.

`tools/pipeline/action_reference.py` is a study next to the chain, not a step of it. It turns the reference into the commands that make the position servos reach it (inverse dynamics, then iLQR over the whole trajectory, on the hand alone with contacts off) and replays them with the piece on the wrist servo of the hand model. It writes `out/action_<episode>.json` (`cyberstudio.action_reference/v1`) and the commands next to it, and nothing the Studio serves. `simenv.HandObjectEnv` takes the commands and the wrist gains as arguments; without them it is the shipped replay, step for step.

`tools/pipeline/hands.py` and `steps.py` bring in the 22 steps from a delivered training package. Their runs are recorded rollouts of policies that were trained outside this repository, 20 of 22 steps; the weights are not here and the rollouts are not entries of the arena.

The replay of the pinch is the retargeted reference followed by joint servos in CPU MuJoCo with no residual, so its evidence level is `teacher_replay`. The fit is a fit in simulation to one recording: it gives a lower bound on fingertip friction at an assumed mass, and the replay at the hand model's own friction stays the gate. A skill whose gates did not all pass cannot be deposited as a success: `cybermemory.validate_skill` refuses it.

The system is English only. `tests/test_packaging.py` fails if a file in `CyberAgent/` holds Chinese text.

## Plugin shell

The folder `CyberAgent/` is also an agent plugin. Every manifest starts the same server, `python3 run.py mcp`, with `CYBERSTUDIO_PLUGIN=1`.

| File | Read by | How the plugin folder is found |
|---|---|---|
| `plugin.json`, `mcp.json` | Clients that follow the Agent Plugins layout | `${PLUGIN_ROOT}` |
| `.claude-plugin/plugin.json` | Claude Code | `${CLAUDE_PLUGIN_ROOT}` |
| `.codex-plugin/plugin.json`, `.codex-plugin/mcp.json` | Codex | Codex substitutes no variable, so the server sets `"cwd": "."`, which Codex resolves against the plugin folder |
| `gemini-extension.json` | Gemini CLI | `${extensionPath}` |
| `skills/cyberstudio/SKILL.md` | All of them | The skill file that tells an agent what the tools are and what it may claim |

## Packages and desktop apps

`packaging/build.py` writes four files into `dist/`: the wheel, its source distribution, a `.mcpb` bundle for the Claude desktop app (the package files of the wheel, `run.py`, a manifest and an icon) and an installer archive (`install.sh`, a double-click wrapper for macOS, the wheel, the bundle and a guide). The archives are written with fixed dates, so the same sources give the same bytes. `install.sh` creates a virtual environment in `~/.cyberstudio/venv` from the wheel next to it and uses no network.

`connect.py` adds this copy to the apps on the machine. It writes the server entry with absolute paths, because a desktop app does not start with the shell's `PATH`: a checkout is started as `python run.py mcp`, an install through its own `cyberstudio` command. It never uses `python -m cyberstudio`, which would load a folder named `cyberstudio` from wherever the app happens to start the server.

| App | What `cyberstudio connect` changes |
|---|---|
| Claude desktop app | One entry under `mcpServers` in `claude_desktop_config.json` |
| ChatGPT desktop app, Codex | One `[mcp_servers.cyberstudio]` table in `~/.codex/config.toml` |
| Claude Code | Nothing directly: it runs `claude mcp add-json --scope user` |
| ChatGPT in a browser | Nothing: it prints how to reach `/mcp` |

The first two keep the file as it was next to it and are written in one step. A file that is not valid JSON or TOML is left untouched.

The marketplaces that list the plugin are at the repository root: `.claude-plugin/marketplace.json` and `.agents/plugins/marketplace.json`.

## Evidence levels

Defined once in `skillpack.EVIDENCE_LEVELS` and used by packages, certificates, reports, memory deposits and every screen.

| Level | Produced by | Shown as |
|---|---|---|
| `keyframe_preview` | Scripted poses in a skill's `stage_defs` | The 3D hands in the workspace, captioned "keyframe motion preview" |
| `surrogate` | `backends/surrogate` | Practice numbers, the "PRACTICE GATE" badge, the "PRACTICE MODEL" watermark of a practice clip |
| `kinematic_reference` | A `reference.npz` made by moving a person's recorded hand onto CyberDex, with no physics | The reference replay page, badge "KINEMATIC REFERENCE · NO PHYSICS", the object drawn as an estimate |
| `teacher_replay` | A `reference.npz` recorded in physics simulation | The teacher replay page, badge "NOT A TRAINED POLICY" |
| `physics_rollout` | `play/run.py`: a policy anyone supplies, run in MuJoCo on the recorded pinch and re-run by `cyberstudio verify`. `attributes/matrix.py`: a scripted grasp run in MuJoCo and re-run by `cyberstudio attributes cell` | The level page, badge "CPU SIMULATION · YOUR POLICY · ONE RECORDED GRASP", and the last line of every `cyberstudio play` answer. The Attributes page, badge "CPU SIMULATION · ONE HAND · PLACEHOLDER GAINS" |
| `policy_evaluation` | `eval_track.py` with a checkpoint, ingested from its log | A separate line in the report, with the checkpoint name |
| `real_hardware` | Nothing yet | A real-robot test package is a local file marked `LOCAL_TICKET_ONLY` |

The screens show these seven levels as five kinds (keyframe preview, practice model, recorded simulation, simulated just now, measured on a real hand). `vocab.py` holds the words and files each level under one kind.

An ingested evaluation without a checkpoint name is the zero-residual reference run, so it is recorded as `teacher_replay`.

## Data contracts

| Schema | File | Purpose |
|---|---|---|
| `cyberstudio.hub/v1` | `hub/index.json` | Which packages a hub holds, in order |
| `cyberstudio.skill/v1` | `hub/<id>/skill.json` | One skill. See [SKILL_PACKAGE.md](SKILL_PACKAGE.md) |
| `cyberstudio.ref/v1` | `hub/<id>/reference.npz` | Recorded teacher states |
| `cyberstudio.cert/v1` | `workspaces/<body>/skills/<id>/eval_cert.json` | What is needed to repeat a practice run |
| `cyberstudio.eval/v1` | `workspaces/<body>/skills/<id>/physics_eval.json` | A physics evaluation parsed from a log |
| `cyberstudio.memory.skill/v1` | `memory/skills/<id>/skill.json`, with `reference.npz` | One hand and one object: either weights or a mechanics module (contact plan, pinch geometry, forces, reference), with its gates, outcome and limits |
| `cyberstudio.memory.chain/v1` | `memory/chains/<id>.json` | One episode through the flow: each step with its decision and numbers, and the rules that came out of it. With `kind: sop`, a procedure summarized from human corrections: each step also has `sop` (when, check, do, accept) and `case` (an example, before and after) |
| `cyberstudio.level/v1` | `play/levels/<id>/level.json`, with `model.xml` and `reference.json` | One physics level: the model, the recorded joint targets, what a policy sees and moves, the score grid and its checks, the score of the reference alone, the limits |
| `cyberstudio.policy/v1` | any file | A policy written as data: `schedule`, `linear`, `mlp` or `sum`. Read, never executed |
| `cyberstudio.play-cert/v1` | `play/<level>/runs/<id>.json` in the home folder | One scored run: the policy, the hash of the level, the grid, every cell, what it was made with |
| `cyberstudio.play-entry/v1` | `play/levels/<id>/entries/*.json`, `play/<level>/entries/*.json` in the home folder | One board entry: a policy written as data and who declares it |
| `cyberstudio.play-replay/v1` | `web/assets/play/*.json`, `/api/play/replay` | One rollout for the page: poses, contact forces, the piece against the recording |
| `cyberstudio.hand-attributes/v1` | `web/assets/attributes/pick.json`, `/api/attributes/pick` | The matrix of hand attributes: what was tried and how it was scored, every object with every cell (the counts with the default settings and after the search, or why it could not be tried), and a hash of the code and files that made it |
| `cyberstudio.arena-season/v1` | `seasons/<id>/season.json` | Which units a season opens and how many trials each gets |
| `cyberstudio.arena-entry/v1` | `seasons/<id>/entries/*.json`, `arena/<id>/entries/*.json` | One arena entry: the settings, who declares them, the score computed where it was made |

### Practice certificate

A surrogate run is fully determined by the skill, the settings and the seed. The certificate stores all three, plus:

- `code_sha256`: hash of the practice model source and of every manifest in the hub.
- `result_sha256`: hash of everything the run decided. Timings, the body name and the clock are left out, so the same run gives the same hash on any machine.

`cyberstudio verify <cert>` re-runs the practice and fails if the result hash differs or if any number printed on the certificate does not match the re-run.

Attribution on a certificate has two parts with different standing:

- `skill_author` and `skill_version` come from the skill package. `verify` compares them with the package when the certificate was made with the same code and hub.
- `agent` (`via`, `client`, `client_version`, `model`, `declared: true`) is what the caller said about itself. It is never checked and is not part of `result_sha256`.

## Skills and physics tasks

| Skill | Stages | Teacher reference | CyberMimic task |
|---|---|---|---|
| `assembling-christmas` | all 12 | stages 02 to 04 (cut, put the knife down, open the flaps) | `Dex-Track-Conn` |
| `cut-tape` | 01 to 03 | the cut | `Dex-Track-ConnCut` |
| `open-box` | 04 | the four flaps | `Dex-Track-ConnFlap` |
| `lift-box`, `pour-parts`, `tidy-up`, `glue-base`, `assemble-tree` | 05 to 12 | none yet | none yet |

`cyberstudio plan <skill>` prints the training and evaluation commands and reports whether the packaged reference is byte-identical to the file CyberMimic trains on.

## Simulation model

A CyberDex hand has 23 degrees of freedom: 21 finger joints and a 2-DoF wrist (`J0` to `J22`). The workspace page animates all 23. The physics model in CyberMimic keeps the 21 finger joints and replaces the wrist with a 6-DoF floating base, so teacher references carry 27 values per hand.

## Where things are stored

```text
$CYBERSTUDIO_HOME/
├── config.json                 optional, untracked (for example feishu_user_id)
├── media/                      large recordings kept out of the installers; the repository carries ego_full.mp4
├── real_eval_queue/            local ticket files; nothing is sent anywhere
├── arena/<season>/entries/     arena entries made or added on this machine
├── play/<level>/               the physics level: runs/ (certificates), entries/ (board), cache/ (board scores)
└── workspaces/<body>/
    ├── BODY.yaml  MEMORY.md  state.json
    ├── clips/                  recorded clips, watermark burned in
    └── skills/<id>/
        ├── SKILL.md  policy.json  chain_report.json
        ├── eval_cert.json      practice certificate
        └── physics_eval.json   ingested physics evaluation, if any
```
