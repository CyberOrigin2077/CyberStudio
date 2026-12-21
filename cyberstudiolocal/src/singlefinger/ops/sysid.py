"""管线 B（探测 → 辨识 → 迁移验证）以及两条管线共用的评测、冻结、审计、Mock 演练算子。"""
from __future__ import annotations

import numpy as np

from cyberstudio import targets
from cyberstudio.bench import aggregate
from cyberstudio.ids import digest, utcnow
from cyberstudio.ops.common import OpContext, OpFailure
from cyberstudio.physics import get_template
from cyberstudio.physics.controllers import compatibility
from cyberstudio.physics.probes import validate_probe
from cyberstudio.schemas import ProbeSpec
from cyberstudio.sysid import active as active_mod
from cyberstudio.sysid.compare import response_compare
from cyberstudio.sysid.fit import Dataset, FitConfig, fit, rmse_report

from .. import hardware
from ..bench import run_t0_episode, score_t0, t0_reference
from ..physics.probes import holdout_probe_set, standard_probe_library
from .skill import _record_eval


def _twin(ctx: OpContext, name: str = "twin"):
    tw = ctx.json(name)
    return tw, get_template(tw["template"])


def _obs_to_npz(results: list[dict]) -> dict:
    out = {}
    for i, r in enumerate(results):
        for k, v in r.items():
            out[f"p{i:02d}__{k}"] = np.asarray(v)
    return out


def _npz_to_obs(npz: dict) -> list[dict]:
    idx = sorted({k.split("__")[0] for k in npz})
    return [{k.split("__", 1)[1]: v for k, v in npz.items() if k.startswith(i + "__")} for i in idx]


# ---------------------------------------------------------------- probes

def probe_design(ctx: OpContext) -> None:
    c = ctx.config
    template = c["template"]
    tpl = get_template(template)
    if c["set"] == "holdout":
        probes = holdout_probe_set()
    elif c["set"] == "custom":
        probes = [ProbeSpec.model_validate(p) for p in c["custom"]]
    else:
        lib = {p.probe_id: p for p in standard_probe_library()}
        ids = c["probe_ids"] or list(lib)
        missing = [i for i in ids if i not in lib]
        if missing:
            raise OpFailure("invalid_input", "未知的激励模板", [{"field": "config.probe_ids", "got": missing,
                                                             "expected": sorted(lib)}])
        probes = [lib[i] for i in ids]
    errs = []
    for p in probes:
        for e in validate_probe(p, tpl.actuators, tpl.command_limits):
            errs.append(e | {"probe_id": p.probe_id})
    if errs:
        raise OpFailure("invalid_input", "探测设计未通过安全校验", errs, return_to="research")
    doc = {"kind": "ProbeSet", "set": c["set"], "template": template,
           "probes": [p.model_dump(mode="json") for p in probes]}
    # 设计文档本身不是证据；按目标后端标注（fixture 后端会把 fixture 血缘传给下游）
    ctx.put("probes", "ProbeSet", doc, evidence_kind=tpl.evidence_kind,
            summary={"n": len(probes), "ids": [p.probe_id for p in probes], "set": c["set"]})


