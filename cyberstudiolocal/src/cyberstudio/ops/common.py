"""算子上下文：读取输入、登记产物（含来源与证据类型）、发事件、进度、取消、指标。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..config import Principal, environment_lock
from ..ids import digest
from ..schemas import EVIDENCE_RANK, PLATFORM_EVENT_PREFIXES, event_type_ok


class Cancelled(Exception):
    pass


class Superseded(Exception):
    """这个尝试已经不是当前的了：运行被接管、或者已经终结。它的结果不收，也不再往下做。"""


class JobUnconfirmed(Exception):
    """作业停没停，现在确认不了。不算失败，也不能另起一个：等 cyber recover 再核对。分两种：
    unreachable 连不上主机（失联）；不然是主机连得上，却认不清这个作业怎么样了（状态未知）。
    again：再核对就可能弄清楚（例如主机连得上了）；不然要人去看，再用 recover --confirm-stopped 说它停了。"""

    def __init__(self, reason: str, host: str, job: str, *, again: bool = True, unreachable: bool = False):
        self.reason, self.host, self.job, self.again, self.unreachable = reason, host, job, again, unreachable
        super().__init__(reason)


class OpFailure(Exception):
    """算子内可预期的失败（输入不兼容、任务失败等），带字段级信息与回交团队。"""

    def __init__(self, category: str, message: str, fields: list | None = None, return_to: str = ""):
        self.category, self.message, self.fields, self.return_to = category, message, fields or [], return_to
        super().__init__(message)


def adapter_event(type_: str, payload: Any) -> tuple[str, dict]:
    """适配器发来的事件：平台自己的事件类型（运行、作业、预算的状态）不许冒充，改记为 log，原类型留在内容里。"""
    body = payload if isinstance(payload, dict) else {"value": payload}
    if event_type_ok(type_) and not type_.startswith(PLATFORM_EVENT_PREFIXES):
        return type_, body
    return "log", {"message": f"适配器发来的事件 {type_}", "type": type_, "payload": body}


@dataclass
class OpContext:
    store: Any
    principal: Principal
    run_id: str
    attempt: int
    node: str
    seed: int
    config: dict
    inputs: dict[str, str]                      # 输入名 -> artifact_id
    manifest: dict
    algo_ref: str
    code_digest: str
    core_build: str = ""
    adapter: str = "python"                     # 怎么执行的：builtin、python、cmd、cmd-remote
    runtime_digest: str = ""
    outputs: dict[str, str] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    metric_units: dict[str, str] = field(default_factory=dict)
    train_calls: int = 0
    cost: dict[str, float] = field(default_factory=dict)
    job: dict | None = None                     # 以前的尝试起的、这次要接回来的作业（ops/jobs.py 的句柄）
    _progress_cb: Any = None

    # ------------------------------------------------------------- inputs
    def has(self, name: str) -> bool:
        return name in self.inputs and bool(self.inputs[name])

    def art(self, name: str) -> dict:
        aid = self.inputs.get(name)
        if not aid:
            raise OpFailure("invalid_input", f"缺少输入 {name}", [{"field": f"inputs.{name}", "message": "必需"}])
        a = self.store.artifact(aid)
        if a is None:
            raise OpFailure("integrity", f"输入产物 {aid} 不存在")
        ok, why = self.store.verify_artifact(aid)
        if not ok:
            raise OpFailure("integrity", f"输入产物 {aid} 校验失败：{why}")
        return a

    def json(self, name: str) -> Any:
        self.art(name)
        return self.store.read_json(self.inputs[name])

    def npz(self, name: str) -> dict:
        self.art(name)
        return self.store.read_npz(self.inputs[name])

    def input_evidence(self) -> tuple[str | None, bool]:
        """输入中最弱的证据类型，以及祖先链是否含 fixture。"""
        kinds, fixture = [], False
        for aid in self.inputs.values():
            if not aid:
                continue
            a = self.store.artifact(aid)
            if a:
                kinds.append(a["evidence_kind"])
                fixture = fixture or a["evidence_kind"] == "fixture" or a["provenance"].get("fixture_lineage", False)
        if not kinds:
            return None, False
        return min(kinds, key=lambda k: EVIDENCE_RANK[k]), fixture

    # ------------------------------------------------------------- outputs
    def put(self, name: str, kind: str, payload: Any, *, evidence_kind: str | None = None, content_schema: str = "",
            media_type: str | None = None, visibility: str = "public", summary: dict | None = None,
            parents: dict[str, str] | None = None) -> str:
        from ..ops import is_formal
        from ..registry import RESERVED_KINDS
        formal = is_formal(self.manifest.get("algorithm_id") or "")
        if not formal and kind in RESERVED_KINDS:
            raise OpFailure("denied", f"非正式算法不能产出保留类型 {kind}", return_to=self.manifest.get("owner", ""))
        weakest, fixture_lineage = self.input_evidence()
        ev = evidence_kind or self.manifest.get("evidence_kind") or weakest or "fixture"
        if not formal and ev == "real":
            ev = "sim" if weakest in ("sim", "real") else (weakest or "fixture")   # 非正式算法不能自称真机证据
        prov = {"algorithm": self.algo_ref, "code_digest": self.code_digest, "core_build": self.core_build,
                "adapter": self.adapter, "runtime_digest": self.runtime_digest,
                "env_lock": digest(environment_lock()), "config_digest": digest(self.config),
                "input_digests": {k: (self.store.artifact(v) or {}).get("sha256", "") for k, v in self.inputs.items() if v},
                "seed": self.seed, "evidence_kind": ev, "fixture_lineage": bool(fixture_lineage or ev == "fixture"),
                "principal": self.principal.name}
        par = parents if parents is not None else {k: v for k, v in self.inputs.items() if v}
        env = self.store.put_artifact(kind=kind, payload=payload, run_id=self.run_id, attempt=self.attempt,
                                      node=self.node, output_name=name, evidence_kind=ev, provenance=prov,
                                      parents=par, content_schema=content_schema, visibility=visibility,
                                      media_type=media_type, summary=summary)
        self.outputs[name] = env["artifact_id"]
        return env["artifact_id"]

    # ------------------------------------------------------------- events / progress
    def emit(self, type_: str, payload: dict | None = None) -> None:
        """算子发事件。非正式算法发不了平台自己的事件类型（见 adapter_event）。"""
        from ..ops import is_formal
        if not is_formal(self.manifest.get("algorithm_id") or ""):
            type_, payload = adapter_event(type_, payload or {})
        self.platform_event(type_, payload)

    def platform_event(self, type_: str, payload: dict | None = None) -> None:
        """平台自己的代码替算子记事件（作业的启动、显卡、终止等）。"""
        self.store.add_event(self.run_id, self.attempt, type_, self.node, payload or {})

    def log(self, msg: str, **kw) -> None:
        self.emit("log", {"message": msg, **kw})

    def progress(self, frac: float, msg: str = "") -> None:
        if self._progress_cb:
            self._progress_cb(frac, msg)

    def check_cancel(self) -> None:
        r = self.store.q1("SELECT status, current_attempt, cancel_requested FROM runs WHERE run_id=?", (self.run_id,))
        if r and (r["status"], r["current_attempt"]) != ("running", self.attempt):
            raise Superseded()
        if r and r["cancel_requested"]:
            raise Cancelled()

    def metric(self, key: str, value: Any, unit: str = "") -> None:
        self.metrics[key] = value
        if unit:
            self.metric_units[key] = unit

    def add_cost(self, key: str, amount: float) -> None:
        self.cost[key] = self.cost.get(key, 0.0) + float(amount)
