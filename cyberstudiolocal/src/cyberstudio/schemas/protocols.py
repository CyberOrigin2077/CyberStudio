"""PDF 第 8 页的六份数据协议 + 控制器包。

RobotReference 是期望目标；RobotTransition 是实际执行产生的状态转移；SkillPackage 是经过评测的控制能力。
三者不可混用：只有仿真实际执行所得转移可进入动力学 Replay。
坐标变换方向、关节顺序、旋转约定、时间单位与采样率进入 schema。
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from .core import EvidenceKind, PendingItem, Strict


class Track(Strict):
    name: str
    modality: Literal["video", "hand_pose", "body_pose", "tactile", "semantic", "object_pose", "other"]
    rate_hz: float
    units: str = ""
    frame: str = ""
    channels: list[str] = Field(default_factory=list)
    available: bool = True
    missing_reason: str = ""


class HumanEpisode(Strict):
    schema_version: Literal["HumanEpisode.v1"] = "HumanEpisode.v1"
    dataset_version: str
    episode_id: str
    time_base: str = "seconds since episode start"
    coordinate_frame: str = ""
    calibration_version: str = ""
    tracks: list[Track]
    quality_labels: dict[str, Any] = Field(default_factory=dict)
    valid_intervals: list[list[float]] = Field(default_factory=list)
    missing_mask: dict[str, list[int]] = Field(default_factory=dict)  # 轨道 -> 缺失通道索引
    source: EvidenceKind = "fixture"
    data: dict[str, Any] = Field(default_factory=dict)  # 小型样例可内联：{track: {"t": [...], "values": [[...]]}}
    pending: list[PendingItem] = Field(default_factory=list)


class Phase(Strict):
    name: str
    t0: float
    t1: float


class ContactEvent(Strict):
    part: str
    object_id: str
    t0: float
    t1: float
    confidence: float = 1.0
    region: str = ""


class InteractionSpec(Strict):
    schema_version: Literal["InteractionSpec.v1"] = "InteractionSpec.v1"
    episode_id: str
    object_id: str = ""
    frame: str = ""
    phases: list[Phase] = Field(default_factory=list)
    contacts: list[ContactEvent] = Field(default_factory=list)
    confidence: float = 1.0
    reconstruction_source: str = ""
    observation_mask: dict[str, Any] = Field(default_factory=dict)


REFERENCE_CHANNEL_KINDS = ("joint_pos", "fingertip_pos", "contact", "object_pose")


class RefChannel(Strict):
    name: str                       # 例如 joint_pos:mcp
    kind: Literal["joint_pos", "fingertip_pos", "contact", "object_pose"]
    units: str
    frame: str = "joint"


class RobotReference(Strict):
    schema_version: Literal["RobotReference.v1"] = "RobotReference.v1"
    reference_id: str
    robot_version: str              # 例如 finger-v1
    episode_id: str = ""
    artifact_kind: Literal["reference", "demonstration"] = "reference"
    dt: float
    n: int
    channels: list[RefChannel]
    values: list[list[float]]       # n × len(channels)
    producer: str = ""              # algorithm_id@version
    quality_labels: dict[str, Any] = Field(default_factory=dict)
    split: str = ""                 # train / dev / heldout_unseen ...

    @model_validator(mode="after")
    def _shape(self):
        if len(self.values) != self.n:
            raise ValueError(f"values 行数 {len(self.values)} 与 n={self.n} 不符")
        if self.values and len(self.values[0]) != len(self.channels):
            raise ValueError("values 列数与 channels 不符")
        return self


class RobotTransitionHeader(Strict):
    """数组本体存 NPZ：state, action, next_state, contact, dt, terminated, truncated。"""

    schema_version: Literal["RobotTransition.v1"] = "RobotTransition.v1"
    robot: str
    twin: str
    controller: str = ""
    env: str
    episode_id: str = ""
    n: int
    dt: float
    state_names: list[str]
    action_names: list[str]
    source: Literal["sim_executed"] = "sim_executed"


class ActionSpec(Strict):
    dim: int
    names: list[str]
    units: str = "rad"
    type: Literal["position_setpoint", "torque", "tendon_length"] = "position_setpoint"
    range: list[list[float]] = Field(default_factory=list)


class ObservationSpec(Strict):
    names: list[str]
    set: Literal["deployable", "privileged"] = "deployable"
    history: int = 1
    normalization: str = "none"


class ControllerPackage(Strict):
    """冻结控制器（Policy）。基础控制器与外部团队提交的策略共用此契约。"""

    schema_version: Literal["ControllerPackage.v1"] = "ControllerPackage.v1"
    controller_id: str
    version: str
    kind: Literal["servo", "preview_ff", "external"]
    robot: str
    action: ActionSpec
    observation: ObservationSpec
    reference_channels: list[str] = Field(default_factory=list)
    rate_hz: float
    params: dict[str, Any] = Field(default_factory=dict)
    weights_digest: str = ""
    trained_on: dict[str, Any] = Field(default_factory=dict)
    owner: str = "mimic"
    limits: list[str] = Field(default_factory=list)


class SkillPackage(Strict):
    schema_version: Literal["SkillPackage.v1"] = "SkillPackage.v1"
    skill_id: str
    task_id: str
    controller_artifact: str
    weights_digest: str
    action: ActionSpec
    observation: ObservationSpec
    rate_hz: float
    reference_channels: list[str]
    robot_compat: list[str]
    adapter: str = "cyberstudio.execute"
    format: str = "json-params"
    limitations: list[str] = Field(default_factory=list)
    evaluation_reports: list[str] = Field(default_factory=list)
    evidence_kind: EvidenceKind
