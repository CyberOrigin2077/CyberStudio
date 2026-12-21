"""随平台发行的内容：自带的示例与研究栈，例如单指系统辨识。核心不认识它们，它们自己来登记。

一份内容是本发行包里的一个 Python 包，在元数据的入口组 cyberstudio.bundled 里指向一个函数：

    [project.entry-points."cyberstudio.bundled"]
    singlefinger = "singlefinger.content:register"

    def register(c):                  # c 就是这个模块
        c.template(…)                 孪生模板（physics.TwinTemplate）
        c.builtin(…)                  内置实现（ops/manifest.py 的 builtin 造的）
        c.on_init(f)                  cyber init 时执行 f(store, by=…, seed=…) → {"tasks_added": […], "targets_added": […]}
        c.panel(通道名=…, …)           面板要认的名字，见 server.py
        c.sdk(名字=对象, …)            sdk 里多出来的名字

它所在的模块还可以有 COMMANDS，挂成命令行的子命令：{名字: (一句说明, 加参数 f(解析器), 执行 f(参数, ctx))}，ctx 和提供方的一样。
列子命令（cyber --help）只导入这个模块、不登记，所以重的依赖放到 register 里面再导入。

和内容提供方（providers.py）的分别：提供方用到才导入，它的算法在自己的进程里跑；这里的内容带着内置实现，
在平台的进程里跑，所以命令行、后台 worker、MCP 服务与面板一启动就要加载（ops/__init__.py 的末尾）。
只认本发行包的。一份加载不了，不影响核心与别的内容：原因记下来，cyber doctor 会说。
"""
from __future__ import annotations

import importlib
import sys
from importlib import metadata

from . import providers

GROUP = "cyberstudio.bundled"

PACKAGES = {"cyberstudio"}                  # 平台自己的包：核心，加上各份内容
LOADED: list[str] = []
ERRORS: dict[str, str] = {}                 # 加载不了的 → 原因
INIT: list = []
PANEL: dict = {}
SDK: dict = {}
_started = False


def _points() -> list:
    eps = metadata.entry_points(group=GROUP)
    return sorted((ep for ep in eps if providers.first_party(ep)), key=lambda ep: ep.name)


def ensure_loaded() -> None:
    """登记全部内容。可以重复调用，只做一次。"""
    global _started
    if _started:
        return
    _started = True               # 先记下：内容登记时要导入核心，会再走到这里
    for ep in _points():
        PACKAGES.add(ep.module.partition(".")[0])
        try:
            ep.load()(sys.modules[__name__])
            LOADED.append(ep.name)
        except Exception as e:  # noqa: BLE001 —— 导入时什么都可能抛
            ERRORS[ep.name] = f"{type(e).__name__}: {e}"


def problems() -> list[str]:
    """自带的内容没有加载好的地方，给 cyber doctor 显示。"""
    ensure_loaded()
    if not LOADED and not ERRORS:
        return ["没有找到自带的内容，内置实现是空的。更新过源码的话要重装一次：pip install -e ."]
    return [f"自带的内容 {name} 加载失败：{why}" for name, why in ERRORS.items()]


def commands() -> dict:
    """各份内容带的子命令。"""
    out = {}
    for ep in _points():
        try:
            out |= getattr(importlib.import_module(ep.module), "COMMANDS", {})
        except Exception:  # noqa: BLE001 —— 少它的子命令，别的照常；原因登记时会记下
            continue
    return out


# ------------------------------------------------------------------ 内容登记时调用
def template(t) -> None:
    from .physics import TEMPLATES
    TEMPLATES[t.template_id] = t


def builtin(entry: dict) -> None:
    from . import ops
    ops.add(entry)


def on_init(step) -> None:
    INIT.append(step)


def panel(**names) -> None:
    """几份内容都给的：表合在一起，单个的值以先登记的为准。"""
    for k, v in names.items():
        if isinstance(v, dict):
            PANEL.setdefault(k, {}).update(v)
        else:
            PANEL.setdefault(k, v)


def sdk(**names) -> None:
    SDK.update(names)
