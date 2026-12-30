# CyberAgent: give your AI a body

> **While you sleep, your robot learns.**

`cyberstudio` gives any AI agent two **Virtual CyberDex** hands (23-DoF each), a skill hub, a practice loop, a report it can hand back to you, certificates anyone can re-run and a stage-level arena. One command adds it to the Claude and ChatGPT desktop apps; it also installs as a plugin in Claude Code, Codex and Gemini CLI, or as a plain MCP server over stdio or HTTP. It is one Python package with no third-party dependencies. It runs on a laptop.

![Pipeline](docs/pipeline_preview.png)

## The flow: from a recording to memory

`cyberstudio run --open` now opens on the **Pipeline** screen. It draws the five modules a recording goes through and how far the one run so far got at each.

Every screen sits in one shell. The title bar is the process: Pipeline, then the steps in order, each marked by how the run stands there (passed, passed with a caveat, failed, not run), with a back arrow and a button for the next step. CyberPhysics and CyberMimic are one step, done side by side, with CyberPhysics first: it learns the physical parameters, CyberMimic learns the policy from references, and each screen says what it sends to the other and what it gets back. Both deposit into CyberMemory. The last step, **Deploy** (on the CyberDex hand), is not built and is drawn as a placeholder. Under the title bar, the bar of the module you are in lists its views. CyberPhysics has Pinch, Objects, Attributes, In-hand and Diag; CyberMimic has Hands, Whole body and Chain. A page that belongs to a view without being one (the friction fit under Pinch) is named after the views.

| Screen | Address | What it is |
|---|---|---|
| Pipeline | `/` | The modules as one graph, CyberMimic and CyberPhysics side by side with what passes between them, and the state of this run |
| One task | `/try` | One cell of the physics level as a question: can you get this piece inside the circle? The hand, the piece and the circle in 3D, two recorded grips under the same friction, start and rules, and a circle that can be made stricter. The page says which change replays a recording, which only judges the same motion again, and which simulates now on this machine. It marks the moment a run fails, puts both grips side by side, and offers one next step after every result. A copied link holds the cell, the grip and the circle (`/try?c=<reference>&run=<run>&circle=<mm>&from=link`), and a link this copy cannot open is refused with the reason. The last visit is kept in the browser. A browser without 3D gets pictures of the recorded run. What a visitor does is counted in `events.jsonl` in the home folder and sent nowhere (`GET /api/events`) |
| CyberData | `/data` | Recordings filed by the scene people work in. Six scene types are listed; one holds the recording that is followed through the flow (head camera, body, hands, 2 × 11 tactile channels and labels, on one clock), and the other five are marked as coming soon |
| CyberData · Scene | `/scene` | The same recording in its room: the recorded body and hands walk through a 3D twin of the room, its furniture and the eight objects the person handles, with the 23 subtasks on the timeline and the head camera beside it. The person is recorded. The room was modelled to match the recording and not scanned. How each object pose was obtained is not recorded, so the poses count as part of the twin and not as measured |
| CyberScribe | `/scribe` | The annotation panel: video with the pose overlay, labels, 3D pose, a timeline with contact events and pressure for each hand, and the tactile map. It plays from the start of the recording and cuts it into 39 sub-clips, each one stretch in which one hand touches something. A sub-clip is named after the hand and its first frame (`L02761`: left, frame 2761) and carries that name in the list and on the timeline. Its **To CyberDex** tab shows one sub-clip moved onto the hand |
| CyberPhysics · Pinch | `/pinch` | The measure of the module. One episode in three panes on one clock: the head-camera video with the readout of the 11 glove sites, the person's hand as a 3D twin with the glove sites on it, and CyberDex in simulation. Below them, glove contact against simulated contact per site, the gap split into its three hops (recording to twin, twin to CyberDex, CyberDex to the object), and the gates the run passed. A switch replays with the hand model's friction or the fitted one. The result is also filed under the labels of the Objects ledger (one fit, two priors), with how many object masses there are still assumed |
| CyberPhysics · Friction fit | `/fit` | Opened from Pinch. Fingertip friction and object mass over a grid, each cell replayed from 9 starts: which values carry the piece, how contact agreement and object error change, and what is handed to CyberMimic |
| CyberPhysics · Plate slide | `/slide` | Opened from Objects (the sliding friction of the plate) and from Pinch. Study 01, a pilot of the Pinch method on an object: the head camera, the tracked plate and the glove signal of each hand on one clock of 26 s, the 41 frames in which the plate coasts with no glove near, and the friction fitted to them (0.30). The fit is replayed in MuJoCo with the plate alone: which friction the simulated plate needs to slow like the samples, and whether it stays on the table |
| CyberPhysics · Objects | `/physics/recordings` | **Bench**: ten interactive CyberDex scenes with object and simulation downloads and a ten-second reference for each scene. The **Parameters** tab lists every value of a scene's run with where it comes from (fit, measured, derived, prior or numerical), its confidence and its evidence; the selected object shows which of its values were taken from the recording, and its mass and friction carry the same mark. The first row is about the hand and not about the scene: the fingertip friction fitted in Pinch, under the same labels. A mass that is still a prior is marked as open to the Pinch method: a recorded lift would constrain it together with that friction. Of the 939 values of the ten scenes, 62 are fits and 27 are measurements, most of them shape and motion. 22 of the 23 mass values and 28 of the 29 sliding-friction values are priors. **Salon**: six things of the Christmas room close up, to take, pinch and stroke |
| CyberPhysics · Attributes | `/attributes` | Which ways of taking an object work for one CyberDex hand. 24 named ways (hand shape, approach, closing axis, place on the object) are each tried on 16 objects of the scenes of Objects in CPU MuJoCo: close, lift 120 mm, hold one second, 20 trials per cell. The matrix shows how many trials held, a cell opens with a picture of its rollout, and a cell that cannot be tried says why. With `numpy` and `mujoco` installed a cell runs again on your machine from the screen |
| CyberPhysics · In-hand | `/inhand` | Four in-hand moves of one CyberDex hand in CPU MuJoCo: a ball, a cube, a rod and a knob, each turned by 63 bytes of open-loop weights. For each move: the film of the 20 s run that is measured, the 63 bytes with what every finger joint is sent at that moment, the turns of the piece and the lean of its axis on the same clock, the entry checks, and the conditions under which the move stops working. Simulation only: nothing on this screen was run on a hand |
| CyberPhysics · Diag | `/physics` | Material probes: one hand touching rigid and soft objects, and bending and pinching a foam slice, with forces, friction and deformation checked against the simulation's own inputs |
| CyberMimic · Hands | `/mimic` | The 22 steps of the recording as references for two CyberDex hands, in a 3D room that can be turned: each with the policy that was trained for it, how long that took and its training curve. The list ends with the pinch that was only replayed |
| CyberMimic · Whole body | `/mimic#body` | Four whole-body tasks with CyberDex or Wuji2 hands in the same 3D room, a planned control played back in physics |
| CyberMimic · Chain | `/measure` | The 22 steps in the order of the recording: the person on the left, CyberDex driven by the trained policy on the right as a 3D scene that can be turned, both on one clock. Below them, how far the object is from its path against the 10 mm limit, how each policy passed, and which steps run on into the next without a reset |
| CyberMemory | `/memory` | What the runs left behind as **Experience** (procedures: when, what the agent checks, what it changes, when it accepts, each with an example. They are written the way CyberMemory is meant to work; the corrections behind them came from people) and a **chain of thought** (the decisions that led from the recording to the 22 trained steps, and the rules that came out of them) |
| Deploy | none | Deployment on the CyberDex hand. Not built |

Three more pages show the practice model and not the recording. They stand under CyberMimic, named in its bar but under none of its views. No screen links to them; the command line and the MCP tools open them, and they answer at their address:

| Page | Address | What it shows |
|---|---|---|
| Bench | `/workspace` | Two CyberDex hands in 3D, the 12 stages, chat, practice and its report. This is the workspace the command line and the MCP tools open |
| Teacher replay | `/replay` | The recorded physics-simulation reference of a skill |
| Arena | `/arena` | The score boards per policy and for the chain, the rules, and the form to enter |

The names follow the paper; the fold "Names in the paper" on the Pipeline screen says where the two differ.

**What has gone through the flow so far is one recording, in two ways:** cut into 22 steps with a policy trained for each, and one three-finger pinch of 1.46 s followed touch by touch. Read this before quoting anything from these screens.

The 22 steps (Hands and Chain of CyberMimic):

