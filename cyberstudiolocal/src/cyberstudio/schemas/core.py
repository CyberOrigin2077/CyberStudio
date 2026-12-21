"""平台契约：产物信封、事件、运行规格、算法清单、实验规格。

所有对象都带 schema_version；语义不兼容时升级主版本（.v2）并提供显式转换。
未定案字段放进 `pending`（负责人 + 待确认点），而不是猜测默认值。
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..assets import SEMVER_RE

# fixture、mock 是测试用的替身。其余按数据从哪来：human 是真人数据（H），与由它估计、重定向出来的东西，没有在仿真或真机上执行过；
# sim 是仿真里执行得到的（V）；real 是真机上执行得到的（R）。一份报告用到哪几种来源，沿血缘看（Store.sources）
EvidenceKind = Literal["fixture", "mock", "sim", "human", "real"]
Visibility = Literal["public", "auditor", "platform"]
RunStatus = Literal["submitted", "running", "succeeded", "failed", "cancelled"]
RunMode = Literal["full", "partial", "replay"]

EVIDENCE_RANK = {"fixture": 0, "mock": 1, "sim": 2, "human": 3, "real": 4}      # 一次运行、一个节点的取最弱的


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class PendingItem(Strict):
    """尚未定案的字段：记录负责人与待确认点，而不是给出臆测值。"""

    field: str
    owner: str
    question: str
    status: Literal["open", "resolved"] = "open"


# ---------------------------------------------------------------- artifacts / events


class Provenance(Strict):
    algorithm: str = ""            # algorithm_id@version
    code_digest: str = ""          # 实现自己的内容
    core_build: str = ""           # 核心构建：在平台进程里执行的才有（ops.core_build）
    adapter: str = ""              # 怎么执行的：builtin、python（都在平台进程里）、cmd（本机子进程）、cmd-remote（远程主机）
    runtime_digest: str = ""       # 子进程实现用的执行环境的登记（ops.jobenv.runtime_env_digest），不含密钥的值
    env_lock: str = ""             # 平台进程的环境
    config_digest: str = ""
    input_digests: dict[str, str] = Field(default_factory=dict)
    seed: int | None = None
    evidence_kind: EvidenceKind = "fixture"
    fixture_lineage: bool = False  # 祖先中含 fixture 输入（例如合成 Episode）
    principal: str = ""
    extra: dict[str, Any] = Field(default_factory=dict)      # 内容提供方自己的来源信息：平台只保存，不解释


class ArtifactEnvelope(Strict):
    schema_version: Literal["Artifact.v1"] = "Artifact.v1"
    artifact_id: str
    kind: str
    content_schema: str = ""       # 内容自身的 schema_version，如 RobotReference.v1
    run_id: str
    attempt: int
    node: str
    output_name: str
    parent_ids: list[str] = Field(default_factory=list)
    uri: str
    sha256: str
    byte_length: int
    media_type: str
    evidence_kind: EvidenceKind
    visibility: Visibility = "public"
    provenance: Provenance
    created_at: str


EVENT_TYPES = (
    "run.submitted", "run.duplicate", "run.cancel_requested", "run.finished",
    "attempt.started", "attempt.interrupted", "attempt.finished",
    "node.started", "node.progress", "node.cache_hit", "node.resumed", "node.skipped",
    "node.succeeded", "node.failed", "artifact.created",
    "budget.debit", "budget.rejected", "access.denied", "train.started", "train.finished",
    "probe.executed", "log",
    "job.launched", "job.attached", "job.gpu", "job.killed",
    "job.preparing", "job.stop_unconfirmed", "attempt.lost", "attempt.late_result",       # 失联与恢复（M1-3）
)
# 这些前缀的事件说的是运行、作业、预算的真实状态，只由平台写；适配器发来的改记为 log（ops/common.py 的 adapter_event）
PLATFORM_EVENT_PREFIXES = ("run.", "attempt.", "node.", "artifact.", "budget.", "access.", "job.")
EVENT_EXT_RE = re.compile(r"^[a-z][a-z0-9_\-]*(\.[a-z0-9_\-]+)+$")


def event_type_ok(type_: str) -> bool:
    """平台的事件类型，或者带命名空间的扩展类型（例如 sim2sim.imported）。"""
    return type_ in EVENT_TYPES or (bool(EVENT_EXT_RE.match(type_)) and not type_.startswith(PLATFORM_EVENT_PREFIXES))


class RunEvent(Strict):
    schema_version: Literal["RunEvent.v1"] = "RunEvent.v1"
    event_id: str
    run_id: str
    attempt: int
    seq: int
    node: str = ""
    timestamp: str
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("type")
    @classmethod
    def _type(cls, v: str):
        if not event_type_ok(v):
            raise ValueError(f"不认识的事件类型 {v!r}：扩展类型要带命名空间（例如 sim2sim.imported），"
                             f"{'、'.join(PLATFORM_EVENT_PREFIXES)} 开头的只由平台定义")
        return v


class FailureInfo(Strict):
    category: Literal[
        "invalid_input", "incompatible", "budget_exhausted", "denied", "op_error",
        "interrupted", "cancelled", "integrity", "task_failure", "unavailable",
    ]
    message: str
    node: str = ""
    fields: list[dict[str, Any]] = Field(default_factory=list)  # 字段级差异 / 越界
    return_to: str = ""            # 应交回哪个团队


class RunResult(Strict):
    schema_version: Literal["RunResult.v1"] = "RunResult.v1"
    run_id: str
    status: RunStatus
    attempt: int
    outputs: dict[str, str] = Field(default_factory=dict)          # "node.output" -> artifact_id
    metrics: dict[str, Any] = Field(default_factory=dict)          # model.* / control.* / cost.*
    metric_units: dict[str, str] = Field(default_factory=dict)
    metric_evidence: dict[str, dict[str, Any]] = Field(default_factory=dict)   # 指标 -> {kind, fixture_lineage, algorithm}
    evidence_kind: EvidenceKind | None = None                      # 全部产物里最弱的证据类型
    evidence_kinds: list[EvidenceKind] = Field(default_factory=list)
    cost: dict[str, float] = Field(default_factory=dict)           # 实际消耗
    failure: FailureInfo | None = None
    train_calls: int = 0


# ---------------------------------------------------------------- algorithm manifests

ALGO_ID_RE = re.compile(r"^[a-z][a-z0-9_\-]*(\.[a-z0-9_\-]+)+$")
NAMESPACES = ("builtin", "fixture", "mock", "ext", "research")


class ConfigParam(Strict):
    type: Literal["number", "integer", "string", "boolean", "enum", "array", "object"]
    range: list[float] | None = None
    choices: list[Any] | None = None
    default: Any = None
    unit: str = ""
    stage: str = ""
    impact: list[str] = Field(default_factory=list)
    owner: str = ""
    description: str = ""
    tunable_by: list[str] = Field(default_factory=lambda: ["researcher", "owner", "platform"])

    @model_validator(mode="after")
    def _check(self):
        if self.range is not None and (len(self.range) != 2 or self.range[0] > self.range[1]):
            raise ValueError("range 必须是 [lo, hi] 且 lo<=hi")
        if self.type == "enum" and not self.choices:
            raise ValueError("enum 参数必须给出 choices")
        return self


Capability = Literal["generate", "train", "infer", "export", "execute", "probe", "fit", "evaluate", "report", "data"]

# 能力标识：<阶段>/<能力>，阶段取 R2S / S2S / S2R 三段之一，或跨段共用的 shared。同一能力可以有多个实现（算法）。
CAPABILITY_RE = re.compile(r"^(r2s|s2s|s2r|shared)(/[a-z0-9][a-z0-9\-]*)+$")
RUNTIME_ENV_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]*$")


class RuntimeSpec(Strict):
    """算法在哪里、用哪个解释器环境执行。

    env：执行环境的名字，由平台在本机登记到具体的解释器（`cyber --as platform runtime set`），清单本身不含机器相关的路径；
    空表示用平台自己的解释器。location 目前只有 local，远程主机与外部服务留作后续扩展。"""
    env: str = ""
    location: Literal["local"] = "local"

    @field_validator("env")
    @classmethod
    def _env(cls, v: str):
        if v and not RUNTIME_ENV_RE.match(v):
            raise ValueError("runtime.env 只能含小写字母、数字、- _")
        return v


class AlgorithmManifest(Strict):
    schema_version: Literal["AlgorithmManifest.v1"] = "AlgorithmManifest.v1"
    algorithm_id: str
    version: str
    revision: str = ""
    owner: str
    entrypoint: str                     # "module:function"（Python）或 "cmd:<命令行>"（子进程适配器）
    inputs: dict[str, str] = Field(default_factory=dict)     # 名称 -> 产物类型
    outputs: dict[str, str] = Field(default_factory=dict)
    optional_inputs: list[str] = Field(default_factory=list)
    capabilities: list[Capability] = Field(default_factory=list)
    capability: str = ""                # 能力标识（如 s2s/policy-evaluation）：这个算法是哪项能力的一个实现；空表示尚未归类
    runtime: RuntimeSpec = Field(default_factory=RuntimeSpec)
    stage: str = ""
    supports: dict[str, list[str]] = Field(default_factory=dict)
    config: dict[str, ConfigParam] = Field(default_factory=dict)
    deterministic: bool = True
    evidence_kind: EvidenceKind | None = None
    environment_lock: str = ""
    code_paths: list[str] = Field(default_factory=list)
    changelog: str = ""
    known_limits: list[str] = Field(default_factory=list)
    pending: list[PendingItem] = Field(default_factory=list)
    timeout_s: float = 3600.0

    @field_validator("inputs", "outputs", mode="before")
    @classmethod
    def _list_to_dict(cls, v):
        # 兼容 HTML 草案中的列表写法：["HumanEpisode.v1"] -> {"humanepisode": "HumanEpisode"}
        if isinstance(v, list):
            out = {}
            for item in v:
                kind = str(item).split(".v")[0]
                out[kind.lower()] = kind
            return out
        return v

    @field_validator("algorithm_id")
    @classmethod
    def _aid(cls, v: str):
        if not ALGO_ID_RE.match(v):
            raise ValueError("algorithm_id 需形如 <namespace>.<name>，小写字母/数字/._-")
        if v.split(".")[0] not in NAMESPACES:
            raise ValueError(f"命名空间必须是 {NAMESPACES} 之一")
        return v

    @field_validator("version")
    @classmethod
    def _ver(cls, v: str):
        if not SEMVER_RE.fullmatch(v):
            raise ValueError("version 需为语义化版本（SemVer 2.0），如 0.1.0、1.0.0-rc.1")
        return v

    @field_validator("capability")
    @classmethod
    def _cap(cls, v: str):
        if v and not CAPABILITY_RE.match(v):
            raise ValueError("capability 需形如 <r2s|s2s|s2r|shared>/<能力>，小写字母、数字、-")
        return v

    @property
    def namespace(self) -> str:
        return self.algorithm_id.split(".")[0]

    @property
    def ref(self) -> str:
        return f"{self.algorithm_id}@{self.version}"


# ---------------------------------------------------------------- run / experiment specs


class NodeSpec(Strict):
    id: str
    op: str                                   # algorithm_id 或 algorithm_id@version
    inputs: dict[str, str] = Field(default_factory=dict)   # "node.output" | "artifact:<id>" | "ref:<name>"
    config: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, float] = Field(default_factory=dict)
    cache: Literal["auto", "off", "reuse"] = "auto"

    @field_validator("id")
    @classmethod
    def _nid(cls, v):
        if not re.match(r"^[a-z][a-z0-9_]*$", v):
            raise ValueError("节点 id 需为小写标识符")
        return v


class RunSpec(Strict):
    schema_version: Literal["RunSpec.v1"] = "RunSpec.v1"
    title: str = ""
    pipeline: str = ""
    nodes: list[NodeSpec]
    seed: int = 0
    budget: dict[str, float] = Field(default_factory=dict)
    conditions: dict[str, Any] = Field(default_factory=dict)  # 声明的固定条件（任务、评分、域、硬件…）
    tags: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _unique(self):
        ids = [n.id for n in self.nodes]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            raise ValueError(f"节点 id 重复: {sorted(dup)}")
        return self

    def node(self, nid: str) -> NodeSpec:
        for n in self.nodes:
            if n.id == nid:
                return n
        raise KeyError(nid)


class Arm(Strict):
    name: str
    role: Literal["control", "treatment"] = "treatment"
    overrides: dict[str, Any] = Field(default_factory=dict)  # "<node>.config.<key>" / "<node>.op" / "<node>.inputs.<name>" / "seed"
    description: str = ""


DEFAULT_FIXED = ["task", "scorer", "domain", "eval_seeds", "robot", "hardware", "budget"]


class ExperimentSpec(Strict):
    schema_version: Literal["ExperimentSpec.v1"] = "ExperimentSpec.v1"
    title: str
    kind: Literal["retarget", "mimic", "physics", "robustness", "sim2real", "pipeline", "custom"]
    hypothesis: str
    pdf_refs: list[str] = Field(default_factory=list)
    base: RunSpec
    arms: list[Arm]
    interventions: list[str]
    fixed: list[str] = Field(default_factory=lambda: list(DEFAULT_FIXED))
    seeds: list[int] = Field(default_factory=lambda: [0])
    metrics: dict[str, list[str]] = Field(default_factory=lambda: {"model": [], "control": []})
    budget: dict[str, float] = Field(default_factory=dict)  # 每个 arm × seed 的预算，必须对 A/B 一致
    stop: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    pending: list[PendingItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        names = [a.name for a in self.arms]
        if len(set(names)) != len(names):
            raise ValueError("arm 名称重复")
        if not any(a.role == "control" for a in self.arms):
            raise ValueError("至少需要一个 role=control 的对照组")
        allowed = set(self.interventions)
        for a in self.arms:
            extra = [k for k in a.overrides if k not in allowed]
            if extra:
                raise ValueError(f"arm {a.name} 修改了未声明的干预变量: {extra}")
        unknown = set(self.metrics) - {"model", "control", "cost"}
        if unknown:
            raise ValueError(f"metrics 只能分为 model / control / cost，收到 {sorted(unknown)}")
        return self
