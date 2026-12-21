"""平台自己的过程记录的结构。"""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from .core import Strict


class ResearchProject(Strict):
    """研究项目的内容，每改一次存一版（projects.py）。假设与结论不在这里：它们是挂在项目下的研究记忆。

    长度有上限：整份内容会交给接着做的会话，大段的材料写进研究记忆或文件。"""
    schema_version: Literal["ResearchProject.v1"] = "ResearchProject.v1"
    title: str = Field(min_length=1, max_length=120)
    goal: str = Field(min_length=1, max_length=1000)
    notes: str = Field("", max_length=3000)


# ---------------------------------------------------------------------- 研究团队：角色模板、委派、回报（org/team.py）
# 宿主（Claude Code、Codex）负责推理与代理的生灭；这里只是协作的契约与记录。平台核对引用、预算与不变条件能不能对上，
# 不运行代理，也不把宿主报来的身份当作授权。
_ID = r"^[a-z0-9][a-z0-9-]{1,62}$"
_Line = Field(min_length=1, max_length=400)


def _lines(n: int = 30, item: int = 400):
    return Field(default_factory=list, max_length=n)


class Budget(Strict):
    """一个代理（或一次委派）能花多少。只记数：给下级的每一项不能超过自己还没分出去的。没写的一项是没给，不是不限。
    tokens 由宿主报，平台看不到，只用于记账与对照。"""
    runs: int | None = Field(None, ge=0, le=10000, description="最多提交几次运行")
    cpu_minutes: float | None = Field(None, ge=0, le=1e6)
    gpu_hours: float | None = Field(None, ge=0, le=1e5, description="0 表示不许用 GPU")
    tool_calls: int | None = Field(None, ge=0, le=100000)
    tokens: int | None = Field(None, ge=0, le=10**9)
    wall_minutes: float | None = Field(None, ge=0, le=1e6)
    depth: int | None = Field(None, ge=0, le=8, description="还能往下委派几层")


PERMISSION_KEYS = {
    "read": "只读查询", "run.cpu": "提交本机 CPU 上的运行", "run.gpu": "提交占用 GPU 的运行（要用户批准）",
    "memory.write": "写研究记忆与经验", "project.write": "改研究项目", "asset.register": "登记资产",
    "team.delegate": "往下委派", "role.define": "现场定义临时角色"}


class RolePermissions(Strict):
    """能做的与不能做的，都是给人与代理看的约定（平台另有角色权限，见 security.py）。往下委派只能收紧：may 只减不加，must_not 只加不减。
    may 用固定的几个词（PERMISSION_KEYS），写别的直接报错，免得因为说法不同被当成没给；must_not 是给人读的话。"""
    may: list[Literal["read", "run.cpu", "run.gpu", "memory.write", "project.write", "asset.register", "team.delegate", "role.define"]] = \
        Field(default_factory=list, max_length=8)
    must_not: list[str] = _lines(40)


class DelegationPolicy(Strict):
    may_delegate_to: list[str] = Field(default_factory=list, description="能委派给哪些角色；写 * 表示名册里的任何角色")
    may_define_temporary: bool = Field(False, description="能不能现场定义临时角色")
    max_depth: int = Field(1, ge=0, le=8, description="从它往下最多再委派几层")


