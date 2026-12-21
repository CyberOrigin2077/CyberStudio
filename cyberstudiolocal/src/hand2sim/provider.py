"""平台一侧：建执行环境、取公开素材、把能力与素材登记进实验库。只用标准库与平台，在平台自己的解释器里运行。

    cyber --as platform provider setup hand2sim --opt fetch=1      # 联网，第一次
    cyber --as platform provider setup hand2sim                    # 只登记，不联网；代码更新后再执行一次
    cyber asset register HumanVideo <文件> <名字>                    # 登记自己的录像
    cyber asset register RobotModel <文件夹> <名字>                  # 登记自己的机器人手

文件放在 <数据根目录>/var/hand2sim：venv 是执行环境，assets 是手模型、示例录像与权重。来源、摘要与许可在 assets.json。
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from cyberstudio import registry
from cyberstudio.config import SOURCE_ROOT, data_root

PACKAGE = Path(__file__).resolve().parent
CAPABILITIES, SKILLS, ROBOTS = PACKAGE / "capabilities", PACKAGE / "skills", PACKAGE / "robots"
NAME, PYTHON_VERSION = "hand2sim", "3.12"
SETUP = "cyber --as platform provider setup hand2sim"
CLIP, ROBOT = "r2s/clip/dex-retargeting-demo", "shared/robot/allegro-right"

PROVIDER = {
    "title": "人手录像 → 仿真灵巧手",
    "summary": "从一段人手录像出发：估计手势、重定向到机器人手、在 MuJoCo 里执行并评测。重定向的算法、用哪只机器人手，都可以换",
    "capabilities": ["r2s/hand-pose-estimation", "r2s/motion-retargeting", "s2s/reference-tracking", "shared/visualization"],
    "try": "用 CyberStudio。平台里登记了一段人手录像，我想让仿真里的 Allegro 灵巧手做出同样的动作，平台里有两种重定向算法可以用。请弄清楚：用哪一种、"
           "参数要不要改，能让仿真里的手做得最像人手？像做研究那样做：先摸底，提出假设，做对照，下结论，都记在平台里；最后给我一段并排的回放视频。",
    "options": {"fetch": "写 1：联网建执行环境、取公开的手模型、示例录像与权重（下载约 400 MB，占盘约 1.5 GB，需要 uv）",
                "dir": "这些文件放在哪个目录，默认 <数据根目录>/var/hand2sim"},
}


def home(svc) -> Path:
    """这份内容的文件在哪：登记执行环境时记下的优先，否则是默认位置。"""
    env = {e["name"]: e for e in svc.runtime_envs()}.get(NAME) or {}
    assets = (env.get("env") or {}).get("HAND2SIM_ASSETS")
    return Path(assets).parent if assets else data_root() / "var" / NAME


def python_of(where: Path) -> Path:
    return where / "venv" / "bin" / "python"


def _stamp(where: Path) -> Path:
    return where / "venv" / "requirements.sha256"


def installed(where: Path) -> bool:
    """执行环境建好了没有：依赖装完才留下印记，装到一半的、锁定的版本变了的都不算。"""
    stamp = _stamp(where)
    return python_of(where).exists() and stamp.is_file() and stamp.read_text() == _sha(PACKAGE / "requirements.txt")


def assets() -> list[dict]:
    return json.loads((PACKAGE / "assets.json").read_text())["files"]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def lacking(where: Path) -> list[dict]:
    """缺的、或者内容不对的素材。"""
    return [a for a in assets() if _sha(where / "assets" / a["path"]) != a["sha256"]]


def manifests() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(CAPABILITIES.glob("*.json"))]


# ------------------------------------------------------------------ 现状
def status(svc) -> dict:
    where, checks = home(svc), []

    def add(name, ok, detail, hint):
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "hint": "" if ok else hint, "optional": False})
    missing = lacking(where)
    add("执行环境", installed(where), str(python_of(where)), f"{SETUP} --opt fetch=1")
    add("公开素材", not missing, f"缺 {len(missing)} 个文件" if missing else str(where / "assets"), f"{SETUP} --opt fetch=1")
    known = {m["algorithm_id"]: svc.store.algorithm(f"{m['algorithm_id']}@{m['version']}") for m in manifests()}
    gone = [k for k, a in known.items() if a is None]
    stale = [k for k, a in known.items() if a and registry.code_now(svc.store, a) not in (None, a["code_digest"])]
    add("能力清单", not gone and not stale, "缺 " + "、".join(gone) if gone else
        f"{'、'.join(stale)} 的代码和登记的不一样，版本号却没变，运行会被拒绝" if stale else f"{len(known)} 项已登记",
        SETUP if gone else "改了代码要升清单里的版本号，再登记一次")
    refs = [r for r in (CLIP, ROBOT) if svc.store.get_ref(r) is None]
    add("素材已登记", not refs, "缺 " + "、".join(refs) if refs else f"{CLIP}、{ROBOT}", SETUP)
    return {"ready": all(c["ok"] for c in checks), "checks": checks}


# ------------------------------------------------------------------ 联网的部分：只在 fetch=1 时执行
def _fetch(where: Path) -> dict:
    say = lambda m: print(m, file=sys.stderr, flush=True)  # noqa: E731
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("需要 uv 来建 Python 3.12 的环境：https://docs.astral.sh/uv/getting-started/installation/")
    where.mkdir(parents=True, exist_ok=True)
    py, lock = python_of(where), PACKAGE / "requirements.txt"
    if not installed(where):
        say(f"建执行环境：{where / 'venv'}")
        if not py.exists():
            _run([uv, "venv", "--quiet", "--python", PYTHON_VERSION, str(where / "venv")])
        # 显卡用不上：Linux 上默认的 torch 会带几个 GB 的 CUDA 库
        cpu = ["--torch-backend", "cpu"] if sys.platform == "linux" else []
        # 提前编译：不然头一次运行要多等几十秒
        _run([uv, "pip", "install", "--quiet", "--compile-bytecode", "--python", str(py), *cpu, "-r", str(lock)])
        _stamp(where).write_text(_sha(lock))
    todo = lacking(where)
    if todo:
        say(f"取 {len(todo)} 个公开文件，{sum(a['bytes'] for a in todo) / 1e6:.0f} MB（来源、摘要与许可见 {PACKAGE / 'assets.json'}）")
    for a in todo:
        req = urllib.request.Request(a["url"], headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != a["sha256"]:
            raise RuntimeError(f"{a['url']} 的内容与登记的摘要不一致，没有保存")
        target = where / "assets" / a["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return {"dir": str(where), "fetched": len(todo)}


def _run(cmd: list[str]) -> None:
    rc = subprocess.run(cmd, stdout=sys.stderr).returncode
    if rc:
        raise RuntimeError(f"{' '.join(cmd[:3])} … 没有成功（退出码 {rc}），见上面的输出")


# ------------------------------------------------------------------ 登记
def _import_path(where: Path) -> Path:
    """让执行环境能导入 hand2sim 的搜索路径。装成包时另建一个只含它的目录：平台的 site-packages 不能整个交给另一个解释器。"""
    if SOURCE_ROOT:
        return SOURCE_ROOT / "src"
    d = where / "pythonpath"
    d.mkdir(parents=True, exist_ok=True)
    link = d / NAME
    if link.is_symlink() and link.resolve() != PACKAGE:
        link.unlink()
    if not link.exists():
        link.symlink_to(PACKAGE, target_is_directory=True)
    return d


def _read_robot(path: Path, name: str) -> dict:
    """RobotModel：一只机器人手（说明 robot.json 与厂家的 MJCF）。"""
    from . import zoo
    doc, base = zoo.read(path)
    return _robot(doc, base, name)


def _robot(doc: dict, base: Path, name: str) -> dict:
    from . import zoo
    data, info, notes = zoo.build(doc, base, name)
    return {"payload": data, "media_type": "application/zip", "evidence_kind": "sim", "notes": notes, "picture": zoo.picture(data),
            "summary": {"title": info["title"], "hand": info.get("hand", "right"), "joints": len(info["joints"]), "fingers": list(info["fingers"]),
                        "tendons": len((info.get("tendons") or {}).get("joints", [])),
                        "hand_length_mm": round(info["hand_length"] * 1e3), "license": info["license"], "source": info["source"]},
            "provenance": {"source": info["source"], "license": info["license"], "files": info["files"]}}


def _read_video(path: Path, name: str) -> dict:
    """HumanVideo：一段人手的录像，只存在本机的实验库里。"""
    media = mimetypes.guess_type(path.name)[0] or ""
    if not path.is_file() or not media.startswith("video/"):
        raise ValueError(f"{path} 不是视频文件")
    return {"payload": path.read_bytes(), "media_type": media, "evidence_kind": "human",
            "summary": {"title": path.name}, "provenance": {"source": "file", "file": path.name, "note": "真人的录像"}}


ASSETS = {
    "RobotModel": {"title": "机器人手", "prefix": "shared/robot/", "read": _read_robot,
                   "what": "一只机器人手：厂家给的 MJCF，加一份说明 robot.json，写法见技能 add-robot-hand"},
    "HumanVideo": {"title": "人手的录像", "prefix": "r2s/clip/", "read": _read_video, "what": "一段人手的录像：一只手，左手右手都行，画面清楚、不是镜像"}}


def _register_assets(svc, where: Path) -> dict:
    """公共素材：随内容带来的录像与机器人手。重复执行，内容没变就不再登记。"""
    doc = json.loads((PACKAGE / "assets.json").read_text())
    clip = next(a for a in doc["files"] if a["path"].endswith(".mp4"))
    out = {CLIP: svc.put_public_asset(CLIP, "HumanVideo", {
        "payload": (where / "assets" / clip["path"]).read_bytes(), "media_type": "video/mp4", "evidence_kind": "human",
        "provenance": {"source": clip["url"], "license": clip["license"], "note": "真人的录像，公开发布在 dex-retargeting 的示例里"},
        "summary": {"title": "dex-retargeting 的示例录像：一只右手的手势", "license": clip["license"], "hand": "right"}})["artifact_id"]}
    for f in sorted(ROBOTS.glob("*.json")):
        ref = f"shared/robot/{f.stem}"
        out[ref] = svc.put_public_asset(ref, "RobotModel", _robot(json.loads(f.read_text()), where / "assets", f.stem))["artifact_id"]
    return out


def setup(svc, fetch: str | None = None, dir: str | None = None, **unknown) -> dict:  # noqa: A002
    if unknown:
        raise ValueError(f"不认识的选项：{sorted(unknown)}。可用的：{sorted(PROVIDER['options'])}")
    where, out = Path(dir).expanduser().resolve() if dir else home(svc), {}
    if str(fetch or "").lower() in ("1", "true", "yes"):
        out["fetch"] = _fetch(where)
    if installed(where):
        out["runtime"] = svc.set_runtime_env(
            NAME, python_of(where), [str(_import_path(where))], env={"HAND2SIM_ASSETS": str(where / "assets")},
            pass_env=("MUJOCO_GL",), note="人手视频到仿真灵巧手：MediaPipe、dex-retargeting、mink、MuJoCo")
    out["capabilities"] = [{"algorithm_id": m["algorithm_id"], "version": m["version"], "capability": m["capability"],
                            **{k: v for k, v in svc.register(m, base_dir=CAPABILITIES).items() if k in ("ok", "errors")}}
                           for m in manifests()]
    out["skills"] = svc.register_skills_dir(NAME, SKILLS)
    out["assets"] = {} if lacking(where) else _register_assets(svc, where)
    return out


# ------------------------------------------------------------------ 命令行：cyber hand2sim …
def cli(argv: list[str], ctx) -> None:
    import argparse
    x = argparse.ArgumentParser(prog="cyber hand2sim")
    sub = x.add_subparsers(dest="action", required=True)
    c = sub.add_parser("clip", help="登记一段自己的人手录像（只存在本机的实验库里）")
    c.add_argument("file")
    c.add_argument("name", help="名字：小写字母、数字、-；之后用 ref:r2s/clip/<名字> 引用")
    a = x.parse_args(argv)
    ctx.out(ctx.svc.register_asset("HumanVideo", a.file, a.name), lambda r: print(f"✓ 已登记，用 {r['ref']} 引用"))
