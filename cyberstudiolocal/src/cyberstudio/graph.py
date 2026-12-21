"""产物依赖图：解析 → 版本锁 → 选择执行节点（Full / Partial / Replay）→ 缓存键 → 预算预检。

- 输入来源："<node>.<output>"（上游节点）| "artifact:<id>"（固定产物）| "ref:<name>[@版本]"（命名版本，计划时锁定）；
- Partial：选定节点及其后继重跑，祖先从 base_run 的已完成输出固定；
- Replay：执行/评测/登记类节点及其后继重跑，其余（参考、训练等）从 base_run 固定——训练调用为零；
- 缓存键 = 算子版本 + 清单摘要 + 代码摘要 + 靠什么执行 + 环境锁 + 解析后配置 + 输入内容摘要 + 种子 + 角色域 (+ 评分协议摘要)。
  靠什么执行：平台进程里的是核心构建；子进程的是平台起作业的代码与执行环境的登记。只管新的运行；接回还在跑的作业不看它。
"""
from __future__ import annotations

from .config import Principal, environment_lock
from .ids import digest
from .ops import EXECUTION_STAGES
from .registry import check_config, gone, resolve
from .schemas import RunSpec


DIGESTS = ("code_digest", "manifest_sha", "core_build")       # 运行锁里记下的、确定一个实现的摘要


def node_seed(run_seed: int, node_id: str) -> int:
    return int(digest([run_seed, node_id])[:8], 16) % (2 ** 31)


def parse_source(src: str) -> tuple[str, str]:
    if src.startswith("artifact:"):
        return "artifact", src.split(":", 1)[1]
    if src.startswith("ref:"):
        return "ref", src.split(":", 1)[1]
    if "." in src:
        return "node", src
    raise ValueError(f"无法解析输入来源 {src!r}")


def topo_order(spec: RunSpec, deps: dict[str, set[str]]) -> list[str]:
    order, temp, done = [], set(), set()
    ids = [n.id for n in spec.nodes]

    def visit(n):
        if n in done:
            return
        if n in temp:
            raise ValueError(f"依赖图存在环：{n}")
        temp.add(n)
        for d in sorted(deps[n]):
            visit(d)
        temp.discard(n)
        done.add(n)
        order.append(n)

    for n in ids:
        visit(n)
    return order


def descendants(deps: dict[str, set[str]], roots: set[str]) -> set[str]:
    out = set(roots)
    changed = True
    while changed:
        changed = False
        for n, ds in deps.items():
            if n not in out and ds & out:
                out.add(n)
                changed = True
    return out


def ancestors(deps: dict[str, set[str]], roots: set[str]) -> set[str]:
    out, stack = set(), list(roots)
    while stack:
        n = stack.pop()
        for d in deps.get(n, ()):
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def cache_key(store, algo: dict, config: dict, inputs: dict[str, str], seed: int, scope: str) -> str:
    in_sha = {}
    for k, aid in sorted(inputs.items()):
        a = store.artifact(aid) if aid else None
        in_sha[k] = a["sha256"] if a else None
    extra = {}
    if "task" in config and config.get("task"):
        t = store.task(config["task"], config.get("task_version"))
        extra["task_digest"] = t["_digest"] if t else None
        extra["task_status"] = t["status"] if t else None
    for k in ("core_build", "adapter_build", "runtime_digest"):
        if algo[k]:
            extra[k] = algo[k]
    return digest({"op": algo["algo_ref"], "manifest": algo["manifest_sha"], "code": algo["code_digest"],
                   "env": digest(environment_lock()), "config": config, "inputs": in_sha, "seed": seed,
                   "scope": scope, "extra": extra})


def scope_of(algo: dict, config: dict, principal: Principal) -> str:
    stage = algo["manifest"].get("stage", "")
    if stage in ("audit",):
        return f"{principal.role}:audit"      # 缓存域含调用者角色：非 auditor 不能命中审计缓存
    tgt = config.get("target") or config.get("domain") or ""
    if isinstance(tgt, str) and tgt.startswith(("hidden", "audit")):
        return f"{principal.role}:{tgt}"
    return "shared"


