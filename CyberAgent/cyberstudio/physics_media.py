"""Optional local copies of the public Objects replay downloads.

Serve only the filenames declared in the shipped index or film release.
The website still uses the pinned remote files on an unprepared installation.
"""
import json
from functools import lru_cache

from .paths import HOME, WEB_ROOT

PREFIX = "/assets/physics/live/"
POUR = ("views.mp4", "poster.jpg", "evidence.json", "The-Pour.mp4", "The-Pour-Blender.zip")


@lru_cache(maxsize=1)
def _files():
    catalog = json.loads((WEB_ROOT / PREFIX.strip("/") / "replay-v2.json").read_text(encoding="utf8"))
    files = {asset["file"]: asset["bytes"] for take in catalog["takes"].values()
             for asset in take.values() if isinstance(asset, dict) and "file" in asset}
    return catalog, files


def serve_cached(handler, path):
    """Return True if this request was handled by the optional media cache."""
    root = HOME / "physics-media"
    rel = path[len(PREFIX):]
    if not root.is_dir() or not (rel == "replay-v2.json" or rel.startswith(("replay-v2/", "pour-study/"))):
        return False
    catalog, files = _files()
    if rel == "replay-v2.json":
        ready = all((root / "replay-v2" / name).is_file() and (root / "replay-v2" / name).stat().st_size == size
                    for name, size in files.items())
        pour = all((root / "pour-study" / name).is_file() for name in POUR)
        handler._send_json({**catalog, "local": ready, "pourLocal": pour})
        return True
    folder, _, name = rel.partition("/")
    if name not in (files if folder == "replay-v2" else POUR):
        return False
    target = root / folder / name
    if target.is_file() and target.resolve().parent == (root / folder).resolve():
        handler._serve_file(target, download=name.endswith(".zip"))
        return True
    return False
