"""版本化 schema 注册表。`cyber schema export` 输出 JSON Schema 供其他语言/团队使用。"""
from __future__ import annotations

from pydantic import BaseModel, ValidationError

from .core import (  # noqa: F401
    DEFAULT_FIXED, EVIDENCE_RANK, AlgorithmManifest, ArtifactEnvelope, Arm, ConfigParam, EvidenceKind,
    ExperimentSpec, FailureInfo, NodeSpec, PendingItem, Provenance, RunEvent, RunResult, RunSpec, Strict,
    PLATFORM_EVENT_PREFIXES, event_type_ok,
)
from .physics import (  # noqa: F401
    ChannelSpec, EpisodeResult, EvaluationReport, ParamSpec, ProbeSpec, SplitSpec, TargetCapabilities, TaskSpec,
    Threshold, TwinSpec,
)
from .protocols import (  # noqa: F401
    ActionSpec, ContactEvent, ControllerPackage, HumanEpisode, InteractionSpec, ObservationSpec, Phase, RefChannel,
    RobotReference, RobotTransitionHeader, SkillPackage, Track,
)
from .records import AgentReport, Delegation, LessonCard, ResearchProject, RoleTemplate  # noqa: F401

SCHEMAS: dict[str, type[BaseModel]] = {
    "HumanEpisode.v1": HumanEpisode,
    "InteractionSpec.v1": InteractionSpec,
    "RobotReference.v1": RobotReference,
    "RobotTransition.v1": RobotTransitionHeader,
    "ExperimentSpec.v1": ExperimentSpec,
    "SkillPackage.v1": SkillPackage,
    "ControllerPackage.v1": ControllerPackage,
    "AlgorithmManifest.v1": AlgorithmManifest,
    "Artifact.v1": ArtifactEnvelope,
    "RunEvent.v1": RunEvent,
    "RunResult.v1": RunResult,
    "RunSpec.v1": RunSpec,
    "TwinSpec.v1": TwinSpec,
    "ProbeSpec.v1": ProbeSpec,
    "TargetCapabilities.v1": TargetCapabilities,
    "TaskSpec.v1": TaskSpec,
    "EvaluationReport.v1": EvaluationReport,
}

# 平台自己的过程记录：随 `cyber schema export` 一起导出，但不是适配器产物的协议（不进 SCHEMAS，产物类型叫这个名字也不按它校验）
RECORD_SCHEMAS: dict[str, type[BaseModel]] = {
    "ResearchProject.v1": ResearchProject,
    "RoleTemplate.v1": RoleTemplate,
    "Delegation.v1": Delegation,
    "AgentReport.v1": AgentReport,
    "Lesson.v1": LessonCard,
}


def field_errors(exc: ValidationError) -> list[dict]:
    """把 pydantic 错误转换为字段级错误（路径、信息、收到的值）。"""
    out = []
    for e in exc.errors():
        out.append({
            "field": ".".join(str(p) for p in e.get("loc", ())),
            "message": e.get("msg", ""),
            "got": e.get("input") if not isinstance(e.get("input"), (dict, list)) else None,
        })
    return out


def validate_doc(doc: dict) -> tuple[BaseModel | None, list[dict]]:
    sv = doc.get("schema_version")
    model = SCHEMAS.get(sv)
    if model is None:
        return None, [{"field": "schema_version", "message": f"未知 schema_version {sv!r}", "got": sv}]
    try:
        return model.model_validate(doc), []
    except ValidationError as e:
        return None, field_errors(e)