def plan(store, principal: Principal, spec: RunSpec, *, mode: str = "full", nodes: list[str] | None = None,
         base_run: str | None = None, pins: dict[str, str] | None = None, strict_budget: bool = True) -> dict:
    """strict_budget=False（提交时）：预算不足只作警告，由目标侧权威拒绝并记账。"""
    errors: list[dict] = []
    warnings: list[dict] = []
    info: dict[str, dict] = {}
    deps: dict[str, set[str]] = {n.id: set() for n in spec.nodes}
    ids = set(deps)
    base_lock = {}
    if base_run and mode in ("replay", "partial"):
        br0 = store.run(base_run)
        base_lock = (br0 or {}).get("lock") or {}
    for n in spec.nodes:
        entry = {"id": n.id, "op": n.op, "inputs": {}, "errors": []}
        op_ref = n.op
        # Replay/Partial 沿用基线运行锁定的算法版本（规格未写版本号时），不悄悄换成最新版
        locked = (base_lock.get(n.id) or {}).get("op") or ""
        if "@" not in op_ref and locked.startswith(op_ref + "@"):
            op_ref = locked
        try:
            algo = resolve(store, op_ref)
        except KeyError as e:
            errors.append({"node": n.id, "field": f"nodes.{n.id}.op", "message": str(e)})
            info[n.id] = entry | {"algo": None}
            continue
        man = algo["manifest"]
        cfg, cerrs = check_config(man, n.config, principal)
        for e in cerrs:
            errors.append(e | {"node": n.id, "field": f"nodes.{n.id}.{e['field']}"})
        # 版本锁：评分协议版本与默认评测种子在计划时解析为具体值，写入运行锁（Replay/Partial 沿用基线的协议版本）
        if cfg.get("task"):
            bl_cfg = (base_lock.get(n.id) or {}).get("config") or {}
            if cfg.get("task_version") is None and bl_cfg.get("task") == cfg["task"] and bl_cfg.get("task_version"):
                cfg["task_version"] = bl_cfg["task_version"]
            t = store.task(cfg["task"], cfg.get("task_version"))
            if t is None:
                errors.append({"node": n.id, "field": f"nodes.{n.id}.config.task", "message": f"任务 {cfg['task']} 未登记"})
            else:
                cfg["task_version"] = t["version"]
                if "seeds" in cfg and not cfg.get("seeds"):
                    cfg["seeds"] = list(t.get("eval_seeds") or [])
                if "episodes_per_seed" in cfg and man.get("stage") == "evaluate" and not cfg.get("episodes_per_seed"):
                    cfg["episodes_per_seed"] = t.get("episodes_per_seed") or None
        declared = man.get("inputs", {})
        for name, src in n.inputs.items():
            if name not in declared:
                errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs.{name}",
                               "message": f"算子未声明该输入；可用 {sorted(declared)}"})
                continue
            try:
                kind, val = parse_source(src)
            except ValueError as e:
                errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs.{name}", "message": str(e)})
                continue
            if kind == "node":
                up, out = val.split(".", 1)
                if up not in ids:
                    errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs.{name}", "message": f"上游节点 {up} 不存在"})
                    continue
                deps[n.id].add(up)
                entry["inputs"][name] = {"from": "node", "node": up, "output": out}
            elif kind == "artifact":
                if store.artifact(val) is None:
                    errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs.{name}", "message": f"产物 {val} 不存在"})
                entry["inputs"][name] = {"from": "artifact", "artifact_id": val}
            else:
                try:
                    aid = store.resolve_ref(val)
                    entry["inputs"][name] = {"from": "ref", "ref": val, "artifact_id": aid}
                except KeyError as e:
                    errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs.{name}", "message": str(e)})
        required = [k for k in declared if k not in man.get("optional_inputs", [])]
        missing = [k for k in required if k not in n.inputs]
        if missing:
            errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs", "message": f"缺少必需输入 {missing}"})
        # 与隐藏目标交互的执行/评测是非确定性的（新噪声样本、每次扣预算），默认不复用缓存
        touches_hidden = cfg.get("domain") == "hidden" or str(cfg.get("target") or "").startswith("hidden/")
        info[n.id] = entry | {"algo": algo, "config": cfg, "stage": man.get("stage", ""),
                              "deterministic": man.get("deterministic", True) and not touches_hidden,
                              "cache_policy": n.cache,
                              "budget": dict(n.budget), "seed": node_seed(spec.seed, n.id)}
    # 上游输出名校验
    for n in spec.nodes:
        for name, src in info[n.id].get("inputs", {}).items():
            if src["from"] == "node" and info.get(src["node"], {}).get("algo"):
                outs = info[src["node"]]["algo"]["manifest"].get("outputs", {})
                if src["output"] not in outs:
                    errors.append({"node": n.id, "field": f"nodes.{n.id}.inputs.{name}",
                                   "message": f"上游 {src['node']} 无输出 {src['output']}；可用 {sorted(outs)}"})
    try:
        order = topo_order(spec, deps)
    except ValueError as e:
        return {"ok": False, "errors": errors + [{"field": "nodes", "message": str(e)}], "nodes": [], "order": []}

    # 固定来源：base_run 的已完成输出 + 显式 pins
    base_outputs: dict[str, dict] = {}
    if base_run:
        br = store.run(base_run)
        if br is None:
            errors.append({"field": "base_run", "message": f"基线运行 {base_run} 不存在"})
        else:
            for nr in store.node_runs(base_run):
                if nr["status"] in ("succeeded", "pinned") and nr.get("outputs"):
                    base_outputs[nr["node"]] = nr.get("outputs") or {}     # 基线中固定的节点同样可作为来源
    pins = dict(pins or {})
    pinned_nodes: dict[str, dict] = {}
    for key, aid in pins.items():
        nid, _, out = key.partition(".")
        if nid not in ids:
            errors.append({"field": f"pins.{key}", "message": f"节点 {nid} 不存在"})
            continue
        outs_decl = ((info.get(nid) or {}).get("algo") or {}).get("manifest", {}).get("outputs", {})
        if out not in outs_decl:
            errors.append({"field": f"pins.{key}", "message": f"节点 {nid} 没有输出 {out!r}；可用 {sorted(outs_decl)}"})
            continue
        if store.artifact(aid) is None:
            errors.append({"field": f"pins.{key}", "message": f"产物 {aid} 不存在"})
            continue
        pinned_nodes.setdefault(nid, dict(base_outputs.get(nid, {})))[out] = aid

    if mode == "full":
        execute = ids - set(pinned_nodes)
    elif mode == "partial":
        if not nodes:
            errors.append({"field": "nodes", "message": "partial 模式需要指定节点"})
            nodes = []
        bad = [x for x in nodes if x not in ids]
        if bad:
            errors.append({"field": "nodes", "message": f"未知节点 {bad}"})
        execute = descendants(deps, set(nodes) & ids) - set(pinned_nodes)
    elif mode == "replay":
        if not base_run:
            errors.append({"field": "base_run", "message": "replay 模式需要 --from-run"})
        roots = {n for n in ids if info[n].get("stage") in EXECUTION_STAGES}
        execute = descendants(deps, roots) - set(pinned_nodes)
    else:
        errors.append({"field": "mode", "message": f"未知模式 {mode}"})
        execute = set()

    needed = ancestors(deps, execute) | execute
    plan_nodes = []
    for nid in order:
        e = info[nid]
        if nid in execute:
            action = "execute"
            outputs = None
            if e.get("algo") and (why := gone(e["algo"])):       # 固定的节点不执行，旧版本不要紧
                errors.append({"node": nid, "field": f"nodes.{nid}.op", "message": why})
        elif nid in pinned_nodes:
            action, outputs = "pinned", pinned_nodes[nid]
        elif nid in base_outputs:
            action, outputs = "pinned", base_outputs[nid]
        elif nid in needed:
            action, outputs = "missing", None
            errors.append({"node": nid, "field": f"nodes.{nid}", "message":
                           "该节点不执行但下游需要其输出：请提供 --from-run 基线或 --pin"})
        else:
            action, outputs = "skip", None
        row = {"id": nid, "op": e.get("op"), "algo_ref": e["algo"]["algo_ref"] if e.get("algo") else None,
               "stage": e.get("stage"), "action": action, "pinned_outputs": outputs, "inputs": e.get("inputs", {}),
               "config": e.get("config"), "seed": e.get("seed"), "budget": e.get("budget", {}),
               "deterministic": e.get("deterministic", True), "cache_policy": e.get("cache_policy", "auto"),
               "deps": sorted(deps[nid]),
               # Replay 的执行节点与 Partial 显式选定的节点必须真正执行（不读缓存，仍写缓存）
               "force": action == "execute" and (mode == "replay" or (mode == "partial" and nid in (nodes or [])))}
        # 缓存预测：所有输入都已固定时可直接算缓存键
        if action == "execute" and e.get("algo"):
            resolved, known = {}, True
            for name, src in e["inputs"].items():
                if src["from"] in ("artifact", "ref"):
                    resolved[name] = src["artifact_id"]
                else:
                    up = src["node"]
                    upo = pinned_nodes.get(up) or (base_outputs.get(up) if up not in execute else None)
                    if upo and src["output"] in upo:
                        resolved[name] = upo[src["output"]]
                    else:
                        known = False
            cacheable = (row["cache_policy"] == "reuse") or (row["cache_policy"] == "auto" and row["deterministic"])
            if known:
                key = cache_key(store, e["algo"], e["config"], resolved, e["seed"], scope_of(e["algo"], e["config"], principal))
                hit = store.cache_get(key) if cacheable and not row["force"] else None
                row["cache"] = "forced" if row["force"] else ("hit" if hit else ("miss" if cacheable else "disabled"))
                row["cache_key"] = key
                if hit:
                    row["cache_from_run"] = hit["run_id"]
            else:
                row["cache"] = "pending-upstream" if cacheable else "disabled"
        plan_nodes.append(row)

    # 预算预检：运行声明的预算资源 vs 目标账本余额（只检查会实际执行的探测/评测节点）
    budget = {"declared": dict(spec.budget), "checks": []}
    for res, amt in spec.budget.items():
        if res in ("hidden_probes", "hidden_episodes"):
            tgts = {(r["config"] or {}).get("target") for r in plan_nodes if r["action"] == "execute"
                    and (r["config"] or {}).get("target", "").startswith("hidden")
                    and ((r["config"] or {}).get("domain", "hidden") == "hidden" or r["stage"] in ("probe", "fit"))}
            for t in sorted(x for x in tgts if x):
                led = store.ledger(f"target:{t}/{'platform' if principal.role == 'platform' else 'research'}:{res}")
                rem = led["remaining"] if led else 0.0
                ok = rem >= amt
                budget["checks"].append({"resource": res, "target": t, "requested": amt, "remaining": rem, "ok": ok})
                if not ok:
                    item = {"field": f"budget.{res}", "message": f"{t} 剩余 {rem}，不足以覆盖声明的 {amt}",
                            "got": rem}
                    (errors if strict_budget else warnings).append(item)
    for r in plan_nodes:
        if r["action"] == "execute" and r["stage"] in ("probe",) and str((r["config"] or {}).get("target", "")).startswith("hidden") \
                and "hidden_probes" not in spec.budget:
            warnings.append({"node": r["id"], "message": "该节点会消耗隐藏目标探测预算，但运行未声明 budget.hidden_probes"})

    for r in plan_nodes:
        bl = base_lock.get(r["id"]) or {}
        if r["action"] == "pinned" and bl and r["id"] not in pinned_nodes:
            if bl.get("config") != r["config"] or bl.get("op") != r["algo_ref"]:
                warnings.append({"node": r["id"], "message": "固定节点的配置/版本与基线不一致：输出来自基线，锁记录基线的配置"})
            r["config"], r["algo_ref"] = bl.get("config"), bl.get("op") or r["algo_ref"]
    lock = {}
    for r in plan_nodes:
        # 从基线固定的节点没有执行，摘要也记基线的；其余的执行时要和这里一致（runner._integrity）
        from_base = r["action"] == "pinned" and r["id"] not in pinned_nodes and base_lock.get(r["id"])
        src = from_base or info[r["id"]].get("algo") or {}
        lock[r["id"]] = {"op": r["algo_ref"], "config": r["config"], "seed": r["seed"],
                         "inputs": {k: (v.get("artifact_id") or f"{v.get('node')}.{v.get('output')}")
                                    for k, v in r["inputs"].items()},
                         "action": r["action"], "pinned_outputs": r["pinned_outputs"],
                         **{k: src.get(k) for k in (*DIGESTS, "runtime_digest")}}
    return {"ok": not errors, "errors": errors, "warnings": warnings, "mode": mode, "base_run": base_run,
            "order": order, "nodes": plan_nodes, "lock": lock, "budget": budget,
            "env_lock": environment_lock(),
            "summary": {"execute": [r["id"] for r in plan_nodes if r["action"] == "execute"],
                        "pinned": [r["id"] for r in plan_nodes if r["action"] == "pinned"],
                        "cache_hits": [r["id"] for r in plan_nodes if r.get("cache") == "hit"],
                        "train_nodes_executed": [r["id"] for r in plan_nodes
                                                 if r["action"] == "execute" and r["stage"] == "train"]}}