- **20 of the 22 steps have a trained policy; lighting the candles and aiming the glue gun have none.** For those two the screens play the planned motion and say so. 15 policies passed the project's automatic check, 5 stayed over its 10 mm limit. A person passed them while the project ran, and an agent reviewed them again from recording and replay (`review` in `steps.json`). The check was tightened while the project ran, so early steps passed an earlier version of it.
- The policies were trained outside this package, one per step, each on one GPU: 8 minutes for the fastest, 29 for the median, 7.7 hours for the longest, the wine bottle, which took four runs. The weights are not in the package, so nothing can be trained or run again from here.
- What plays is one recorded run per policy in physics simulation, from the start of its path: two CyberDex hands without arms, with assumed masses and friction. The simulation runs at half the person's speed and is shown at the person's speed. What a step does not move is placed where the recording has it and is not simulated; the recording has the glue gun 3 to 5 cm above the table, so it seems to float.
- **The recording does not run through in one go.** 7 of the 21 joins between steps hold without a reset, and a joined run is less exact: it was stopped only above 50 mm, and the object was up to 17.9 mm off in steps 3 to 7 (from 9 of 9 starts), 49.1 mm in steps 17 to 19 (from 8 of 9; 38.5 mm from the start of the path) and 37.6 mm in steps 21 to 22 (from 9 of 9; 14.0 mm from the start of the path).
- The four whole-body tasks (Whole body) are a control found by search and played back. No policy drives them. With CyberDex hands the chair and the two glasses were also put elsewhere, up to 3 cm away and some turned by up to 5°, and 25 of 34 tries work for the chair, 35 of 38 for the glasses. For the chair, 8 of them work with the robot starting where it did and 17 only with its start moved along with the chair; for the glasses, 18 work with the control as it was and 17 after planning it again. The places were partly chosen while the planning was tuned, so this is not a success rate for any place. The delivered package also holds code that trains a policy for a chair within ±10 mm; it came without a trained result.

The pinch (Pinch and Friction fit of CyberPhysics, and the last row of Hands):

- The recording, its tactile signal and its labels are real. Contact events, the sub-clips, the retargeted motion and every number on the Pinch and Fit screens were computed here.
- **No policy was trained for the pinch.** What plays is the retargeted reference followed by joint servos in CPU MuJoCo (`teacher_replay`).
- The pads touch the piece when the glove says they do (within 10 ms), and the grasp holds while the hand is still. **Once the hand moves the piece is left behind: it is not lifted, carried or placed.** Contact agreement is 0.79. The pipeline files it as a failure, with the gates it passed and the ones it did not.
- **The fit is a fit in simulation to this one recording.** The reference is replayed over a grid of fingertip friction and object mass, from 9 starts each (900 rollouts, about 40 s on a CPU). At the assumed mass of 50 g, the hand model's friction of 0.3 carries the piece from 0 of 9 starts and 0.7 carries it from 6 of 9. That value is a lower bound at the assumed mass, not a measured friction of the CyberDex pads: friction and mass trade off against each other and the recording cannot tell them apart. The other 3 starts are left for a policy. The run is still filed as a failure, because the replay at the hand model's own friction is the gate.
- **The hand twin in Pinch is the recorded hand pose played back.** It is not simulated and shows no force. The glove signal on it is raw: each site is scaled to its own peak, so it says when a site touches, not how hard. The six palm sites are placed on the twin by rule, and the simulation reads the palm as one site.
- The object's mass is assumed and fingertip friction is the hand model's value. The glove gives contact-related readings, not calibrated forces, so the thresholds that turn them into contact are uncalibrated and slip is never reported. The gift box is not simulated.

The plate (Plate slide of CyberPhysics):

- The recording, the glove signal of each hand and the tracked plate are the upstream assets of the plate scene. The 41 coasting samples, their split into 21 for the fit and 20 held out, and the friction of 0.30 are the upstream fit; the screen restates it from those samples, and the tests recompute it. The glove signal is raw and per hand (11 sites as one number, 0 to 1): it says when a hand presses, not how hard.
- **The replay is computed here.** The plate of the scene file is set alone on its table and let go at the tracked speed of each sample, for 41 frictions from 0.10 to 0.50 (CPU MuJoCo, about 20 s). The simulated plate is nearest the 21 samples at 0.30 and nearest the 20 held out at 0.28, and at 0.30 it slows by 2.96 m/s² where the rule μ·g gives 2.94.
- **The simulated plate does not stay on its table.** While it slides it is off the table in 93 of 100 steps and hops up to 2.5 mm, with the solver settings of the scene file or without them. The scene file replays the recorded motion; it is not yet a plate that slides by itself, and the screen says so.
- A plate slows the same at any mass, so this recording cannot find the mass: it stays a prior (12 g). The friction is that of this plate on this table in one recording, with low confidence: a hand force that the tracking does not see can be in the samples. CyberDex is not in this study.


The full head-camera video of the recording (14 MB) is in this repository at `media/ego_full.mp4`, so CyberScribe and the Scene view play it when the Studio runs from a checkout. The installers do not carry the full video, only clips of it in `cyberstudio/web/assets/f501/`: one for each of the 22 steps and four for the whole-body tasks, together about 219 of its 244 s. An installed Studio plays the full one once the file is at `media/ego_full.mp4` in its home folder, and until then the screen says so and shows the data tracks. The video and the clips show a real person at work. They are not covered by the licences of this repository: see [`NOTICE`](../NOTICE).

The run is one command. It needs numpy, scipy and mujoco, and the CyberDex model from `CyberMimic/`; the Studio itself needs none of these and only reads what the run writes.

```bash
cd tools/pipeline
PYTHONPATH=. python run.py --ego <ego_full.mp4> --video   # load, annotate, retarget, replay, measure, fit, twin, deposit; about 50 s, most of it the fit
```

It rewrites `cyberstudio/web/assets/scribe/` and deposits `cyberstudio/memory/skills/<id>/` (`cyberstudio.memory.skill/v1`: contact plan, pinch geometry, forces, the reference with its hash, gates, limits) and `cyberstudio/memory/chains/<id>.json` (`cyberstudio.memory.chain/v1`: each step with what it decided and why, and the rules, each pointing at the step it came from). `/api/memory` returns both. A chain with `"kind": "sop"` is a procedure: each step also has `sop` (when, check, do, accept) and `case` (the correction, before and after). The three `f501-sop-*.json` were written from the working records of the project, which are not in this repository. The deposit of the single pinch is not shipped with the app: running this command writes it, and `tests/fixtures/memory/` keeps a sample for the tests. A deposit that does not validate is listed as a problem and not returned as memory.

The 22 steps come from a training package that is not in this repository. The four whole-body tasks come from a second one, and the furnished room they all stand in from the Christmas Salon demo. These scripts bring them in; they need numpy, scipy, Pillow, mujoco, ffmpeg and `fast_simplification`:

```bash
# from the CyberAgent folder
python tools/pipeline/hands.py --package <package> --hand <hand model>   # hands and things in 3D, and one file of poses per step
python tools/pipeline/body.py --package <whole-body package>     # the robot in 3D, and one file of poses per task and pair of hands
python tools/pipeline/salon.py --room <salon.glb>                # the room, made smaller for the web
python tools/pipeline/steps.py --package <package> --ego <ego_full.mp4> --moved <comparison.csv>   # numbers, the person's clips and the chain for CyberMemory
```

The policies were trained on the first export of the hand, whose thumb had its last link reversed. `hands.py` shows the same runs on the corrected hand (`--hand`, the folder with `mjcf/left.xml` and `mjcf/right.xml`): fingers keep their pose, and `refit.py` solves the thumb again so that it touches the object where it did in the run. This changes the picture only. Nothing was trained or simulated again, and every number is from the original runs.

They write `cyberstudio/web/assets/f501/`, `cyberstudio/web/assets/salon/` and `cyberstudio/memory/chains/f501-steps.json`. `web/assets/salon/salon.js` draws all of it with three.js r170. The room is scenery: only the hands or the robot and what they handle come from a simulation. The clips of the person for the whole-body tasks (`body-*-person.mp4`) and the stills `robot-NN.jpg` (pictures of the 3D view) were made by hand.

## The workspace

![Workspace](docs/workspace_preview.png)

The workspace page (`/workspace`, the bench) opens with a three-step guide: watch the task, let the hands practice, read the result. Every result is also said in one plain sentence, above the numbers. The whole system is in English: pages, chat, command line, tools and stored records.

## Read this before quoting a number

