"""Local coding trials run in a dedicated practice directory. Only numeric trajectories reach the judge."""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from . import free_grasp as game, free_kit
from .agent_bridge.adapters import codex as cli

DURATION = 900


def instructions(end):
    return f"""Compete in the CyberStudio ladle pickup challenge. Work independently as the algorithm designer.
Write and run your own Python code in this directory. No other files, previous solutions, services, network
or environment changes. Read README.md and practice.py. Use {sys.executable} -B to run Python.
NumPy, SciPy and MuJoCo are available. Use one process, one CPU and bounded memory. No pip installs.
All temporary files must be under the current directory. Leave lab/, practice.py and evaluation logic intact.

Your objective is the highest fraction of stable holds across different initial positions and frictions.
Explore freely. You decide the algorithm, contact locations, motions of every joint at every step, timings,
diagnostics, number of trials and how to improve. No predefined sequence is required. The optional IK
helper is available but you can write completely different programs. Learn from measured motion, contacts
and failures. Actually implement, test and improve your approach. Generalize to other small translations.
Use only the five practice STARTS and PAD_FRICTION (see practice.py). One fixed 200x26 control array
must work for all conditions. Do not alter the scene, physics, reset, or scoring. Do not exploit glitches.

Use practice.Simulator.trial for recorded practice. Keep your .py sources at the top level. Leave
a solution.py with a function solve() that reproduces the final array from scratch. Keep the winning
parameters in the source. Do not rely on auxiliary data files. Use
practice.checkpoint(q, short_chinese_label, short_english_label) at each meaningful design change
including an early attempt, even if it fails. The labels should briefly say what changed and why in
concrete physical terms, e.g. a change to address a measured failure. The host separately checks each
checkpoint against GRID and creates the visual replays. Do not write artificial results.
Use practice.finish(q, short_chinese_label, short_english_label) as soon as you have a valid entry and
update it whenever your best changes. Keep a playable solution even if an experiment fails. Keep enough
source code to reproduce it without model access. Include a short report.md of the experiments and which
one you selected, measured results only. You cannot access the graded starts or submit directly.

You have up to {DURATION//60} minutes (deadline Unix time {end:.0f}, check time.time()). Use the budget
productively to find a grip reliable on ALL five practice starts. If you get good results early validate,
try improving them, and finish once satisfied. Do not run background processes. End with a brief result."""


def options(work):
    # Named profile, unlike workspace-write, does not grant read access to unrelated worktrees.
    allow = {":root":"none",":minimal":"read",":project_roots":"write",
             "/usr":"read","/bin":"read","/Library":"read","/System":"read",
             str(Path(sys.base_prefix).resolve()):"read",str(Path(sys.prefix).resolve()):"read"}
    if Path(sys.base_prefix).resolve().parent.name == "python":
        allow[str(Path(sys.base_prefix).resolve().parent)] = "read"
    fs = "{" + ",".join(json.dumps(k)+'='+json.dumps(v) for k,v in allow.items()) + "}"
    return ["-c","permissions.ladle.filesystem="+fs, "-c","permissions.ladle.network.enabled=false"]


