#!/usr/bin/env python3
"""RS-1 执行环境变化时的数值等价标准 E0–E4：计算、冻结参考、用零改动与扰动实验校准（docs/M1_DESIGN.md 的 M1-10）。

用上游环境的解释器跑（它有 MuJoCo 3.11.0 与 onnxruntime），只用 CPU：

    PYTHONPATH=src OMP_NUM_THREADS=1 <上游检出>/.venv/bin/python scripts/rs1_equiv.py <命令> \
        --bundles <数据根目录>/var/sim2sim/runs …

    calibrate [--record docs/regression/<名字>.json]     校准（约 7 分钟）
    freeze --out <文件.npz>                              在固定环境里导出 E1 的参考输出，带到别的环境用
    judge --new <评测产物包> --e1-ref <文件.npz>         在新环境里判它跑出的评测

judge 的退出码：0 等价；1 不等价；4 没判完，不作结论（缺 E1 的参考、回合不齐、产物包没记实际用到的文件等）。
五层都判了、都过，才说等价；有一层没判，就不说。

校准：零改动的实验（推理后端、线程、ORT 图优化、进程数，以及模拟浮点误差的微小噪声）应当五层全过；
已知的真实改动（摩擦、质量、增益、平滑、延迟）每一个应当至少有一层不过。这里的结果是在同一台机器上模拟的，
不等于在另一个真实环境里验证过。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
BASELINE_FILE = REPO / "src" / "sim2sim" / "baselines" / "wuji-reorient-v1.json"
CALIBRATION = REPO / "docs" / "regression" / "m1-t03-rs1-calibration.json"      # E1 参考输出的摘要记在这里

# 候选阈值（docs/M1_DESIGN.md 的 M1-10）；改动只能收紧，要写明依据
E1_MAX, E1_P999 = 1e-5, 2e-6
E2_MAX = 2e-6
E3_MEDIAN30, E3_LARGE, E3_MAX_LARGE = 1e-5, 1e-2, 4       # 前 30 步：中位差；差超过 E3_LARGE 的回合不超过几个
E4_GOALS, E4_DROP, E4_GPM, E4_FIRST, E4_AGREE = 2.5, 0.17, 2.0, 58, 58


# ---------------------------------------------------------------------- 推理后端与噪声
class OrtPolicy:
    """ONNX Runtime，可选线程数与图优化（零改动实验用：同一个模型，换执行方式）。"""

    def __init__(self, path, threads=1, optimize=True):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
        if not optimize:
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        self.sess = ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])
        self.inp, self.out = self.sess.get_inputs()[0].name, self.sess.get_outputs()[0].name

    def __call__(self, obs):
        x = np.asarray(obs, dtype=np.float32)
        y = self.sess.run([self.out], {self.inp: x[None] if x.ndim == 1 else x})[0]
        return y[0] if x.ndim == 1 else y


class Noisy:
    """策略输出加均匀噪声：模拟换推理后端时的浮点差（幅度取已测到的后端间最大差的量级）。"""

    def __init__(self, inner, eps, seed):
        self.inner, self.eps, self.rng = inner, eps, np.random.default_rng(seed)

    def __call__(self, obs):
        a = self.inner(obs)
        return a + self.rng.uniform(-self.eps, self.eps, np.shape(a)).astype(np.float32)


def make_policy(spec: dict, onnx: str, numpy_npz: str):
    from sim2sim.deploy.policy import NumpyPolicy
    kind = spec.get("policy", "onnx")
    pol = NumpyPolicy.from_npz(numpy_npz) if kind == "numpy" else OrtPolicy(onnx, spec.get("threads", 1), spec.get("optimize", True))
    return pol


# ---------------------------------------------------------------------- 回合（子进程里）
_W: dict = {}


def _init(model, profile, spec, onnx, numpy_npz):
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    from sim2sim.deploy.env import DeployEnv
    env = DeployEnv(model, profile, perturb=spec.get("perturb"), obs_delay=spec.get("obs_delay", 0),
                    act_delay=spec.get("act_delay", 0), controller=spec.get("controller"))
    eps = spec.get("state_noise", 0.0)
    if eps:
        physics = env.physics

        def noisy(u):
            bad = physics(u)
            for x in (env.d.qpos, env.d.qvel):       # 相对噪声：模拟不同平台上物理积分的舍入差
                x += env.noise_rng.uniform(-eps, eps, x.shape) * np.maximum(1.0, np.abs(x))
            return bad
        env.physics = noisy
    _W.update(env=env, spec=spec, onnx=onnx, npz=numpy_npz)


def _run(job):
    from sim2sim.deploy.env import run_episode
    spec = _W["spec"]
    _W["env"].noise_rng = np.random.default_rng((spec.get("seed", 0), job["episode"]))     # 按回合取种子，与进程分配无关
    pol = make_policy(spec, _W["onnx"], _W["npz"])
    if spec.get("policy_noise"):
        pol = Noisy(pol, spec["policy_noise"], (spec.get("seed", 0), job["episode"]))
    r = run_episode(_W["env"], pol, init=job["init"], goals=job["goals"], max_steps=job["max_steps"])
    keep = {k: r["arrays"][k] for k in ("qpos", "cmd", "goal")}
    return {"episode": job["episode"], "meta": r["meta"], "arrays": keep}


def rollout(spec: dict, jobs, model, profile, onnx, numpy_npz, workers=8) -> list[dict]:
    if spec.get("workers"):
        workers = spec["workers"]
    ctx = mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init,
                             initargs=(str(model), profile, spec, str(onnx), str(numpy_npz))) as ex:
        return sorted(ex.map(_run, jobs), key=lambda r: r["episode"])


# ---------------------------------------------------------------------- 各层的数值
def e1(spec: dict, obs: np.ndarray, ref: np.ndarray, onnx, numpy_npz) -> dict | None:
    """策略输出：同一批观测上和参考输出的差。只对换了推理方式的实验有意义（噪声实验的 E1 就是噪声本身，不算）。"""
    if not any(k in spec for k in ("policy", "threads", "optimize")):
        return None
    pol = make_policy(spec, onnx, numpy_npz)
    out = np.stack([pol(x) for x in obs]) if spec.get("policy") == "numpy" else np.concatenate(
        [pol(obs[i:i + 4096]) for i in range(0, len(obs), 4096)])
    d = np.abs(np.asarray(out, dtype=np.float64) - ref)
    return {"max": float(d.max()), "p999": float(np.quantile(d, 0.999))}


def pair(new: list[dict], ref: list[dict]) -> list[tuple[dict, dict]]:
    """按回合编号配对。两边的编号必须完全相同、不重复：不靠 zip 截断，也不靠次序碰巧一样。"""
    a, b = [r["episode"] for r in new], [r["episode"] for r in ref]
    if sorted(a) != sorted(b) or len(set(a)) != len(a):
        raise ValueError(f"两边的回合对不上：{len(a)} 个与 {len(b)} 个")
    by = {r["episode"]: r for r in ref}
    return [(r, by[r["episode"]]) for r in new]


def _head_diff(qa: np.ndarray, qb: np.ndarray, n: int) -> float:
    """前 n 步的最大差。有一边提前结束，或出现非有限值，都算无穷大：短的那一段凑巧一致不算一致。"""
    ka, kb = min(n + 1, len(qa)), min(n + 1, len(qb))
    if ka != kb:
        return float("inf")
    d = float(np.abs(qa[:ka] - qb[:kb]).max())
    return d if np.isfinite(d) else float("inf")


def e3(new: list[dict], ref: list[dict], q_adr) -> dict:
    """前段轨迹：逐回合的关节最大差。前 20 步策略还不驱动执行器，只看得出物理的差；判据用前 30 步。"""
    d20, d30 = [], []
    for a, b in pair(new, ref):
        qa, qb = a["arrays"]["qpos"][:, q_adr], b["arrays"]["qpos"][:, q_adr]
        d20.append(_head_diff(qa, qb, 20))
        d30.append(_head_diff(qa, qb, 30))
    return {"max20": max(d20), "max30": max(d30), "median30": float(np.median(d30)),
            "n_large30": int(sum(x > E3_LARGE for x in d30)), "n_over_1e-3": int(sum(x > 1e-3 for x in d30)),
            "q95_30": float(np.quantile(d30, 0.95))}


def e4(new: list[dict], ref: list[dict], profile) -> dict:
    from sim2sim.analysis import metrics as M
    pairs = pair(new, ref)
    sb = [M.episode_stats(a["arrays"], a["meta"], profile) for a, _ in pairs]
    sa = [M.episode_stats(b["arrays"], b["meta"], profile) for _, b in pairs]
    n = len(sb)
    agree = sum(x["first_goal_success"] == y["first_goal_success"] for x, y in zip(sa, sb, strict=True))
    bad = [y["end_reason"] for y in sb if y["end_reason"] not in ("drop", "timeout")]
    return {"goals_diff": float(np.mean([y["goals"] - x["goals"] for x, y in zip(sa, sb, strict=True)])),
            "drop_diff": float(np.mean([y["drop"] for y in sb]) - np.mean([x["drop"] for x in sa])),
            "gpm_diff": float(np.mean([y["goals_per_min"] - x["goals_per_min"] for x, y in zip(sa, sb, strict=True)])),
            "first_goal_n": int(sum(y["first_goal_success"] for y in sb)), "first_agree": int(agree), "n": n,
            "bad_endings": bad, "identical": sum(np.array_equal(a["arrays"]["qpos"], b["arrays"]["qpos"])
                                                 for a, b in pairs)}


def ok1(v) -> bool:
    return v["max"] <= E1_MAX and v["p999"] <= E1_P999


def ok2(v) -> bool:
    return v["max"] <= E2_MAX


def ok3(v) -> bool:
    return v["median30"] <= E3_MEDIAN30 and v["n_large30"] <= E3_MAX_LARGE


def ok4(v) -> bool:
    return (not v["bad_endings"] and abs(v["goals_diff"]) <= E4_GOALS and abs(v["drop_diff"]) <= E4_DROP
            and abs(v["gpm_diff"]) <= E4_GPM and v["first_goal_n"] >= E4_FIRST and v["first_agree"] >= E4_AGREE)


def verdict(v1, v3, v4) -> dict:
    """校准用：各层过不过。E1 只对换了推理方式的实验算。"""
    return ({} if v1 is None else {"E1": ok1(v1)}) | {"E3": ok3(v3), "E4": ok4(v4)}


ZERO = [
    ("ORT 线程 4", {"threads": 4}), ("ORT 关图优化", {"optimize": False}), ("numpy 推理", {"policy": "numpy"}),
    ("进程数 1", {"workers": 1}),
    ("策略输出噪声 3e-6", {"policy_noise": 3e-6, "seed": 0}), ("策略输出噪声 3e-6", {"policy_noise": 3e-6, "seed": 1}),
    ("策略输出噪声 3e-6", {"policy_noise": 3e-6, "seed": 2}),
    ("状态噪声 1e-12", {"state_noise": 1e-12, "seed": 0}), ("状态噪声 1e-12", {"state_noise": 1e-12, "seed": 1}),
    ("状态噪声 1e-12", {"state_noise": 1e-12, "seed": 2}),
    ("状态噪声 1e-10", {"state_noise": 1e-10, "seed": 0}), ("状态噪声 1e-10", {"state_noise": 1e-10, "seed": 1}),
    ("状态噪声 1e-10", {"state_noise": 1e-10, "seed": 2}),
]
# 与得出候选值时不同的幅度（原来用过：延迟 1 步、摩擦 ×0.85、质量 ×0.7、平滑 0.4、Kp ×0.75 与 ×1.25、Kd ×1.5）
PERTURB = [
    ("摩擦 ×0.92", {"perturb": {"friction": 0.92}}), ("摩擦 ×1.1", {"perturb": {"friction": 1.1}}),
    ("质量 ×0.85", {"perturb": {"object_mass": 0.85}}), ("质量 ×1.15", {"perturb": {"object_mass": 1.15}}),
    ("Kp ×0.9", {"perturb": {"kp": 0.9}}), ("Kp ×1.1", {"perturb": {"kp": 1.1}}), ("Kd ×1.2", {"perturb": {"kd": 1.2}}),
    ("平滑系数 0.33", {"controller": {"ema_alpha": 0.33}}), ("动作幅度 0.53", {"controller": {"action_scale": 0.53}}),
    ("执行延迟 1 步", {"act_delay": 1}), ("观测延迟 1 步", {"obs_delay": 1}),
]


def e2(src, prof, limit=16) -> dict:
    """运动学：把 Source 记录的状态写进 Deploy，逐帧重算观测，与记录逐项比较的最大差。"""
    from sim2sim.deploy.env import DeployEnv
    from sim2sim.experiments import common as K
    from sim2sim.experiments.__main__ import _kinematic_check
    env = DeployEnv(src.dir / "model.mjb", prof)
    worst = 0.0
    for row in src.episodes("source")[:limit]:
        arr = src.arrays(row)
        env.reset(init=K.init_from_source(arr, row), goals=arr["goal"][[0]])       # 手腕基座按这个回合的初态摆好
        worst = max(worst, max(_kinematic_check(env, arr, prof).values()))
    return {"max": worst}


# ---------------------------------------------------------------------- 判一次评测
def wanted(doc) -> list[int]:
    """基线文件里的全部回合编号。"""
    ids = [r["episode"] for r in doc["reference"]["per_episode"]]
    if len(set(ids)) != len(ids) or len(ids) != doc["protocol"]["n_episodes"]:
        raise ValueError("基线文件里的回合不完整")
    return sorted(ids)


def load_episodes(bundle, arm: str, want: list[int]) -> tuple[list[dict], list[str]]:
    """取齐一组回合，返回（回合，问题）。缺、重、多，或者记录长度对不上时一个都不返回。"""
    rows = bundle.episodes(arm)
    ids = [r["episode"] for r in rows]
    bad = [f"{what} {found}" for what, found in (("重复的回合", sorted({i for i in ids if ids.count(i) > 1})),
                                                ("缺回合", sorted(set(want) - set(ids))),
                                                ("多出的回合", sorted(set(ids) - set(want)))) if found]
    if bad:
        return [], bad
    out = []
    for r in sorted(rows, key=lambda r: r["episode"]):
        try:
            arr = bundle.arrays(r)
            keep = {k: arr[k] for k in ("qpos", "cmd", "goal")}
        except Exception as e:  # noqa: BLE001 —— 文件缺失、损坏或少了数组
            bad.append(f"第 {r['episode']} 回合读不出来（{type(e).__name__}）")
            continue
        if any(len(v) != int(r["steps"]) + 1 for v in keep.values()):
            bad.append(f"第 {r['episode']} 回合的记录长度和步数对不上")
        out.append({"episode": r["episode"], "meta": r, "arrays": keep})
    return ([], bad) if bad else (out, [])


def check_reference(doc, src, exp, ref: list[dict]) -> list[str]:
    """本机上用来比对的基线产物包，是不是冻结时的那几个（模型、画像、策略、目标序列，以及参考评测的逐回合结果）。"""
    from sim2sim import baseline as BL
    bad = BL.check_inputs(doc, src, exp)
    if ref and BL.results_sha([BL.fingerprint(r["arrays"], r["meta"]) for r in ref]) != doc["reference"]["results_sha256"]:
        bad.append("参考评测的逐回合结果和基线文件对不上")
    return bad


def check_new(doc, src, new_b, new: list[dict]) -> tuple[list[str], list[str]]:
    """新评测实际用的模型、策略、配置、初态与目标序列，是不是基线的那一套。返回（对不上的，没法核对的）。

    文件的摘要看产物包里开跑时现算的那一份；初态与目标序列直接看轨迹里的记录，不只看它声称用了什么。"""
    m = new_b.manifest
    lin, wrong, open_ = m.get("lineage") or {}, [], []
    if m.get("status") != "succeeded":
        wrong.append(f"评测没有成功结束（{m.get('status')}）")
    wrong += new_b.verify()
    used = lin.get("inputs_sha256")
    if not isinstance(used, dict):
        open_.append("产物包没有记录实际用到的文件摘要，要用现在的代码重跑评测")
    else:
        need = {"model.mjb": doc["model"]["mjb_sha256"], "profile.json": doc["model"]["profile_sha256"],
                "policy.onnx": doc["policy"]["onnx_sha256"], "goals.npz": doc["protocol"]["goals_sha256"]}
        wrong += [f"{n} 不是基线的那一份（{str(used.get(n))[:12]}）" for n, sha in need.items() if sha and used.get(n) != sha]
    if new_b.profile() != src.profile():
        wrong.append("环境画像和基线不同")
    arms, cfg = m.get("arms") or [], m.get("config") or {}
    if len(arms) != 1:
        wrong.append(f"应当只有一组回合，这里有 {len(arms)} 组")
    for arm in arms[:1]:
        if arm.get("env") != "deploy" or arm.get("policy") != "onnx":
            wrong.append(f"不是 ONNX 策略的部署侧评测（{arm.get('env')}，{arm.get('policy')}）")
        if arm.get("perturb") or arm.get("obs_delay") or arm.get("act_delay"):
            wrong.append(f"不是名义条件（扰动 {arm.get('perturb')}，观测延迟 {arm.get('obs_delay')}，执行延迟 {arm.get('act_delay')}）")
        ctl = arm.get("controller")
        if ctl is None:
            open_.append("产物包没有记录用的控制器，要用现在的代码重跑评测")
        elif ctl.get("candidate_id") != "baseline" or ctl.get("params"):
            wrong.append(f"控制器不是基线（{ctl.get('candidate_id')}）")
    if cfg.get("max_steps") not in (None, doc["protocol"]["max_steps"]):
        wrong.append(f"回合步数上限是 {cfg['max_steps']}，基线是 {doc['protocol']['max_steps']}")
    if new:
        with np.load(src.dir / "goals.npz") as z:
            goals = z["goals"]
        start = {r["episode"]: src.arrays(r)["qpos"][0] for r in src.episodes("source")}
        for r in new:
            i, g, q0 = r["episode"], r["arrays"]["goal"], r["arrays"]["qpos"][0]
            seq = [g[0]] + [y for x, y in zip(g, g[1:]) if not np.array_equal(x, y)]
            if not all(np.array_equal(x, goals[i][k % len(goals[i])]) for k, x in enumerate(seq)):
                wrong.append(f"第 {i} 回合的目标序列不是基线的")
            if not np.abs(q0 - start[i]).max() <= 1e-12:
                wrong.append(f"第 {i} 回合的初态不是基线的")
    return wrong, open_


def other_host(new_b) -> list[str]:
    """E1、E2 要在跑这次评测的环境里算；现在这个环境和产物包里记的有哪些不同。"""
    import platform

    import mujoco
    h, arms = new_b.manifest.get("host") or {}, new_b.manifest.get("arms") or [{}]
    here = {"系统": platform.platform(), "Python": platform.python_version()}
    then = {"系统": h.get("platform"), "Python": h.get("python")}
    out = [f"{k} {then[k]} → {here[k]}" for k in here if then[k] != here[k]]
    backend = str(arms[0].get("backend") or "")
    return out + ([] if backend.startswith(f"mujoco {mujoco.__version__} ") else [f"{backend or '没记 MuJoCo 版本'} → mujoco {mujoco.__version__}"])


def load_e1_ref(path, shape) -> tuple[np.ndarray | None, str]:
    """固定环境里冻结的参考输出。内容的摘要要和校准记录一致：在新环境里重新冻结一份，等于自己和自己比。"""
    if not path:
        return None, "没有参考输出（--e1-ref）"
    try:
        with np.load(path) as z:
            ref = np.asarray(z["outputs"], dtype=np.float32)
    except Exception as e:  # noqa: BLE001
        return None, f"参考输出读不出来（{type(e).__name__}）"
    want = json.loads(CALIBRATION.read_text())["reference"]["e1_outputs_sha256"]
    if ref.shape != tuple(shape) or hashlib.sha256(ref.tobytes()).hexdigest() != want:
        return None, "参考输出不是校准记录里冻结的那一份"
    return ref.astype(np.float64), ""


PASS, FAIL, OPEN = "过", "不过", "没判"
LAYERS = ("E0", "E1", "E2", "E3", "E4")


def judge(doc, src, exp, ref_b, new_b, *, outputs, kinematics, e1_ref=None) -> dict:
    """五层逐一判，返回 {"layers": {层: {"state", "detail"}}, "verdict", "code"}。
    outputs() 算现在这个环境里的策略输出，kinematics() 算 E2（都要上游环境，测试里换成假的）。"""
    prof, want = src.profile(), wanted(doc)
    layers = {}

    def put(name, state, detail):
        layers[name] = {"state": state, "detail": detail}

    ref, bad = load_episodes(ref_b, doc["reference"]["arm"], want)
    bad += check_reference(doc, src, exp, ref)
    if bad:                                # 用来比的东西就不对：什么都判不了
        for name in LAYERS:
            put(name, OPEN, "本机的基线产物包不对：" + "；".join(bad))
        return conclude(layers)

    arms = new_b.manifest.get("arms") or []
    new, uneven = load_episodes(new_b, arms[0]["arm"], want) if arms else ([], ["没有回合"])
    wrong, unknown = check_new(doc, src, new_b, new)
    if wrong:
        put("E0", FAIL, wrong)
    elif unknown or uneven:
        put("E0", OPEN, unknown + uneven)
    else:
        put("E0", PASS, "新评测用的模型、策略、配置、初态与目标序列都是基线的")
    moved = other_host(new_b)
    if moved:
        for name in ("E1", "E2"):
            put(name, OPEN, "要在跑这次评测的环境里判：" + "；".join(moved))
    else:
        here = np.asarray(outputs(), dtype=np.float64)
        r, why = load_e1_ref(e1_ref, here.shape)
        if r is None:
            put("E1", OPEN, why)
        else:
            d = np.abs(here - r)
            v = {"max": float(d.max()), "p999": float(np.quantile(d, 0.999))}
            put("E1", PASS if ok1(v) else FAIL, v)
        v = kinematics()
        put("E2", PASS if ok2(v) else FAIL, v)
    if new:
        v = e3(new, ref, np.asarray(prof["robot"]["qpos_adr"], dtype=int))
        put("E3", PASS if ok3(v) else FAIL, v)
        v = e4(new, ref, prof)
        put("E4", PASS if ok4(v) else FAIL, v)
    else:
        for name in ("E3", "E4"):
            put(name, OPEN, uneven)
    return conclude(layers)


def conclude(layers: dict) -> dict:
    """有一层不过就是不等价；没有不过、但有一层没判，就是没判完；五层都判了都过，才是等价。"""
    layers = {k: layers.get(k, {"state": OPEN, "detail": ""}) for k in LAYERS}
    failed = [k for k, x in layers.items() if x["state"] == FAIL]
    pending = [k for k, x in layers.items() if x["state"] == OPEN]
    verdict_, code = ("不等价", 1) if failed else (("没判完", 4) if pending else ("等价", 0))
    return {"layers": layers, "verdict": verdict_, "code": code, "failed": failed, "pending": pending}


def show(res: dict) -> None:
    for k, x in res["layers"].items():
        print(f"{k} {x['state']} {json.dumps(x['detail'], ensure_ascii=False)}")
    if res["code"] == 0:
        print("✓ 等价：五层都过（标准只在一台机器上模拟校准过）")
    elif res["code"] == 1:
        print("✗ 不等价：" + "、".join(res["failed"]) + " 不过" + (f"；{'、'.join(res['pending'])} 没判" if res["pending"] else ""))
    else:
        print("△ 没判完，不作结论：" + "、".join(res["pending"]) + " 没判")


def write_record(path: Path, rec: dict) -> None:
    import subprocess
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"date": dt.date.today().isoformat(), "commit": commit, "evidence": "sim"} | rec,
                               ensure_ascii=False, indent=1) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RS-1 的等价标准 E0–E4：校准、冻结参考、判一次评测")
    ap.add_argument("cmd", choices=["calibrate", "freeze", "judge"])
    ap.add_argument("--out", type=Path, default=None, help="freeze：参考输出写到这里")
    ap.add_argument("--new", type=Path, default=None, help="judge：新环境里 deploy 评测的产物包")
    ap.add_argument("--e1-ref", type=Path, default=None, help="judge：固定环境里 freeze 出来的参考输出；不给就判不完")
    ap.add_argument("--bundles", type=Path, required=True, help="产物包目录，只读")
    ap.add_argument("--record", type=Path, default=None)
    ap.add_argument("--only", default=None, help="只跑名字里含这个词的实验（调试用）")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(REPO / "src"))
    from sim2sim.bundle import Bundle
    from sim2sim.experiments import common as K
    doc = json.loads(BASELINE_FILE.read_text())
    try:
        src = K.find_bundle(doc["model"]["bundle"], [a.bundles])
        exp = K.find_bundle(doc["policy"]["export_bundle"], [a.bundles])
        ref_b = K.find_bundle(doc["reference"]["deploy_run"], [a.bundles])
    except FileNotFoundError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    prof, q_adr = src.profile(), np.asarray(src.profile()["robot"]["qpos_adr"], dtype=int)
    onnx, npz = exp.dir / "policy.onnx", exp.dir / "policy_numpy.npz"
    obs = np.concatenate([src.arrays(r)["obs"] for r in src.episodes("source")])

    def outputs() -> np.ndarray:
        base = OrtPolicy(onnx)
        out = np.concatenate([base(obs[i:i + 4096]) for i in range(0, len(obs), 4096)])
        print(f"策略输出：{len(obs)} 帧观测，{out.shape[1]} 维", flush=True)
        return out.astype(np.float64)

    if a.cmd == "judge":
        if not a.new:
            ap.error("judge 要用 --new 给出评测产物包")
        res = judge(doc, src, exp, ref_b, Bundle(a.new), outputs=outputs, kinematics=lambda: e2(src, prof), e1_ref=a.e1_ref)
        show(res)
        if a.record:
            write_record(a.record, {"stack": "RS-1", "what": "按 E0–E4 判一次评测", "new": Bundle(a.new).run_id, **res})
        return res["code"]

    ref, bad = load_episodes(ref_b, doc["reference"]["arm"], wanted(doc))
    bad += check_reference(doc, src, exp, ref)
    if bad:
        print("✗ 本机的基线产物包不对：" + "；".join(bad), file=sys.stderr)
        return 2
    ref_out = outputs()
    digest = hashlib.sha256(ref_out.astype(np.float32).tobytes()).hexdigest()
    if a.cmd == "freeze":
        if not a.out:
            ap.error("freeze 要用 --out 给出写到哪里")
        np.savez_compressed(a.out, outputs=ref_out.astype(np.float32))
        print(f"写好 {a.out}，内容摘要 {digest}")
        return 0

    pairs = K.load_source_pairs(src)
    jobs = [{"episode": p["episode"], "init": p["init"], "goals": p["goals"], "max_steps": doc["protocol"]["max_steps"]}
            for p in pairs]
    v2 = e2(src, prof)
    print(f"E2 {PASS if ok2(v2) else FAIL} {v2}（只和执行环境有关，下面的实验都一样）", flush=True)
    results = []
    for group, items in (("零改动", ZERO), ("扰动", PERTURB)):
        for name, spec in items:
            if a.only and a.only not in name:
                continue
            t0 = time.time()
            new = rollout(spec, jobs, src.dir / "model.mjb", prof, onnx, npz)
            v1 = e1(spec, obs, ref_out, onnx, npz)
            v3, v4 = e3(new, ref, q_adr), e4(new, ref, prof)
            ver = verdict(v1, v3, v4)
            row = {"group": group, "name": name, "spec": spec, "E1": v1, "E3": v3, "E4": v4, "pass": ver,
                   "ok": all(ver.values()) if group == "零改动" else not all(ver.values()), "seconds": round(time.time() - t0, 1)}
            results.append(row)
            print(f"[{group}] {name}（种子 {spec.get('seed', '-')}）：" + " ".join(f"{k} {'过' if v else '不过'}" for k, v in ver.items())
                  + f" | 前30步 max {v3['max30']:.2e} 中位 {v3['median30']:.2e} >1e-2 的 {v3['n_large30']} 个 >1e-3 的 {v3['n_over_1e-3']} 个 | 目标 {v4['goals_diff']:+.2f} 掉落 {v4['drop_diff']:+.3f}"
                  + f" 每分 {v4['gpm_diff']:+.2f} 首目标 {v4['first_goal_n']}/{v4['n']} 同 {v4['first_agree']} 逐位相同 {v4['identical']}"
                  + (f" | E1 max {v1['max']:.2e} p99.9 {v1['p999']:.2e}" if v1 else "") + f"（{row['seconds']:.0f} 秒）", flush=True)
    if a.record:
        write_record(a.record, {
            "stack": "RS-1", "what": "执行环境变化时的等价标准 E0–E4 的校准：零改动应全过，扰动应至少一层不过",
            "thresholds": {"E1": {"max": E1_MAX, "p999": E1_P999},
                           "E2": {"max": E2_MAX},
                           "E3": {"median30": E3_MEDIAN30, "large": E3_LARGE, "max_large_episodes": E3_MAX_LARGE},
                           "E4": {"goals": E4_GOALS, "drop": E4_DROP, "goals_per_min": E4_GPM, "first_goal_n": E4_FIRST,
                                  "first_agree": E4_AGREE}},
            "reference": {"deploy_run": doc["reference"]["deploy_run"], "onnx_sha256": doc["policy"]["onnx_sha256"],
                          "e1_outputs_sha256": digest},
            "E2": v2, "results": results})
    bad = [r["name"] for r in results if not r["ok"]] + ([] if ok2(v2) else ["E2"])
    print("✓ 零改动全过，扰动都有至少一层不过" if not bad else "△ 不符合预期：" + "、".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
