"""测试用的慢作业（子进程适配器）：按配置分若干步执行，每步写一行进度；可以配置成中途失败。

用来检验作业管理：进度事件、取消、超时、本机后台作业的接回。收到中断信号时写下 interrupted 标记再退出，
模拟训练在被取消时先保存检查点。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--input", required=True)
a = ap.parse_args()
spec = json.loads(Path(a.input).read_text())
cfg, out = spec["config"], Path(spec["output_dir"])
out.mkdir(parents=True, exist_ok=True)
steps, step_s = int(cfg.get("steps") or 3), float(cfg.get("step_s") or 0.05)
marker = Path(cfg["marker_dir"]) if cfg.get("marker_dir") else None
if marker:      # 每启动一次留一个文件：测试据此确认“接回作业”时没有重新启动
    marker.mkdir(parents=True, exist_ok=True)
    (marker / f"start-{os.getpid()}").write_text(str(time.time()))
try:
    with open(out / "progress.jsonl", "a") as pf:
        for i in range(steps):
            time.sleep(step_s)
            pf.write(json.dumps({"fraction": (i + 1) / steps, "message": f"第 {i + 1} / {steps} 步"}, ensure_ascii=False) + "\n")
            pf.flush()
            if cfg.get("fail_at") == i + 1:
                print("按配置在这一步失败", file=sys.stderr)
                raise SystemExit(7)
except KeyboardInterrupt:
    (out / "interrupted").write_text("saved")
    raise SystemExit(130)
note = (spec.get("inputs") or {}).get("note")
(out / "result.json").write_text(json.dumps({"schema_version": "SlowJob.v1", "steps": steps,
                                             "note_path": note["path"] if note else None,
                                             "note_bytes": Path(note["path"]).stat().st_size if note else None,
                                             "gpu": os.environ.get("CUDA_VISIBLE_DEVICES", ""),
                                             "greeting": os.environ.get("JOB_GREETING", ""),
                                             "has_token": "CYBER_TOKEN" in os.environ}))
(out / "outputs.json").write_text(json.dumps({
    "outputs": {"result": {"path": "result.json", "kind": "SlowJobResult"}},
    "metrics": {"cost.steps": steps}, "evidence_kind": "sim"}))