def target_probe(ctx: OpContext) -> None:
    c = ctx.config
    ps = ctx.json("probes")
    probes = [ProbeSpec.model_validate(p) for p in ps["probes"]]
    if c.get("max_probes"):
        probes = probes[: int(c["max_probes"])]
    target = c["target"]
    results, receipts = [], []
    if target == "source":
        tw, tpl = _twin(ctx)
        ev = tpl.evidence_kind
        for i, p in enumerate(probes):
            ctx.check_cancel()
            ctx.progress(i / len(probes), f"Source 探测 {p.probe_id}")
            r = targets.probe_source(tpl.template_id, tw["params"], p, cancel=ctx.check_cancel)
            results.append({k: r[k] for k in ("t", "cmd", "q_obs", "q_true", "qd", "act_force", "qpos_full")})
        ctx.add_cost("sim_seconds", sum(p.duration_s + p.settle_s for p in probes))
    else:
        tinfo = ctx.store.target(target)
        if tinfo is None:
            raise OpFailure("unavailable", f"目标 {target} 未登记")
        ev = get_template(tinfo["template"]).evidence_kind
        for i, p in enumerate(probes):
            ctx.check_cancel()
            ctx.progress(i / len(probes), f"Hidden 探测 {p.probe_id}")
            try:
                obs, receipt = targets.probe_hidden(ctx.store, ctx.principal, target, p, run_id=ctx.run_id,
                                                    node=ctx.node, attempt=ctx.attempt, index=i)
            except targets.TargetError as e:
                if e.category == "budget_exhausted":
                    ctx.emit("budget.rejected", {"target": target, "probe_id": p.probe_id, "fields": e.fields})
                raise
            ctx.emit("budget.debit", {"target": target, "probe_id": p.probe_id, "remaining": receipt["ledgers"]})
            ctx.emit("probe.executed", {"target": target, "probe_id": p.probe_id, "duration_s": p.duration_s})
            results.append(obs)
            receipts.append(receipt)
        ctx.add_cost("hidden_probes", len(probes))
    npz = _obs_to_npz(results)
    ctx.put("observations", "ObservationSet", npz, evidence_kind=ev, media_type="application/x-npz",
            summary={"target": target, "probe_ids": [p.probe_id for p in probes], "n": len(probes),
                     "privileged": target == "source", "probes": [p.model_dump(mode="json") for p in probes],
                     "receipts": receipts[-1:] if receipts else []})
    ctx.metric(f"cost.{'hidden_probes' if target != 'source' else 'source_probes'}", len(probes))


def sysid_compare(ctx: OpContext) -> None:
    a_meta, b_meta = ctx.art("a")["summary"], ctx.art("b")["summary"]
    if a_meta["probe_ids"] != b_meta["probe_ids"]:
        raise OpFailure("incompatible", "两支观测的探测序列不一致，无法同输入比较",
                        [{"field": "probe_ids", "a": a_meta["probe_ids"], "b": b_meta["probe_ids"]}])
    A, B = _npz_to_obs(ctx.npz("a")), _npz_to_obs(ctx.npz("b"))
    per = []
    res_arrays = {}
    for i, (pa, pb, pid) in enumerate(zip(A, B, a_meta["probe_ids"])):
        cmp = response_compare(pa, pb, labels=(a_meta["target"], b_meta["target"]))
        if not np.allclose(pa["cmd"], pb["cmd"]):
            cmp["notes"].append("两支指令序列不一致：比较无效")
        per.append({"probe_id": pid} | cmp)
        res_arrays[f"p{i:02d}__t"] = pa["t"]
        res_arrays[f"p{i:02d}__residual"] = pb["q_obs"] - pa["q_obs"]
    overall = float(np.sqrt(np.mean([p["overall_rmse"] ** 2 for p in per])))
    ev = min((ctx.art("a")["evidence_kind"], ctx.art("b")["evidence_kind"]),
             key=lambda k: {"fixture": 0, "mock": 1, "sim": 2, "real": 3}[k])
    ctx.put("comparison", "ResponseComparison", {"a": a_meta["target"], "b": b_meta["target"], "probes": per,
                                                  "overall_rmse": overall}, evidence_kind=ev,
            summary={"overall_rmse": overall, "a": a_meta["target"], "b": b_meta["target"]})
    ctx.put("residuals", "Residuals", res_arrays, evidence_kind=ev, media_type="application/x-npz",
            summary={"a": a_meta["target"], "b": b_meta["target"], "residual_of": f"{b_meta['target']} − {a_meta['target']}",
                     "probe_ids": a_meta["probe_ids"]})
    ctx.metric("model.response_rmse_rad", overall, "rad")


def _datasets(ctx: OpContext, obs_name: str) -> list[Dataset]:
    meta = ctx.art(obs_name)["summary"]
    obs = _npz_to_obs(ctx.npz(obs_name))
    return [Dataset.from_arrays(p, o) for p, o in zip(meta["probes"], obs)]


