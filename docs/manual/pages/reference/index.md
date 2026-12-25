---
summary: Every tool, command, address and function, written from the code each time the manual is built.
note: Every tool, command, address and function, in one tree
nav: Overview
kind: reference
---
# Reference

A reference page describes what is there and nothing else. Most of these pages are not written by hand: they are read from the code when the manual is built, so they list what the code lists.

<!-- generate: map part=Reference -->

## How to read a generated page

- A tool marked **reads only** changes nothing on disk. A tool marked **changes state** writes into the home folder of this copy. No tool deletes anything. Every tool acts in simulation or on files of this machine.
- A function marked *Not described in the source yet* has no description in the code. Its signature is listed as it is. The manual does not make one up.
- When the code changes, build the manual again and these pages follow. `python3 docs/manual/build.py --check` fails when a page names a tool, an address or a file that is no longer there.
