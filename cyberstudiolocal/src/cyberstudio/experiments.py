"""通用实验对照：ExperimentSpec 声明允许变化的干预变量（interventions）与必须固定的条件（fixed）。

- Compare 不绑定任何特定模块：Retarget / Mimic / Physics / Robustness / Sim2Real 都通过“覆盖路径”表达干预；
- 只有差异 ⊆ 声明干预、且固定条件一致时才计算配对差值；否则只做描述性并列并列出不一致字段；
- 指标分三类分别报告：model（物理模型预测）、control（最终控制表现）、cost（预算/算力）。
"""
from __future__ import annotations

import copy
from typing import Any

import numpy as np

from .config import Principal
from .ids import digest, new_id, utcnow
from .schemas import EVIDENCE_RANK, ExperimentSpec, RunSpec
from .security import check

# ---------------------------------------------------------------- overrides / expansion


def apply_overrides(base: RunSpec, overrides: dict[str, Any], seed: int | None = None) -> RunSpec:
    d = base.model_dump(mode="json")
    nodes = {n["id"]: n for n in d["nodes"]}
    for path, val in overrides.items():
        parts = path.split(".")
        if parts[0] == "seed":
            d["seed"] = val
        elif parts[0] == "budget":
            d["budget"][parts[1]] = val
        elif parts[0] in nodes:
            n = nodes[parts[0]]
            if len(parts) < 2:
                raise ValueError(f"覆盖路径需指明字段：{path}")
            if parts[1] == "op":
                n["op"] = val
            elif parts[1] in ("config", "inputs", "budget") and len(parts) == 2:
                if not isinstance(val, dict):
                    raise ValueError(f"{path} 整体替换需要一个对象")
                n[parts[1]] = dict(val)          # 整体替换：换模块时配置/输入结构可以完全不同
            elif parts[1] in ("config", "inputs", "budget"):
                n.setdefault(parts[1], {})[".".join(parts[2:])] = val
            elif parts[1] == "cache":
                n["cache"] = val
            else:
                raise ValueError(f"不支持的覆盖路径 {path}")
        else:
            raise ValueError(f"覆盖路径指向不存在的节点：{path}")
    if seed is not None:
        d["seed"] = seed
    return RunSpec.model_validate(d)


def expand(spec: ExperimentSpec) -> list[tuple[str, int, RunSpec]]:
    out = []
    for arm in spec.arms:
        for s in spec.seeds:
            rs = apply_overrides(spec.base, arm.overrides, seed=s)
            if spec.budget:
                rs = rs.model_copy(update={"budget": dict(spec.budget)})
            rs = rs.model_copy(update={"title": f"{spec.title} · {arm.name} · seed {s}",
                                       "tags": rs.tags | {"arm": arm.name, "arm_role": arm.role}})
            out.append((arm.name, s, rs))
    return out


