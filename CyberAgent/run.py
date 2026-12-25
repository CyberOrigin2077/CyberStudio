#!/usr/bin/env python3
"""Run CyberStudio from a source checkout without installing it: `python3 run.py <command>`. See `cyberstudio --help`."""

import sys

from cyberstudio.cli import main

if __name__ == "__main__":
    sys.exit(main())