- **Everything here runs in simulation today, on the way to a real robot.** The real-hardware level has no result yet.
- **Practice runs on a surrogate**, a parametric practice model with no physics. It reproduces the structure of the hand-off problem so the agent loop, diagnosis, memory and reports can be exercised in seconds. Its success rates are synthetic. The gate and the certificate describe that surrogate run only.
- **The 3D hands are a keyframe motion preview.** The hand model is the real CyberDex geometry; the props are stand-ins. The bench or table and the room around it are a backdrop the page draws procedurally. There are two, switched with **Lab | Christmas** under the 3D view or with `?scene=lab` / `?scene=xmas`: a chemistry lab bench (cutting mat, steel top, casework, shelves, bottles) and a Christmas living room (wooden table, felt mat, trees, gifts, fireplace). Neither is a scan or footage of a real site, and neither is recorded data. The coloured ribbons trace the fingertips of that preview and the rings on the mat mark where each hand sits over it. They are not contact or tactile signals.
- **The teacher replay page shows recorded physics-simulation states** from a scripted or teacher controller. It is not a trained policy.
- **The physics lab page shows recorded physics simulation driven by a fixed script.** Its contact forces are simulated, not CyberGlove readings and not measurements. Its material numbers are typical handbook values, or placeholders marked assumed for the foam slice, not measured on our objects. Its checks compare the simulation with its own inputs and textbook formulas, not with a real object.
- **A real-robot test package is a local file.** Exporting one sends nothing anywhere.
- **Practice cost is an illustrative compute budget, not a price.**

