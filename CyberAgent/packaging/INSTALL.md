# CyberStudio: install on your own machine

CyberStudio gives an AI assistant two Virtual CyberDex hands to direct: a 3D workspace page, a command line and a
tool server that Claude and ChatGPT can call. It runs on your computer. Nothing is uploaded.

**It runs in simulation today, on the way to a real robot.** Practice numbers come from a practice model with no
physics (evidence level `surrogate`). Physics simulation and the real robot are the steps after it.

## What is in this folder

| File | What it is for |
|---|---|
| `install.sh` | Installs the program on macOS or Linux |
| `Install CyberStudio.command` | The same, by double-click on a Mac |
| `cyberstudio-…-py3-none-any.whl` | The program itself (a Python package with no dependencies) |
| `cyberstudio-….mcpb` | A bundle for the Claude desktop app: double-click it there to add CyberStudio without installing anything else |

You need **Python 3.9 or newer**. Nothing else is downloaded.

## Install

```bash
sh install.sh
```

On a Mac you can double-click `Install CyberStudio.command` instead. If macOS says the file is from an unidentified
developer, use the line above in Terminal: it does the same thing.

The program goes to `~/.cyberstudio/venv`, the command to `~/.local/bin/cyberstudio`, and your bodies to
`~/.cyberstudio/workspaces`. `sh install.sh --uninstall` removes the program and keeps your bodies.

On Windows there is no installer script. `pip install cyberstudio-…-py3-none-any.whl` installs the same package; that
route has not been tested.

## Use it

```bash
cyberstudio run --open     # CyberStudio in your browser, at http://127.0.0.1:8791; the 3D workspace is at /workspace
cyberstudio                # the same body in a terminal session
```

## Let Claude or ChatGPT call it

```bash
cyberstudio connect            # lists the AI apps on this machine and whether each is connected; writes nothing
cyberstudio connect claude     # the Claude desktop app
cyberstudio connect chatgpt    # the ChatGPT desktop app (Codex uses the same setting)
cyberstudio connect claude-code
cyberstudio connect all        # every app that was found
```

Each command says which file it changed and keeps a copy of the file as it was. Quit the app and open it again, then
ask in plain words, for example: *"Adopt a body called Eve, practice the Christmas assembly and tell me where it
breaks."* `--remove` takes the server out again.

**Claude desktop app, without the installer:** open Claude, then double-click the `.mcpb` file and confirm. That copy
needs `python3` on the machine and keeps its bodies in `~/.cyberstudio` too.

**ChatGPT in a browser** cannot start a program on your computer. `cyberstudio connect chatgpt-web` prints how to
give it an address instead. That route needs your own OpenAI account and has no password of its own, so read the
warning it prints.
