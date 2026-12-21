"""把 Sim2SimBundle.v1 产物包与 Research Case 接入 CyberAgent 实验库。只在 CyberAgent 虚拟环境里导入。

复用而不修改既有模块：运行（runs）、内容寻址产物与血缘（artifacts / lineage）、事件、资源账本（ledgers）、
研究记忆（memory_items）、版本化引用（refs，Research Case 每次更新一版）与角色权限（security.check）。
因此 cyberstudio 正式算法的代码摘要不变，finger-v1 基线照常可配对。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from cyberstudio.security import check
from cyberstudio.store import Store

from .bundle import Bundle, sha256_bytes

PIPELINE = "S2S"
CASE_SCHEMA = "ResearchCase.v1"
JSON_FILES = {"manifest.json": "Sim2SimManifest", "summary.json": "Sim2SimSummary", "profile.json": "EnvProfile",
              "checkpoint.json": "CheckpointDescription", "export.json": "PolicyExport"}
BIN_FILES = {"model.mjb": ("CompiledModel", "application/x-mujoco-mjb"),
             "goals.npz": ("GoalSequences", "application/x-npz-file"),
             "policy.onnx": ("PolicyOnnx", "application/onnx"),
             "policy_numpy.npz": ("PolicyNumpy", "application/x-npz-file"),
             "model.xml": ("CompiledModelXml", "application/xml")}


def _now():
    from cyberstudio.store import utcnow
    return utcnow()


def imported_runs(store: Store) -> list[dict]:
    rows = store.q("SELECT run_id, experiment_id, title, status, created_at, ended_at, result_json FROM runs "
                   "WHERE pipeline=? ORDER BY created_at", (PIPELINE,))
    return [dict(r) for r in rows]


def manifest_artifact(store: Store, run_id: str) -> str | None:
    r = store.q1("SELECT artifact_id FROM artifacts WHERE run_id=? AND kind='Sim2SimManifest'", (run_id,))
    return r["artifact_id"] if r else None


def _result_extras(m: dict, summary: dict) -> dict:
    """运行结果里额外保存的小字段（优化研发线视图要用）：与冻结基线的配对、基线核验、留出集总体、跨平台对照。"""
    out = {}
    if summary.get("vs_baseline"):
        out["vs_baseline"] = summary["vs_baseline"]
    if m.get("experiment") == "BASELINE":
        out["verify"] = {k: summary.get(k) for k in ("baseline", "ok", "n", "identical", "results_sha256",
                                                      "reference_results_sha256", "inputs_ok")}
    if summary.get("overall_goals_mean") is not None:
        out["overall_goals_mean"] = summary["overall_goals_mean"]
    if m.get("experiment") == "S05X":
        out["xsweep"] = {k: summary.get(k) for k in ("n_episodes", "rows", "nominal", "nominal_deploy_minus_source",
                                                      "source_noise_floor", "train_dr_ranges")}
    return out


def import_bundle(store: Store, principal, path: str | Path, *, with_episodes: bool = True) -> dict:
    """幂等导入：校验逐文件摘要 → 登记运行 → 产物入内容寻址存储并连血缘 → 事件 → 资源账本。"""
    check(store, principal, "run.submit", resource=str(path))
    b = Bundle(path)
    problems = b.verify()
    if problems:
        raise ValueError(f"产物包不完整：{problems[:5]}")
    m = b.manifest
    rid = m["run_id"]
    if store.run(rid):
        return {"run_id": rid, "duplicate": True}
    summary = b.json("summary.json") or {}
    arms_agg = {k: v.get("aggregate") for k, v in (summary.get("arms") or {}).items()}
    spec = {"schema_version": m["schema_version"], "experiment": m["experiment"], "config": m["config"],
            "lineage": m["lineage"], "arms": m["arms"]}
    spec_json = json.dumps(spec, sort_keys=True, ensure_ascii=False)
    store.create_run({
        "run_id": rid, "experiment_id": f"sim2sim:{m['experiment']}", "arm": None, "seed": m["config"].get("seed"),
        "title": m["title"], "pipeline": PIPELINE, "mode": "imported", "status": m.get("status", "succeeded"),
        "spec_json": spec_json, "spec_sha": sha256_bytes(spec_json.encode()), "principal": principal.name,
        "role": principal.role, "session": principal.session, "created_at": m["created_at"],
        "started_at": m["created_at"], "ended_at": m.get("finished_at"), "progress": 1.0,
        "result_json": {"arms": arms_agg, "resources": m.get("resources"), "question": m.get("question"),
                        **_result_extras(m, summary)},
        "evidence_kind": m.get("evidence_kind", "sim")})
    prov = {"source": "sim2sim.bundle", "bundle_schema": m["schema_version"], "lineage": m["lineage"],
            "host": m.get("host"), "imported_by": principal.name}
    parents = {}
    src_run = m["lineage"].get("source_run")
    if src_run:
        pa = manifest_artifact(store, src_run)
        if pa:
            parents["source_run"] = pa
    made = {}
    man = store.put_artifact(kind="Sim2SimManifest", payload=m, run_id=rid, attempt=1, node="import",
                             output_name="manifest", evidence_kind="sim", provenance=prov, parents=parents,
                             content_schema=m["schema_version"],
                             summary={"experiment": m["experiment"], "title": m["title"]})
    made["manifest"] = man["artifact_id"]
    for fname, kind in JSON_FILES.items():
        if fname == "manifest.json" or not (b.dir / fname).exists():
            continue
        a = store.put_artifact(kind=kind, payload=json.loads((b.dir / fname).read_text()), run_id=rid, attempt=1,
                               node="import", output_name=fname.rsplit(".", 1)[0], evidence_kind="sim",
                               provenance=prov, parents={"manifest": made["manifest"]})
        made[fname] = a["artifact_id"]
    for fname, (kind, mt) in BIN_FILES.items():
        p = b.dir / fname
        if p.exists():
            a = store.put_artifact(kind=kind, payload=p.read_bytes(), run_id=rid, attempt=1, node="import",
                                   output_name=fname, evidence_kind="sim", provenance=prov, media_type=mt,
                                   parents={"manifest": made["manifest"]})
            made[fname] = a["artifact_id"]
    n_ep = 0
    if with_episodes:
        for row in m["episodes"]:
            p = b.dir / row["file"]
            store.put_artifact(kind="Sim2SimEpisode", payload=p.read_bytes(), run_id=rid, attempt=1, node=row["arm"],
                               output_name=row["file"], evidence_kind="sim", provenance={"bundle": rid},
                               media_type="application/x-npz-file", parents={"manifest": made["manifest"]},
                               summary={k: row.get(k) for k in ("arm", "episode", "steps", "end_reason", "goals_reached")},
                               emit_event=False)
            n_ep += 1
    store.add_event(rid, 1, "sim2sim.imported", "import",
                    {"experiment": m["experiment"], "episodes": n_ep, "arms": list(arms_agg),
                     "bundle_files": len(m.get("files") or {}), "source_run": src_run})
    res = m.get("resources") or {}
    device = str(res.get("device") or "cpu").split(":")[0]
    for resource, key in (("wall_s", "wall_s"), ("sim_s", "sim_seconds")):
        if res.get(key) is None:
            continue
        lid = f"compute:sim2sim:{device}:{resource}"
        store.ensure_ledger(lid, "compute", resource, 1e15, principal.name, "Sim2Sim 计算资源记账（只记录、不设上限）")
        store.debit(lid, float(res[key]), run_id=rid, node="import", principal=principal.name,
                    reason=f"{m['experiment']} {m['title']}", idem=f"{rid}:{resource}")
    return {"run_id": rid, "artifacts": made, "episodes": n_ep, "experiment": m["experiment"]}


# ------------------------------------------------------------------ Research Case
def case_ref(case_id: str) -> str:
    return f"case/{case_id}"


def case_get(store: Store, case_id: str) -> dict | None:
    ref = store.get_ref(case_ref(case_id))
    if not ref:
        return None
    doc = store.read_json(ref["artifact_id"])
    doc["_version"] = ref["version"]
    doc["_artifact_id"] = ref["artifact_id"]
    return doc


def case_list(store: Store) -> list[dict]:
    out = []
    for r in store.refs("case/"):
        doc = store.read_json(r["artifact_id"])
        out.append({"case_id": doc["case_id"], "title": doc["title"], "status": doc.get("status"),
                    "version": r["version"], "updated_at": r["updated_at"]})
    return out


def case_put(store: Store, principal, doc: dict, *, reason: str) -> dict:
    """写入新版本（整份文档不可变存储，引用指向最新版本，历史可追溯）。"""
    check(store, principal, "memory.write", resource=case_ref(doc["case_id"]))
    doc = {k: v for k, v in doc.items() if not k.startswith("_")}
    doc["schema_version"] = CASE_SCHEMA
    doc["updated_at"] = _now()
    runs = sorted({r for e in doc.get("experiments", []) for r in e.get("runs", [])})
    parents = {f"run:{r}": a for r in runs if (a := manifest_artifact(store, r))}
    a = store.put_artifact(kind="ResearchCase", payload=doc, run_id="", attempt=0, node="case",
                           output_name=doc["case_id"], evidence_kind="sim", content_schema=CASE_SCHEMA,
                           provenance={"author": principal.name, "reason": reason}, parents=parents,
                           summary={"title": doc["title"], "status": doc.get("status")}, emit_event=False)
    ver = store.set_ref(case_ref(doc["case_id"]), a["artifact_id"], principal.name, reason=reason,
                        evidence={"runs": runs})
    return {"case_id": doc["case_id"], "version": ver, "artifact_id": a["artifact_id"]}


def case_feedback(store: Store, principal, case_id: str, author: str, text: str, *, about: str = "") -> dict:
    """专家反馈：追加到案例并同步登记一条研究记忆（question / note），便于在研究记忆里检索。"""
    from cyberstudio import memory
    doc = case_get(store, case_id)
    if doc is None:
        raise KeyError(f"没有这个 Research Case：{case_id}")
    item = memory.add(store, principal, "note", f"[{case_id}] 专家反馈：{text[:40]}", text,
                      links={"case": [case_id], "about": [about] if about else []}, tags=["sim2sim", "feedback"])
    doc.setdefault("expert_feedback", []).append({"at": _now(), "author": author, "about": about, "text": text,
                                                 "memory_item": item["item_id"]})
    return case_put(store, principal, doc, reason=f"专家反馈（{author}）")


# ------------------------------------------------------------------ 基线（不可变）
def baseline_register(store: Store, principal, baseline_id: str) -> dict:
    """把 sim2sim/baselines/<id>.json 登记为不可变引用 s2s/baseline/<id>（平台角色）。"""
    from . import baseline as BL
    check(store, principal, "task.freeze", resource=f"s2s/baseline/{baseline_id}")
    doc = BL.load(baseline_id)
    parents = {k: a for k, r in (("reference", doc["reference"]["deploy_run"]), ("model", doc["model"]["bundle"]),
                                 ("policy", doc["policy"]["export_bundle"])) if (a := manifest_artifact(store, r))}
    art = store.put_artifact(kind="Sim2SimBaseline", payload=doc, run_id="", attempt=0, node="baseline",
                             output_name=baseline_id, evidence_kind="sim", content_schema=BL.SCHEMA,
                             provenance={"file": f"sim2sim/baselines/{baseline_id}.json", "by": principal.name},
                             parents=parents, summary={"results_sha256": doc["reference"]["results_sha256"]},
                             emit_event=False)
    name = f"s2s/baseline/{baseline_id}"
    cur = store.get_ref(name)
    if cur and cur["artifact_id"] != art["artifact_id"]:
        raise ValueError(f"基线 {baseline_id} 已登记且内容不同：基线不可变，新的基线请用新的 id")
    ver = store.set_ref(name, art["artifact_id"], principal.name, reason="冻结基线")
    return {"baseline": baseline_id, "artifact_id": art["artifact_id"], "version": ver,
            "results_sha256": doc["reference"]["results_sha256"]}


def baseline_get(store: Store, baseline_id: str) -> dict | None:
    ref = store.get_ref(f"s2s/baseline/{baseline_id}")
    return store.read_json(ref["artifact_id"]) if ref else None


# ------------------------------------------------------------------ 候选控制器（按 id 不可变）
def candidate_register(store: Store, principal, path: str | Path) -> dict:
    from .controllers import load_candidate
    check(store, principal, "registry.register:research", resource=str(path))
    doc = load_candidate(path)
    doc.setdefault("parent", "baseline")
    doc["registered_by"] = principal.name
    doc["session"] = principal.session
    name = f"s2s/candidate/{doc['candidate_id']}"
    cur = store.get_ref(name)
    if cur:
        old = store.read_json(cur["artifact_id"])
        if old.get("sha256") != doc["sha256"]:
            raise ValueError(f"候选 {doc['candidate_id']} 已登记且内容不同：改参数请用新的 candidate_id")
        return {"candidate_id": doc["candidate_id"], "duplicate": True, "artifact_id": cur["artifact_id"]}
    art = store.put_artifact(kind="ControllerCandidate", payload=doc, run_id="", attempt=0, node="candidate",
                             output_name=doc["candidate_id"], evidence_kind="sim", content_schema="ControllerCandidate.v1",
                             provenance={"author": principal.name, "session": principal.session},
                             summary={"params": doc["params"]}, emit_event=False)
    store.set_ref(name, art["artifact_id"], principal.name, reason=str(doc.get("rationale", ""))[:200])
    return {"candidate_id": doc["candidate_id"], "artifact_id": art["artifact_id"], "params": doc["params"],
            "sha256": doc["sha256"]}


def candidate_get(store: Store, candidate_id: str) -> dict | None:
    ref = store.get_ref(f"s2s/candidate/{candidate_id}")
    return store.read_json(ref["artifact_id"]) if ref else None


def candidate_list(store: Store) -> list[dict]:
    out = []
    for r in store.refs("s2s/candidate/"):
        d = store.read_json(r["artifact_id"])
        out.append({"candidate_id": d["candidate_id"], "params": d["params"], "rationale": d.get("rationale"),
                    "parent": d.get("parent"), "registered_by": d.get("registered_by"), "session": d.get("session"),
                    "sha256": d.get("sha256"), "registered_at": r["updated_at"]})
    return out


# ------------------------------------------------------------------ 预算
LEDGERS = {"hidden/wuji-reorient-h1": ("budget:s2s:hidden/wuji-reorient-h1:episodes", "s2s-hidden", "episodes"),
           "holdout-opt": ("budget:s2s:holdout-opt:evals", "s2s-holdout", "evals")}


def grant(store: Store, principal, key: str, amount: float, note: str = "") -> dict:
    check(store, principal, "budget.grant", resource=key)
    if key not in LEDGERS:
        raise KeyError(f"未知预算：{key}；可用：{sorted(LEDGERS)}")
    lid, scope, res = LEDGERS[key]
    if not (math.isfinite(float(amount)) and float(amount) > 0):        # NaN 和任何数比都不成立，单看 <= 0 拦不住
        raise ValueError("授予的数量要是有限的正数")
    led = store.ledger(lid)
    if led is None:
        store.ensure_ledger(lid, scope, res, float(amount), principal.name, note or "Sim2Sim 受限资源")
    else:                                         # 追加授予：与平台通用授予相同（增加授予额并记一条 grant 流水）
        with store.tx() as c:
            c.execute("UPDATE ledgers SET granted=granted+? WHERE ledger_id=?", (float(amount), lid))
            c.execute("INSERT INTO ledger_entries(ledger_id,run_id,node,amount,kind,reason,principal,ts) "
                      "VALUES(?,?,?,?,?,?,?,?)", (lid, "", "", float(amount), "grant", note or "追加授予",
                                                  principal.name, _now()))
    return store.ledger(lid)


def _upstream_python() -> list[str]:
    from . import paths
    return [str(paths.upstream_python()), "-m", "sim2sim.experiments"]


def _run_platform_subprocess(args: list[str]) -> dict:
    """在上游虚拟环境里执行实验入口（读取封存参数的只有这个子进程）；返回最后一行 JSON。
    它用封存评测的环境：看得到 vault 的位置，平台的令牌与别的变量都不带。"""
    import subprocess

    from cyberstudio.ops.jobenv import sealed_env

    from . import paths
    root = paths.root()
    env = sealed_env({"PYTHONPATH": str(paths.ensure_pythonpath()), "SIM2SIM_ROOT": str(root), "OMP_NUM_THREADS": "1"},
                     ("SIM2SIM_VAULT", "SIM2SIM_UPSTREAM", "SIM2SIM_RUNS_DIR", "MUJOCO_GL"))
    proc = subprocess.run(_upstream_python() + args, cwd=str(root), env=env, capture_output=True, text=True)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    if proc.returncode != 0 or not lines:
        raise RuntimeError(f"平台子进程失败（exit {proc.returncode}）：{(proc.stderr or proc.stdout)[-600:]}")
    return json.loads(lines[-1])


def _imported_with(store: Store, experiment: str, key: str, value) -> str | None:
    for r in store.q("SELECT run_id, spec_json FROM runs WHERE pipeline=? AND experiment_id=?",
                     (PIPELINE, f"sim2sim:{experiment}")):
        lin = (json.loads(r["spec_json"]).get("lineage") or {})
        cur = lin
        for part in key.split("."):
            cur = (cur or {}).get(part) if isinstance(cur, dict) else None
        if cur == value:
            return r["run_id"]
    return None


# ------------------------------------------------------------------ Hidden Target 黑盒探测（研究者可用，受预算约束）
def hidden_probe(store: Store, principal, request_path: str | Path, *, out_root: str | Path | None = None) -> dict:
    """研究者提交 HiddenProbeRequest.v1：校验 → 解析已登记候选 → 扣预算（同一请求只扣一次）→ 平台子进程执行 → 导入。

    返回的产物包只有可观测量（关节、方块、接触、目标计数等）与承诺摘要；封存参数只在子进程内读取。"""
    import hashlib
    import tempfile
    check(store, principal, "target.hidden.probe", resource=str(request_path))
    raw = Path(request_path).read_bytes()
    req = json.loads(raw)
    target = req.get("target")
    if target not in LEDGERS:
        raise KeyError(f"未知探测目标 {target!r}")
    if req.get("controller_id"):
        cand = candidate_get(store, req["controller_id"])
        if cand is None:
            raise KeyError(f"候选 {req['controller_id']} 未登记（先 cyber sim2sim candidate register）")
        req["controller"] = {"candidate_id": cand["candidate_id"], "params": cand["params"]}
    elif req.get("controller"):
        raise ValueError("Hidden 探测只接受已登记的候选（controller_id），不接受临时参数")
    n = len(req.get("episodes") or []) or 8
    # 只序列化一次：同一份字节既交给子进程（产物包里记它的摘要），也用于判重与扣费幂等
    resolved_bytes = json.dumps(req, ensure_ascii=False, sort_keys=True).encode()
    sha = hashlib.sha256(resolved_bytes).hexdigest()
    done = _imported_with(store, "PROBE", "request_sha256", sha)
    if done:
        return {"run_id": done, "duplicate": True, "charged": 0}
    lid = LEDGERS[target][0]
    if store.ledger(lid) is None:
        raise PermissionError(f"{target} 尚未授予探测预算（平台：cyber --as platform sim2sim grant {target} <回合数>）")
    ok, remaining = store.debit(lid, float(n), run_id="", node="probe", principal=principal.name,
                                reason=f"Hidden 探测 {req.get('request_id', '')}", idem=f"probe:{sha}")
    if not ok:
        raise PermissionError(f"预算不足：本次 {n} 个回合，剩余 {remaining:g}")
    with tempfile.NamedTemporaryFile("wb", suffix=".json", delete=False) as f:
        f.write(resolved_bytes)
        resolved = f.name
    from . import paths
    root = paths.root()
    out = Path(out_root or (root / "var" / "sim2sim" / "probes"))
    try:
        res = _run_platform_subprocess(["hidden-probe", "--request", resolved, "--out", str(out)])
    except Exception:
        store.debit(lid, -float(n), run_id="", node="probe", principal=principal.name,
                    reason=f"退回：探测执行失败 {req.get('request_id', '')}", idem=f"refund:{sha}")
        raise
    imp = import_bundle(store, principal, res["bundle"])
    return {"run_id": imp["run_id"], "bundle": res["bundle"], "charged": n, "remaining": remaining,
            "aggregate": res.get("aggregate")}


# ------------------------------------------------------------------ 优化留出集评测（每个候选一次，总次数受限，只给汇总）
def _holdout_done(store: Store, candidate_id: str, policy_sha: str | None, base_sha: str | None) -> str | None:
    """同一控制器 + 同一策略只评一次。早期的留出集运行没记策略摘要，按冻结基线的策略算。"""
    for r in store.q("SELECT run_id, spec_json FROM runs WHERE pipeline=? AND experiment_id=?",
                     (PIPELINE, "sim2sim:HOLDOUT")):
        lin = json.loads(r["spec_json"]).get("lineage") or {}
        if (lin.get("controller") or {}).get("candidate_id") == candidate_id and \
                (lin.get("policy_onnx_sha256") or base_sha) == (policy_sha or base_sha):
            return r["run_id"]
    return None


def holdout_eval(store: Store, principal, candidate_id: str = "baseline", *, policy_bundle: str | Path | None = None,
                 out_root: str | Path | None = None) -> dict:
    """在封存留出集上评测“控制器候选 + 策略”。policy_bundle 是策略导出包目录（例如 CyberResearch 的 tools/eval.py
    导出的 S02 包），不给即冻结基线的策略。每个组合只评一次、只给汇总，总次数受限。"""
    import tempfile

    from .bundle import Bundle, sha256_file
    check(store, principal, "run.submit", resource=f"holdout-opt:{candidate_id}")
    cand = None
    if candidate_id != "baseline":
        cand = candidate_get(store, candidate_id)
        if cand is None:
            raise KeyError(f"候选 {candidate_id} 未登记")
    from . import paths
    root = paths.root()
    bl = baseline_get(store, DEFAULT_BASELINE)
    base_dir = root / "var" / "sim2sim" / "runs" / bl["policy"]["export_bundle"] if bl else None
    base_sha = sha256_file(base_dir / "policy.onnx") if base_dir and (base_dir / "policy.onnx").exists() else None
    policy_sha = None
    if policy_bundle:
        pb = Bundle(policy_bundle)
        problems = pb.verify()
        if problems or not (pb.dir / "policy.onnx").exists():
            raise ValueError(f"策略导出包不完整：{problems[:3] or '缺 policy.onnx'}")
        policy_sha = sha256_file(pb.dir / "policy.onnx")
    done = _holdout_done(store, candidate_id, policy_sha, base_sha)
    if done:
        run = store.run(done) or {}
        return {"run_id": done, "duplicate": True, "candidate_id": candidate_id, "result": run.get("result") or {}}
    lid = LEDGERS["holdout-opt"][0]
    if store.ledger(lid) is None:
        raise PermissionError("留出集评测次数尚未授予（平台：cyber --as platform sim2sim grant holdout-opt 12）")
    ok, remaining = store.debit(lid, 1.0, run_id="", node="holdout", principal=principal.name,
                                reason=f"留出集评测 {candidate_id}" + (f"（策略 {Path(policy_bundle).name}）" if policy_bundle else ""),
                                idem=f"holdout:{candidate_id}:{(cand or {}).get('sha256')}:{policy_sha or base_sha}")
    if not ok:
        raise PermissionError("留出集评测次数已用完")
    args = ["holdout-eval", "--out", str(out_root or (root / "var" / "sim2sim" / "holdout"))]
    if policy_bundle:
        args += ["--policy-bundle", str(Path(policy_bundle).resolve())]
    if cand:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({k: v for k, v in cand.items() if k not in ("sha256", "registered_by", "session")}, f,
                      ensure_ascii=False)
            args += ["--controller", f.name]
    try:
        res = _run_platform_subprocess(args)
    except Exception:
        store.debit(lid, -1.0, run_id="", node="holdout", principal=principal.name,
                    reason=f"退回：留出集评测执行失败 {candidate_id}",
                    idem=f"refund:holdout:{candidate_id}:{policy_sha or base_sha}")
        raise
    imp = import_bundle(store, principal, res["bundle"], with_episodes=False)
    return {"run_id": imp["run_id"], "candidate_id": candidate_id, "policy_bundle": str(policy_bundle or ""),
            "remaining_evals": remaining, "arms": res.get("arms"), "overall_goals_mean": res.get("overall_goals_mean")}


# ------------------------------------------------------------------ 工具需求（科研会话 → 施工会话）
def tool_request(store: Store, principal, title: str, body: str = "", *, case_id: str = "", priority: str = "P1") -> dict:
    from cyberstudio import memory
    return memory.add(store, principal, "question", f"[工具需求][{priority}] {title}", body,
                      links={"case": [case_id] if case_id else []}, tags=["sim2sim", "tool-request", priority])


def tool_requests(store: Store) -> list[dict]:
    return [m for m in store.memory(kind="question") if "tool-request" in (m.get("tags") or [])]


def case_template(case_id: str) -> dict:
    """研究案例模板（ResearchCase.v1）：研究会话填写后用 `cyber sim2sim case-put` 登记，每次更新是一个新版本。"""
    return {
        "case_id": case_id, "title": "", "status": "open",
        "question": "（一句话研究问题，例如：Hidden Target 中抓持稳定但无法旋转，原因是什么、能否不重训就改善）",
        "subject": {"robot": "Wuji Hand 2（公开参考手，不是 CyberHand）", "task": "hand2-reorient", "evidence": "仿真"},
        "baseline": "wuji-reorient-v1",
        "hypotheses": [{"id": "H1", "statement": "", "rationale": "依据哪些已有证据提出", "status": "未验证",
                        "claim": {"metric": "goals_mean", "direction": "increase"}}],
        "decisions": [{"experiment": "", "why_first": "为什么先做这个实验", "budget": "回合数 / Hidden 探测预算",
                       "not_yet_excluded": ["还没排除的其他原因"], "fixed_conditions": ["初态与目标序列", "基线控制器", "评测协议"]}],
        "experiments": [{"id": "", "runs": [], "status": "planned"}],
        "results": [], "findings": [],
        "candidate_causes": [{"cause": "", "status": "untested", "evidence": "", "test": ""}],
        "candidates": [{"candidate_id": "", "parent": "baseline", "status": "proposed",
                        "evaluations": {"nominal_vs_baseline": None, "perturbed": None, "hidden_probe": None, "holdout": None}}],
        "validation": [{"what": "独立验证（留出集 / 新的初态与目标）", "result": None, "conditions": ""}],
        "suggested_experiments": [], "limitations": [],
        "reusable_assets": [{"kind": "sdk|skill|procedure", "name": "", "where": "", "validated_by": []}],
        "tool_requests": [], "expert_feedback": [],
        "negative_results": [{"what": "没有带来改善或带来副作用的尝试（必须保留）", "runs": []}],
    }


# ------------------------------------------------------------------ 优化研发线视图（仪表盘只读）
DEFAULT_BASELINE = "wuji-reorient-v1"


def optimization_view(store: Store, baseline_id: str = DEFAULT_BASELINE) -> dict:
    """基线与核验、候选及其各级评测（Deploy 名义对基线 → 扰动 → Hidden 探测 → 留出集）、预算、工具需求。
    只读实验库里已登记的东西；没有的写 None，由页面显示“未评测 / 未运行”。"""
    bl = baseline_get(store, baseline_id)
    rows = store.q("SELECT run_id, experiment_id, title, created_at, spec_json, result_json, session, role "
                   "FROM runs WHERE pipeline=? ORDER BY created_at", (PIPELINE,))
    runs = []
    for r in rows:
        spec = json.loads(r["spec_json"] or "{}")
        res = json.loads(r["result_json"] or "{}")
        lin = spec.get("lineage") or {}
        ctl = lin.get("controller") or {}
        runs.append({"run_id": r["run_id"], "experiment": (r["experiment_id"] or "").split(":", 1)[-1],
                     "title": r["title"], "created_at": r["created_at"], "session": r["session"], "role": r["role"],
                     "candidate_id": ctl.get("candidate_id") or "baseline", "lineage": lin, "result": res,
                     "config": spec.get("config") or {}})
    verify = [x for x in runs if x["experiment"] == "BASELINE" and (x["result"].get("verify") or {}).get("baseline") == baseline_id]
    probes = [{"run_id": x["run_id"], "candidate_id": x["candidate_id"], "created_at": x["created_at"],
               "policy_bundle": x["lineage"].get("policy_bundle"), "research_commit": x["lineage"].get("research_commit"),
               "session": x["session"], "episodes": len((x["config"] or {}).get("episodes") or []),
               "mode": (x["config"] or {}).get("mode"), "request_id": (x["config"] or {}).get("request_id"),
               "aggregate": (x["result"].get("arms") or {}).get("hidden")} for x in runs if x["experiment"] == "PROBE"]
    holdouts = [{"run_id": x["run_id"], "candidate_id": x["candidate_id"], "created_at": x["created_at"],
                 "policy_bundle": x["lineage"].get("policy_bundle"), "research_commit": x["lineage"].get("research_commit"),
                 "session": x["session"], "overall_goals_mean": x["result"].get("overall_goals_mean"),
                 "arms": {k: {f: (v or {}).get(f) for f in ("n", "goals_mean", "goals_ci95", "drop_rate")}
                          for k, v in (x["result"].get("arms") or {}).items()}}
                for x in runs if x["experiment"] == "HOLDOUT"]
    def pol(x):   # 策略来源：导出包、迭代次数、CyberResearch 版本
        lin = x["lineage"]
        return {"policy_bundle": lin.get("policy_bundle"), "research_commit": lin.get("research_commit"),
                "research_dirty": lin.get("research_dirty"), "iteration": lin.get("policy_checkpoint_iteration")}

    nominal = [{"run_id": x["run_id"], "candidate_id": x["candidate_id"], "created_at": x["created_at"],
                "title": x["title"], "session": x["session"], **pol(x),
                **{k: x["result"]["vs_baseline"].get(k) for k in ("n", "goals_mean_a", "goals_mean_b", "goals_diff_mean",
                                                                  "goals_diff_ci95", "drop_rate_a", "drop_rate_b",
                                                                  "trajectory_identical")}}
               for x in runs if x["result"].get("vs_baseline")]
    perturbed = [{"run_id": x["run_id"], "candidate_id": x["candidate_id"], "experiment": x["experiment"],
                  "created_at": x["created_at"], "arms": len(x["result"].get("arms") or {})}
                 for x in runs if x["experiment"] in ("S05", "S05S", "S06") and x["candidate_id"] != "baseline"]
    cands = []
    for c in candidate_list(store):
        cid = c["candidate_id"]
        cands.append({**c, "evaluations": {
            "nominal_vs_baseline": [n for n in nominal if n["candidate_id"] == cid],
            "perturbed": [p for p in perturbed if p["candidate_id"] == cid],
            "hidden_probes": [p for p in probes if p["candidate_id"] == cid],
            "holdout": next((h for h in holdouts if h["candidate_id"] == cid), None)}})
    # 科研策略：CyberResearch 里训练 / 修改后导出的策略（血缘里有 research_commit），按导出包归组
    policies: dict[str, dict] = {}
    for x in runs:
        lin = x["lineage"]
        pb = lin.get("policy_bundle")
        if not pb or not lin.get("research_commit") or x["experiment"] not in ("S04", "S05", "PROBE", "HOLDOUT"):
            continue
        p = policies.setdefault(pb, {"policy_bundle": pb, **pol(x), "title": None, "first_seen": x["created_at"],
                                     "nominal_vs_baseline": None, "sweeps": [], "probes": [], "holdout": None})
        if x["experiment"] == "S04" and x["result"].get("vs_baseline"):
            p["nominal_vs_baseline"] = next((n for n in nominal if n["run_id"] == x["run_id"]), None)
            p["title"] = x["title"]
        elif x["experiment"] == "S05":
            p["sweeps"].append({"run_id": x["run_id"], "created_at": x["created_at"], "arms": len(x["result"].get("arms") or {})})
        elif x["experiment"] == "PROBE":
            p["probes"].append(next((q for q in probes if q["run_id"] == x["run_id"]), None))
        elif x["experiment"] == "HOLDOUT":
            p["holdout"] = next((h for h in holdouts if h["run_id"] == x["run_id"]), None)
    budgets = {}
    for key, (lid, _scope, res) in LEDGERS.items():
        led = store.ledger(lid)
        budgets[key] = None if led is None else {"granted": led["granted"], "used": led["used"],
                                                 "remaining": led["granted"] - led["used"], "unit": res}
    xs = [x for x in runs if x["experiment"] == "S05X"]
    return {
        "baseline": None if bl is None else {
            "id": baseline_id, "results_sha256": bl["reference"]["results_sha256"],
            "n_episodes": bl["protocol"]["n_episodes"], "aggregate": bl["reference"].get("aggregate"),
            "model_bundle": bl["model"]["bundle"], "policy_bundle": bl["policy"]["export_bundle"],
            "deploy_reference": bl["reference"]["deploy_run"], "frozen_at": bl.get("frozen_at"),
            "controller": {k: (bl.get("controller") or {}).get(k) for k in ("action_scale", "ema_alpha", "warmup_steps")},
            "verify": None if not verify else {"run_id": verify[-1]["run_id"], "at": verify[-1]["created_at"],
                                               **verify[-1]["result"]["verify"]}},
        "holdout_baseline": next((h for h in holdouts if h["candidate_id"] == "baseline"), None),
        "candidates": cands, "policies": sorted(policies.values(), key=lambda p: p["first_seen"]),
        "probes": probes, "holdouts": holdouts, "budgets": budgets,
        "tool_requests": [{k: m.get(k) for k in ("item_id", "title", "body", "status", "session", "created_at", "tags", "links")}
                          for m in tool_requests(store)],
        "xsweep": None if not xs else {"run_id": xs[-1]["run_id"], **(xs[-1]["result"].get("xsweep") or {}),
                                       "source_sweep": xs[-1]["lineage"].get("source_sweep"),
                                       "deploy_sweep": xs[-1]["lineage"].get("deploy_sweep")},
    }
