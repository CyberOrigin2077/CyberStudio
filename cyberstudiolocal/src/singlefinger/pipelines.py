"""标准管线与实验规格构造器（也导出为 fixtures/specs/*.json 供 CLI 直接使用）。

两条管线共享：机器人资产与 Twin（ref:twin/<template>）、控制器（ControllerPackage）、Benchmark（TaskSpec）
与实验库。管线 B 只依赖 builtin.* 正式算子，可在禁用全部 R/M 插件时独立运行。
"""
from __future__ import annotations

FIT_PROBES = ["step-mcp-s", "step-pip-s", "chirp-low", "multisine"]


def pipeline_a(*, template: str = "finger-v1", smooth_weight: float = 0.5, episode_seed: int = 0, render: bool = True,
               train_kind: str = "preview_ff", n_train_refs: int = 4, max_nfev: int = 25, eval_suite: bool = True,
               title: str = "") -> dict:
    twin = f"ref:twin/{template}"
    nodes = [
        {"id": "episode", "op": "fixture.human_episode", "config": {"episode_seed": episode_seed}},
        {"id": "interaction", "op": "mock.interaction", "inputs": {"episode": "episode.episode"}},
        {"id": "reference", "op": "mock.retarget", "inputs": {"episode": "episode.episode",
                                                               "interaction": "interaction.interaction"},
         "config": {"smooth_weight": smooth_weight, "robot": template}},
        {"id": "replay", "op": "builtin.reference.replay", "inputs": {"reference": "reference.reference", "twin": twin}},
        {"id": "train", "op": "mock.mimic.train", "inputs": {"twin": twin, "reference": "reference.reference"},
         "config": {"kind": train_kind, "n_train_refs": n_train_refs, "max_nfev": max_nfev}},
        {"id": "execute", "op": "builtin.policy.execute",
         "inputs": {"controller": "train.controller", "reference": "reference.reference", "twin": twin},
         "config": {"domain": "source", "render": render}},
        {"id": "score", "op": "builtin.bench.score", "inputs": {"trajectory": "execute.trajectory"},
         "config": {"task": "T0"}},
        {"id": "register", "op": "builtin.skill.register",
         "inputs": {"evaluation": "score.evaluation", "controller": "train.controller"}},
    ]
    if eval_suite:
        nodes.append({"id": "evaluate", "op": "builtin.bench.evaluate",
                      "inputs": {"controller": "train.controller", "twin": twin},
                      "config": {"task": "T0", "split": "dev", "domain": "source"}})
    return {"schema_version": "RunSpec.v1", "title": title or f"管线 A · 人类经验 → 技能 · {template}",
            "pipeline": "A", "nodes": nodes, "seed": 0, "budget": {},
            "conditions": {"task": "T0", "robot": template}, "tags": {"pipeline": "A", "template": template}}


