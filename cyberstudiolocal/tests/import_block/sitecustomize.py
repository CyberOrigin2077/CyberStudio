"""挡住几个包，和没有装它们一样：import 抛 ModuleNotFoundError，入口点里也看不到。挡哪些由 CYBER_TEST_BLOCK 指定（逗号分隔）。

解释器启动时会自动执行 sitecustomize，所以把这个目录放进 PYTHONPATH，子进程也都挡得住。
用的地方：tests/conftest.py（整套测试挡住一份内容）、tests/unit/test_decoupling.py。
"""
import os
import sys


def _install(names):
    from importlib import metadata
    entry_points = metadata.entry_points

    class Blocked:
        @staticmethod
        def find_spec(name, path=None, target=None):
            if name.partition(".")[0] in names:
                raise ModuleNotFoundError(f"No module named {name!r}", name=name)

    sys.meta_path.insert(0, Blocked)
    metadata.entry_points = lambda **kw: metadata.EntryPoints(
        ep for ep in entry_points(**kw) if ep.value.partition(":")[0].partition(".")[0] not in names)


_names = {x for x in os.environ.get("CYBER_TEST_BLOCK", "").split(",") if x}
if _names:
    _install(_names)
