"""Per-experiment T2a adapter, also staged beside the immutable v1 runner (Python -I)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path
import re
import secrets
import sys

if __package__:
    from . import gpu_job as base
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import run_t2a as base


DEFAULTS = dict(num_envs=2048, seed=1, wm_only_iters=50, wm_batches=2, pi_updates=4,
                mid_frac=.5, save_interval=500, lr=.0002, actor_lr=.0002, action_noise=.15)
SCHEMA = "T2aRound.v2"


def options(spec):
    """Keep the original networks and update rule. Only explicit native flags can vary."""
    cfg = DEFAULTS | spec.get("options", {})
    if set(cfg) != set(DEFAULTS):
        raise ValueError("不支持的训练参数")
    for k, v in cfg.items():
        if type(DEFAULTS[k]) is int:
            if type(v) is not int or v < (0 if k in ("seed", "wm_only_iters") else 1):
                raise ValueError("无效的训练参数 " + k)
        elif type(v) not in (int, float) or not math.isfinite(v) or v < 0:
            raise ValueError("无效的训练参数 " + k)
    if cfg["mid_frac"] > 1 or not cfg["actor_lr"] or not cfg["lr"]:
        raise ValueError("核对中途初态比例与学习率")
    start, end = spec["start"], spec["target"]
    if type(start) is not int or type(end) is not int or start < 0 or end <= max(start, cfg["wm_only_iters"]):
        raise ValueError("训练目标须超过起点和仅训练世界模型的阶段，确保更新策略")
    return cfg


def edit_reference(root, edits):
    """Use the colleague's t2a_ref_padloc convention, in a private material tree only."""
    import mujoco as mj
    import numpy as np

    with np.load(root / base.REF, allow_pickle=False) as f:
        z = dict(f)
    m = mj.MjModel.from_xml_path(str(root / base.SCENE))
    d = mj.MjData(m)
    addr = [int(m.joint(f"L_J{i}").qposadr[0]) for i in range(23)]
    original = z["guide"].copy()
    for e in edits:
        lo, peak, hi = (e[k] for k in ("start", "peak", "end"))
        if not (0 <= lo < peak < hi < len(original)) or not re.fullmatch(r"L_J(?:[0-9]|1[0-9]|2[0-2])", e["joint"]):
            raise ValueError("仅允许 0–422 采样点内的左手关节窗口")
        angle = e["delta_rad"]
        if not math.isfinite(angle) or not angle:
            raise ValueError("修正量必须为有限非零值")
        j = m.joint(e["joint"])
        col = int(j.qposadr[0])
        k = np.arange(lo, hi+1)
        ramp = np.where(k <= peak, (k-lo)/(peak-lo), (hi-k)/(hi-peak))
        z["guide"][k, col] += (.5 - .5*np.cos(np.pi*ramp)) * angle
    changed = z["guide"] != original
    if not changed.any() or not np.isfinite(z["guide"]).all():
        raise ValueError("候选没有有效改动")
    for i, col in enumerate(addr):
        j = m.joint(f"L_J{i}")
        values = z["guide"][changed[:, col], col]
        if np.any((values < j.range[0]) | (values > j.range[1])):
            raise ValueError(f"L_J{i} 超出模型关节范围 {j.range.tolist()}，缩小或移动窗口")
    # finger_ref is archived metadata and differs from guide even in the source. Neither trainer reads it.
    with np.load(root / "F501/source/tactile/apollo.npz", allow_pickle=False) as f:
        local = f["local"][0]
    bodies = [m.body(f"L_P{i}").id for i in (7, 12, 16, 20, 24, 2, 2, 2, 2, 2, 2)]
    for k in np.flatnonzero(changed.any(axis=1)):
        d.qpos[:] = m.qpos0
        d.qpos[:81] = z["guide"][k]
        mj.mj_kinematics(m, d)
        rot = np.empty(9)
        quat = z["ig_quat"][k].astype(float)
        mj.mju_quat2Mat(rot, quat / np.linalg.norm(quat))
        world = d.xpos[bodies] + np.einsum("nij,nj->ni", d.xmat[bodies].reshape(-1, 3, 3), local[:11])
        z["pad_loc"][k] = (world - z["ig_pos"][k]) @ rot.reshape(3, 3)
    return z


def prepare(stage, edits):
    if edits:
        candidate = edit_reference(stage, edits)
        import numpy as np
        np.savez(stage / base.REF, **candidate)
    return base._sha(stage / base.REF)


