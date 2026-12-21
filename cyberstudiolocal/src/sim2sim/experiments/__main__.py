"""Sim2Sim 实验入口：python -m sim2sim.experiments <命令> [选项]

  source         S01/S04 Source 侧：上游 mjlab + 原版权重逐步记录（--goals injected 时注入同一串目标）
  onnx           S02 准备：经上游 play 入口导出 ONNX，并存一份纯 numpy 参数
  s02            同一批真实观测上 PyTorch / ONNX Runtime / numpy 推理一致性；网络输出与实际执行量分开统计
  deploy         S04 Deploy 侧：同初态、同目标序列的 CPU MuJoCo 闭环
  s03            开环：同初态、同执行器目标序列，Deploy 回放 + Deploy 自身初值敏感性基线
  source-replay  S03 对照：在 Source（可换设备）里写入同一初态、回放同一动作序列
  sweep          S05 单因素扫描（Deploy）：摩擦 / 物体质量 / Kp / Kd / 观测延迟 / 执行延迟
  s06            S06 联合扰动（训练域随机化范围内抽样）、Hidden Target、Independent Audit
  seal           生成并封存 Hidden Target 与 Independent Audit 参数（写 vault/，只公开承诺摘要）
  analyze        重算产物包 summary.json（纯 numpy）

所有命令的输出都是 Sim2SimBundle.v1 产物包（见 sim2sim/bundle.py），默认根目录 var/sim2sim/runs。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path

import numpy as np

from ..analysis import contacts as C
from ..analysis import metrics as M
from ..analysis import traj as TR
from ..bundle import Bundle, BundleWriter, sha256_bytes, sha256_file
from . import common as K

RUNS = K.REPO / "var" / "sim2sim" / "runs"
VAULT = K.REPO / "vault" / "sim2sim"
SEALS = K.REPO / "var" / "sim2sim" / "seals.json"

# 上游训练时的域随机化范围（tasks/dex_reorient/reorient_terms.py；回放配置里全部关闭）
TRAIN_DR = {"friction": (0.7, 1.3), "object_mass": (0.4, 1.6), "kp": (0.75, 1.5), "kd": (0.5, 2.0)}
DEFAULT_LEVELS = {
    "friction": [0.4, 0.55, 0.7, 0.85, 1.0, 1.15, 1.3, 1.6],
    "object_mass": [0.25, 0.4, 0.7, 1.0, 1.3, 1.6, 2.5],
    "kp": [0.5, 0.75, 1.0, 1.25, 1.5, 2.0],
    "kd": [0.25, 0.5, 1.0, 1.5, 2.0, 3.0],
    "obs_delay": [0, 1, 2, 3, 5],
    "act_delay": [0, 1, 2, 3, 5],
}
LIGHT_KEYS = ("cmd", "cage", "goal", "qpos", "contact", "target", "ctrl", "action")


def _candidate(a):
    """--controller <候选文件>：返回 (规范化候选文档, 参数)；未给出时为 (None, None)，即基线。"""
    path = getattr(a, "controller", None)
    if not path:
        return None, None
    from ..controllers import load_candidate
    doc = load_candidate(path)
    return doc, doc["params"]


def _controller_lineage(w, cand) -> dict:
    from ..controllers import describe
    d = describe(cand)
    if cand:
        w.put_json("controller.json", cand)
    return d


def _policy_lineage(exp) -> dict:
    """策略导出包的血缘：导出包 id、检查点、迭代次数；来自 CyberResearch 时带上研究仓库版本。"""
    el = exp.manifest.get("lineage") or {}
    out = {"policy_bundle": exp.run_id, "policy_checkpoint": el.get("checkpoint"),
           "policy_checkpoint_sha256": el.get("checkpoint_sha256"),
           "policy_checkpoint_iteration": (exp.manifest.get("config") or {}).get("checkpoint_iteration")}
    out.update({k: el[k] for k in ("research_repo", "research_commit", "research_dirty", "research_diff_sha256")
                if k in el})
    return out


def _used_inputs(src: Bundle, policy: Path) -> dict:
    """这次评测实际读的文件的摘要，开跑时现算。别处的模型、画像摘要抄自 Source 产物包的清单，文件后来换过就对不上。"""
    files = [src.dir / n for n in ("model.mjb", "profile.json", "goals.npz")] + [policy]
    return {p.name: sha256_file(p) for p in files if p.exists()}


def _light(arr: dict) -> dict:
    out = {}
    for k in LIGHT_KEYS:
        if k not in arr:
            continue
        v = arr[k]
        if k == "contact":
            v = (v > 0).astype(np.uint8)
        elif v.dtype == np.float64:
            v = v.astype(np.float32)
        out[k] = v
    return out


# ------------------------------------------------------------------ source
def cmd_source(a) -> Path:
    import torch
    from ..adapters import dex_supermimic as A
    from ..source import mjlab_env as S
    checkout, ckpt = K.checkout_dir(a.checkout), Path(a.checkpoint)
    ck = A.load_checkpoint(ckpt)
    desc = A.describe(ck)
    actor = A.build_torch_actor(ck, a.device)
    cand, cparams = _candidate(a)
    env = S.build_env(a.num_envs, a.device, control_hz=desc["control_hz"], seed=a.seed, controller=cparams)
    profile = S.extract_profile(env, control_hz=desc["control_hz"])
    cfg = {k: v for k, v in vars(a).items() if k not in ("func",)}
    w = BundleWriter(a.out or RUNS, experiment=a.experiment, title=a.title or f"{a.experiment} Source 回放",
                     question=a.question or "", config=cfg, lineage=K.upstream_lineage(checkout, ckpt))
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    model = S.export_model(env, w.dir)
    w.put_json("profile.json", profile)
    w.put_json("checkpoint.json", desc)
    w.manifest["lineage"].update(model_mjb_sha256=model["mjb_sha256"],
                                 profile_sha256=sha256_file(w.dir / "profile.json"), host_env=S.host_info(a.device))
    goal_state = goal_list = None
    if a.goals == "injected":
        G = K.goal_lists(a.episodes, a.goals_per_episode, a.goal_seed)
        np.savez_compressed(w.dir / "goals.npz", goals=G)
        goal_state = S.install_goal_queues(env, [G[0]] * env.num_envs)
        goal_list = list(G)
        w.note("目标序列由实验方预先抽样并注入（世界系 SO(3) 均匀，与上游标签系均匀同分布），见 goals.npz")
    w.add_arm("source", env="source", backend="mujoco_warp", device=a.device, policy="torch",
              goals=a.goals, num_envs=a.num_envs, controller=(cand or {}).get("candidate_id", "baseline"))
    t0 = time.time()
    eps = S.run_episodes(env, lambda o: actor(o), n_episodes=a.episodes, max_steps=a.max_steps, profile=profile,
                         goal_state=goal_state, goal_lists=goal_list, record_obs=a.record_obs, log_every=a.log_every)
    wall = time.time() - t0
    env.close()
    steps = 0
    for ep in eps:
        w.add_episode("source", ep["meta"]["episode"], ep["arrays"], ep["meta"])
        steps += ep["meta"]["steps"]
    summary = _summarize_arms(w.dir, profile, {"source": [(e["arrays"], e["meta"]) for e in eps]})
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": a.device, "control_steps": steps, "num_envs": a.num_envs,
                              "sim_seconds": round(steps * profile["timing"]["control_dt"], 2),
                              "rollout_wall_s": round(wall, 2)})
    print(json.dumps({"bundle": str(out), "source": summary["arms"]["source"]["aggregate"]}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ S05 的 Source 侧（GPU）
SOURCE_SWEEP_FACTORS = ("friction", "object_mass", "kp", "kd", "act_delay")


def cmd_source_sweep(a) -> Path:
    """S05 的 Source 侧（MuJoCo Warp）：同样的因素与档位下，冻结策略在 Source 中的敏感度。

    - 摩擦、物体质量、Kp、Kd 用上游训练时同一个随机化函数与同一组几何体/刚体/执行器（startup 事件，区间退化为单点）；
      执行延迟由候选动作项实现（与 Deploy 同语义）；观测延迟目前只在 Deploy 中实现，这里不扫。
    - 每个档位单独构建环境，构建后读回实际生效的模型参数（applied）核对扰动确实生效。
    - 并行环境数 = 回合数，构建后、首次 reset 前用同一种子重新播种，所以各档位初态相同（逐回合核对并记录）；
      目标序列由 goal_seed 决定（默认与冻结基线相同）。
    - 名义档位保存完整数组，可直接作为 Deploy 扫描的输入（sweep --source <本包> --source-arm nominal），
      得到同初态、同目标、同档位的跨平台逐回合配对。
    """
    from ..adapters import dex_supermimic as A
    from ..source import mjlab_env as S
    cand, cparams = _candidate(a)
    checkout, ckpt = K.checkout_dir(a.checkout), Path(a.checkpoint)
    ck = A.load_checkpoint(ckpt)
    desc = A.describe(ck)
    actor = A.build_torch_actor(ck, a.device)
    levels = _levels(a.factor or list(SOURCE_SWEEP_FACTORS))
    bad = [f for f in levels if f not in SOURCE_SWEEP_FACTORS]
    if bad:
        raise SystemExit(f"Source 扫描不支持：{bad}；可用：{list(SOURCE_SWEEP_FACTORS)}")
    plan = [("nominal", None, None)]
    for factor, vals in levels.items():
        for v in vals:
            if not ((v == 0) if factor == "act_delay" else float(v) == 1.0):
                plan.append((f"{factor}={v:g}", factor, v))
    if a.repeat_nominal:
        # 末尾再跑一次名义条件：MuJoCo Warp 在 GPU 上并非逐位确定，两次名义结果之差是本扫描的噪声底
        plan.append(("nominal#2", None, None))
    G = K.goal_lists(a.episodes, a.goals_per_episode, a.goal_seed)
    w = BundleWriter(a.out or RUNS, experiment="S05S", title=a.title or "S05 单因素扫描（Source，MuJoCo Warp）",
                     question="与 Deploy 扫描同样的因素与档位下，冻结策略在 Source 中的任务表现如何变化；两边的敏感度是否一致",
                     config={k: v for k, v in vars(a).items() if k not in ("func",)} | {"levels": levels,
                                                                                       "train_dr_ranges": TRAIN_DR},
                     lineage=K.upstream_lineage(checkout, ckpt))
    np.savez_compressed(w.dir / "goals.npz", goals=G)
    w.note("各档位同一批初态（构建后重新播种，逐回合核对见各臂 init_identical_to_nominal）；目标序列见 goals.npz")
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    arms: dict[str, list] = {}
    init_ref = None
    profile = None
    t0 = time.time()
    steps = 0
    for arm, factor, v in plan:
        tb = time.time()
        perturb = {factor: float(v)} if factor in S.SOURCE_FACTORS else None
        ad = int(v) if factor == "act_delay" else 0
        env = S.build_env(a.episodes, a.device, control_hz=desc["control_hz"], seed=a.seed, perturb=perturb,
                          controller=cparams, act_delay=ad)
        applied = S.applied_model_ratios(env)
        if profile is None:
            profile = S.extract_profile(env, control_hz=desc["control_hz"])
            model = S.export_model(env, w.dir)
            w.put_json("profile.json", profile)
            w.put_json("checkpoint.json", desc)
            w.manifest["lineage"].update(model_mjb_sha256=model["mjb_sha256"],
                                         profile_sha256=sha256_file(w.dir / "profile.json"),
                                         host_env=S.host_info(a.device))
        env.seed(a.seed)
        goal_state = S.install_goal_queues(env, [G[0]] * env.num_envs)
        eps = S.run_episodes(env, lambda o: actor(o), n_episodes=a.episodes, max_steps=a.max_steps, profile=profile,
                             goal_state=goal_state, goal_lists=list(G), log_every=a.log_every)
        env.close()
        init = np.stack([np.concatenate([e["arrays"]["qpos"][0], e["arrays"]["qvel"][0]]) for e in eps])
        if init_ref is None:
            init_ref = init
        same = int(np.sum(np.all(init == init_ref, axis=1)))
        w.add_arm(arm, env="source", backend="mujoco_warp", device=a.device, factor=factor, level=v, perturb=perturb,
                  act_delay=ad, applied=applied, init_identical_to_nominal=same,
                  in_train_dr=(None if factor not in TRAIN_DR else TRAIN_DR[factor][0] <= float(v) <= TRAIN_DR[factor][1]))
        for ep in eps:
            w.add_episode(arm, ep["meta"]["episode"], ep["arrays"] if arm == "nominal" else _light(ep["arrays"]), ep["meta"])
            steps += ep["meta"]["steps"]
        arms[arm] = [(e["arrays"], e["meta"]) for e in eps]
        agg = M.aggregate([M.episode_stats(x, m, profile) for x, m in arms[arm]])
        changed = {k: (x["ratio_min"], x["changed"]) for k, x in applied.items() if x["changed"]}
        print(f"[source-sweep] {arm}: goals {agg['goals_mean']} drop {agg['drop_rate']} 初态一致 {same}/{len(eps)} "
              f"生效 {changed} ({time.time() - tb:.0f}s)", flush=True)
    summary = _summarize_arms(w.dir, profile, arms, reference="nominal")
    summary["sweep"] = _sweep_table(w.manifest["arms"], summary)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": a.device, "control_steps": steps, "num_envs": a.episodes,
                              "sim_seconds": round(steps * profile["timing"]["control_dt"], 2),
                              "rollout_wall_s": round(time.time() - t0, 2)})
    print(json.dumps({"bundle": str(out)}, ensure_ascii=False))
    return out


def cmd_xsweep(a) -> Path:
    """S05X：Source 扫描与 Deploy 扫描的跨平台对照。只做分析，不跑仿真。

    要求 Deploy 扫描以 Source 扫描包的名义臂为初态与目标来源（sweep --source <S05S> --source-arm nominal），
    这样两边每个档位都是同一批回合，可以逐回合配对。"""
    sb, db = Bundle(a.source_sweep), Bundle(a.deploy_sweep)
    dl = db.manifest.get("lineage") or {}
    if dl.get("source_run") != sb.run_id or dl.get("source_arm") != "nominal":
        raise SystemExit("Deploy 扫描必须以该 Source 扫描包的名义臂为输入（sweep --source <S05S 包> --source-arm nominal）")
    prof = sb.profile()

    def stats(b, arm):
        rows = sorted(b.episodes(arm), key=lambda r: r["episode"])
        return {r["episode"]: M.episode_stats(b.arrays(r), r, prof) for r in rows}

    s_arms = {m["arm"]: m for m in sb.manifest["arms"]}
    d_arms = {m["arm"]: m for m in db.manifest["arms"]}
    s_nom, d_nom = stats(sb, "nominal"), stats(db, "nominal")
    eps = sorted(set(s_nom) & set(d_nom))
    g = lambda st: [st[e]["goals"] for e in eps]  # noqa: E731
    rows = []
    for arm, meta in s_arms.items():
        if meta.get("factor") is None or arm not in d_arms:
            continue
        s_l, d_l = stats(sb, arm), stats(db, arm)
        if not set(eps) <= set(s_l) or not set(eps) <= set(d_l):
            continue
        rel = M.relative_sensitivity(g(s_nom), g(s_l), g(d_nom), g(d_l), seed=a.seed)
        sa, da = M.aggregate([s_l[e] for e in eps]), M.aggregate([d_l[e] for e in eps])
        rows.append({"arm": arm, "factor": meta["factor"], "level": meta["level"], "in_train_dr": meta.get("in_train_dr"),
                     "source": {k: sa[k] for k in ("goals_mean", "goals_ci95", "drop_rate")},
                     "deploy": {k: da[k] for k in ("goals_mean", "goals_ci95", "drop_rate")},
                     "deploy_minus_source": M.paired([s_l[e] for e in eps], [d_l[e] for e in eps], seed=a.seed),
                     **rel})
    noise = None
    if "nominal#2" in s_arms:
        s_rep = stats(sb, "nominal#2")
        noise = M.paired([s_nom[e] for e in eps], [s_rep[e] for e in eps], seed=a.seed)
    nominal = M.paired([s_nom[e] for e in eps], [d_nom[e] for e in eps], seed=a.seed)
    w = BundleWriter(a.out or RUNS, experiment="S05X", title="S05 跨平台对照：Source 与 Deploy 的扰动敏感度",
                     question="同初态、同目标、同档位下，两边对各因素的敏感度是否一致；哪些档位差异超出 Source 自身的噪声底",
                     config={"source_sweep": sb.run_id, "deploy_sweep": db.run_id, "n_episodes": len(eps)},
                     lineage={"source_sweep": sb.run_id, "deploy_sweep": db.run_id,
                              "source_run": sb.run_id, "deploy_run": db.run_id})
    w.add_arm("analysis", env="none", note="只含汇总；逐回合数据见两个扫描包")
    nom_agg = {"source": M.aggregate([s_nom[e] for e in eps]), "deploy": M.aggregate([d_nom[e] for e in eps])}
    summary = {"n_episodes": len(eps), "rows": rows, "nominal": {k: {f: v[f] for f in ("goals_mean", "goals_ci95", "drop_rate")}
                                                                 for k, v in nom_agg.items()},
               "nominal_deploy_minus_source": nominal, "source_noise_floor": noise, "train_dr_ranges": TRAIN_DR,
               "definitions": {"rel": "该档位目标数均值 / 同平台名义目标数均值（同一批回合）",
                               "diff": "deploy_rel − source_rel；95% 区间按回合联合自助抽样",
                               "source_noise_floor": "Source 两次名义运行（nominal 与 nominal#2）的逐回合差：GPU 非确定性"}}
    w.put_json("summary.json", summary)
    out = w.finish()
    print(json.dumps({"bundle": str(out), "rows": len(rows)}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ onnx
def cmd_onnx(a) -> Path:
    from ..adapters import dex_supermimic as A
    from ..deploy.policy import NumpyPolicy
    checkout, ckpt = K.checkout_dir(a.checkout), Path(a.checkpoint)
    ck = A.load_checkpoint(ckpt)
    w = BundleWriter(a.out or RUNS, experiment="S02", title="策略导出：ONNX（上游入口）与 numpy 参考参数",
                     question="", config={"device": a.device}, lineage=K.upstream_lineage(checkout, ckpt))
    info = A.export_onnx_via_upstream(ckpt, w.dir / "policy.onnx", checkout=checkout, device=a.device,
                                      env={"MUJOCO_GL": os.environ.get("MUJOCO_GL", "disable")})
    try:   # numpy 参考实现只认发布版的网络结构；研究改了结构时跳过（Deploy 用 ONNX）
        NumpyPolicy.save_npz(A.numpy_actor_params(ck), w.dir / "policy_numpy.npz")
    except Exception as e:  # noqa: BLE001
        w.note(f"未导出 numpy 参考参数（网络结构与发布版不同）：{type(e).__name__}: {str(e)[:200]}")
    try:
        w.put_json("checkpoint.json", A.describe(ck))
    except Exception as e:  # noqa: BLE001
        w.note(f"未生成检查点结构说明：{type(e).__name__}: {str(e)[:200]}")
    w.manifest["config"]["checkpoint_iteration"] = ck.get("iteration")
    w.put_json("export.json", {k: v for k, v in info.items() if k != "stdout_tail"})
    w.manifest["lineage"].update(onnx_sha256=info["onnx_sha256"])
    w.add_arm("export", env="none", backend="onnx", device=a.device)
    out = w.finish()
    print(json.dumps({"bundle": str(out), "onnx_sha256": info["onnx_sha256"], "meta": info["meta"]}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ s02
def cmd_s02(a) -> Path:
    import torch
    from ..adapters import dex_supermimic as A
    from ..deploy.policy import NumpyPolicy, OnnxPolicy
    src, exp = Bundle(a.source), Bundle(a.onnx_bundle)
    ckpt = Path(a.checkpoint)
    ck = A.load_checkpoint(ckpt)
    obs, rec, tgt, ctrl = [], [], [], []
    for row in src.episodes("source")[: a.limit]:
        arr = src.arrays(row)
        if "obs" not in arr:
            raise SystemExit("Source 产物包没有记录观测（需要 --record-obs）")
        obs.append(arr["obs"][:-1])
        rec.append(arr["action"])
        tgt.append(arr["target"])
        ctrl.append(arr["ctrl"])
    X = np.concatenate(obs).astype(np.float32)
    rec = np.concatenate(rec)
    w = BundleWriter(a.out or RUNS, experiment="S02", title="S02 PyTorch / ONNX 推理一致性",
                     question="同一批真实观测与历史输入下，PyTorch、ONNX Runtime 与 numpy 三种推理的输出是否一致",
                     config={"source": src.run_id, "onnx_bundle": exp.run_id, "n_obs": int(len(X))},
                     lineage={**K.upstream_lineage(K.checkout_dir(a.checkout), ckpt),
                              "onnx_sha256": sha256_file(exp.dir / "policy.onnx"), "source_run": src.run_id})
    outs = {}
    t = time.time()
    with torch.no_grad():
        outs["torch_cpu"] = A.build_torch_actor(ck, "cpu")(torch.as_tensor(X)).numpy()
    times = {"torch_cpu": time.time() - t}
    if torch.cuda.is_available():
        t = time.time()
        with torch.no_grad():
            outs["torch_cuda"] = A.build_torch_actor(ck, "cuda:0")(torch.as_tensor(X, device="cuda:0")).cpu().numpy()
        times["torch_cuda"] = time.time() - t
    onnx = OnnxPolicy(exp.dir / "policy.onnx")
    t = time.time()
    outs["onnxruntime"] = np.concatenate([onnx(X[i:i + 4096]) for i in range(0, len(X), 4096)])
    times["onnxruntime"] = time.time() - t
    t = time.time()
    outs["numpy"] = NumpyPolicy.from_npz(exp.dir / "policy_numpy.npz")(X)
    times["numpy"] = time.time() - t
    outs["recorded_source"] = rec
    pairs = {}
    names = list(outs)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            d = np.abs(outs[names[i]].astype(np.float64) - outs[names[j]].astype(np.float64))
            pairs[f"{names[i]}|{names[j]}"] = {"max": float(d.max()), "mean": float(d.mean()),
                                              "p999": float(np.quantile(d, 0.999))}
    T = np.concatenate(tgt)
    U = np.concatenate(ctrl)
    prof = src.profile()
    lo = np.asarray(prof["robot"]["soft_joint_pos_limits"])[:, 0]
    hi = np.asarray(prof["robot"]["soft_joint_pos_limits"])[:, 1]
    raw = np.clip(np.asarray(prof["robot"]["default_joint_pos"]) + np.clip(rec, -1, 1) * prof["controller"]["action_scale"], lo, hi)
    executed = {
        "net_output_abs_max": float(np.abs(rec).max()),
        "net_output_saturated_frac(|a|>0.99)": float((np.abs(rec) > 0.99).mean()),
        "raw_target_clipped_by_soft_limit_frac": float(((raw <= lo + 1e-12) | (raw >= hi - 1e-12)).mean()),
        "ema_target_minus_raw_target_abs_mean_rad": float(np.abs(T - raw).mean()),
        "ctrl_minus_target_abs_max_rad": float(np.abs(U - T).max()),
        "note": "网络输出 a（tanh 后）→ 原始目标 raw=clip(q0+0.5a, 软限位) → EMA 目标 c → 执行器目标 u=c−编码器偏置（回放配置偏置为 0）",
    }
    summary = {"n_obs": int(len(X)), "pairs": pairs, "seconds": {k: round(v, 3) for k, v in times.items()},
               "executed_vs_network": executed,
               "onnx": {"sha256": sha256_file(exp.dir / "policy.onnx"), "runtime": onnx.version,
                        "export_meta": exp.json("export.json")}}
    w.add_arm("inference", env="none", backends=names)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu+cuda" if "torch_cuda" in outs else "cpu"})
    print(json.dumps({"bundle": str(out), "pairs": pairs}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ deploy (S04)
def cmd_deploy(a) -> Path:
    src = Bundle(a.source)
    prof = src.profile()
    pairs = K.load_source_pairs(src, limit=a.limit)
    exp = Bundle(a.onnx_bundle)
    perturb = json.loads(a.perturb) if a.perturb else None
    cand, cparams = _candidate(a)
    if a.baseline and (perturb or a.obs_delay or a.act_delay):
        raise SystemExit("--baseline 只能用于名义条件（无扰动、无延迟）；扰动条件请让基线与候选在同一条件下各跑一次再 compare")
    ppath = exp.dir / ("policy.onnx" if a.policy == "onnx" else "policy_numpy.npz")
    w = BundleWriter(a.out or RUNS, experiment=a.experiment, title=a.title or "S04 冻结策略 Source / Deploy 闭环对照",
                     question=a.question or "冻结策略在 CPU MuJoCo 独立部署环境中，能否保持与原版 Source 环境相当的任务表现",
                     config={k: v for k, v in vars(a).items() if k != "func"},
                     lineage={"source_run": src.run_id, **{k: src.manifest["lineage"].get(k) for k in (
                         "upstream_commit", "checkpoint_sha256", "model_mjb_sha256", "profile_sha256")},
                              "policy_file": ppath.name, "policy_sha256": sha256_file(ppath), **_policy_lineage(exp),
                              "inputs_sha256": _used_inputs(src, ppath)})
    w.put_json("profile.json", prof)
    import mujoco
    ctl = _controller_lineage(w, cand)
    w.manifest["lineage"]["controller"] = ctl
    w.add_arm(a.arm, env="deploy", backend=f"mujoco {mujoco.__version__} (CPU, float64)", device="cpu",
              policy=a.policy, perturb=perturb, obs_delay=a.obs_delay, act_delay=a.act_delay, controller=ctl)
    jobs = [{"episode": p["episode"], "init": p["init"], "goals": p["goals"], "max_steps": a.max_steps,
             "record_obs": a.record_obs} for p in pairs]
    t0 = time.time()
    res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=perturb,
                            obs_delay=a.obs_delay, act_delay=a.act_delay, policy_kind=a.policy, policy_path=ppath,
                            workers=a.workers, controller=cparams)
    steps = 0
    for r in res:
        w.add_episode(a.arm, r["meta"]["episode"], r["arrays"], r["meta"])
        steps += r["meta"]["steps"]
    src_eps = [(src.arrays(p["source_meta"]), p["source_meta"]) for p in pairs]
    summary = _summarize_arms(w.dir, prof, {"source": src_eps, a.arm: [(r["arrays"], r["meta"]) for r in res]},
                              reference="source", external={"source": src.run_id})
    if a.baseline:
        summary["vs_baseline"] = _vs_baseline(a.baseline, res)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu", "workers": a.workers, "control_steps": steps,
                              "sim_seconds": round(steps * prof["timing"]["control_dt"], 2),
                              "rollout_wall_s": round(time.time() - t0, 2)})
    print(json.dumps({"bundle": str(out), "arms": {k: v["aggregate"] for k, v in summary["arms"].items()},
                      "paired": summary.get("paired"), "vs_baseline": summary.get("vs_baseline")}, ensure_ascii=False))
    return out


def _vs_baseline(baseline_id: str, res: list[dict]) -> dict:
    """与冻结基线的参考结果逐回合配对（同一批初态与目标、名义条件）。"""
    from .. import baseline as BL
    doc = BL.load(baseline_id)
    ref = {r["episode"]: r for r in doc["reference"]["per_episode"]}
    rows = [(ref[r["meta"]["episode"]], BL.fingerprint(r["arrays"], r["meta"])) for r in res if r["meta"]["episode"] in ref]
    same = BL.compare([x for x, _ in rows], [y for _, y in rows])
    return {"baseline": baseline_id, **M.paired_goals_drop([x["goals"] for x, _ in rows], [y["goals"] for _, y in rows],
                                                           [x["end_reason"] == "drop" for x, _ in rows],
                                                           [y["end_reason"] == "drop" for _, y in rows]),
            # 轨迹指纹与基线逐位一致的回合数：候选若与基线等价，应全部一致
            "trajectory_identical": same["identical"]}


# ------------------------------------------------------------------ s03
def cmd_s03(a) -> Path:
    from ..deploy.env import DeployEnv, run_episode
    src = Bundle(a.source)
    prof = src.profile()
    rows = src.episodes("source")[: a.limit]
    w = BundleWriter(a.out or RUNS, experiment="S03", title="S03 同初态、同控制序列的开环对照",
                     question="相同初始状态与实际执行器目标序列下，Deploy（CPU MuJoCo）与 Source（MuJoCo Warp）的运动学与开环动力学差多少、多久分叉",
                     config={"source": src.run_id, "limit": a.limit, "eps": a.eps},
                     lineage={"source_run": src.run_id, **{k: src.manifest["lineage"].get(k) for k in (
                         "upstream_commit", "checkpoint_sha256", "model_mjb_sha256", "profile_sha256")}})
    w.put_json("profile.json", prof)
    env = DeployEnv(src.dir / "model.mjb", prof)
    w.add_arm("deploy_ctrl_replay", env="deploy", backend="mujoco CPU float64", replay="source ctrl")
    w.add_arm("deploy_ctrl_replay_eps", env="deploy", backend="mujoco CPU float64", replay="source ctrl",
              init_perturbation=f"手指关节初值 +{a.eps} rad（Deploy 自身敏感性基线）")
    div_sd, div_dd, kin = [], [], []
    for row in rows:
        arr = src.arrays(row)
        init = K.init_from_source(arr, row)
        g = arr["goal"][[0]]
        r1 = run_episode(env, None, init=init, goals=g, ctrls=arr["ctrl"])
        init2 = dict(init, qpos=init["qpos"].copy())
        init2["qpos"][np.asarray(prof["robot"]["qpos_adr"])] += a.eps
        r2 = run_episode(env, None, init=init2, goals=g, ctrls=arr["ctrl"])
        w.add_episode("deploy_ctrl_replay", row["episode"], _light(r1["arrays"]), r1["meta"])
        w.add_episode("deploy_ctrl_replay_eps", row["episode"], _light(r2["arrays"]), r2["meta"])
        div_sd.append(TR.divergence(arr, r1["arrays"], prof))
        div_dd.append(TR.divergence(r1["arrays"], r2["arrays"], prof))
        if "obs" in arr:
            kin.append(_kinematic_check(env, arr, prof))
    summary = {
        "source_vs_deploy": TR.summarize_divergences(div_sd),
        "deploy_vs_deploy_eps": TR.summarize_divergences(div_dd),
        "curves": {"source_vs_deploy": {k: TR.median_curve(div_sd, k, stride=5) for k in ("cube_ori_deg", "cube_pos_mm", "joint_maxabs_rad")},
                   "deploy_vs_deploy_eps": {k: TR.median_curve(div_dd, k, stride=5) for k in ("cube_ori_deg", "cube_pos_mm", "joint_maxabs_rad")}},
        "kinematics": _kin_summary(kin),
        "eps": a.eps,
    }
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu"})
    print(json.dumps({"bundle": str(out), "source_vs_deploy": summary["source_vs_deploy"],
                      "deploy_vs_deploy_eps": summary["deploy_vs_deploy_eps"], "kinematics": summary["kinematics"]},
                     ensure_ascii=False))
    return out


def _newest_layout(prof):
    offs, off = [], 0
    for t in prof["observation"]["terms"]:
        D, H = t["dim"], max(t["history"], 1)
        offs.append((t["name"], t["func"], off + D * (H - 1), D))
        off += D * H
    return offs


def _kinematic_check(env, arr, prof) -> dict:
    """把 Source 记录的每一步状态与内部量强制写入 Deploy，重算当前帧观测并与 Source 记录逐项比较。"""
    import mujoco
    offs = _newest_layout(prof)
    worst = {name: 0.0 for name, *_ in offs}
    for t in range(len(arr["qpos"])):
        env.d.qpos[:] = arr["qpos"][t]
        env.d.qvel[:] = arr["qvel"][t]
        mujoco.mj_forward(env.m, env.d)
        env.target = arr["target"][t - 1] if t > 0 else env.default_q.copy()
        env.prev_action = arr["action"][t - 2].astype(np.float64) if t > 1 else np.zeros(env.nj)
        env.goal = arr["goal"][t]
        s = env._sensors()
        for name, func, start, D in offs:
            d = float(np.abs(env._term(func, s) - arr["obs"][t][start:start + D]).max())
            worst[name] = max(worst[name], d) if np.isfinite(d) else float("inf")     # max() 会悄悄丢掉 NaN
    return worst


def _kin_summary(kin: list[dict]) -> dict:
    if not kin:
        return {"n_episodes": 0, "note": "Source 产物包未记录观测，跳过运动学逐项比较"}
    keys = kin[0].keys()
    return {"n_episodes": len(kin), "max_abs_diff_per_term": {k: max(d[k] for d in kin) for k in keys}}


# ------------------------------------------------------------------ source-replay
def cmd_source_replay(a) -> Path:
    import torch
    from ..source import mjlab_env as S
    src = Bundle(a.source)
    prof = src.profile()
    rows = src.episodes("source")[: a.limit]
    env = S.build_env(1, a.device, seed=0)
    w = BundleWriter(a.out or RUNS, experiment="S03", title=f"S03 Source 回放（{a.device}）：同初态、同动作序列",
                     question="同一 MuJoCo Warp 后端换设备（CPU / CUDA）时，同初态、同动作序列的轨迹差多少",
                     config={"source": src.run_id, "device": a.device, "limit": a.limit},
                     lineage={"source_run": src.run_id, **{k: src.manifest["lineage"].get(k) for k in (
                         "upstream_commit", "checkpoint_sha256", "model_mjb_sha256", "profile_sha256")},
                              "host_env": S.host_info(a.device)})
    w.put_json("profile.json", prof)
    w.add_arm("source_action_replay", env="source", backend="mujoco_warp", device=a.device)
    d = env.sim.data
    divs = []
    for row in rows:
        arr = src.arrays(row)
        env.reset()
        d.qpos[0] = torch.as_tensor(arr["qpos"][0], dtype=d.qpos.dtype, device=env.device)
        d.qvel[0] = torch.as_tensor(arr["qvel"][0], dtype=d.qvel.dtype, device=env.device)
        d.mocap_pos[0, 0] = torch.as_tensor(row["mocap_pos"], dtype=d.mocap_pos.dtype, device=env.device)
        d.mocap_quat[0, 0] = torch.as_tensor(row["mocap_quat"], dtype=d.mocap_quat.dtype, device=env.device)
        env.sim.forward()
        q, ctrl = [d.qpos[0].detach().cpu().numpy().astype(np.float64)], []
        reason = "truncated"
        for t in range(len(arr["action"])):
            _, _, term, to, _ = env.step(torch.as_tensor(arr["action"][t][None], device=env.device))
            q.append(d.qpos[0].detach().cpu().numpy().astype(np.float64))
            ctrl.append(d.ctrl[0].detach().cpu().numpy().astype(np.float64))
            if bool(term[0]) or bool(to[0]):
                reason = "drop" if bool(env.termination_manager.get_term("cage_drop")[0]) else "timeout"
                break
        rep = {"qpos": np.stack(q), "ctrl": np.stack(ctrl)}
        w.add_episode("source_action_replay", row["episode"], rep, {"steps": len(ctrl), "end_reason": reason})
        divs.append(TR.divergence(arr, rep, prof))
    env.close()
    summary = {"source_vs_source_replay": TR.summarize_divergences(divs),
               "curves": {k: TR.median_curve(divs, k, stride=5) for k in ("cube_ori_deg", "cube_pos_mm", "joint_maxabs_rad")}}
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": a.device})
    print(json.dumps({"bundle": str(out), "summary": summary["source_vs_source_replay"]}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ sweep (S05)
def _levels(spec: list[str] | None) -> dict:
    if not spec:
        return dict(DEFAULT_LEVELS)
    out = {}
    for s in spec:
        name, _, vals = s.partition("=")
        out[name] = [float(v) if name not in ("obs_delay", "act_delay") else int(v) for v in vals.split(",")] if vals \
            else DEFAULT_LEVELS[name]
    return out


def cmd_sweep(a) -> Path:
    cand, cparams = _candidate(a)
    src, exp = Bundle(a.source), Bundle(a.onnx_bundle)
    prof = src.profile()
    pairs = K.load_source_pairs(src, arm=a.source_arm, limit=a.limit)
    levels = _levels(a.factor)
    ppath = exp.dir / "policy.onnx"
    w = BundleWriter(a.out or RUNS, experiment="S05", title=a.title or "S05 单因素扫描（Deploy）",
                     question="摩擦、物体质量、Kp、Kd、观测延迟、执行延迟各自偏离名义值时，冻结策略的任务表现如何变化",
                     config={"source": src.run_id, "source_arm": a.source_arm, "levels": levels, "limit": a.limit,
                             "max_steps": a.max_steps, "train_dr_ranges": TRAIN_DR},
                     lineage={"source_run": src.run_id, "source_arm": a.source_arm, **{k: src.manifest["lineage"].get(k) for k in (
                         "upstream_commit", "checkpoint_sha256", "model_mjb_sha256", "profile_sha256")},
                              "policy_sha256": sha256_file(ppath), **_policy_lineage(exp)})
    w.put_json("profile.json", prof)
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    arms: dict[str, list] = {}
    t0 = time.time()
    steps = 0
    plan = [("nominal", None, None)]
    for factor, vals in levels.items():
        for v in vals:
            nominal = (v == 0) if factor in ("obs_delay", "act_delay") else float(v) == 1.0
            if not nominal:
                plan.append((f"{factor}={v:g}", factor, v))
    jobs = [{"episode": p["episode"], "init": p["init"], "goals": p["goals"], "max_steps": a.max_steps} for p in pairs]
    for arm, factor, v in plan:
        perturb = {factor: float(v)} if factor in TRAIN_DR else None
        od = int(v) if factor == "obs_delay" else 0
        ad = int(v) if factor == "act_delay" else 0
        res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=perturb,
                                obs_delay=od, act_delay=ad, policy_kind="onnx", policy_path=ppath, workers=a.workers, controller=cparams)
        w.add_arm(arm, env="deploy", factor=factor, level=v, perturb=perturb, obs_delay=od, act_delay=ad,
                  in_train_dr=(None if factor not in TRAIN_DR else TRAIN_DR[factor][0] <= float(v) <= TRAIN_DR[factor][1]))
        for r in res:
            w.add_episode(arm, r["meta"]["episode"], _light(r["arrays"]), r["meta"])
            steps += r["meta"]["steps"]
        arms[arm] = [(r["arrays"], r["meta"]) for r in res]
        agg = M.aggregate([M.episode_stats(x, m, prof) for x, m in arms[arm]])
        print(f"[sweep] {arm}: goals {agg['goals_mean']} drop {agg['drop_rate']} first {agg['first_goal_success_rate']} "
              f"({time.time() - t0:.0f}s)", flush=True)
    summary = _summarize_arms(w.dir, prof, arms, reference="nominal")
    summary["sweep"] = _sweep_table(w.manifest["arms"], summary)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu", "workers": a.workers, "control_steps": steps,
                              "sim_seconds": round(steps * prof["timing"]["control_dt"], 2),
                              "rollout_wall_s": round(time.time() - t0, 2)})
    print(json.dumps({"bundle": str(out)}, ensure_ascii=False))
    return out


def _sweep_table(arms_meta: list[dict], summary: dict) -> dict:
    nominal = summary["arms"]["nominal"]["aggregate"]
    table: dict[str, list] = {}
    for meta in arms_meta:
        factor = meta.get("factor")
        if factor is None:
            continue
        agg = summary["arms"][meta["arm"]]["aggregate"]
        table.setdefault(factor, []).append({"level": meta["level"], "arm": meta["arm"], "in_train_dr": meta.get("in_train_dr"),
                                             **{k: agg[k] for k in ("goals_mean", "goals_ci95", "drop_rate", "drop_rate_ci95",
                                                                    "first_goal_success_rate", "first_goal_success_ci95")}})
    for factor, rows in table.items():
        nominal_level = 0 if factor in ("obs_delay", "act_delay") else 1.0
        rows.append({"level": nominal_level, "arm": "nominal", "in_train_dr": True if factor in TRAIN_DR else None,
                     **{k: nominal[k] for k in ("goals_mean", "goals_ci95", "drop_rate", "drop_rate_ci95",
                                                "first_goal_success_rate", "first_goal_success_ci95")}})
        rows.sort(key=lambda r: r["level"])
    return table


# ------------------------------------------------------------------ grid（S05 双因素网格，画热力图）
def cmd_grid(a) -> Path:
    cand, cparams = _candidate(a)
    src, exp = Bundle(a.source), Bundle(a.onnx_bundle)
    prof = src.profile()
    pairs = K.load_source_pairs(src, limit=a.limit)
    (xn, _, xv), (yn, _, yv) = a.x.partition("="), a.y.partition("=")
    xs = [float(v) for v in xv.split(",")]
    ys = [float(v) for v in yv.split(",")]
    for n in (xn, yn):
        if n not in TRAIN_DR:
            raise SystemExit(f"网格只支持模型参数 {sorted(TRAIN_DR)}")
    ppath = exp.dir / "policy.onnx"
    w = BundleWriter(a.out or RUNS, experiment="S05", title=f"S05 双因素网格：{xn} × {yn}（Deploy）",
                     question=f"{xn} 与 {yn} 同时偏离名义值时冻结策略的表现（热力图）",
                     config={"source": src.run_id, "x": {xn: xs}, "y": {yn: ys}, "limit": a.limit,
                             "max_steps": a.max_steps, "train_dr_ranges": TRAIN_DR},
                     lineage={"source_run": src.run_id, **{k: src.manifest["lineage"].get(k) for k in (
                         "upstream_commit", "checkpoint_sha256", "model_mjb_sha256", "profile_sha256")},
                              "policy_sha256": sha256_file(ppath)})
    w.put_json("profile.json", prof)
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    jobs = [{"episode": p["episode"], "init": p["init"], "goals": p["goals"], "max_steps": a.max_steps} for p in pairs]
    arms, cells = {}, []
    t0 = time.time()
    for x in xs:
        for y in ys:
            arm = f"{xn}={x:g}|{yn}={y:g}"
            perturb = {xn: x, yn: y}
            res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=perturb,
                                    policy_kind="onnx", policy_path=ppath, workers=a.workers, controller=cparams)
            w.add_arm(arm, env="deploy", perturb=perturb)
            for r in res:
                w.add_episode(arm, r["meta"]["episode"], _light(r["arrays"]), r["meta"])
            arms[arm] = [(r["arrays"], r["meta"]) for r in res]
            agg = M.aggregate([M.episode_stats(arr, m, prof) for arr, m in arms[arm]])
            cells.append({"x": x, "y": y, "arm": arm, **{k: agg[k] for k in (
                "goals_mean", "goals_ci95", "drop_rate", "first_goal_success_rate", "end_reasons")}})
            print(f"[grid] {arm}: goals {agg['goals_mean']} drop {agg['drop_rate']} ({time.time() - t0:.0f}s)", flush=True)
    summary = _summarize_arms(w.dir, prof, arms)
    summary["grid"] = {"x": xn, "y": yn, "xs": xs, "ys": ys, "cells": cells, "train_dr": {xn: TRAIN_DR[xn], yn: TRAIN_DR[yn]}}
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu", "workers": a.workers, "rollout_wall_s": round(time.time() - t0, 2)})
    print(json.dumps({"bundle": str(out)}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ s07（基于失败结果的针对性探测：规划 + 预留接口）
def cmd_s07(a) -> Path:
    """读取 S04/S05/S06 的汇总，按“对表现的影响 × 离训练范围的距离”给待辨识参数排序，输出探测计划。

    本命令只做确定性规划，不做系统辨识；辨识与候选模型验证的接口在 PROBE_INTERFACE 中声明，等待后续实现。
    """
    sweeps = [Bundle(p) for p in a.sweep]
    s04 = Bundle(a.s04) if a.s04 else None
    s06 = Bundle(a.s06) if a.s06 else None
    ranking = []
    for b in sweeps:
        table = (b.json("summary.json") or {}).get("sweep") or {}
        for factor, rows in table.items():
            nom = next((r for r in rows if r["arm"] == "nominal"), None)
            if not nom:
                continue
            worst = min(rows, key=lambda r: r["goals_mean"])
            near = [r for r in rows if r["arm"] != "nominal" and (r.get("in_train_dr") or factor in ("obs_delay", "act_delay") and r["level"] <= 2)]
            near_drop = max([nom["goals_mean"] - r["goals_mean"] for r in near] or [0.0])
            ranking.append({"factor": factor, "nominal_goals": nom["goals_mean"], "worst_level": worst["level"],
                            "worst_goals": worst["goals_mean"], "max_loss_goals": round(nom["goals_mean"] - worst["goals_mean"], 3),
                            "max_loss_within_train_range": round(near_drop, 3), "source_run": b.run_id})
    ranking.sort(key=lambda r: (-r["max_loss_within_train_range"], -r["max_loss_goals"]))
    failures = {}
    if s04:
        arms = (s04.json("summary.json") or {}).get("arms", {})
        failures = {arm: {"drop_rate": v["aggregate"].get("drop_rate"), "pre_drop_contacts": (v.get("contacts") or {}).get("pre_drop")}
                    for arm, v in arms.items()}
    sens = (s06.json("summary.json") or {}).get("joint_dr_sensitivity") if s06 else None
    plan = []
    for r in ranking[:3]:
        f = r["factor"]
        probe = {"friction": "指尖压紧后切向推/拉方块（滑移起点与稳态摩擦力）",
                 "object_mass": "托举静止 + 小幅竖直加减速（支撑力与加速度比）",
                 "kp": "单关节小幅阶跃（稳态误差与上升时间）",
                 "kd": "单关节阶跃超调与衰减（阻尼比）",
                 "obs_delay": "关节指令方波与编码器回读互相关（观测时延）",
                 "act_delay": "指令方波与力矩/电流起变时刻（执行时延）"}.get(f, "待定")
        plan.append({"factor": f, "why": f"训练范围内最大目标数损失 {r['max_loss_within_train_range']}，全范围最大损失 {r['max_loss_goals']}",
                     "probe": probe, "decides": "若辨识值落在表现陡降区，优先在该参数上做针对性随机化或补偿"})
    w = BundleWriter(a.out or RUNS, experiment="S07", title="S07 基于失败结果的针对性探测计划（规划，未执行辨识）",
                     question="下一步应先辨识哪些物理参数、用什么探测动作",
                     config={"sweeps": [b.run_id for b in sweeps], "s04": s04.run_id if s04 else None,
                             "s06": s06.run_id if s06 else None},
                     lineage={"inputs": [b.run_id for b in sweeps] + [x.run_id for x in (s04, s06) if x]})
    summary = {"ranking": ranking, "failures": failures, "joint_dr_sensitivity": sens, "probe_plan": plan,
               "interface": PROBE_INTERFACE,
               "status": "规划完成；系统辨识与候选模型验证未实现（接口已声明）"}
    w.put_json("summary.json", summary)
    w.add_arm("plan", env="none")
    out = w.finish()
    print(json.dumps({"bundle": str(out), "plan": plan}, ensure_ascii=False))
    return out


PROBE_INTERFACE = {
    "ProbeRequest.v1": {"target": "deploy|hidden|real", "factor": "待辨识参数名", "probe": "探测动作说明或波形",
                        "budget": "最多回合数", "seed": "整数"},
    "ProbeResult.v1": {"request": "ProbeRequest", "observations": "逐步数组（与 Sim2SimBundle 同构）", "bundle": "产物包 run_id"},
    "CandidateModel.v1": {"base_profile_sha256": "名义画像摘要", "perturb": "参数修正 {friction, object_mass, kp, kd}",
                          "delays": {"obs": "步", "act": "步"}, "fit": "辨识方法与残差", "evidence": "ProbeResult 列表"},
    "CandidateVerification.v1": {"candidate": "CandidateModel", "holdout": "未参与辨识的回合/探测",
                                 "metric": "留出预测误差与闭环表现差", "decision": "接受/拒绝/待定"},
    "note": "CyberAgent 现有 sysid 模块（finger-v1 管线 B）已有同类流程；接入多指手需要新的探测设计与可辨识性分析",
}


# ------------------------------------------------------------------ s06
def _sample_dr(rng, n):
    out = []
    for _ in range(n):
        out.append({"friction": float(rng.uniform(*TRAIN_DR["friction"])),
                    "object_mass": float(rng.uniform(*TRAIN_DR["object_mass"])),
                    "kp": float(np.exp(rng.uniform(*np.log(TRAIN_DR["kp"])))),
                    "kd": float(np.exp(rng.uniform(*np.log(TRAIN_DR["kd"]))))})
    return out


def cmd_s06(a) -> Path:
    cand, cparams = _candidate(a)
    src, exp = Bundle(a.source), Bundle(a.onnx_bundle)
    prof = src.profile()
    pairs = K.load_source_pairs(src, limit=a.limit)
    ppath = exp.dir / "policy.onnx"
    seals = json.loads(SEALS.read_text()) if SEALS.exists() else {}
    w = BundleWriter(a.out or RUNS, experiment="S06", title="S06 联合扰动与 Hidden Target 鲁棒性",
                     question="在训练域随机化范围内联合扰动、以及参数保密的 Hidden Target 下，冻结策略还剩多少任务表现",
                     config={"source": src.run_id, "limit": a.limit, "joint_draws": a.joint_draws, "seed": a.seed,
                             "max_steps": a.max_steps, "train_dr_ranges": TRAIN_DR},
                     lineage={"source_run": src.run_id, **{k: src.manifest["lineage"].get(k) for k in (
                         "upstream_commit", "checkpoint_sha256", "model_mjb_sha256", "profile_sha256")},
                              "policy_sha256": sha256_file(ppath),
                              "hidden_commitment": seals.get("hidden_target", {}).get("commitment"),
                              "audit_commitment": seals.get("audit", {}).get("commitment")})
    w.put_json("profile.json", prof)
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    rng = np.random.default_rng(a.seed)
    arms: dict[str, list] = {}
    t0 = time.time()
    # 名义（复算，作配对参照）
    jobs = [{"episode": p["episode"], "init": p["init"], "goals": p["goals"], "max_steps": a.max_steps} for p in pairs]
    res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, policy_kind="onnx",
                            policy_path=ppath, workers=a.workers, controller=cparams)
    w.add_arm("nominal", env="deploy")
    for r in res:
        w.add_episode("nominal", r["meta"]["episode"], _light(r["arrays"]), r["meta"])
    arms["nominal"] = [(r["arrays"], r["meta"]) for r in res]
    # 联合扰动：每个回合配一组训练范围内的随机参数 + 0–2 步观测/执行延迟
    draws = _sample_dr(rng, a.joint_draws)
    w.add_arm("joint_dr", env="deploy", sampling="训练域随机化范围内均匀/对数均匀抽样；延迟 0–2 步")
    out_joint = []
    for i, dr in enumerate(draws):
        p = pairs[i % len(pairs)]
        od, ad = int(rng.integers(0, 3)), int(rng.integers(0, 3))
        r = K.run_deploy_jobs([{"episode": i, "init": p["init"], "goals": p["goals"], "max_steps": a.max_steps}],
                              model_path=src.dir / "model.mjb", profile=prof, perturb=dr, obs_delay=od, act_delay=ad,
                              policy_kind="onnx", policy_path=ppath, workers=1, controller=cparams)[0]
        r["meta"].update(draw=dr, obs_delay=od, act_delay=ad, source_episode=p["episode"])
        w.add_episode("joint_dr", i, _light(r["arrays"]), {**r["meta"], "draw": json.dumps(dr)})
        out_joint.append((r["arrays"], r["meta"]))
    arms["joint_dr"] = out_joint
    # Hidden Target：参数从 vault 读取，产物包只记承诺摘要与结果
    hidden_path = VAULT / "hidden_target.json"
    if hidden_path.exists():
        hidden = json.loads(hidden_path.read_text())
        res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=hidden["perturb"],
                                obs_delay=hidden.get("obs_delay", 0), act_delay=hidden.get("act_delay", 0),
                                policy_kind="onnx", policy_path=ppath, workers=a.workers, controller=cparams)
        w.add_arm("hidden_target", env="hidden", commitment=seals.get("hidden_target", {}).get("commitment"),
                  note="参数保密：本产物包不含扰动参数，只有承诺摘要")
        for r in res:
            r["meta"].pop("perturbation", None)
            w.add_episode("hidden_target", r["meta"]["episode"], _light(r["arrays"]), r["meta"])
        arms["hidden_target"] = [(r["arrays"], {k: v for k, v in r["meta"].items()}) for r in res]
    else:
        w.note("未封存 Hidden Target（先运行 seal），本次跳过")
    summary = _summarize_arms(w.dir, prof, arms, reference="nominal")
    jd = []
    for (arr, meta) in out_joint:
        st = M.episode_stats(arr, meta, prof)
        jd.append({**meta["draw"], "obs_delay": meta["obs_delay"], "act_delay": meta["act_delay"],
                   "goals": st["goals"], "drop": st["drop"], "first_goal_success": st["first_goal_success"]})
    summary["joint_dr_draws"] = jd
    summary["joint_dr_sensitivity"] = _rank_corr(jd)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu", "rollout_wall_s": round(time.time() - t0, 2)})
    print(json.dumps({"bundle": str(out), "arms": {k: v["aggregate"] for k, v in summary["arms"].items()},
                      "sensitivity": summary["joint_dr_sensitivity"]}, ensure_ascii=False))
    return out


def _rank_corr(rows: list[dict]) -> dict:
    """联合扰动里各参数与目标数的 Spearman 秩相关（描述性，非因果）。"""
    if len(rows) < 5:
        return {}
    g = np.array([r["goals"] for r in rows], dtype=float)

    def rank(x):
        o = np.argsort(np.argsort(x, kind="stable"), kind="stable").astype(float)
        return o

    out = {}
    for k in ("friction", "object_mass", "kp", "kd", "obs_delay", "act_delay"):
        x = np.array([r[k] for r in rows], dtype=float)
        if np.std(x) == 0:
            continue
        rx, rg = rank(x), rank(g)
        out[k] = round(float(np.corrcoef(rx, rg)[0, 1]), 3)
    return out


# ------------------------------------------------------------------ seal
def cmd_seal(a) -> None:
    VAULT.mkdir(parents=True, exist_ok=True)
    seals = json.loads(SEALS.read_text()) if SEALS.exists() else {}
    rng = np.random.default_rng(secrets.randbits(64))
    made = []
    if a.what in ("hidden", "all") and not (VAULT / "hidden_target.json").exists():
        hidden = {"perturb": {"friction": float(rng.uniform(0.55, 1.45)), "object_mass": float(rng.uniform(0.5, 1.9)),
                              "kp": float(np.exp(rng.uniform(np.log(0.7), np.log(1.5)))),
                              "kd": float(np.exp(rng.uniform(np.log(0.5), np.log(2.5))))},
                  "obs_delay": int(rng.integers(0, 3)), "act_delay": int(rng.integers(0, 2)),
                  "salt": secrets.token_hex(16), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        blob = json.dumps(hidden, sort_keys=True).encode()
        (VAULT / "hidden_target.json").write_bytes(blob)
        seals["hidden_target"] = {"commitment": sha256_bytes(blob), "sealed_at": hidden["created_at"],
                                  "ranges_public": "摩擦 0.55–1.45、质量 0.5–1.9、Kp 0.7–1.5、Kd 0.5–2.5（对数）、观测延迟 0–2、执行延迟 0–1",
                                  "reveal": "仅 auditor 角色；诊断与优化不得读取"}
        made.append("hidden_target")
    if a.what in ("audit", "all") and not (VAULT / "audit.json").exists():
        audit = {"init_seed": int(rng.integers(0, 2**31 - 1)), "goal_seed": int(rng.integers(0, 2**31 - 1)),
                 "n_episodes": 64, "variants": [None] + [
                     {"friction": float(rng.uniform(0.6, 1.4)), "object_mass": float(rng.uniform(0.5, 1.8)),
                      "kp": float(np.exp(rng.uniform(np.log(0.75), np.log(1.4)))),
                      "kd": float(np.exp(rng.uniform(np.log(0.5), np.log(2.0))))} for _ in range(2)],
                 "salt": secrets.token_hex(16), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        blob = json.dumps(audit, sort_keys=True).encode()
        (VAULT / "audit.json").write_bytes(blob)
        seals["audit"] = {"commitment": sha256_bytes(blob), "sealed_at": audit["created_at"],
                          "content_public": "独立初态种子、目标种子、名义 + 2 个扰动变体、每变体 64 回合",
                          "reveal": "仅 auditor 角色；只在冻结候选后评测一次"}
        made.append("audit")
    if a.what in ("holdout", "all") and not (VAULT / "holdout_opt.json").exists():
        hold = {"init_seed": int(rng.integers(0, 2**31 - 1)), "goal_seed": int(rng.integers(0, 2**31 - 1)),
                "n_episodes": 64, "model_bundle": _baseline_doc()["model"]["bundle"],
                "policy_bundle": _baseline_doc()["policy"]["export_bundle"],
                "variants": [None] + [
                    {"perturb": {"friction": float(rng.uniform(0.6, 1.4)), "object_mass": float(rng.uniform(0.5, 1.7)),
                                 "kp": float(np.exp(rng.uniform(np.log(0.75), np.log(1.4)))),
                                 "kd": float(np.exp(rng.uniform(np.log(0.5), np.log(2.0))))},
                     "obs_delay": int(rng.integers(0, 2)), "act_delay": int(rng.integers(0, 2))} for _ in range(3)],
                "max_evals": 12, "salt": secrets.token_hex(16), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        blob = json.dumps(hold, sort_keys=True).encode()
        (VAULT / "holdout_opt.json").write_bytes(blob)
        seals["holdout_opt"] = {"commitment": sha256_bytes(blob), "sealed_at": hold["created_at"],
                                "content_public": "独立初态种子、目标种子、名义 + 3 个扰动变体（含 0–1 步延迟）、每变体 64 回合；最多评测 12 次",
                                "reveal": "不揭示；只用于优化候选的确认评测（只给汇总），Audit 留作最终验收"}
        made.append("holdout_opt")
    SEALS.parent.mkdir(parents=True, exist_ok=True)
    SEALS.write_text(json.dumps(seals, ensure_ascii=False, indent=2))
    print(json.dumps({"sealed": made, "commitments": {k: v["commitment"] for k, v in seals.items()}}, ensure_ascii=False))


# ------------------------------------------------------------------ audit
def cmd_audit(a) -> Path:
    cand, cparams = _candidate(a)
    """Independent Audit：只在冻结候选后跑一次；产物包不含封存参数，只有承诺摘要与结果。"""
    from ..deploy.env import DeployEnv
    src, exp = Bundle(a.source), Bundle(a.onnx_bundle)
    prof = src.profile()
    audit_path = VAULT / "audit.json"
    if not audit_path.exists():
        raise SystemExit("尚未封存 Independent Audit（先运行 seal）")
    blob = audit_path.read_bytes()
    audit = json.loads(blob)
    seals = json.loads(SEALS.read_text())
    if sha256_bytes(blob) != seals["audit"]["commitment"]:
        raise SystemExit("封存文件与承诺摘要不符，拒绝评测")
    ppath = exp.dir / "policy.onnx"
    w = BundleWriter(a.out or RUNS, experiment="AUDIT", title="Independent Audit：冻结策略（原版权重）基线评测",
                     question="在预先封存、独立于诊断与优化的评测环境里，冻结策略的表现",
                     config={"n_variants": len(audit["variants"]), "n_episodes": audit["n_episodes"]},
                     lineage={"audit_commitment": seals["audit"]["commitment"], "policy_sha256": sha256_file(ppath),
                              **{k: src.manifest["lineage"].get(k) for k in ("upstream_commit", "checkpoint_sha256",
                                                                            "model_mjb_sha256", "profile_sha256")}})
    w.put_json("profile.json", prof)
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    sampler = DeployEnv(src.dir / "model.mjb", prof, seed=audit["init_seed"])
    inits = [sampler.sample_initial_state() for _ in range(audit["n_episodes"])]
    G = K.goal_lists(audit["n_episodes"], 128, audit["goal_seed"])
    arms = {}
    for vi, var in enumerate(audit["variants"]):
        arm = "audit_nominal" if var is None else f"audit_variant_{vi}"
        jobs = [{"episode": i, "init": inits[i], "goals": G[i], "max_steps": a.max_steps} for i in range(len(inits))]
        res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=var,
                                policy_kind="onnx", policy_path=ppath, workers=a.workers, controller=cparams)
        w.add_arm(arm, env="audit", note="参数保密，只记承诺摘要")
        for r in res:
            r["meta"].pop("perturbation", None)
            w.add_episode(arm, r["meta"]["episode"], _light(r["arrays"]), r["meta"])
        arms[arm] = [(r["arrays"], r["meta"]) for r in res]
    summary = _summarize_arms(w.dir, prof, arms)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu"})
    print(json.dumps({"bundle": str(out), "arms": {k: v["aggregate"] for k, v in summary["arms"].items()}}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ Hidden Target 黑盒探测（由平台层子进程调用）
HIDDEN_TARGETS = {"hidden/wuji-reorient-h1": "hidden_target.json"}
PROBE_MAX_EPISODES = 64
DEFAULT_BASELINE = "wuji-reorient-v1"


def _baseline_doc(baseline_id: str = DEFAULT_BASELINE) -> dict:
    from .. import baseline as BL
    return BL.load(baseline_id)


def _vault(name: str) -> dict:
    p = Path(os.environ.get("SIM2SIM_VAULT") or VAULT) / name
    if not p.exists():
        raise SystemExit(f"封存文件不存在：{name}（先由平台运行 seal）")
    blob = p.read_bytes()
    doc = json.loads(blob)
    doc["_commitment"] = sha256_bytes(blob)
    return doc


def cmd_hidden_probe(a) -> Path:
    """执行一次黑盒探测请求（HiddenProbeRequest.v1）。产物包只含可观测量与承诺摘要，不含封存参数。

    mode=closed_loop：用（候选）控制器在 Hidden Target 上跑闭环回合；mode=open_loop：按给定执行器目标序列开环回放
    （系统辨识用的探测动作）。初态与目标取自某个 Source 产物包的回合编号，或用 Deploy 采样器按种子抽样。
    """
    req_raw = Path(a.request).read_bytes()
    req = json.loads(req_raw)
    if req.get("schema_version") != "HiddenProbeRequest.v1":
        raise SystemExit("不是 HiddenProbeRequest.v1")
    target = req.get("target")
    if target not in HIDDEN_TARGETS:
        raise SystemExit(f"未知目标 {target!r}；可用：{sorted(HIDDEN_TARGETS)}")
    hidden = _vault(HIDDEN_TARGETS[target])
    src = K.find_bundle(req.get("episodes_from") or _baseline_doc(req.get("baseline", DEFAULT_BASELINE))["model"]["bundle"],
                        [RUNS] + [Path(x) for x in (a.runs or [])])
    prof = src.profile()
    pairs = K.load_source_pairs(src)
    idx = req.get("episodes") or list(range(min(8, len(pairs))))
    if len(idx) > PROBE_MAX_EPISODES:
        raise SystemExit(f"单次请求最多 {PROBE_MAX_EPISODES} 个回合")
    by_ep = {p["episode"]: p for p in pairs}
    missing = [i for i in idx if i not in by_ep]
    if missing:
        raise SystemExit(f"Source 包里没有这些回合：{missing[:5]}")
    cand = req.get("controller")
    cparams = None
    if cand:
        from ..controllers import validate_params
        cparams = validate_params(cand.get("params"))
    ctrls = None
    if req.get("mode") == "open_loop":
        with np.load(req["ctrl_file"]) as z:
            ctrls = z["ctrls"]
        if len(ctrls) != len(idx):
            raise SystemExit("开环模式：ctrls 的回合数需与 episodes 一致")
    elif req.get("mode") != "closed_loop":
        raise SystemExit("mode 只能是 closed_loop 或 open_loop")
    exp = K.find_bundle(req.get("policy_bundle") or _baseline_doc(req.get("baseline", DEFAULT_BASELINE))["policy"]["export_bundle"],
                        [RUNS] + [Path(x) for x in (a.runs or [])])
    w = BundleWriter(a.out or RUNS, experiment="PROBE", title=f"Hidden Target 黑盒探测：{req.get('mode')}",
                     question=req.get("question") or "", config={"request_id": req.get("request_id"), "mode": req.get("mode"),
                                                               "episodes": idx, "max_steps": req.get("max_steps")},
                     lineage={"target": target, "hidden_commitment": hidden["_commitment"],
                              "request_sha256": sha256_bytes(req_raw), "episodes_from": src.run_id,
                              "controller": {"candidate_id": (cand or {}).get("candidate_id", "baseline"),
                                             "params": cparams or {}}, **_policy_lineage(exp)})
    w.add_arm("hidden", env="hidden", note="参数保密：本产物包不含扰动参数，只有承诺摘要")
    jobs = [{"episode": i, "init": by_ep[i]["init"], "goals": by_ep[i]["goals"], "max_steps": req.get("max_steps"),
             **({"ctrls": ctrls[k]} if ctrls is not None else {})} for k, i in enumerate(idx)]
    res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=hidden["perturb"],
                            obs_delay=hidden.get("obs_delay", 0), act_delay=hidden.get("act_delay", 0),
                            policy_kind="onnx", policy_path=exp.dir / "policy.onnx", workers=a.workers, controller=cparams)
    arms = {"hidden": []}
    for r in res:
        r["meta"].pop("perturbation", None)
        w.add_episode("hidden", r["meta"]["episode"], _light(r["arrays"]), r["meta"])
        arms["hidden"].append((r["arrays"], r["meta"]))
    summary = _summarize_arms(w.dir, prof, arms)
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu", "episodes": len(idx)})
    print(json.dumps({"bundle": str(out), "episodes": len(idx), "aggregate": summary["arms"]["hidden"]["aggregate"]},
                     ensure_ascii=False))
    return out


# ------------------------------------------------------------------ 优化用的独立留出集（封存，评测次数受限）
def cmd_holdout_eval(a) -> Path:
    """在封存的留出集上评测一个控制器（基线或候选）。只输出各变体的汇总，不保存逐回合数组，避免对留出集过拟合。"""
    from ..deploy.env import DeployEnv
    hold = _vault("holdout_opt.json")
    cand, cparams = _candidate(a)
    src = K.find_bundle(hold["model_bundle"], [RUNS] + [Path(x) for x in (a.runs or [])])
    # 策略：默认是冻结基线的导出包；--policy-bundle 换成科研策略（CyberResearch 导出的 ONNX）
    exp = K.find_bundle(a.policy_bundle or hold["policy_bundle"], [RUNS] + [Path(x) for x in (a.runs or [])])
    prof = src.profile()
    sampler = DeployEnv(src.dir / "model.mjb", prof, seed=hold["init_seed"])
    inits = [sampler.sample_initial_state() for _ in range(hold["n_episodes"])]
    G = K.goal_lists(hold["n_episodes"], 128, hold["goal_seed"])
    w = BundleWriter(a.out or RUNS, experiment="HOLDOUT", title="优化留出集评测（封存，只给汇总）",
                     question="候选控制器在未参与任何诊断与调参的留出环境上的表现",
                     config={"n_variants": len(hold["variants"]), "n_episodes": hold["n_episodes"]},
                     lineage={"holdout_commitment": hold["_commitment"], **_policy_lineage(exp),
                              "policy_onnx_sha256": sha256_file(exp.dir / "policy.onnx")})
    w.manifest["lineage"]["controller"] = _controller_lineage(w, cand)
    out_aggs = {}
    for vi, var in enumerate(hold["variants"]):
        arm = "nominal" if not var else f"variant_{vi}"
        jobs = [{"episode": i, "init": inits[i], "goals": G[i]} for i in range(hold["n_episodes"])]
        res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, perturb=(var or {}).get("perturb"),
                                obs_delay=(var or {}).get("obs_delay", 0), act_delay=(var or {}).get("act_delay", 0),
                                policy_kind="onnx", policy_path=exp.dir / "policy.onnx", workers=a.workers,
                                controller=cparams)
        stats = [M.episode_stats(r["arrays"], r["meta"], prof) for r in res]
        out_aggs[arm] = M.aggregate(stats)
        w.add_arm(arm, env="holdout", note="参数保密；只保存汇总")
    allg = [s for s in out_aggs.values()]
    summary = {"arms": {k: {"aggregate": v} for k, v in out_aggs.items()},
               "overall_goals_mean": round(float(np.mean([v["goals_mean"] for v in allg])), 3),
               "note": "留出集只给汇总；逐回合结果不保存"}
    w.put_json("summary.json", summary)
    out = w.finish(resources={"device": "cpu", "workers": a.workers})
    print(json.dumps({"bundle": str(out), "arms": {k: {x: v[x] for x in ("goals_mean", "goals_ci95", "drop_rate")}
                                                     for k, v in out_aggs.items()},
                      "overall_goals_mean": summary["overall_goals_mean"]}, ensure_ascii=False))
    return out


# ------------------------------------------------------------------ 基线冻结与核验
def cmd_baseline_freeze(a) -> None:
    from .. import baseline as BL
    path = BL.path_of(a.id)
    if path.exists() and not a.force:
        raise SystemExit(f"基线 {a.id} 已存在且不可变；新的基线请用新的 id（例如 {a.id}-v2）")
    doc = BL.freeze(baseline_id=a.id, source=Bundle(a.source), deploy=Bundle(a.deploy), export=Bundle(a.onnx_bundle),
                    arm=a.arm, source_json=K.SOURCE_JSON, note=a.note or "")
    BL.DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2))
    print(json.dumps({"baseline": a.id, "file": str(path), "n_episodes": doc["protocol"]["n_episodes"],
                      "results_sha256": doc["reference"]["results_sha256"], "aggregate": doc["reference"]["aggregate"]},
                     ensure_ascii=False))


def cmd_baseline_verify(a) -> Path:
    """用当前代码重跑冻结基线，逐回合比对指纹；不一致时退出码 3。"""
    from .. import baseline as BL
    doc = BL.load(a.id)
    roots = [Path(r) for r in (a.runs or [])] + [RUNS]
    src = K.find_bundle(doc["model"]["bundle"], roots)
    exp = K.find_bundle(doc["policy"]["export_bundle"], roots)
    problems = BL.check_inputs(doc, src, exp)
    prof = src.profile()
    pairs = K.load_source_pairs(src)
    w = BundleWriter(a.out or RUNS, experiment="BASELINE", title=f"基线核验：{a.id}",
                     question="用当前代码重跑冻结基线，逐回合结果是否与冻结时完全一致",
                     config={"baseline": a.id, "workers": a.workers},
                     lineage={"baseline_id": a.id, "reference_run": doc["reference"]["deploy_run"],
                              "reference_results_sha256": doc["reference"]["results_sha256"],
                              "reference_code_digest": doc["reference"]["code_digest"]})
    w.add_arm("verify", env="deploy", controller={"candidate_id": "baseline"})
    jobs = [{"episode": p["episode"], "init": p["init"], "goals": p["goals"], "max_steps": doc["protocol"]["max_steps"]}
            for p in pairs]
    t0 = time.time()
    res = K.run_deploy_jobs(jobs, model_path=src.dir / "model.mjb", profile=prof, policy_kind="onnx",
                            policy_path=exp.dir / "policy.onnx", workers=a.workers)
    new = sorted((BL.fingerprint(r["arrays"], r["meta"]) for r in res), key=lambda r: r["episode"])
    cmp = BL.compare(doc["reference"]["per_episode"], new)
    ok = cmp["ok"] and not problems
    summary = {"baseline": a.id, "ok": ok, "inputs_ok": not problems, "input_problems": problems,
               "results_sha256": BL.results_sha(new), "reference_results_sha256": doc["reference"]["results_sha256"],
               **cmp, "per_episode": new}
    w.put_json("summary.json", summary)
    out = w.finish(status="succeeded" if ok else "failed",
                   resources={"device": "cpu", "workers": a.workers, "rollout_wall_s": round(time.time() - t0, 2)})
    print(json.dumps({"bundle": str(out), "ok": ok, "identical": cmp["identical"], "n": cmp["n"],
                      "input_problems": problems, "mismatches": cmp["mismatches"][:5]}, ensure_ascii=False))
    if not ok:
        sys.exit(3)
    return out


# ------------------------------------------------------------------ 配对比较
def cmd_compare(a) -> None:
    """两个产物包的两组回合按回合编号配对（b − a）。初态与目标序列不同的两组只能看汇总，不给配对差。"""
    def side(spec):
        d, _, arm = spec.rpartition(":")
        b = Bundle(d)
        if arm not in {e["arm"] for e in b.episodes()}:
            raise SystemExit(f"{d} 里没有组 {arm!r}；可选：{sorted({e['arm'] for e in b.episodes()})}")
        return b, arm
    (ba, arm_a), (bb, arm_b) = side(a.a), side(a.b)
    prof = ba.profile() or bb.profile()
    sa = {r["episode"]: M.episode_stats(ba.arrays(r), r, prof) for r in ba.episodes(arm_a)}
    sb = {r["episode"]: M.episode_stats(bb.arrays(r), r, prof) for r in bb.episodes(arm_b)}
    src_a = ba.manifest["lineage"].get("source_run") or ba.run_id
    src_b = bb.manifest["lineage"].get("source_run") or bb.run_id
    same_eps = src_a == src_b
    common = sorted(set(sa) & set(sb))
    out = {"a": {"run": ba.run_id, "arm": arm_a, "controller": ba.manifest["lineage"].get("controller"),
                 "aggregate": M.aggregate(list(sa.values()))},
           "b": {"run": bb.run_id, "arm": arm_b, "controller": bb.manifest["lineage"].get("controller"),
                 "aggregate": M.aggregate(list(sb.values()))},
           "same_episodes": same_eps, "n_common": len(common)}
    if same_eps and common:
        out["paired"] = M.paired([sa[e] for e in common], [sb[e] for e in common])
    else:
        out["note"] = "两组不是同一批初态与目标序列，只比较汇总"
    if a.save:
        w = BundleWriter(a.out or RUNS, experiment="CMP", title=f"配对比较：{arm_a} → {arm_b}",
                         question="同一批初态与目标序列下，b 相对 a 的任务表现差", config={"a": a.a, "b": a.b},
                         lineage={"a_run": ba.run_id, "b_run": bb.run_id})
        w.put_json("summary.json", out)
        w.add_arm("compare", env="none")
        out["bundle"] = str(w.finish())
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))


# ------------------------------------------------------------------ analyze
def _summarize_arms(bundle_dir: Path, prof: dict, arms: dict[str, list], *, reference: str | None = None,
                    external: dict | None = None) -> dict:
    out = {"arms": {}, "metric_definitions": {
        "goals": "连续目标计数：一个回合内连续达成的目标数（直到掉落或 60 s 超时）",
        "first_goal_success": f"独立回合成功：首个目标在 {M.FIRST_GOAL_WINDOW_S:g} s 内达成且此前未掉落",
        "drop": "掉落：方块离开手部包围盒累计计数达到阈值（上游 cage_drop）"}}
    stats = {}
    for arm, eps in arms.items():
        st = [M.episode_stats(arr, meta, prof) for arr, meta in eps]
        stats[arm] = st
        cs = [C.summarize(arr, prof, end_reason=meta.get("end_reason")) for arr, meta in eps if "contact" in arr]
        out["arms"][arm] = {"aggregate": M.aggregate(st), "episodes": st,
                            "contacts": _merge_contacts(cs), "external_run": (external or {}).get(arm)}
    if reference and reference in stats:
        out["paired"] = {arm: M.paired(stats[reference], st) for arm, st in stats.items() if arm != reference}
        out["reference"] = reference
    return out


def _merge_contacts(cs: list[dict]) -> dict:
    if not cs:
        return {}
    keys = cs[0]["fraction"].keys()
    out = {"fraction_mean": {k: round(float(np.mean([c["fraction"][k] for c in cs])), 4) for k in keys},
           "tips_in_contact_mean": round(float(np.mean([c.get("tips_in_contact_mean", 0) for c in cs])), 3)}
    pre = [c["pre_drop"] for c in cs if "pre_drop" in c]
    if pre:
        out["pre_drop"] = {"n": len(pre), "tips_in_contact_mean": round(float(np.mean([p["tips_in_contact_mean"] for p in pre])), 3),
                           "fraction_mean": {k: round(float(np.mean([p["fraction"][k] for p in pre])), 4) for k in keys}}
    return out


def cmd_analyze(a) -> None:
    b = Bundle(a.bundle)
    prof = b.profile()
    arms = {}
    for arm in sorted({e["arm"] for e in b.episodes()}):
        arms[arm] = [(b.arrays(r), r) for r in b.episodes(arm)]
    s = _summarize_arms(b.dir, prof, arms, reference=a.reference)
    old = b.json("summary.json") or {}
    old.update(s)
    (b.dir / "summary.json").write_text(json.dumps(old, ensure_ascii=False, indent=2))
    print(json.dumps({k: v["aggregate"] for k, v in s["arms"].items()}, ensure_ascii=False))


# ------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m sim2sim.experiments", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, ck=True):
        sp.add_argument("--out", default=None, help="产物包根目录（默认 var/sim2sim/runs）")
        sp.add_argument("--checkout", default=None, help="上游检出目录（默认 third_party/dex_supermimic/checkout）")
        if ck:
            sp.add_argument("--checkpoint", default=str(K.DEFAULT_CKPT))

    sp = sub.add_parser("source")
    common(sp)
    sp.add_argument("--device", default="cpu")
    sp.add_argument("--num-envs", type=int, default=1)
    sp.add_argument("--episodes", type=int, default=4)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--goals", choices=("natural", "injected"), default="natural")
    sp.add_argument("--goal-seed", type=int, default=1234)
    sp.add_argument("--goals-per-episode", type=int, default=128)
    sp.add_argument("--record-obs", action="store_true")
    sp.add_argument("--controller", default=None, help="候选控制器文件（ControllerCandidate.v1）；不给即基线")
    sp.add_argument("--experiment", default="S01")
    sp.add_argument("--title", default=None)
    sp.add_argument("--question", default=None)
    sp.add_argument("--log-every", type=int, default=500)
    sp.set_defaults(func=cmd_source)

    sp = sub.add_parser("onnx")
    common(sp)
    sp.add_argument("--device", default="cpu")
    sp.set_defaults(func=cmd_onnx)

    sp = sub.add_parser("s02")
    common(sp)
    sp.add_argument("--source", required=True)
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--limit", type=int, default=None)
    sp.set_defaults(func=cmd_s02)

    sp = sub.add_parser("deploy")
    common(sp, ck=False)
    sp.add_argument("--source", required=True)
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--policy", choices=("onnx", "numpy"), default="onnx")
    sp.add_argument("--perturb", default=None, help='JSON，例如 {"friction": 0.7}')
    sp.add_argument("--obs-delay", type=int, default=0)
    sp.add_argument("--act-delay", type=int, default=0)
    sp.add_argument("--workers", type=int, default=4)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--limit", type=int, default=None)
    sp.add_argument("--record-obs", action="store_true")
    sp.add_argument("--arm", default="deploy")
    sp.add_argument("--controller", default=None, help="候选控制器文件（ControllerCandidate.v1）；不给即基线")
    sp.add_argument("--baseline", default=None, help="与冻结基线逐回合配对（只限名义条件）")
    sp.add_argument("--experiment", default="S04")
    sp.add_argument("--title", default=None)
    sp.add_argument("--question", default=None)
    sp.set_defaults(func=cmd_deploy)

    sp = sub.add_parser("s03")
    common(sp, ck=False)
    sp.add_argument("--source", required=True)
    sp.add_argument("--limit", type=int, default=16)
    sp.add_argument("--eps", type=float, default=1e-9)
    sp.set_defaults(func=cmd_s03)

    sp = sub.add_parser("source-replay")
    common(sp, ck=False)
    sp.add_argument("--source", required=True)
    sp.add_argument("--device", default="cpu")
    sp.add_argument("--limit", type=int, default=4)
    sp.set_defaults(func=cmd_source_replay)

    sp = sub.add_parser("sweep")
    common(sp, ck=False)
    sp.add_argument("--controller", default=None, help="候选控制器文件；不给即基线")
    sp.add_argument("--source", required=True)
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--factor", action="append", help="例：friction=0.5,0.7,1.3；只写名字则用默认档位")
    sp.add_argument("--limit", type=int, default=32)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--workers", type=int, default=8)
    sp.add_argument("--source-arm", default="source", help="Source 包里提供初态与目标的臂（Source 扫描包用 nominal）")
    sp.add_argument("--title", default=None)
    sp.set_defaults(func=cmd_sweep)

    sp = sub.add_parser("xsweep")
    sp.add_argument("--source-sweep", required=True)
    sp.add_argument("--deploy-sweep", required=True)
    sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--out", default=None)
    sp.set_defaults(func=cmd_xsweep)

    sp = sub.add_parser("source-sweep")
    common(sp)
    sp.add_argument("--controller", default=None, help="候选控制器文件；不给即基线")
    sp.add_argument("--device", default="cuda:0")
    sp.add_argument("--episodes", type=int, default=64, help="回合数 = 并行环境数（各档位同一批初态）")
    sp.add_argument("--seed", type=int, default=202)
    sp.add_argument("--goal-seed", type=int, default=4040, help="默认与冻结基线相同的目标序列")
    sp.add_argument("--goals-per-episode", type=int, default=128)
    sp.add_argument("--factor", action="append", help="例：friction=0.7,1.3；只写名字则用默认档位；不给即全部可用因素")
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--log-every", type=int, default=0)
    sp.add_argument("--title", default=None)
    sp.add_argument("--no-repeat-nominal", dest="repeat_nominal", action="store_false",
                    help="不在末尾重复名义条件（默认重复一次，用来估计 GPU 非确定性带来的噪声底）")
    sp.set_defaults(func=cmd_source_sweep)

    sp = sub.add_parser("grid")
    common(sp, ck=False)
    sp.add_argument("--controller", default=None, help="候选控制器文件；不给即基线")
    sp.add_argument("--source", required=True)
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--x", default="friction=0.4,0.55,0.7,1.0,1.3,1.6")
    sp.add_argument("--y", default="object_mass=0.4,0.7,1.0,1.6,2.5")
    sp.add_argument("--limit", type=int, default=32)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--workers", type=int, default=8)
    sp.set_defaults(func=cmd_grid)

    sp = sub.add_parser("s07")
    common(sp, ck=False)
    sp.add_argument("--sweep", action="append", required=True)
    sp.add_argument("--s04", default=None)
    sp.add_argument("--s06", default=None)
    sp.set_defaults(func=cmd_s07)

    sp = sub.add_parser("s06")
    common(sp, ck=False)
    sp.add_argument("--controller", default=None, help="候选控制器文件；不给即基线")
    sp.add_argument("--source", required=True)
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--limit", type=int, default=32)
    sp.add_argument("--joint-draws", type=int, default=64)
    sp.add_argument("--seed", type=int, default=2026)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--workers", type=int, default=8)
    sp.set_defaults(func=cmd_s06)

    sp = sub.add_parser("seal")
    sp.add_argument("what", choices=("hidden", "audit", "holdout", "all"))
    sp.set_defaults(func=cmd_seal)

    sp = sub.add_parser("audit")
    common(sp, ck=False)
    sp.add_argument("--controller", default=None, help="候选控制器文件；不给即基线")
    sp.add_argument("--source", required=True)
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--max-steps", type=int, default=None)
    sp.add_argument("--workers", type=int, default=8)
    sp.set_defaults(func=cmd_audit)

    sp = sub.add_parser("hidden-probe")
    sp.add_argument("--request", required=True, help="HiddenProbeRequest.v1 文件")
    sp.add_argument("--runs", action="append")
    sp.add_argument("--workers", type=int, default=8)
    sp.add_argument("--out", default=None)
    sp.set_defaults(func=cmd_hidden_probe)

    sp = sub.add_parser("holdout-eval")
    sp.add_argument("--controller", default=None, help="候选控制器文件；不给即基线")
    sp.add_argument("--policy-bundle", default=None, help="策略导出包（run id 或目录）；不给即冻结基线的策略")
    sp.add_argument("--runs", action="append")
    sp.add_argument("--workers", type=int, default=8)
    sp.add_argument("--out", default=None)
    sp.set_defaults(func=cmd_holdout_eval)

    sp = sub.add_parser("baseline-freeze")
    sp.add_argument("--id", required=True)
    sp.add_argument("--source", required=True, help="提供初态、目标与编译模型的 Source 产物包")
    sp.add_argument("--deploy", required=True, help="作为参考结果的 Deploy 产物包（名义条件、基线控制器）")
    sp.add_argument("--onnx-bundle", required=True)
    sp.add_argument("--arm", default="deploy")
    sp.add_argument("--note", default="")
    sp.add_argument("--force", action="store_true", help="覆盖已存在的同名基线（只在冻结前的试运行中使用）")
    sp.set_defaults(func=cmd_baseline_freeze)

    sp = sub.add_parser("baseline-verify")
    sp.add_argument("--id", required=True)
    sp.add_argument("--runs", action="append", help="另外查找产物包的根目录（可重复）")
    sp.add_argument("--workers", type=int, default=8)
    sp.add_argument("--out", default=None)
    sp.set_defaults(func=cmd_baseline_verify)

    sp = sub.add_parser("compare")
    sp.add_argument("--a", required=True, help="<产物包目录>:<组名>")
    sp.add_argument("--b", required=True, help="<产物包目录>:<组名>")
    sp.add_argument("--save", action="store_true", help="把比较结果写成产物包（实验 CMP）")
    sp.add_argument("--out", default=None)
    sp.set_defaults(func=cmd_compare)

    sp = sub.add_parser("analyze")
    sp.add_argument("bundle")
    sp.add_argument("--reference", default=None)
    sp.set_defaults(func=cmd_analyze)

    a = p.parse_args(argv)
    a.func(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
