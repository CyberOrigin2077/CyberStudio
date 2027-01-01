#!/usr/bin/env python3
"""Local CyberHand-Bench CLI. The server and CLI share a single evaluator bridge."""
import signal
import subprocess as sp
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyberstudio.hand_runner import main

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Paused. Resume from the local leaderboard.")
    except (ValueError, OSError, sp.SubprocessError) as e:
        sys.exit(str(e))
