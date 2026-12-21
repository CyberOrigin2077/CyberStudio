"""`cyber init` 时登记的东西：任务协议，与隐藏、审计、Mock、真机目标。"""
from __future__ import annotations

from cyberstudio.bench import task_digest
from cyberstudio.targets import capabilities, create_hidden

from .bench import default_tasks

HIDDEN_SPECS = [
    # 编号, target_id, role, template, base, perturb。隐藏参数的种子是 init 的种子 × 100 + 编号：编号写死，不随列表的顺序变
    (0, "hidden/finger-h1", "hidden", "finger-v1", None, None),
    (1, "hidden/finger-h1-perturbed", "hidden", "finger-v1", "hidden/finger-h1",
     {"frictionloss": {"scale": 2.0}, "delay": {"add": 0.008}, "mass_scale": {"scale": 1.1}}),
    (2, "audit/finger-a1", "audit", "finger-v1", None, None),
    (3, "hidden/fixture-h1", "hidden", "fixture-linear-v1", None, None),
    (4, "audit/fixture-a1", "audit", "fixture-linear-v1", None, None),
]


def register_static(store) -> None:
    store.put_target("mock/cyberhand-protocol", "mock", "finger-v1", "available", "",
                     capabilities("mock/cyberhand-protocol", "mock", "finger-v1", "available",
                                  notes="硬件协议替身：能力发现、单位/频率校验、超时、中止、日志回收"),
                     "Mock 的成功计数只属于接口测试")
    store.put_target("real/cyberhand", "real", "finger-v1", "unavailable", "",
                     capabilities("real/cyberhand", "real", "finger-v1", "unavailable",
                                  notes="预计 2027-01 到机；需现场负责人完成标定与安全验收后接入"),
                     "当前无实机记录")


def init(store, *, by: str, seed: int | None) -> dict:
    """可以重复执行：已经登记的不动。"""
    tasks_added = []
    for t in default_tasks():
        if store.task(t.task_id) is None:
            d = t.model_dump(mode="json")
            store.put_task(d, task_digest(d))
            tasks_added.append(t.task_id)
    targets_added = []
    for i, tid, role, tpl, base, perturb in HIDDEN_SPECS:
        if store.target(tid) is None:
            s = None if seed is None else seed * 100 + i
            create_hidden(store, tid, tpl, role=role, seed=s, base_secret_of=base, perturb=perturb, by=by)
            targets_added.append(tid)
    register_static(store)
    return {"tasks_added": tasks_added, "targets_added": targets_added}
