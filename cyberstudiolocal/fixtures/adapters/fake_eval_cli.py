"""测试用的正式评测实现（子进程适配器）：按配置生成确定的逐回合分数，产出 EvaluationReport.v1。

effect 是改动的平均效果，spread 让效果在各回合上有正有负（回合数取 6 的倍数时这部分的均值恰好为 0），
用来构造“均值差为正、但逐回合配对区间跨过 0”的情形。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--input", required=True)
a = ap.parse_args()
spec = json.loads(Path(a.input).read_text())
cfg, out = spec["config"], Path(spec["output_dir"])
n = int(cfg.get("episodes") or 12)
effect, spread = float(cfg.get("effect") or 0.0), float(cfg.get("spread") or 0.0)
episodes = []
for i in range(n):
    score = 10.0 + (i % 5) + effect + spread * (1 if i % 2 else -1) * (1 + i % 3)
    episodes.append({"pair_key": f"ep{i:03d}", "seed": 0, "episode": i, "result": "success" if score >= 10 else "failure",
                     "terminal_reason": "timeout", "metrics": {"score": score}})
mean = sum(e["metrics"]["score"] for e in episodes) / n
ok = sum(e["result"] == "success" for e in episodes)
report = {"schema_version": "EvaluationReport.v1", "task_id": "fake-task", "task_version": 1, "task_status": "draft",
          "task_digest": "fake", "domain": "sim", "split": "dev", "controller": "fake", "evidence_kind": "sim",
          "n_valid": n, "n_success": ok, "success_rate": ok / n, "metrics": {"score_mean": mean}, "episodes": episodes}
if cfg.get("mode") == "no_schema":
    report.pop("schema_version")
(out / "evaluation.json").write_text(json.dumps(report))
(out / "raw.json").write_text(json.dumps({"schema_version": "FakeRaw.v9", "rows": n}))
(out / "outputs.json").write_text(json.dumps({
    "outputs": {"evaluation": {"path": "evaluation.json", "kind": "EvaluationReport"},
                "raw": {"path": "raw.json", "kind": "FakeRaw"}},
    "metrics": {"control.score_mean": mean}, "metric_units": {"control.score_mean": "分"}, "evidence_kind": "sim"}))
