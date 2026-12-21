"""标准演示：mock（框架验证，fixture 证据）· physics（MuJoCo 单指真实辨识）· e15（固定 vs 主动探测对照）。"""
from __future__ import annotations

from . import pipelines


def _line(res: dict, keys: list[str]) -> str:
    m = res.get("metrics", {})
    parts = []
    for k in keys:
        v = m.get(k)
        parts.append(f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}")
    return "  ".join(parts)


def _run(svc, spec, label, keys, **kw):
    out = svc.run(spec, **kw)
    res = out.get("result") or {}
    status = res.get("status") or out.get("status")
    print(f"[{label}] {out.get('run_id')}  {status}  证据={'+'.join(res.get('evidence_kinds') or [])}  训练调用={res.get('train_calls')}")
    if res.get("failure"):
        print(f"    失败：{res['failure']}")
    if out.get("errors"):
        print(f"    拒绝：{out['errors']}")
    if keys and res:
        print("    " + _line(res, keys))
    return out


def run_demo(svc, which: str, quick: bool = False) -> dict:
    out = {}
    if which in ("mock", "all"):
        print("== 阶段 1 · Mock 软件框架验证（fixture 后端；结果不是物理研究结论）")
        a = _run(svc, pipelines.pipeline_a(template="fixture-linear-v1", render=False, max_nfev=10, n_train_refs=2),
                 "A/fixture", ["score/control.success_rate", "score/control.rmse_rad", "evaluate/control.success_rate", "skill.registered"])
        if a.get("run_id"):
            r = svc.replay(a["run_id"])
            res = r.get("result") or {}
            print(f"[A/replay] {r.get('run_id')}  {res.get('status')}  训练调用={res.get('train_calls')}（应为 0）")
        _run(svc, pipelines.pipeline_b(template="fixture-linear-v1", hidden="hidden/fixture-h1", max_nfev=40,
                                       multistart=1, tune_nfev=10, eval_episodes=2),
             "B/fixture", ["model.holdout_rmse_base_rad", "model.holdout_rmse_rad", "model.holdout_improvement"])
        out["mock"] = True
    if which in ("physics", "all"):
        print("== 阶段 2 · MuJoCo 单指：真实 Source / Hidden 探测、比较、拟合、留出验证与控制评测")
        b = _run(svc, pipelines.pipeline_b(multistart=1 if quick else 2, tune_nfev=12 if quick else 25,
                                           eval_episodes=2 if quick else 5), "B/finger",
                 ["model.response_rmse_rad", "model.holdout_rmse_base_rad", "model.holdout_rmse_rad",
                  "model.holdout_improvement", "model.residual_scale",
                  "eval_nominal/control.success_rate", "eval_fit/control.success_rate"])
        res = b.get("result") or {}
        m = res.get("metrics", {})
        if m:
            print(f"    控制：名义 Twin 整定 成功率 {m.get('eval_nominal/control.success_rate')} RMSE "
                  f"{m.get('eval_nominal/control.mean_rmse_rad')} │ 辨识 Twin 整定 成功率 "
                  f"{m.get('eval_fit/control.success_rate')} RMSE {m.get('eval_fit/control.mean_rmse_rad')}")
        out["physics_b"] = b.get("run_id")
        a = _run(svc, pipelines.pipeline_a(n_train_refs=2 if quick else 4, max_nfev=12 if quick else 25),
                 "A/finger", ["score/control.success_rate", "score/control.rmse_rad", "evaluate/control.success_rate", "evaluate/control.mean_rmse_rad"])
        out["physics_a"] = a.get("run_id")
    if which in ("e15", "all"):
        print("== E15 · 固定实验 vs 主动实验（同探测预算，同一份留出观测）")
        h = _run(svc, pipelines.holdout_setup(), "holdout-setup", [])
        aid = ((h.get("result") or {}).get("outputs") or {}).get("holdout_obs.observations")
        if aid:
            spec = pipelines.e15_experiment(aid, seeds=[0] if quick else [0, 1, 2], budget_probes=3)
            r = svc.experiment(spec)
            from cyberstudio.cli import _exp_text
            if r.get("report"):
                print(_exp_text(r["report"]))
            else:
                print(r)
            out["e15"] = r.get("experiment_id")
    return out
