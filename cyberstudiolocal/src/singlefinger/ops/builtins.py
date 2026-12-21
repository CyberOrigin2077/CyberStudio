"""19 个内置实现的清单：输入输出、可调配置（类型/范围/默认/阶段/影响/负责人）、能力、阶段与证据类型。

改了算法，要在这里升用到它的实现的版本号，并记进 tests/unit/builtin_contents.json（漏了测试会提示）。
"""
from __future__ import annotations

from cyberstudio.ops.manifest import builtin, param as _p

from . import skill, sysid

# 每一组自己的内容：函数所在的模块，加上它一路引用到的（核心构建的除外）。tests/unit/test_versions.py 核对没有漏
_SKILL = (*(f"singlefinger/{x}.py" for x in ("__init__", "bench", "ops/__init__", "ops/skill", "physics/__init__",
                                             "physics/analytic", "physics/finger", "physics/render")),
          "bench.py", "targets.py", *(f"physics/{x}.py" for x in ("__init__", "controllers", "engine", "probes")),
          *(f"sysid/{x}.py" for x in ("__init__", "compare", "fit")))
_SYSID = (*_SKILL, *(f"singlefinger/{x}.py" for x in ("hardware", "ops/sysid", "physics/probes")), "sysid/active.py")
MODULES = {"skill": _SKILL, "sysid": _SYSID}
BUILTINS: list[dict] = []


def _m(*args, module="sysid", **kw):
    return builtin(*args, modules=MODULES[module], **kw)


_reg = BUILTINS.append


# ------------------------------------------------------------------ 管线 A
_reg(_m("fixture.human_episode", "0.1.1", "data", skill.human_episode, "data", {}, {"episode": "HumanEpisode"},
        config={"episode_seed": _p("integer", 0, range=(0, 10_000), stage="data", impact=["reference"]),
                "duration_s": _p("number", 4.0, range=(2.0, 10.0), unit="s", stage="data"),
                "curl_cycles": _p("number", 2.0, range=(0.5, 4.0), stage="data"),
                "tactile_available": _p("integer", 12, range=(0, 22), stage="data",
                                        desc="可用触觉通道数（其余标缺测）")},
        caps=["data"], evidence="fixture", module="skill",
        changelog="合成食指屈伸 Episode：30 Hz 手部关节角（含遮挡缺帧）+ 100 Hz 22 通道触觉（后半缺测）",
        limits=["合成数据，仅验证接口；不可用于人类数据增益结论（E10/E11）"],
        pending=[{"field": "HumanEpisode.tracks", "owner": "数据团队",
                  "question": "真实 Ego 数据的时间基准、坐标系与物体位姿来源"}]))
_reg(_m("mock.interaction", "0.1.1", "retarget", skill.interaction, "interaction", {"episode": "HumanEpisode"},
        {"interaction": "InteractionSpec"},
        config={"contact_threshold": _p("number", 0.35, range=(0.05, 0.95), stage="interaction",
                                        impact=["reference"])},
        caps=["infer"], module="skill", changelog="按触觉均值阈值切分接触阶段（占位）"))
_reg(_m("mock.retarget", "0.1.1", "retarget", skill.retarget, "reference",
        {"episode": "HumanEpisode", "interaction": "InteractionSpec"}, {"reference": "RobotReference"},
        optional=["interaction"],
        config={"smooth_weight": _p("number", 0.5, range=(0, 1), stage="generate_reference",
                                    impact=["reference", "execute", "evaluation"], owner="retarget"),
                "joint_scale": _p("number", 1.0, range=(0.5, 1.5), stage="generate_reference",
                                  impact=["reference", "execute", "evaluation"], owner="retarget"),
                "include_contact": _p("boolean", False, stage="generate_reference", impact=["reference"]),
                "robot": _p("enum", "finger-v1", choices=("finger-v1", "fixture-linear-v1"), stage="generate_reference")},
        caps=["generate"], module="skill",
        changelog="关节角比例映射 + 一阶低通 + 缺帧插补 + 限位裁剪；占位，等待 Retarget 团队候选版本",
        pending=[{"field": "RobotReference.channels", "owner": "Retarget 负责人",
                  "question": "求解器/专用策略/混合？输出模态（关节/指尖/接触/物体/示范）与单位"}]))
_reg(_m("builtin.reference.replay", "1.0.1", "platform", skill.reference_replay, "reference_check",
        {"reference": "RobotReference", "twin": "TwinSpec"}, {"replay": "ReplayReport", "transitions": "RobotTransition"},
        config={"max_err_rad": _p("number", 0.15, range=(0.01, 1.0), unit="rad", stage="reference_check",
                                  tunable_by=("platform",))},
        caps=["execute"], module="skill", changelog="伺服直接回放判断参考物理可行性；保存实际仿真转移"))
