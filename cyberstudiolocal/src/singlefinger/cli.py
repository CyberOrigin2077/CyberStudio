"""命令行：cyber fixtures 与 cyber demo。"""
from __future__ import annotations

from pathlib import Path


def fixtures_arguments(x) -> None:
    x.add_argument("--out", default="fixtures/specs")


def fixtures(a, ctx) -> None:
    from cyberstudio.ids import pretty_json

    from . import pipelines
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    files = {"pipeline_a_finger.json": pipelines.pipeline_a(),
             "pipeline_a_fixture.json": pipelines.pipeline_a(template="fixture-linear-v1", render=False),
             "pipeline_b_finger.json": pipelines.pipeline_b(),
             "pipeline_b_fixture.json": pipelines.pipeline_b(template="fixture-linear-v1", hidden="hidden/fixture-h1",
                                                             max_nfev=40, multistart=1, tune_nfev=10),
             "holdout_setup_finger.json": pipelines.holdout_setup()}
    for k, v in files.items():
        (out / k).write_text(pretty_json(v))
    print(f"已写出 {len(files)} 份运行规格 → {out}")


def demo_arguments(x) -> None:
    x.add_argument("which", choices=["mock", "physics", "e15", "all"])
    x.add_argument("--quick", action="store_true")


def demo(a, ctx) -> None:
    from .demo import run_demo
    run_demo(ctx.svc, a.which, quick=a.quick)