def pipeline_b(*, template: str = "finger-v1", hidden: str = "hidden/finger-h1", probe_ids: list[str] | None = None,
               fit_params: list[str] | None = None, control_eval: bool = True, max_nfev: int = 80, multistart: int = 2,
               tune_nfev: int = 25, title: str = "", eval_episodes: int | None = None) -> dict:
    twin = f"ref:twin/{template}"
    probe_ids = probe_ids or FIT_PROBES
    nodes = [
        {"id": "probes", "op": "builtin.probe.design", "config": {"set": "library", "probe_ids": probe_ids,
                                                                 "template": template}},
        {"id": "source_obs", "op": "builtin.target.probe", "inputs": {"probes": "probes.probes", "twin": twin},
         "config": {"target": "source"}},
        {"id": "hidden_obs", "op": "builtin.target.probe", "inputs": {"probes": "probes.probes"},
         "config": {"target": hidden}},
        {"id": "compare", "op": "builtin.sysid.compare", "inputs": {"a": "source_obs.observations",
                                                                     "b": "hidden_obs.observations"}},
        {"id": "fit", "op": "builtin.sysid.fit", "inputs": {"twin": twin, "observations": "hidden_obs.observations"},
         "config": {"params": fit_params or ["default"], "max_nfev": max_nfev, "multistart": multistart}},
        {"id": "holdout_probes", "op": "builtin.probe.design", "config": {"set": "holdout", "template": template}},
        {"id": "holdout_obs", "op": "builtin.target.probe", "inputs": {"probes": "holdout_probes.probes"},
         "config": {"target": hidden}},
        {"id": "holdout", "op": "builtin.sysid.holdout",
         "inputs": {"twin_base": twin, "twin_candidate": "fit.twin_candidate", "holdout_obs": "holdout_obs.observations"}},
    ]
    budget = {"hidden_probes": float(len(probe_ids) + 3)}
    if control_eval:
        ev_cfg = {"task": "T0", "split": "dev", "domain": "hidden", "target": hidden}
        if eval_episodes:
            ev_cfg["episodes_per_seed"] = eval_episodes
        nodes += [
            {"id": "ctrl_nominal", "op": "builtin.controller.tune", "inputs": {"twin": twin},
             "config": {"max_nfev": tune_nfev}},
            {"id": "ctrl_fit", "op": "builtin.controller.tune", "inputs": {"twin": "fit.twin_candidate"},
             "config": {"max_nfev": tune_nfev}},
            {"id": "eval_nominal", "op": "builtin.bench.evaluate", "inputs": {"controller": "ctrl_nominal.controller"},
             "config": dict(ev_cfg)},
            {"id": "eval_fit", "op": "builtin.bench.evaluate", "inputs": {"controller": "ctrl_fit.controller"},
             "config": dict(ev_cfg)},
            {"id": "freeze", "op": "builtin.candidate.freeze",
             "inputs": {"twin": "fit.twin_candidate", "controller": "ctrl_fit.controller",
                        "evaluation": "eval_fit.evaluation", "holdout": "holdout.holdout_report"}},
            {"id": "mock", "op": "builtin.mock.rehearsal", "inputs": {"controller": "ctrl_fit.controller"}},
        ]
        budget["hidden_episodes"] = float(2 * 3 * (eval_episodes or 5))
    return {"schema_version": "RunSpec.v1", "title": title or f"管线 B · 探测 → 辨识 → 迁移验证 · {hidden}",
            "pipeline": "B", "nodes": nodes, "seed": 0, "budget": budget,
            "conditions": {"task": "T0", "robot": template, "target": hidden},
            "tags": {"pipeline": "B", "template": template, "target": hidden}}


def holdout_setup(*, template: str = "finger-v1", hidden: str = "hidden/finger-h1") -> dict:
    """为对照实验预先采集一份共享留出观测（各 arm 固定使用同一份，保证配对）。"""
    return {"schema_version": "RunSpec.v1", "title": f"共享留出观测 · {hidden}", "pipeline": "B",
            "nodes": [{"id": "holdout_probes", "op": "builtin.probe.design", "config": {"set": "holdout", "template": template}},
                      {"id": "holdout_obs", "op": "builtin.target.probe", "inputs": {"probes": "holdout_probes.probes"},
                       "config": {"target": hidden}}],
            "seed": 0, "budget": {"hidden_probes": 3.0}, "tags": {"pipeline": "B", "purpose": "holdout-setup"}}


