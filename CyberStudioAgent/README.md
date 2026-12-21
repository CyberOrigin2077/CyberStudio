# CyberStudioAgent: give your AI a body

> **While you sleep, your robot learns.**

`cyberstudio` gives any AI agent two **Virtual CyberDex** hands (23-DoF each), a skill hub, a practice loop and a report it can hand back to you. It is one Python package with no third-party dependencies. It runs on a laptop.

![Workspace](docs/workspace_preview.png)

## Read this before quoting a number

- **Everything here is simulation.** No result comes from a physical robot.
- **Practice runs on a surrogate**, a parametric practice model with no physics. It reproduces the structure of the hand-off problem so the agent loop, diagnosis, memory and reports can be exercised in seconds. Its success rates are synthetic. The gate and the certificate describe that surrogate run only.
- **The 3D hands are a keyframe motion preview.** The hand model is the real CyberDex geometry; the props are stand-ins.
- **The teacher replay page shows recorded physics-simulation states** from a scripted or teacher controller. It is not a trained policy.
- **Real-evaluation tickets are local files.** Nothing is sent anywhere.
- **Practice cost is an illustrative compute budget, not a price.**

Each of these is an evidence level. The full table is in the [repository README](../README.md#evidence-levels).

## Quick start

```bash
pip install .                # from this folder; Python 3.9+
cyberstudio init             # creates the body "Adam" and prints the MCP config
cyberstudio run --open       # http://127.0.0.1:8791
```

Or without installing: `python3 run.py run --open`.

State is kept in `CYBERSTUDIO_HOME`. If that is not set, a source checkout keeps it next to `run.py` and an installed package uses `~/.cyberstudio`.

### Connect an agent

`cyberstudio init` prints the exact block for your machine. It looks like this:

```json
{
  "mcpServers": {
    "cyberstudio": { "command": "cyberstudio", "args": ["mcp"] }
  }
}
```

This works with OpenClaw, Claude Code, Cursor, Factory Droid and any other MCP client. For OpenClaw you can also drop [`openclaw/SKILL.md`](openclaw/SKILL.md) into your skills folder. Tool calls and the web page share one state file, so an agent's `play_stage` or `move_hand` call shows up in the browser.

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
cyberstudio practice                         # the 12-stage chain; writes a certificate
cyberstudio practice --skill glue-base       # one policy
cyberstudio practice --seed 42               # a fixed seed repeats the run exactly
cyberstudio verify <eval_cert.json>          # re-run a certificate and compare
cyberstudio report                           # the latest report as text
cyberstudio skill list | info <id> | validate
cyberstudio backends                         # which practice backends work on this machine
cyberstudio plan cut-tape                    # commands for physics training with CyberMimic
cyberstudio ingest-eval --skill cut-tape --log eval.log --checkpoint <name>
cyberstudio mcp                              # MCP server over stdio
```

## Certificates

Every practice writes `eval_cert.json` with the backend, the evidence level, the seed, the settings, a hash of the practice model and skill definitions, and a hash of the result. Anyone can check it:

```bash
cyberstudio verify workspaces/adam/skills/assembling-christmas/eval_cert.json
```

The command re-runs the practice and fails if the result differs or if a number printed on the certificate was edited.

## Teacher replay

![Teacher replay](docs/replay_preview.png)

`cut-tape`, `open-box` and the first part of the chain carry a recorded reference from CyberMimic. Open it from a skill card or at `/replay?skill=cut-tape`. The page draws only what was recorded: the carton, its four flaps, the 32 tape cells, the knife, the wrist frames, and the fingertips coloured by contact. Stages 05 to 12 have no recorded reference yet.

## Physics training

Training needs Linux and an NVIDIA GPU, so this package does not launch it. `cyberstudio plan <skill>` prints the exact CyberMimic commands, and `cyberstudio ingest-eval` reads the evaluator's output back in and records it next to the skill. A run with a named checkpoint is recorded as `policy_evaluation`. A run without one is the zero-residual reference and is recorded as `teacher_replay`.

## Sharing

- **Record clip** in the workspace plays the full run and saves a 1280 × 720 video to `workspaces/<body>/clips/`. The result panel and a SIMULATION watermark are burned into every frame.
- **`get_morning_report`** (MCP) and `cyberstudio report` return the report text, its evidence level and the files that go with it. Send them through any channel.
- **Feishu** is optional: `cyberstudio practice --feishu` or the `send_morning_report` tool, with `lark-cli` installed and a recipient in `CYBERSTUDIO_FEISHU_USER_ID` or in an untracked `config.json` (`{"feishu_user_id": "..."}`).

## MCP tools

| Tool | What it does |
|---|---|
| `adopt_body` | Create or switch to a named body |
| `get_body_status` | Joint angles for both hands, simulated tactile state, practice history, budget used |
| `move_hand` | Drive `left`, `right` or `both` hands to a preset pose or 23 custom joint angles |
| `play_stage` | Replay one stage, one group (`Unbox`, `Glue`, `Assemble`) or the whole chain |
| `list_cyberhub_skills` | The skills in the hub, with the evidence each one can back |
| `install_skill` | Install the task or one policy into the body |
| `practice_skill` | Practice, diagnose the hand-offs, update `MEMORY.md`, write the report and certificate. Takes `seed` and `backend` |
| `read_physical_memory` | Read `BODY.yaml` and `MEMORY.md` |
| `get_morning_report` | The latest report as text, with its evidence level and attachments |
| `send_morning_report` | Send that report to Feishu through `lark-cli` |
| `plan_physics_training` | The CyberMimic commands that train and evaluate a skill in physics simulation |
| `submit_real_eval` | Write a local ticket. Status is `LOCAL_TICKET_ONLY` |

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

## Tests

```bash
python3 -m unittest discover -s tests        # 50 tests, a few seconds
cyberstudio run --port 8791 &
node tests/e2e_ui.js                         # 20 browser checks; needs Chrome and Node 22+
```

## Hardware notes

- **CyberDex v1** is 23-DoF per hand: 21 finger joints and a 2-DoF wrist (`J0` to `J22`).
- **CyberGlove** provides 11 channels per hand at 200 Hz. Readings are signed 24-bit raw ADC contact-related observations, never calibrated forces (`tactile_calibrated_force: false`). Tactile values in the workspace are simulated.

Third-party code: `cyberstudio/web/assets/three.bundle.js` is three.js (MIT licence, notice in the file).