def prior_model(a, spec):
    if not a.training_run:
        if spec["mode"] != ("eval" if a.action=="eval" else "initial"):
            raise ValueError("缺少父策略")
        return None
    prior = a.training_run.resolve(strict=True)
    receipt = base._local(prior, "receipt.json")
    if base._sha(receipt) != a.receipt_sha256:
        raise ValueError("父回执摘要不匹配")
    doc = json.loads(receipt.read_bytes())
    if doc["schema"] == "T2aJob.v1":
        model, doc = base._validate_recheck(prior, a.receipt_sha256)
        step = doc["checkpoint_iteration"]
    else:
        if (doc["schema"] != SCHEMA or doc["bundle"] != base.BUNDLE or doc["action"] not in base.TRAINERS
                or doc["status"] not in ("completed", "partial") or doc["runner_sha256"] != base._sha(base.__file__)
                or base._sha(base._local(prior,"fit/log.jsonl")) != doc["log_sha256"]):
            raise ValueError("训练来源、日志或版本不一致")
        name = spec["source_file"]
        if not re.fullmatch(r"model_(?:[0-9]+|final)\.pt", name):
            raise ValueError("无效的策略文件")
        model = base._local(prior, "fit/"+name)
        item = doc["checkpoints"][name]
        step = item["iteration"]
        doc["checkpoint_sha256"] = item["sha256"]
    if (base._sha(model) != doc["checkpoint_sha256"] or doc["checkpoint_sha256"] != spec["source_sha256"]
            or (spec["mode"] == "resume" and (spec["start"] != step or a.action != doc["action"]))):
        raise ValueError("父权重、训练类型或恢复轮数不一致")
    return model, doc


def command(stage, out, spec, previous):
    cfg = options(spec)
    weights = previous[0] if previous else stage / base.WEIGHTS["model_5500"]
    flag = "--checkpoint" if spec["mode"] == "resume" else "--init-from"
    args = [flag, weights, "--max-iterations", spec["target"], "--log-dir", out / "fit"]
    for k, v in cfg.items():
        args.extend(["--"+k.replace("_", "-"), v])
    return args


