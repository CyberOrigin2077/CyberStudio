# CyberStudio

**Give your AI a body.** CyberStudio lets a researcher, or an AI agent working for one, pick a dexterous-manipulation skill, practice it, and get back a report in which every number says what kind of evidence it is.

> While you sleep, your robot learns.

![CyberStudioAgent workspace](CyberStudioAgent/docs/workspace_preview.png)

Every robot result in this repository is simulation. None was measured on a physical robot. The showcase also carries recorded human demonstration video, which is source material and not a robot result.

## What is in this repository

| Folder | What it is | Runs on |
|---|---|---|
| [`CyberStudioAgent/`](CyberStudioAgent/) | The agent-facing workspace: a local 3D page, the `cyberstudio` command line, an MCP server with 12 tools, the bundled skill hub (CyberHub), practice backends and reproducible practice certificates. Python standard library only. | Any laptop, Python 3.9+ |
| [`CyberMimic/`](CyberMimic/) | Physics training and evaluation: reference-tracking policies with PPO on mjlab and MuJoCo Warp. | Linux with an NVIDIA GPU |
| [`CyberStudioWeb/`](CyberStudioWeb/) | The offline researcher showcase: recorded whole-body skills, first-person and demonstration video. Read [`PRODUCT.md`](CyberStudioWeb/PRODUCT.md) first. | Any laptop, Python 3.9+ |

How the parts fit together is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). The skill package format is in [`docs/SKILL_PACKAGE.md`](docs/SKILL_PACKAGE.md). The plan is in [`MILESTONES.md`](MILESTONES.md).

## Quick start

### Agent workspace (five minutes, no GPU)

```bash
pip install ./CyberStudioAgent
cyberstudio init             # creates a body and prints the MCP config for your agent
cyberstudio run --open       # 3D workspace at http://127.0.0.1:8791
cyberstudio practice         # practice the 12-stage chain once and write a certificate
```

Without installing: `cd CyberStudioAgent && python3 run.py run --open`.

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
cd CyberStudioWeb && python3 start.py     # http://127.0.0.1:8765
```

## Evidence levels

Every number and every motion in CyberStudio carries one of these labels. A weaker level is never reported as a stronger one, and a demonstration's success is never reported as a policy's success.

| Level | Meaning | Available today |
|---|---|---|
| `keyframe_preview` | Hand-authored motion for illustration. No physics. | The hands in the agent workspace |
| `surrogate` | A parametric practice model. No physics. Its numbers are synthetic. | All 8 bundled skills |
| `teacher_replay` | States recorded from a scripted or teacher controller in a physics simulation. Not a trained policy. | `cut-tape`, `open-box`, and stages 02 to 04 of the chain |
| `policy_evaluation` | A trained policy run on its own in a physics simulation. | The path exists (`plan`, `ingest-eval`). No result is checked in. |
| `real_hardware` | Measured on a physical robot. | None. Real-evaluation tickets are local files only. |

## Status

| Works today | Not built yet |
|---|---|
| One-command workspace, CLI and MCP server | Launching physics training from the workspace |
| Skill packages loaded from a file registry, with validation | Running a trained policy in the browser or on the laptop |
| Practice certificates that anyone can re-run and check (`cyberstudio verify`) | Cloud training backend |
| Teacher replay page drawn from recorded simulation states | Teacher references for stages 05 to 12 |
| Shareable clip with the result and a SIMULATION watermark burned in | Hosted showcase, public skill registry |
| Channel-neutral report (Feishu is one optional channel) | Real-hardware evaluation |

## Tests

```bash
cd CyberStudioAgent
python3 -m unittest discover -s tests      # 50 tests: hub, practice, certificates, MCP over stdio, HTTP
cyberstudio run --port 8791 &              # then, with Chrome and Node 22+:
node tests/e2e_ui.js                       # 20 browser checks
```

## Hardware notes

- **CyberDex** is 23-DoF per hand: 21 finger joints and a 2-DoF wrist, `J0` to `J22`. The physics model replaces the wrist with a 6-DoF floating base, so references carry 27 values per hand.
- **CyberGlove** has 11 channels per hand at 200 Hz. Its readings are signed 24-bit raw ADC contact-related observations, never calibrated forces (`tactile_calibrated_force: false`). Tactile values shown in the workspace are simulated.
