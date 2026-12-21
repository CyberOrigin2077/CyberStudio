"""工具运行时：代理能做的全部动作。少量稳定的动词加动态的能力发现，不为每个算法造一个工具。

每个工具 = 名字 + 说明 + 参数（JSON Schema，由下面的参数模型生成）+ 一个建在服务层上的函数。
权限、预算、证据规则都在服务层里执行，工具不绕过它们；所以原生代理、外部代理（MCP、命令行）和人用的是同一套约束。
工具从不抛异常给调用方：参数不对、权限不够、对象不存在，都作为结构化的错误结果返回，让模型自己纠正。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal, get_type_hints

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import runner
from ..memory import EVIDENCE_REQUIRED, MemoryError as MemError, reason_text
from ..security import PermissionDenied

MAX_RESULT_CHARS = 12000          # 单次工具结果的上限：超过就截断并说明，避免一次调用撑满上下文
MAX_WAIT_S = 300
TERMINAL = ("succeeded", "failed", "cancelled")

# 给代理的领域说明：平台是什么、这套工具该怎么用、哪些规矩不能破。自带代理的系统说明和 MCP 服务的说明都用这一份，
# 所以两种入口对模型讲的是同一套规则。
PLATFORM = "CyberStudio 是 Real2Sim2Real 的开放式研发平台：数据、算法、仿真与实验资源都登记为“能力”，每项能力可以有多个实现。"

GUIDE = """怎么做事
1. 先弄清有什么：用 capability_search 找能力，用 capability_describe 看清输入、输出、可调配置和现有的可用产物；\
用 skill_list / skill_read 看有没有针对这类任务的做法说明。不要臆造能力、参数、产物编号或引用名。
2. 把任务写成运行规格（RunSpec.v1），节点之间靠产物相连：上游节点的输出写成 “<节点>.<输出名>”。拿不准就先 run_plan 预演；run_submit 也会先检查，有错不执行。
3. 提交后用 run_wait 等有限的时间。训练这类作业可能要几个小时：确认它已经起来就结束这一轮，把运行编号和查看方法告诉用户，不要一直等。
4. 工具返回错误时，读清楚原因再改，不要原样重试。研究假设：先 memory_add 记下并声明主张，再做对照，用 memory_update 下结论。
5. 要跨会话接着做的研究，可以建一个研究项目（可选，单次的任务不用）：接着做之前先用 project_describe 看目标和做过什么，\
提交运行、对照、记忆时带上 project_id。
6. 开始一项研究之前先查经验：memory_search（可按 task、robot、tags 筛）看相似任务做过什么、哪些失败过；任务定义里已确认的回答不再问用户。\
要几个专业代理分工时（可选）：先建研究项目，team_view roles=true 看名册，skill_read team-protocol 看协议；每生成一个子代理之前\
先 team_delegate 记下为什么要它、它要解决什么、能用什么、不许变什么，把委派编号写进给子代理的指令；子代理用 team_view 读委派，\
做完 team_report 回报，用过的经验写进 lessons_used。

