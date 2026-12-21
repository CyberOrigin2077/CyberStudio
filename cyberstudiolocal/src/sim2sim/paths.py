"""sim2sim 的文件放在哪里。这个模块在两种解释器里都会被导入（平台自己的，和上游的锁定环境），所以只用标准库。

数据根目录（root）下面的布局与源码检出一致：

    third_party/dex_supermimic/checkout   上游源码与它的虚拟环境
    third_party/dex_supermimic/weights    公开权重
    var/sim2sim/runs                      产物包
    vault/sim2sim                         封存参数

root 的来源（先命中的生效）：环境变量 SIM2SIM_ROOT → CYBER_ROOT → 源码检出的仓库根目录 → ~/.cyberstudio，
也就是与 CyberStudio 的数据根目录相同。平台不会把 CYBER_ 开头的变量传给适配器，所以登记执行环境时会把
SIM2SIM_ROOT 写进它的环境变量。
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


def source_root() -> Path | None:
    """从源码检出运行时返回仓库根目录；装成包时返回 None。"""
    root = PACKAGE_DIR.parents[1]
    return root if PACKAGE_DIR.parent.name == "src" and (root / "pyproject.toml").is_file() else None


def root() -> Path:
    # 与 cyberstudio.config.data_root() 是同一条规则，这里不导入它：sim2sim 的执行路径不依赖平台的包（有测试核对两边一致）
    for var in ("SIM2SIM_ROOT", "CYBER_ROOT"):
        env = os.environ.get(var)
        if env:
            return Path(env).expanduser().resolve()
    return source_root() or Path.home() / ".cyberstudio"


def third_party() -> Path:
    return root() / "third_party" / "dex_supermimic"


def upstream() -> Path:
    """上游检出目录。SIM2SIM_UPSTREAM 可以指到别处已有的检出。"""
    env = os.environ.get("SIM2SIM_UPSTREAM")
    return Path(env).expanduser().resolve() if env else third_party() / "checkout"


def upstream_python() -> Path:
    env = os.environ.get("SIM2SIM_PYTHON")
    return Path(env).expanduser() if env else upstream() / ".venv" / "bin" / "python"


def source_json() -> Path:
    """上游来源记录（固定的 commit、权重摘要等）。源码检出里在 third_party/ 下，装成包时用随包的那一份。"""
    local = third_party() / "SOURCE.json"
    return local if local.exists() else PACKAGE_DIR / "upstream" / "SOURCE.json"


def runs() -> Path:
    env = os.environ.get("SIM2SIM_RUNS_DIR")
    return Path(env).expanduser() if env else root() / "var" / "sim2sim" / "runs"


def pythonpath() -> Path:
    """让上游解释器能导入 sim2sim 的搜索路径。

    源码检出里就是 <仓库>/src。装成包时不能把平台的 site-packages 整个交给上游解释器（两边的 numpy、mujoco 版本不同），
    所以用一个只含 sim2sim 的目录：<root>/runtime/sim2sim-pythonpath/sim2sim → 已安装的包目录（软链接）。"""
    src = source_root()
    return src / "src" if src else root() / "runtime" / "sim2sim-pythonpath"


def ensure_pythonpath() -> Path:
    """装成包时建好上面那个目录（重复执行是安全的；包升级后路径变了会重新指向）。源码检出里什么都不做。"""
    d = pythonpath()
    if source_root():
        return d
    d.mkdir(parents=True, exist_ok=True)
    link = d / "sim2sim"
    if link.is_symlink() and link.resolve() != PACKAGE_DIR:
        link.unlink()
    if not link.exists():
        link.symlink_to(PACKAGE_DIR, target_is_directory=True)
    return d
