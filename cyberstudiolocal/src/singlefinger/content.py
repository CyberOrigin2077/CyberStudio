"""单指系统辨识：告诉核心这份内容有什么（约定见 cyberstudio/content.py）。"""
from __future__ import annotations

from . import cli

COMMANDS = {"fixtures": ("写出标准运行规格到 fixtures/specs", cli.fixtures_arguments, cli.fixtures),
            "demo": ("mock | physics | e15 | all", cli.demo_arguments, cli.demo)}


def register(c) -> None:
    from . import panel, pipelines, seed
    from .ops.builtins import BUILTINS
    from .physics import TEMPLATES
    from .physics.probes import holdout_probe_set, standard_probe_library
    for t in TEMPLATES:
        c.template(t)
    for entry in BUILTINS:
        c.builtin(entry)
    c.on_init(seed.init)
    c.panel(**panel.NAMES)
    c.sdk(pipelines=pipelines, standard_probe_library=standard_probe_library, holdout_probe_set=holdout_probe_set)
