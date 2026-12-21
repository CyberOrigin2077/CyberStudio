"""把 sim2sim 的实验动作接成 CyberStudio 的已登记能力（子进程适配器协议 AdapterInput.v1）。

平台按清单调用：<执行环境的解释器> -m sim2sim.adapters.cyber_ops <动作> --input <input.json>

本模块只做协议转换：从输入产物定位产物包 → 调用既有实验入口（与 ``python -m sim2sim.experiments`` 是同一份代码）
→ 把结果写成平台认识的产物（EvaluationReport.v1）与指标。实验本身的逻辑不在这里，所以经平台运行与直接用命令行运行，
同一组输入得到的逐回合结果相同。

环境变量（都可不设）：
  SIM2SIM_RUNS_DIR      新产物包写到哪个根目录（默认 var/sim2sim/runs）
  SIM2SIM_BUNDLE_ROOTS  额外的产物包查找根目录，用系统路径分隔符隔开
  SIM2SIM_WORKERS       并行回合进程数（默认 4；只影响耗时，不影响结果，所以不放在配置里）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from .. import baseline as BL
from ..analysis import metrics as M
from ..bundle import Bundle
from ..experiments import common as K

ARM = "deploy"
TASK_ID = "hand2-reorient"
# 逐回合指标的名字与运行级指标对应：control.<名字>_mean 或 control.<名字>_rate 是它在全部回合上的均值，
# 平台的通用对照据此在两次运行之间按回合配对（见 cyberstudio.experiments.compare_runs）。
EPISODE_METRICS = ("goals", "drop", "goals_per_min", "first_goal_success", "duration_s", "first_goal_s")


def _fail(msg: str):
    print(msg, file=sys.stderr)
    raise SystemExit(2)


def _runs_root() -> Path:
    return Path(os.environ.get("SIM2SIM_RUNS_DIR") or (K.REPO / "var" / "sim2sim" / "runs"))


def _roots() -> list[Path]:
    extra = [Path(p) for p in (os.environ.get("SIM2SIM_BUNDLE_ROOTS") or "").split(os.pathsep) if p]
    base = K.REPO / "var" / "sim2sim"
    return [_runs_root(), *extra, base / "runs", base / "probes", base / "holdout"]


def _bundle(inputs: dict, name: str) -> Bundle:
    """输入产物是产物包的清单（Sim2SimManifest，内容寻址）：按其中的 run_id 找到本机的产物包目录，并核对目录里每个文件的
    摘要与清单一致，保证实际用到的就是血缘里记录的那一份。"""
    if name not in inputs:
        _fail(f"缺少输入 {name}")
    doc = json.loads(Path(inputs[name]["path"]).read_text())
    if doc.get("schema_version") != "Sim2SimBundle.v1":
        _fail(f"输入 {name} 不是 Sim2SimBundle.v1 产物包清单")
    try:
        b = K.find_bundle(doc["run_id"], _roots())
    except FileNotFoundError as e:
        _fail(f"输入 {name}：{e}")
    if (b.manifest.get("files") or {}) != (doc.get("files") or {}):
        _fail(f"输入 {name}：本机产物包 {b.dir} 的文件清单与登记的清单不一致")
    problems = b.verify()
    if problems:
        _fail(f"输入 {name}：产物包 {b.dir} 不完整：{problems[:3]}")
    return b


def _protocol(src: Bundle, *, limit, perturb, obs_delay: int, act_delay: int) -> tuple[str, str]:
    """评测协议的摘要与状态。协议 = 编译模型 + 环境画像 + 目标序列（连同初态都来自同一个 Source 产物包）+ 条件。
    只有当模型、画像、目标序列与某个冻结基线登记的摘要完全一致，且评了全部回合时，才标为 frozen。"""
    files = src.manifest.get("files") or {}
    ident = {"source_run": src.run_id, "model_mjb": (files.get("model.mjb") or {}).get("sha256"),
             "profile": (files.get("profile.json") or {}).get("sha256"),
             "goals": (files.get("goals.npz") or {}).get("sha256"),
             "limit": limit, "perturb": perturb, "obs_delay": obs_delay, "act_delay": act_delay}
    digest = hashlib.sha256(json.dumps(ident, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    status = "draft"
    if limit is None:
        for p in sorted(BL.DIR.glob("*.json")):
            doc = json.loads(p.read_text())
            if (doc.get("model", {}).get("mjb_sha256") == ident["model_mjb"]
                    and doc.get("model", {}).get("profile_sha256") == ident["profile"]
                    and doc.get("protocol", {}).get("goals_sha256") == ident["goals"]):
                status = "frozen"
                break
    return digest, status


def deploy_eval(spec: dict) -> None:
    """冻结策略（ONNX）加可选的候选控制器，在 CPU MuJoCo 部署环境里按固定的初态与目标序列闭环评测。"""
    from ..experiments import __main__ as E          # 与命令行入口同一份实现

    cfg = spec.get("config") or {}
    inputs = spec.get("inputs") or {}
    out_dir = Path(spec["output_dir"])
    src = _bundle(inputs, "source")
    pol = _bundle(inputs, "policy")
    if not (src.dir / "model.mjb").exists():
        _fail(f"输入 source（{src.run_id}）里没有编译模型 model.mjb")
    if not (pol.dir / "policy.onnx").exists():
        _fail(f"输入 policy（{pol.run_id}）不是策略导出包：缺 policy.onnx")
    cand, cand_path = None, None
    if inputs.get("controller"):
        cand = json.loads(Path(inputs["controller"]["path"]).read_text())
        cand_path = out_dir / "controller_candidate.json"
        cand_path.write_text(json.dumps({k: v for k, v in cand.items() if k not in ("sha256", "registered_by", "session")},
                                        ensure_ascii=False))
    perturb = cfg.get("perturb") or None
    obs_delay, act_delay = int(cfg.get("obs_delay") or 0), int(cfg.get("act_delay") or 0)
    limit = cfg.get("limit")
    baseline_id = cfg.get("baseline") or None
    nominal = not (perturb or obs_delay or act_delay)
    if baseline_id and not nominal:
        _fail("baseline 只能用于名义条件（无扰动、无延迟）；扰动条件请让基线与候选在同一条件下各评一次，再做对照")

    a = argparse.Namespace(
        source=str(src.dir), onnx_bundle=str(pol.dir), policy="onnx",
        perturb=json.dumps(perturb, sort_keys=True) if perturb else None, obs_delay=obs_delay, act_delay=act_delay,
        workers=int(os.environ.get("SIM2SIM_WORKERS") or 4), max_steps=None, limit=limit, record_obs=False, arm=ARM,
        controller=str(cand_path) if cand_path else None, baseline=baseline_id, experiment="S04",
        title=f"Deploy 评测（经平台运行器，运行 {spec.get('run_id', '')}）", question=None, out=str(_runs_root()),
        checkout=None)
    b = Bundle(E.cmd_deploy(a))

    summary = b.json("summary.json")
    arm = summary["arms"][ARM]
    agg, stats, rows = arm["aggregate"], arm["episodes"], b.episodes(ARM)
    if len(stats) != len(rows):
        _fail(f"产物包 {b.run_id} 的回合统计与回合索引数量不一致")
    episodes = []
    for row, s in zip(rows, stats):
        episodes.append({
            "pair_key": f"ep{int(row['episode']):05d}", "seed": 0, "episode": int(row["episode"]),
            "result": "success" if s["first_goal_success"] else "failure",
            "terminal_reason": str(s.get("end_reason") or ""),
            "metrics": {"goals": float(s["goals"]), "drop": float(bool(s["drop"])),
                        "goals_per_min": float(s["goals_per_min"]),
                        "first_goal_success": float(bool(s["first_goal_success"])),
                        "duration_s": float(s["duration_s"]),
                        "first_goal_s": None if s["first_goal_s"] is None else float(s["first_goal_s"])}})
    digest, status = _protocol(src, limit=limit, perturb=perturb, obs_delay=obs_delay, act_delay=act_delay)
    controller_id = (cand or {}).get("candidate_id") or "baseline"
    report = {
        "schema_version": "EvaluationReport.v1", "task_id": TASK_ID, "task_version": 1, "task_status": status,
        "task_digest": digest, "domain": "deploy", "split": "nominal" if nominal else "perturbed", "target": "",
        "controller": controller_id, "twin": "", "evidence_kind": "sim",
        "n_valid": int(agg["n"]), "n_success": int(agg["first_goal_success_n"]), "n_infra_failures": 0,
        "success_rate": float(agg["first_goal_success_rate"]),
        "metrics": {k: float(agg[k]) for k in ("goals_mean", "goals_per_min_mean", "drop_rate", "duration_s_mean")
                    if agg.get(k) is not None},
        "eval_seeds": [], "episodes_per_seed": 0, "episodes": episodes, "redacted": False,
        "notes": ["被试是公开参考手 Wuji Hand 2，不是 CyberHand；证据类型是仿真",
                  f"success 指独立回合成功：首个目标在 {M.FIRST_GOAL_WINDOW_S:g} s 内达成且此前未掉落",
                  f"协议（初态、目标序列、编译模型）来自 Source 产物包 {src.run_id}；策略导出包 {pol.run_id}",
                  f"逐步数据在产物包 {b.run_id}"]}
    (out_dir / "evaluation.json").write_text(json.dumps(report, ensure_ascii=False))
    (out_dir / "bundle_manifest.json").write_text(json.dumps(b.manifest, ensure_ascii=False))

    metrics = {"control.goals_mean": agg["goals_mean"], "control.drop_rate": agg["drop_rate"],
               "control.goals_per_min_mean": agg["goals_per_min_mean"],
               "control.first_goal_success_rate": agg["first_goal_success_rate"], "control.n_episodes": int(agg["n"])}
    units = {"control.goals_per_min_mean": "1/min"}
    res = b.manifest.get("resources") or {}
    for key, name in (("sim_seconds", "cost.sim_seconds"), ("rollout_wall_s", "cost.rollout_wall_s")):
        if res.get(key) is not None:
            metrics[name] = res[key]
            units[name] = "s"
    vb = summary.get("vs_baseline")
    vb_small = None if not vb else {k: vb.get(k) for k in ("baseline", "n", "trajectory_identical", "goals_diff_mean",
                                                            "goals_diff_ci95") if k in vb}
    out = {"outputs": {
        "evaluation": {"path": "evaluation.json", "kind": "EvaluationReport",
                       "summary": {"success_rate": report["success_rate"], "n_valid": report["n_valid"],
                                   "domain": "deploy", "split": report["split"], "controller": controller_id,
                                   "task_status": status, "goals_mean": agg["goals_mean"], "drop_rate": agg["drop_rate"]}},
        "bundle": {"path": "bundle_manifest.json", "kind": "Sim2SimManifest",
                   "summary": {"experiment": b.manifest["experiment"], "title": b.manifest["title"],
                               "bundle": b.run_id, "dir": str(b.dir), "vs_baseline": vb_small}}},
        "metrics": metrics, "metric_units": units, "evidence_kind": "sim",
        "events": [{"seq": 1, "type": "log",
                    "payload": {"message": f"Deploy 评测完成：{agg['n']} 回合，产物包 {b.run_id}", "bundle": b.run_id,
                                "vs_baseline": vb_small}}]}
    (out_dir / "outputs.json").write_text(json.dumps(out, ensure_ascii=False))


OPS = {"deploy-eval": deploy_eval}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sim2sim.adapters.cyber_ops")
    ap.add_argument("op", choices=sorted(OPS))
    ap.add_argument("--input", required=True)
    a = ap.parse_args(argv)
    OPS[a.op](json.loads(Path(a.input).read_text()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