def _fit_names(tpl, cfg_params) -> list[str]:
    """拟合白名单："default" 展开为模板默认参数，可与额外参数并用，例如 ["default", "mass_scale"]。"""
    cfg_params = list(cfg_params or ["default"])
    names = []
    for n in cfg_params:
        for x in ([s.name for s in tpl.param_specs if s.fit_default] if n == "default" else [n]):
            if x not in names:
                names.append(x)
    cfg_params = names
    unknown = [n for n in cfg_params if n not in {s.name for s in tpl.param_specs}]
    if unknown:
        raise OpFailure("invalid_input", "拟合白名单含模板不存在的参数",
                        [{"field": "config.params", "got": unknown}])
    return list(cfg_params)


def _twin_candidate(ctx, tw, tpl, result, extra: dict) -> str:
    cand = {"schema_version": "TwinSpec.v1", "template": tw["template"],
            "label": f"{tw['template']}/fit-{digest(result['fitted'])[:8]}", "params": result["params"],
            "parent": ctx.inputs.get("twin"), "origin": "fit",
            "fit_summary": {"fitted": result["fitted"], "std": result["std"],
                            "residual_scale": result["identifiability"]["residual_scale"],
                            "flags": [f["type"] for f in result["identifiability"]["flags"]]} | extra,
            "notes": "候选版本；晋升为 twin 主版本需留出验证与负责人批准"}
    return ctx.put("twin_candidate", "TwinSpec", cand, evidence_kind=tpl.evidence_kind, content_schema="TwinSpec.v1",
                   summary={"label": cand["label"], "fitted": result["fitted"], "origin": "fit"})


def sysid_fit(ctx: OpContext) -> None:
    c = ctx.config
    tw, tpl = _twin(ctx)
    ds = _datasets(ctx, "observations")
    names = _fit_names(tpl, c.get("params"))
    before = rmse_report(tpl, tw["params"], ds)
    res = fit(tpl, tw["params"], ds, FitConfig(fit_params=names, multistart=int(c["multistart"]),
                                               max_nfev=int(c["max_nfev"]), seed=ctx.seed),
              progress=ctx.progress, cancel=ctx.check_cancel)
    after = rmse_report(tpl, res["params"], ds)
    _twin_candidate(ctx, tw, tpl, res, {"fit_rmse_before": before["rmse"], "fit_rmse_after": after["rmse"]})
    report = {"kind": "FitReport", "base_twin": ctx.inputs["twin"], "template": tpl.template_id,
              "probe_ids": [d.probe_id for d in ds], "fit_rmse_before": before, "fit_rmse_after": after} | res
    ctx.put("fit_report", "FitReport", report, evidence_kind=tpl.evidence_kind,
            summary={"fit_rmse_before": before["rmse"], "fit_rmse_after": after["rmse"],
                     "residual_scale": res["identifiability"]["residual_scale"],
                     "flags": [f["type"] for f in res["identifiability"]["flags"]], "nfev": res["nfev"]})
    ctx.add_cost("sim_seconds", res["nfev"] * sum(d.duration_s + d.settle_s for d in ds))
    ctx.metric("model.fit_rmse_before_rad", before["rmse"], "rad")
    ctx.metric("model.fit_rmse_after_rad", after["rmse"], "rad")
    ctx.metric("model.residual_scale", res["identifiability"]["residual_scale"])