def launch(store, principal: Principal, spec: ExperimentSpec | dict, *, run=True, detach=False, on_submitted=None) -> dict:
    """on_submitted(实验编号)：运行都登记好了、还没开始执行时调用；被拒的实验不调用。"""
    from . import runner
    check(store, principal, "run.submit")            # 先查权限，再登记实验
    spec = spec if isinstance(spec, ExperimentSpec) else ExperimentSpec.model_validate(spec)
    eid = new_id("exp")
    sd = spec.model_dump(mode="json")
    store.put_experiment({"experiment_id": eid, "title": spec.title, "kind": spec.kind, "spec_json": sd,
                          "spec_sha": digest(sd), "created_at": utcnow(), "created_by": principal.name,
                          "session": principal.session, "status": "running", "summary_json": {}})
    # 全有或全无：先为每个 arm × seed 预演计划，任何一个不通过就整体拒绝，不留下孤儿运行
    from .graph import plan as make_plan
    expanded = expand(spec)
    for arm, seed, rs in expanded:
        p = make_plan(store, principal, rs, strict_budget=False)
        if not p["ok"]:
            store.put_experiment({"experiment_id": eid, "title": spec.title, "kind": spec.kind, "spec_json": sd,
                                  "spec_sha": digest(sd), "created_at": utcnow(), "created_by": principal.name,
                                  "session": principal.session, "status": "rejected",
                                  "summary_json": {"errors": p["errors"], "arm": arm, "seed": seed,
                                                   "submitted_runs": 0}})
            return {"experiment_id": eid, "status": "rejected", "errors": p["errors"], "arm": arm}
    runs = []
    for arm, seed, rs in expanded:
        key = f"{eid}:{arm}:{seed}"
        sub = runner.submit(store, principal, rs, idempotency_key=key, experiment_id=eid, arm=arm)
        if sub["status"] == "rejected":       # 预演通过后仍被拒（极少见，如并发改动）：取消已提交的，避免孤儿
            for r in runs:
                runner.cancel(store, principal, r["run_id"])
            store.put_experiment({"experiment_id": eid, "title": spec.title, "kind": spec.kind, "spec_json": sd,
                                  "spec_sha": digest(sd), "created_at": utcnow(), "created_by": principal.name,
                                  "session": principal.session, "status": "rejected",
                                  "summary_json": {"errors": sub["errors"], "arm": arm, "cancelled_runs": len(runs)}})
            return {"experiment_id": eid, "status": "rejected", "errors": sub["errors"], "arm": arm}
        runs.append({"arm": arm, "seed": seed, "run_id": sub["run_id"]})
    if on_submitted:
        on_submitted(eid)
    if run:
        for r in runs:
            if detach:
                runner.spawn_worker(store, r["run_id"], principal=principal)
            else:
                runner.execute(store, principal, r["run_id"])
    if run and not detach:
        rep = compare_experiment(store, principal, eid)
        return {"experiment_id": eid, "runs": runs, "report": rep}
    return {"experiment_id": eid, "runs": runs}


# ---------------------------------------------------------------- signatures


def effective_config(run: dict) -> dict[str, Any]:
    """运行的有效配置：节点算子版本、清单与代码摘要、核心构建或执行环境、解析后的配置、锁定输入、固定输出、预算、种子与环境锁。"""
    lock = run.get("lock") or {}
    out = {"seed": run["spec"].get("seed"), "budget": run["spec"].get("budget", {}),
           "env": digest((run.get("plan") or {}).get("env_lock") or {})}
    for nid, l in lock.items():
        if l.get("action") == "skip":
            continue
        out[f"{nid}.op"] = l.get("op")
        out[f"{nid}.code"] = l.get("code_digest")
        out[f"{nid}.manifest"] = l.get("manifest_sha")
        for k, name in (("core_build", "core"), ("runtime_digest", "runtime")):
            if l.get(k):
                out[f"{nid}.{name}"] = l[k]
        for k, v in (l.get("config") or {}).items():
            out[f"{nid}.config.{k}"] = v
        for k, v in (l.get("inputs") or {}).items():
            out[f"{nid}.inputs.{k}"] = v
        if l.get("action") == "pinned":
            for k, v in (l.get("pinned_outputs") or {}).items():
                out[f"{nid}.outputs.{k}"] = v
    return out


def _fill_outputs(cfg: dict, other: dict, run: dict) -> None:
    """一方固定了某节点的输出、另一方实际执行了该节点：用实际执行产出的产物补齐，二者相同即不算差异。"""
    outs = (run.get("result") or {}).get("outputs") or {}
    for k in other:
        if ".outputs." in k and k not in cfg:
            nid, _, name = k.partition(".outputs.")
            if f"{nid}.{name}" in outs:
                cfg[k] = outs[f"{nid}.{name}"]
                # 执行方的配置/代码键与固定方相同则视为同一节点；不同则仍会作为差异暴露


