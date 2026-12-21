"""冻结的可复现基线（Sim2SimBaseline.v1）。

基线 = 上游 commit + 权重 + 编译模型 + 环境画像 + 导出的 ONNX + 基线控制器参数 + 评测协议（初态与目标序列）
      + 参考结果（逐回合指纹：达成目标数、结束原因、步数、关节轨迹 SHA-256）。

清单以 JSON 存在 sim2sim/baselines/<id>.json（随代码入库，按 id 不可变），并登记到实验库引用 `s2s/baseline/<id>`。
`python -m sim2sim.experiments baseline-verify --id <id>` 用**当前代码**重跑基线并逐回合比对指纹：任何改变基线行为的
代码改动都会在这里暴露（比只看代码摘要更严格——代码可以变，基线结果不能悄悄变）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from .bundle import Bundle, now_iso, sha256_file
from .controllers import effective

SCHEMA = "Sim2SimBaseline.v1"
DIR = Path(__file__).resolve().parent / "baselines"


def path_of(baseline_id: str) -> Path:
    if not baseline_id or not all(c.isalnum() or c in "-_." for c in baseline_id):
        raise ValueError(f"基线 id 不合法：{baseline_id!r}")
    return DIR / f"{baseline_id}.json"


def load(baseline_id: str) -> dict:
    p = path_of(baseline_id)
    if not p.exists():
        raise FileNotFoundError(f"没有这个基线：{baseline_id}（{p}）")
    doc = json.loads(p.read_text())
    if doc.get("schema_version") != SCHEMA:
        raise ValueError(f"{p} 不是 {SCHEMA}")
    return doc


def fingerprint(arrays: dict, meta: dict) -> dict:
    q = np.ascontiguousarray(np.asarray(arrays["qpos"], dtype=np.float64))
    return {"episode": int(meta["episode"]), "goals": int(arrays["cmd"][-1, 2]),
            "end_reason": meta.get("end_reason"), "steps": int(meta.get("steps", len(q) - 1)),
            "qpos_sha256": hashlib.sha256(q.tobytes()).hexdigest()[:16]}


def results_sha(per_episode: list[dict]) -> str:
    return hashlib.sha256(json.dumps(per_episode, sort_keys=True).encode()).hexdigest()


def freeze(*, baseline_id: str, source: Bundle, deploy: Bundle, export: Bundle, arm: str = "deploy",
           source_json: Path | None = None, note: str = "") -> dict:
    prof = source.profile()
    rows = sorted(deploy.episodes(arm), key=lambda r: r["episode"])
    per = [fingerprint(deploy.arrays(r), r) for r in rows]
    summ = deploy.json("summary.json") or {}
    agg = ((summ.get("arms") or {}).get(arm) or {}).get("aggregate")
    src_doc = json.loads(source_json.read_text()) if source_json and source_json.exists() else {}
    lin = source.manifest["lineage"]
    return {
        "schema_version": SCHEMA, "baseline_id": baseline_id, "frozen_at": now_iso(), "note": note,
        "subject": source.manifest.get("subject"),
        "upstream": {"repo": lin.get("upstream_repo"), "commit": lin.get("upstream_commit"),
                     "checkpoint": lin.get("checkpoint"), "checkpoint_sha256": lin.get("checkpoint_sha256"),
                     "uv_lock_sha256": (src_doc.get("upstream") or {}).get("uv_lock_sha256")},
        "model": {"bundle": source.run_id, "mjb_sha256": sha256_file(source.dir / "model.mjb"),
                  "profile_sha256": sha256_file(source.dir / "profile.json"),
                  "mujoco": (lin.get("host_env") or {}).get("mujoco")},
        "policy": {"export_bundle": export.run_id, "onnx_sha256": sha256_file(export.dir / "policy.onnx"),
                   "numpy_sha256": sha256_file(export.dir / "policy_numpy.npz"), "backend": "onnxruntime"},
        "controller": {"candidate_id": "baseline", **effective(prof["controller"], None)},
        "protocol": {"episodes_from": source.run_id, "n_episodes": len(per),
                     "goals_sha256": sha256_file(source.dir / "goals.npz") if (source.dir / "goals.npz").exists() else None,
                     "max_steps": prof["timing"]["max_episode_steps"], "control_hz": prof["timing"]["control_hz"],
                     "first_goal_window_s": 20.0, "env": "deploy（CPU MuJoCo，无扰动、无延迟）"},
        "reference": {"deploy_run": deploy.run_id, "arm": arm, "code_digest": deploy.manifest["lineage"].get("sim2sim_code"),
                      "aggregate": agg, "per_episode": per, "results_sha256": results_sha(per)},
    }


def check_inputs(doc: dict, source: Bundle, export: Bundle) -> list[str]:
    """核对基线引用的输入文件摘要；返回不一致项（空表示一致）。"""
    problems = []
    pairs = [("编译模型 MJB", source.dir / "model.mjb", doc["model"]["mjb_sha256"]),
             ("环境画像", source.dir / "profile.json", doc["model"]["profile_sha256"]),
             ("ONNX 策略", export.dir / "policy.onnx", doc["policy"]["onnx_sha256"]),
             ("numpy 参数", export.dir / "policy_numpy.npz", doc["policy"]["numpy_sha256"])]
    if doc["protocol"].get("goals_sha256"):
        pairs.append(("目标序列", source.dir / "goals.npz", doc["protocol"]["goals_sha256"]))
    for name, p, want in pairs:
        if not p.exists():
            problems.append(f"{name} 缺失：{p}")
        elif sha256_file(p) != want:
            problems.append(f"{name} 摘要不符：{p}")
    return problems


def compare(ref: list[dict], new: list[dict]) -> dict:
    by = {r["episode"]: r for r in new}
    mism = []
    for r in ref:
        n = by.get(r["episode"])
        if n is None:
            mism.append({"episode": r["episode"], "fields": ["缺回合"]})
            continue
        diff = [k for k in ("goals", "end_reason", "steps", "qpos_sha256") if r.get(k) != n.get(k)]
        if diff:
            mism.append({"episode": r["episode"], "fields": diff,
                         "ref": {k: r.get(k) for k in diff}, "new": {k: n.get(k) for k in diff}})
    return {"n": len(ref), "identical": len(ref) - len(mism), "mismatches": mism, "ok": not mism}