def environment(work):
    env = {k:os.environ[k] for k in cli._ENV if k in os.environ}
    tmp = str(work/"tmp")
    store = work.parent/"cli-state"
    store.mkdir(mode=0o700,exist_ok=True)
    env.update(TMPDIR=tmp,TEMP=tmp,TMP=tmp,XDG_CACHE_HOME=tmp,MPLCONFIGDIR=tmp,
               CODEX_SQLITE_HOME=str(store), CODEX_LOG_DIR=str(store),
               PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",
               OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",
               VECLIB_MAXIMUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
    return env


def prepare(work):
    work.mkdir(mode=0o700)
    (work/"tmp").mkdir()
    for name, content in free_kit.files().items():
        path = work/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_bytes(content)


def launch(work,model,stop,*,task=instructions,seconds=DURATION):
    exe = cli.binary()
    game.require(exe and cli.version(exe)=="0.179.0", "请检查 Codex CLI 版本。","Check your Codex CLI version.")
    env = environment(work)
    args = options(work)
    check = ("import os,practice,sys; "
             "ok = os.access('.',os.W_OK) and not os.access('..',os.W_OK) and "
             "not os.access(sys.argv[1],os.R_OK) and not os.access(sys.argv[2],os.R_OK) "
             "and practice.Simulator().start.shape==(26,); sys.exit(0 if ok else 1)")
    # Run an actual read and write boundary check with this CLI before allowing any model turn.
    probe = subprocess.run([exe,"sandbox","-P","ladle",*args,"--",sys.executable,"-B","-c",check,
                            str(Path(__file__).with_name("free_grasp.py").resolve()),str(cli.home())],
                           cwd=work, env=env, capture_output=True, timeout=30)
    if probe.returncode:
        game.save(work.parent/"sandbox.log",probe.stderr[-4096:])
        raise game.Problem("无法隔离练习目录，请下载练习包。","Cannot isolate practice. Download the practice kit.")
    game.check_stop(stop)
    cmd = [exe,"exec","--skip-git-repo-check","--ephemeral","--ignore-user-config","--no-subagents",
           "--json","--color","never","-m",model,*args,"-c",'default_permissions="ladle"',
           "-c",'approval_policy="never"',"-c",'web_search="disabled"',"-c","project_doc_max_bytes=0",
           "-c","notify=[]","-c",'model_reasoning_effort="high"']
    for feature in ("apps","plugins","memories","hooks","shell_snapshot","multi_agent_v2","request_permissions_tool",
                    "external_agent_memory_import","browser_use","computer_use","mcp_connection_sharing"):
        cmd.extend(["--disable",feature])
    prompt = task(time.time()+seconds)
    game.save(work.parent/"task.txt",prompt.encode())
    with (work.parent/"task.txt").open("rb") as inp, (work.parent/"events.jsonl").open("wb") as out, \
            (work.parent/"runner.log").open("wb") as err:
        return subprocess.Popen([*cmd,"-"],cwd=work,env=env,stdin=inp,stdout=out,stderr=err,start_new_session=True)



def read_entry(path, limit=256*1024):
    """A practice run is untrusted. Never follow links or consume device files."""
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Expected a regular file")
    fd = os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as file:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size>limit or st.st_nlink!=1:
            raise ValueError("Invalid file")
        data = file.read(limit+1)
        if len(data)>limit:
            raise ValueError("Oversized entry")
        return data


def _session_groups(pid):
    """Some CLI helpers create child process groups. Only include leaders in this process tree."""
    tree = {}
    groups = {pid}
    try:
        rows = subprocess.check_output(["/bin/ps","-axo","pid=,ppid=,pgid="],text=True,timeout=2)
        for line in rows.splitlines():
            child,parent,group = map(int,line.split())
            tree.setdefault(parent,[]).append((child,group))
    except (OSError,ValueError,subprocess.SubprocessError):
        return groups
    roots = [pid]
    while roots:
        for child,group in tree.pop(roots.pop(),[]):
            roots.append(child)
            if child==group and group!=os.getpgrp():
                groups.add(group)
    return groups


def stop_process(proc):
    if proc.poll() is not None:
        return
    groups = _session_groups(proc.pid)
    for sig in (signal.SIGTERM,signal.SIGKILL):
        for group in groups:
            try:
                os.killpg(group,sig)
            except ProcessLookupError:
                pass
        if sig == signal.SIGTERM:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
    proc.wait(timeout=5)


def source(work,job,q):
    data = free_kit.files()
    for p in sorted(work.iterdir()):
        if p.name in data or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}\.py|report\.md",p.name):
            continue
        try:
            data[p.name] = read_entry(p,512*1024)
            if p.name=="report.md":
                data[p.name] = data[p.name].replace(os.fsencode(sys.executable), b"python")
        except (OSError,ValueError):
            continue
        if len(data)>100: break
    if not any(k.endswith(".py") and "/" not in k and k!="practice.py" for k in data):
        return
    data["policy.json"] = game.binary(game.policy(q))
    trace = work/"practice.jsonl"
    if trace.exists():
        try:
            data["records/practice.jsonl"] = read_entry(trace,16*1024*1024)
        except (OSError,ValueError):
            pass
    data["records/selection.json"] = game.binary(dict(
        chosen=job["best"],selection=job.get("selection"),practice_count=job.get("practice_count"),
        policy_sha256=hashlib.sha256(data["policy.json"]).hexdigest(),evidence="sim",
        model=job.get("model"),cli_version=job.get("cli_version")))
    for r in job["history"]:
        item = r["candidates"][0]
        data["milestones/"+item["id"]+".json"] = (work.parent/(item["id"]+".json")).read_bytes()
        data["records/"+item["id"]+".json"] = game.binary(item)
    buf = free_kit.archive(data)
    game.save(work.parent/"ladle-source.zip",buf)
    game.commit(job,source_ready=True,source_sha256=hashlib.sha256(buf).hexdigest())


