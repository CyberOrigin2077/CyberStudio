"""Dex-SuperMimic 训练作为 CyberStudio 的能力（子进程适配器，在带 GPU 的执行环境里运行）。只用标准库。

平台按清单调用：<执行环境的解释器> -m sim2sim.adapters.cyber_train --input <input.json>

只做协议转换：调用上游的训练入口 dex-supermimic-train，配置里没给的参数一律用上游默认值；把标准输出里的迭代进度
转成平台的进度；训练结束后交出最终检查点和一份训练报告。中间检查点与 TensorBoard 记录留在作业目录的 logs/ 下，不取回。
被取消时（收到中断信号）等上游把 model_interrupted.pt 存完再退出。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ITER = re.compile(r"^Iteration\s+([\d,]+)\s*/\s*([\d,]+)\s*\|\s*Time\s+([\d:]+)")
KV = re.compile(r"([A-Za-z_]+/[A-Za-z_]+)=([-+0-9.eE]+)")
FLAGS = {"upstream_task": "--task", "seed": "--seed", "max_iterations": "--max-iterations", "wm_only_iters": "--wm-only-iters",
         "save_interval": "--save-interval", "log_interval": "--log-interval", "num_envs": "--num-envs"}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _upstream_dir() -> Path:
    d = os.environ.get("DEX_SUPERMIMIC_DIR")
    if d and (Path(d) / "pyproject.toml").exists():
        return Path(d)
    import dex_supermimic
    return Path(dex_supermimic.__file__).resolve().parents[2]


def _source_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted((root / "src" / "dex_supermimic").rglob("*.py")):
        h.update(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def _gpu_name() -> str:
    try:
        idx = (os.environ.get("CUDA_VISIBLE_DEVICES") or "0").split(",")[0]
        r = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader", "-i", idx],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else ""
    except Exception:  # noqa: BLE001
        return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sim2sim.adapters.cyber_train")
    ap.add_argument("--input", required=True)
    a = ap.parse_args(argv)
    spec = json.loads(Path(a.input).read_text())
    cfg = spec.get("config") or {}
    out = Path(spec["output_dir"])
    out.mkdir(parents=True, exist_ok=True)
    log_dir = out.parent / "logs"
    upstream = _upstream_dir()
    trainer = Path(sys.executable).parent / "dex-supermimic-train"
    if not trainer.exists():
        print(f"执行环境里没有训练入口 {trainer}", file=sys.stderr)
        return 2
    cmd = [str(trainer)]
    for key, flag in FLAGS.items():
        if cfg.get(key) is not None:
            cmd += [flag, str(cfg[key])]
    cmd += ["--log-dir", str(log_dir)]

    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=upstream, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    it, total, last, interrupted = 0, int(cfg.get("max_iterations") or 0), {}, False
    with open(out / "train.log", "w") as lf, open(out / "progress.jsonl", "a") as pf:
        while True:
            try:
                line = proc.stdout.readline()
            except KeyboardInterrupt:      # 取消：上游也收到了同一个信号，会先保存检查点；继续读到它退出
                interrupted = True
                continue
            if not line:
                break
            lf.write(line)
            m = ITER.match(line.strip())
            if m:
                it, total = int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))
                pf.write(json.dumps({"fraction": min(it / max(total, 1), 1.0),
                                     "message": f"迭代 {it} / {total}，已用 {m.group(3)}"}, ensure_ascii=False) + "\n")
                pf.flush()
            for k, v in KV.findall(line):
                try:
                    last[k] = float(v)
                except ValueError:
                    pass
    while True:
        try:
            rc = proc.wait()
            break
        except KeyboardInterrupt:
            interrupted = True
    wall = time.time() - t0
    if interrupted or rc != 0:
        tail = (out / "train.log").read_text(errors="replace")[-1500:]
        print(f"训练没有正常结束（退出码 {rc}，{'被中断' if interrupted else '出错'}）。日志末尾：\n{tail}", file=sys.stderr)
        return 130 if interrupted else (rc or 1)

    runs = sorted(p for p in log_dir.iterdir() if p.is_dir()) if log_dir.exists() else []
    ckpt = runs[-1] / "model_final.pt" if runs else None
    if ckpt is None or not ckpt.exists():
        print(f"训练结束但没有找到最终检查点（{log_dir}）", file=sys.stderr)
        return 3
    dst = out / "checkpoint.pt"
    try:
        os.link(ckpt, dst)                 # 同一文件系统上不占第二份空间
    except OSError:
        shutil.copy2(ckpt, dst)

    def _json(name: str):
        p = runs[-1] / name
        try:
            return json.loads(p.read_text()) if p.exists() else None
        except json.JSONDecodeError:
            return None

    report = {
        "schema_version": "DexSuperMimicTraining.v1", "task": cfg.get("upstream_task"), "seed": cfg.get("seed"),
        "max_iterations": total, "last_logged_iteration": it, "wall_s": round(wall, 1),
        "command": cmd, "host_hash": hashlib.sha256(socket.gethostname().encode()).hexdigest()[:12],
        "gpu": _gpu_name(), "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", ""),
        "checkpoint": {"file": "checkpoint.pt", "sha256": _sha(dst), "bytes": dst.stat().st_size},
        "log_dir_on_host": str(runs[-1]),
        "intermediate_checkpoints": sorted(p.name for p in runs[-1].glob("model_*.pt") if p.name != "model_final.pt"),
        "last_log_metrics": last, "train_config": _json("config.json"), "input_layout": _json("input_layout.json"),
        "upstream": {"source_sha256": _source_digest(upstream),
                     "uv_lock_sha256": _sha(upstream / "uv.lock") if (upstream / "uv.lock").exists() else None},
        "notes": ["训练日志里的指标是训练过程中的记录，不是评测结果；策略好坏要用评测能力在固定协议上评",
                  "被试是公开参考手 Wuji Hand 2，不是 CyberHand；证据类型是仿真"]}
    (out / "training_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    (out / "outputs.json").write_text(json.dumps({
        "outputs": {
            "checkpoint": {"path": "checkpoint.pt", "kind": "PolicyCheckpoint", "media_type": "application/octet-stream",
                           "summary": {"task": cfg.get("upstream_task"), "seed": cfg.get("seed"), "iterations": total,
                                       "sha256": report["checkpoint"]["sha256"][:16], "bytes": report["checkpoint"]["bytes"]}},
            "report": {"path": "training_report.json", "kind": "TrainingReport",
                       "summary": {"task": cfg.get("upstream_task"), "iterations": total, "wall_s": report["wall_s"],
                                   "gpu": report["gpu"]}}},
        "metrics": {"cost.train_wall_s": report["wall_s"], "cost.gpu_hours": round(wall / 3600.0, 4),
                    "cost.train_iterations": total},
        "metric_units": {"cost.train_wall_s": "s", "cost.gpu_hours": "h"}, "evidence_kind": "sim",
        "events": [{"seq": 1, "type": "log",
                    "payload": {"message": f"训练完成：{total} 次迭代，{report['wall_s']} s，{report['gpu'] or '未知显卡'}"}}]},
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
