---
summary: Every tool, command, address and function, written from the code each time the manual is built.
nav: Overview
kind: reference
---
# Reference

A reference page describes what is there and nothing else. Most of these pages are not written by hand: they are read from the code when the manual is built, so they list what the code lists.

<!-- generate: stats -->

| Page | What it lists | Where it comes from |
|---|---|---|
| [MCP tools](mcp.md) | Every tool an AI agent can call, its arguments, and whether it only reads | Generated from `TOOLS_SCHEMA` in `mcp_server.py` |
| [Command line](cli.md) | Every `cyberstudio` command, its sub-commands and options | Generated from the argument parser in `cli.py` |
| [HTTP addresses](http.md) | Every address the local app answers | Written by hand, and checked against `server.py` when the manual is built |
| [Python package](python.md) | Every module, public function and class, with its signature and what the source says about it | Generated from the source files |
| [Files and formats](formats.md) | The files CyberStudio reads and writes, and the schema of each | The data contracts of `docs/IN_DEPTH.md` and the architecture notes |
| [Events](events.md) | The events the first screen notes, and the fields each may carry | Generated from `events.py` |
| [Evidence levels](evidence.md) | The seven levels a number can carry, and what to say before quoting one | `docs/IN_DEPTH.md` |

## How to read a generated page

- A tool marked **reads only** changes nothing on disk. A tool marked **changes files or state** writes into the home folder of this copy. No tool deletes anything. Every tool acts in simulation or on files of this machine.
- A function marked *Not described in the source yet* has no description in the code. Its signature is listed as it is. The manual does not make one up.
- When the code changes, build the manual again and these pages follow. `python3 docs/manual/build.py --check` fails when a page names a tool, an address or a file that is no longer there.
