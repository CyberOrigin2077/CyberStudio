"""执行引擎：submitted → running → succeeded / failed / cancelled。

- 幂等：同一 idempotency_key 再次提交返回既有 run_id（不重复扣预算）；
- 重试复用 run_id、增加 attempt；中断后从持久状态恢复：任一尝试中已成功落盘的节点直接复用；
- 作业停没停确认不了时（ops/jobs.py 的 JobUnconfirmed），尝试与节点记成 lost、unknown 或 cancelling，运行仍是 running、不重新提交，等 recover 再核对；
- 产物落盘并校验后才登记节点成功；取消与迟到事件保留在事件日志；
- 运行前核对代码：实现自己的内容与登记的不符，什么身份都拒绝；核心构建没有登记过，只有平台身份能继续（登记并留痕）；
  两者都要和提交时的运行锁一致（integrity）。
"""
from __future__ import annotations

import json
import os
import shlex
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from contextlib import contextmanager, suppress
from datetime import datetime
from typing import get_args

from . import ops, registry
from .config import Principal, hardware_fingerprint
from .graph import DIGESTS, cache_key, plan as make_plan, scope_of
from .ids import canon_json, digest, new_id, utcnow
from .ops import BUILTINS, jobs
from .ops.common import Cancelled, JobUnconfirmed, OpContext, OpFailure, Superseded
from .ops.external import call_python, call_subprocess
from .schemas import EVIDENCE_RANK, FailureInfo, RunResult, RunSpec
from .security import PermissionDenied, allowed, check
from .store import RecordError, check_record
from .targets import TargetError

TERMINAL = ("succeeded", "failed", "cancelled")
# 尝试与节点的状态，都是作业停没停还没确认：lost 连不上主机（失联）；unknown 主机连得上，认不清作业怎么样了；cancelling 已经请求停止
UNCONFIRMED = ("lost", "unknown", "cancelling")
RENEW_S, STALE_S = 30.0, 600.0           # worker 多久续一次租；别的主机上的 worker 多久没续租就当它不在了


def submit(store, principal: Principal, spec: RunSpec | dict, *, mode: str = "full", nodes: list[str] | None = None,
           base_run: str | None = None, pins: dict | None = None, idempotency_key: str | None = None,
           experiment_id: str | None = None, arm: str | None = None) -> dict:
    check(store, principal, "run.submit")
    spec = spec if isinstance(spec, RunSpec) else RunSpec.model_validate(spec)
    if idempotency_key:
        prev = store.run_by_key(idempotency_key)
        if prev:
            store.add_event(prev["run_id"], prev["current_attempt"], "run.duplicate", "",
                            {"idempotency_key": idempotency_key, "by": principal.name})
            return {"run_id": prev["run_id"], "duplicate": True, "status": prev["status"], "plan": prev["plan"]}
    p = make_plan(store, principal, spec, mode=mode, nodes=nodes, base_run=base_run, pins=pins, strict_budget=False)
    if not p["ok"]:
        return {"run_id": None, "duplicate": False, "status": "rejected", "plan": p, "errors": p["errors"]}
    run_id = new_id("run")
    spec_d = spec.model_dump(mode="json")
    try:
        store.create_run({"run_id": run_id, "experiment_id": experiment_id, "arm": arm, "seed": spec.seed,
                          "title": spec.title, "pipeline": spec.pipeline, "mode": mode, "status": "submitted",
                          "spec_json": spec_d, "spec_sha": digest(spec_d), "plan_json": p, "lock_json": p["lock"],
                          "base_run": base_run, "idempotency_key": idempotency_key, "principal": principal.name,
                          "role": principal.role, "session": principal.session, "created_at": utcnow(),
                          "current_attempt": 1})
    except sqlite3.IntegrityError:
        # 同一幂等键的并发提交：另一进程已登记，返回既有运行
        prev = store.run_by_key(idempotency_key) if idempotency_key else None
        if prev is None:
            raise
        return {"run_id": prev["run_id"], "duplicate": True, "status": prev["status"], "plan": prev["plan"]}
    store.upsert_attempt(run_id, 1, status="submitted")
    store.add_event(run_id, 1, "run.submitted", "", {"mode": mode, "principal": principal.name,
                                                     "execute": p["summary"]["execute"],
                                                     "pinned": p["summary"]["pinned"],
                                                     "cache_hits": p["summary"]["cache_hits"]})
    rd = store.run_dir(run_id)
    (rd / "spec.json").write_text(canon_json(spec_d))
    (rd / "lock.json").write_text(canon_json(p["lock"]))
    resolved = json.loads(canon_json(spec_d))      # 复现用：算子锁定到版本，命名版本引用替换为具体产物
    for n in resolved["nodes"]:
        lk = p["lock"].get(n["id"]) or {}
        if lk.get("op"):
            n["op"] = lk["op"]
        for name, src in list((n.get("inputs") or {}).items()):
            if str(src).startswith("ref:"):
                n["inputs"][name] = f"artifact:{(lk.get('inputs') or {}).get(name, src)}"
    (rd / "spec.resolved.json").write_text(canon_json(resolved))
    cmd = f"cyber run {rd / 'spec.resolved.json'} --mode {mode}" + (f" --from-run {base_run}" if base_run else "") + \
          (f" --nodes {','.join(nodes)}" if nodes else "") + \
          "".join(f" --pin {k}={v}" for k, v in sorted((pins or {}).items()))
    (rd / "reproduce.sh").write_text(f"#!/bin/sh\n# 复现命令（同一锁定输入；非确定性节点会产生独立样本）\n{cmd}\n")
    return {"run_id": run_id, "duplicate": False, "status": "submitted", "plan": p}


