#!/usr/bin/env python3
"""Local CyberHand-Bench. Only the fixed worker writes results. No score import."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
import shutil
import subprocess as sp
import sys
import tempfile

from cyberstudio import handboard as hb

load = hb.load
TASKS = hb.TASKS


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def save(path, obj):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    os.replace(tmp, path)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def docker(cfg, role, mounts, cmd, name=None):
    """Policy never mounts the evaluator, the demonstrations or any results."""
    uid = "65534:65534" if role == "policy" else f"{os.getuid()}:{os.getgid()}"
    call = ["docker"]
    if cfg.get("socket"):
        call.extend(["--host", "unix://" + cfg["socket"]])
    base = call + ["run", "--platform", "linux/amd64", "--pull", "never", "--rm", "-i",
                   "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                   "--pids-limit", "96", "--user", uid, "--log-driver=none",
                   "--memory", "1g" if role == "policy" else "4g", "--cpus", "1.5",
                   "--tmpfs", "/tmp:rw,nosuid,nodev,size=192m", "-e", "HOME=/tmp"]
    base += ["--read-only"]
    if name:
        base.extend(["--name", name])
    if role == "policy":
        base += ["-w", "/tmp", "-e", "OPENBLAS_NUM_THREADS=1", "-e", "OMP_NUM_THREADS=1",
                 "-e", "PYTHONPATH=/deps", "-v", cfg["runtime"] + "/base:/deps:ro"]
    else:
        base += ["-w", "/bench", "-v", cfg["evaluation"] + ":/bench:ro", "-e", "CYBERDEX_RUNTIME=/runtime",
                 "-v", cfg["runtime"] + ":/runtime:ro"]
    for src, dst in mounts:
        base += ["-v", str(src) + ":" + dst]
    return base + [cfg["image"], *cmd]


def env(cfg):
    result = os.environ.copy()
    if cfg.get("docker_config"):
        result["DOCKER_CONFIG"] = cfg["docker_config"]
    result.pop("DOCKER_CONTEXT", None)
    result.pop("DOCKER_HOST", None)
    return result


def verdict(cfg, folder, scope):
    args = ["bash", "run.sh", "rank", "/records"]
    if scope != "all":
        args.extend(["--task", scope])
    p = sp.run(docker(cfg, "worker", [(folder, "/records:ro")], args), env=env(cfg),
               stdin=sp.DEVNULL, stdout=sp.PIPE, check=True, timeout=150)
    rank = json.loads(p.stdout)
    require(rank["complete"] and rank["score_percent"] is not None and not rank["missing"]
            and rank["protocol"] == hb.PROTOCOL and rank["split"] == hb.SPLIT, "Incomplete rank")
    return rank


def verify_release(root, task):
    """Bind every submission to the released judge, not just a release label."""
    manifest = root / "SHA256SUMS"
    require(sha(manifest) == hb.MANIFEST, "Different evaluation release")
    for line in manifest.read_text().splitlines():
        digest, filename = line.split("  ", 1)
        if task != "all" and filename.startswith(("models/", "cases/A")):
            if filename.split("/")[1][:2] != task:
                continue
        item = root / filename
        require(not item.is_symlink() and sha(item) == digest, f"Unverified evaluation component: {filename}")


def _relay_observations(source, target, observe):
    """Copy only the worker's observations. Replies still go straight to the judge."""
    try:
        with target, source:
            for line in source:
                target.write(line)
                target.flush()
                try:
                    msg = json.loads(line)
                    if msg.get("type") == "observation":
                        observe(msg)
                except (KeyError, TypeError, ValueError, OSError):
                    # A chart error must not affect any physics decision.
                    pass
    except (ValueError, OSError):
        pass  # The other endpoint shut down.


