"""回归反馈（feedback.export）：版本差异、失败时段、证据、待检验原因、同预算对照建议、复现入口。"""
from __future__ import annotations

from .config import Principal
from .experiments import effective_config
from .ids import new_id, pretty_json, utcnow
from .security import check


def export(store, principal: Principal, run_id: str) -> dict:
    check(store, principal, "record.write", run_id)
    run = store.run(run_id)
    if run is None:
        raise KeyError(run_id)
    res = run.get("result") or {}
    failure = res.get("failure")
    owner = (failure or {}).get("return_to") or ""
    if failure and not owner and failure.get("node"):
        lock = (run.get("lock") or {}).get(failure["node"], {})
        algo = store.algorithm(lock.get("op") or "")
        owner = (algo or {}).get("owner", "")
    windows, reasons = [], set()
    from .experiments import eval_reports
    for node, rep in eval_reports(store, run):
        for ep in rep.get("episodes", []):
            if ep["result"] != "success":
                reasons.add(ep["terminal_reason"])
                for w in ep.get("failure_windows", [])[:3]:
                    windows.append({"node": node, "pair_key": ep["pair_key"], "window": w,
                                    "trajectory_artifact": ep.get("trajectory_artifact")})
    diff = []
    if run.get("base_run"):
        base = store.run(run["base_run"])
        if base:
            ea, eb = effective_config(base), effective_config(run)
            diff = [{"path": k, "base": ea.get(k), "this": eb.get(k)} for k in sorted(set(ea) | set(eb))
                    if ea.get(k) != eb.get(k)]
    evidence = [{"artifact_id": a["artifact_id"], "kind": a["kind"], "node": a["node"],
                 "evidence_kind": a["evidence_kind"], "sha256": a["sha256"][:16]}
                for a in store.artifacts(run_id=run_id) if a["visibility"] == "public"]
    fb = {"kind": "FeedbackReport", "feedback_id": new_id("fb"), "run_id": run_id, "status": run["status"],
          "to_owner": owner or "platform", "failure": failure, "terminal_reasons": sorted(reasons),
          "failure_windows": windows[:12], "version_diff_vs_base": diff, "evidence": evidence,
          "hypotheses_to_test": [
              "参考超出执行能力 → 用同一冻结控制器回放基线与候选参考（交 R）",
              "控制器整定/时延补偿不足 → 固定参考与 Twin，换控制器版本（交 M）",
              "Twin 与目标动力学偏差 → 管线 B 同输入探测、拟合并留出验证（交平台/机械）"] if failure or reasons else [],
          "same_budget_control": "提出修复后，按相同任务、种子、初态与预算重跑对照，再登记结论",
          "reproduce": f"cyber run {store.run_dir(run_id) / 'spec.json'} --mode {run['mode']}",
          "created_at": utcnow(), "created_by": principal.name,
          "note": "诊断为待检验假设；经对照后才可写成结论"}
    ev = (run.get("result") or {}).get("evidence_kind") or "fixture"
    aid = store.put_artifact(kind="FeedbackReport", payload=fb, run_id=run_id, attempt=run["current_attempt"],
                             node="feedback", output_name=fb["feedback_id"], evidence_kind=ev,
                             provenance={"algorithm": "builtin.feedback@1", "principal": principal.name,
                                         "evidence_kind": ev},
                             summary={"to_owner": fb["to_owner"], "reasons": sorted(reasons)})["artifact_id"]
    store.put_feedback(fb["feedback_id"], run_id, fb["to_owner"], aid, principal.name)
    p = store.run_dir(run_id) / "feedback.json"
    p.write_text(pretty_json(fb))
    fb["artifact_id"] = aid
    fb["path"] = str(p)
    return fb