def _pid_alive(pid: int | None) -> bool:
    """这台机器上有没有这个进程。僵尸不算：起它的进程（例如一直开着的 MCP 服务）没给它收尸，它也已经停了。"""
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    with suppress(FileNotFoundError):            # 没有 ps 的系统：看不出是不是僵尸，当它在
        return not subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.startswith("Z")
    return True


def _attempt(store, run: dict) -> dict:
    """运行现在的这次尝试。"""
    return next((a for a in store.attempts(run["run_id"]) if a["attempt"] == run["current_attempt"]), {})


def _executing(att: dict, stale_s: float = STALE_S) -> bool:
    """这次尝试有没有 worker 在执行：这台主机上的看进程在不在，别的主机上的看租约过期没有。"""
    if att.get("status") != "running":
        return False
    if att["host"] == socket.gethostname():
        return _pid_alive(att["worker_pid"])
    return bool(att["heartbeat_at"]) and time.time() - datetime.fromisoformat(att["heartbeat_at"]).timestamp() < stale_s


@contextmanager
def _lease(store, run_id: str, attempt: int):
    """执行期间续租。单独一个线程：节点在平台进程里算的时候、同步大文件的时候也续得上。"""
    over = threading.Event()

    def renew():
        while not over.wait(RENEW_S):
            with suppress(sqlite3.Error):            # 库正忙：下一次再续
                store.renew_lease(run_id, attempt)
    t = threading.Thread(target=renew, daemon=True)
    t.start()
    try:
        yield
    finally:
        over.set()
        t.join()


@contextmanager
def _ours(store, run_id: str, attempt: int):
    """写结果的事务：这个尝试还是当前的、运行也没有终结，才写得进去，不然抛 Superseded，什么也不写。给出运行的这一行。"""
    with store.tx() as c:
        row = c.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row["status"] in TERMINAL or row["current_attempt"] != attempt:
            raise Superseded()
        yield row


def _fault(node: str, stage: str) -> None:
    if os.environ.get("CYBER_ALLOW_FAULT_INJECT") != "1":     # 仅测试显式开启
        return
    f = os.environ.get("CYBER_FAULT_INJECT", "")
    if f == f"crash_after:{node}" and stage == "after":
        os._exit(137)


FAILURE_CATEGORIES = get_args(FailureInfo.model_fields["category"].annotation)


def _classify(exc: BaseException, node: str) -> dict:
    if isinstance(exc, (OpFailure, TargetError)):
        category, message = exc.category, str(exc.message)
        if category not in FAILURE_CATEGORIES:               # 算子自己起的类别：归到 op_error，原名留在说明里
            category, message = "op_error", f"[{category}] {message}"
        return {"category": category, "message": message, "node": node, "return_to": str(exc.return_to or ""),
                "fields": [x if isinstance(x, dict) else {"message": str(x)} for x in exc.fields]}
    if isinstance(exc, PermissionDenied):
        return {"category": "denied", "message": str(exc), "node": node, "fields": [], "return_to": ""}
    if isinstance(exc, Cancelled):
        return {"category": "cancelled", "message": "运行被取消", "node": node, "fields": [], "return_to": ""}
    return {"category": "op_error", "message": f"{type(exc).__name__}: {exc}", "node": node, "fields": [],
            "return_to": "", "traceback": traceback.format_exc()[-2000:]}


def _node_evidence(store, outs: dict, algo_ref: str = "") -> dict | None:
    """节点证据 = 其输出产物中最弱的证据类型 + 是否含 fixture 血缘。指标继承所属节点的证据。"""
    kinds, lineage = [], False
    for aid in (outs or {}).values():
        a = store.artifact(aid)
        if a:
            kinds.append(a["evidence_kind"])
            lineage = lineage or bool(a["provenance"].get("fixture_lineage"))
    if not kinds:
        return None
    return {"kind": min(kinds, key=lambda k: EVIDENCE_RANK[k]), "fixture_lineage": lineage, "algorithm": algo_ref}