_reg(_m("mock.mimic.train", "0.1.1", "mimic", skill.mimic_train, "train", {"twin": "TwinSpec", "reference": "RobotReference"},
        {"controller": "ControllerPackage"}, optional=["reference"],
        config={"kind": _p("enum", "preview_ff", choices=("preview_ff", "servo"), stage="train", impact=["execute"]),
                "n_train_refs": _p("integer", 4, range=(1, 20), stage="train", impact=["execute"]),
                "max_nfev": _p("integer", 25, range=(5, 200), stage="train", impact=["execute"],
                               desc="整定优化的函数评估上限（算力预算）"),
                "include_reference": _p("boolean", True, stage="train", impact=["execute"])},
        caps=["train", "export"], module="skill",
        changelog="在 Source Twin 上整定预瞄前馈控制器（真实数值优化，非 SuperMimic/PPO）",
        limits=["占位训练：用于打通训练→导出→执行→评测链路", "PPO 与 MBRL 的独立对照需 Mimic 团队接入"],
        pending=[{"field": "ControllerPackage", "owner": "Mimic 负责人",
                  "question": "通用 tracking controller 的观测/动作、历史窗、频率、归一化与导出格式"}]))
_reg(_m("builtin.policy.execute", "1.0.1", "platform", skill.execute, "execute",
        {"controller": "ControllerPackage", "reference": "RobotReference", "twin": "TwinSpec"},
        {"trajectory": "Trajectory", "transitions": "RobotTransition", "frames": "RenderFrames"},
        optional=["twin"],
        config={"domain": _p("enum", "source", choices=("source", "hidden"), stage="execute", tunable_by=("researcher", "platform")),
                "target": _p("string", "hidden/finger-h1", stage="execute"),
                "render": _p("boolean", True, stage="execute")},
        caps=["execute"], deterministic=True, module="skill",
        changelog="执行前做兼容性检查（动作维度/频率/通道/观测集），Source 域保存实际转移与渲染帧"))
_reg(_m("builtin.bench.score", "1.0.1", "bench", skill.score, "evaluate", {"trajectory": "Trajectory"},
        {"evaluation": "EvaluationReport"},
        config={"task": _p("string", "T0", stage="evaluate", tunable_by=("platform",)),
                "task_version": _p("integer", None, stage="evaluate", tunable_by=("platform",))},
        caps=["evaluate"], module="skill"))
_reg(_m("builtin.skill.register", "1.0.1", "platform", skill.skill_register, "report",
        {"evaluation": "EvaluationReport", "controller": "ControllerPackage"}, {"record": "SkillPackage|FailureReport"},
        config={"min_success_rate": _p("number", 1.0, range=(0, 1), stage="report", tunable_by=("platform",))},
        caps=["report"], module="skill"))

# ------------------------------------------------------------------ 管线 B / 共享
_reg(_m("builtin.controller.tune", "1.0.1", "platform", skill.mimic_train, "train",
        {"twin": "TwinSpec"}, {"controller": "ControllerPackage"},
        config={"kind": _p("enum", "preview_ff", choices=("preview_ff", "servo"), stage="train", impact=["execute"]),
                "n_train_refs": _p("integer", 4, range=(1, 20), stage="train", impact=["execute"]),
                "max_nfev": _p("integer", 25, range=(5, 200), stage="train", impact=["execute"]),
                "include_reference": _p("boolean", False, stage="train")},
        caps=["train", "export"], module="skill",
        changelog="平台基础控制器整定（管线 B 用于“模型改善 → 控制改善”检验，不依赖 Mimic 插件）"))
_reg(_m("builtin.probe.design", "1.0.1", "platform", sysid.probe_design, "probe_design", {},
        {"probes": "ProbeSet"},
        config={"set": _p("enum", "library", choices=("library", "holdout", "custom"), stage="probe_design"),
                "probe_ids": _p("array", [], stage="probe_design", impact=["probe", "fit"]),
                "custom": _p("array", [], stage="probe_design", impact=["probe", "fit"]),
                "template": _p("enum", "finger-v1", choices=("finger-v1", "fixture-linear-v1"), stage="probe_design")},
        caps=["generate"]))
_reg(_m("builtin.target.probe", "1.0.1", "platform", sysid.target_probe, "probe",
        {"probes": "ProbeSet", "twin": "TwinSpec"}, {"observations": "ObservationSet"}, optional=["twin"],
        config={"target": _p("string", "source", stage="probe"),
                "max_probes": _p("integer", None, range=(1, 50), stage="probe")},
        caps=["probe"], deterministic=False,
        changelog="Source：完整观测；Hidden：只返回关节编码器读数，每条探测扣预算"))
_reg(_m("builtin.sysid.compare", "1.0.1", "platform", sysid.sysid_compare, "diagnose",
        {"a": "ObservationSet", "b": "ObservationSet"}, {"comparison": "ResponseComparison", "residuals": "Residuals"},
        caps=["evaluate"]))