def active_fit(ctx: OpContext) -> None:
    """主动探测：D-optimal 选择 → Hidden 探测（扣预算）→ 重新拟合，循环至预算用尽。"""
    c = ctx.config
    tw, tpl = _twin(ctx)
    names = _fit_names(tpl, c.get("params"))
    sens_names = [n for n in names if n != "delay"]
    lib = standard_probe_library()
    budget = int(c["budget_probes"])
    est = dict(tw["params"])
    fim = None
    used, ds, log, results = [], [], [], []
    target = c["target"]
    strategy = c.get("strategy", "dopt")
    schedule = list(c.get("fixed_schedule") or [])
    if strategy == "dopt" and budget > len(lib):
        raise OpFailure("invalid_input", f"D-optimal 候选激励库只有 {len(lib)} 条，预算 {budget} 无法用尽且不重复",
                        [{"field": "config.budget_probes", "got": budget, "expected": f"<= {len(lib)}"}])
    if strategy == "fixed" and len(schedule) < budget:
        raise OpFailure("invalid_input", "fixed_schedule 条数少于预算", [{"field": "config.fixed_schedule",
                                                                       "got": len(schedule), "expected": budget}])
    for k in range(budget):
        ctx.check_cancel()
        ctx.progress(k / budget, f"选择第 {k + 1} 条激励")
        if strategy == "fixed":
            pid = schedule[k]
            sel = {"selected": pid, "scores": [{"probe_id": pid, "gain": None, "trace": None}], "fim_increment": None}
        else:
            sel = active_mod.select(tpl, est, sens_names, lib, fim, exclude=set(used))
            pid = sel["selected"]
        probe = next((p for p in lib if p.probe_id == pid), None)
        if probe is None:
            raise OpFailure("invalid_input", f"未知激励 {pid}", [{"field": "config.fixed_schedule", "got": pid}])
        obs, receipt = targets.probe_hidden(ctx.store, ctx.principal, target, probe, run_id=ctx.run_id,
                                            node=ctx.node, attempt=ctx.attempt, index=k)
        ctx.emit("budget.debit", {"target": target, "probe_id": pid, "remaining": receipt["ledgers"]})
        ctx.emit("probe.executed", {"target": target, "probe_id": pid, "selection_gain": sel["scores"][0]["gain"]})
        used.append(pid)
        results.append(obs)
        ds.append(Dataset.from_arrays(probe.model_dump(mode="json"), obs))
        if sel["fim_increment"] is not None:
            fim = sel["fim_increment"] if fim is None else fim + sel["fim_increment"]
        last = k == budget - 1
        if strategy == "dopt" or last:   # 固定日程不需要中间估计
            res = fit(tpl, tw["params"], ds, FitConfig(fit_params=names, multistart=int(c["multistart"]) if last else 1,
                                                       max_nfev=int(c["max_nfev"]) if last else 30, seed=ctx.seed),
                      cancel=ctx.check_cancel)
            est = res["params"]
        log.append({"round": k + 1, "selected": pid, "scores": sel["scores"][:5],
                    "estimate": {n: est[n] for n in names}})
    before = rmse_report(tpl, tw["params"], ds)
    after = rmse_report(tpl, res["params"], ds)
    _twin_candidate(ctx, tw, tpl, res, {"strategy": strategy, "selected": used,
                                        "fit_rmse_before": before["rmse"], "fit_rmse_after": after["rmse"]})
    ev = tpl.evidence_kind
    ctx.put("probes", "ProbeSet", {"kind": "ProbeSet", "set": "active", "template": tpl.template_id,
                                   "probes": [next(p for p in lib if p.probe_id == u).model_dump(mode="json")
                                              for u in used]}, evidence_kind=ev,
            summary={"n": len(used), "ids": used, "set": "active"})
    ctx.put("observations", "ObservationSet", _obs_to_npz(results), evidence_kind=ev,
            media_type="application/x-npz",
            summary={"target": target, "probe_ids": used, "n": len(used), "privileged": False,
                     "probes": [next(p for p in lib if p.probe_id == u).model_dump(mode="json") for u in used]})
    ctx.put("fit_report", "FitReport", {"kind": "FitReport", "strategy": strategy, "selection_log": log,
                                        "probe_ids": used, "fit_rmse_before": before, "fit_rmse_after": after} | res,
            evidence_kind=ev, summary={"fit_rmse_after": after["rmse"], "selected": used,
                                       "residual_scale": res["identifiability"]["residual_scale"]})
    ctx.add_cost("hidden_probes", len(used))
    ctx.metric("cost.hidden_probes", len(used))
    ctx.metric("model.fit_rmse_after_rad", after["rmse"], "rad")