def e15_experiment(holdout_obs_artifact: str, *, template: str = "finger-v1", hidden: str = "hidden/finger-h1",
                   budget_probes: int = 3, seeds: list[int] | None = None, control_eval: bool = False,
                   eval_episodes: int | None = None) -> dict:
    """E15：固定实验 vs 主动实验，同探测预算比较留出预测误差（可选：再比较控制收益）。"""
    twin = f"ref:twin/{template}"
    nodes = [
        {"id": "fit", "op": "builtin.sysid.active_fit", "inputs": {"twin": twin},
         "config": {"target": hidden, "budget_probes": budget_probes, "strategy": "fixed", "multistart": 1}},
        {"id": "holdout", "op": "builtin.sysid.holdout",
         "inputs": {"twin_base": twin, "twin_candidate": "fit.twin_candidate",
                    "holdout_obs": f"artifact:{holdout_obs_artifact}"}},
    ]
    budget = {"hidden_probes": float(budget_probes)}
    metrics = {"model": ["model.holdout_rmse_rad", "model.holdout_improvement"], "control": [],
               "cost": ["cost.hidden_probes"]}
    if control_eval:
        ev = {"task": "T0", "split": "dev", "domain": "hidden", "target": hidden}
        if eval_episodes:          # 仅平台可改评测 episode 数；科研身份请用默认协议口径
            ev["episodes_per_seed"] = eval_episodes
        nodes += [{"id": "ctrl", "op": "builtin.controller.tune", "inputs": {"twin": "fit.twin_candidate"}},
                  {"id": "eval", "op": "builtin.bench.evaluate", "inputs": {"controller": "ctrl.controller"},
                   "config": ev}]
        budget["hidden_episodes"] = float(3 * (eval_episodes or 5))
        metrics["control"] = ["control.success_rate", "control.mean_rmse_rad"]
    base = {"schema_version": "RunSpec.v1", "title": "E15", "pipeline": "B", "nodes": nodes, "seed": 0,
            "budget": budget, "tags": {"pipeline": "B", "experiment": "E15"}}
    return {"schema_version": "ExperimentSpec.v1", "title": f"E15 · 固定实验 vs 主动实验（{budget_probes} 次探测）",
            "kind": "physics", "pdf_refs": ["E15", "A04", "A06"],
            "hypothesis": "同等探测预算下，按信息增益选择激励得到的 Source 在留出激励上的预测误差更低",
            "base": base,
            "arms": [{"name": "fixed", "role": "control", "overrides": {"fit.config.strategy": "fixed"},
                      "description": "预定激励顺序（同一姿态的阶跃与扫频）"},
                     {"name": "active", "role": "treatment", "overrides": {"fit.config.strategy": "dopt"},
                      "description": "D-optimal 逐条选择"}],
            "interventions": ["fit.config.strategy"],
            "fixed": ["task", "scorer", "domain", "robot", "hardware", "budget"],
            "seeds": seeds or [0, 1, 2], "metrics": metrics, "budget": budget,
            "notes": "两组共用同一份留出观测（artifact 固定）；探测噪声各自独立采样"}


