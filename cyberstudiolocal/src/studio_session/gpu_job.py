"""Portable, opt-in T2a jobs. The only default operation is static verification."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET


W = Path("F501/current/runs/wbrl")
BUNDLE = "acec8dba036adcc484ace1097a386c9a757e36bbc2a45f701ca35040fbdf5380"
XML_SHA = "c155a713e4f873324bfff0e3dbad47ca843d9e7527360edeca993737da8370cd"
SCENE = W / "scene/t2a_scene_v2.xml"
REF = W / "analysis_press/thumb_down/candidate.npz"
MODELS = ("actor_500", "actor_3000", "model_5500")
WEIGHTS = {name: W / f"runs/t2a_wm_v17/{name}.pt" for name in MODELS}
TRAINERS = {"train-base": "wbsm", "train-contact": "candle_reward"}
ACTIONS = ("check", "eval", *TRAINERS, "recheck")
EVAL = {"script": "candle_reward/eval.py", "episodes": 32, "seed": 123, "T": 423,
        "hz": 50, "scene": str(SCENE), "reference": str(REF), "reset_after_termination": False}
TRAIN = {"initial": "model_5500", "seed": 1, "num_envs": 2048, "iterations": 500,
         "wm_only_iters": 50, "wm_batches": 2, "pi_updates": 4, "mid_frac": .5}
LIMIT = "T2a 仅覆盖取枪及按压。50 Hz 的持枪触发代理指标不能证明点亮蜡烛、全程成功或真机表现。"
DIGEST_FILE = "receipt.json"


def _sha(file):
    with Path(file).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf8")


def _local(base, relative):
    """Only regular files with no symlink anywhere inside the supplied tree."""
    p = base / relative
    resolved = p.resolve()
    if not p.is_file() or not resolved.is_relative_to(base) or resolved != p:
        raise ValueError(f"缺少常规文件或路径指向别处 · {relative}")
    return p


def _inventory(root):
    """Read bytes for hashes, never import package code or deserialize a checkpoint."""
    root = Path(root).resolve(strict=True)
    if _sha(_local(root, SCENE)) != XML_SHA:
        raise ValueError("T2a XML 摘要与受支持的交付版本不符")
    paths = {SCENE, REF, *WEIGHTS.values(), W / "forward_kinematics.py",
             W / "candle_reward/targets.npz", W / "candle_reward/shaping.py",
             W / EVAL["script"], Path("F501/source/tactile/apollo.npz"),
             Path("F501/source/tactile/aligned.npz")}
    paths.update(W / mod / f"{name}.py" for mod in TRAINERS.values() for name in ("train", "env", "task"))
    for node in ET.parse(root / SCENE).iter():
        if name := node.get("file"):
            dep = Path(os.path.normpath(SCENE.parent / name))
            if dep.is_absolute() or ".." in dep.parts:
                raise ValueError("模型依赖越过素材根目录")
            paths.add(dep)
    files = {p.as_posix(): _sha(_local(root, p)) for p in sorted(paths)}
    if hashlib.sha256(_compact(files)).hexdigest() != BUNDLE:
        raise ValueError("脚本、参考、权重或场景摘要不匹配。请复核完整 Training 包版本。")
    return files


def _environment():
    """Read distribution metadata only. CUDA is checked separately on explicit runs."""
    versions, blockers = {}, []
    if sys.version_info[:2] != (3, 11):
        blockers.append("需要 Python 3.11")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        blockers.append("需要 Linux x86_64 训练机")
    for name, exact in (("mujoco", "3.17.0"), ("warp-lang", "1.19.0"), ("mujoco-warp", "3.17.0"),
                        ("numpy", ""), ("torch", ""), ("scipy", ""), ("Pillow", "")):
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            blockers.append("缺少 " + name)
            continue
        versions[name] = version
        if exact and version.split("+")[0] != exact:
            blockers.append(f"需要 {name}=={exact}")
        minimum = {"numpy": (1, 26), "torch": (2, 6)}.get(name)
        if minimum and (tuple(map(int, re.findall(r"\d+", version)[:2])) < minimum or version.endswith("+cpu")):
            blockers.append(f"{name} 版本或构建类型不符合要求")
    if not shutil.which("nvidia-smi"):
        blockers.append("未找到 nvidia-smi")
    return {"python": platform.python_version(), "system": platform.system(), "versions": versions,
            "blockers": blockers, "ready": not blockers, "cuda_verified": False}


def _device(gpu):
    """Require an explicit idle device. Do not widen an existing scheduler allocation."""
    if not re.fullmatch(r"0|[1-9][0-9]*", gpu or ""):
        raise ValueError("请指定获得授权的单张空闲卡编号 --gpu N")
    allowed = os.environ.get("CUDA_VISIBLE_DEVICES")
    if allowed is not None and gpu not in allowed.split(","):
        raise ValueError("该卡不在当前 CUDA_VISIBLE_DEVICES 分配范围")
    def query(flag):
        return subprocess.run(["nvidia-smi", "--id=" + gpu, flag, "--format=csv,noheader,nounits"],
                              text=True, check=True, capture_output=True, timeout=15).stdout.strip()
    info = query("--query-gpu=name,uuid,memory.free")
    if not info or "\n" in info or query("--query-compute-apps=pid"):
        raise ValueError("GPU 已有计算进程或无法确认空闲状态，请核实后自行重试")
    name,uuid,free = (v.strip() for v in info.rsplit(",",2))
    if not re.fullmatch(r"GPU-[a-fA-F0-9-]{36}", uuid):
        raise ValueError("无法确认显卡 UUID")
    return {"index":int(gpu),"uuid":uuid,"name":name,"free_mib":int(free)}


def _validate_recheck(path, receipt_sha):
    if not path or not receipt_sha or not re.fullmatch(r"[a-f0-9]{64}", receipt_sha):
        raise ValueError("重评需要 --training-run 和训练完成时的 --receipt-sha256")
    prior = Path(path).resolve(strict=True)
    file = _local(prior, DIGEST_FILE)
    if _sha(file) != receipt_sha:
        raise ValueError("训练回执摘要不匹配")
    doc = json.loads(file.read_text(encoding="utf8"))
    if (doc.get("schema") != "T2aJob.v1" or doc.get("action") not in TRAINERS
            or doc.get("status") != "completed" or doc.get("bundle") != BUNDLE
            or doc.get("training") != TRAIN or not doc.get("id")
            or doc.get("runner_sha256") != _sha(__file__)):
        raise ValueError("需要同版交接包的完整训练回执")
    model = _local(prior, "fit/model_500.pt")
    if _sha(model) != doc["checkpoint_sha256"] or _sha(_local(prior, "fit/log.jsonl")) != doc["log_sha256"]:
        raise ValueError("训练产物与回执摘要不一致")
    return model, doc


def _stage(root, out, files):
    """Copy only pinned assets to a fresh isolated path. Never mutate originals."""
    base = out / "material"
    patches = {}
    for name, expected in files.items():
        src, dest = _local(root, name), base / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src, dest)
        if _sha(dest) != expected:
            raise ValueError(f"复制期间文件发生变化 · {name}")
        if name.endswith(("train.py", "eval.py")):
            text = dest.read_text(encoding="utf8")
            # In this release these are the only torch.load call sites. Never
            # fall back to unrestricted pickle, even on a trusted input.
            if text.count("torch.load(") != text.count("weights_only=False"):
                raise ValueError("权重读取路径与已审阅版本不一致")
            if name.endswith("eval.py"):
                # Observe the exact state before the first action. No extra rng calls or physics changes.
                first = "    x = env.state();"
                store = "np.savez_compressed(out / 'eval.npz', qpos=Q,"
                if text.count(first)!=1 or text.count(store)!=1:
                    raise ValueError("评测脚本的初态记录位置改变")
                text = text.replace(first,"    initial = {'initial_'+k: getattr(env,k).detach().cpu().numpy().copy() for k in ('qpos','qvel','ctrl')}\n"+first)
                text = text.replace(store,store+" **initial,")
            dest.write_text(text.replace("weights_only=False", "weights_only=True"), encoding="utf8")
            patches[name] = _sha(dest)
    return base, patches


def _run_script(stage, output, gpu, script, args, log, experiment=None):
    work = stage / W
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "CUDA_HOME") if k in os.environ}
    scratch = str(output / "tmp")
    env.update(HOME=str(output), TMPDIR=scratch, TMP=scratch, TEMP=scratch,
               XDG_CACHE_HOME=scratch, UV_CACHE_DIR=scratch, CUDA_VISIBLE_DEVICES=gpu,
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2", TORCHINDUCTOR_COMPILE_THREADS="2", TORCH_FORCE_WEIGHTS_ONLY_LOAD="1", T2A_SCENE=SCENE.name,
               T2A_REF=str(stage / REF), T2A_MID_FROM="press", T2A_W_PUSH="4",
               T2A_W_PUSH_FACE="2", T2A_PUSH_NEAR="0.04", T2A_W_PRESS_FQ="2")
    if experiment:
        env["T2A_EXPERIMENT"] = experiment
    # Only our private work tree and the selected interpreter's installed
    # dependencies are on the import path. No shell, PYTHONPATH or user site.
    boot = ("import runpy,sys,pathlib;sys.argv=sys.argv[1:];"
            "p=pathlib.Path(sys.argv[0]).resolve();sys.path[:0]=[str(p.parent),str(p.parent.parent)];"
            "runpy.run_path(str(p),run_name='__main__')")
    with (output / log).open("xb") as stream:
        proc = subprocess.run([sys.executable, "-I", "-B", "-u", "-c", boot, script, *map(str, args)],
                              cwd=work, env=env, stdin=subprocess.DEVNULL,
                              stdout=stream, stderr=subprocess.STDOUT)
    if proc.returncode:
        raise RuntimeError(f"{script} 返回 {proc.returncode}，请检查 {log}")


def _fit(stage, out, action, gpu):
    folder = out / "fit"
    folder.mkdir()
    code = TRAINERS[action] + "/train.py"
    args = ["--num-envs", TRAIN["num_envs"], "--init-from", stage / WEIGHTS["model_5500"],
            "--wm-only-iters", TRAIN["wm_only_iters"], "--wm-batches", TRAIN["wm_batches"],
            "--pi-updates", TRAIN["pi_updates"], "--mid-frac", TRAIN["mid_frac"],
            "--max-iterations", TRAIN["iterations"], "--log-dir", folder]
    _run_script(stage, out, gpu, code, args, "train.log", action.split("-")[1])
    weights, log = _local(out, "fit/model_500.pt"), _local(out, "fit/log.jsonl")
    rows = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    if not weights.stat().st_size or [r["iteration"] for r in rows] != list(range(0, TRAIN["iterations"], 25)):
        raise ValueError("训练检查点或迭代记录不完整")
    if any(not isinstance(row["sim_steps"], int) or row["sim_steps"] <= 0 for row in rows):
        raise ValueError("未找到有效的物理步数记录")
    return {"checkpoint_sha256": _sha(weights), "log_sha256": _sha(log),
            "last_logged_iteration": rows[-1]["iteration"], "logged_sim_steps": rows[-1]["sim_steps"],
            "checkpoint_iteration": TRAIN["iterations"], "evidence": "sim_training",
            "task_success": None, "training": TRAIN}


def _metrics(folder, model, ref):
    import numpy as np
    summary = json.loads((folder / "eval.json").read_text())
    if summary["ckpt"] != str(model) or summary["n"] != EVAL["episodes"] or summary["T"] != EVAL["T"]:
        raise ValueError("评测与指定权重或协议不匹配")
    with np.load(folder / "eval.npz", allow_pickle=False) as data, np.load(ref, allow_pickle=False) as reference:
        q, h, raw = data["qpos"], data["h"], data["contacts"]
        initial_sha = None
        keys = ("initial_qpos", "initial_qvel", "initial_ctrl")
        if any(k in data for k in keys):
            initial = [data[k] for k in keys]
            if any(a.shape!=(EVAL["episodes"],d) or not np.isfinite(a).all() for a,d in zip(initial,(89,87,74))):
                raise ValueError("评测初态缺失或尺寸不符")
            initial_sha = hashlib.sha256(b"".join(a.tobytes() for a in initial)).hexdigest()
        success = data["success"].astype(bool)
        end = np.asarray(summary["first_termination"])
        phase = reference["phase"][1:]
        n, steps = EVAL["episodes"], EVAL["T"] - 1
        if (q.shape[:2] != (n, steps) or q.shape[2] <= 88 or h.shape != (n, steps)
                or raw.shape[:2] != (n, steps) or raw.shape[2] < 12 or end.shape != (n,)
                or np.any((end < -1) | (end >= steps)) or success.shape != (n,)
                or not np.array_equal(reference["frames"][1:], data["frames"])
                or len(phase) != steps or np.flatnonzero(success).tolist() != summary["success_ids"]):
            raise ValueError("评测样本与时钟、终止信息或成功编号不一致")
    # Follow the archived 50 Hz audit. A held sample uses a height threshold,
    # contact flags and no table support. A trigger press is a rising event.
    before = (end[:, None] < 0) | (np.arange(steps) < end[:, None])
    finite = np.isfinite(q).all(2) & np.isfinite(h) & np.isfinite(raw).all(2)
    valid = before & np.logical_and.accumulate(finite, axis=1)
    c = raw > .5
    held = valid & (h > .1) & ~c[:, :, 7] & ~c[:, :, 11] & (c[:, :, :5].sum(2) >= 3)
    travel = q[:, :, 88]
    spark = np.zeros_like(valid)
    on = np.zeros(n, dtype=bool)
    for i in range(steps):
        spark[:, i] = ~on & (travel[:, i] >= .004)
        on = (on | spark[:, i]) & ~(travel[:, i] <= .0015)
    pressed = held & spark & (travel <= .005001) & c[:, :, 6] & (phase == "trigger")[None, :]
    combined = valid[:, -1] & success & held[:, -1] & pressed.any(1)
    return {"n": n, "initial_sha256": initial_sha, "original_success": int(success.sum()), "completed": int(valid[:, -1].sum()),
            "held": int(held.any(1).sum()), "index_press_while_held": int(pressed.any(1).sum()),
            "combined": int(combined.sum()), "combined_ids": np.flatnonzero(combined).tolist(), "median_valid_steps": float(np.median(valid.sum(1))),
            "invalid_pretermination": int((before & ~finite).any(1).sum()),
            "invalid_posttermination": int((~before & ~finite).any(1).sum()),
            "eval_json_sha256": _sha(folder / "eval.json"), "eval_npz_sha256": _sha(folder / "eval.npz")}


def _evaluate(stage, out, gpu, label, model, expected):
    directory = out / label
    directory.mkdir()
    if _sha(model) != expected:
        raise ValueError("评测前权重变化")
    _run_script(stage, out, gpu, EVAL["script"], [model, directory, EVAL["episodes"]], label + ".log")
    if _sha(model) != expected:
        raise ValueError("评测期间权重变化")
    return {"checkpoint_sha256": expected, **_metrics(directory, model, stage / REF)}


def _check_layout(out, root, previous=None):
    if out.exists() or out.is_symlink():
        raise ValueError("输出目录必须全新，禁止续写已有作业")
    if any(out.resolve().is_relative_to(p.resolve()) for p in (root, previous) if p is not None):
        raise ValueError("输出目录必须与原始素材和上次训练目录隔离")
    if not out.parent.is_dir():
        raise ValueError("请先建立输出目录的父目录")
    return out.resolve()


def _execute(a, root, files, environment, prior):
    if not a.authorized:
        raise ValueError("须明确 --authorized 确认素材、权重、环境与 GPU 使用许可")
    if not a.out:
        raise ValueError("需要指定新作业目录 --out")
    out = _check_layout(a.out, root, a.training_run)
    if environment["blockers"]:
        raise ValueError(" / ".join(environment["blockers"]))
    import fcntl
    # Prevent two of our submissions from claiming the same idle GPU during the compilation gap.
    if not a.gpu or not a.gpu.isdigit():raise ValueError("需要显卡编号")
    lock = (Path(os.environ.get("CYBERSTUDIO_JOB_LOCKDIR",str(out.parent))) / (".t2a-" + str(int(a.gpu)) + ".lock")).open("a")
    try:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("这张卡已有 T2a 作业预留") from None
    device = _device(a.gpu)
    out.mkdir(mode=0o700)
    receipt = {"id": secrets.token_hex(12), "schema": "T2aJob.v1", "action": a.action, "bundle": BUNDLE,
               "status": "started", "limits": LIMIT, "environment": environment, "device": device,
               "runner_sha256": _sha(__file__), "input_checkpoints": {k: files[str(p)] for k, p in WEIGHTS.items()},
               "started": dt.datetime.now(dt.timezone.utc).isoformat(), "task_success": None}
    try:
        (out / "tmp").mkdir()
        stage, patches = _stage(root, out, files)
        receipt["safe_load_scripts"] = patches
        if a.action in TRAINERS:
            receipt.update(_fit(stage, out, a.action, device["uuid"]))
        else:
            receipt.update(protocol=EVAL, evidence="sim", metrics={})
            if a.action == "eval":
                models = [(k, stage / p, files[str(p)]) for k, p in WEIGHTS.items()]
            else:
                old, doc = prior
                converted = out / "trained.pt"
                shutil.copyfile(old, converted)
                receipt["parent_id"] = doc["id"]
                receipt["parent_receipt_sha256"] = a.receipt_sha256
                models = [("trained", converted, doc["checkpoint_sha256"])]
            for name, model, expected in models:
                receipt["metrics"][name] = _evaluate(stage, out, device["uuid"], name, model, expected)
        receipt["environment"]["cuda_verified"] = True
        receipt["status"] = "completed"
    except BaseException as exc:
        receipt.update(status="failed", error=type(exc).__name__)
        raise
    finally:
        receipt["finished"] = dt.datetime.now(dt.timezone.utc).isoformat()
        dest = out / DIGEST_FILE
        dest.write_bytes(_compact(receipt))
        print(json.dumps({"status": receipt["status"], "receipt_sha256": _sha(dest)}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="T2a 离线复核。未明确授权执行时仅预检。")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--root", type=Path, required=True, help="完整 Training 目录")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--training-run", type=Path)
    parser.add_argument("--receipt-sha256")
    parser.add_argument("--gpu")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--authorized", action="store_true")
    a = parser.parse_args(argv)
    try:
        root = a.root.expanduser().resolve(strict=True)
        if a.action == "check" and (a.execute or a.authorized):
            raise ValueError("check 仅做只读预检")
        if a.action != "recheck" and (a.training_run or a.receipt_sha256):
            raise ValueError("只有 recheck 可以读取本轮训练回执")
        prior = _validate_recheck(a.training_run, a.receipt_sha256) if a.action == "recheck" else None
        files = _inventory(root)
        if Path(__file__).name == "run_t2a.py":
            doc = json.loads(Path(__file__).with_name("manifest.json").read_text(encoding="utf8"))
            if (doc["runner_sha256"] != _sha(__file__) or doc["assets"] != files or doc["bundle"] != BUNDLE
                    or doc["evaluation"] != EVAL or doc["training"] != TRAIN):
                raise ValueError("交接脚本或清单摘要不匹配")
        env = _environment()
        if not a.execute:
            print(json.dumps({"status": "dry_run", "action": a.action, "assets": len(files), "bundle": BUNDLE,
                              "executed": False, "limits": LIMIT, **env}, ensure_ascii=False))
            return 0
        return _execute(a, root, files, env, prior)
    except (ValueError, OSError, KeyError, RuntimeError, subprocess.SubprocessError, IndexError) as exc:
        print(f"T2a · {exc}", file=sys.stderr)
        return 2


# END_PORTABLE_RUNNER

_GUIDE = """# CyberStudio · T2a 训练机交接