def _probe_signature(p: dict) -> str:
    return digest({k: p.get(k) for k in ("kind", "channels", "q0", "params", "duration_s", "settle_s", "rate_hz", "seed")})


def holdout(ctx: OpContext) -> None:
    base, tpl = _twin(ctx, "twin_base")
    cand, _ = _twin(ctx, "twin_candidate")
    # 留出隔离：留出观测不能是候选的祖先；留出激励（按内容而非名字）不能与拟合激励重叠
    anc = set(ctx.store.ancestors(ctx.inputs["twin_candidate"]))
    if ctx.inputs["holdout_obs"] in anc:
        raise OpFailure("invalid_input", "留出观测参与了候选的拟合（在候选的血缘中），不是留出验证",
                        [{"field": "inputs.holdout_obs", "got": ctx.inputs["holdout_obs"]}], return_to="research")
    fit_sigs = set()
    for a in anc:
        art = ctx.store.artifact(a)
        if art and art["kind"] == "ObservationSet":
            fit_sigs |= {_probe_signature(p) for p in art["summary"].get("probes", [])}
    ho_probes = ctx.art("holdout_obs")["summary"].get("probes", [])
    overlap = [p["probe_id"] for p in ho_probes if _probe_signature(p) in fit_sigs]
    if overlap:
        raise OpFailure("invalid_input", "留出激励与拟合激励重叠（按激励内容判定）", [{"field": "holdout_probes",
                                                                                 "got": overlap}], return_to="research")
    ds = _datasets(ctx, "holdout_obs")
    rb = rmse_report(tpl, base["params"], ds)
    rc = rmse_report(tpl, cand["params"], ds)
    imp = None if not rb["rmse"] else (rb["rmse"] - rc["rmse"]) / rb["rmse"]
    accept = rc["rmse"] < rb["rmse"]
    report = {"kind": "HoldoutReport", "twin_base": ctx.inputs["twin_base"], "twin_candidate": ctx.inputs["twin_candidate"],
              "holdout_probes": [d.probe_id for d in ds], "base": rb, "candidate": rc, "relative_improvement": imp,
              "accept": accept,
              "rule": "留出激励从未参与拟合；候选在留出集上误差更低才建议晋升，否则保留旧版并回查激励或参数耦合"}
    ctx.put("holdout_report", "HoldoutReport", report, evidence_kind=tpl.evidence_kind,
            summary={"base_rmse": rb["rmse"], "candidate_rmse": rc["rmse"], "relative_improvement": imp,
                     "accept": accept})
    ctx.metric("model.holdout_rmse_base_rad", rb["rmse"], "rad")
    ctx.metric("model.holdout_rmse_rad", rc["rmse"], "rad")
    ctx.metric("model.holdout_improvement", imp)


# ---------------------------------------------------------------- shared: evaluate / freeze / audit / mock

def _evaluate(ctx: OpContext, pkg: dict, spec: dict, *, domain: str, split: str, seeds: list[int], eps: int,
              params: dict | None, tpl, target: str = "", sensor=None, secret_mode: str = "") -> tuple[list, dict]:
    episodes, keep = [], {}
    total = len(seeds) * eps
    n = 0
    for s in seeds:
        for e in range(eps):
            ctx.check_cancel()
            # 审计种子是秘密：进度事件对所有人可见，只报序号
            ctx.progress(n / total, f"{domain} 评测 {n + 1}/{total}" if domain == "audit"
                         else f"{domain} 评测 seed {s} ep {e + 1}")
            ref = t0_reference(split, s, e, duration=float(spec.get("duration_s") or 4.0),
                               rate=float(spec.get("control_rate_hz") or 100.0))
            if domain == "hidden":
                traj, _ = targets.episode_hidden(ctx.store, ctx.principal, target, pkg, ref, run_id=ctx.run_id,
                                                 node=ctx.node, attempt=ctx.attempt, index=n)
            else:
                rng = np.random.default_rng([s, e, 99])
                traj = run_t0_episode(tpl, params, pkg, ref, sensor=sensor, rng=rng)
            res = score_t0(traj, spec)
            key = f"s{s}-e{e + 1:02d}"
            episodes.append({"pair_key": key, "seed": s, "episode": e + 1, **res})
            if res["result"] == "failure" or len(keep) < 2:
                keep[key] = {k: np.asarray(traj[k]) for k in ("t", "reference", "q_obs", "cmd")}
            n += 1
    return episodes, keep