def _integrity(store, principal: Principal, algo: dict, locked: dict, run_id: str = "", attempt: int = 0) -> None:
    """运行前核对要执行的代码：实现自己的内容、平台的核心构建、提交时的运行锁。对不上就拒绝（缓存与来源记录会失真）。"""
    ref, owner, builtin = algo["algo_ref"], algo["manifest"].get("owner", ""), algo["algorithm_id"] in BUILTINS

    def refuse(action: str, message: str, return_to: str = owner):
        store.log_access(principal, action, ref, False, message)
        raise OpFailure("integrity", message, return_to=return_to)

    if why := registry.gone(algo):
        refuse("run.code_changed", why)
    now = registry.code_now(store, algo)
    if now is None or not algo.get("code_digest"):
        refuse("run.code_changed", f"{ref} 登记时没有记下代码在哪里或代码的摘要，没法核对：请登记一个新版本")
    if now != algo["code_digest"]:
        if builtin:
            refuse("run.builtin_modified", f"正式算法 {ref} 的内容与登记的不符，版本号却没有变：要改算法就升它的版本号（平台身份登记），"
                                           "科研的改动请在 research/ 中以 research.* 候选登记", "platform")
        refuse("run.code_changed", f"{ref} 的代码已变化但版本号未变：请升级版本后重新登记")

    core = ops.core_build()
    if not store.has_core_build(core):
        if not allowed(principal, "registry.register:builtin"):
            refuse("run.core_unregistered", "平台的代码变了，这份核心构建还没有登记：由平台身份执行 cyber init 登记之后再运行", "platform")
        if store.add_core_build(core, ops.core_files(), principal.name):
            store.log_access(principal, "registry.core_build", core, True, "新的核心构建，平台身份运行时登记")
            store.add_event(run_id, attempt, "log", "", {"message": "平台的代码变了，登记了新的核心构建", "core_build": core[:12]})

    if any((locked.get(k) or "") != (algo.get(k) or "") for k in DIGESTS):
        refuse("run.code_changed", f"{ref} 的代码在提交之后变过，与运行锁不一致：请重新提交", "platform")


def run_principal(store, caller: Principal, run: dict) -> Principal:
    """恢复/重试/后台执行一律以提交者身份运行。调用者必须是提交者本人；平台可代为恢复科研运行（仍记科研额度）。"""
    if caller.name == run.get("principal"):
        return caller
    if caller.role == "platform" and caller.authenticated and run.get("role") in ("researcher", "platform"):
        return Principal(role=run["role"], session=run.get("session") or "", authenticated=True)
    store.log_access(caller, "run.resume", run.get("run_id", ""), False, "只能恢复/重试自己提交的运行")
    raise PermissionDenied("run.resume", caller, f"运行由 {run.get('principal')} 提交；只能恢复/重试自己提交的运行")


PRIVILEGED = ("platform", "auditor", "owner")


def _guard_inprocess(principal: Principal, algo: dict) -> None:
    """特权进程不在进程内执行非正式 Python 算法：它们能读取本进程的环境与凭据。请改为科研身份运行或 cmd: 子进程适配器。"""
    if algo["algorithm_id"] in BUILTINS or algo["manifest"]["entrypoint"].startswith("cmd:"):
        return
    if principal.role in PRIVILEGED:
        raise OpFailure("denied", f"特权身份 {principal.name} 不在进程内执行非正式 Python 算法 {algo['algo_ref']}；"
                                  "请以 researcher 身份运行，或把该算法登记为 cmd: 子进程适配器",
                        return_to=algo["manifest"].get("owner", ""))


def _check_outputs(algo: dict, outputs: dict, store) -> None:
    """非正式算法的输出名与产物类型必须与清单声明一致（防止冒充评测/审计/冻结等保留类型）。"""
    if algo["algorithm_id"] in BUILTINS:
        return
    declared = algo["manifest"].get("outputs", {})
    for name, aid in outputs.items():
        if name not in declared:
            raise OpFailure("denied", f"输出 {name} 未在清单中声明", return_to=algo["manifest"].get("owner", ""))
        a = store.artifact(aid)
        allowed = set(str(declared[name]).split("|"))
        if a is None or a["kind"] not in allowed:
            raise OpFailure("denied", f"输出 {name} 的产物类型 {a and a['kind']} 与清单声明 {sorted(allowed)} 不一致",
                            return_to=algo["manifest"].get("owner", ""))


def op_principal(caller: Principal, algo: dict) -> Principal:
    """非正式算法（ext.* / research.*）以科研级身份执行：不能借平台身份访问特权服务或平台预算。"""
    if algo["algorithm_id"] in BUILTINS or caller.role in ("researcher", "viewer"):
        return caller
    return Principal(role="researcher", session=caller.session or f"alg:{algo['algorithm_id']}", authenticated=True)


class RunBusy(ValueError):
    pass


