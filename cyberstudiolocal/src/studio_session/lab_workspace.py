"""Project files for the host's native terminal, editor, debugger and child agents."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sys

from . import env as E,lab_transport as T


def area(sid):
    from .selection import SESSION
    if not SESSION.fullmatch(sid):raise ValueError("实验会话编号无效")
    return E.home()/"workspace"/sid


def launchers(path,sid):
    """./research runs Python here and records it; ./remote runs commands on the user's server. Both are
    generated, so they are rewritten whenever the platform changes them."""
    room=shlex.quote(str(E.home()))
    py=shlex.quote(sys.executable)
    scripts={"research":f'#!/bin/sh\nCYBERSTUDIO_ROOM={room} exec {py} -B -m studio_session.research_run "$@"\n',
             "remote":f'#!/bin/sh\nCYBERSTUDIO_ROOM={room} exec {py} -B -m studio_session.lab_remote --session {shlex.quote(sid)} "$@"\n'}
    for name,text in scripts.items():
        f=path/name
        if f.is_dir():raise ValueError(f"工作区里的 {name} 是目录，和命令 ./{name} 冲突")
        if not f.is_file() or f.read_text()!=text:f.write_text(text)
        f.chmod(0o700)


def initialize(path,setup):
    launchers(path,setup["id"])
    for d in ("experiments","notes","out"):
        (path/d).mkdir(exist_ok=True)
    if not (path/"studio.py").exists():
        shutil.copyfile(E.HERE/"lab_sdk.py",path/"studio.py")
    for name in ("lab_physics.py","lab_program.py","lab_gait.py","lab_scan.py","lab_pyctrl.py","lab_search.py"):
        # lab_search.py ships with the tools layer; skip it quietly on installs that do not have it yet.
        if not (path/name).exists() and (E.HERE/name).is_file():shutil.copyfile(E.HERE/name,path/name)
    # RESEARCH.md follows the platform guide until someone edits it; an edited copy is left alone.
    guide=(E.HERE/"skills"/"native-research"/"SKILL.md").read_bytes()
    mark=path/".research-md.sha256"
    current=(path/"RESEARCH.md").read_bytes() if (path/"RESEARCH.md").is_file() else None
    untouched=current is None or (mark.is_file() and mark.read_text().strip()==hashlib.sha256(current).hexdigest())
    if untouched and current!=guide:
        (path/"RESEARCH.md").write_bytes(guide)
        mark.write_text(hashlib.sha256(guide).hexdigest())
    if not (path/"task.json").exists():
        kit=E.package()
        E.write(path/"task.json",dict(task=setup["task"],goal=setup["mission"]["goal"],kit=setup["kit"]))
        # Deliberately copy the allowlisted inputs, never link to the old research library.
        sources=E.read(kit/"kit.json")
        for rel in [*sources["files"],"kit.json",setup["task"]+"-ego.mp4"]:
            src=kit/rel
            if rel.endswith(".mp4") and not src.exists():continue
            dest=path/"inputs"/rel
            dest.parent.mkdir(exist_ok=True,parents=True)
            if src.resolve()!=src or not src.is_file():raise ValueError("初始输入异常")
            shutil.copyfile(src,dest)
    if setup.get("active_run"):
        sync(setup)


def sync(setup):
    """Make the current trial's actual arrays available for native offline analysis."""
    sid=setup["id"]
    path=area(sid)
    folder=E.run_path(setup["active_run"])
    state=E.read(folder/"run.json")
    for j in state["gpu"]["jobs"]:
        if j["status"] not in ("completed","partial","failed"):continue
        dest=path/"results"/j["id"]
        dest.mkdir(parents=True,exist_ok=True)
        for f in ("initial.npz","replay.npz","nominal.npz","train_log.jsonl","receipt.json","policy.pt"):
            origin=folder/j["id"]/f
            if not (dest/f).exists() and origin.is_file():shutil.copyfile(origin,dest/f)
        if not (dest/"settings.json").is_file():
            E.write(dest/"settings.json",j["request"]["config"])
        if j.get("error"):E.write(dest/"failure.json",dict(error=j["error"]))
    # Server time from the session's one account (grant + terminal extensions − platform jobs − ./remote runs),
    # read now: run.json's available_seconds only moves when a platform job is submitted or polled.
    from .lab_remote import ledger
    money=ledger(sid,state["gpu"]["budget"]["seconds"],state["gpu"]["jobs"])
    E.write(path/"ledger.json",dict(available_seconds=money["remaining_s"],server_time=money,
        jobs=[{k:j.get(k) for k in ("id","action","status","reason","memory_id","steps","metrics","error")} for j in state["gpu"]["jobs"]]))


def snapshot(sid,jid,entry,parent=None):
    """The trusted process only snapshots source. Controller execution occurs in a separate container."""
    if not T.safe_name(entry):raise ValueError("python_controller 请填 experiments 下的模块文件名，如 gait_control.py")
    E.run_path(jid)
    src=area(sid)/"experiments"
    if parent:
        E.run_path(parent)
        src=E.home()/"code"/parent
    if src.resolve()!=src or not (src/entry).is_file():raise ValueError("找不到实验控制器")
    data={}
    for f in sorted(src.glob("*.py")):
        if not T.safe_name(f.name) or f.is_symlink() or not f.is_file():raise ValueError("请使用普通 Python 模块")
        code=f.read_bytes()
        compile(code,f.name,"exec")
        data[f.name]=code
    dest=E.home()/"code"/jid
    dest.mkdir(mode=0o700,parents=True,exist_ok=False)
    for name,code in data.items():(dest/name).write_bytes(code)
    return {f:hashlib.sha256(buf).hexdigest() for f,buf in data.items()}


def config_file(sid,name):
    import re
    if not re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*\.json",name):raise ValueError("填写工作区根目录 JSON 文件名")
    path=area(sid)/name
    if not path.is_file() or path.resolve()!=path:raise ValueError("配置必须是项目内的常规文件")
    return json.loads(path.read_bytes())

