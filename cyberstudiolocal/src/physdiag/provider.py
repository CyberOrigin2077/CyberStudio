"""平台一侧：把物理过程诊断的五项检查登记进实验库，并让用户能登记三类资产（策略回放、Studio 样例包、样例包里的任务）。

    cyber --as platform provider setup physdiag        # 只登记，不联网，不要额外的执行环境（用平台自己的解释器）
    cyber asset register ManipulationReplay <回放目录或导入说明.json> <名字>
    cyber asset register ScenePackage <样例包目录> <名字>
    cyber asset register TaskDefinition <样例包>/tasks/<任务>/task.json <名字>
"""
from __future__ import annotations

import json
from pathlib import Path

from cyberstudio import registry

from . import assets

PACKAGE = Path(__file__).resolve().parent
CAPABILITIES, SPECS = PACKAGE / "capabilities", PACKAGE / "specs"
SETUP = "cyber --as platform provider setup physdiag"

PROVIDER = {
    "title": "物理过程诊断",
    "summary": "从策略回放或运动学参考里复算接触、受力、事件顺序与误差，找最早的失败事件；比较两个版本；松手后放一会儿看稳不稳。"
               "人的纠正写成事件规格，带负例自检",
    "capabilities": ["s2s/physical-diagnosis"],
    "try": "用 CyberStudio。平台里登记了一条点火枪的策略回放：枪拿起来了，为什么点不着？先查平台里有没有相关的经验，"
           "再用物理过程诊断找出最早出错的那一步，告诉我证据和下一步该改哪里。",
    "options": {},
}


def manifests() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(CAPABILITIES.glob("*.json"))]


def status(svc) -> dict:
    checks = []
    known = {m["algorithm_id"]: svc.store.algorithm(f"{m['algorithm_id']}@{m['version']}") for m in manifests()}
    gone = [k for k, a in known.items() if a is None]
    stale = [k for k, a in known.items() if a and registry.code_now(svc.store, a) not in (None, a["code_digest"])]
    checks.append({"name": "能力清单", "ok": not gone and not stale, "optional": False,
                   "detail": "缺 " + "、".join(gone) if gone else f"{'、'.join(stale)} 的代码和登记的不一样，版本号却没变" if stale
                   else f"{len(known)} 项已登记", "hint": SETUP if gone else "改了代码或事件规格要升清单里的版本号，再登记一次"})
    specs = sorted(p.stem for p in SPECS.glob("*.json"))
    checks.append({"name": "事件规格", "ok": bool(specs), "optional": False, "detail": "、".join(specs), "hint": ""})
    return {"ready": all(c["ok"] for c in checks), "checks": checks}


ASSETS = {
    "ManipulationReplay": {"title": "策略回放", "prefix": "s2s/replay/", "read": assets.read_replay,
                           "what": "一个策略回放目录（states.npz、ref_*.npz、scene/、meta.json…）；场景引用了别处的网格时，登记一份导入说明 JSON："
                                   "{\"replay_dir\": …, \"mesh_dirs\": […]}"},
    "ScenePackage": {"title": "场景样例包", "prefix": "s2s/scene-package/", "read": assets.read_package,
                     "what": "一个 Studio 样例包目录（manifest.json、assets/scene.xml、reference/）；不带 3DGS 背景与预览视频"},
    "TaskDefinition": {"title": "样例包里的任务", "prefix": "s2s/task/", "read": assets.read_task,
                       "what": "样例包里的 tasks/<任务>/task.json；检查时要与同一个样例包一起用"},
}


def setup(svc, **unknown) -> dict:
    if unknown:
        raise ValueError(f"不认识的选项：{sorted(unknown)}（这份内容没有选项）")
    return {"capabilities": [{"algorithm_id": m["algorithm_id"], "version": m["version"],
                              **{k: v for k, v in svc.register(m, base_dir=CAPABILITIES).items() if k in ("ok", "errors")}}
                             for m in manifests()]}


def cli(argv: list[str], ctx) -> None:
    """cyber physdiag specs：列出平台带的事件规格。"""
    import argparse
    x = argparse.ArgumentParser(prog="cyber physdiag")
    sub = x.add_subparsers(dest="action", required=True)
    sub.add_parser("specs", help="列出平台带的事件规格")
    s = sub.add_parser("spec", help="看一份事件规格的全文")
    s.add_argument("name")
    a = x.parse_args(argv)
    if a.action == "specs":
        rows = [json.loads(p.read_text()) for p in sorted(SPECS.glob("*.json"))]
        ctx.out([{k: r.get(k) for k in ("id", "version", "title")} for r in rows],
                lambda rs: [print(f"{r['id']}  {r['version']}  {r['title']}") for r in rs])
    else:
        from .adapter import preset
        ctx.out(preset(a.name), lambda r: print(json.dumps(r, ensure_ascii=False, indent=1)))