def _claim(store, run_id: str, resume: bool) -> tuple[dict, int] | None:
    """原子认领执行权（BEGIN IMMEDIATE 事务内）：同一运行不会被两个 worker 同时执行。"""
    with store.tx() as c:
        row = c.execute("SELECT status, current_attempt FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        if row["status"] in TERMINAL and not resume:
            return None
        att = c.execute("SELECT * FROM attempts WHERE run_id=? AND attempt=?", (run_id, row["current_attempt"])).fetchone()
        if att is not None and _executing(dict(att)):
            raise RunBusy(f"运行 {run_id} 正由 {att['host']} 上的进程 {att['worker_pid']} 执行（attempt {row['current_attempt']}）")
        attempt = row["current_attempt"]
        prev = c.execute("SELECT MAX(attempt) m FROM attempts WHERE run_id=?", (run_id,)).fetchone()["m"] or 0
        if resume or (att is not None and att["status"] != "submitted"):       # 只有还没执行过的，才用原来的尝试号
            attempt = prev + 1
        now = utcnow()
        c.execute("INSERT OR IGNORE INTO attempts(run_id,attempt) VALUES(?,?)", (run_id, attempt))
        c.execute("UPDATE attempts SET status='running', started_at=?, heartbeat_at=?, worker_pid=?, host=? "
                  "WHERE run_id=? AND attempt=?", (now, now, os.getpid(), socket.gethostname(), run_id, attempt))
        c.execute("UPDATE runs SET status='running', current_attempt=?, started_at=COALESCE(started_at, ?) WHERE run_id=?",
                  (attempt, now, run_id))
    return store.run(run_id), attempt


def execute(store, principal: Principal, run_id: str, *, resume: bool = False) -> dict:
    run = store.run(run_id)
    if run is None:
        raise KeyError(run_id)
    principal = run_principal(store, principal, run)
    claimed = _claim(store, run_id, resume)
    if claimed is None:
        return run["result"] or {}
    run, attempt = claimed
    store.add_event(run_id, attempt, "attempt.started", "", {"pid": os.getpid(), "resume": attempt > 1,
                                                            "principal": principal.name,
                                                            "hardware": hardware_fingerprint()})
    try:
        with _lease(store, run_id, attempt):
            try:
                return _run_nodes(store, principal, run, attempt)
            except JobUnconfirmed as e:
                return _lost(store, run_id, attempt, e)
    except Superseded:                   # 迟到了：运行已经由别的尝试接手，或者有人终结了它
        now = store.run(run_id)
        store.add_event(run_id, attempt, "attempt.late_result", "", {"current_attempt": now["current_attempt"], "status": now["status"]})
        return {"run_id": run_id, "status": now["status"], "attempt": now["current_attempt"]} | (now["result"] or {})


def _earlier_job(store, run_id: str, node: str) -> dict | None:
    """以前的尝试给这个节点起的作业，还在跑或者已经成功结束：接回它。只认作业，不看缓存，也不看平台的代码变没变。"""
    h = jobs.handles(store.run_dir(run_id)).get(node)
    return h if h and jobs.settle(h) else None


def _run_nodes(store, principal: Principal, run: dict, attempt: int) -> dict:
    run_id = run["run_id"]
    spec = RunSpec.model_validate(run["spec"])
    for res, amt in spec.budget.items():
        store.ensure_ledger(f"run:{run_id}:{res}", f"run:{run_id}", res, float(amt), principal.name, "运行声明预算")

    p = run["plan"]
    rows = {r["id"]: r for r in p["nodes"]}
    done = store.completed_nodes(run_id)
    outputs: dict[str, dict] = {}
    metrics, units, costs = {}, {}, {}
    train_calls = 0
    produced_kinds = []
    metric_ev: dict[str, dict] = {}
    failure = None
    status = "succeeded"
    t_start = time.time()
    order = p["order"]
    n_exec = max(1, sum(1 for r in p["nodes"] if r["action"] == "execute"))
    k_exec = 0
    for nid in order:
        r = rows[nid]
        if r["action"] in ("skip",):
            continue
        if r["action"] == "pinned":
            outputs[nid] = r["pinned_outputs"] or {}
            if nid not in done:
                store.upsert_node(run_id, attempt, nid, status="pinned", op=r["algo_ref"], outputs_json=outputs[nid],
                                  started_at=utcnow(), ended_at=utcnow())
                store.add_event(run_id, attempt, "node.skipped", nid, {"reason": "pinned", "outputs": outputs[nid]})
            continue
        if nid in done:
            outputs[nid] = done[nid]["outputs"] or {}
            nev = _node_evidence(store, outputs[nid], r["algo_ref"] or "")
            for kk, vv in (done[nid].get("metrics") or {}).items():
                metrics[f"{nid}/{kk}"] = vv
                if nev:
                    metric_ev[f"{nid}/{kk}"] = nev
            if done[nid]["attempt"] != attempt:
                store.upsert_node(run_id, attempt, nid, status="succeeded", op=r["algo_ref"],
                                  outputs_json=outputs[nid], metrics_json=done[nid].get("metrics") or {},
                                  reused_from=f"{run_id}#a{done[nid]['attempt']}", started_at=utcnow(),
                                  ended_at=utcnow())
                store.add_event(run_id, attempt, "node.resumed", nid, {"from_attempt": done[nid]["attempt"],
                                                                      "outputs": outputs[nid]})
            k_exec += 1
            continue
        with _ours(store, run_id, attempt) as now:       # 取消检查
            if now["cancel_requested"]:
                status, failure = "cancelled", {"category": "cancelled", "message": "运行被取消", "node": nid}
                break
        algo = registry.load(store, r["algo_ref"])
        inputs = {}
        for name, src in r["inputs"].items():
            if src["from"] in ("artifact", "ref"):
                inputs[name] = src["artifact_id"]
            else:
                inputs[name] = (outputs.get(src["node"]) or {}).get(src["output"], "")
        store.update_run(run_id, current_node=nid, progress=k_exec / n_exec)
        store.upsert_node(run_id, attempt, nid, status="running", op=r["algo_ref"], started_at=utcnow())
        store.add_event(run_id, attempt, "node.started", nid, {"op": r["algo_ref"], "inputs": inputs})
        try:
            job = _earlier_job(store, run_id, nid) if attempt > 1 else None
            if job is None:
                _integrity(store, principal, algo, (run["lock"] or {}).get(nid) or {}, run_id, attempt)
            if algo["manifest"].get("stage") == "audit":       # 权限先于缓存：非 auditor 不能经缓存“执行”审计
                check(store, principal, "target.audit.run", algo["algo_ref"])
            _guard_inprocess(principal, algo)
            oprin = op_principal(principal, algo)
            cacheable = r["cache_policy"] == "reuse" or (r["cache_policy"] == "auto" and r["deterministic"])
            key = cache_key(store, algo, r["config"], inputs, r["seed"], scope_of(algo, r["config"], oprin))
            hit = store.cache_get(key) if cacheable and not r.get("force") and job is None else None
            if hit:
                outputs[nid] = hit["outputs"]
                nr = [x for x in store.node_runs(hit["run_id"]) if x["node"] == hit["node"] and x["status"] == "succeeded"]
                nm = (nr[-1].get("metrics") if nr else {}) or {}
                nev = _node_evidence(store, outputs[nid], r["algo_ref"] or "")
                for kk, vv in nm.items():
                    metrics[f"{nid}/{kk}"] = vv
                    if nev:
                        metric_ev[f"{nid}/{kk}"] = nev
                store.upsert_node(run_id, attempt, nid, status="succeeded", op=r["algo_ref"], cache_key=key,
                                  cache_hit=1, reused_from=hit["run_id"], outputs_json=hit["outputs"], metrics_json=nm,
                                  ended_at=utcnow())
                store.add_event(run_id, attempt, "node.cache_hit", nid, {"from_run": hit["run_id"],
                                                                        "outputs": hit["outputs"]})
                k_exec += 1
                continue
            last_prog = {"t": 0.0}

            def prog(frac, msg="", _nid=nid, _k=k_exec):
                now = time.time()
                if now - last_prog["t"] > 0.5:
                    last_prog["t"] = now
                    with _ours(store, run_id, attempt):
                        store.update_run(run_id, progress=(_k + max(0.0, min(1.0, frac))) / n_exec)
                        store.add_event(run_id, attempt, "node.progress", _nid, {"fraction": round(frac, 3), "message": msg})

            ctx = OpContext(store=store, principal=oprin, run_id=run_id, attempt=attempt, node=nid, seed=r["seed"],
                            config=r["config"], inputs=inputs, manifest=algo["manifest"], algo_ref=algo["algo_ref"],
                            code_digest=algo["code_digest"], core_build=algo["core_build"], job=job,
                            adapter="builtin" if algo["algorithm_id"] in BUILTINS else "python",
                            runtime_digest=algo["runtime_digest"], _progress_cb=prog)
            ep = algo["manifest"]["entrypoint"]
            if algo["algorithm_id"] in BUILTINS:
                BUILTINS[algo["algorithm_id"]]["fn"](ctx)
            elif ep.startswith("cmd:"):
                call_subprocess(ep, ctx)
            else:
                call_python(ep, ctx)
            outputs[nid] = dict(ctx.outputs)
            _check_outputs(algo, outputs[nid], store)
            for aid in ctx.outputs.values():
                ok, why = store.verify_artifact(aid)
                if not ok:
                    raise OpFailure("integrity", f"输出产物 {aid} 校验失败：{why}")
                a = store.artifact(aid)
                if a:
                    produced_kinds.append(a["evidence_kind"])
            train_calls += ctx.train_calls
            nev = _node_evidence(store, outputs[nid], r["algo_ref"] or "")
            for kk, vv in ctx.metrics.items():
                metrics[f"{nid}/{kk}"] = vv
                if nev:
                    metric_ev[f"{nid}/{kk}"] = nev
            units.update({f"{nid}/{kk}": vv for kk, vv in ctx.metric_units.items()})
            for kk, vv in ctx.cost.items():
                costs[kk] = costs.get(kk, 0.0) + vv
            with _ours(store, run_id, attempt):
                store.upsert_node(run_id, attempt, nid, status="succeeded", op=r["algo_ref"], cache_key=key,
                                  outputs_json=outputs[nid], metrics_json=ctx.metrics, ended_at=utcnow())
                if cacheable and job is None:        # 接回来的是照当时的执行环境跑的，不按现在算的键存
                    store.cache_put(key, r["algo_ref"], nid, outputs[nid], run_id)
                store.add_event(run_id, attempt, "node.succeeded", nid, {"outputs": outputs[nid], "metrics": ctx.metrics,
                                                                        "train_calls": ctx.train_calls})
            k_exec += 1
            _fault(nid, "after")
        except BaseException as exc:  # noqa: BLE001
            if isinstance(exc, (KeyboardInterrupt, SystemExit, JobUnconfirmed, Superseded)):
                raise
            failure = _classify(exc, nid)
            status = "cancelled" if failure["category"] == "cancelled" else "failed"
            with _ours(store, run_id, attempt):
                store.upsert_node(run_id, attempt, nid, status=status, op=r["algo_ref"], error_json=failure, ended_at=utcnow())
                store.add_event(run_id, attempt, "node.failed", nid, {k: v for k, v in failure.items() if k != "traceback"})
                if failure["category"] == "denied":
                    store.add_event(run_id, attempt, "access.denied", nid, {"message": failure["message"]})
            break

    # 汇总：同名指标唯一时去掉节点前缀，方便对照引用
    flat = dict(metrics)
    short: dict[str, list] = {}
    for k in metrics:
        short.setdefault(k.split("/", 1)[1], []).append(k)
    for s, ks in short.items():
        if len(ks) == 1:
            flat[s] = metrics[ks[0]]
    ledger_cost = {}
    for e in store.ledger_entries(run_id=run_id):
        if e["kind"] == "debit":
            res = e["ledger_id"].rsplit(":", 1)[-1]
            if e["ledger_id"].startswith("target:"):
                ledger_cost[res] = ledger_cost.get(res, 0.0) + e["amount"]
    cost = costs | ledger_cost | {"wall_s": round(time.time() - t_start, 3)}
    out_ids = {a for outs in outputs.values() for a in (outs or {}).values() if a}
    all_kinds = [a["evidence_kind"] for a in (store.artifact(x) for x in out_ids) if a] or produced_kinds
    kinds_sorted = sorted(set(all_kinds), key=lambda k: -EVIDENCE_RANK[k])
    ev = min(all_kinds, key=lambda k: EVIDENCE_RANK[k]) if all_kinds else None
    for s_, ks in short.items():
        if len(ks) == 1 and ks[0] in metric_ev:
            metric_ev[s_] = metric_ev[ks[0]]
    result = {"schema_version": "RunResult.v1", "run_id": run_id, "status": status, "attempt": attempt,
              "outputs": {f"{n}.{o}": a for n, outs in outputs.items() for o, a in (outs or {}).items()},
              "metrics": flat, "metric_units": units, "metric_evidence": metric_ev, "evidence_kind": ev,
              "evidence_kinds": kinds_sorted, "cost": cost,
              "failure": failure and {k: v for k, v in failure.items() if k != "traceback"},
              "train_calls": train_calls}
    try:
        check_record(RunResult, result, f"运行 {run_id} 的结果")
    except RecordError as e:        # 算子交来的内容不合结构定义：如实记成失败，不能让运行停在 running
        status = "failed"
        failure = {"category": "integrity", "message": str(e), "node": "", "fields": [], "return_to": "platform"}
        result = {"schema_version": "RunResult.v1", "run_id": run_id, "status": status, "attempt": attempt,
                  "outputs": result["outputs"], "failure": failure}
    _finish(store, run_id, attempt, status, result, error=(failure or {}).get("message"),
            event={"train_calls": train_calls, "failure": result["failure"], "evidence_kind": ev},
            progress=1.0 if status == "succeeded" else None, evidence_kind="+".join(kinds_sorted) or None)
    return result


def _finish(store, run_id: str, attempt: int, status: str, result: dict | None = None, *, error: str | None = None,
            attempt_status: str = "", event: dict | None = None, **fields) -> None:
    """终结一个运行：唯一的出口，以后预算的结算也挂在这里。不是当前的尝试、运行已经终结了的，拒收（Superseded）。"""
    with _ours(store, run_id, attempt), store.tx() as c:
        store.update_run(run_id, status=status, ended_at=utcnow(), current_node=None, result_json=result, **fields)
        store.upsert_attempt(run_id, attempt, status=attempt_status or status, ended_at=utcnow(), error=error)
        c.execute("UPDATE node_runs SET status=?, ended_at=? WHERE run_id=? AND attempt=? AND status IN ('running','lost','unknown','cancelling')",
                  (status, utcnow(), run_id, attempt))          # 没有了结的节点，跟着运行了结
        store.add_event(run_id, attempt, "run.finished", "", {"status": status} | (event or {}))
    if result:
        (store.run_dir(run_id) / "result.json").write_text(canon_json(result))


def _lost(store, run_id: str, attempt: int, e: JobUnconfirmed, node: str = "") -> dict:
    """作业停没停确认不了：尝试与节点记成 UNCONFIRMED 里的一种，写明下一步做什么。运行不终结，也不重新提交。"""
    with _ours(store, run_id, attempt) as run:
        node = node or run["current_node"] or ""
        state = "cancelling" if run["cancel_requested"] else "lost" if e.unreachable else "unknown"
        why = {"cancelling": "已经请求取消，还没确认作业停下来", "lost": "作业可能还在跑，所以没有重新提交",
               "unknown": "认不清这个作业怎么样了，所以没有重新提交"}[state]
        if e.again:
            then = f"{'连得上那台主机之后，' if e.unreachable else ''}再核对一次（加 --detach 在后台接着做）：{_recover_command(run)}"
        else:
            then = f'看清楚它确实停了之后，执行：cyber --as platform recover --confirm-stopped {run_id} --reason "怎么确认的"'
        said = f"{e.reason}。{why}。{then}"
        store.upsert_attempt(run_id, attempt, status=state, error=said)
        if node:
            store.upsert_node(run_id, attempt, node, status=state, error_json={"category": "unavailable", "message": said})
        store.add_event(run_id, attempt, "job.stop_unconfirmed", node, {"host": e.host, "job": e.job, "reason": e.reason, "state": state})
        if state == "lost":
            store.add_event(run_id, attempt, "attempt.lost", node, {"message": said})
    return {"run_id": run_id, "status": "running", "attempt": attempt, "unconfirmed": state,
            "failure": {"category": "unavailable", "message": said, "node": node}}


def _recover_command(run) -> str:
    """恢复这个运行要执行的命令：用提交它的身份。"""
    who = (run["principal"] or "").partition("@")[0]
    return ("cyber" + (f" --as {who}" if who not in ("", "researcher") else "")
            + (f" --session {shlex.quote(run['session'])}" if run["session"] else "") + " recover")


def stuck(store, run: dict) -> str:
    """运行停在失联、或者停止还没确认：怎么回事，下一步做什么。没有卡住就是空串。"""
    att = _attempt(store, run) if run["status"] == "running" else {}
    return (att["error"] or "") if att.get("status") in UNCONFIRMED else ""


def run_sync(store, principal, spec, **kw) -> dict:
    sub = submit(store, principal, spec, **kw)
    if sub["status"] == "rejected":
        return {"submitted": sub, "result": None}
    if sub["duplicate"]:
        return {"submitted": sub, "result": store.run(sub["run_id"])["result"]}
    return {"submitted": sub, "result": execute(store, principal, sub["run_id"])}


def spawn_worker(store, run_id: str, resume: bool = False, principal: Principal | None = None) -> int:
    """后台执行：worker 继承提交者身份（角色/会话），而不是重新从环境变量解析。"""
    log = open(store.run_dir(run_id) / "worker.log", "ab")
    args = [sys.executable, "-m", "cyberstudio.cli", "--home", str(store.home), "worker", run_id] + \
        (["--resume"] if resume else [])
    env = os.environ.copy()
    run = store.run(run_id) or {}
    role = principal.role if principal else run.get("role")
    if role:
        env["CYBER_ROLE"] = role + (f":{principal.team}" if principal and principal.team else "")
    sess = principal.session if principal else run.get("session")
    if sess:
        env["CYBER_SESSION"] = sess
    if role not in PRIVILEGED:      # 非特权身份的 worker 不得携带任何特权凭据
        env.pop("CYBER_TOKEN", None)
        env["CYBER_STRICT_TOKENS"] = "1"
    env.pop("CYBER_FAULT_INJECT", None)
    p = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=env)
    return p.pid