def search(sim,job,stop,auth):
    session = game.free_codex.Session()
    try:
        info = session.open()
        game.require((info["model"],info["account"]["id"]) == auth[:2],
                     "Codex 账号或模型变更，请重新连接。","Reconnect the selected Codex account and model.")
    finally:
        session.close()
    directory = game.folder(job["id"])
    work = directory/"practice"
    prepare(work)
    game.check_stop(stop)
    game.commit(job,cli_version=session.version,status="thinking",practice_count=0)
    game.check_stop(stop)
    proc = launch(work,auth[0],stop)
    deadline = time.monotonic()+DURATION
    proven = {}
    index = 1
    offset = 0

    def milestone(path):
        try:
            raw = json.loads(read_entry(path))
            if not isinstance(raw,dict): return None
            q = game.validate_policy(sim,raw.get("policy"))
        except (OSError,ValueError,RecursionError):
            return None
        key = hashlib.sha256(game.binary(game.policy(q))).hexdigest()
        if key in proven:
            return key
        n = len(job["history"])+1
        if n>99:
            return None
        item = dict(id=f"r{n}-1",params=None,status="testing",axis=[1,0,0],
                    reason="",reason_en="",policy_sha256=key)
        for name,limit in (("note",100),("note_en",160)):
            value = raw.get(name)
            item[name] = "".join(x for x in value[:limit] if x.isprintable()) if isinstance(value,str) else ""
        game.commit(job,status="testing",round=n)
        game.run_candidate(sim,job,item,q,game.PRACTICE,stop)
        game.save(directory/(item["id"]+".json"),dict(policy=game.policy(q),note=item["note"],note_en=item["note_en"]))
        proven[key]=(item,q)
        best = max(proven.values(),key=lambda pair:game.order(pair[0]))[0]
        block = dict(round=n,best=item["id"],candidates=[item])
        game.commit(job,history=job["history"]+[block],best=best["id"],status="thinking")
        return key

    try:
        while True:
            game.check_stop(stop)
            if time.monotonic()>deadline and proc.poll() is None:
                stop_process(proc)
            done = proc.poll() is not None
            trace = work/"practice.jsonl"
            if trace.exists():
                # Count completed practice records without parsing or executing their contents.
                fd = os.open(trace,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd,"rb") as f:
                    if stat.S_ISREG(os.fstat(fd).st_mode):
                        f.seek(offset)
                        part = f.read(4*1024*1024)
                        offset += len(part)
                        if part:
                            game.commit(job,practice_count=job["practice_count"]+part.count(b"\n"))
            while index<=98 and (work/f"step-{index:02d}.json").exists():
                milestone(work/f"step-{index:02d}.json")
                index += 1
            if done: break
            stop.wait(1)
    finally:
        stop_process(proc)
    game.check_stop(stop)
    selected = milestone(work/"selected.json")
    game.require(proven,"Codex 未留下有效动作，请重试或下载练习包。",
                 "No valid motion was saved. Retry or download the practice kit.")
    item,q = proven[selected] if selected else max(proven.values(),key=lambda pair:game.order(pair[0]))
    game.commit(job,best=item["id"],selection="agent" if selected else "practice",
                exit_code=proc.returncode,round=len(job["history"]))
    source(work,job,q)
    game.check_stop(stop)
    game.freeze(job,q)