包内只有运行器、文件摘要清单和使用说明。原始训练数据、研究笔记、参考、模型和交付代码均须由机器上的已有 Training 提供。
只限获得授权的训练机和你已经信任并复核过的代码、依赖和权重。校验能发现内容变化，无法代替来源验证。
核对同事提供的压缩包 SHA-256 后解压，用 sha256sum -c SHA256SUMS 检查文件。在与素材隔离的目录操作。

## 只读预检

使用独立 Linux x86_64 Python 3.11 环境。依赖按 Training 的 requirements-rl.txt 核对，需要支持 CUDA 的 PyTorch。
脚本不会连接远程主机、安装依赖或自行下载。以下命令不加载模型、不运行素材中的脚本，也不检查 GPU 占用。

```sh
ROOT="/path/to/CyberStudio_F501_Training"
python -I -B run_t2a.py check --root "$ROOT"
```

ready 只说明静态版本和工具检查结果。执行前自行确认分配权限、卡号、驱动、可用显存、空闲状态及磁盘空间。
执行需同时写明 --execute 与 --authorized，确认你有资源使用权并信任这些材料。
不加 --execute 仅做预检。GPU 序号须符合已有分配。检测到计算进程将停止。运行器不会抢占或释放其他进程。
每次选全新输出目录。以下 0 只是例子。中英文路径均须加引号。