def cancel(store, principal: Principal, run_id: str) -> dict:
    run = store.run(run_id)
    if run is None:
        raise KeyError(run_id)
    if run["principal"] != principal.name:
        check(store, principal, "run.cancel:any", run_id)
    if run["status"] in TERMINAL:
        return {"run_id": run_id, "status": run["status"], "note": "已终止"}
    with store.tx():
        store.update_run(run_id, cancel_requested=1)
        store.add_event(run_id, run["current_attempt"], "run.cancel_requested", "", {"by": principal.name})
        run = store.run(run_id)
        if run["status"] == "submitted":
            _finish(store, run_id, run["current_attempt"], "cancelled")
            return {"run_id": run_id, "status": "cancelled"}
    out = {"run_id": run_id, "status": "cancel_requested"}
    if _executing(_attempt(store, run)):
        return out
    return out | {"note": f"现在没有进程在执行它，要停掉它的作业，再执行：{_recover_command(run)}"}


def recover(store, principal: Principal, *, resume: bool = True, detach: bool = False, stale_s: float = STALE_S) -> list[dict]:
    """核对没有终结、也没有 worker 在执行的运行。先弄清它起的作业停没停：
    说不准的（连不上主机、认不出进程）如实记下，不重新提交，下次再核对；
    请求过取消的、不续跑的（resume=False），停掉作业，确认停了才终结；
    其余的以提交者身份开新的尝试接着做，主机上的作业还在跑、或者已经跑完的接回来，本机的停掉重跑。
    只处理调用者有权恢复的运行。detach：核对完就返回，接着做的放到后台。"""
    check(store, principal, "run.recover")
    out = []
    for run in store.runs(limit=1000, status="running"):
        if _executing(_attempt(store, run), stale_s):
            continue
        try:
            row = _recover_one(store, principal, run, resume, detach)
        except PermissionDenied as e:
            row = {"action": "skipped", "reason": e.reason}
        except (RunBusy, Superseded):
            row = {"action": "skipped", "reason": "别的进程刚刚接手了它"}
        out.append({"run_id": run["run_id"]} | row)
    return out


