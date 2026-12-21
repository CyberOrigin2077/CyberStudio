"""任务协议的版本与成功率口径。任务本身（判据、参考、判定器）由内容登记。

- 阈值随 TaskSpec 版本保存；正式评测（Audit）只接受已冻结（frozen）的协议版本；
- 成功率 = 通过数 ÷ 有效执行数；掉落/超差/越界/超时计失败；基础设施故障单列、不进分母；无有效样本显示“未评测”。
"""
from __future__ import annotations

import numpy as np

from .ids import digest, utcnow
from .schemas import TaskSpec


def task_digest(spec: dict) -> str:
    keep = {k: v for k, v in spec.items() if k not in ("status", "frozen_at", "frozen_by", "_digest")}
    return digest(keep)


def freeze(store, task_id: str, by: str) -> dict:
    """冻结最新草案版本：内容与摘要不变，状态改为 frozen；此后修改阈值必须新开版本（propose_version）。"""
    cur = store.task(task_id)
    if cur is None:
        raise KeyError(task_id)
    if cur["status"] == "frozen":
        return cur
    spec = {k: v for k, v in cur.items() if k != "_digest"}
    spec.update(status="frozen", frozen_at=utcnow(), frozen_by=by)
    store.put_task(spec, task_digest(spec))
    return store.task(task_id)


def propose_version(store, task_id: str, changes: dict, by: str) -> dict:
    """在最新版本基础上开新草案版本（例如调整阈值）；旧版本及其评测结果保持不变、分组展示。"""
    cur = store.task(task_id)
    if cur is None:
        raise KeyError(task_id)
    allowed = {"thresholds", "scoring_window_s", "eval_seeds", "episodes_per_seed", "pass_rule", "init_conditions",
               "splits", "duration_s", "runnable", "blocked_by", "robot"}
    bad = set(changes) - allowed
    if bad:
        raise ValueError(f"不可修改的字段 {sorted(bad)}")
    spec = {k: v for k, v in cur.items() if k != "_digest"} | changes
    spec.update(version=cur["version"] + 1, status="draft", frozen_at="", frozen_by="")
    TaskSpec.model_validate(spec)
    w = spec.get("scoring_window_s") or []
    if w and spec.get("duration_s") and not (0 <= w[0] < w[1] <= float(spec["duration_s"]) + 1e-9):
        raise ValueError(f"计分窗 {w} 必须落在 [0, duration_s={spec['duration_s']}] 内")
    store.put_task(spec, task_digest(spec))
    return store.task(task_id)


def aggregate(episodes: list[dict]) -> dict:
    valid = [e for e in episodes if e["result"] != "infra_failure"]
    n_s = sum(1 for e in valid if e["result"] == "success")
    out = {"n_valid": len(valid), "n_success": n_s,
           "n_infra_failures": len(episodes) - len(valid),
           "success_rate": (n_s / len(valid)) if valid else None}
    keys = set().union(*[e["metrics"].keys() for e in valid]) if valid else set()
    for k in sorted(keys):
        vals = [e["metrics"][k] for e in valid if e["metrics"].get(k) is not None]
        out[f"mean_{k}"] = float(np.mean(vals)) if vals else None
    return out