class RoleTemplate(Strict):
    """一种职业：长期存在的角色模板（registered），或某次研究里现场定义的临时角色（temporary）。
    临时角色在几次研究里都有效，才成为候选（candidate），由人批准晋升后才进长期名册。"""
    schema_version: Literal["RoleTemplate.v1"] = "RoleTemplate.v1"
    role: str = Field(pattern=_ID)
    version: str = Field("0.1.0", pattern=r"^\d+\.\d+\.\d+$")
    title: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=300)
    status: Literal["registered", "temporary", "candidate", "retired"] = "registered"
    responsibilities: list[str] = Field(min_length=1, max_length=30)
    boundaries: list[str] = _lines(30)
    parent_roles: list[str] = Field(default_factory=list, description="谁可以委派它；user 表示用户直接")
    required_inputs: list[str] = _lines(20)
    available_capabilities: list[str] = Field(default_factory=list, max_length=40, description="能力标识，可以写 s2s/* 这样的前缀")
    available_skills: list[str] = _lines(30)
    permissions: RolePermissions = Field(default_factory=RolePermissions)
    resource_budget: Budget = Field(default_factory=Budget)
    expected_outputs: list[str] = Field(min_length=1, max_length=20)
    success_criteria: list[str] = Field(min_length=1, max_length=20)
    failure_conditions: list[str] = _lines(20)
    delegation_policy: DelegationPolicy = Field(default_factory=DelegationPolicy)
    termination_conditions: list[str] = Field(min_length=1, max_length=20)
    hands_back: dict[str, str] = Field(default_factory=dict, description="遇到哪类问题交回哪个角色")
    context_policy: list[str] = Field(default_factory=list, max_length=12, description="读什么、不读什么：控制上下文与 token")
    lesson_tags: list[str] = Field(default_factory=list, max_length=20, description="接手时先查哪些标签的经验")
    provenance: list[str] = Field(default_factory=list, max_length=20, description="从哪些研究里蒸馏出来")


class Delegation(Strict):
    """一次委派：为什么要这个代理、它要解决什么、能用什么、哪些不能变、向谁回报、什么时候算完、该停、该求助。"""
    schema_version: Literal["Delegation.v1"] = "Delegation.v1"
    role: str = Field(pattern=_ID, description="角色模板，或这次现场定义的临时角色")
    objective: str = Field(min_length=1, max_length=1200)
    why: str = Field(min_length=1, max_length=800, description="为什么要创建或委派这个代理")
    inputs: list[str] = Field(default_factory=list, max_length=40, description="交给它的东西：产物、运行、命名引用、文件")
    resources: list[str] = Field(default_factory=list, max_length=40, description="能用的能力、技能、执行环境")
    invariants: list[str] = Field(default_factory=list, max_length=40, description="不许改变的条件；从上级继承的会自动带上")
    budget: Budget = Field(default_factory=Budget)
    permissions: RolePermissions | None = None
    success_criteria: list[str] = _lines(20)
    done_when: list[str] = _lines(10)
    stop_when: list[str] = _lines(10)
    help_when: list[str] = _lines(10)
    based_on: list[str] = Field(default_factory=list, max_length=40, description="依据：回报、运行、对照、研究记忆的编号")
    rationale: str = Field("", max_length=1500, description="上级为什么这样决定")
    lessons_considered: list[str] = Field(default_factory=list, max_length=40, description="查过的经验条目")
    replaces: list[str] = Field(default_factory=list, max_length=10, description="这次委派替代的旧委派（同一个上级发的）：旧的不再占预算")


class LessonUse(Strict):
    item_id: str = Field(min_length=1, max_length=80)
    verdict: Literal["helped", "no_effect", "not_applicable", "contradicted", "considered"]
    note: str = Field("", max_length=600)


class ReportEvidence(Strict):
    runs: list[str] = _lines(60)
    comparisons: list[str] = _lines(40)
    artifacts: list[str] = _lines(60)
    memory: list[str] = _lines(40)
    reports: list[str] = _lines(40)
    files: list[str] = Field(default_factory=list, max_length=40, description="平台外的文件：平台登记时算摘要")


class Compute(Strict):
    runs: int | None = Field(None, ge=0)
    cpu_seconds: float | None = Field(None, ge=0)
    gpu_hours: float | None = Field(None, ge=0)
    tool_calls: int | None = Field(None, ge=0)
    tokens: int | None = Field(None, ge=0)
    wall_seconds: float | None = Field(None, ge=0)


