"""Use the same CLI for a source checkout and the installed distribution."""

import subprocess
import sys
from pathlib import Path


def main(argv=None):
    # The wheel installs the same top-level module used in CyberAgent/tools.
    tools = Path(__file__).resolve().parents[1] / "tools"
    local = (tools / "oneshot_retarget" / "__main__.py").is_file()
    if local:
        sys.path.insert(0, str(tools))
    try:
        from oneshot_retarget.__main__ import main as retarget
    finally:
        if local:
            sys.path.pop(0)

    try:
        return retarget(argv)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