def trial(cfg, run, case, observe=None, cancel=None):
    """Bridge JSONL over pipes; neither competitor stdout nor client files are receipts."""
    suffix = secrets.token_hex(8)
    names = ["hb-worker-" + suffix, "hb-policy-" + suffix]
    with tempfile.TemporaryDirectory(dir=run, prefix=".case-") as td, (run / "worker.log").open("ab") as log:
        folder = Path(td)
        w = docker(cfg, "worker", [(folder, "/out:rw")],
                   ["bash", "run.sh", case[:2], "serve", "--case", case,
                    "--out", "/out/result.json", "--timeout", "30"], names[0])
        p = docker(cfg, "policy", [(run / "policy.py", "/entry.py:ro")],
                   ["python3", "-B", "-u", "-P", "/entry.py"], names[1])
        processes = []
        try:
            worker = sp.Popen(w, stdin=sp.PIPE, stdout=sp.PIPE, stderr=log, env=env(cfg))
            processes.append(worker)
            # Discard unbounded policy diagnostics. The evaluator reports protocol failures.
            policy = sp.Popen(p, stdin=worker.stdout if observe is None else sp.PIPE,
                              stdout=worker.stdin, stderr=sp.DEVNULL, env=env(cfg))
            processes.append(policy)
            worker.stdin.close()
            if observe is None:
                worker.stdout.close()
            else:
                relay = threading.Thread(target=_relay_observations,
                                         args=(worker.stdout, policy.stdin, observe), daemon=True)
                relay.start()
            deadline = time.monotonic() + 1800
            while worker.poll() is None:
                if cancel is not None and cancel.is_set():
                    raise KeyboardInterrupt
                if time.monotonic() >= deadline:
                    raise sp.TimeoutExpired("evaluation", 1800)
                try:
                    worker.wait(timeout=.4)
                except sp.TimeoutExpired:
                    pass
            require(worker.returncode == 0, f"Worker error for {case}. See {log.name}")
            if observe is not None:
                relay.join(timeout=1)
            try:
                status = policy.wait(timeout=4)
            except sp.TimeoutExpired:
                status = None
            require(status not in (125, 126, 127), "Could not launch the policy container.")
            receipt = folder / "result.json"
            r = load(receipt)
            require(r["mode"] == "policy" and r["episode_id"] == case and r["task_id"] == case[:2]
                    and r["protocol"] == hb.PROTOCOL, "Unexpected worker receipt")
            receipt.rename(run / "reports" / (case + ".json"))
            return r
        finally:
            for name, proc in zip(names, processes):
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                    try:
                        sp.run(w[:w.index("run")] + ["rm", "-f", name], stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                               env=env(cfg), timeout=15)
                    except (OSError, sp.TimeoutExpired):
                        pass


def new_folder(root, task, label):
    root.mkdir(parents=True, exist_ok=True)
    stem = datetime.now().strftime("%Y%m%d_%H%M_") + task + "_" + label
    for i in range(1, 10000):
        path = root / (stem if i == 1 else f"{stem}_{i:02d}")
        try:
            path.mkdir(mode=0o700)
            return path
        except FileExistsError:
            continue
    raise ValueError("Too many submissions")


def describe(records, expected, known, feedback):
    failed = Counter()
    success = identical = 0
    for r in records:
        success += int(r["success"])
        identical += int(r["success"] and r["applied_ctrl_sha256"] in known)
        for k in r["failed"]:
            if k == "complete" and len(r["failed"]) > 1:
                continue
            label = feedback[r["task_id"]].get(k) or feedback["common"].get(k)
            failed[(label["zh"], label["en"]) if label else ("未通过任务检查", "Task check failed")] += 1
    return dict(expected=expected, evaluated=len(records), successes=success, identical=identical,
                eligible=success-identical, score=None,
                failures=[dict(zh=z, en=e, count=n) for (z, e), n in failed.most_common()])


def record_start(cfg, args):
    src = args.policy.resolve(strict=True)
    require(src.is_file() and src.suffix == ".py" and src.stat().st_size <= 8*1024**2, "Provide one Python policy (up to 8 MiB)")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", args.name), "Use a short name, e.g. Codex")
    source = src.read_bytes()
    compile(source, "policy.py", "exec")
    scope = args.task
    practice = args.action == "try"
    run = new_folder(Path(cfg["store"]), scope, args.name)
    (run / "reports").mkdir()
    policy = run / "policy.py"
    policy.write_bytes(source)
    policy.chmod(0o444)
    state = dict(id=run.name, name=args.name, practice=practice, started=now(), status="running",
                 task=scope, case=getattr(args, "case", None), revision=hb.VERSION, image=cfg["image"],
                 protocol=hb.PROTOCOL, split=hb.SPLIT, evidence="sim", policy_sha256=sha(policy), views={})
    state["validation"] = cfg.get("validation", "local-preview")
    return run, state