Each of these is an evidence level. The full table is in [`docs/IN_DEPTH.md`](../docs/IN_DEPTH.md#evidence-levels).

## Quick start

**From the installer archive** (`cyberstudio-<version>-installer.zip`, built by `packaging/build.py`): unzip it and run `sh install.sh`, or double-click `Install CyberStudio.command` on a Mac. It needs Python 3.9+ and no network. The program goes to `~/.cyberstudio/venv` and the command to `~/.local/bin/cyberstudio`; `sh install.sh --uninstall` removes both and keeps your bodies. The archive's own guide is [`packaging/INSTALL.md`](packaging/INSTALL.md).

**From this folder:**

```bash
pip install .                # Python 3.9+
cyberstudio init             # creates the body "Adam" and prints the MCP config
cyberstudio run --open       # http://127.0.0.1:8791
```

Or without installing: `python3 run.py run --open`. Started this way, from a checkout, the app also serves the manual at `/manual/`, and the **Docs** button of every screen opens the page about that screen. An installed package does not carry the manual: there the button opens a page with a link to the same page of the [manual online](https://cyberorigin2077.github.io/CyberStudio/manual/).

State is kept in `CYBERSTUDIO_HOME`. If that is not set, a source checkout keeps it next to `run.py`, and an installed package or a plugin uses `~/.cyberstudio`.

### Connect an agent

**Claude and ChatGPT on this machine, in one command.**

```bash
cyberstudio connect              # which AI apps are here and whether each is connected; writes nothing
cyberstudio connect claude       # the Claude desktop app
cyberstudio connect chatgpt      # the ChatGPT desktop app; Codex reads the same file
cyberstudio connect claude-code  # Claude Code, through its own `claude mcp` command
cyberstudio connect all          # every app that was found
cyberstudio connect chatgpt-web  # prints the steps for ChatGPT in a browser; writes nothing
```

Each one says which file it changed, keeps the file as it was next to it (`<file>.before-cyberstudio`) and leaves every other setting alone. `--dry-run` shows what would be written; `--remove` takes the server out again. Quit the app and open it again to load the change. From a checkout the same commands are `python3 run.py connect …`, and the app then works on the checkout's bodies. The **Connect your AI** window of the workspace page shows the exact lines for the copy that is serving it.

The entry starts this copy by absolute path, because a desktop app does not start with your shell's `PATH`.

| Route | What it is | Checked on macOS |
|---|---|---|
| Claude desktop app | `cyberstudio connect claude` merges one entry into `claude_desktop_config.json` | The entry it writes starts a server that completes a handshake, lists its tools and practices. Not loaded in the app itself |
| Claude desktop app, no installer | `cyberstudio-<version>.mcpb`: open Claude and double-click the file. It needs `python3` on the machine | The manifest passes `mcpb validate`; the bundle, started as its manifest says on the system Python 3.9, completes the same session. The install dialog was not clicked through; the bundle is not signed |
| ChatGPT desktop app and Codex | `cyberstudio connect chatgpt` adds one table to `~/.codex/config.toml` | Codex 0.146.0 reads the entry, and one model session through it adopted a body, practiced and answered with the rate and `surrogate`. The desktop app reads the same file; it was not restarted and clicked through |
| Claude Code | `cyberstudio connect claude-code` | Claude Code 2.1.351 lists the server as Connected. No model session was run |
| ChatGPT in a browser, or any remote client | `cyberstudio run` serves the same tools over HTTP at `/mcp` | The official MCP inspector lists and calls the tools over HTTP. The route into ChatGPT needs a tunnel from your own OpenAI account and was not run |

Windows and Linux were not tested.

**The `/mcp` address has no password.** It is the same trust as the page next to it: on `127.0.0.1` only programs on your machine reach it, and a web page from another site is turned away (403). With `--host 0.0.0.0` or a tunnel, anyone who can reach the address can drive the hands and read the files of these bodies.

**As a plugin.** The folder is an agent plugin: one MCP server, two skill files, nothing to `pip install`. It needs `python3` (3.9+) on the `PATH`.

```bash
# Claude Code
claude plugin marketplace add /path/to/CyberStudio
claude plugin install cyberstudio@cyberstudio

# Codex
codex plugin marketplace add /path/to/CyberStudio
codex plugin add cyberstudio@cyberstudio

# Gemini CLI
gemini extensions link /path/to/CyberStudio/CyberAgent
```

Once you have access to the repository on GitHub, `CyberOrigin2077/CyberStudio` can stand in for the local path, and inside Claude Code `/plugin install cyberstudio --marketplace CyberOrigin2077/CyberStudio` does both steps. Only the local path was tested.

A plugin keeps its bodies in `~/.cyberstudio`, so every client on the machine sees the same ones. The agent calls `open_workspace` when you want to watch; the page stops when the agent session ends.

| Client | Manifest | Checked on macOS |
|---|---|---|
| Claude Code 2.1.351 | `.claude-plugin/plugin.json` | `claude plugin validate` passes; installed from the marketplace; server reports Connected |
| Codex 0.146.0 | `.codex-plugin/plugin.json`, `.codex-plugin/mcp.json` | Installed from the marketplace; server starts and lists its tools (15 when this was checked; there are 28 now) |
| Gemini CLI 0.74.1 | `gemini-extension.json` | `extensions validate` passes; linked; server reports Connected; skill listed |
| Other Agent Plugins clients | `plugin.json`, `mcp.json` | Not run in a client. The test suite starts the server the way the manifest says |

The model sessions run so far are the one through Codex above; no session was run in Claude Code or Gemini CLI. Publishing to a plugin directory needs a plugin icon, which the folder does not have yet.

**As a plain MCP server.** `cyberstudio init` and `cyberstudio connect --json` print the exact block for your machine. For an install it looks like this, with your own path:

```json
{
  "mcpServers": {
    "cyberstudio": { "command": "/Users/you/.cyberstudio/venv/bin/cyberstudio", "args": ["mcp"] }
  }
}
```

This works with any MCP client that starts a local program. A client that takes a URL uses `http://127.0.0.1:8791/mcp` while `cyberstudio run` is up (Streamable HTTP, JSON replies, protocol revisions 2024-11-05 to 2025-06-18). The handshake carries the rules for quoting a number, so a client that never loads the skill file still gets them. Each tool says whether it only reads, and none deletes anything, so an app that asks before a change can tell the two apart. The skill file for agents is [`skills/cyberstudio/SKILL.md`](skills/cyberstudio/SKILL.md). Tool calls and the web page share one state file, so an agent's `play_stage` or `move_hand` call shows up in the browser.

## The task: sealed carton to standing tree, no reset

**Assembling Christmas**: two hands turn a sealed carton into a standing Christmas tree in **12 stages without a reset**, using **7 policies**.

| Group | Stages | Policies |
|---|---|---|
| Unbox | 01 Grab knife · 02 Cut tape · 03 Stow knife · 04 Open box · 05 Pour parts · 06 Push box | `cut-tape`, `open-box`, `lift-box`, `pour-parts`, `tidy-up` |
| Glue | 07 Grab glue gun · 08 Glue base · 09 Stow glue gun | `glue-base` |
| Assemble | 10 Mount tree · 11 Press & hold · 12 Release & check | `assemble-tree` |

Each policy passes on its own. The chain breaks because a policy starts from whatever the previous one left behind. Practice shows the failure and the fix, round by round:

1. **R1 · Original starts:** train each policy from its demonstration start, then run all 12 stages back to back.
2. **R2 · Actual hand-offs:** train from the states the previous policy really leaves behind.
3. **R3 · Hand-offs + realigned motion:** also realign the reference motion to those states, on the same budget.
4. **R4 · More training**, followed by a randomized-start re-test.

The demo reference for these conditions (256 full runs each, simulation with known object poses and assisted box flaps) is 3.9%, 7.8%, 69.9%, 87.5%, and 72.7% from a randomized start. The workspace shows it next to each surrogate run as `demo_reference`. Do not mix the two.

## Commands

```bash
cyberstudio                                  # on a terminal: the interactive session (same as `cyberstudio shell`)
cyberstudio practice                         # the 12-stage chain; writes a certificate
cyberstudio practice --skill glue-base       # one policy
cyberstudio practice --seed 42               # a fixed seed repeats the run exactly
cyberstudio practice --agent-model <model>   # record who directed the run (declared)
cyberstudio verify <eval_cert.json>          # re-run a certificate and compare
cyberstudio play [run|search|explain|pack|clip|board|submit]   # the physics level: a policy of your own, in CPU simulation (needs numpy and mujoco)
cyberstudio attributes [cell|matrix]         # hand attributes: 24 ways to take an object, each tried on 16 objects in CPU simulation
cyberstudio report                           # the latest report as text
cyberstudio skill list | info <id> | validate
cyberstudio backends                         # which practice backends work on this machine
cyberstudio plan cut-tape                    # commands for physics training with CyberMimic
cyberstudio ingest-eval --skill cut-tape --log eval.log --checkpoint <name>
cyberstudio arena rules | board | submit | verify | add
cyberstudio mcp                              # MCP server over stdio; `cyberstudio run` serves the same tools at /mcp
cyberstudio connect [app]                    # add this copy to Claude, ChatGPT or Claude Code; see above
cyberstudio doctor                           # check this machine; read-only
cyberstudio completion zsh | bash            # shell completion: eval "$(cyberstudio completion zsh)"
```

Written to a terminal, these commands print aligned tables with a little colour. Written to a pipe or a file they print the same plain text as before, and `--json` output never changes. `--no-color` or `NO_COLOR` turns the colour off.

### Interactive session

`cyberstudio` on a terminal, or `cyberstudio shell`, opens a prompt on one body. Without installing: `python3 run.py`.

```text
Adam assembling-christmas › /practice --seed 7
Adam assembling-christmas › /arena board chain
Adam assembling-christmas › where does it break?
```

- Slash commands: `/status`, `/skills`, `/skill <id>`, `/practice [skill] [--rounds N] [--trials N] [--seed N] [--glove-demo]`, `/report`, `/verify`, `/plan`, `/arena [rules|board|submit <unit>]`, `/backends`, `/body <name>`, `/web`, `/doctor`, `/clear`, `/quit`. `/help` lists them. Tab completes commands and skill ids. The history is kept in `.shell_history` in the home folder.
- Plain text goes to the body chat the web workspace uses. Asking it to practice spends practice budget, like `/practice`.
- `/practice` prints the round table and a per-stage chart when the run is done. The numbers are `surrogate`: practice model, not physics.
- `/web` finds the 3D workspace page, or starts it in the background. A page it started stops when the session ends.
- Commands can also come from a pipe: `printf '/status\n/quit\n' | cyberstudio shell` prints plain text and exits 0, or 1 if a command failed.

## Certificates

Every practice writes `eval_cert.json` with the backend, the evidence level, the seed, the settings, a hash of the practice model and skill definitions, and a hash of the result. Anyone can check it:

```bash
cyberstudio verify workspaces/adam/skills/assembling-christmas/eval_cert.json
```

The command re-runs the practice and fails if the result differs or if a number printed on the certificate was edited.

A certificate also says who was involved:

- `skill_author` and `skill_version` are copied from the skill package. `verify` compares them with the package and fails if they were edited.
- `agent` is who directed the run: the client name and version from the MCP handshake, and the model the agent says it is (`agent_model`, or `--agent-model` on the command line). It is marked `declared` and is not checked. It is left out of the result hash, so the same seed gives the same result whoever runs it.

## Arena

```bash
cyberstudio arena board --unit chain         # boards per policy and for the full chain
cyberstudio arena submit --unit chain --author <name>
```

Each policy and the full chain has its own board. The environment recomputes every score from the entry's settings, with a seed derived from those settings, and refuses identical settings a second time. Practice-model scores and physics evaluations sit on separate boards. Season 0 runs on the practice model and carries no ranking weight: it exists to test the mechanics. Rules, the entry format and the known limits are in [`docs/ARENA.md`](../docs/ARENA.md). The page is at `/arena`.

## Teacher replay

![Teacher replay](docs/replay_preview.png)

`cut-tape`, `open-box` and the first part of the chain carry a recorded reference from CyberMimic. Open it from a skill card or at `/replay?skill=cut-tape`. The page draws only what was recorded: the carton, its four flaps, the 32 tape cells, the knife, the wrist frames, and the fingertips coloured by contact. The mat, the bench or table and the room around them are a backdrop drawn by the page (lab or Christmas, the same switch as the workspace), not part of the recording. Stages 05 to 12 have no recorded reference yet.

## Interactive objects

Open **CyberPhysics → Objects** at `/physics/recordings`. The existing links still work. Choose a scene or append `?scene=` with one of `pour`, `scoop`, `onset`, `bottle`, `bread`, `eggplant`, `box`, `spatula`, `plate` and `key`.

Drag an object to lift and carry it. Release to let it fall. Drag the tabletop to orbit. Scroll to change the height while carrying or to zoom while the hand is open. The right panel selects individual bodies and controls lift, tilt or compression. The first action button runs a guided interaction. Rigid examples restart at the bench arrangement. Slice repeatedly to separate the eggplant along ten registered interfaces. You can move the resulting pieces. Use **Reference** for a ten-second comparison with the original camera and tactile recordings. The slicing clip has approximate wrist alignment.

**Salon** holds six things of the Christmas room: `lighter`, `santa`, `gift`, `snowman`, `sofa` and `tree`. Choose **Take**, **Pinch** or **Stroke**, then press the button, or press on the object and drag it. The fingers close until they stop on the surface of the model, and a small rigid-body solver in the page moves the object, not MuJoCo. The sofa and the tree were made light enough for one hand, so their masses are not real ones, and no force is measured.

The live example of the bench scenes uses the workspace CyberDex GLB on the calibrated right-hand probe rig. A kinematic grasp guides the selected assembly. The grip is assisted and does not measure force closure or demonstrate an autonomous policy. MuJoCo WASM steps the released rigid bodies at 2 ms using fitted and assigned properties and collision geometry. The key ring moves as an assembly. The box edge follows a precomputed support angle while the spatula lifts it. Manual rigid grabs check intermediate poses against nearby contacts. Discrete collision checks have finite tolerance.

The liquid model integrates estimated volume, moving free surfaces and outflow using the identified geometry and run settings. It updates the load on each vessel without solving all fluid forces on its walls. Bread uses tetrahedral XPBD. The eggplant uses compliant sections and damage at preset cut sites. The tabletop layouts and guided actions are for interaction. The full recorded-motion packages preserve the original coordinate systems, solver settings and observation metadata.

- `GET /api/physics/objects?scene=pour&body=dispenser` downloads one portable object. The selected object's link updates automatically. Fluid components include the full water setup in the interaction subfolder. The two deformable examples download their solver and materials together.
- `GET /api/physics/objects?scene=pour` downloads the full scene, including its companion objects, dynamics, run settings and replay instructions. Use this package for fluid transfer and multipart behavior. Each archive has its own launch instructions and dependency list.
- `GET /api/physics/parameters?scene=pour` returns that run's JSON. Values include measured, estimated, fitted, derived and assigned simulation quantities. Check the source and evidence fields before transferring them.
- `GET /api/physics/parameters` downloads all ten runs and their parameter tables. The package includes a separate collection of assumptions for other solvers.

Three.js, the hand, MuJoCo WASM and the material maps are served locally. The code and models of the six salon objects are in `web/assets/physics/live/closeup/`. Runtime license notices and texture credits are in `web/assets/physics/live/vendor/` and `web/assets/physics/live/SOURCES.txt`.

## Physics lab

![Physics lab](docs/physics_preview.png)

`/physics` (the **Diag** view of CyberPhysics) plays ten recorded probes: four in each of two scenes, and two with a deformable object that are listed under both. In each probe one CyberDex hand touches real simulated matter: rigid bodies with friction, and soft bodies that deform. The page draws the hand, the objects, every contact force as an arrow with its friction cone, how far each point of a soft body has moved, and the forces over time.

| Probe | Chemistry lab (`?scene=lab`) | Christmas living room (`?scene=xmas`) | What it shows |
|---|---|---|---|
| Friction strip | PTFE, brushed stainless steel, nitrile rubber mat | Coated wrapping paper, varnished oak, wool felt | The fingertip is pressed down with 2 N and dragged across three materials. The friction force steps at each boundary, the normal force does not. |
| Soft press | Silicone stopper (6 N), damp sponge (2 N) | Plush toy (1 N) | The fingertip presses a soft block with a force ramp, holds and lets go. The block dents, bulges and springs back. |
| Carton flap | | Corrugated carton | The fingertip pushes a flap open about its crease and lets go. The crease has dry friction and no spring-back, so the flap stays where it is left. |
| Pinch, lift, let slide | Borosilicate glass block | Gift box | Thumb against two fingers. The hand lifts the object, then the thumb force is ramped down until friction can no longer carry the weight and the object slides out. |

The two deformable-object probes use a slice of soft foam (75 × 40 × 14 mm, about 10 g) as a stand-in for a slice such as bread:

| Probe | What it shows |
|---|---|
| Bend a foam slice | The slice is clamped at one end. Its support is lowered away and it sags under its own weight. An index fingertip then pushes the free end down about 9 mm and lets go, and the slice springs back. |
| Pinch and bend a foam slice | The slice stands upright in a clamp. Thumb against index and middle finger pinch it with 0.5 N, the hand carries the pinch 8 mm to each side so the slice bends, and lets go. |

The forces in these two are tens of millinewtons. The fingertip feels the hanging slice about 29% stiffer than a level beam of the same slice, because the slice hangs at an angle and pad friction holds its end; the probe says so.

Every probe ends with checks that compare the simulation with a number known before the run:

- the friction coefficient read back from the contact forces against the material table;
- the weight of an object against the contact forces that carry it;
- the stiffness of each soft block between flat plates against Young's modulus × area / height;
- the fingertip force held against the commanded force, and how much of the dent is left after release;
- the finger torque on the flap against crease friction plus flap weight;
- the thumb force at which a pinched object starts to slide against weight / (2 × friction coefficient);
- the sag of the clamped foam slice under its own weight, and its bending stiffness, against beam theory;
- the forces across the pinched slice against each other: the thumb on one side, the two fingers and the clamp on the other.

The tests fail if any check in the committed recordings did not pass.

**Good to know.**

- It is a recorded simulation (MuJoCo, CPU) driven by a fixed script. No learned policy takes part.
- The contact forces are simulated. They are not CyberGlove readings and not measurements.
- Density, Young's modulus, Poisson's ratio and friction are typical handbook values for each class of material. None was measured on our objects or with our fingertip pads. The carton crease is the one value set from behaviour seen on a real carton (a flap left open stays open); its torque is chosen, not measured. The foam slice is marked assumed: its numbers are placeholders in a plausible range, not from a handbook.
- A passing check shows that the simulation is consistent with the numbers it was given. It does not show that it matches a real object.
- The wrist is an ideal scripted rig. Finger servo gains and force limits are placeholders. The links of the hand do not collide with each other.
- Soft bodies are linear-elastic: no plasticity, no creep, no foam collapse, no tearing or crumbling, and no dent that stays. The blocks are tetrahedral meshes. The foam slice is a grid of quadratic cells, because linear tetrahedra of the same size bend far too stiffly.
- The hand is the corrected export of the CyberDex CAD, mirrored into a right hand, with the thumb mounted as on the real hand. Its joint ranges are the placeholder ranges of that export. The policies of the 22 steps and the simulated hand on the Pinch page were made with the first export of the hand, whose thumb is mounted the wrong way round. The 22 steps are redrawn on the corrected hand, as said above; the Pinch page is not.
- Friction is the solver's Coulomb model with one coefficient per pair, slightly softened. Static and sliding friction are the same, and an object creeps a little before it slides. "Starts to slide" is counted from 10 mm/s.
- The bench or table and the room behind the probe are the page's backdrop. They were not simulated.

The recordings are committed, so the page needs nothing beyond this package. To regenerate them from a checkout of this repository (the hand model is `tools/physics/cyberdex/`, written by `tools/physics/hand_model.py` from the CAD export):

```bash
pip install mujoco numpy scipy               # MuJoCo 4.x
python tools/physics/build.py                # hand mesh, both scenes and the deformable-object probes; a few minutes per soft probe
python tools/physics/build.py soft           # the two foam-slice probes only
python tools/physics/build.py lab --coarse   # one scene with coarse soft bodies, for a quick look
```

The material table is `tools/physics/materials.py`, the probes are `tools/physics/probes.py`. `tools/physics/grips.py` writes the grasp poses of the hand in Objects.

The plate study (`/slide`) is written by `tools/physics/slide.py` (MuJoCo and numpy, about 20 s). Without arguments it replays the fit from the files of the package. `--source <checkout of the CyberPhysics assets>` re-reads the coasting samples and the glove signals, and `--film <cases/plate/Full.mp4>` cuts the film into the two pictures of the screen (needs ffmpeg).

The in-hand moves are `tools/physics/inhand.py` (MuJoCo and numpy). A move is a piece, a hand pose and an axis to turn the piece about. Every finger joint is sent `offset + a*sin(w*t) + b*cos(w*t)` with one frequency for the whole hand and no feedback: 63 numbers per move, kept as one byte each in `tools/physics/cyberdex/inhand/<move>.json`. The player, the search and the checks are the same for every move, so a new move is one `Move(...)` entry in `MOVES`, a few lines that describe its piece, and a search.

| Move | What turns | Turns in 20 s | Random starts | Friction it works at | Where it stops working |
| --- | --- | --- | --- | --- | --- |
| `spin` | a 76 mm ball on the open hand, about the vertical | 13.95 | 10 of 10 | 0.5 to 1.5 | friction 0.4, a ball 3 mm smaller, the palm tilted 5 degrees toward the fingertips or 10 degrees toward the wrist |
| `cube` | a 50 mm cube flat on the open hand, about the vertical, on the same face | 3.25 | 10 of 10 | 0.7 to 1.5 | friction 0.5 and below and a cube 2 mm smaller: the cube stays but hardly turns |
| `roll` | a rod 28 mm thick across the curled fingers, about its own length | 22.00 | 10 of 10 | 0.4 to 1.5, at half the speed below 0.9 | a rod 1 mm smaller (2 mm and 3 mm smaller work), the palm tilted 5 degrees toward the wrist or toward the fingertips |
| `knob` | a 60 mm knob on a panel under the hand, against 0.03 N m of friction in its bearing | 11.06 | 10 of 10 | 0.4 to 1.5 | nowhere in the conditions measured |

Without arguments the tool measures the committed controller of every move and fails if one does not pass the entry checks. From the piece at rest, from 10 random starts within 3 mm, and at friction 0.9, 1.1 and 1.3, a run must keep the piece, turn it at least twice in 20 s, and keep the axis of the cube and of the rod within 20 degrees of where it started. The same report lists the other conditions as they come out: friction 0.4 to 1.5, a piece up to 3 mm larger or smaller, half and double servo gains, and the hand tilted 5 and 10 degrees four ways. `inhand.py <move> --search` finds a controller again with CMA-ES (about two hours with 5 processes), `--refine` runs only the last stage of the search again, and `--film <mp4>` films a move (needs ffmpeg). `--page` writes the files of the In-hand screen (`/inhand`) again: one film and one picture per move and `inhand.json`, in `cyberstudio/web/assets/physics/` (needs ffmpeg). A move is also three lines of Python, run from `tools/physics`:

```python
from inhand import MOVES, Scene, load, rollout

scene = Scene(MOVES["roll"])                      # the hand with the rod at rest
weights, omega = load(scene)                      # the committed 63 bytes
print(rollout(scene, weights, omega=omega))       # turns, lean, time without contact, when the piece was lost
```

The sphere rotation, the form of the controller and the measures follow [revo3-heuristic-learning](https://github.com/DavidLXu/revo3-heuristic-learning) (MIT), which spins a ball on another hand. None of its code or models is used. The cube, the rod and the knob are ours.

This is a result about the simulator, not about the hand. The servo gains of the hand model are placeholders, the wrist is ideal, and the mass and friction of every piece are assumed. The 63 numbers of a move fit its scene, and the last column of the table is where each one ends. The ball is also lost with a softer contact or more spin friction in the contact model. With half or double the servo gains every piece is kept and still turns.

## Physics level

`cyberstudio play` is the one place in this package where a policy of your own meets contact physics. It takes the pinch of the CyberPhysics screen (one three-finger grasp recorded from a person, moved onto one CyberDex hand) and runs it in MuJoCo on the processor of your machine. Your policy adds a correction to the joint targets of the recorded motion.

The level needs numpy and mujoco in the Python that runs CyberStudio. From a clone that is the first line below. An installed copy has an environment of its own: `cyberstudio doctor` prints the command for it.

```bash
pip install numpy mujoco                     # or: pip install ".[physics]"
cyberstudio play                             # the level, the score of the reference alone, what to do next
cyberstudio play info --json                 # the same as data: every entry of the observation and every joint
cyberstudio play search [--rollouts 600] [--seed 0] [policy.json]   # random search, written to policy.json
cyberstudio play run [policy.json | policy.py]                      # 63 rollouts, the grid, a certificate
cyberstudio verify <certificate.json>        # play a certificate again and compare
cyberstudio play clip [policy.json | policy.py | <run id>]          # one rollout as a short video you can send
cyberstudio play clip policy.json --grams 120 --friction 0.3 --start 2   # a what-if: another weight, a chosen rollout
cyberstudio play submit policy.json --author <name>                 # enter it on this machine's board
cyberstudio play board
cyberstudio play board --public                                      # the one board for everyone, when it is open
```

| | |
|---|---|
| A rollout | 333 control steps of 20 ms: the recording at half speed, then a hold. The piece is pinned in its box until the step at which the recording shows it leaving |
| A policy sees | 18 numbers: a constant, where the person's glove reads a touch on each finger at this step, which of those touches the simulation is missing, where the recording has the piece minus where it is, and four bumps that mark the time. It does not see where the piece started |
| A policy returns | 27 numbers between -1 and 1, one per joint, added to the joint target and scaled per joint |
| The score | 63 cells: fingertip friction 0.8, 0.6, 0.4, 0.3, 0.2, 0.15, 0.1 by nine starts of the piece, 2 mm apart. A cell counts when the piece is lifted to 80% of the recorded height, stays within 30 mm of the recorded path and within 30° of how the recording holds it from first touch to release, and ends at rest within 40 mm of where the recording sets it down |
| The reference alone | 6 of 63, and 0 of 9 at the hand model's friction of 0.3 |

A policy written as data is a `cyberstudio.policy/v1` document of kind `schedule` (open loop: joint offsets at chosen steps, interpolated), `linear` or `mlp` (feedback on the observation), or `sum`. It is read and never executed, so the page, the MCP tools and the board accept it. A policy written as code is a Python file with `def policy(observation)`. Only the command line runs it, and `cyberstudio verify` asks for `--trust-code` before it runs one from a certificate.

Every run writes a certificate (`cyberstudio.play-cert/v1`) into `play/<level>/runs/` in the home folder: the policy, a hash of the level's code and files, the grid, the numbers of every cell, and the versions it was made with. The page at `/play` lists the runs of this machine and replays any cell of a data policy: the hand and the piece in 3D, the contact force on each pad, the height of the piece and its distance from the recording. It can also score the policy in its text box and search for one.

`cyberstudio play explain <run> --challenge <id>` says why one version fails one challenge: the three checks next to what each is held against, the first one that fails, the step of the rollout where it breaks, and the address that opens the first screen on that step. A possible cause is printed as a guess with the fields it rests on, and what a rollout does not sample is printed as not available. For the two runs that ship with a challenge it reads the rollout that was recorded and simulates nothing. The same document is `GET /api/play/explain` and the MCP tool `explain_physics_run` (`cyberstudio.explain/v1`, in [`cyberstudio/play/explain.py`](cyberstudio/play/explain.py)).

`cyberstudio play pack <run> --challenge <id>` exports one result as a challenge package, `<challenge>.<run>.challenge.zip`: five JSON documents (the conditions, the policy as data, the score on the whole grid, the explanation, and a manifest with the software it was made with and the hash of every file) and no code. It is written into the folder you are in, or to `--out`, and sent nowhere. `cyberstudio verify <file>` checks one on any machine: it compares the list of files and every hash, the version of the level and the conditions, then plays the policy again on the whole grid and compares the verdict and the numbers. It answers `reproduced`, `differs`, `not_checked` (with `--no-run`, without `numpy` and `mujoco`, or when the MuJoCo release here did not play the level) or `refused`, with the reason in one word and in a sentence. A result is repeatable on one MuJoCo release: when the release here is another one, the answer names both and the command that installs the one the package was made with, and `cyberstudio doctor` warns about it. A package over 2 MB, one with a file too many or too few, one that was edited, one made for another version of the level and one whose policy is code are refused. Nothing in a package is ever executed ([`cyberstudio/play/pack.py`](cyberstudio/play/pack.py)).

`cyberstudio play clip` records one rollout as a short video: the recording alone on the left, the same rollout with the policy on the right, the word SIMULATION on every picture and the verdict of the level on the last one. It draws the states of the same rollout the score judges, with MuJoCo's own renderer, into `play/<level>/clips/` in the home folder, and prints a caption to send with the file and a still of the last picture. Left to itself it shows the most slippery rollout the policy holds and the recording does not. `--grams`, or a `--friction` the level does not score, makes the clip a what-if: the picture and the caption say that it is not part of any score. mp4 and gif need ffmpeg; without it the clip is an animated PNG at half the size.

For an agent that has a shell and its own chat, memory and schedule, [`skills/cyberstudio-hand/SKILL.md`](skills/cyberstudio-hand/SKILL.md) is this level as one skill file: read the level, write a policy, score it, record a clip, send it. It uses the `cyberstudio play` commands and nothing else of this package. It was tried once, with Codex 0.146.0 on macOS and one sentence from its owner. Codex found the skill in `.agents/skills` by itself, practised with `cyberstudio play search`, and its certificate re-runs. Its command sandbox hides the display, so `cyberstudio play clip` could not draw there; Codex drew a flat picture of its own and said so. The same clip came out of `record_physics_clip` over MCP, which runs outside that sandbox. It was not tried inside any other agent.

The board is scored by the machine it runs on. An entry is played again on 12 starts drawn from a seed derived from the policy, at all seven frictions, so a score cannot be typed in and the public starts cannot be learned by heart.

### The public board

A level also has one board for everyone, judged in one place: a workflow of the repository that holds the board.

```bash
cyberstudio play board --public                       # the ranking, as the judge last wrote it
cyberstudio play submit policy.json --public          # enter: opens an issue from your GitHub account, with the GitHub command line
cyberstudio play submit policy.json --public --link   # or print a link that opens the same issue filled in, and post nothing
```

An entry is a policy written as data, in an issue whose title starts with `[entry]`. The workflow [`.github/workflows/board.yml`](../.github/workflows/board.yml) plays it on 240 trials drawn from a secret that only the repository holds: the seven public frictions on 24 starts that are not the public ones, and 72 held-back trials whose fingertip friction (0.2 to 0.8) and weight of the piece (30 to 80 g) are drawn as well. It answers on the issue with how many trials held, per public friction and for the held-back trials together, and never says which. One account enters at most 3 times in 24 hours. The same policy is listed once. The entries that ship with the level are on the board from the first day and are judged like any other. A score written in an entry is never used, and nothing in an entry is executed.

The rows and the ranking are files on the branch `board-data`. `/play` shows the ranking above the board of this machine, and the static copy reads it from that branch. Over MCP an agent can read the public board and get the link of an entry. It cannot post one: a person sends it.

To open a board in a repository: put the workflow on the default branch, set the repository secret `CYBERSTUDIO_BOARD_SECRET` to a long random value, and run the workflow once by hand. Run it by hand again after the level or the secret changes: every row is judged again. `CYBERSTUDIO_BOARD_REPO=owner/name` points the commands and the page at another repository.

The public board of this repository is not open yet. The mechanics were run end to end in a private repository only.

**Good to know.**

- In simulation, on one recording of one person and one object. A policy that scores well has learned this grasp, not grasping.
- The mass and friction of the piece are assumed, and the servo gains of the hand are placeholders. The friction of the real fingertips was not measured. The gift box is not simulated.
- The same policy gives the same result every time on one machine. Whether another processor or MuJoCo version resolves every contact the same way has not been checked. A certificate records what it was made with, and `verify` says so when the versions differ.
- The board of your machine is scored on starts you can compute, so a policy can be tuned to them and the board's noise can be mined. The public board holds its trials back and has limits of its own: entries are public, so anyone can copy one and change a digit; the daily limit is per account, and nothing stops one person from using several; every answer gives a few numbers about the trials away, so the secret has to be changed from time to time; and the machine of the judge decides. It is not open on this repository yet.
- A clip was drawn on macOS only. On Linux without a screen it needs EGL or OSMesa, and that was not tried. Inside a sandbox that hides the display, as the command sandbox of Codex does on macOS, it cannot be drawn at all; the MCP tool can, because the server runs outside. The score needs none of this.
- Which way up the piece lies is checked while it is held, not at the end. The scene has no box to set it into, and every rollout that passes ends with the piece at rest on its edge. A clip shows that with the verdict that it was set down.
- The numbers in this section were measured on the machine that built the level. In our own short searches no policy passed at friction 0.15 or below. Whether one exists is not known.

The level's files are in `cyberstudio/play/levels/pinch/`. `tools/pipeline/level.py` writes them from the pinch scene, checks that the level's model is that scene, and writes the rollouts the static copy shows.

## Hand attributes

`cyberstudio attributes` asks a plainer question than the level: which ways of taking an object work for one CyberDex hand at all. An attribute is one named way for a hand to act on an object. The first layer is `pick`: take the object from a table, lift it and hold it. A pick attribute is named `shape.approach.axis.region`:

| Part | Values |
| --- | --- |
| shape | `pinch2` (thumb and index), `tripod` (thumb, index, middle) or `pinch5` (thumb and four fingers) |
| approach | `top`, down onto the object, or `side`, in along the table |
| axis | the fingers close across the `narrow` or the `wide` width of the object |
| region | at the `centre` of mass, or near one `end` |

That is 24 attributes. Each is tried on the 16 distinct rigid objects of the scenes in Objects, and nothing is tuned per object. A cell of the matrix is one attribute on one object: the hand comes in, closes, lifts 120 mm and holds for one second. A trial counts as held when the object rose with the hand, is off the table, and neither slipped in the hand nor was still moving at the end of the hold. A cell is 20 trials: four pad frictions (0.3, 0.5, 0.7 and 1.0), each from five starts a few millimetres off. Every cell is scored twice: with the default settings, and with the best of nine settings of depth and squeeze, which a search picks on five other starts.

```bash
cyberstudio attributes                                            # the matrix that ships, as a table; needs nothing installed
cyberstudio attributes --json                                     # the same as data: every cell with its counts
cyberstudio attributes cell bottle-cap tripod.top.narrow.centre   # run one cell again here, a few seconds (needs numpy and mujoco)
cyberstudio attributes cell <object> <attribute> --search         # search its settings again as well, about 20 s
cyberstudio attributes matrix --out pick.json                     # the whole matrix again, a few minutes with one process per core
cyberstudio run --open                                            # then open /attributes
```

The screen at `/attributes` (**CyberPhysics → Attributes**) draws the matrix: one row per object, one column per attribute, the number of trials held in each cell. A cell opens with a picture of the end of one rollout, or a short clip for eight of them, with its counts by pad friction, where its trials ended and the setting the search kept. A cell that could not be tried says why. **Run it again here** plays the cell on your machine and says whether the counts are those of the matrix that ships. The same over HTTP: `GET /api/attributes/pick`, and `POST /api/attributes/cell` with `{"object": ..., "attribute": ..., "search": false}`.

What the matrix that ships says (made on one machine, MuJoCo 4.2.0):

- 128 of the 384 cells could be tried. The other 256 say why not: the object is wider than the hand opens (81), the hand would be in the table (77), the object is too flat for the fingers to close on (60), the open hand would start inside the object (32), or there is nothing to close on at that place (6). Four objects have no cell at all: the key blade, the key ring, the basin and the plate.
- 834 of 2,560 trials held after the search, 604 with the default settings. 38 cells hold in at least half of their trials, 29 never hold.
- The search made 9 cells worse on the starts it did not see. It is a first pass over nine settings, not an optimiser.

What it does not say:

- **In simulation.** The same picks on a real hand are the step that follows.
- **The servo gains are placeholders.** The fingers close to a position, not to a force. Grip forces of tens of newtons on objects of a few grams are a sign of that.
- **The pad friction is swept, not measured.** It stands in for the whole hand.
- **A floating left hand with no arm**, rigid objects, an ideal table. Reach and arm collisions are not checked, and a round piece that stands upright does so only because of that table.
- **Held is judged for one second.** Longer holds and carrying are not tested.
- **One layer, one hand, sixteen objects.** Placing, object on object and two hands are not in yet, and no skill is deposited from a cell.
- The same cell gives the same counts every time on one machine. Whether another processor or MuJoCo version does has not been checked. `cyberstudio attributes cell` says so when the counts differ.
- The matrix carries a hash of the code and files that made it. The command and the screen say when the code of a copy differs from it.

The code is in `cyberstudio/attributes/`: `spec.py` holds what is tried and how it is scored, `catalog.py` reads the matrix with the standard library alone. `python tools/attributes/build.py` writes the matrix, a picture of every cell and the clips into `cyberstudio/web/assets/attributes/` (the file `pick.json` is a `cyberstudio.hand-attributes/v1` document). It needs numpy and mujoco, and for the pictures ffmpeg and an OpenGL context that opens without a window. The pictures were drawn on macOS only.

## Physics training

Training needs Linux and an NVIDIA GPU, so this package does not launch it. `cyberstudio plan <skill>` prints the exact CyberMimic commands, and `cyberstudio ingest-eval` reads the evaluator's output back in and records it next to the skill. A run with a named checkpoint is recorded as `policy_evaluation`. A run without one is the zero-residual reference and is recorded as `teacher_replay`.

A skill's manifest names its own task, reference folder and scripts under `training`, so a skill outside the tracking line gets the right commands. `spray-bottle` is the first: its reference is a person's recorded right hand moved onto CyberDex (`kinematic_reference`: no physics has checked that the bottle follows), and its plan points at the `Dex-Ego-Spray` task. It is not part of the Assembling Christmas chain, so it has a reference replay and a plan but no practice.

## Sharing

- **Record clip** in the workspace plays the full run and saves a 1280 × 720 video to `workspaces/<body>/clips/`. The result panel and a PRACTICE MODEL watermark are burned into every frame.
- **`get_morning_report`** (MCP) and `cyberstudio report` return the report text, its evidence level and the files that go with it. Send them through any channel.
- **Feishu** is optional: `cyberstudio practice --feishu` or the `send_morning_report` tool, with `lark-cli` installed and a recipient in `CYBERSTUDIO_FEISHU_USER_ID` or in an untracked `config.json` (`{"feishu_user_id": "..."}`).

## Static copy

`python3 packaging/pages.py` writes the screens of the flow, from the pipeline to CyberMemory, into `dist/pages` as plain files. A static host such as GitHub Pages can then serve them with no app behind them.

```bash
python3 packaging/pages.py --base /CyberStudio --serve 8800   # build for a site served under /CyberStudio, then look at it on port 8800
```

- The screens, the 3D scenes, the recordings and the downloads are the same as in the local app. Every address a screen names gets `--base` in front, and a screen becomes a folder (`/pinch/`).
- What the app answers with a program (`/api/flow`, `/api/memory`, `/api/media`, `/api/play/level`, `/api/play/challenge`, `/api/attributes/pick`) is asked once from an app on an empty home and written as a file. `packaging/pages_static.js` is added to every screen and sends those addresses, the physics downloads and the packed recordings to their files.
- The bench (`/workspace`), the teacher replay and the arena are not in the copy. They change a body on disk, so they open in the local app only. There is no MCP endpoint either.
- The physics level (`/play/`) is in the copy without its simulation: it replays the rollouts that `tools/pipeline/level.py` wrote into `web/assets/play/`, and says how to run the level on your own machine.
- The first screen (`/try/`) is in the copy with the same rollouts. A link copied there is the address of the copy. For a browser without 3D it shows the pictures in `web/assets/play/frames/`, which `node tools/play/frames.js --base http://127.0.0.1:8791` takes from the 3D scene of a running app. Take them again when the level changes: the pictures name the version they were taken with, and the page shows none for another version.
- The copy sends nothing by default. `--events <address>` (or `CYBERSTUDIO_EVENTS_URL`) builds a copy whose first screen sends its events to a receiver of your own: see [`packaging/events-worker`](packaging/events-worker/README.md). That receiver is written and tested on one laptop and is not deployed.
- Attributes (`/attributes/`) is in the copy without its simulation too: it shows the matrix and the pictures that ship, and says how to run a cell on your own machine.
- The manual in `docs/manual` is built into the copy as `/manual/`, and the screens and its pages lead to each other. `--no-manual` leaves it out.
- Everything under `cyberstudio/web/assets` and `media/` goes into the copy. Check who can open the site before you publish it.

`.github/workflows/pages.yml` at the top of the repository builds this copy and publishes it to GitHub Pages on every push to `main` that touches `CyberAgent/` or what the manual is built from (`docs/`, `README.md`, `MILESTONES.md`).

## MCP tools

| Tool | What it does |
|---|---|
| `adopt_body` | Create or switch to a named body |
| `get_body_status` | Joint angles for both hands, simulated tactile state, practice history, budget used |
| `move_hand` | Drive `left`, `right` or `both` hands to a preset pose or 23 custom joint angles |
| `play_stage` | Replay one stage, one group (`Unbox`, `Glue`, `Assemble`) or the whole chain |
| `list_cyberhub_skills` | The skills in the hub, with the evidence each one can back |
| `install_skill` | Install the task or one policy into the body |
| `practice_skill` | Practice, diagnose the hand-offs, update `MEMORY.md`, write the report and certificate. Takes `seed`, `backend` and `agent_model` |
| `read_physical_memory` | Read `BODY.yaml` and `MEMORY.md` |
| `get_morning_report` | The latest report as text, with its evidence level and attachments |
| `send_morning_report` | Send that report to Feishu through `lark-cli` |
| `plan_physics_training` | The CyberMimic commands that train and evaluate a skill in physics simulation |
| `export_real_eval` | Export a real-robot test package: a local file, status `LOCAL_TICKET_ONLY`, nothing is sent |
| `open_workspace` | Start the local 3D page if it is not running and return its URL, with the address of the Pipeline screen and of the arena. It stops with the agent session |
| `get_arena` | The arena's rules, known limits, units and boards |
| `submit_to_arena` | Enter a unit with the settings the body last practiced. The environment scores them |
| `get_physics_level` | The physics level: what a policy sees and moves, the policy format, the score grid, a policy to start from, the limits. Read-only |
| `run_physics_policy` | Score a policy written as data, or an earlier run by its id: the points, the grid, the check that failed in each cell, the certificate, the address that replays it |
| `search_physics_policy` | A first policy by random search (`rollouts`, `seed`, `start_policy`), returned as data |
| `get_physics_board` | This machine's board for the level. Every entry is played again. `public` reads the public board instead |
| `submit_physics_policy` | Enter a policy on that board. `author` and `agent_model` are declared. With `public` it returns the link of an entry and posts nothing |
| `record_physics_clip` | One rollout as a short video file, with a still and a caption to send with it. `grams` or an unscored `pad_friction` makes it a what-if |
| `start_physics_task` | Start a search inside a budget on one challenge (`challenge`, `rollouts`, optional `candidates`, `run`, `circle_mm`, `mode`, `key`). `mode` is `cell` (the cell of the goal: the wrist at the release only, one simulation for each candidate, at most 288 in all) or `grid`. The budget is the person's to give. One task runs at a time; the same `key` returns the same task, and is refused for another goal or budget |
| `get_physics_task` | A task's state, why it ended, what it spent and on what, the version it started from and the best one found, and the cells gained and lost |
| `stop_physics_task` | Stop the running task. It checks the best candidate it has and stops; what it finished is kept, and it can go on inside the same grant |
| `explain_physics_run` | One version on one challenge (`challenge`, optional `run`, `circle_mm`): the three checks with what was measured, the first one that fails, the step where it breaks, a link that opens the first screen on that step, and the possible causes. Every cause is marked as a guess, and what a rollout does not sample is listed as not available |
| `keep_physics_version` | `action` keep or undo on one challenge, when the person says so. Keep takes a `run`, or the version the last finished task found. A version its task found to be no better is refused. Nothing is deleted and nothing is simulated |
| `pack_physics_challenge` | Export one result as a challenge package (`.challenge.zip`, five JSON documents, no code) into the home folder of this machine. Nothing is sent |
| `check_physics_challenge` | Check a package someone handed over (`file`, `rerun`): the list of files and every hash, then the policy played again here on the whole grid. `state` is `reproduced`, `differs`, `not_checked` or `refused`, with the reason. Nothing in a package is executed |

The thirteen physics tools do not use a body. The ones that simulate need `numpy` and `mujoco` in the Python that runs the server, and say so when they are missing.

## Files of a body

```text
workspaces/adam/
├── BODY.yaml                  embodiment, joint limits, tactile semantics
├── MEMORY.md                  practice log and failure diagnoses, human-editable
├── state.json                 live state shared by the MCP server and the web page
├── clips/                     recorded clips
└── skills/assembling-christmas/
    ├── SKILL.md
    ├── policy.json
    ├── chain_report.json      per-round results and hand-off diagnosis
    └── eval_cert.json         practice certificate
```

Arena entries made on this machine are in `arena/s0/entries/` next to `workspaces/`.

## Tests

```bash
python3 -m unittest discover -s tests        # about 350 tests, about 20 seconds; a few minutes where numpy and mujoco are installed and the physics level, a task and a cell of the attributes matrix are played too
cyberstudio run --port 8791 &
node tests/e2e_ui.js                         # 333 browser checks; needs Chrome and Node 22+
SCENE=xmas node tests/e2e_ui.js              # the same checks in the Christmas backdrop
# 9 more checks press the Codex button of /try when the server was started with the stand-in of the tests, which asks no model:
#   PATH=$PWD/tests/fake_codex:$PATH CODEX_HOME=$(mktemp -d) cyberstudio run --port 8791 &
python3 packaging/build.py                   # the wheel, the Claude Desktop bundle and the installer archive, into dist/
python3 tests/e2e_package.py                 # 65 checks on those packages, in an empty home
python3 packaging/pages.py --base /CyberStudio --serve 8800 &
node tests/e2e_pages.js                      # 108 browser checks on the static copy, served the way a static host does
```

The browser run practices, records a clip and submits an arena entry, so point it at a throwaway home: `CYBERSTUDIO_HOME=$(mktemp -d) cyberstudio run --port 8791`. It also writes screenshots of every page. `SCALE=2 OUT=<folder> node tests/e2e_ui.js` writes them at twice the resolution.

The package run unpacks the installer archive into a new empty home with only the system's own Python on the `PATH`, installs, compares the installed files with the source tree, practices, serves every page and `/mcp`, connects Claude and ChatGPT into that empty home, starts the servers those entries name from a folder that holds a decoy `cyberstudio` package, installs again, uninstalls, and starts the `.mcpb` bundle the way its manifest says. Where the real `claude` and `codex` commands are on the machine it also has them read the entries (those checks are skipped otherwise). It does not open the desktop apps.

## Hardware notes

- **CyberDex v1** is 23-DoF per hand: 21 finger joints and a 2-DoF wrist (`J0` to `J22`).
- **CyberGlove** provides 11 channels per hand at 200 Hz. Readings are signed 24-bit raw ADC contact-related observations, never calibrated forces (`tactile_calibrated_force: false`). Tactile values in the workspace are simulated.

Licence: the code and the CyberDex hand model are under the Apache License 2.0 ([`LICENSE`](LICENSE)). Data, media and documentation are under CC BY 4.0. The footage of the recorded person, the recorded body surface and the Christmas room models are not licensed. The full list is in [`NOTICE`](../NOTICE) at the top of the repository.

Third-party models and code: `cyberstudio/web/assets/f501/body.bin` holds the Apollo robot body (Apache-2.0, `LICENSE.apollo`) and the Wuji Hand 2 by Wuji Technology (MIT, `LICENSE.wuji`); `tools/pipeline/body.py` changed both by reducing their triangles. `cyberstudio/web/assets/salon/` holds three.js r170 with GLTFLoader, RoomEnvironment and BufferGeometryUtils (MIT, `THREE-LICENSE.txt`) and the room of the Christmas Salon demo. `cyberstudio/web/assets/physics/live/closeup/` holds six objects of that demo and the CyberDex hand for close-ups; its `src/meshopt_decoder.js` is from meshoptimizer (MIT, notice in the file). `cyberstudio/web/assets/three.bundle.js` is three.js (MIT licence, notice in the file). `cyberstudio/web/assets/studio.js` (lighting, the two room backdrops, reflections and post-processing shared by the workspace, the replay page and the physics page) is part of this project. `cyberstudio/web/assets/cyber.css` holds the colours and parts every screen shares; `shell.css` and `flow.js` hold the shell every screen sits in (the title bar with the five stages, and the bar of the stage with its views); `flow.css` holds the panes of the flow screens; `bench-preview.mp4` is a 10 s recording of the bench page itself. The files in `cyberstudio/web/assets/scribe/` come from one real recording (signals, labels, one frame and a 3 s clip of its head-camera video) and from `tools/pipeline/run.py`. `cyberstudio/web/assets/fonts/` holds Inter and JetBrains Mono, Latin subsets, under the SIL Open Font License 1.1 (licence texts in that folder). The CyberOrigin logo files are CyberOrigin's mark. The files in `cyberstudio/web/assets/physics/` are generated by `tools/physics/build.py` from the CyberDex v1 simulation model; MuJoCo (Apache-2.0) is needed only to regenerate them and is not bundled.
