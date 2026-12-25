---
summary: The four test suites, what each one checks, and how to run them.
note: The four test suites, and how to run them
nav: Tests
kind: project
source: docs/IN_DEPTH.md
---
# Tests

Four suites check the package: unit tests of the Python, browser checks of the local app, browser checks of the static copy, and checks of the built package.

<!-- include: docs/IN_DEPTH.md#tests noheading -->

## What the tests do not show

A test checks that the program does what it says. It does not check that the simulation is right. A passing suite is about the program, and the [evidence levels](../reference/evidence.md) of the numbers stay what they are.

## Checking the manual

```bash
python3 docs/manual/build.py --check
```

builds this manual and fails when a page names a tool, an address, a heading or a file that is not there.