class AgentReport(Strict):
    """一次回报：做了什么、怎么做的、得到什么、证据在哪、花了多少、还有什么不确定、建议下一步。"""
    schema_version: Literal["AgentReport.v1"] = "AgentReport.v1"
    status: Literal["done", "partial", "blocked", "failed", "needs_help", "needs_user"]
    work_done: str = Field(min_length=1, max_length=3000)
    methods: list[str] = _lines(20)
    results: list[str] = Field(default_factory=list, max_length=30)
    evidence: ReportEvidence = Field(default_factory=ReportEvidence)
    compute: Compute = Field(default_factory=Compute)
    uncertainty: list[str] = _lines(20)
    next_steps: list[str] = _lines(20)
    hand_back: str | None = Field(None, pattern=_ID, description="建议把问题交回哪个角色")
    lessons_used: list[LessonUse] = Field(default_factory=list, max_length=40)
    new_lessons: list[str] = Field(default_factory=list, max_length=20, description="这次新记下的经验（研究记忆编号）")
    roles_worth_keeping: list[str] = Field(default_factory=list, max_length=10, description="值得沉淀的临时角色")
    questions_for_user: list[str] = _lines(10)


# ---------------------------------------------------------------------- 研究经验（lessons.py）
class LessonCheck(Strict):
    """一条能由程序做的检查：做什么、用哪个能力或实现、阈值。人的自然语言纠正写成这种形式，以后不用再问人。"""
    name: str = Field(min_length=1, max_length=120)
    how: str = Field(min_length=1, max_length=800)
    op: str | None = Field(None, max_length=120, description="平台里做这项检查的实现（algorithm id），还没有就空着")
    threshold: str | None = Field(None, max_length=300)


class LessonSource(Strict):
    experiment: str = Field(min_length=1, max_length=120, description="来自哪次研究")
    who: str = Field(min_length=1, max_length=300, description="谁做的：人、宿主代理、脚本")
    evidence: list[str] = Field(min_length=1, max_length=30, description="原始依据：文件、行号、运行编号")
    evidence_kind: str = Field(min_length=1, max_length=120, description="fixture/mock/sim/human/real，几种就都写")
    result_type: str = Field(min_length=1, max_length=200, description="真实策略回放 / 运动学演示 / 人工放行 / 失败样例 / 观察")


class LessonScope(Strict):
    tasks: list[str] = _lines(20)
    robots: list[str] = _lines(20)
    scenes: list[str] = _lines(20)


class LessonCard(Strict):
    """一条研究经验。来源处的结论只是经验与假设，不是平台的结论：supported / refuted 仍只按研究记忆的证据门槛产生。"""
    schema_version: Literal["Lesson.v1"] = "Lesson.v1"
    lesson_id: str = Field(pattern=_ID)
    version: int = Field(1, ge=1, le=1000)
    title: str = Field(min_length=1, max_length=160)
    layer: Literal["playbook", "role", "skill", "case", "collaboration"]
    source: LessonSource
    applies_to: LessonScope = Field(default_factory=LessonScope)
    trigger: str = Field(min_length=1, max_length=800, description="看到什么现象时用得上")
    earliest_failure: str = Field("", max_length=800)
    cause_hypothesis: str = Field(min_length=1, max_length=1200)
    human_judgment: str = Field("", max_length=800, description="人给的关键判断")
    checks: list[LessonCheck] = Field(default_factory=list, max_length=12)
    cheapest_validation: str = Field("", max_length=800)
    recommended_fix: str = Field(min_length=1, max_length=1200)
    boundary: str = Field(min_length=1, max_length=800, description="方案在什么范围里有效")
    counterexamples: str = Field("", max_length=800, description="反例与副作用")
    agents: list[str] = Field(default_factory=list, max_length=12, description="要协作的角色")
    validity: str = Field(min_length=1, max_length=400, description="来源处的有效性：单次观察、后来的对照支持、被推翻……")
    tags: list[str] = Field(default_factory=list, max_length=20)