def snapshot(out, spec, partial=False):
    # Read native model metadata on CPU with restricted deserialization. No change to training.
    import torch
    fit = out/"fit"
    interval = options(spec)["save_interval"]
    checkpoints = {}
    for path in fit.glob("model_*.pt"):
        match = re.fullmatch(r"model_(\d+|final)\.pt", path.name)
        if not match or path.is_symlink():
            continue
        step = spec["target"] if match[1] == "final" else int(match[1])
        if spec["start"] < step <= spec["target"] and (match[1]=="final" or step % interval == 0):
            checkpoints[path.name] = dict(iteration=step, sha256=base._sha(path))
    if not partial and "model_final.pt" not in checkpoints:
        raise ValueError("缺少原生最终策略")
    order = sorted(checkpoints, key=lambda k:(checkpoints[k]["iteration"], k=="model_final.pt"), reverse=True)
    for name in order:
        try:
            raw = torch.load(fit/name, map_location="cpu", weights_only=True, mmap=True)
            if (raw["iteration"] + 1 != checkpoints[name]["iteration"] or raw["sim_steps"] <= 0 or
                    not raw["opt"] or not all(raw["modules"].get(k) for k in ("actor","critic","wm","fail"))
                    or raw["cfg"]["max_iterations"] != spec["target"]):
                raise ValueError("模型元数据不一致")
            break
        except Exception:
            if not partial:
                raise
            checkpoints.pop(name)
    else:
        raise ValueError("没有可恢复的完整检查点")
    step = checkpoints[name]["iteration"]
    log = base._local(out, "fit/log.jsonl")
    rows = []
    for line in log.read_bytes().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            if partial:
                break
            raise
        if row["iteration"] < step:
            rows.append(row)
    if [r["iteration"] for r in rows] != list(range(((spec["start"]+24)//25)*25, step, 25)):
        raise ValueError("缺少训练记录")
    trend = [{k:v for k,v in r.items() if k in ("iteration", "sim_steps", "success", "ep_return", "term_rate",
              "ep_len", "actor_loss", "critic_loss", "holdout/state_loss", "r/lift", "r/hold", "r/grip_contact",
              "r/finger_q", "c/index_ig", "c/ig_table") and type(v) in (float,int) and math.isfinite(v)}
             for r in rows[-5:]]
    return dict(checkpoints=checkpoints, checkpoint_iteration=step, checkpoint_file=name,
                checkpoint_sha256=checkpoints[name]["sha256"], log_sha256=base._sha(log), trend=trend,
                logged_sim_steps=int(raw["sim_steps"]), policy_updated=step>options(spec)["wm_only_iters"])


DEV = dict(base.EVAL, seed=456, script="candle_reward/dev_eval.py", purpose="development")


def probe(a, root, files, env, model, parent):
    """Development-only copy. Never overwrite the frozen evaluation file or its protocol."""
    import os
    import fcntl
    import shutil
    out = base._check_layout(a.out, root, a.training_run)
    with (Path(os.environ["CYBERSTUDIO_JOB_LOCKDIR"])/f".t2a-{int(a.gpu)}.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        device = base._device(a.gpu)
        out.mkdir(mode=0o700)
        (out/"tmp").mkdir()
        (out/"trained").mkdir()
        stage, patches = base._stage(root, out, files)
        original = (stage/base.W/base.EVAL["script"]).read_text()
        if original.count("seed=123, noise=1.0") != 1:
            raise ValueError("开发评测初态入口变化")
        script = stage/base.W/DEV["script"]
        script.write_text(original.replace("seed=123, noise=1.0", "seed=456, noise=1.0"))
        patches[DEV["script"]] = base._sha(script)
        copy = out/"trained.pt"
        shutil.copyfile(model, copy)
        if base._sha(copy) != parent["checkpoint_sha256"]:
            raise ValueError("开发诊断权重不匹配")
        base._run_script(stage, out, device["uuid"], DEV["script"], [copy, out/"trained", DEV["episodes"]], "trained.log")
        stats = base._metrics(out/"trained", copy, stage/base.REF)
        doc = dict(id=secrets.token_hex(12), schema="T2aJob.v1", status="completed", action="recheck",
                   bundle=base.BUNDLE, runner_sha256=base._sha(base.__file__), protocol=DEV, safe_load_scripts=patches,
                   environment=dict(env,cuda_verified=True), device=device, parent_receipt_sha256=a.receipt_sha256,
                   input_checkpoints={k:files[str(p)] for k,p in base.WEIGHTS.items()},
                   metrics={"trained":dict(stats,checkpoint_sha256=base._sha(copy))}, task_success=None)
        (out/"receipt.json").write_bytes(base._compact(doc))
    return 0


def main():
    import fcntl
    import os
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=(*base.TRAINERS, "eval", "recheck"))
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--training-run", type=Path)
    p.add_argument("--receipt-sha256")
    p.add_argument("--gpu", required=True)
    p.add_argument("--authorized", action="store_true", required=True)
    p.add_argument("--execute", action="store_true", required=True)
    p.add_argument("--recover", action="store_true")
    a = p.parse_args()
    here = Path(__file__).resolve().parent
    spec = json.loads((here/"spec.json").read_text())
    manifest = json.loads((here/"manifest.json").read_text())
    root = a.root.resolve(strict=True)
    files = base._inventory(root)
    if manifest["assets"] != files or base._sha(base.__file__) != manifest["runner_sha256"]:
        raise ValueError("原包清单不匹配")
    env = base._environment()
    if env["blockers"]:
        raise ValueError(str(env["blockers"]))
    previous = prior_model(a, spec)
    if spec["mode"] == "probe":
        return probe(a, root, files, env, *previous)
    if a.action not in base.TRAINERS:
        # Always evaluate in a new, unedited copy, using the original protocol.
        return base._execute(a, root, files, env, previous)
    options(spec)
    if a.recover:
        # Only after the trainer has exited. Never label a partial training as complete.
        out = a.out.resolve(strict=True)
        doc = json.loads(base._local(out, "started.json").read_bytes())
        if doc["spec"] != spec or doc["action"] != a.action or (out / "receipt.json").exists():
            raise ValueError("无法绑定中断作业")
        doc.update(snapshot(out, spec, partial=True), status="partial")
    else:
        out = base._check_layout(a.out, root, a.training_run)
        with (Path(os.environ["CYBERSTUDIO_JOB_LOCKDIR"])/f".t2a-{int(a.gpu)}.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            device = base._device(a.gpu)
            out.mkdir(mode=0o700)
            (out/"tmp").mkdir()
            (out/"fit").mkdir()
            doc = dict(id=secrets.token_hex(12), schema=SCHEMA, spec=spec, status="started", action=a.action,
                       started=dt.datetime.now(dt.timezone.utc).isoformat(), bundle=base.BUNDLE, device=device,
                       limits=base.LIMIT, environment=env, evidence="sim_training", task_success=None,
                       input_checkpoints={k:files[str(p)] for k,p in base.WEIGHTS.items()},
                       runner_sha256=manifest["runner_sha256"], driver_sha256=base._sha(__file__),
                       parent_receipt_sha256=a.receipt_sha256)
            stage, patches = base._stage(root, out, files)
            doc.update(safe_load_scripts=patches, reference_sha256=prepare(stage, spec["edits"]))
            (out/"started.json").write_bytes(base._compact(doc))
            args = command(stage, out, spec, previous)
            base._run_script(stage, out, device["uuid"], base.TRAINERS[a.action]+"/train.py", args,
                             "train.log", a.action.split("-")[1])
            if previous and base._sha(previous[0]) != spec["source_sha256"]:
                raise ValueError("训练期间父权重发生变化")
            doc.update(snapshot(out, spec), status="completed")
    doc["environment"]["cuda_verified"] = True
    doc["finished"] = dt.datetime.now(dt.timezone.utc).isoformat()
    tmp = out / "receipt.tmp"
    tmp.write_bytes(base._compact(doc))
    tmp.replace(out / "receipt.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