def physics_experiment(fitted_twin_artifact: str, *, template: str = "finger-v1", hidden: str = "hidden/finger-h1",
                       seeds: list[int] | None = None, eval_episodes: int | None = None,
                       holdout_obs_artifact: str = "") -> dict:
    """Physics 对照：控制器在名义 Twin vs 辨识 Twin 上整定，比较目标域控制表现（并报告两 Twin 的留出误差）。"""
    twin = f"ref:twin/{template}"
    nodes = [
        {"id": "ctrl", "op": "builtin.controller.tune", "inputs": {"twin": twin}},
        {"id": "eval", "op": "builtin.bench.evaluate", "inputs": {"controller": "ctrl.controller"},
         "config": {"task": "T0", "split": "dev", "domain": "hidden", "target": hidden}
         | ({"episodes_per_seed": eval_episodes} if eval_episodes else {})},
    ]
    metrics = {"model": [], "control": ["control.success_rate", "control.mean_rmse_rad", "control.mean_lag_ms"],
               "cost": ["cost.hidden_episodes"]}
    if holdout_obs_artifact:
        nodes.append({"id": "holdout", "op": "builtin.sysid.holdout",
                      "inputs": {"twin_base": f"ref:twin/{template}", "twin_candidate": twin,
                                 "holdout_obs": f"artifact:{holdout_obs_artifact}"}})
        metrics["model"] = ["model.holdout_rmse_rad"]
    base = {"schema_version": "RunSpec.v1", "title": "Physics", "pipeline": "B", "nodes": nodes, "seed": 0,
            "budget": {"hidden_episodes": float(3 * (eval_episodes or 5))}, "tags": {"pipeline": "B", "experiment": "physics"}}
    overrides_fit = {"ctrl.inputs.twin": f"artifact:{fitted_twin_artifact}"}
    if holdout_obs_artifact:
        overrides_fit["holdout.inputs.twin_candidate"] = f"artifact:{fitted_twin_artifact}"
    return {"schema_version": "ExperimentSpec.v1", "title": "Physics · 名义 Twin vs 辨识 Twin（控制器整定来源）",
            "kind": "physics", "pdf_refs": ["E15", "A05", "S01"],
            "hypothesis": "在辨识后的 Twin 上整定的控制器，在隐藏目标上的跟踪表现优于在名义 Twin 上整定的控制器",
            "base": base,
            "arms": [{"name": "nominal_twin", "role": "control", "overrides": {}},
                     {"name": "fitted_twin", "role": "treatment", "overrides": overrides_fit}],
            "interventions": list(overrides_fit), "fixed": ["task", "scorer", "domain", "eval_seeds", "robot",
                                                            "hardware", "budget"],
            "seeds": seeds or [0], "metrics": metrics, "budget": base["budget"]}


def robustness_experiment(controller_artifact: str, *, dimension: str = "dynamics", hidden: str = "hidden/finger-h1",
                          perturbed: str = "hidden/finger-h1-perturbed", seeds: list[int] | None = None) -> dict:
    """Robustness：同一冻结控制器，比较名义隐藏目标 vs 动力学扰动目标（dimension=dynamics），
    或已见参考族 vs 未见参考族（dimension=reference）。控制器、协议与评测种子固定。"""
    node = {"id": "eval", "op": "builtin.bench.evaluate", "inputs": {"controller": f"artifact:{controller_artifact}"},
            "config": {"task": "T0", "split": "dev", "domain": "hidden", "target": hidden}}
    if dimension == "dynamics":
        arms = [{"name": "nominal_dynamics", "role": "control", "overrides": {}},
                {"name": "perturbed_dynamics", "overrides": {"eval.config.target": perturbed}}]
        interventions = ["eval.config.target"]
        fixed = ["task", "scorer", "eval_seeds", "robot", "hardware", "budget"]
    elif dimension == "reference":
        arms = [{"name": "seen_reference", "role": "control", "overrides": {}},
                {"name": "unseen_reference", "overrides": {"eval.config.split": "heldout_unseen"}}]
        interventions = ["eval.config.split"]
        fixed = ["task", "scorer", "domain", "eval_seeds", "robot", "hardware", "budget"]
    else:
        raise ValueError("dimension 需为 dynamics 或 reference")
    base = {"schema_version": "RunSpec.v1", "title": "Robustness", "pipeline": "B", "nodes": [node], "seed": 0,
            "budget": {"hidden_episodes": 15.0}, "tags": {"pipeline": "B", "experiment": f"robustness-{dimension}"}}
    return {"schema_version": "ExperimentSpec.v1", "title": f"Robustness · {dimension} · 同一冻结控制器",
            "kind": "robustness", "pdf_refs": ["E13", "M09", "S04"],
            "hypothesis": "冻结控制器在扰动/未见条件下的成功率与跟踪误差退化幅度（零退化或退化都是有效结论）",
            "base": base, "arms": arms, "interventions": interventions, "fixed": fixed, "seeds": seeds or [0],
            "metrics": {"model": [], "control": ["control.success_rate", "control.mean_rmse_rad", "control.mean_lag_ms"],
                        "cost": ["cost.hidden_episodes"]},
            "budget": base["budget"]}
