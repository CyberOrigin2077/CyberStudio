"""候选算法示例（Evolving SDK）：随机选择激励的主动探测对照基线。

以 research.example_e15.random_probe_fit 登记（见同目录 manifest.json），可作为 E15 的第三个 arm：
与 builtin.sysid.active_fit 的 fixed / dopt 在同预算、同留出观测上比较。
它通过平台 API 探测隐藏目标（扣预算、留痕），不读取任何隐藏参数。
"""
from __future__ import annotations

import numpy as np

from cyberstudio import targets
from cyberstudio.ops.common import OpFailure
from cyberstudio.sysid.fit import Dataset, FitConfig, fit
from singlefinger.ops.sysid import _obs_to_npz, _twin, _twin_candidate
from singlefinger.physics.probes import standard_probe_library


def run(ctx):
    c = ctx.config
    tw, tpl = _twin(ctx)
    budget = int(c.get("budget_probes", 3))
    lib = standard_probe_library()
    rng = np.random.default_rng(ctx.seed)
    order = rng.permutation(len(lib))[:budget]
    names = [s.name for s in tpl.param_specs if s.fit_default]
    ds, results, used = [], [], []
    for k, i in enumerate(order):
        p = lib[int(i)]
        obs, _ = targets.probe_hidden(ctx.store, ctx.principal, c["target"], p, run_id=ctx.run_id, node=ctx.node,
                                      attempt=ctx.attempt, index=k)
        used.append(p.probe_id)
        results.append(obs)
        ds.append(Dataset.from_arrays(p.model_dump(mode="json"), obs))
    if not ds:
        raise OpFailure("invalid_input", "预算为 0")
    res = fit(tpl, tw["params"], ds, FitConfig(fit_params=names, multistart=1, seed=ctx.seed))
    _twin_candidate(ctx, tw, tpl, res, {"strategy": "random", "selected": used})
    ctx.put("observations", "ObservationSet", _obs_to_npz(results), evidence_kind=tpl.evidence_kind,
            media_type="application/x-npz",
            summary={"target": c["target"], "probe_ids": used, "n": len(used), "privileged": False,
                     "probes": [lib[int(i)].model_dump(mode="json") for i in order]})
    ctx.metric("cost.hidden_probes", len(used))