def _recover_one(store, principal: Principal, run: dict, resume: bool, detach: bool) -> dict:
    run_id, attempt, owner = run["run_id"], run["current_attempt"], run_principal(store, principal, run)
    status = "cancelled" if run["cancel_requested"] else None if resume else "failed"        # 要终结成什么
    for node, h in jobs.handles(store.run_dir(run_id)).items():
        try:
            if h.get("phase") in jobs.OPEN:
                jobs.settle(h, keep=status is None)
                if status:
                    store.add_event(run_id, attempt, "job.killed", node, {"host": h["host"], "job": h["job"], "reason": status})
        except JobUnconfirmed as e:
            lost = _lost(store, run_id, attempt, e, node)
            return {"action": lost["unconfirmed"], "reason": lost["failure"]["message"]}
    gone = "worker 进程不存在（中断）"
    store.upsert_attempt(run_id, attempt, status="interrupted", ended_at=utcnow(), error=gone)
    store.add_event(run_id, attempt, "attempt.interrupted", "", {"pid": _attempt(store, run).get("worker_pid"),
                                                                 "detected_by": principal.name})
    if status:
        failure = {"category": "cancelled", "message": "中断前已请求取消，恢复时按取消处理"} if status == "cancelled" else \
            {"category": "interrupted", "message": "worker 中断，已明确终止"}
        _finish(store, run_id, attempt, status, {"schema_version": "RunResult.v1", "run_id": run_id, "status": status,
                                                 "attempt": attempt, "failure": failure},
                attempt_status="interrupted", error=gone, event={"failure": failure})
        return {"action": "cancelled" if status == "cancelled" else "terminated"}
    if detach or owner.role != principal.role:
        # 代为恢复其他身份的运行，也放到独立 worker 进程、以提交者身份执行（不在本特权进程内运行其代码）
        return {"action": "resumed_in_worker", "pid": spawn_worker(store, run_id, resume=True, principal=owner), "as": owner.name}
    res = execute(store, owner, run_id, resume=True)
    if res.get("unconfirmed"):
        return {"action": res["unconfirmed"], "reason": res["failure"]["message"]}
    return {"action": "resumed", "status": res["status"], "attempt": res["attempt"], "as": owner.name}