## 同条件评测三个交付权重

```sh
python -I -B run_t2a.py eval --root "$ROOT" --out ./baseline --gpu 0 --authorized --execute
```

按 actor_500、actor_3000、model_5500 顺序在同一 contact 评测器中运行，32 个并行回合，种子 123，第一个回合无初态噪声。
三者都用 thumb_down/candidate.npz 和 t2a_scene_v2.xml。历史 v15 参考与此不同，请勿混合比较。

## 热启动与重评

仅按需要运行以下训练动作之一。base 用 wbsm，contact 用 candle_reward。两者从 model_5500 热启世界模型、失败头及 actor，
种子 1、2048 环境、500 轮、前 50 轮只更新世界模型。未恢复优化器与 critic。不同配方的训练回报不可直接比较。

```sh
python -I -B run_t2a.py train-contact --root "$ROOT" --out ./contact-run --gpu 0 --authorized --execute
```

做对照时另用 train-base 和全新目录。请单独保存本次训练完成时终端打印的 receipt_sha256。
只有下列命令执行新策略重评。它要求与这份摘要匹配的训练回执、训练日志和本轮 model_500.pt。
只对自己完成且信任的训练重评，绝不接收别人发来的未验证权重。

```sh
python -I -B run_t2a.py recheck --root "$ROOT" --training-run ./contact-run --receipt-sha256 "替换为训练刚完成时打印的64位摘要" --out ./contact-check --gpu 0 --authorized --execute
```

