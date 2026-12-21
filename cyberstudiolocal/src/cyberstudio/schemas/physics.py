"""数字孪生、探测、目标能力、任务协议与评测报告。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from .core import EvidenceKind, PendingItem, Strict


class ParamSpec(Strict):
    name: str
    unit: str
    nominal: float
    range: list[float]                 # 机械先验范围
    scale: Literal["log", "linear"] = "log"
    fit_default: bool = False          # 默认是否进入拟合白名单
    group: str = ""
    description: str = ""
    owner: str = "mech"

    @model_validator(mode="after")
    def _r(self):
        lo, hi = self.range
        if not lo <= self.nominal <= hi:
            raise ValueError(f"{self.name}: nominal {self.nominal} 不在先验范围 {self.range}")
        if self.scale == "log" and lo <= 0:
            raise ValueError(f"{self.name}: log 尺度要求下界 > 0")
        return self


class TwinSpec(Strict):
    schema_version: Literal["TwinSpec.v1"] = "TwinSpec.v1"
    template: str                      # finger-v1 | fixture-linear-v1
    label: str
    params: dict[str, float]
    parent: str | None = None          # 父 Twin 产物 ID
    origin: Literal["nominal", "fit", "manual", "hidden"] = "nominal"
    fit_summary: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    pending: list[PendingItem] = Field(default_factory=list)


class ProbeSpec(Strict):
    schema_version: Literal["ProbeSpec.v1"] = "ProbeSpec.v1"
    probe_id: str
    kind: Literal["step", "chirp", "multisine", "prbs", "ramp", "hold"]
    channels: list[str]
    q0: dict[str, float]
    params: dict[str, Any] = Field(default_factory=dict)
    duration_s: float
    settle_s: float = 0.5
    rate_hz: float = 100.0
    seed: int = 0
    purpose: Literal["fit", "holdout", "explore"] = "fit"


class ChannelSpec(Strict):
    name: str
    units: str
    rate_hz: float
    range: list[float] | None = None
    max_rate: float | None = None      # 指令最大变化率（单位/秒）
    resolution: float | None = None


class TargetCapabilities(Strict):
    schema_version: Literal["TargetCapabilities.v1"] = "TargetCapabilities.v1"
    target_id: str
    role: Literal["source", "hidden", "audit", "mock", "real"]
    status: Literal["available", "unavailable", "sealed"]
    template: str
    commands: list[ChannelSpec]
    observations: list[ChannelSpec]
    privileged_observations: list[str] = Field(default_factory=list)
    max_probe_s: float = 10.0
    budget_resources: list[str] = Field(default_factory=list)
    commitment: str = ""               # 隐藏参数承诺摘要（创建时公开，事后可核对未被改动）
    evidence_kind: EvidenceKind
    notes: str = ""


class Threshold(Strict):
    metric: str
    op: Literal["<", "<=", ">", ">=", "=="]
    value: float
    unit: str = ""
    note: str = ""


class SplitSpec(Strict):
    """鲁棒性评测维度：未见参考、物体泛化、动力学扰动、零样本真机、少量适配。"""

    name: str
    dimension: Literal["reference", "object", "dynamics", "domain", "adaptation"]
    description: str
    status: Literal["available", "reserved"] = "reserved"
    config: dict[str, Any] = Field(default_factory=dict)


class TaskSpec(Strict):
    schema_version: Literal["TaskSpec.v1"] = "TaskSpec.v1"
    task_id: str
    version: int
    title: str
    en: str
    tier: Literal["main", "advanced", "challenge"]
    status: Literal["draft", "frozen"] = "draft"
    robot: str
    purpose: str
    init_conditions: str
    pass_rule: str
    thresholds: list[Threshold] = Field(default_factory=list)
    scoring_window_s: list[float] = Field(default_factory=list)
    duration_s: float = 0.0
    control_rate_hz: float = 100.0
    controller_observation_set: Literal["deployable", "privileged"] = "deployable"
    scorer_observations: list[str] = Field(default_factory=list)
    privileged_in_sim_only: list[str] = Field(default_factory=list)
    splits: list[SplitSpec] = Field(default_factory=list)
    eval_seeds: list[int] = Field(default_factory=list)
    episodes_per_seed: int = 0
    runnable: bool = False
    blocked_by: list[str] = Field(default_factory=list)
    failure_evidence: str = ""
    diagnostics: str = ""
    owner: str = ""
    frozen_at: str = ""
    frozen_by: str = ""
    pending: list[PendingItem] = Field(default_factory=list)


class EpisodeResult(Strict):
    pair_key: str
    seed: int
    episode: int
    result: Literal["success", "failure", "infra_failure"]
    terminal_reason: str
    metrics: dict[str, float | None] = Field(default_factory=dict)
    failure_windows: list[list[Any]] = Field(default_factory=list)   # [t0, t1, reason]
    trajectory_artifact: str = ""


class SampleRule(Strict):
    """这份评测的样本怎么算、结论能说到哪。由评测协议写明，平台照着标出来；不另设统一的门槛，样本少也可以下有限范围的描述性结论。"""
    sample: str = ""                   # 一个样本是什么，写成接在数目后面的短语：“个回合”“个 1 秒片段”“次捏合”
    enough: int = 0                    # 至少多少个样本才算统计上的支持，不够的是描述性的。0：协议没有要求


class ReportStatistics(SampleRule):
    independent: bool = True           # 样本之间独立吗；不独立的，区间只说明这份数据里的波动
    scope: str = ""                    # 结论的适用范围：哪份数据、什么条件
    by_metric: dict[str, SampleRule] = Field(default_factory=dict)      # 个别指标（回合指标的名字）的样本另算


class EvaluationReport(Strict):
    schema_version: Literal["EvaluationReport.v1"] = "EvaluationReport.v1"
    task_id: str
    task_version: int
    task_status: Literal["draft", "frozen"]
    task_digest: str
    domain: str
    split: str
    target: str = ""                    # 隐藏域时为具体目标（例如 hidden/finger-h1-perturbed）
    controller: str
    twin: str = ""
    evidence_kind: EvidenceKind
    n_valid: int
    n_success: int
    n_infra_failures: int = 0
    success_rate: float | None          # n_valid==0 时为 None（未评测）
    metrics: dict[str, float | None] = Field(default_factory=dict)
    eval_seeds: list[int] = Field(default_factory=list)
    episodes_per_seed: int = 0
    episodes: list[EpisodeResult] = Field(default_factory=list)
    redacted: bool = False              # Audit 汇总报告不含逐例明细
    statistics: ReportStatistics | None = None
    notes: list[str] = Field(default_factory=list)
