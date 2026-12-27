"""Shared input root and per-run source fingerprints."""

import hashlib
import os
from pathlib import Path

# The CLI sets this before importing any numerical stage, including in workers.
INPUTS = Path(os.environ.get("ONESHOT_INPUTS", "inputs")).resolve()
PACKAGE = Path(__file__).resolve().parent


def checked(name, root=INPUTS):
    """Only accept existing, non-symlink paths within a supplied input tree."""
    if Path(name).is_absolute():
        raise ValueError(f"Expected a relative input path, got {name!s}")
    path = root / name
    if not path.is_relative_to(root) or ".." in path.parts or path.resolve() != path:
        raise ValueError(f"Invalid input path {name!s}")
    if not path.exists():
        raise FileNotFoundError(f"Missing input {path}")
    return path


def module_hashes():
    """Include lazy imports and every stage, regardless of process start method."""
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(PACKAGE.glob("*.py"))
    }