def bench_evaluate(ctx: OpContext) -> None:
    c = ctx.config
    spec = ctx.store.task(c["task"], c.get("task_version"))
    if spec is None or not spec.get("runnable"):
        raise OpFailure("unavailable", f"{c['task']} 不可执行：{'; '.join((spec or {}).get('blocked_by', ['未登记']))}")
    pkg = ctx.json("controller")
    domain = c["domain"]
    seeds = c.get("seeds") or spec["eval_seeds"]
    eps = int(c.get("episodes_per_seed") or spec["episodes_per_seed"])
    if domain == "source":
        tw, tpl = _twin(ctx)
        params, target = tw["params"], "source"
    elif domain == "hidden":
        target = c["target"]
        tinfo = ctx.store.target(target)
        if tinfo is None:
            raise OpFailure("unavailable", f"目标 {target} 未登记")
        tpl, params = get_template(tinfo["template"]), None
    else:
        raise OpFailure("invalid_input", f"bench.evaluate 不支持域 {domain}；Audit 使用 audit.evaluate")
    # 任务协议声明控制器可用的观测集（T0：deployable）；评测在所有域都按协议执行
    errs = compatibility(pkg, robot=tpl.template_id, actuators=list(tpl.actuators), rate_hz=spec["control_rate_hz"],
                         reference_channels=["joint_pos:mcp", "joint_pos:pip"],
                         available_obs_set=spec.get("controller_observation_set", "deployable"))
    if errs:
        raise OpFailure("incompatible", "策略与任务不兼容", errs, return_to="mimic")
    episodes, keep = _evaluate(ctx, pkg, spec, domain=domain, split=c["split"], seeds=seeds, eps=eps, params=params,
                               tpl=tpl, target=target)
    agg = aggregate(episodes)
    traj_aid = ""
    if keep:
        flat = {f"{k}__{kk}": v for k, d in keep.items() for kk, v in d.items()}
        traj_aid = ctx.put("trajectories", "TrajectoryBundle", flat, evidence_kind=tpl.evidence_kind,
                           media_type="application/x-npz", summary={"pair_keys": list(keep), "domain": domain})
        for e in episodes:
            if e["pair_key"] in keep:
                e["trajectory_artifact"] = traj_aid
    report = {"schema_version": "EvaluationReport.v1", "task_id": spec["task_id"], "task_version": spec["version"],
              "task_status": spec["status"], "task_digest": spec["_digest"], "domain": domain, "split": c["split"],
              "target": target, "controller": f"{pkg['controller_id']}@{pkg['version']}", "twin": ctx.inputs.get("twin", ""),
              "evidence_kind": tpl.evidence_kind, "n_valid": agg["n_valid"], "n_success": agg["n_success"],
              "n_infra_failures": agg["n_infra_failures"], "success_rate": agg["success_rate"],
              "metrics": {k: v for k, v in agg.items() if k.startswith("mean_")}, "eval_seeds": seeds,
              "episodes_per_seed": eps, "episodes": episodes,
              "notes": ([] if spec["status"] == "frozen" else ["协议为草案：结果仅供开发，不可作为验收成绩"])}
    aid = ctx.put("evaluation", "EvaluationReport", report, evidence_kind=tpl.evidence_kind,
                  content_schema="EvaluationReport.v1",
                  summary={"success_rate": agg["success_rate"], "n_valid": agg["n_valid"], "domain": domain,
                           "target": target, "split": c["split"], "task_status": spec["status"],
                           "mean_rmse_rad": agg.get("mean_rmse_rad")}, parents=dict(ctx.inputs) | (
                      {"trajectories": traj_aid} if traj_aid else {}))
    _record_eval(ctx, report, aid, twin=ctx.inputs.get("twin", ""))
    ctx.metric("control.success_rate", agg["success_rate"])
    ctx.metric("control.mean_rmse_rad", agg.get("mean_rmse_rad"), "rad")
    ctx.metric("control.mean_lag_ms", agg.get("mean_lag_ms"), "ms")
    ctx.metric("control.n_valid", agg["n_valid"])
    if domain == "hidden":
        ctx.metric("cost.hidden_episodes", len(episodes))
        ctx.add_cost("hidden_episodes", len(episodes))