def execute(cfg, run, state, cases, observe=None, cancel=None):
    root = Path(cfg["evaluation"])
    labels = load(root / "feedback.json")
    known = {x["command_sha256"] for x in load(root / "tools/archive.json").values()}
    task = state["task"]
    reports = run / "reports"
    records = []
    for rec in sorted(reports.glob("*.json")):
        require(rec.stem in cases and not rec.is_symlink(), "Unexpected receipt")
        receipt = load(rec)
        require(receipt["episode_id"] == rec.stem and receipt["mode"] == "policy", "Wrong receipt")
        records.append(receipt)
    state["status"] = "running"
    state.pop("error", None)
    def publish():
        state["views"][task] = describe(records, len(cases), known, labels)
        save(run / "state.json", state)
    publish()
    print(f"{run.name}  {len(records)}/{len(cases)}", flush=True)
    try:
        for case in cases:
            if (reports / (case + ".json")).exists():
                continue
            r = trial(cfg, run, case, observe, cancel)
            records.append(r)
            publish()
            print(f"[{len(records)}/{len(cases)}] {case} " + ("pass" if r["success"] else ", ".join(r["failed"])), flush=True)
        if state["practice"]:
            state["status"] = "practice"
        else:
            rank = verdict(cfg, reports, task)
            save(run / "rank.json", rank)
            require(rank["expected"] == len(cases) == rank["evaluated"], "Wrong trial count")
            for scope in (TASKS if task == "all" else (task,)):
                info = describe([r for r in records if r["task_id"] == scope], 60, known, labels)
                result = rank["tasks"][scope]
                require(info["eligible"] == result["passed_without_exact_replay"] and info["evaluated"] == result["total"] == 60,
                        "Different results in the worker and local summary")
                info["score"] = round(100 * result["eligible_rate"], 6)
                state["views"][scope] = info
            state["views"][task]["score"] = rank["score_percent"]
            state["status"] = "complete"
        state["finished"] = now()
    except BaseException as exc:
        state["status"] = "paused" if isinstance(exc, KeyboardInterrupt) else "error"
        state["error"] = type(exc).__name__
        raise
    finally:
        save(run / "state.json", state)
    print(json.dumps(state["views"][task], ensure_ascii=False, indent=2))
    print(f"Details: {run}/reports")



def starter(cfg, scope):
    root = Path(cfg["evaluation"])
    dst = new_folder(Path(cfg["store"]).parent / "entries", scope, "Codex")
    shutil.copyfile(root / "examples/policy.py", dst / "policy.py")
    shutil.copyfile(root / "PROTOCOL_zh.md", dst / "rules-zh.md")
    shutil.copyfile(root / "PROTOCOL.md", dst / "rules-en.md")
    for k in TASKS if scope == "all" else [scope]:
        shutil.copyfile(root / "models" / (k+".json"), dst / (k+".json"))
    (dst / "README.md").write_text(f"""# CyberHand-Bench {scope}

在 policy.py 里实现 act(obs)。每个布局启动独立的 Python 3.11 进程，按观测返回 1 到 action_steps 行、每行 74 维的绝对控制目标。顺序见 A*.json，观测、时限和验收条件见 rules-zh.md。初始的关节保持示例预期失败。可用标准库和 NumPy，策略使用独立容器运行，禁用网络。只提交单个 .py 文件，最多 8 MiB。
每题 60 个已公开布局，全部跑完才计分。超时和非法动作算失败，完全照搬示范控制序列不计分。逐项试跑的失败反馈、评测器收据和完整成绩可在网页查看。

Implement act(obs) in policy.py. The hold example should fail. Each layout starts a new isolated Python 3.11 process with the standard library and NumPy, without networking. Submit a single .py file up to 8 MiB. Reply with 1 to action_steps absolute 74-d control vectors in A*.json order. See rules-en.md. Full scores cover all known layouts. Exact demonstration replays do not earn points.
""", encoding="utf8")
    print(dst / "README.md")
    print(dst / "policy.py")


