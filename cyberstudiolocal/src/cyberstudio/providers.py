"""内容提供方：把一组能力（算法清单、技能、执行环境、数据）带进平台的 Python 包。

平台核心不认识任何具体的提供方。提供方在自己包的元数据里声明一个入口点（组名 cyberstudio.providers，指向一个模块），
装上包之后 `cyber provider list` 就能看到它，`cyber provider setup <名字>` 把它的能力登记进实验库。

入口点指向的模块要给出三样：

    PROVIDER = {"title": "…", "summary": "一句话说明它带来什么", "capabilities": ["s2s/policy-evaluation", …],
                "try": "可选：一句可以直接说给代理听的话，面板的“开始”页给新用户看"}

    def status(svc) -> dict
        只读。返回 {"ready": bool, "checks": [{"name", "ok", "detail", "hint", "optional"}]}。
        ready 表示它的能力现在就能被调用；hint 是不满足时要执行的命令。

    def setup(svc, **options) -> dict
        登记清单、技能、执行环境等。重复执行必须是安全的。options 来自命令行的 --opt 键=值。
        要下载东西、要占用另一台主机的步骤必须由选项显式打开，不能默认执行。

可选，用户能自己登记哪几类资产（例如换一只机器人手、换一段录像，见 Cyber.register_asset）：

    ASSETS = {"<产物类型>": {"title": "叫什么", "prefix": "<引用名的前缀>", "what": "一句话：要准备什么", "read": f}}
        f(path, name) → {"payload": bytes, "media_type", "evidence_kind", "summary", "provenance",
                         "notes": [要提醒的事], "picture": PNG 或 None}；用不了就抛 ValueError，说清楚缺什么、该怎么改。

随平台一起发行的提供方（发行包就是 cyberstudio）还可以带命令行与面板。两样都可选，用到时才导入，写法见 docs/CONTRACTS.md 第 6 节：

    def cli(argv, ctx)
        `cyber <名字> …`：名字后面的参数原样交过来，自己解析。

    panel = {…}
        面板里的页面、静态文件、只读接口与文档。

第三方的提供方（发行包不是 cyberstudio）不自动导入，列出来的只有包的元数据；平台身份执行 `cyber provider setup <名字>` 才导入它的代码。

这个模块不在正式算法的执行路径上：它只做发现和转发，登记本身仍然走登记表与权限检查。
"""
from __future__ import annotations

import re
from importlib import metadata

from .security import check

GROUP = "cyberstudio.providers"
DIST = "cyberstudio"          # 本发行包的名字：别的包带来的提供方都算第三方


class NotFound(Exception):
    """扩展的只读接口里没有这样东西：面板回 404。"""


def _dist(ep) -> tuple[str, str]:
    """入口点所属发行包的名字与版本；看不出来就是两个空串。"""
    try:
        return str(ep.dist.name), str(ep.dist.version)
    except Exception:  # noqa: BLE001 —— 没有 dist，或者元数据不完整
        return "", ""


def first_party(ep) -> bool:
    """随平台一起发行的提供方：按发行包的名字认；看不出是哪个包的，一律当第三方。"""
    return re.sub(r"[-_.]+", "-", _dist(ep)[0]).lower() == DIST


def discover() -> dict[str, metadata.EntryPoint]:
    """已安装的提供方：名字 → 入口点。只读包的元数据，不导入提供方的代码。重名时随平台发行的优先，第三方的顶不掉它。"""
    eps = sorted(metadata.entry_points(group=GROUP), key=lambda e: (e.name, first_party(e)))
    return {ep.name: ep for ep in eps}


def load(name: str, *, third_party: bool = False):
    """导入一个提供方的模块。第三方的默认拒绝，只有 setup() 在核对过身份之后放行。"""
    eps = discover()
    if name not in eps:
        known = "、".join(eps) or "（一个也没有）"
        raise KeyError(f"没有装这个内容提供方：{name}。已安装的：{known}")
    if not (third_party or first_party(eps[name])):
        raise PermissionError(f"{name} 是第三方的内容提供方，不自动导入")
    mod = eps[name].load()
    for attr in ("PROVIDER", "status", "setup"):
        if not hasattr(mod, attr):
            raise ValueError(f"提供方 {name}（{eps[name].value}）缺少 {attr}，不符合约定")
    return mod