def conditions(store, run: dict) -> dict[str, Any]:
    lock = run.get("lock") or {}
    cfgs = {nid: (l.get("config") or {}) for nid, l in lock.items()}
    tasks, domains, robots = set(), set(), set()
    for nid, c in cfgs.items():
        if c.get("task"):
            t = store.task(c["task"], c.get("task_version"))
            tasks.add((c["task"], t["version"] if t else None, (t or {}).get("_digest", "")[:12]))
        if c.get("domain"):
            domains.add(c["domain"] + (":" + c["target"] if c.get("domain") == "hidden" and c.get("target") else ""))
        if c.get("target") and not c.get("domain"):
            domains.add("probe:" + c["target"])
        if c.get("robot"):
            robots.add(c["robot"])
        if c.get("template"):
            robots.add(c["template"])
    seeds = sorted({tuple(rep.get("eval_seeds") or []) for _, rep in eval_reports(store, run)})
    hw = ""
    for ev in store.events(run["run_id"], types=["attempt.started"], limit=1):
        hw = ev["payload"].get("hardware", "")
    return {"task": sorted(tasks), "scorer": sorted(t[2] for t in tasks), "domain": sorted(domains),
            "eval_seeds": seeds, "robot": sorted(robots), "hardware": hw, "budget": run["spec"].get("budget", {})}


def _weakest(kinds) -> str:
    ks = [k for k in kinds if k in EVIDENCE_RANK]
    return min(ks, key=EVIDENCE_RANK.get) if ks else "fixture"


def _metric_ev(run: dict, key: str) -> dict | None:
    me = ((run or {}).get("result") or {}).get("metric_evidence") or {}
    if key in me:
        return me[key]
    hits = [v for k, v in me.items() if k.endswith("/" + key)]
    return hits[0] if len(hits) == 1 else None


def _covered(path: str, interventions: list[str], one_sided: bool = False) -> bool:
    """这处差异在不在声明的干预里。声明了 <节点>.op（换实现），它自己的代码、清单、执行方式，和只有一方才有的配置项（one_sided）
    都是随之而来的，不用再逐项声明；两边都有的配置项取值不同，是另一个变量，仍然要声明。"""
    node, _, field = path.partition(".")
    if f"{node}.op" in interventions and (field in ("code", "manifest", "core", "runtime") or field.startswith("config.") and one_sided):
        return True
    return any(path == i or path.startswith(i + ".") for i in interventions)


def _metric_lookup(result: dict, key: str):
    m = (result or {}).get("metrics", {})
    if key in m:
        return m[key]
    hits = [v for k, v in m.items() if k.endswith("/" + key)]
    return hits[0] if len(hits) == 1 else None


def eval_reports(store, run: dict) -> list[tuple[str, dict]]:
    """运行输出中的公开评测报告（含缓存复用/固定输入得到的报告），按节点返回。"""
    out = []
    for key, aid in sorted(((run.get("result") or {}).get("outputs") or {}).items()):
        a = store.artifact(aid)
        if a and a["kind"] in ("EvaluationReport", "AuditReport") and a["visibility"] == "public":
            out.append((key.split(".")[0], store.read_json(aid)))
    return out


def _episodes(store, run_id: str) -> dict[str, dict]:
    out = {}
    for node, rep in eval_reports(store, store.run(run_id) or {}):
        for ep in rep.get("episodes", []):
            out[f"{node}:{rep['domain']}:{ep['pair_key']}"] = ep
    return out


