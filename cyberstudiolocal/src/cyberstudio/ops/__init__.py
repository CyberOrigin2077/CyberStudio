"""内置实现的登记表，与它们的代码摘要。实现由内容登记进来（content.py），核心不认识任何一个。
builtin.* 为受保护的正式算法；fixture.* / mock.* 为占位实现，等待真实团队版本替换。

内置实现的代码分两部分记：
  实现自己的内容（impl_digest）  算法的逻辑：内容包里的模块，加上核心里给算法用的库（LIBRARY）。同一个版本号不对应两份：
                                 变了就要升版本号，平台身份也不例外
  核心构建（core_build）         核心其余的部分（运行器、存储、登记、结构定义……）。变了不用升实现的版本，由平台登记新的一份
两个摘要都进运行锁、缓存键与来源记录（registry.load）。
"""
from __future__ import annotations

import sys
from pathlib import Path

from ..ids import digest, sha256_bytes

_CORE = Path(__file__).resolve().parents[1]
# 核心里执行路径上的全部模块（仅排除纯展示/入口层）：每一个都算进实现自己的内容或核心构建，改了都会使缓存失效并触发完整性检查
_PRESENTATION = {"cli.py", "server.py", "sdk.py", "modules.py", "__main__.py",
                 "providers.py", "onboard.py"}          # 提供方发现与安装引导：只做发现、转发和显示
# agent/（代理运行时）、catalog/（能力目录）与 org/（组织观测）不在正式算法的执行路径上：改它们不应让实验结果的代码版本变化
_NOT_ON_EXECUTION_PATH = {"agent", "catalog", "org"}
CORE_DEPS = sorted(str(p.relative_to(_CORE)) for p in _CORE.rglob("*.py")
                   if p.name not in _PRESENTATION and "__pycache__" not in p.parts
                   and not (_NOT_ON_EXECUTION_PATH & set(p.relative_to(_CORE).parts[:-1])))
# 给算法用的库（仿真回路、探测、控制器、辨识）：只有内置实现用，算进实现自己的内容
LIBRARY = (*(f"physics/{x}.py" for x in ("__init__", "controllers", "engine", "probes")),
           *(f"sysid/{x}.py" for x in ("__init__", "active", "compare", "fit")))
SHARED = ("bench.py", "targets.py")     # 成功率口径、隐藏目标与预算的规则：核心与实现两边都算
CORE_BUILD_FILES = [f for f in CORE_DEPS if f not in LIBRARY]
# 平台里负责起子进程、收结果的：子进程实现的结果也取决于它们
ADAPTER_FILES = ("ops/common.py", "ops/external.py", "ops/jobenv.py", "ops/jobs.py", "ops/mask.py")
# 导入时读一遍：之后磁盘上的文件就算换了，这个进程跑的还是现在这一份
_SHA = {f: sha256_bytes((_CORE / f).read_bytes()) for f in CORE_DEPS}

BUILTINS: dict[str, dict] = {}


def add(entry: dict) -> None:
    """登记一个内置实现（ops/manifest.py 的 builtin 造的）。它的 modules 里，核心的模块相对 src/cyberstudio 写，
    内容的带上包名，例如 physics/engine.py、singlefinger/bench.py。"""
    for f in entry["modules"]:
        if f not in _SHA:
            package, _, rest = f.partition("/")
            _SHA[f] = sha256_bytes((Path(sys.modules[package].__file__).parent / rest).read_bytes())
    BUILTINS[entry["manifest"]["algorithm_id"]] = entry


TRAIN_STAGES = {"train"}
EXECUTION_STAGES = {"execute", "evaluate", "report", "audit", "mock"}


def is_formal(algorithm_id: str) -> bool:
    """正式算法：进程内的内置算子，或由平台登记到 builtin.* 的子进程实现。

    后者的信任来源是登记权限（只有通过认证的平台身份能登记 builtin.*），所以评测等保留类型的产物也可以由
    运行在别的解释器环境里的实现产出，不必把它的依赖装进平台自己的环境。"""
    return algorithm_id in BUILTINS or algorithm_id.startswith("builtin.")


def impl_digest(algorithm_id: str) -> str:
    """内置实现自己的内容：执行哪个函数，以及它用到的模块。"""
    e = BUILTINS[algorithm_id]
    return digest({"function": e["fn"].__name__, "modules": {f: _SHA[f] for f in e["modules"]}})


def core_build() -> str:
    """这个进程的核心构建。"""
    return digest(core_files())


def adapter_build() -> str:
    """平台里负责起子进程、收结果的代码。"""
    return digest({f: _SHA[f] for f in ADAPTER_FILES})


def core_files() -> dict[str, str]:
    """核心构建的每个文件与它的摘要。"""
    return {f: _SHA[f] for f in CORE_BUILD_FILES}


# 放在最后：内容登记时要用上面的东西。谁导入这个包（命令行、后台 worker、MCP 服务、面板、SDK），谁就有全部内置实现
from ..content import ensure_loaded  # noqa: E402

ensure_loaded()
