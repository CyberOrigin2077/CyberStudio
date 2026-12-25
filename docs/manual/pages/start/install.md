---
summary: One package on the Python standard library. Two more packages only if you want contact physics.
note: One package, Python 3.9 or newer · 3 min
time: 3 minutes
needs: Python 3.9 or newer
---
# Install

## What you need

| For | You need |
|---|---|
| The screens, the workspace, the command line, the MCP server, practice, the arena | Python 3.9 or newer. No third-party package, no GPU |
| The physics level and the hand attributes run on your machine | `numpy` and `mujoco` as well, on a laptop processor. MuJoCo 4.2.0 is built for Python 3.11 and newer |
| Recording a rollout as a video | OpenGL without a window, and `ffmpeg` |
| Training a policy with CyberMimic | Linux and an NVIDIA GPU. Not covered by this manual yet |

## Install from a clone

```bash
git clone https://github.com/CyberOrigin2077/CyberStudio.git
cd CyberStudio
pip install ./CyberAgent
cyberstudio doctor           # check this machine; read-only
```

To add contact physics in the same step:

```bash
pip install "./CyberAgent[physics]"      # the same as: pip install numpy mujoco
```

On Python 3.11 and newer the extra installs MuJoCo 4.2.0, the release that recorded the runs shipped with the level: another release can resolve a contact differently, and CyberStudio says so when it finds one. The two packages must be in the Python that runs CyberStudio. An installed copy has an environment of its own, and `cyberstudio doctor` prints the exact command for it.

## Run it without installing

Everything works from a checkout. In the `CyberAgent` folder, `python3 run.py` stands in for `cyberstudio`:

```bash
cd CyberStudio/CyberAgent
python3 run.py doctor
python3 run.py run --open
```

## Check the machine

`cyberstudio doctor` reads and changes nothing. One line per thing it looked at:

```text
cyberstudio doctor · version 0.4.0
  ok    Python          3.12 at <the Python that runs it>
  ok    Home            ~/.cyberstudio
  ok    Bodies          1 in ~/.cyberstudio/workspaces: adam
  ok    Skill hub       9 bundled skill packages validate
  ok    Practice model  loads: 12 stages, 7 policies. Its numbers are surrogate, not physics
  ok    Physics level   numpy and mujoco found: `cyberstudio play` runs here. Its numbers are simulation results
  ok    Clips           OpenGL opens without a window, ffmpeg writes mp4 and gif: `cyberstudio play clip` records a rollout here
  ok    Line editing    readline: tab completion and history in `cyberstudio shell`

  The CLI is ready.
```

Lines were shortened here. A line that starts with `warn` or `fail` says what to do about it.

| Line that is not `ok` | What it means | What to do |
|---|---|---|
| Physics level | `numpy` or `mujoco` is not in this Python | Run the `pip install` line that `doctor` prints |
| Port 8791 | Another program, or another copy of the app, already has the port | `cyberstudio run --port <another port>` |
| Clips | A rollout cannot be drawn without a window here | Everything else still works. Only `play clip` needs it |
| CyberMimic | The training code is not next to the package | Optional. Only `cyberstudio plan` uses it |

## Where it keeps its files

CyberStudio writes into one home folder and nowhere else.

| How you run it | Home folder |
|---|---|
| Installed package, or a plugin | `~/.cyberstudio` |
| From a checkout | Next to `run.py` |
| Either, with `CYBERSTUDIO_HOME` set | That folder |

A body is a folder inside it that you can read and edit. [Files of a body](../modules/cyberagent.md#a-body-is-a-folder) lists what is in one.

## Other ways in

<details>
<summary><b>As an agent plugin, with no install step</b></summary>

The folder `CyberAgent/` is also an agent plugin: one MCP server, two skill files, nothing to `pip install`. It needs `python3` (3.9 or newer) on the `PATH`.

```bash
claude plugin marketplace add /path/to/CyberStudio && claude plugin install cyberstudio@cyberstudio   # Claude Code
codex plugin marketplace add /path/to/CyberStudio && codex plugin add cyberstudio@cyberstudio         # Codex
gemini extensions link /path/to/CyberStudio/CyberAgent                                                # Gemini CLI
```

</details>

<details>
<summary><b>From the installer archive, with no network</b></summary>

`python3 packaging/build.py` writes four files into `CyberAgent/dist/`: the wheel, its source distribution, a `.mcpb` bundle for the Claude desktop app, and an installer archive. Unzip the archive and run `sh install.sh`, or double-click `Install CyberStudio.command` on a Mac. The program goes to `~/.cyberstudio/venv` and the command to `~/.local/bin/cyberstudio`. `sh install.sh --uninstall` removes both and keeps your bodies.

</details>

## What was checked

- The install was checked in a fresh virtual environment on one machine with macOS, not on a clean machine.
- Windows and Linux were not tested.

Next: [Quick start](quickstart.md).
