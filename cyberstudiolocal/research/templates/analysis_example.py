"""SDK 用法示例（科研 CC 可复制到自己的会话目录修改）。

    cd research && CYBER_SESSION=demo python templates/analysis_example.py

做三件事：
1. 列出隐藏目标能力与剩余预算；
2. 找到最近一次成功的管线 B 运行，读取拟合报告与留出报告，打印可辨识性诊断；
3. 用 Source（不花预算）比较两组拟合白名单在同一份 Hidden 观测上的拟合残差——只是 Source 上的分析，
   若要下结论，需要提交 ExperimentSpec 在留出集上做有效对照。
"""
from __future__ import annotations

from cyberstudio import sdk


def main():
    cs = sdk.connect()
    print("身份:", cs.whoami())
    for t in cs.targets():
        print(f"  目标 {t['target_id']:28s} {t['role']:7s} {t['status']}")
    for led in cs.budget("hidden/finger-h1"):
        print(f"  预算 {led['ledger_id']}: 剩余 {led['remaining']:g}/{led['granted']:g}")

    runs = [r for r in cs.runs(limit=200) if r["pipeline"] == "B" and r["status"] == "succeeded"
            and "fit/model.fit_rmse_after_rad" in (cs.store.run(r["run_id"])["result"] or {}).get("metrics", {})]
    if not runs:
        print("还没有成功的管线 B 运行：先 `cyber run ../fixtures/specs/pipeline_b_finger.json`")
        return
    run = cs.store.run(runs[0]["run_id"])
    out = run["result"]["outputs"]
    fit = cs.read_artifact(out["fit.fit_report"])
    print(f"\n最近管线 B：{run['run_id']}  证据 {run['result']['evidence_kinds']}")
    print("  拟合参数（± 近似标准差，单位见 TwinSpec）：")
    for k, v in fit["fitted"].items():
        sd = fit["std"].get(k)
        print(f"    {k:14s} {v:.5g}" + (f" ± {sd:.2g}" if sd else ""))
    ident = fit["identifiability"]
    print(f"  残差尺度 {ident['residual_scale']:.2f}（≈1 表示达到噪声水平）  条件数 {ident.get('condition_number', 0):.3g}")
    for f in ident["flags"]:
        print(f"  ⚑ {f['type']}: {f.get('param') or f.get('pair') or ''} — {f['advice']}")
    if "holdout.holdout_report" in out:
        ho = cs.read_artifact(out["holdout.holdout_report"])
        print(f"  留出 RMSE：名义 {ho['base']['rmse']:.4g} → 候选 {ho['candidate']['rmse']:.4g} rad "
              f"（相对改善 {ho['relative_improvement']:.1%}，accept={ho['accept']}）")
    m = run["result"]["metrics"]
    ev = run["result"]["metric_evidence"]
    for k in ("eval_nominal/control.success_rate", "eval_fit/control.success_rate"):
        if k in m:
            print(f"  {k}: {m[k]}  [{ev.get(k, {}).get('kind')}]")


if __name__ == "__main__":
    main()
