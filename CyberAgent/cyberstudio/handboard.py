"""Read-only view of local, evaluator-owned CyberHand-Bench submissions."""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

from .paths import HOME, PACKAGE_ROOT

VERSION = "47c1979e608a9a4300ca574c08d28585fc659b06"
MANIFEST = "b7c7d608937f72b98ffdbaf717a3190b057b6304d8b222f9832075394ef249d5"
PROTOCOL = "cyberdex-timed-v1"
SPLIT = "known-layout-300"
TASKS = tuple(f"A{n}" for n in range(1, 6))
SCOPES = (*TASKS, "all")
RUN_NAME = re.compile(r"[0-9]{8}_[0-9]{4}_(?:A[1-5]|all)_[a-zA-Z0-9_-]{1,48}")
CLI = PACKAGE_ROOT.parent / "tools" / "handbench.py"


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def config(home=HOME):
    path = home / "handbench" / "operator.json"
    return load(path) if path.is_file() else {}


def readiness(cfg, task):
    """Never start a VM or contact a model on a web page view."""
    if cfg.get("revision") != VERSION or not cfg.get("image"):
        return False, "本机尚未配置评测环境，安装步骤见 CyberAgent/docs/handboard.md。", "See CyberAgent/docs/handboard.md to set up this evaluator."
    if cfg.get("socket") and not Path(cfg["socket"]).is_socket():
        return False, "本机评测服务已停止。", "The local evaluator is offline."
    if not (Path(cfg["evaluation"]) / "cases/catalog.json").is_file() or (
            "runtime" in cfg and not (Path(cfg["runtime"]) / "python").is_file()):
        return False, "未找到评测资源，请检查附加盘。", "Check that the evaluator drive is mounted."
    if task == "A4" or task == "all":
        if not cfg.get("a4_math"):
            return False, "倒酒任务的计算环境未通过校验，暂不计分。", "The pouring task needs a compatible worker."
    if not cfg.get("checked"):
        return False, "评测机正在校验。", "Checking the evaluator."
    return True, "", ""


def instructions(task, home, en=False, resume=None):
    cmd = shlex.join(["python3", "-B", str(CLI), "--home", str(home)])
    if resume:
        line = cmd + " resume " + resume + " --background"
        return ("Resume my local CyberHand-Bench submission and report the results. Run\n" if en
                else "请继续我的本机 CyberHand-Bench 评测，结束后告诉我结果。运行\n") + line
    trials = 300 if task == "all" else 60
    scope = ("all five tasks" if en else "全部五项") if task == "all" else task
    start = f"{cmd} init {task}"
    practice = f"{cmd} try {task} --policy <policy.py>"
    enter = f"{cmd} enter {task} --policy <policy.py> --name Codex --background"
    if en:
        return (f"Enter the local CyberHand-Bench known-layout board for {scope} with my own policy. "
                f"Run\n{start}\nRead the generated guide, official protocol and example. "
                "Implement a feedback policy in the new policy.py. Do not replay stored actions or edit the judge. "
                f"Replace <policy.py> with its full path. Test and refine it with\n{practice}\n"
                f"Then start the full {trials}-layout evaluation once with\n{enter}\n"
                f"Follow the run via\n{cmd} board {task}\nReport progress, failures and the evaluator's final score.")
    return (f"请用我自己的策略参加 CyberHand-Bench 本机已知布局复现榜（{scope}）。"
            f"先运行\n{start}\n阅读生成的指南、官方规则和示例，在新建的 policy.py 中根据观测编写控制策略。"
            "不要照搬示范动作或修改裁判。将下面的 <policy.py> 换成文件绝对路径，先试跑并根据失败原因改进\n"
            f"{practice}\n再提交一次完整的 {trials} 个布局\n{enter}\n"
            f"用以下命令查看进度\n{cmd} board {task}\n告诉我评测进度、主要失败原因和评测器给出的成绩。")


def active(folder):
    import fcntl
    try:
        with (folder / "running.lock").open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def check_record(row, cfg):
    return (row.get("revision") == VERSION and row.get("protocol") == PROTOCOL
            and row.get("split") == SPLIT and row.get("image") == cfg.get("image")
            and row.get("task") in SCOPES)


def report(run, home=HOME):
    if not RUN_NAME.fullmatch(run):
        raise ValueError("Unknown submission")
    cfg = config(home)
    if not cfg.get("store"):
        raise ValueError("Unavailable")
    folder = Path(cfg["store"]) / run
    if folder.is_symlink() or not (folder / "state.json").is_file():
        raise ValueError("Unknown submission")
    state = load(folder / "state.json")
    if not check_record(state, cfg):
        raise ValueError("Incompatible version")
    return {"submission": state, "cases": [load(p) for p in sorted((folder / "reports").glob("*.json"))
                                          if p.is_file() and not p.is_symlink()]}


def board(task, home=HOME):
    if task not in SCOPES:
        raise ValueError("Unknown task")
    cfg = config(home)
    ready, message, en = readiness(cfg, task)
    n = 300 if task == "all" else 60
    data = dict(task=task, expected=n, ready=ready, message=message, message_en=en,
                prompt=instructions(task, home) if ready else "", prompt_en=instructions(task, home, True) if ready else "",
                rows=[], recent=[], protocol=PROTOCOL, split=SPLIT, local=True)
    if not cfg.get("store"):
        return data
    for path in Path(cfg["store"]).glob("*/state.json"):
        run = path.parent.name
        if not RUN_NAME.fullmatch(run) or path.parent.is_symlink() or path.is_symlink():
            continue
        try:
            state = load(path)
        except (OSError, ValueError):
            continue
        if not check_record(state, cfg) or state.get("id") != run:
            continue
        info = state.get("views", {}).get(task)
        if not info:
            continue
        row = dict(info, name=state["name"], finished=state.get("finished"), started=state["started"],
                   report="/api/handbench/report?run=" + run)
        score = info.get("score")
        if (state["status"] == "complete" and not state["practice"] and
                info["expected"] == info["evaluated"] == n and
                type(score) in (int, float) and 0 <= score <= 100 and
                score == round(info["eligible"] * 100 / n, 6)):
            data["rows"].append(row)
        elif state["task"] == task:
            status = state["status"]
            if status in ("running", "paused", "error"):
                # A resume acquires the lock before it re-verifies the image
                # and model files. The preceding receipt may still say paused.
                if active(path.parent):
                    status = "running"
                elif status == "running":
                    status = "paused"
            if status in ("paused", "error"):
                row["resume_prompt"] = instructions(task, home, resume=run)
                row["resume_prompt_en"] = instructions(task, home, True, resume=run)
            row["status"] = status
            data["recent"].append(row)
    rows = data["rows"]
    rows.sort(key=lambda r: (-r["score"], r["finished"], r["name"]))
    for index, row in enumerate(rows):
        row["rank"] = (index + 1 if index == 0 or row["score"] != rows[index-1]["score"]
                       else rows[index-1]["rank"])
    data["recent"].sort(key=lambda r: r["started"], reverse=True)
    return data