## 回执与判读

各作业将 receipt.json 和日志写在输出目录中。仅 status 为 completed 时才使用该轮结果。具体输出包括以下内容。

- train-base 与 train-contact 保存 fit/model_500.pt、fit/log.jsonl、文件摘要与训练配置，不生成评测成绩。
- eval 和 recheck 统一用 candle_reward/eval.py，保存每份权重的 eval.npz 与 eval.json 及 SHA-256。
  评测不在首次提前终止时重置，原脚本仍输出全长数据。original_success 是交付脚本原判定数。
- completed 只计未提前终止且数值有效到末帧的回合。held 和 index_press_while_held 仅计首次终止之前且数值连续有效的样本。
  持握要求提离 10 cm、至少三个手指接触、排除台面支撑及禁止接触。触发按 4 mm 上升沿、1.5 mm 复位，
  须处于 trigger 段、食指触点有效并在行程范围内。combined 同时要求原成功判定、未提前终止、末帧持握及出现有效按压。
  这些是 50 Hz 采样下的 T2a 代理指标，不能证明三根蜡烛已点亮，不能推断其他下游任务或真机表现。
- 在私有工作副本将所需 PyTorch 加载调用限定为 weights_only=True，并强制安全模式。若不兼容请向提供方索要安全权重格式。
  保持所有数据留在获授权的训练机。输出含私有材料与路径，不应整目录公开。
