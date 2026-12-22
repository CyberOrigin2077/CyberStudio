# CyberStudio

[CyberPhysics assets](CyberPhysicsAssets/README.md) on this branch include ten interaction studies, editable Blender projects, simulation packages and a chaptered demonstration film. Use Git LFS for the binary files.

**Give your AI a body.** CyberStudio lets a researcher, or an AI agent working for one, pick a dexterous-manipulation skill, practice it, and get back a report in which every number says what kind of evidence it is.

> While you sleep, your robot learns.

![CyberStudioAgent workspace](CyberStudioAgent/docs/workspace_preview.png)

Every robot result in this repository is simulation. None was measured on a physical robot. The showcase also carries recorded human demonstration video, which is source material and not a robot result.

## What is in this repository

| Folder | What it is | Runs on |
|---|---|---|
| [`CyberStudioAgent/`](CyberStudioAgent/) | The agent-facing workspace: a local 3D page, the `cyberstudio` command line, an MCP server with 15 tools (stdio and HTTP) that one command adds to the Claude and ChatGPT desktop apps and that installs as a plugin in Claude Code, Codex and Gemini CLI, an offline installer, five screens that follow one real recording from CyberData through CyberScribe, CyberMimic and CyberPhysics into CyberMemory, the bundled skill hub (CyberHub), practice backends, reproducible practice certificates and a stage-level arena. Python standard library only. | Any laptop, Python 3.9+ |
| [`CyberMimic/`](CyberMimic/) | Physics training and evaluation: reference-tracking policies with PPO on mjlab and MuJoCo Warp. | Linux with an NVIDIA GPU |

The offline researcher showcase (recorded whole-body skills, first-person and demonstration video) is in its own repository, [`CyberOrigin2077/CyberStudioWeb`](https://github.com/CyberOrigin2077/CyberStudioWeb). Its video and meshes are large, so it is kept apart from the code here.

How the parts fit together is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). The skill package format is in [`docs/SKILL_PACKAGE.md`](docs/SKILL_PACKAGE.md). The arena is in [`docs/ARENA.md`](docs/ARENA.md). The plan is in [`MILESTONES.md`](MILESTONES.md).

## Quick start

### Agent workspace (five minutes, no GPU)

```bash
pip install ./CyberStudioAgent
cyberstudio init             # creates a body and prints the MCP config for your agent
cyberstudio run --open       # http://127.0.0.1:8791: the pipeline screen; the 3D workspace is at /workspace
cyberstudio practice         # practice the 12-stage chain once and write a certificate
```

Without installing: `cd CyberStudioAgent && python3 run.py run --open`.

### Let Claude or ChatGPT call it

```bash
cyberstudio connect          # which AI apps are on this machine; writes nothing
cyberstudio connect all      # add the server to Claude, ChatGPT and Claude Code, and say what was written
```

