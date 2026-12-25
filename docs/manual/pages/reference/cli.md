---
summary: Every cyberstudio command, its sub-commands and its options.
note: {commands} commands and their options · from `cli.py`
nav: Command line
kind: reference
source: CyberAgent/cyberstudio/cli.py
---
# Command line

After `pip install`, the command is `cyberstudio`. From a checkout, `python3 run.py <command>` in the `CyberAgent` folder runs the same commands without an install. `cyberstudio` with no command, on a terminal, opens the interactive session.

Written to a terminal, the commands print aligned tables with a little colour. Written to a pipe or a file they print plain text, and `--json` output never changes.

<!-- generate: cli -->

## Where the files go

Everything a command writes goes under the home folder of this copy: `~/.cyberstudio` by default, or the folder named by the environment variable `CYBERSTUDIO_HOME`. `cyberstudio doctor` prints it and changes nothing.
