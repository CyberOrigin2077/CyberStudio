#!/usr/bin/env python3
"""Build what people install, into dist/:

  cyberstudio-<version>-py3-none-any.whl   the Python package (pip, pipx, uv tool)
  cyberstudio-<version>.tar.gz             its source distribution
  cyberstudio-<version>.mcpb               a Claude Desktop bundle: double-click it in Claude to install
  cyberstudio-<version>-installer.zip      install.sh, the wheel, the bundle and a short guide, for a machine with
                                           nothing but Python 3.9+

    python3 packaging/build.py             # from CyberAgent/

The wheel is built with `uv build`, or with `python -m build` when uv is not there. The other two are plain zip
files written here, so nothing else is needed. `npx @anthropic-ai/mcpb validate dist/mcpb/manifest.json` checks the
bundle's manifest against the published schema.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Dict, List

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from cyberstudio import __version__   # noqa: E402
from cyberstudio.mcp_server import TOOLS_SCHEMA   # noqa: E402

DESCRIPTION = ("Give Claude a body: two Virtual CyberDex hands (23-DoF each), a skill hub, a practice loop, "
               "certificates anyone can re-run and a stage-level arena. Runs in simulation, on the way to a real robot.")
LONG_DESCRIPTION = (
    "CyberStudio lets an AI assistant direct two Virtual CyberDex hands through a 12-stage task, practice it, read "
    "where the chain breaks and hand back a report.\n\n"
    "**It runs in simulation today, on the way to a real robot.** Practice runs on a parametric practice model with no "
    "physics, so its success rates are evidence level `surrogate`. The 3D page shows a keyframe motion preview. "
    "A real-robot test package is a local file; exporting one sends nothing anywhere.\n\n"
    "The bundle is the Python package and nothing else. It needs Python 3.9 or newer on the machine, has no "
    "third-party dependencies and keeps its bodies in `~/.cyberstudio`."
)
# The zip entries carry this date, so the same sources give the same bytes.
EPOCH = (2026, 1, 1, 0, 0, 0)


def mcpb_manifest() -> Dict[str, object]:
    """manifest.json of the Claude Desktop bundle (MCPB manifest spec 0.3)."""
    return {
        "manifest_version": "0.3",
        "name": "cyberstudio",
        "display_name": "CyberStudio",
        "version": __version__,
        "description": DESCRIPTION,
        "long_description": LONG_DESCRIPTION,
        "author": {"name": "CyberOrigin"},
        "icon": "icon.png",
        "server": {
            "type": "python",
            "entry_point": "server/run.py",
            "mcp_config": {
                "command": "python3",
                "args": ["${__dirname}/server/run.py", "mcp"],
                # Keeps the bodies in ~/.cyberstudio: the app replaces the bundle's own folder on every update.
                "env": {"CYBERSTUDIO_PLUGIN": "1"},
                "platform_overrides": {"win32": {"command": "python"}},
            },
        },
        "tools": [{"name": t["name"], "description": t["description"].split(". ")[0].rstrip(".") + "."} for t in TOOLS_SCHEMA],
        "keywords": ["robotics", "dexterous-manipulation", "simulation", "cyberdex"],
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"python": ">=3.9"}},
    }


def _zip(target: Path, files: Dict[str, Path], executable: List[str] = ()) -> None:
    """Write `files` (name in the archive -> file on disk) in name order with fixed dates and Unix modes."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name in executable else 0o644) << 16
            z.writestr(info, files[name].read_bytes())


def build_wheel(dist: Path) -> Path:
    for old in list(dist.glob("cyberstudio-*.whl")) + list(dist.glob("cyberstudio-*.tar.gz")):
        old.unlink()
    if shutil.which("uv"):
        cmd = ["uv", "build", "--out-dir", str(dist)]
    else:
        cmd = [sys.executable, "-m", "build", "--outdir", str(dist)]
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if run.returncode != 0:
        raise SystemExit(f"{' '.join(cmd)} failed:\n{run.stdout}{run.stderr}\nInstall uv, or `pip install build`, and run this again.")
    wheel = dist / f"cyberstudio-{__version__}-py3-none-any.whl"
    if not wheel.is_file():
        raise SystemExit(f"The build did not write {wheel}.")
    return wheel


def build_mcpb(dist: Path, wheel: Path) -> Path:
    """The bundle carries exactly the package files the wheel carries, a launcher, the manifest and an icon."""
    stage = dist / "mcpb"
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "server").mkdir(parents=True)
    with zipfile.ZipFile(wheel) as z:
        z.extractall(stage / "server", [n for n in z.namelist() if n.startswith("cyberstudio/")])
    shutil.copy2(ROOT / "run.py", stage / "server" / "run.py")
    shutil.copy2(HERE / "icon.png", stage / "icon.png")
    (stage / "manifest.json").write_text(json.dumps(mcpb_manifest(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    target = dist / f"cyberstudio-{__version__}.mcpb"
    _zip(target, {p.relative_to(stage).as_posix(): p for p in stage.rglob("*") if p.is_file()})
    return target


def build_installer(dist: Path, wheel: Path, mcpb: Path) -> Path:
    folder = f"cyberstudio-{__version__}"
    files = {
        f"{folder}/install.sh": HERE / "install.sh",
        f"{folder}/Install CyberStudio.command": HERE / "Install CyberStudio.command",
        f"{folder}/README.md": HERE / "INSTALL.md",
        f"{folder}/{wheel.name}": wheel,
        f"{folder}/{mcpb.name}": mcpb,
    }
    target = dist / f"cyberstudio-{__version__}-installer.zip"
    _zip(target, files, executable=[f"{folder}/install.sh", f"{folder}/Install CyberStudio.command"])
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the wheel, the Claude Desktop bundle and the installer archive.")
    parser.add_argument("--dist", default=str(ROOT / "dist"), help="Where to write them. Default: dist/ next to pyproject.toml")
    args = parser.parse_args()
    dist = Path(args.dist).resolve()
    dist.mkdir(parents=True, exist_ok=True)
    wheel = build_wheel(dist)
    mcpb = build_mcpb(dist, wheel)
    installer = build_installer(dist, wheel, mcpb)
    made = [wheel, dist / f"cyberstudio-{__version__}.tar.gz", mcpb, installer]
    sums = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in made if p.is_file()]
    (dist / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    for p in made:
        if p.is_file():
            print(f"{p.stat().st_size / 1e6:6.1f} MB  {p}")
    print(f"           {dist / 'SHA256SUMS'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