必须遵守
- 如实：只报告工具返回的内容，带上运行编号、指标和证据类型。仿真的结果不能说成真机的结果；没有跑完、失败了、不确定，都直接说。
- 不通过修改评测协议、阈值、回合数或种子来让结果变好。比较两次运行用 compare_runs；配对区间跨过 0 时不下“更好”的结论。
- 会占用算力或预算的动作（提交运行）只做任务需要的那些。"""


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[_Args]
    effect: str                   # read 只读；write 写记录；spend 会占用算力或预算
    fn: Callable[[Any, Any], Any]

    @property
    def input_schema(self) -> dict:
        return _schema(self.args)


TOOLS: dict[str, Tool] = {}

# 几个工具共用的参数 project_id 的说明
IN_PROJECT = "可选：研究项目的编号，挂到它下面"
OF_PROJECT = "可选：研究项目的编号，只看它的"


def tool(name: str, description: str, effect: str = "read"):
    def deco(fn):
        args = next(v for k, v in get_type_hints(fn).items() if k != "return")     # 第二个参数的类型就是参数模型
        TOOLS[name] = Tool(name, " ".join(description.split()), args, effect, fn)
        return fn
    return deco


def _schema(model: type[BaseModel]) -> dict:
    def strip(o, in_props=False):
        # 去掉 pydantic 给每一层加的 title 注解（对模型没有用）；properties 里名叫 title 的参数要保留
        if isinstance(o, dict):
            return {k: strip(v, in_props=(k == "properties")) for k, v in o.items() if in_props or k != "title"}
        if isinstance(o, list):
            return [strip(x) for x in o]
        return o
    return strip(model.model_json_schema())


def tool_specs() -> list[dict]:
    """给模型（或 MCP 客户端）的工具定义。顺序固定，内容只随代码变化。"""
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in TOOLS.values()]


def _no_local_paths(text: str) -> str:
    """工具结果会发给外部的模型服务：把本机的绝对路径（含用户名）换成占位符。产物靠编号引用，用不着路径。"""
    from pathlib import Path

    from ..config import PACKAGE_DIR, SOURCE_ROOT, data_root
    marks = [(SOURCE_ROOT, "<项目目录>"), (data_root(), "<数据目录>"), (PACKAGE_DIR.parent, "<安装目录>"),
             (Path.home(), "<主目录>")]
    for prefix, mark in marks:            # 从具体到宽泛：主目录放最后，免得先把更具体的前缀吃掉
        prefix = str(prefix) if prefix else ""
        if prefix and prefix != "/":
            text = text.replace(prefix, mark)
    return text


def call_tool(svc, name: str, arguments: dict | None, *, redact_paths: bool = True) -> dict:
    """执行一个工具。返回 {"ok": True, "result": …} 或 {"ok": False, "error": {"type", "message", …}}。

    redact_paths：把结果里本机的绝对路径换成占位符。结果要发给外部的模型服务时保持打开（默认）；
    调用方是跑在同一台机器上、自己就能读文件的代理时可以关掉，让它拿到能直接用的路径。"""
    t = TOOLS.get(name)
    if t is None:
        return {"ok": False, "error": {"type": "unknown_tool", "message": f"没有这个工具：{name}", "available": sorted(TOOLS)}}
    try:
        args = t.args.model_validate(arguments or {})
    except ValidationError as e:
        return {"ok": False, "error": {"type": "invalid_arguments", "message": "参数不符合工具的定义",
                                       "fields": [{"field": ".".join(str(p) for p in x["loc"]), "message": x["msg"]}
                                                  for x in e.errors()][:12]}}
    try:
        result = t.fn(svc, args)
    except PermissionDenied as e:
        return {"ok": False, "error": {"type": "denied", "message": str(e)}}
    except (KeyError, ValueError, MemError, FileNotFoundError) as e:
        msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
        return {"ok": False, "error": {"type": "invalid", "message": str(msg)[:600]}}
    except Exception as e:  # noqa: BLE001  工具不把异常抛给模型循环
        return {"ok": False, "error": {"type": "error", "message": f"{type(e).__name__}: {str(e)[:600]}"}}
    text = json.dumps(result, ensure_ascii=False, default=str)
    if redact_paths:
        text = _no_local_paths(text)
    full = json.loads(text)
    if len(text) <= MAX_RESULT_CHARS:
        return {"ok": True, "result": full}
    if isinstance(full, list):                        # 列表按整条截，给出来的每一条都完整
        kept = room = 0
        while kept < len(full) and (room := room + len(json.dumps(full[kept], ensure_ascii=False)) + 2) <= MAX_RESULT_CHARS:
            kept += 1
        if kept:
            return {"ok": True, "result": {"truncated": True, "note": f"一共 {len(full)} 条，放不下，这里是前 {kept} 条；其余的请用更具体的查询",
                                           "items": full[:kept]}}
    return {"ok": True, "result": {"truncated": True, "note": f"结果有 {len(text)} 个字符，只给出开头；请用更具体的查询",
                                   "preview": text[:MAX_RESULT_CHARS]}}


# ------------------------------------------------------------------------------------------ 能力与技能
class CapabilitySearchArgs(_Args):
    query: str | None = Field(None, description="关键词，空格分隔，全部命中才算；不给即列出全部")
    stage: Literal["r2s", "s2s", "s2r", "shared"] | None = Field(None, description="只看某一段")


@tool("capability_search", """列出平台上已登记的能力和每项能力的实现（算法）。能力标识形如 s2s/policy-training。
结果里有每个实现的输入输出产物类型、是否是正式实现、执行环境是否已登记。动手之前先用它弄清有什么可用，不要假设某项能力存在。""")
def _capability_search(svc, a: CapabilitySearchArgs):
    rows = svc.capabilities(a.query, a.stage)
    return [{"capability": g["capability"] or "（未归类）",
             "providers": [{k: p[k] for k in ("algo_ref", "namespace", "formal", "evidence_kind", "inputs", "outputs", "runtime")}
                           | {"summary": p["summary"][:160]} for p in g["providers"]]} for g in rows]


class CapabilityDescribeArgs(_Args):
    ref: str = Field(description="能力标识（如 s2s/policy-evaluation）或算法 id（可带 @版本）")


@tool("capability_describe", """一项能力或一个实现的完整说明：每个配置项的类型、范围、默认值；每个输入需要什么类型的产物，
以及现在实验库里有哪些可用的（命名引用和最近的产物）；已知限制；写进运行规格的节点模板。写运行规格之前必须先看它。""")
def _capability_describe(svc, a: CapabilityDescribeArgs):
    return svc.capability(a.ref)


class SkillListArgs(_Args):
    pass


@tool("skill_list", "列出已有的技能：针对某类任务写好的做法说明（该用哪些能力、怎么衔接、要注意什么）。")
def _skill_list(svc, a: SkillListArgs):
    return [{k: s[k] for k in ("name", "description", "source")} for s in svc.skills()]


class SkillReadArgs(_Args):
    name: str


@tool("skill_read", "读一份技能的全文。做一类任务之前，先看有没有对应的技能。")
def _skill_read(svc, a: SkillReadArgs):
    from . import skills
    s = skills.read(svc.store, a.name)
    return {k: s[k] for k in ("name", "description", "content", "truncated")}


# ------------------------------------------------------------------------------------------ 产物
def _why_stale(staleness: list[dict] | None) -> dict:
    """过期的原因：作废，还是只是命名版本前移。没有过期就什么也不加。"""
    return {"stale_reasons": [reason_text(r) for r in staleness]} if staleness else {}


class ArtifactSearchArgs(_Args):
    kind: str | None = Field(None, description="产物类型，如 PolicyCheckpoint、EvaluationReport")
    run_id: str | None = Field(None, description="只看某次运行产出的")
    limit: int = Field(20, ge=1, le=50)


@tool("artifact_search", "按类型或运行查找产物，最新的在前。返回产物 id、类型、所属运行、证据类型和摘要。")
def _artifact_search(svc, a: ArtifactSearchArgs):
    return [{"artifact_id": x["artifact_id"], "kind": x["kind"], "run_id": x.get("run_id"), "node": x.get("node"),
             "created_at": x.get("created_at")}
            | ({"sealed": True} if x.get("sealed") else {"evidence_kind": x.get("evidence_kind"), "summary": x.get("summary"),
                                                         "stale": bool(x.get("stale"))} | _why_stale(x.get("stale")))
            for x in svc.artifacts(run_id=a.run_id, kind=a.kind, limit=a.limit)]


class AssetRegisterArgs(_Args):
    kind: str = Field(description="资产类型，如 RobotModel（机器人手的模型）、HumanVideo（人手的录像）、Algorithm（自己写的算法）")
    path: str = Field(description="本机上的文件或文件夹，绝对路径")
    name: str = Field(description="起个名字：小写字母、数字与 -")


@tool("asset_register", """把用户自己的东西、或你自己写的算法登记成科研资产，例如换一只机器人手、换一段录像、换一种重定向：之后在运行里用返回的
ref 引用（算法写在 op 里），别的实现与评测照旧。
要准备什么因类型而异，先看有没有对应的技能。不合要求会说清楚缺什么；notes 是要留意的事；picture 是一张图，看一眼对不对。""",
      effect="write")
def _asset_register(svc, a: AssetRegisterArgs):
    return svc.register_asset(a.kind, a.path, a.name)


class ArtifactDescribeArgs(_Args):
    artifact_id: str
    field: str | None = Field(None, description="JSON 产物太大、没有随说明一起给出内容时，取其中一部分：点分的路径，例如 contacts、events.0")


@tool("artifact_describe", """一个产物的证据类型、血缘（它由哪些产物得来）与摘要；内容是不大的 JSON 时一并给出。
sources 是它一路用到的来源：H 真人数据，V 仿真执行，R 真机执行。
视频与图片给出本机上能直接打开的文件路径（file），可以告诉用户。""")
def _artifact_describe(svc, a: ArtifactDescribeArgs):
    x = svc.artifact(a.artifact_id)
    out = {k: x.get(k) for k in ("artifact_id", "kind", "content_schema", "run_id", "node", "evidence_kind", "sources", "byte_length",
                                 "media_type", "created_at", "summary", "parent_ids", "children")}
    out["stale"], out["integrity_ok"] = bool(x.get("stale")), x["integrity"]["ok"]
    out |= _why_stale(x.get("stale"))
    out["algorithm"] = (x.get("provenance") or {}).get("algorithm")
    if f := svc.media_file(a.artifact_id):
        out["file"] = str(f)
    if x.get("media_type") == "application/json" and a.field:
        node = svc.store.read_json(a.artifact_id)
        for part in a.field.split("."):
            node = node[int(part)] if isinstance(node, list) and part.lstrip("-").isdigit() else node[part]
        out["field"], out["content"] = a.field, node
    elif x.get("media_type") == "application/json" and (x.get("byte_length") or 0) <= 6000:
        out["content"] = svc.store.read_json(a.artifact_id)
    elif x.get("media_type") == "application/json":
        doc = svc.store.read_json(a.artifact_id)
        out["content_keys"] = sorted(doc) if isinstance(doc, dict) else f"列表，{len(doc)} 项"
        out["note"] = "内容较大，没有一起给出：用 field 取其中一部分"
    return out


# ------------------------------------------------------------------------------------------ 运行
def _run_view(svc, run_id: str) -> dict:
    st = svc.status(run_id, events_limit=300)
    r = st["run"]
    res = r.get("result") or {}
    stuck = runner.stuck(svc.store, r)
    kinds = {x["artifact_id"]: x["kind"] for x in st["artifacts"]}

    def kind(aid):                                    # 取自缓存的产物是以前的运行登记的，不在这次的产物里
        return kinds.get(aid) or (svc.store.artifact(aid) or {}).get("kind")
    prog = [e for e in st["events"] if e["type"] == "node.progress"]
    return {"run_id": run_id, "title": r.get("title"), "status": r["status"], "progress": r.get("progress"),
            "current_node": r.get("current_node"),
            "nodes": [{"node": n["node"], "status": n["status"], "op": n["op"]} for n in st["nodes"]],
            "last_progress": prog[-1]["payload"].get("message") if prog else None,
            "jobs": [{"event": e["type"]} | {k: e["payload"][k] for k in ("host", "gpu") if e["payload"].get(k)}
                     for e in st["events"] if e["type"].startswith("job.")][-4:],
            "metrics": {k: v for k, v in (res.get("metrics") or {}).items() if "/" not in k},
            "metric_units": {k: v for k, v in (res.get("metric_units") or {}).items() if "/" not in k},
            "evidence_kind": r.get("evidence_kind"), "failure": res.get("failure"),        # 各产物的来源都列出来，如 human+sim
            "outputs": {name: {"artifact_id": aid, "kind": kind(aid)} for name, aid in (res.get("outputs") or {}).items()}
            } | ({"needs_action": stuck} if stuck else {})


VARIANTS = ("可选：在这份规格上各改几处，一次给出几种写法，例如 [{\"retarget.config.scaling\": 1.2}, {\"retarget.config.scaling\": 1.4}]。"
            "键是 <节点>.op、<节点>.config.<项> 或 <节点>.inputs.<名>；原样也要跑就加一个 {}")


def _variants(spec: dict, variants: list[dict] | None) -> list[tuple[dict, dict]]:
    """（改了什么，完整的规格）。没有给 variants 就是规格本身。"""
    from ..experiments import apply_overrides
    from ..schemas import RunSpec
    if variants is None:
        return [({}, spec)]
    base, out = RunSpec.model_validate(spec), []
    for v in variants:
        doc = apply_overrides(base, v).model_dump(mode="json")
        doc["title"] = " · ".join([doc["title"], *(f"{k.rsplit('.', 1)[-1]}={x}" for k, x in v.items())]).strip(" ·")
        out.append((v, doc))
    return out


class RunPlanArgs(_Args):
    spec: dict = Field(description="运行规格 RunSpec.v1：{schema_version, title, nodes:[{id, op, inputs, config}], seed}")
    variants: list[dict[str, Any]] | None = Field(None, min_length=1, max_length=20, description=VARIANTS)


@tool("run_plan", """预演一份运行规格，不执行：检查算法是否登记、配置是否在允许范围内、输入产物是否存在、节点之间的输入输出是否对得上，
并给出执行顺序与哪些节点会命中缓存。""")
def _run_plan(svc, a: RunPlanArgs):
    plans = [(v, _plan_view(svc, doc)) for v, doc in _variants(a.spec, a.variants)]
    if a.variants is None:
        return plans[0][1]
    return {"ok": all(p["ok"] for _, p in plans), "variants": [{"variant": v} | p for v, p in plans]}


def _plan_view(svc, spec: dict) -> dict:
    p = svc.plan(spec)
    return {"ok": p["ok"], "errors": p["errors"], "warnings": p.get("warnings", []), "order": p.get("order", []),
            "nodes": [{"id": n["id"], "op": n["algo_ref"], "action": n["action"], "cache": n.get("cache")}
                      for n in p.get("nodes", [])]}


class RunSubmitArgs(_Args):
    spec: dict = Field(description="运行规格 RunSpec.v1")
    variants: list[dict[str, Any]] | None = Field(None, min_length=1, max_length=20, description=VARIANTS)
    idempotency_key: str | None = Field(None, description="同一个键重复提交只算一次，返回已有的运行")
    project_id: str | None = Field(None, description=IN_PROJECT)


@tool("run_submit", """提交一份运行规格，在后台执行，立即返回运行编号。训练这类作业可能要几个小时：提交后用 run_wait 等一小段时间看它是否起来了，
不要一直等；把运行编号告诉用户即可。扫参数、比几种写法时用 variants 一次提交，不用把整份规格重写几遍。""", effect="spend")
def _run_submit(svc, a: RunSubmitArgs):
    def one(spec, key):
        sub = svc.run(spec, detach=True, idempotency_key=key, project_id=a.project_id)
        if sub.get("status") == "rejected":
            return {"submitted": False, "errors": sub.get("errors", [])}
        return {"submitted": True, "run_id": sub["run_id"], "duplicate": bool(sub.get("duplicate")), "status": sub["status"]}
    todo = _variants(a.spec, a.variants)
    if a.variants is None:
        return one(a.spec, a.idempotency_key)
    bad = [{"variant": v, "errors": p["errors"]} for v, doc in todo if not (p := svc.plan(doc))["ok"]]
    if bad:                                    # 有一种写法不对就一个也不提交，改好再来
        return {"submitted": False, "errors": bad}
    runs = [{"variant": v} | one(doc, f"{a.idempotency_key}:{i}" if a.idempotency_key else None) for i, (v, doc) in enumerate(todo)]
    return {"submitted": all(r["submitted"] for r in runs), "runs": runs}


class RunIdArgs(_Args):
    run_id: str


@tool("run_status", "一次运行现在的状态：各节点、进度、最近一条进度消息、在哪台主机哪张显卡上、指标、失败原因、输出的产物。")
def _run_status(svc, a: RunIdArgs):
    return _run_view(svc, a.run_id)


def _main_metrics(m: dict) -> dict:
    """几个运行一起给的时候，每个只带要紧的，免得一次装不下：评测的指标（没有就全部），四位有效数字。"""
    main = {k: v for k, v in m.items() if k.startswith(("control.", "model."))} or m
    return {k: float(f"{v:.4g}") if isinstance(v, float) else v for k, v in main.items()}


def _brief(view: dict) -> dict:
    return ({k: view[k] for k in ("run_id", "title", "status")} | {"metrics": _main_metrics(view["metrics"])}
            | {k: view[k] for k in ("failure", "needs_action") if view.get(k)})


class RunWaitArgs(_Args):
    run_id: str | list[str] = Field(description="运行编号；一次等几个就给一个列表，全部结束才返回")
    timeout_s: int = Field(60, ge=1, le=MAX_WAIT_S, description=f"最多等多少秒（上限 {MAX_WAIT_S}）")


@tool("run_wait", """等一次运行结束，最多等 timeout_s 秒。到时还没结束就返回当时的状态（timed_out 为 true），这不是失败。
返回里有 needs_action 的，是和它的作业失联了，不再等：把那句话告诉用户，由用户在终端里处理，不要另外提交一个。""")
def _run_wait(svc, a: RunWaitArgs):
    t0, ids = time.time(), [a.run_id] if isinstance(a.run_id, str) else a.run_id
    while True:
        rows = {i: svc.store.run(i) for i in ids}
        if lost := [i for i, r in rows.items() if r is None]:
            raise KeyError(f"没有这次运行：{'、'.join(lost)}")
        waiting = [i for i, r in rows.items() if r["status"] not in TERMINAL and not runner.stuck(svc.store, r)]
        if not waiting or time.time() - t0 >= a.timeout_s:
            end = {"waited_s": round(time.time() - t0, 1), "timed_out": bool(waiting)}
            if isinstance(a.run_id, str):
                return _run_view(svc, a.run_id) | end
            return {"runs": [_brief(_run_view(svc, i)) for i in ids]} | end
        time.sleep(min(2.0, max(0.2, a.timeout_s / 30)))


@tool("run_cancel", "取消一次运行。远程主机上的作业会先收到中断信号（训练会借此保存检查点），再被结束。", effect="write")
def _run_cancel(svc, a: RunIdArgs):
    return svc.cancel(a.run_id)


class RunListArgs(_Args):
    limit: int = Field(15, ge=1, le=50)
    status: Literal["submitted", "running", "succeeded", "failed", "cancelled"] | None = None
    project_id: str | None = Field(None, description=OF_PROJECT)


@tool("run_list", "最近的运行，最新的在前。指标只带要紧的，完整的用 run_status。")
def _run_list(svc, a: RunListArgs):
    return [{k: r.get(k) for k in ("run_id", "title", "pipeline", "status", "created_at", "evidence_kind")}
            | {"metrics": _main_metrics(r.get("metrics") or {})}
            for r in svc.runs(limit=a.limit, status=a.status, project_id=a.project_id)]


class CompareArgs(_Args):
    run_a: str = Field(description="对照组的运行")
    run_b: str = Field(description="实验组的运行")
    interventions: list[str] = Field(description="声明两次运行之间允许不同的地方，如 eval.inputs.controller、eval.config.perturb；"
                                                 "换实现写 <节点>.op，它自带的代码与独有的参数不用再列，两边都有的参数不同仍要列")
    project_id: str | None = Field(None, description=IN_PROJECT)


@tool("compare_runs", """比较两次运行。只有差异都在声明的干预之内、固定条件一致时，才给出配对差值；指标有逐回合数据时附带
配对差值的 95% 区间。区间跨过 0 表示证据不足，不能说哪个更好。paired 里 n 与 sample 是有几个、什么样的样本；strength 是
descriptive 的，样本没到评测协议要的数目，可以下结论，但只就观测到的这几次说；scope 是评测写明的适用范围，下结论时带上。""", effect="write")
def _compare(svc, a: CompareArgs):
    c = svc.compare(a.run_a, a.run_b, interventions=a.interventions, project_id=a.project_id)
    return {"comparison_id": c.get("comparison_id"), "valid": c["valid"], "verdict": c["verdict"],
            "undeclared_diffs": [d["path"] for d in c["undeclared_diffs"]][:20],
            "condition_mismatch": c["condition_mismatch"],
            "metrics": [{k: r.get(k) for k in ("metric", "a", "b", "delta", "unit")}
                        | ({"paired": {k: r["paired"][k] for k in ("n", "sample", "strength", "mean_delta", "ci95", "b_higher", "a_higher", "ties")
                                       if k in r["paired"]}} if r.get("paired") else {})
                        for rows in c["sections"].values() for r in rows]} | _scope(c["sections"]) | _why_stale(c.get("staleness"))


def _scope(sections: dict) -> dict:
    said = sorted({r["paired"]["scope"] for rows in sections.values() for r in rows if (r.get("paired") or {}).get("scope")})
    return {"scope": "；".join(said)} if said else {}


# ------------------------------------------------------------------------------------------ 研究记忆
class MemoryAddArgs(_Args):
    kind: Literal["hypothesis", "finding", "failure", "knowledge", "procedure", "note", "question", "lesson"]
    title: str = Field("", description="kind=lesson 时可以不给，用经验卡片的标题")
    body: str = ""
    claim_metric: str | None = Field(None, description="假设要预先声明主张的指标，如 control.goals_mean")
    claim_direction: Literal["increase", "decrease"] | None = None
    lesson: dict[str, Any] | None = Field(None, description="kind=lesson 必填：结构化的经验卡片 Lesson.v1（lesson_id、version、title、layer、"
                                          "source{experiment,who,evidence,evidence_kind,result_type}、applies_to{tasks,robots,scenes}、trigger、"
                                          "earliest_failure、cause_hypothesis、human_judgment、checks[{name,how,op,threshold}]、cheapest_validation、"
                                          "recommended_fix、boundary、counterexamples、agents、validity、tags）。同一 lesson_id 与 version 重复登记不出第二条")
    project_id: str | None = Field(None, description=IN_PROJECT)


@tool("memory_add", """往研究记忆里记一条：假设（要预先声明主张的指标与方向）、发现、失败、知识、做法、备注、问题，或结构化的研究经验（lesson）。
经验只是经验：来源处的结论不因为记下来就成立，要下 supported / refuted 仍走对照的门槛。""", effect="write")
def _memory_add(svc, a: MemoryAddArgs):
    if a.kind == "lesson":
        if not a.lesson:
            raise ValueError("kind=lesson 要给 lesson：结构化的经验卡片（字段见参数说明）")
        out = svc.lesson_record(a.lesson, project_id=a.project_id)
        m = svc.store.memory_item(out["item_id"])
        return {"item_id": out["item_id"], "kind": "lesson", "title": m["title"], "status": m["status"], "duplicate": out["duplicate"],
                "superseded": out["superseded"]}
    if not a.title:
        raise ValueError("要给 title")
    claim = {"metric": a.claim_metric, "direction": a.claim_direction} if a.claim_metric else None
    m = svc.memory_add(a.kind, a.title, a.body, claim=claim, project_id=a.project_id)
    return {k: m.get(k) for k in ("item_id", "kind", "title", "status")}


class MemoryUpdateArgs(_Args):
    item_id: str
    status: Literal["supported", "refuted", "inconclusive", "superseded", "open"]
    comparison_id: str | None = Field(None, description="依据的对照（compare_runs 给出）；supported、refuted 必须有对照或实验作依据")
    experiment_id: str | None = None
    note: str = Field("", description="为什么这样下结论，一两句")


@tool("memory_update", """给一条研究记忆下结论或改状态，哪个会话登记的都可以。supported、refuted 有门槛：登记时声明过主张，依据是有效的对照，
差值方向一致，有逐回合数据时 95% 区间整个落在一侧；够不上就如实用 inconclusive。样本的多少、适用范围会跟着结论一起记下（basis）。""", effect="write")
def _memory_update(svc, a: MemoryUpdateArgs):
    ev = {k: v for k, v in (("comparison_id", a.comparison_id), ("experiment_id", a.experiment_id)) if v}
    m = svc.memory_status(a.item_id, a.status, ev or None, a.note)
    return {k: m.get(k) for k in ("item_id", "kind", "title", "status")} | _basis(m)


def _basis(m: dict) -> dict:
    """结论凭的是多少样本、说到哪个范围。没有逐回合数据的，没有这一项。"""
    paired = next((e["paired"] for e in reversed((m.get("links") or {}).get("evidence") or []) if isinstance(e, dict) and e.get("paired")), None)
    keep = {k: paired[k] for k in ("n", "sample", "strength", "scope", "independent") if k in paired} if paired else {}
    return {"basis": keep} if keep and m["status"] in EVIDENCE_REQUIRED else {}


class MemorySearchArgs(_Args):
    item_id: str | None = Field(None, description="给了就只返回这一条的全文（经验带完整的结构化内容、用过的记录、有没有更新的版本），其余参数不看")
    kind: Literal["hypothesis", "finding", "failure", "knowledge", "procedure", "note", "question", "lesson"] | None = None
    query: str | None = Field(None, description="几个词用空格分开：经验里任意一个词命中就算，命中越多越靠前；其他条目要整个词出现在标题或正文里")
    tags: list[str] | None = Field(None, description="只查带这些标签的经验，例如 grasp、reference-repair、cyber-scribe")
    task: str | None = Field(None, description="只查适用于这个任务的经验，例如 igniter、chair-pull、box-carry")
    robot: str | None = Field(None, description="只查适用于这种机器人的经验，例如 cyberdex、apollo、wuji")
    scene: str | None = Field(None, description="经验适用的场景编号，例如 F501")
    layer: Literal["playbook", "role", "skill", "case", "collaboration"] | None = None
    limit: int = Field(20, ge=1, le=200)
    project_id: str | None = Field(None, description=OF_PROJECT)


@tool("memory_search", """查研究记忆：以前记下的经验、假设、发现、失败与做法。开始一项研究之前先查有没有相似的任务、用过什么方法、哪些失败过。
经验（lesson）返回卡片：触发现象、最早的失败事件、原因假设、能自动化的检查、推荐做法、适用边界、来源与证据类型、在别的项目里用过几次、
管不管用（uses）。卡片是摘要，要用哪一条先带 item_id 读全文，核对适用范围：别的机器人、别的场景得到的结论不能直接套用。
有依据的条目带 evidence_status：依据后来作废了（待复核）、有了新版本、或者追不到了。""")
def _memory_search(svc, a: MemorySearchArgs):
    if a.item_id:
        return svc.memory_read(a.item_id)
    lesson_filter = bool(a.tags or a.task or a.robot or a.scene or a.layer)
    out = []
    if a.kind in (None, "lesson"):
        cards = svc.lesson_search(a.query, tags=a.tags, task=a.task, robot=a.robot, scene=a.scene, layer=a.layer, limit=a.limit)
        if a.project_id:
            mine = {m["item_id"] for m in svc.memory(kind="lesson", project_id=a.project_id)}
            cards = [c for c in cards if c["item_id"] in mine]
        out += [c | {"kind": "lesson"} for c in cards]
    if a.kind != "lesson" and not lesson_filter:
        rows = [m for m in svc.memory(kind=a.kind, project_id=a.project_id) if m["kind"] != "lesson"]
        if a.query:
            q = a.query.lower()
            rows = [m for m in rows if q in (m.get("title", "") + " " + m.get("body", "")).lower()]
        for m in rows[:max(0, a.limit - len(out))]:
            body = m.get("body") or ""
            out.append({k: m.get(k) for k in ("item_id", "kind", "title", "status", "session", "created_at")}
                       | {"body": body[:300]} | ({"truncated": True} if len(body) > 300 else {}) | _basis(m)
                       | _evidence_view(m.get("evidence_status")))
    return out[:a.limit]


def _evidence_view(st: dict | None) -> dict:
    if not st:
        return {}
    return {"evidence_status": st | {"details": [d | {"reasons": [reason_text(r) for r in d["reasons"]]} for d in st["details"]]}}


# ------------------------------------------------------------------------------------------ 研究项目
class ProjectDescribeArgs(_Args):
    project_id: str | None = Field(None, description="不给就列出全部项目")
    revision: int | None = Field(None, description="只看旧的某一版写了什么目标与备注")
    limit: int = Field(8, ge=1, le=30, description="每一类最多列几条")


@tool("project_describe", """看研究项目：一项要接着做一段时间的研究，目标与做过的事放在一起，换会话、换一家客户端都能接着做。项目是可选的，
没有也不影响任何操作。不给编号就列出全部；给了编号，返回现在的目标与备注、改过几版，以及挂着的运行、实验、对照、研究记忆各有多少、
最要紧的几条。接着做以前的研究之前先看它；要全部的，用 run_list、memory_search 带上 project_id。""")
def _project_describe(svc, a: ProjectDescribeArgs):
    if a.project_id:
        for limit in range(a.limit, 0, -1):          # 一次返回不下，就每一类少列几条：总数还在，不会截成半截
            p = svc.project(a.project_id, revision=a.revision, limit=limit)
            if len(json.dumps(p, ensure_ascii=False)) <= MAX_RESULT_CHARS:
                break
        return p
    rows = svc.projects()
    return {"total": len(rows), "projects": [p | {"goal": p["goal"][:120]} for p in rows[:20]]}


class ProjectUpdateArgs(_Args):
    action: Literal["create", "revise", "link", "unlink"]
    project_id: str | None = Field(None, description="除了 create 都要给")
    title: str | None = Field(None, description="create 必填；revise 时只在要改它的时候给，goal、notes 同理")
    goal: str | None = Field(None, description="研究要回答什么问题、达到什么目的；create 必填")
    notes: str | None = Field(None, description="给接着做的人：约束、现在做到哪、下一步")
    base_revision: int | None = Field(None, description="revise 必填：你看到的是第几版（project_describe 的 revision）")
    reason: str | None = Field(None, description="revise、unlink 必填：为什么")
    ref_kind: Literal["run", "experiment", "comparison", "memory"] | None = Field(None, description="link、unlink 必填")
    ref_id: str | None = Field(None, description="link、unlink 必填：它的编号")


@tool("project_update", """建一个研究项目（create）、改它的目标与备注（revise），或者把已有的运行、实验、对照、研究记忆挂上去（link）、取消（unlink）。
项目是可选的：只有要跨会话接着做的研究才需要，单次的任务不用建。改的历史都留着；revise 时别人先改过会被拒，看过最新的一版再改。
新提交的运行、对照、记忆不用再 link：在 run_submit、compare_runs、memory_add 里带上 project_id 就挂上了。""", effect="write")
def _project_update(svc, a: ProjectUpdateArgs):
    if a.action == "create":
        p = svc.create_project(a.title or "", a.goal or "", a.notes or "")
    elif not a.project_id:
        raise ValueError(f"{a.action} 要给 project_id；有哪些项目用 project_describe 看")
    elif a.action == "revise":
        p = svc.revise_project(a.project_id, base_revision=a.base_revision, reason=a.reason or "", title=a.title, goal=a.goal,
                               notes=a.notes)
    elif a.ref_kind and a.ref_id:
        return svc.link_project(a.project_id, a.ref_kind, a.ref_id, reason=a.reason or "", unlink=a.action == "unlink")
    else:
        raise ValueError(f"{a.action} 要给 ref_kind 与 ref_id")
    return {k: p[k] for k in ("project_id", "title", "revision")}


# ------------------------------------------------------------------------------------------ 研究团队
TEAM = ("研究团队：宿主（你）生成与运行代理；平台记委派与回报，核对引用、预算与不变条件。")


class TeamViewArgs(_Args):
    roles: bool = Field(False, description="看名册：长期的角色模板（registered）、候选（candidate）、现场定义的临时角色（temporary），各带用过几次")
    role: str | None = Field(None, description="看一个角色的完整定义：职责、边界、输入、能力与技能、权限、默认预算、产出、成功与失败的标准、委派策略、何时停、交回谁")
    delegation_id: str | None = Field(None, description="子代理接手时用：读这次委派的完整说明（目标、为什么、能用的、不许变的、预算、向谁回报、附几条相关经验）")
    project_id: str | None = Field(None, description="看一个研究项目里的团队：有哪些代理、谁委派了谁、各自最后一次回报")
    instance_id: str | None = Field(None, description="看一个代理实例：收到过哪些委派、回报过什么、还剩多少预算")
    detail: bool = Field(False, description="project_id 时：带上每次委派与回报的要点")
    timeline: bool = Field(False, description="project_id 时：按时间排的委派与回报，看一次研究是怎样组织起来的")


@tool("team_view", """研究团队的名册与协作记录。roles=true 列出名册（组队之前先看；没有合适的角色，可以在 team_delegate 里现场定义一个）；
role 看一个角色的完整定义；delegation_id——子代理接手时先读它；project_id——看团队的现状，或回放协作过程（timeline）；
instance_id——看一个代理实例。""")
def _team_view(svc, a: TeamViewArgs):
    if a.role:
        r = svc.team_role(a.role)
        return {"role": r["doc"], "status": r["status"], "source": r["source"], "version": r["version"], "history": r["history"][-5:]}
    if a.roles:
        return [{k: r.get(k) for k in ("role", "title", "summary", "status", "version", "usage", "error") if r.get(k) is not None}
                for r in svc.team_roles()]
    if a.delegation_id:
        return svc.team_brief(a.delegation_id)
    if a.instance_id:
        return svc.team_instance(a.instance_id)
    if a.project_id:
        if a.timeline:
            return {"project_id": a.project_id, "events": svc.team_timeline(a.project_id)}
        return svc.team_view(a.project_id, detail=a.detail)
    raise ValueError("给 roles、role、delegation_id、project_id 或 instance_id 之一")


class TeamDelegateArgs(_Args):
    project_id: str = Field(description="研究项目：团队的委派与回报都挂在它下面（没有就先 project_update 建一个）")
    from_instance: str = Field("user", description="谁在委派：你自己的代理实例编号（agt-…）；用户直接交给主代理时写 user")
    delegation: dict[str, Any] = Field(description="Delegation.v1：role（角色）、objective（要解决什么）、why（为什么要这个代理）、inputs、resources、"
                                                   "invariants（不许改变的条件）、budget{runs,cpu_minutes,gpu_hours,tool_calls,tokens,wall_minutes,depth}、"
                                                   "permissions{may:[read|run.cpu|run.gpu|memory.write|project.write|asset.register|team.delegate|role.define],must_not:[给人读的话]}、"
                                                   "success_criteria、done_when、stop_when、help_when、replaces（这次替代的旧委派：旧的不再占预算）、"
                                                   "based_on（依据的回报、运行、对照、记忆编号）、rationale（为什么这样决定）、lessons_considered（查过的经验编号）")
    define_role: dict[str, Any] | None = Field(None, description="现场定义一个临时角色（RoleTemplate.v1：role、title、summary、responsibilities、"
                                                                 "expected_outputs、success_criteria、termination_conditions 等），名册里没有合适的时用")
    to_instance: str | None = Field(None, description="接着给已有的同一个代理派新任务时写它的实例编号；不给就生出一个新实例")


@tool("team_delegate", """记一次委派，需要时生出新的代理实例，返回委派编号（dlg-…）与实例编号（agt-…）。在你用宿主的子代理机制生成子代理之前调用，
把委派编号写进给子代理的指令。平台核对：角色在名册里、上级的委派策略允许；预算不超过你还没分出去的（超了按剩下的给并说明）；
权限只收紧；你的不变条件自动传下去；依据里的编号都存在。""", effect="write")
def _team_delegate(svc, a: TeamDelegateArgs):
    return svc.team_delegate(a.project_id, a.delegation, from_instance=a.from_instance, define_role=a.define_role, to_instance=a.to_instance)


class TeamReportArgs(_Args):
    delegation_id: str = Field(description="回报的是哪一次委派")
    report: dict[str, Any] = Field(description="AgentReport.v1：status（done/partial/blocked/failed/needs_help/needs_user）、work_done、methods、"
                                               "results（带数字）、evidence{runs,comparisons,artifacts,memory,reports,files}、"
                                               "compute{runs,cpu_seconds,gpu_hours,tool_calls,tokens,wall_seconds}、uncertainty、next_steps、"
                                               "hand_back（建议交回哪个角色）、lessons_used[{item_id,verdict:helped|no_effect|not_applicable|contradicted|considered,note}]、"
                                               "new_lessons、roles_worth_keeping、questions_for_user")


@tool("team_report", """回报一次委派的结果：做了什么、方法、结果、证据（运行、对照、产物、研究记忆的编号；平台外的文件由平台算摘要）、
花了多少、还有什么不确定、建议下一步。用过的经验在 lessons_used 里写明管不管用：以后的研究团队查经验时会看到。
引用了实验库里没有的编号会被拒绝；超出委派给的预算会如实标出来。""", effect="write")
def _team_report(svc, a: TeamReportArgs):
    return svc.team_report(a.delegation_id, a.report)