def freeze(ctx: OpContext) -> None:
    items = {}
    for name, aid in ctx.inputs.items():
        if aid:
            a = ctx.art(name)
            items[name] = {"artifact_id": aid, "sha256": a["sha256"], "kind": a["kind"]}
    spec = ctx.store.task(ctx.config["task"], ctx.config.get("task_version"))   # 计划时锁定的协议版本
    if spec is None:
        raise OpFailure("invalid_input", f"任务 {ctx.config['task']} v{ctx.config.get('task_version')} 不存在")
    if ctx.has("controller"):          # 封存前就按协议核对兼容性，避免把不可评测的候选送进审计
        pkg = ctx.json("controller")
        tpl = _twin(ctx)[1] if ctx.has("twin") else get_template(pkg["robot"])
        errs = compatibility(pkg, robot=tpl.template_id, actuators=list(tpl.actuators), rate_hz=spec["control_rate_hz"],
                             reference_channels=["joint_pos:mcp", "joint_pos:pip"],
                             available_obs_set=spec.get("controller_observation_set", "deployable"))
        if errs:
            raise OpFailure("incompatible", "候选与任务协议不兼容，不能封存", errs, return_to="mimic")
    manifest = {"kind": "FreezeManifest", "candidate_id": "cand-" + digest(items)[:12], "items": items,
                "task": {"task_id": spec["task_id"], "version": spec["version"], "status": spec["status"],
                         "digest": spec["_digest"]},
                "frozen_at": utcnow(), "frozen_by": ctx.principal.name,
                "rule": "封存后任何改动都派生新候选；Audit 报告按候选批次一一对应"}
    ctx.put("candidate", "FreezeManifest", manifest, summary={"candidate_id": manifest["candidate_id"],
                                                              "task_status": spec["status"]})


def _produced_by(store, aid: str, op_prefix: str, role: str | None = None) -> bool:
    """产物是否由指定正式算子产出（以平台写入的运行/节点记录为准，而非产物自报的来源字段）。"""
    a = store.artifact(aid)
    if not a or not a.get("run_id"):
        return False
    run = store.run(a["run_id"])
    if run is None or (role and run.get("role") != role):
        return False
    return any(n["node"] == a["node"] and n["status"] == "succeeded" and str(n.get("op") or "").startswith(op_prefix)
               for n in store.node_runs(a["run_id"]))