def confirm_stopped(store, principal: Principal, run_id: str, reason: str) -> dict:
    """人工出口：平台身份说这个运行的作业确实停了。释放它预留的显卡，终结运行；要再做一遍用 retry。
    看得见作业还在跑、或者已经成功结束的，不照办。"""
    check(store, principal, "run.recover:confirm", run_id)
    run = store.run(run_id)
    if run is None:
        raise KeyError(run_id)
    if not reason.strip():
        raise ValueError("要写明怎么确认的：--reason <理由>")
    att = _attempt(store, run)
    if run["status"] == "running" and _executing(att):
        raise RunBusy(f"运行 {run_id} 正由 {att['host']} 上的进程 {att['worker_pid']} 执行")
    left = [h for h in jobs.handles(store.run_dir(run_id)).values() if h.get("phase") in jobs.OPEN]
    if run["status"] != "running" and not left:
        raise ValueError(f"运行 {run_id} 已经了结（{run['status']}），没有要确认的作业")
    for h in left:
        with suppress(JobUnconfirmed):
            if (state := jobs.reconcile(h)) != "stopped":
                how = (f"接着做：{_recover_command(run)}；不要它了，先 cyber cancel {run_id}，再执行这一条"
                       if run["status"] == "running" else f"接回它：cyber retry {run_id}")
                raise ValueError(f"{h['host']} 上的作业{'还在跑' if state == 'running' else '已经成功结束'}，不能说它停了。{how}")
    store.log_access(principal, "run.recover:confirm", run_id, True, reason)
    for h in left:
        jobs.write_off(h)
    if run["status"] == "running":
        status = "cancelled" if run["cancel_requested"] else "failed"
        failure = {"category": "cancelled" if run["cancel_requested"] else "interrupted", "message": f"人工确认作业已经停了：{reason}"}
        _finish(store, run_id, run["current_attempt"], status,
                {"schema_version": "RunResult.v1", "run_id": run_id, "status": status, "attempt": run["current_attempt"],
                 "failure": failure}, attempt_status="interrupted", error=failure["message"], event={"failure": failure, "by": principal.name})
    return {"run_id": run_id, "status": store.run(run_id)["status"]}


def retry(store, principal: Principal, run_id: str) -> dict:
    """由提交者（或代为恢复科研运行的平台）显式重试：清除取消标记，开新尝试并复用已落盘节点。"""
    run = store.run(run_id)
    if run is None:
        raise KeyError(run_id)
    check(store, principal, "run.submit")
    owner = run_principal(store, principal, run)
    if run["status"] == "succeeded":
        return run["result"]
    store.update_run(run_id, cancel_requested=0)
    if owner.role != principal.role:
        pid = spawn_worker(store, run_id, resume=True, principal=owner)
        return {"run_id": run_id, "status": "resumed_in_worker", "pid": pid, "as": owner.name}
    return execute(store, owner, run_id, resume=True)