def detach(home, run, state, cases):
    """Return promptly to Codex. The worker owns a durable snapshot and the run lock."""
    if not (run / "state.json").exists():
        state["views"][state["task"]] = describe([], len(cases), set(), {})
        save(run / "state.json", state)
    require(not hb.active(run), "Already running")
    cmd = [sys.executable, "-IB", str(hb.CLI), "--home", str(home), "resume", run.name]
    with (run / "progress.log").open("ab") as log:
        proc = sp.Popen(cmd, cwd=run, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT,
                        start_new_session=True)
    # The board treats an unlocked run as paused. Wait for the worker to
    # take its lock before the submit response reads that board.
    deadline = time.monotonic() + 4
    while not hb.active(run) and time.monotonic() < deadline:
        if proc.poll() is not None:
            require(proc.returncode == 0, "Worker could not start. Check the submission log.")
            break
        time.sleep(.05)
    print(json.dumps({"submission": run.name, "pid": proc.pid, "total": len(cases),
                      "log": str(run / "progress.log")}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=hb.HOME)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "try", "enter", "board"):
        p = actions.add_parser(action)
        p.add_argument("task", choices=hb.SCOPES)
        if action in ("try", "enter"):
            p.add_argument("--policy", type=Path, required=True)
            p.add_argument("--name", default="Codex")
        if action == "try":
            p.add_argument("--case", help="Optional public layout ID")
        if action == "enter":
            p.add_argument("--background", action="store_true")
    restore = actions.add_parser("resume")
    restore.add_argument("id")
    restore.add_argument("--background", action="store_true")
    args = parser.parse_args()
    home = args.home.resolve()
    if args.action == "board":
        print(json.dumps(hb.board(args.task, home), ensure_ascii=False, indent=2))
        return
    cfg = hb.config(home)
    require(cfg.get("revision") == hb.VERSION, "Set up the local CyberHand-Bench evaluator first.")
    root = Path(cfg["evaluation"])
    require(sha(root/"SHA256SUMS") == hb.MANIFEST, "Different evaluation release")
    if args.action == "init":
        return starter(cfg, args.task)
    resume = args.action == "resume"
    if resume:
        require(hb.RUN_NAME.fullmatch(args.id), "Invalid name")
        run = Path(cfg["store"]) / args.id
        require(not run.is_symlink(), "Invalid path")
        state = load(run / "state.json")
        require(hb.check_record(state, cfg) and state["id"] == args.id, "Wrong version or submission")
        require(state["status"] not in ("practice","complete"), "Submission already finished")
        args.task = state["task"]
    ready, message, _ = hb.readiness(cfg, args.task)
    require(ready, message)
    catalog = load(root/"cases/catalog.json")
    cases = [r["episode_id"] for g in catalog if args.task in ("all",g["task_id"]) for r in g["cases"]]
    require(len(cases) == (300 if args.task == "all" else 60), "Incomplete evaluation catalog")
    if (state["practice"] if resume else args.action == "try"):
        case = state["case"] if resume else args.case
        if not case:
            examples = load(root.parent/"metadata/evaluation.json")["tasks"]
            case = examples[args.task if args.task != "all" else "A5"]["example"]
        require(case in cases, "Unknown layout for this task")
        cases = [case]
    if not resume:
        run, state = record_start(cfg, args)
    if getattr(args, "background", False):
        return detach(home, run, state, cases)
    with (run/"running.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if resume:
            state = load(run / "state.json")
            require(state["status"] not in ("practice","complete"), "Submission already finished")
        require(sha(run/"policy.py") == state["policy_sha256"], "Cannot change a policy during a run")
        verify_release(root, args.task)
        execute(cfg, run, state, cases)
