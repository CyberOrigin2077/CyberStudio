"""
The simulator a result was made with.

A contact simulation is repeatable on one MuJoCo release. Another release can resolve a contact differently, and an
older one may not read the model of a level at all. The runs that ship with a level name the release that recorded
them, and a package names the release that made it. So when the release on this machine is another one, that is
said in words, with the command that installs the same one, and it is never passed over as a result.

Nothing here loads MuJoCo: the release is read from the list of installed packages.
"""

import json
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _installed
from typing import Any, Dict, Optional

from ..paths import WEB_ROOT
from .level import install_command, list_levels


def here() -> Optional[str]:
    """The MuJoCo release this Python has, or None without one."""
    try:
        return _installed("mujoco")
    except PackageNotFoundError:
        return None


def recorded_with(level_id: Optional[str] = None) -> Optional[str]:
    """The MuJoCo release that recorded the runs shipped with a level. Without a level, the first one that says."""
    for name in ([level_id] if level_id else list_levels()):
        try:
            doc = json.loads((WEB_ROOT / "assets" / "play" / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        release = (doc.get("made_with") or {}).get("mujoco")
        if release:
            return str(release)
    return None


def pin(release: str) -> str:
    """The command that installs one MuJoCo release for the Python that runs CyberStudio."""
    return install_command().replace("numpy mujoco", f"mujoco=={release}")


def other_release(level_id: Optional[str] = None) -> Optional[Dict[str, str]]:
    """What differs when this machine has another MuJoCo release than the shipped runs were recorded with:
    the two releases, the command that installs the recorded one, and one sentence. None when they are the same
    or when one of the two is not known."""
    mine, recorded = here(), recorded_with(level_id)
    if not mine or not recorded or mine == recorded:
        return None
    return {"here": mine, "recorded": recorded, "install": pin(recorded),
            "say": f"This machine has MuJoCo {mine}, and the runs that ship with the level were recorded with MuJoCo {recorded}. Another release can "
                   f"resolve a contact differently, and an older one may not read the model. `{pin(recorded)}` installs the same one."}


def not_played(exc: BaseException, made: Any) -> Dict[str, str]:
    """Why a package could not be played again here, and what to do. `made` is the release the package names."""
    mine = here()
    what = " ".join(str(exc).split())[:240].rstrip(". ")
    first = f"The simulator on this machine did not play the level ({what})."
    if made and mine and str(made) != mine:
        return {"reason": "software",
                "say": f"{first} This machine has MuJoCo {mine} and the package was made with MuJoCo {made}: another release may not read the model of the "
                       f"level. Install the release it was made with and check again: `{pin(str(made))}`. Nothing in the package was executed."}
    return {"reason": "not_played",
            "say": f"{first} The MuJoCo release is the one the package was made with, so this is about this machine and not about the release. "
                   "`cyberstudio doctor` says what it finds. Nothing in the package was executed."}