def _paired_metric_stats(pa: dict, pb: dict, common: list[str], rules: dict[str, dict] | None = None, *,
                         n_boot: int = 2000) -> dict[str, dict[str, dict]]:
    """逐回合数值指标的配对统计（b − a），按评测节点分组：均值差、自助法 95% 区间、b 更高 / a 更高 / 持平的回合数。

    rules 是各评测节点的协议对样本的说法（EvaluationReport.statistics）：一个样本是什么、独不独立、适用范围，与证据强度 strength——
    interval 有区间可依；descriptive 样本没到协议要的数目，或者只有一个，只能就观测到的这几次说。

    评测报告的每个回合可以带数值指标（EpisodeResult.metrics）。两次运行按同一个 pair_key 配对后，差值的区间比
    “两个均值谁大”更能说明问题：回合之间波动大时，均值差为正并不代表改动有效。"""
    diffs: dict[str, dict[str, list[float]]] = {}
    for k in common:
        node_key = k.rsplit(":", 1)[0]
        ma, mb = pa[k].get("metrics") or {}, pb[k].get("metrics") or {}
        for m in set(ma) & set(mb):
            va, vb = ma[m], mb[m]
            if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (va, vb)):
                diffs.setdefault(node_key, {}).setdefault(m, []).append(float(vb) - float(va))
    out: dict[str, dict[str, dict]] = {}
    for node_key, ms in diffs.items():
        for m, d in ms.items():
            x = np.asarray(d, dtype=np.float64)
            ci = None
            if len(x) >= 2:
                rng = np.random.default_rng(0)      # 固定种子：同一份数据每次给出同一个区间
                means = x[rng.integers(0, len(x), size=(n_boot, len(x)))].mean(axis=1)
                ci = [float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))]
            how = (rules or {}).get(node_key) or {}
            how = how | {k: v for k, v in ((how.get("by_metric") or {}).get(m) or {}).items() if v}
            out.setdefault(node_key, {})[m] = {
                "n": int(len(x)), "mean_delta": float(x.mean()), "ci95": ci,
                "b_higher": int((x > 0).sum()), "a_higher": int((x < 0).sum()), "ties": int((x == 0).sum()),
                "strength": "interval" if ci and len(x) >= (how.get("enough") or 0) else "descriptive"} | {
                k: how[k] for k in ("sample", "independent", "scope") if k in how}
    return out


def _paired_for(metric_key: str, stats: dict[str, dict[str, dict]]) -> dict | None:
    """运行级指标 → 对应的逐回合指标的配对统计。约定：<类别>.<名字>_mean 或 <类别>.<名字>_rate 是逐回合指标 <名字>
    在全部回合上的均值；找不到对应、或在多个评测节点里都有而指标键没有指明节点时，返回 None。"""
    node = metric_key.split("/", 1)[0] if "/" in metric_key else None
    short = metric_key.split("/", 1)[-1]
    base = short.split(".", 1)[1] if "." in short else short
    names = [base] + [base[: -len(suf)] for suf in ("_mean", "_rate") if base.endswith(suf)]
    hits = []
    for node_key, ms in stats.items():
        if node is not None and node_key.split(":", 1)[0] != node:
            continue
        for nm in names:
            if nm in ms:
                hits.append(ms[nm] | {"episode_metric": nm, "node": node_key})
                break
    return hits[0] if len(hits) == 1 else None


def _upstream(store, runs: dict[str, dict]) -> tuple[dict[str, str], bool]:
    """报告的上游：各次运行的输出产物，角色是 <前缀>:<节点>.<输出>；以及其中有没有合成（fixture）输入。
    有了它，作废一个产物就能传到引用它的对照与实验报告。"""
    parents = {f"{prefix}:{key}": aid for prefix, run in runs.items()
               for key, aid in sorted(((run.get("result") or {}).get("outputs") or {}).items()) if aid}
    arts = [store.artifact(aid) for aid in sorted(set(parents.values()))]
    return parents, any(a["evidence_kind"] == "fixture" or a["provenance"].get("fixture_lineage") for a in arts if a)