_reg(_m("builtin.sysid.fit", "1.0.1", "platform", sysid.sysid_fit, "fit",
        {"twin": "TwinSpec", "observations": "ObservationSet"}, {"twin_candidate": "TwinSpec", "fit_report": "FitReport"},
        config={"params": _p("array", ["default"], stage="fit", impact=["twin", "holdout", "train", "execute"],
                             desc="拟合白名单；default=模板声明的 fit_default 参数"),
                "multistart": _p("integer", 2, range=(1, 8), stage="fit"),
                "max_nfev": _p("integer", 80, range=(10, 400), stage="fit")},
        caps=["fit"], changelog="归一化有界 TRF + 连续时延 + 可辨识性诊断"))
_reg(_m("builtin.sysid.active_fit", "1.0.1", "platform", sysid.active_fit, "fit", {"twin": "TwinSpec"},
        {"twin_candidate": "TwinSpec", "fit_report": "FitReport", "probes": "ProbeSet", "observations": "ObservationSet"},
        config={"target": _p("string", "hidden/finger-h1", stage="probe"),
                "budget_probes": _p("integer", 4, range=(1, 20), stage="probe", impact=["fit"]),
                "strategy": _p("enum", "dopt", choices=("dopt", "fixed"), stage="probe", impact=["fit"],
                               desc="dopt=按信息增益逐条选择；fixed=按 fixed_schedule 预定顺序"),
                "fixed_schedule": _p("array", ["step-mcp-s", "step-pip-s", "chirp-low", "multisine", "prbs",
                                               "chirp-high", "ramp-slow", "step-both-l"], stage="probe"),
                "params": _p("array", ["default"], stage="fit"),
                "multistart": _p("integer", 2, range=(1, 8), stage="fit"),
                "max_nfev": _p("integer", 80, range=(10, 400), stage="fit")},
        caps=["probe", "fit"], deterministic=False, changelog="D-optimal 主动探测基线（E15 对照组工具）"))
_reg(_m("builtin.sysid.holdout", "1.0.1", "platform", sysid.holdout, "validate",
        {"twin_base": "TwinSpec", "twin_candidate": "TwinSpec", "holdout_obs": "ObservationSet"},
        {"holdout_report": "HoldoutReport"}, caps=["evaluate"]))
_reg(_m("builtin.bench.evaluate", "1.0.1", "bench", sysid.bench_evaluate, "evaluate",
        {"controller": "ControllerPackage", "twin": "TwinSpec"}, {"evaluation": "EvaluationReport",
                                                                  "trajectories": "TrajectoryBundle"},
        optional=["twin"],
        config={"task": _p("string", "T0", stage="evaluate", tunable_by=("platform",)),
                "task_version": _p("integer", None, stage="evaluate", tunable_by=("platform",)),
                "split": _p("enum", "dev", choices=("train", "dev", "heldout_unseen"), stage="evaluate"),
                "domain": _p("enum", "source", choices=("source", "hidden"), stage="evaluate"),
                "target": _p("string", "hidden/finger-h1", stage="evaluate"),
                "seeds": _p("array", [], stage="evaluate", tunable_by=("platform",)),
                "episodes_per_seed": _p("integer", None, range=(1, 50), stage="evaluate", tunable_by=("platform",))},
        caps=["evaluate"], deterministic=True))
_reg(_m("builtin.candidate.freeze", "1.0.1", "platform", sysid.freeze, "freeze",
        {"twin": "TwinSpec", "controller": "ControllerPackage", "evaluation": "EvaluationReport",
         "holdout": "HoldoutReport"}, {"candidate": "FreezeManifest"}, optional=["evaluation", "holdout", "twin"],
        config={"task": _p("string", "T0", stage="freeze", tunable_by=("platform",))}, caps=["report"]))
_reg(_m("builtin.audit.evaluate", "1.0.1", "bench", sysid.audit_evaluate, "audit", {"candidate": "FreezeManifest"},
        {"audit_report": "AuditReport", "audit_detail": "AuditDetail"},
        config={"audit_target": _p("string", "audit/finger-a1", stage="audit", tunable_by=("auditor",)),
                "split": _p("enum", "dev", choices=("dev", "heldout_unseen"), stage="audit", tunable_by=("auditor",)),
                "episodes_per_seed": _p("integer", 5, range=(1, 50), stage="audit", tunable_by=("auditor",))},
        caps=["evaluate"], changelog="独立保留环境；只受理冻结候选与已冻结协议；对科研端只给汇总"))
_reg(_m("builtin.mock.rehearsal", "1.0.1", "platform", sysid.mock_rehearsal, "mock", {"controller": "ControllerPackage"},
        {"mock_log": "MockLog"}, config={"faults": _p("object", {}, stage="mock")}, caps=["execute"], evidence="mock"))
