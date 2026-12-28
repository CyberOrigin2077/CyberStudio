"""Keep the checkout and the installed one-shot CLI on the same interface."""

import os
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[1]


def help_for(folder, *args):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, "-B", *args, "--help"],
        cwd=folder,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    ).stdout


def test_checkout_entrypoints_match():
    direct = help_for(ROOT / "tools", "-m", "oneshot_retarget")
    assert help_for(ROOT, "run.py") == direct
    assert help_for(ROOT, "-m", "cyberstudio") == direct
    assert "{prepare,run,verify,review,serve}" in direct


def test_wheel_includes_viewer_and_only_the_current_solver():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    build = config["tool"]["setuptools"]
    assert config["project"]["scripts"]["oneshot-retarget"] == "cyberstudio.cli:main"
    assert set(build["packages"]) == {"cyberstudio", "oneshot_retarget"}
    assert build["package-dir"]["oneshot_retarget"] == "tools/oneshot_retarget"
    assert build["include-package-data"] is False
    for package, assets in build["package-data"].items():
        base = ROOT / build["package-dir"].get(package, package)
        for asset in assets:
            assert (base / asset).is_file()
            assert Path(asset).suffix in {
                ".js",
                ".css",
                ".html",
                ".md",
                ".txt",
                ".json",
            }
    assert "web/assets/three.bundle.js" in build["package-data"]["cyberstudio"]


@pytest.mark.parametrize("flag", ["--hand-model", "--robot"])
def test_no_hand_override_can_start_a_run(flag, tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "run.py",
            "run",
            "--inputs",
            str(tmp_path),
            "--output",
            str(tmp_path.parent / "output"),
            flag,
            "alternate",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "unrecognized arguments" in result.stderr and flag in result.stderr
    assert not (tmp_path.parent / "output").exists()