# ------------------------------------------------------------------ 命令行与面板的扩展（M1 只认随平台发行的）
def cli_extensions() -> list[str]:
    """挂成 `cyber <名字>` 子命令的提供方。只读元数据；它带没带命令行，执行到才知道。"""
    return [name for name, ep in discover().items() if first_party(ep)]


def panel_extensions() -> list[str]:
    """可能带面板的提供方。只读元数据；带没带、是什么，用到时由 extension() 取。"""
    return [name for name, ep in discover().items() if first_party(ep)]


def extension(name: str, what: str):
    """取一个提供方的 cli 或 panel，这时才导入它的代码；没有带就是 None。"""
    try:
        return getattr(load(name), what, None)
    except Exception as e:  # noqa: BLE001 —— 导入时什么都可能抛：说清楚是哪一份内容
        raise RuntimeError(f"内容提供方 {name} 加载失败：{type(e).__name__}: {e}") from e


def importers() -> dict[str, dict]:
    """用户能自己登记的资产：产物类型 → 怎么登记（上面的 ASSETS）。一份内容加载不了，不影响别的。"""
    out: dict[str, dict] = {}
    for name, ep in discover().items():
        try:
            found = extension(name, "ASSETS") if first_party(ep) else None
        except RuntimeError:
            continue
        for kind, how in (found or {}).items():
            out.setdefault(kind, how)
    return out


# ------------------------------------------------------------------ 列表与登记
def _meta(name: str, ep) -> dict:
    """只看元数据就知道的：名字、模块、包与版本、是不是第三方。"""
    return {"name": name, "module": ep.value if ep else "", "package": " ".join(_dist(ep)).strip(),
            "third_party": ep is not None and not first_party(ep), "imported": False}


def _inspect(svc, name: str, ep, *, third_party: bool = False) -> dict:
    """导入它，带回说明与现状。提供方自己出错（导入失败、自检抛异常）不影响别的提供方，错误如实带回。"""
    out = _meta(name, ep)
    try:
        mod = load(name, third_party=third_party)
        info = dict(mod.PROVIDER)
        out |= {"imported": True, "title": info.get("title", name), "summary": info.get("summary", ""),
                "capabilities": list(info.get("capabilities") or []), "options": dict(info.get("options") or {}),
                "try": info.get("try", "")}
        st = mod.status(svc)
        out |= {"ready": bool(st.get("ready")), "checks": list(st.get("checks") or [])}
    except Exception as e:  # noqa: BLE001 —— 第三方代码，什么都可能抛
        out |= {"ready": False, "error": f"{type(e).__name__}: {e}"}
    return out


def describe(svc, name: str) -> dict:
    """一个提供方的说明与现状。第三方的只列元数据，不导入它的代码。"""
    ep = discover().get(name)
    if ep is not None and not first_party(ep):
        out = _meta(name, ep)
        return out | {"title": name, "ready": False,
                      "hint": f"第三方的内容提供方（{out['package'] or '看不出是哪个包'}，模块 {ep.value}），没有导入它的代码。"
                              f"信得过再登记：cyber --as platform provider setup {name}"}
    return _inspect(svc, name, ep)


def listing(svc) -> list[dict]:
    return [describe(svc, name) for name in discover()]


def setup(svc, name: str, **options) -> dict:
    """执行提供方的登记步骤，然后带回它的现状。先核对身份（要平台身份），再导入它的代码；
    登记本身的权限仍由登记表与服务层检查。"""
    check(svc.store, svc.principal, "provider.setup", name)
    mod = load(name, third_party=True)
    result = mod.setup(svc, **options)
    return {"name": name, "result": result, "status": _inspect(svc, name, discover().get(name), third_party=True)}
