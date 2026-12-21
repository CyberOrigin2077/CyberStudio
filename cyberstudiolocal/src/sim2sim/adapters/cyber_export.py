"""策略导出作为 CyberStudio 的能力（子进程适配器）：训练检查点 → 部署用的 ONNX 策略包。

平台按清单调用：<执行环境的解释器> -m sim2sim.adapters.cyber_export --input <input.json>

只做协议转换：调用的是 ``python -m sim2sim.experiments onnx`` 的同一份实现（它经上游的 play 入口导出 ONNX）。
输入是检查点产物（哪台机器训练出来的都行，平台已经把文件放到本作业能读到的路径）；输出是策略导出包的清单
（评测能力的 policy 输入就是它）和 ONNX 文件本身（不依赖本项目格式的标准资产）。

环境变量（都可不设）：SIM2SIM_RUNS_DIR 新产物包写到哪个根目录；SIM2SIM_UPSTREAM 上游检出目录。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from ..bundle import Bundle
from ..experiments import common as K


def _runs_root() -> Path:
    return Path(os.environ.get("SIM2SIM_RUNS_DIR") or (K.REPO / "var" / "sim2sim" / "runs"))


def main(argv=None) -> int:
    from ..experiments import __main__ as E          # 与命令行入口同一份实现

    ap = argparse.ArgumentParser(prog="python -m sim2sim.adapters.cyber_export")
    ap.add_argument("--input", required=True)
    a = ap.parse_args(argv)
    spec = json.loads(Path(a.input).read_text())
    out_dir = Path(spec["output_dir"])
    ck = (spec.get("inputs") or {}).get("checkpoint")
    if not ck:
        print("缺少输入 checkpoint", file=sys.stderr)
        return 2
    t0 = time.time()
    b = Bundle(E.cmd_onnx(argparse.Namespace(checkpoint=ck["path"], checkout=None, device="cpu", out=str(_runs_root()))))
    onnx = b.dir / "policy.onnx"
    if not onnx.exists():
        print(f"导出包 {b.run_id} 里没有 policy.onnx", file=sys.stderr)
        return 3
    (out_dir / "bundle_manifest.json").write_text(json.dumps(b.manifest, ensure_ascii=False))
    (out_dir / "policy.onnx").write_bytes(onnx.read_bytes())
    lin = b.manifest.get("lineage") or {}
    info = {"bundle": b.run_id, "dir": str(b.dir), "onnx_sha256": lin.get("onnx_sha256"),
            "checkpoint_sha256": ck.get("sha256"), "checkpoint_artifact": ck.get("artifact_id"),
            "checkpoint_iteration": (b.manifest.get("config") or {}).get("checkpoint_iteration"),
            "numpy_reference": (b.dir / "policy_numpy.npz").exists(), "notes": b.manifest.get("notes") or []}
    (out_dir / "outputs.json").write_text(json.dumps({
        "outputs": {"bundle": {"path": "bundle_manifest.json", "kind": "Sim2SimManifest",
                               "summary": {"experiment": b.manifest["experiment"], "title": b.manifest["title"], **info}},
                    "policy": {"path": "policy.onnx", "kind": "PolicyOnnx", "media_type": "application/onnx",
                               "summary": {"onnx_sha256": info["onnx_sha256"], "bundle": b.run_id}}},
        "metrics": {"cost.export_wall_s": round(time.time() - t0, 2)}, "metric_units": {"cost.export_wall_s": "s"},
        "evidence_kind": "sim",
        "events": [{"seq": 1, "type": "log", "payload": {"message": f"导出完成：策略包 {b.run_id}", **info}}]},
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
