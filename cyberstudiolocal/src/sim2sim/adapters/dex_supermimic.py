"""Dex-SuperMimic（公开参考实现，Wuji Hand 2）策略适配器。

只在上游虚拟环境里导入（需要 torch；构建 torch Actor 时还需要上游源码）。

要点：
- 权重用 ``weights_only=True`` 载入，只放行 numpy 数组/dtype 等无副作用类型；上游 play 入口用的是
  ``weights_only=False``（可执行任意 pickle），我们先静态检查过权重里的全局引用，再走自己的安全载入。
- 归一化层按权重里的键名判断：``norm.mean/var``（RunningNorm，(x-μ)/sqrt(σ²+ε²)）或
  ``norm._mean/_std``（EmpiricalNorm，(x-μ)/(σ+ε)）。两者公式不同，不做自动换算；与上游 Actor 类不一致时直接报错，
  由调用方换用与权重匹配的上游 commit（见 third_party/dex_supermimic/SOURCE.json）。
- ONNX 导出复用上游 ``dex-supermimic-play --export-onnx``；导出的网络含归一化，不含 EMA（EMA 在控制器里）。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

RUNNING_EPS = 1e-2      # 上游 RunningNorm 默认 eps
EMPIRICAL_EPS = 1e-2    # 上游 EmpiricalNorm 默认 eps


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_globals() -> list:
    import codecs
    import collections
    safe = [np._core.multiarray._reconstruct, np.ndarray, np.dtype, codecs.encode, collections.OrderedDict]
    safe += [getattr(np.dtypes, n) for n in dir(np.dtypes) if n.endswith("DType")]
    return safe


def load_checkpoint(path: str | Path, *, expected_sha256: str | None = None, map_location: str = "cpu") -> dict:
    """安全载入（weights_only=True）。给了期望摘要就先校验。"""
    import torch
    if expected_sha256:
        got = sha256_file(path)
        if got != expected_sha256:
            raise ValueError(f"权重摘要不符：期望 {expected_sha256}，实际 {got}")
    with torch.serialization.safe_globals(_safe_globals()):
        return torch.load(str(path), map_location=map_location, weights_only=True)


def norm_kind(actor_state: dict) -> str:
    if "norm.mean" in actor_state and "norm.var" in actor_state:
        return "running"
    if "norm._mean" in actor_state and "norm._std" in actor_state:
        return "empirical"
    raise ValueError("无法识别 Actor 归一化层：既不是 RunningNorm 也不是 EmpiricalNorm")


def describe(ck: dict) -> dict:
    """权重的可审计摘要（不含张量）。"""
    st = ck["modules"]["actor"]
    kind = norm_kind(st)
    obs_dim = int((st["norm.mean"] if kind == "running" else st["norm._mean"]).numel())
    layers = sorted({int(k.split(".")[1]) for k in st if k.startswith("net.") and k.endswith(".weight")})
    hidden = [int(st[f"net.{i}.weight"].shape[0]) for i in layers[:-1]]
    act_dim = int(st[f"net.{layers[-1]}.weight"].shape[0])
    cfg = ck.get("config", {})
    return {
        "format_version": ck.get("format_version"), "iteration": ck.get("iteration"),
        "task": cfg.get("task"), "control_hz": cfg.get("control_hz"), "seed": cfg.get("seed"),
        "train_num_envs": cfg.get("num_envs"), "variant": cfg.get("variant"),
        "joint_names": list(ck.get("joint_names") or []),
        "actor": {"norm": kind, "obs_dim": obs_dim, "hidden": hidden, "act_dim": act_dim,
                  "activation": "ELU", "output": "tanh",
                  "norm_count": float(st["norm.count"]) if "norm.count" in st else None},
        "modules": sorted(ck.get("modules", {}).keys()),
        "model_revision": ck.get("model_revision"), "asset_source": ck.get("asset_source"),
        "asset_note": ck.get("asset_note"), "wall_seconds": ck.get("wall_seconds"),
        "sim_steps": ck.get("sim_steps"),
    }


def build_torch_actor(ck: dict, device: str = "cpu"):
    """用上游 Actor 类构建策略网络（严格载入）。"""
    import torch
    from dex_supermimic.rl.dex_supermimic.networks import Actor
    st = ck["modules"]["actor"]
    kind = norm_kind(st)
    obs_dim = int((st["norm.mean"] if kind == "running" else st["norm._mean"]).numel())
    actor = Actor(obs_dim)
    expected = "running" if "norm.mean" in actor.state_dict() else "empirical"
    if expected != kind:
        raise RuntimeError(f"上游 Actor 类的归一化层是 {expected}，权重是 {kind}；请换用与权重匹配的上游 commit")
    actor.load_state_dict(st)  # strict
    actor.eval()
    return actor.to(device)


def numpy_actor_params(ck: dict) -> dict:
    """纯 numpy 推理所需参数（float32，与上游计算顺序一致）。"""
    st = {k: v.detach().cpu().numpy() for k, v in ck["modules"]["actor"].items()}
    kind = norm_kind(st)
    if kind == "running":
        mean, denom = st["norm.mean"], np.sqrt(st["norm.var"] + RUNNING_EPS ** 2)
    else:
        mean, denom = st["norm._mean"].reshape(-1), st["norm._std"].reshape(-1) + EMPIRICAL_EPS
    layers = sorted({int(k.split(".")[1]) for k in st if k.startswith("net.") and k.endswith(".weight")})
    return {"norm": kind, "mean": mean.astype(np.float32), "denom": denom.astype(np.float32),
            "weights": [st[f"net.{i}.weight"].astype(np.float32) for i in layers],
            "biases": [st[f"net.{i}.bias"].astype(np.float32) for i in layers]}


def export_onnx_via_upstream(checkpoint: str | Path, out_path: str | Path, *, checkout: str | Path,
                             device: str = "cpu", env: dict | None = None) -> dict:
    """调用上游 play 入口导出 ONNX（入口会顺带建环境并跑 1 步）。返回导出物路径、摘要与上游元数据。"""
    checkout = Path(checkout)
    exe = checkout / ".venv" / "bin" / "dex-supermimic-play"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(exe), "--checkpoint", str(checkpoint), "--export-onnx", str(out_path),
           "--no-viser", "--steps", "1", "--num-envs", "1", "--device", device]
    run_env = dict(os.environ)
    run_env.update(env or {})
    proc = subprocess.run(cmd, cwd=str(checkout), env=run_env, capture_output=True, text=True)
    if proc.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"上游导出失败（exit={proc.returncode}）：{proc.stderr[-2000:]}")
    meta_path = out_path.with_suffix(".json")
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    return {"onnx": str(out_path), "onnx_sha256": sha256_file(out_path), "meta": meta,
            "meta_path": str(meta_path), "command": cmd[1:], "stdout_tail": proc.stdout[-800:]}


def main(argv: list[str] | None = None) -> int:
    """python -m sim2sim.adapters.dex_supermimic describe <ckpt>"""
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 2 and argv[0] == "describe":
        print(json.dumps(describe(load_checkpoint(argv[1])), ensure_ascii=False, indent=2))
        return 0
    print(main.__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