def audit_evaluate(ctx: OpContext) -> None:
    cand_art = ctx.art("candidate")
    cand = ctx.json("candidate")
    if cand_art["kind"] != "FreezeManifest" or not _produced_by(ctx.store, ctx.inputs["candidate"],
                                                                 "builtin.candidate.freeze@"):
        raise OpFailure("invalid_input", "审计只受理由正式冻结算子（builtin.candidate.freeze）封存的候选",
                        [{"field": "inputs.candidate", "got": cand_art["kind"]}], return_to="platform")
    if cand.get("candidate_id") != "cand-" + digest(cand.get("items") or {})[:12]:
        raise OpFailure("integrity", "候选 ID 与封存清单内容不符", return_to="platform")
    secret = targets.audit_secret_for(ctx.store, ctx.principal, ctx.config["audit_target"])
    spec = ctx.store.task(cand["task"]["task_id"], cand["task"]["version"])
    if spec["status"] != "frozen":
        raise OpFailure("invalid_input", "独立 Audit 只接受已冻结的任务协议版本；请评测负责人先冻结阈值",
                        [{"field": "task.status", "expected": "frozen", "got": spec["status"]}], return_to="bench")
    audit_key = {"candidate_id": cand["candidate_id"], "audit_target": ctx.config["audit_target"],
                 "split": ctx.config["split"], "episodes_per_seed": int(ctx.config["episodes_per_seed"]),
                 "task_version": spec["version"], "task_digest": spec["_digest"]}
    # 只信任由正式审计算子产出的报告（防止伪造同类产物短路独立审计）
    prior = [a for a in ctx.store.artifacts(kind="AuditReport")
             if all(a["summary"].get(k) == v for k, v in audit_key.items())
             and _produced_by(ctx.store, a["artifact_id"], "builtin.audit.evaluate@", role="auditor")]
    if prior:
        ctx.outputs["audit_report"] = prior[0]["artifact_id"]
        ctx.log("该候选在相同审计条件下已有独立报告，按规则不重复执行（同批次一份报告）", report=prior[0]["artifact_id"])
        ctx.metric("control.audit_success_rate", prior[0]["summary"].get("success_rate"))
        return
    pkg = ctx.store.read_json(cand["items"]["controller"]["artifact_id"])
    tpl = get_template(secret["template"])
    errs = compatibility(pkg, robot=tpl.template_id, actuators=list(tpl.actuators), rate_hz=spec["control_rate_hz"],
                         reference_channels=["joint_pos:mcp", "joint_pos:pip"],
                         available_obs_set=spec.get("controller_observation_set", "deployable"))
    if errs:
        raise OpFailure("incompatible", "冻结候选与审计协议不兼容", errs, return_to="mimic")
    from cyberstudio.physics import SensorModel
    sensor = SensorModel(secret["sensor"]["noise_std"], secret["sensor"]["quantization"])
    episodes, _ = _evaluate(ctx, pkg, spec, domain="audit", split=ctx.config["split"], seeds=secret["eval_seeds"],
                            eps=int(ctx.config["episodes_per_seed"]), params=secret["params"], tpl=tpl, sensor=sensor)
    agg = aggregate(episodes)
    summary = {"schema_version": "EvaluationReport.v1", "task_id": spec["task_id"], "task_version": spec["version"],
               "task_status": spec["status"], "task_digest": spec["_digest"], "domain": "audit",
               "split": ctx.config["split"], "controller": f"{pkg['controller_id']}@{pkg['version']}",
               "evidence_kind": tpl.evidence_kind, "n_valid": agg["n_valid"], "n_success": agg["n_success"],
               "n_infra_failures": agg["n_infra_failures"], "success_rate": agg["success_rate"],
               "metrics": {k: v for k, v in agg.items() if k.startswith("mean_")}, "redacted": True,
               "episodes": [], "notes": ["独立 Audit 汇总；逐例明细仅 auditor 可读", f"审计环境承诺 {secret['commitment'][:16]}…"]}
    aid = ctx.put("audit_report", "AuditReport", summary, evidence_kind=tpl.evidence_kind,
                  summary=audit_key | {"success_rate": agg["success_rate"], "n_valid": agg["n_valid"]})
    ctx.put("audit_detail", "AuditDetail", {"episodes": episodes, "eval_seeds": secret["eval_seeds"]},
            evidence_kind=tpl.evidence_kind, visibility="auditor", summary={"sealed": True})
    _record_eval(ctx, summary, aid)
    ctx.metric("control.audit_success_rate", agg["success_rate"])
    ctx.metric("control.audit_mean_rmse_rad", agg.get("mean_rmse_rad"), "rad")


def mock_rehearsal(ctx: OpContext) -> None:
    pkg = ctx.json("controller")
    out = hardware.mock_rehearsal(pkg, faults=ctx.config.get("faults") or {}, seed=ctx.seed)
    ctx.put("mock_log", "MockLog", out, evidence_kind="mock",
            summary={"interface_ok": out["interface_ok"], "status": out["status"]})
    ctx.metric("mock.interface_ok", out["interface_ok"])