Each app keeps a copy of its settings file as it was, and `--remove` undoes the change. For a machine with nothing but Python, `python3 packaging/build.py` in `CyberStudioAgent/` builds an installer archive (`install.sh`, the wheel, a `.mcpb` bundle for the Claude desktop app and a guide). What was checked for each route, and what was not, is in [`CyberStudioAgent/README.md`](CyberStudioAgent/README.md#connect-an-agent).

### As an agent plugin (no install step)

```bash
claude plugin marketplace add /path/to/CyberStudio && claude plugin install cyberstudio@cyberstudio   # Claude Code
codex plugin marketplace add /path/to/CyberStudio && codex plugin add cyberstudio@cyberstudio         # Codex
gemini extensions link /path/to/CyberStudio/CyberStudioAgent                                          # Gemini CLI
```

The plugin starts the same MCP server and keeps its bodies in `~/.cyberstudio`. What was checked in each client is listed in [`CyberStudioAgent/README.md`](CyberStudioAgent/README.md#connect-an-agent).

The built-in task is **Assembling Christmas**: two CyberDex hands (23-DoF each) turn a sealed carton into a standing Christmas tree in 12 stages with no reset, using 7 policies.

### Physics training (Linux, NVIDIA GPU)

```bash
cyberstudio plan cut-tape    # prints the exact commands below for a skill
cd CyberMimic && uv sync
uv run python scripts/lunchbox/train.py Dex-Track-ConnCut --env.scene.num-envs 2048
TASK=Dex-Track-ConnCut CKPT=<checkpoint.pt> MODES=nominal,train N=1024 \
  uv run python scripts/cyberdex/eval_track.py | tee eval.log
cyberstudio ingest-eval --skill cut-tape --log eval.log --checkpoint <checkpoint.pt>
```

### Researcher showcase

```bash
git clone https://github.com/CyberOrigin2077/CyberStudioWeb.git
cd CyberStudioWeb && python3 start.py     # http://127.0.0.1:8765
```

## Evidence levels

Every number and every motion in CyberStudio carries one of these labels. A weaker level is never reported as a stronger one, and a demonstration's success is never reported as a policy's success.

| Level | Meaning | Available today |
|---|---|---|
| `keyframe_preview` | Hand-authored motion for illustration. No physics. | The hands in the agent workspace |
| `surrogate` | A parametric practice model. No physics. Its numbers are synthetic. | The 8 skills of the Assembling Christmas chain |
| `kinematic_reference` | A person's recorded motion moved onto the robot hand. No physics: nothing has checked that the object follows. | `spray-bottle` (right hand, from a head-camera and glove recording) |
| `teacher_replay` | States recorded from a scripted or teacher controller in a physics simulation. Not a trained policy. | `cut-tape`, `open-box`, and stages 02 to 04 of the chain. The physics probes page is at this level too: a fixed script, no skill and no policy |
| `policy_evaluation` | A trained policy run on its own in a physics simulation. | The path exists (`plan`, `ingest-eval`), and no result is checked in through it. The screens of the flow show recorded runs of 20 policies that were trained outside this repository. |
| `real_hardware` | Measured on a physical robot. | None. Real-evaluation tickets are local files only. |

## Status

| Works today | Not built yet |
|---|---|
| One-command workspace, CLI and MCP server | Launching physics training from the workspace |
| Agent plugin for Claude Code, Codex and Gemini CLI (install and server start checked) | A full model session in each client; Windows and Linux |
| Skill packages loaded from a file registry, with validation | Running a trained policy in the browser or on the laptop |
| Practice certificates that anyone can re-run and check (`cyberstudio verify`), naming the skill author and the directing agent | Cloud training backend |
| Arena skeleton: a board per policy and for the chain, scored by the environment (season 0, practice model, no ranking weight) | Physics entries, contact-level rules, a hosted arena with held-back seeds |
| Teacher replay page drawn from recorded simulation states | Teacher references for stages 05 to 12 |
| The recorded person replayed in a 3D twin of the room, with the 23 subtasks and the objects that move in each | Object poses measured from the recording (the twin's were built by hand); the showcase's CyberDex clips, which do not say how they were made |
| The flow on one real episode: a recording with touch is annotated, cut into sub-clips, moved onto CyberDex with its contact plan, replayed in CPU simulation, measured against the glove, and deposited in memory as a skill and a chain of decisions (the pads touch on time and the static grasp holds; the piece is not lifted, so the deposit is a failure) | A trained policy for that episode; a replay that lifts and places the piece; more than one recording |
| The same recording cut into 22 steps, shown next to the person: 20 with a policy trained for CyberDex, 7 of 21 joins without a reset, and four whole-body tasks as a planned control (all simulation) | Policies for the two open steps; the whole recording in one go; the weights in this repository; a real hand |
| Physics lab page: one hand touching rigid and soft objects in two scenes, with contact forces, friction and deformation checked against the simulation's own inputs (scripted, CPU simulation) | Material values measured on real objects; comparison with CyberGlove recordings; probes driven by a policy |
| Shareable clip with the result and a SIMULATION watermark burned in | Hosted showcase, public skill registry |
| Channel-neutral report (Feishu is one optional channel) | Real-hardware evaluation |

## Tests

```bash
cd CyberStudioAgent
python3 -m unittest discover -s tests      # 203 tests: hub, practice, certificates, arena, plugin, MCP over stdio and HTTP, connect, packaging, CLI session, physics recordings, memory deposits, English only
cyberstudio run --port 8791 &              # then, with Chrome and Node 22+:
node tests/e2e_ui.js                       # 125 browser checks
python3 packaging/build.py && python3 tests/e2e_package.py   # 64 checks: install the built packages into an empty home and exercise them
```

## Hardware notes

- **CyberDex** is 23-DoF per hand: 21 finger joints and a 2-DoF wrist, `J0` to `J22`. The physics model replaces the wrist with a 6-DoF floating base, so references carry 27 values per hand.
- **CyberGlove** has 11 channels per hand at 200 Hz. Its readings are signed 24-bit raw ADC contact-related observations, never calibrated forces (`tactile_calibrated_force: false`). Tactile values shown in the workspace are simulated.