def compare_runs(store, principal: Principal, run_a: str, run_b: str, *, interventions: list[str] | None = None,
                 fixed: list[str] | None = None, metrics: dict[str, list[str]] | None = None,
                 record: bool = True, experiment_id: str | None = None) -> dict:
    if record:
        check(store, principal, "record.write", f"{run_a},{run_b}")
    A, B = store.run(run_a), store.run(run_b)
    if A is None or B is None:
        raise KeyError(f"运行不存在：{run_a if A is None else run_b}")
    ea, eb = effective_config(A), effective_config(B)
    _fill_outputs(ea, eb, A)
    _fill_outputs(eb, ea, B)
    keys = sorted(set(ea) | set(eb))
    diffs = [{"path": k, "a": ea.get(k), "b": eb.get(k)} for k in keys if ea.get(k) != eb.get(k)]
    interventions = interventions or []
    undeclared = [d for d in diffs if not _covered(d["path"], interventions, (d["path"] in ea) != (d["path"] in eb))]
    ca, cb = conditions(store, A), conditions(store, B)
    fixed = fixed if fixed is not None else ["task", "scorer", "domain", "eval_seeds", "robot", "hardware", "budget"]
    cond_mismatch = [{"condition": f, "a": ca.get(f), "b": cb.get(f)} for f in fixed if ca.get(f) != cb.get(f)]
    both_ok = A["status"] == "succeeded" and B["status"] == "succeeded"
    valid = both_ok and not undeclared and not cond_mismatch
    metrics = metrics or {"model": [], "control": [], "cost": []}
    if not any(metrics.values()):
        allk = set((A.get("result") or {}).get("metrics", {})) | set((B.get("result") or {}).get("metrics", {}))
        unq = {k for k in allk if "/" not in k}
        # 同名指标来自多个节点（如 eval_nominal / eval_fit）时用带节点前缀的名字，避免整段丢失
        ks = unq | {k for k in allk if "/" in k and k.split("/", 1)[1] not in unq}
        short = lambda k: k.split("/", 1)[-1]  # noqa: E731
        metrics = {"model": sorted(k for k in ks if short(k).startswith("model.")),
                   "control": sorted(k for k in ks if short(k).startswith("control.")),
                   "cost": sorted(k for k in ks if short(k).startswith("cost."))}
    # 逐 episode 配对：按评测节点分别统计（不同节点评测的是不同控制器，不能混在一起）
    pa, pb = _episodes(store, run_a), _episodes(store, run_b)
    common = sorted(set(pa) & set(pb))
    rules = {f"{node}:{rep['domain']}": rep.get("statistics") or {} for node, rep in eval_reports(store, A)}
    paired_stats = _paired_metric_stats(pa, pb, common, rules) if valid else {}
    sections = {}
    for cat, ks in metrics.items():
        rows = []
        for k in ks:
            va, vb = _metric_lookup(A.get("result"), k), _metric_lookup(B.get("result"), k)
            delta = (vb - va) if (valid and isinstance(va, (int, float)) and isinstance(vb, (int, float))
                                   and not isinstance(va, bool)) else None
            units_a = (A.get("result") or {}).get("metric_units") or {}
            unit = units_a.get(k) or next((u for kk, u in units_a.items() if kk.endswith("/" + k)), "")
            row = {"metric": k, "a": va, "b": vb, "delta": delta, "unit": unit,
                   "evidence": {"a": _metric_ev(A, k), "b": _metric_ev(B, k)}}
            pm = _paired_for(k, paired_stats)
            if pm is not None:
                row["paired"] = pm       # 该指标有逐回合数据时给出配对差值的区间；研究记忆据此判断证据是否足够
            rows.append(row)
        sections[cat] = rows
    by_node: dict[str, dict] = {}
    for k in common:
        node_key = k.rsplit(":", 1)[0]
        d = by_node.setdefault(node_key, {"n_pairs": 0, "both_success": 0, "a_only": 0, "b_only": 0, "per_seed": {}})
        ra, rb = pa[k]["result"] == "success", pb[k]["result"] == "success"
        d["n_pairs"] += 1
        d["both_success"] += ra and rb
        d["a_only"] += ra and not rb
        d["b_only"] += rb and not ra
        ps = d["per_seed"].setdefault(str(pa[k]["seed"]), {"a": 0, "b": 0, "n": 0})
        ps["n"] += 1
        ps["a"] += ra
        ps["b"] += rb
    for nk, d in by_node.items():
        d["delta_pp"] = (100.0 * (d["b_only"] - d["a_only"]) / d["n_pairs"]) if valid else None
        d["metrics"] = paired_stats.get(nk, {})      # 逐回合数值指标的配对统计（对照无效时为空）
    paired = None
    if by_node:
        paired = {"by_node": by_node}
        if len(by_node) == 1:          # 单一评测节点时保留扁平字段，方便展示
            paired |= next(iter(by_node.values()))
    report = {"kind": "ComparisonReport", "run_a": run_a, "run_b": run_b, "valid": valid,
              "verdict": ("可配对比较：差异仅来自声明的干预变量，固定条件一致" if valid else
                          "仅描述性并列：" + "；".join(
                              (["运行未全部成功"] if not both_ok else []) +
                              ([f"未声明的差异 {len(undeclared)} 项"] if undeclared else []) +
                              ([f"固定条件不一致：{', '.join(c['condition'] for c in cond_mismatch)}"] if cond_mismatch else []))),
              "interventions": interventions, "fixed": fixed, "diffs": diffs, "undeclared_diffs": undeclared,
              "condition_mismatch": cond_mismatch, "conditions": {"a": ca, "b": cb}, "sections": sections,
              "paired_episodes": paired,
              "evidence": {"a": A.get("evidence_kind"), "b": B.get("evidence_kind")},
              "metric_evidence_kind": _weakest([(r.get("evidence") or {}).get(x, {}) and r["evidence"][x]["kind"]
                                                for rows in sections.values() for r in rows for x in ("a", "b")
                                                if (r.get("evidence") or {}).get(x)]),
              "note": "物理模型预测（model）与最终控制表现（control）分别报告；零增益或回退同样是有效结论"}
    if record:
        cid = new_id("cmp")
        parents, synthetic = _upstream(store, {"a": A, "b": B})
        aid = store.put_artifact(kind="ComparisonReport", payload=report, run_id="", attempt=0, node="compare",
                                 output_name=cid, evidence_kind=report["metric_evidence_kind"],
                                 provenance={"algorithm": "builtin.compare@1", "principal": principal.name,
                                             "evidence_kind": report["metric_evidence_kind"],
                                             "fixture_lineage": synthetic},
                                 parents=parents, emit_event=False,
                                 summary={"valid": valid, "run_a": run_a, "run_b": run_b})["artifact_id"]
        store.put_comparison({"comparison_id": cid, "experiment_id": experiment_id, "runs_json": [run_a, run_b],
                              "valid": int(valid), "report_artifact": aid,
                              "summary_json": {"verdict": report["verdict"], "sections": sections,
                                               "paired": paired}, "created_at": utcnow(),
                              "created_by": principal.name})
        report["comparison_id"] = cid
        report["artifact_id"] = aid
        report["staleness"] = store.staleness(aid)        # 用到的产物已经作废的话，当场就说
    return report


