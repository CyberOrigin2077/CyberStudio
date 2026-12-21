"""把F501 物理与参考算法登记到实验库。复用 physdiag 已有的两种资产登记方式。"""
from __future__ import annotations

import json
from functools import partial
from pathlib import Path

from cyberstudio import registry
from .motion_adapter import read_snapshot as read_motion

CAPABILITIES = Path(__file__).resolve().parent / "capabilities"
PROVIDER = {
    "title": "F501 · Apollo 接触控制与参考准备",
    "summary": "MuJoCo 局部反馈策略训练、受力检查、配对复验。另提供运动学参考准备。",
    "capabilities": ["s2s/reference-repair", "s2s/kinematic-imitation", "s2s/kinematic-inspection",
                     "s2s/feedback-baseline", "s2s/feedback-train", "s2s/feedback-evaluate"],
    "try": "动力学使用 F501Dynamics 快照。参考准备使用 ScenePackage 和 TaskDefinition。先检查参考，决定是否修正局部动作，再训练并回读检查预测。"
           "连续示范把点火任务放在 task，拉椅任务放在 next_task。",
    "options": {},
}


def manifests() -> list[dict]:
    return [json.loads((CAPABILITIES / f"{op}.json").read_text(encoding="utf8"))
            for op in ("repair", "train", "inspect",
                       *(f"{task}-{step}" for task in ("dynamic","release","chair")
                         for step in ("baseline","train","evaluate")))]


def status(svc) -> dict:
    checks = []
    for manifest in manifests():
        ref = f"{manifest['algorithm_id']}@{manifest['version']}"
        row = svc.store.algorithm(ref)
        ok = row is not None and registry.code_now(svc.store, row) == row["code_digest"]
        checks.append({
            "name": ref, "ok": ok, "optional": False,
            "detail": "代码与登记一致" if ok else ("未登记" if not row else "代码与登记不一致"),
            "hint": "" if ok else ("cyber --as platform provider setup f501_lab" if not row else
                                     "检查代码文件、事件规格与版本。实现改变后升版本再登记。"),
        })
    return {"ready": all(c["ok"] for c in checks), "checks": checks}


def setup(svc, **options) -> dict:
    if options:
        raise ValueError(f"F501 不接受安装选项 {sorted(options)}")
    rows = []
    for manifest in manifests():
        result = svc.register(manifest, base_dir=CAPABILITIES)
        rows.append({"algorithm_id": manifest["algorithm_id"], "version": manifest["version"],
                     "ok": result["ok"], "errors": result.get("errors", [])})
    return {"capabilities": rows}


def read_snapshot(path, name):
    from .dynamic_adapter import read_snapshot as prepare
    return prepare(path, name)


ASSETS = {"F501Dynamics": {
    "title": "F501 · 在手局部仿真快照", "prefix": "s2s/f501-dynamics/", "read": read_snapshot,
    "what": "CyberStudio_F501_Training 原包目录，仅登记固定的场景、控制和短窗初态。"}}


for key,label in [('release','放回与撤手'),('chair','双手拉椅')]:
    ASSETS['F501'+key.title()] = dict(title='Apollo · '+label, prefix='s2s/f501-'+key+'/',
        read=partial(read_motion,code=key),what='第二位同事交付的 F501 Training 素材目录。')
