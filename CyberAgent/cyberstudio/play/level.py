"""
Physics levels: one recorded grasp each, set up so that anyone can run a policy of their own on it.

A level is a folder under `play/levels/` with three files:

  level.json       what the level is, how a policy is scored, and what the result is evidence of
  model.xml        the MuJoCo model: the CyberDex hand, the object and its supports (no external files)
  reference.json   the reference the hand follows: the person's grasp moved onto CyberDex, step by step

This module reads them with the standard library only. Running a level needs numpy and mujoco, which the rest of
the package does not; `physics_ready()` says whether they are there and what to install if not.
"""

import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..paths import PACKAGE_ROOT

LEVEL_SCHEMA = "cyberstudio.level/v1"
LEVELS_ROOT = PACKAGE_ROOT / "play" / "levels"
DEFAULT_LEVEL = "pinch"
WUJI_SHA = "ce3ffe3cd2f689596b396cd7efca5adde358cbe4ca22286f4d92921c47c99de9"
INSTALL_HINT = "pip install numpy mujoco"
# What a number from a level may be reported as. Kept next to the other evidence levels in skillpack.py.
EVIDENCE = "physics_rollout"
# The files that decide a score. A change to any of them changes the fingerprint on every certificate.
_CODE = ("level.py", "sim.py", "policy.py", "run.py")


class PlayError(ValueError):
    """A level, a policy or a certificate that cannot be used. The message says why."""


class PhysicsUnavailable(RuntimeError):
    """numpy or mujoco is missing. The message says what to install."""


def install_command() -> str:
    """The command that puts the two packages where this program looks for them. An installed copy runs in an
    environment of its own, where a bare `pip` would install them for another Python."""
    found = shutil.which("python3")
    if found:
        # The interpreter of a virtual environment is a link to the one it was made from, so there the folders are compared.
        here = os.path.dirname if sys.prefix != sys.base_prefix else (lambda path: path)
        if os.path.realpath(here(found)) == os.path.realpath(here(sys.executable)):
            return f"python3 -m {INSTALL_HINT}"
    return f"{shlex.quote(sys.executable)} -m {INSTALL_HINT}"


def physics_ready() -> Tuple[bool, str]:
    missing = [name for name in ("numpy", "mujoco") if importlib.util.find_spec(name) is None]
    if missing:
        return False, f"Physics levels need {' and '.join(missing)}, which {'is' if len(missing) == 1 else 'are'} not installed. Install with: {install_command()}"
    return True, ""


def require_physics() -> None:
    ok, reason = physics_ready()
    if not ok:
        raise PhysicsUnavailable(reason)


def _bytes(path: Path) -> bytes:
    # A checkout that rewrites line endings must not change a hash: a certificate is checked on another machine.
    return path.read_bytes().replace(b"\r\n", b"\n")


def _sha256(path: Path) -> str:
    return hashlib.sha256(_bytes(path)).hexdigest()


class Level:
    def __init__(self, level_id: str) -> None:
        # The name asked for can come from a request. It is only compared with the folders that are there, and
        # every path is built from the folder that matched, so no name can point outside the levels.
        known = next((name for name in list_levels() if name == level_id), None)
        if known is None:
            raise PlayError(f"Unknown level '{level_id}'. Available: {', '.join(list_levels()) or 'none'}.")
        self.dir = LEVELS_ROOT / known
        path = self.dir / "level.json"
        self.doc: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if self.doc.get("schema") != LEVEL_SCHEMA or self.doc.get("id") != known:
            raise PlayError(f"{path} is not a {LEVEL_SCHEMA} file for level '{known}'.")
        self.id = known
        self._reference: Optional[Dict[str, Any]] = None

    def model_xml(self) -> str:
        text = (self.dir / self.doc["model"]["file"]).read_text(encoding="utf-8")
        if self.id == "pinch":
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != WUJI_SHA:
                raise PlayError("The active model must be the approved Wuji Hand 2.2 left fixture. Refusing legacy geometry.")
        return text

    def reference(self) -> Dict[str, Any]:
        if self._reference is None:
            self._reference = json.loads((self.dir / self.doc["reference"]["file"]).read_text(encoding="utf-8"))
        return self._reference

    def problems(self) -> List[str]:
        """What is wrong with the files of the level, for `cyberstudio doctor` and the tests."""
        out = []
        for key in ("model", "reference"):
            path = self.dir / self.doc[key]["file"]
            if not path.is_file():
                out.append(f"{key} file {path.name} is missing")
            elif _sha256(path) != self.doc[key]["sha256"]:
                out.append(f"{key} file {path.name} does not match the hash in level.json")
        return out

    def fingerprint(self) -> str:
        """Hash of everything that decides a score: the three files of the level and the code that runs them."""
        h = hashlib.sha256()
        for path in [self.dir / "level.json", self.dir / self.doc["model"]["file"], self.dir / self.doc["reference"]["file"]]:
            h.update(_bytes(path))
        for name in _CODE:
            h.update(_bytes(Path(__file__).resolve().parent / name))
        return h.hexdigest()

    def summary(self) -> Dict[str, Any]:
        """What a person or an agent needs before writing a policy. No arrays."""
        d = self.doc
        ok, reason = physics_ready()
        return {
            "id": self.id, "title": d["title"], "task": d["task"], "evidence": d["evidence"], "evidence_meaning": d["evidence_meaning"],
            "recording": d["recording"], "hand": d["hand"], "object": d["object"], "model_pad_friction": d["model"]["pad_friction"],
            "steps": d["control"]["steps"], "settle_steps": d["control"]["settle_steps"], "step_s": d["control"]["step_s"],
            "observation": d["observation"], "action": d["action"], "policy_kinds": d["policy_kinds"],
            "timeline": d["timeline"], "score": d["score"], "baseline": d["baseline"], "starter": d.get("starter"), "open_question": d.get("open_question", ""), "limits": d["limits"],
            "physics_available": ok, "physics_missing": reason, "physics_install": install_command(), "level_sha256": self.fingerprint(),
        }


def list_levels() -> List[str]:
    return sorted(p.parent.name for p in LEVELS_ROOT.glob("*/level.json"))


def load_level(level_id: Optional[str] = None) -> Level:
    return Level(str(level_id or DEFAULT_LEVEL))
