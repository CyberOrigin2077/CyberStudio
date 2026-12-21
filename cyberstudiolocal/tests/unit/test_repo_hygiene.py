"""不入库的东西（实验库、vault、虚拟环境、上游源码与权重）：不管是真目录还是符号链接，都要被忽略规则挡住。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOCAL_ONLY = ["var", "vault", ".venv", "third_party/demo/checkout", "third_party/demo/weights"]


def _git(args, cwd):
    """只看仓库自己的规则：不读用户与系统的 git 配置。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"HOME": str(cwd), "XDG_CONFIG_HOME": str(cwd / ".config"), "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


@pytest.mark.parametrize("kind", ["link", "directory"])
def test_local_only_paths_are_ignored(tmp_path, kind):
    repo, target = tmp_path / "repo", tmp_path / "elsewhere"
    repo.mkdir()
    target.mkdir()
    (target / "x").write_text("x")
    shutil.copy(ROOT / ".gitignore", repo / ".gitignore")
    _git(["init", "-q"], repo)
    for p in LOCAL_ONLY:
        d = repo / p
        d.parent.mkdir(parents=True, exist_ok=True)
        if kind == "link":
            d.symlink_to(target)
        else:
            d.mkdir()
            (d / "x").write_text("x")
    (repo / "third_party" / "demo" / "SOURCE.json").write_text("{}")
    lines = _git(["status", "--porcelain", "--ignored", "-uall"], repo).splitlines()
    ignored = {ln[3:].split("/x")[0].rstrip("/") for ln in lines if ln.startswith("!!")}
    untracked = {ln[3:] for ln in lines if ln.startswith("??")}
    assert set(LOCAL_ONLY) <= ignored, (set(LOCAL_ONLY) - ignored, lines)
    assert untracked == {".gitignore", "third_party/demo/SOURCE.json"}


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="不在 git 检出里")
def test_tracked_links_stay_inside_the_repo():
    """入库的符号链接都指向仓库里的文件：不把本机的绝对路径提交进去。"""
    out = subprocess.run(["git", "ls-files", "-s", "-z"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    links = [ln.split("\t", 1)[1] for ln in out.split("\0") if ln.startswith("120000 ")]
    for rel in links:
        target = os.readlink(ROOT / rel)
        assert not os.path.isabs(target), f"{rel} → {target}"
        assert (ROOT / rel).resolve().is_relative_to(ROOT), f"{rel} → {target}"