"""


def build(training_root: Path, dest: Path) -> dict:
    """Generate a metadata-only handoff. No execution, deserialization, or network."""
    from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
    training_root = Path(training_root).resolve(strict=True)
    dest = Path(dest).resolve()
    if dest.is_relative_to(training_root):
        raise ValueError("交接包必须写到素材目录外")
    files = _inventory(training_root)
    source = Path(__file__).read_text(encoding="utf8").partition("# END_PORTABLE_RUNNER")[0]
    runner = (source + '\nif __name__ == "__main__":\n    sys.exit(main())\n').encode("utf8")
    manifest = {"schema": "T2aHandoff.v1", "bundle": BUNDLE, "assets": files, "evaluation": EVAL, "training": TRAIN,
                "runner_sha256": hashlib.sha256(runner).hexdigest(), "limits": LIMIT, "actions": ACTIONS}
    entries = {"run_t2a.py": runner, "manifest.json": _compact(manifest), "README.md": _GUIDE.encode("utf8")}
    entries["SHA256SUMS"] = "".join(f"{hashlib.sha256(value).hexdigest()}  {name}\n"
                                   for name, value in entries.items()).encode()
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / "t2a.zip"
    temp = dest / (".t2a-" + secrets.token_hex(8))
    try:
        with ZipFile(temp, "x", ZIP_DEFLATED) as archive:
            for key, value in entries.items():
                item = ZipInfo(key, (2026, 1, 1, 0, 0, 0))
                item.compress_type = ZIP_DEFLATED
                item.external_attr = 0o100600 << 16
                archive.writestr(item, value)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return {"path": str(target), "sha256": _sha(target), "size": target.stat().st_size,
            "assets": len(files), "status": "ready", "executed": False}


if __name__ == "__main__":
    sys.exit(main())