def compare_experiment(store, principal: Principal, experiment_id: str) -> dict:
    check(store, principal, "record.write", experiment_id)
    exp = store.experiment(experiment_id)
    if exp is None:
        raise KeyError(experiment_id)
    spec = ExperimentSpec.model_validate(exp["spec"])
    runs = store.runs(limit=1000, experiment_id=experiment_id)
    by = {(r["arm"], r["seed"]): r for r in runs}
    control = next(a for a in spec.arms if a.role == "control")
    arms = []
    for arm in spec.arms:
        if arm.name == control.name:
            continue
        pairs, per_metric = [], {}
        for s in spec.seeds:
            ra, rb = by.get((control.name, s)), by.get((arm.name, s))
            if not ra or not rb:
                pairs.append({"seed": s, "status": "missing"})
                continue
            rep = compare_runs(store, principal, ra["run_id"], rb["run_id"], interventions=spec.interventions,
                               fixed=spec.fixed, metrics=spec.metrics, record=False, experiment_id=experiment_id)
            pairs.append({"seed": s, "run_a": ra["run_id"], "run_b": rb["run_id"], "valid": rep["valid"],
                          "verdict": rep["verdict"], "undeclared": rep["undeclared_diffs"][:5],
                          "condition_mismatch": rep["condition_mismatch"], "paired": rep["paired_episodes"]})
            for cat, rows in rep["sections"].items():
                for row in rows:
                    d = per_metric.setdefault((cat, row["metric"]), {"category": cat, "metric": row["metric"],
                                                                     "unit": row["unit"], "a": [], "b": [], "delta": [],
                                                                     "evidence": [], "fixture_lineage": False})
                    d["a"].append(row["a"])
                    d["b"].append(row["b"])
                    d["delta"].append(row["delta"])
                    for x in ("a", "b"):
                        if (row.get("evidence") or {}).get(x):
                            d["evidence"].append(row["evidence"][x]["kind"])
                            d["fixture_lineage"] = d["fixture_lineage"] or bool(row["evidence"][x].get("fixture_lineage"))
        summary = []
        for d in per_metric.values():
            deltas = [x for x in d["delta"] if isinstance(x, (int, float))]
            summary.append(d | {"evidence": _weakest(d["evidence"]) if d["evidence"] else None, "n": len(deltas),
                                "mean_delta": float(np.mean(deltas)) if deltas else None,
                                "std_delta": float(np.std(deltas, ddof=1)) if len(deltas) > 1 else None,
                                "positive": sum(1 for x in deltas if x > 0), "negative": sum(1 for x in deltas if x < 0)})
        arms.append({"arm": arm.name, "vs": control.name, "pairs": pairs,
                     "valid_pairs": sum(1 for p in pairs if p.get("valid")), "metrics": summary})
    statuses = {r["status"] for r in runs}
    done = statuses <= {"succeeded", "failed", "cancelled"}
    report = {"kind": "ExperimentReport", "experiment_id": experiment_id, "title": spec.title, "kind_": spec.kind,
              "hypothesis": spec.hypothesis, "pdf_refs": spec.pdf_refs, "interventions": spec.interventions,
              "fixed": spec.fixed, "seeds": spec.seeds, "arms": arms, "complete": done,
              "runs": [{"run_id": r["run_id"], "arm": r["arm"], "seed": r["seed"], "status": r["status"]} for r in runs],
              "note": "P0 看对照是否有效，不强制正向提升；正负结果与失败样本都保留"}
    used = {rid for a in arms for p in a["pairs"] for rid in (p.get("run_a"), p.get("run_b")) if rid}
    parents, synthetic = _upstream(store, {r["run_id"]: r for r in runs if r["run_id"] in used})
    kind = _weakest([m["evidence"] for a in arms for m in a["metrics"] if m.get("evidence")])
    aid = store.put_artifact(kind="ExperimentReport", payload=report, run_id="", attempt=0, node="experiment",
                             output_name=experiment_id + ":" + utcnow(), evidence_kind=kind, parents=parents,
                             provenance={"algorithm": "builtin.compare@1", "principal": principal.name,
                                         "evidence_kind": kind, "fixture_lineage": synthetic}, emit_event=False,
                             summary={"complete": done, "arms": [a["arm"] for a in arms]})["artifact_id"]
    store.put_experiment({"experiment_id": experiment_id, "title": spec.title, "kind": spec.kind,
                          "spec_json": exp["spec"], "spec_sha": exp["spec_sha"], "created_at": exp["created_at"],
                          "created_by": exp["created_by"], "session": exp["session"],
                          "status": "complete" if done else "running",
                          "summary_json": {"arms": [{k: v for k, v in a.items() if k != "pairs"} for a in arms]},
                          "report_artifact": aid})
    report["artifact_id"] = aid
    report["staleness"] = store.staleness(aid)
    return report


__all__ = ["apply_overrides", "expand", "launch", "compare_runs", "compare_experiment", "effective_config",
           "conditions", "copy"]
