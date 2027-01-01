"""Opt-in local Codex practice on the existing object and CyberHand judges.

The web client selects a task and a budget, never a program, prompt or score.
Only a second explicit action can publish a stored round to a local board.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from . import bench_decisions as decisions, experiment_names, handboard as hb, object_trial
from .agent_bridge import web as guard
from .agent_bridge.adapters.codex import AdapterError
from .paths import HOME

ROOT = HOME / "bench-codex"
RUNNING = {}
LOCK = threading.RLock()
PROBES = {}
RENDERING = set()
RENDER_QUEUE = threading.BoundedSemaphore(1)
ID = re.compile(r"bc-[0-9a-f]{16}")
BUSY = {"connecting", "thinking", "testing", "stopping", "submitting"}
LOG = logging.getLogger(__name__)


class Problem(ValueError):
    def __init__(self, zh, en, status=400):
        self.zh, self.en, self.status = zh, en, status
        super().__init__(en)


def check(flag, zh="参数无效，请重新选择。", en="Invalid request. Check the selection."):
    if not flag:
        raise Problem(zh, en)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def scope(kind, task):
    check(type(task) is str and ((kind=="object" and task in object_trial.OBJECTS)
                                or (kind=="hand" and task in hb.TASKS)))
    return kind, task


def ready(kind, task, seed=None):
    if kind == "hand":
        ok, zh, en = hb.readiness(hb.config(), task)
        check(ok, zh, en)
    else:
        attrs, issue = object_trial._options(task)
        if issue:
            raise Problem(*object_trial.library.REASONS[issue], status=409)
        if seed is not None:
            decisions.grasp(seed, {"allowed_pairs_per_grasp_mm":{a["id"]:a["pairs"] for a in attrs}}, [])


def failure(exc, phase):
    if isinstance(exc, Problem):
        return exc
    if isinstance(exc, AdapterError):
        if exc.code in ("not_logged_in","account_changed"):
            return Problem("请登录本机 Codex 后重试。", "Sign in to local Codex and retry.", 409)
        if exc.code == "timeout":
            return Problem("Codex 响应超时，已保留完成的轮次。","Codex timed out. Completed rounds are saved.", 504)
        return Problem("Codex 未返回可用的方案，请检查连接后重试。","Codex could not supply a proposal. Check the connection and retry.", 502)
    if phase == "connecting":
        return Problem("请检查本机 Codex 是否已安装、登录且版本兼容。","Check the local Codex installation, login and version.", 503)
    if phase == "thinking":
        return Problem("这轮方案无效或与前一轮重复。","Invalid or repeated proposal.", 422)
    return Problem("评测中断，已完成的记录仍可查看。","The evaluator stopped. Completed results are still available.", 503)


def probe(mark, kind, task):
    session = None
    try:
        ready(kind, task)
        session = decisions.Session(kind, task)
        info = session.open()
        with LOCK:
            PROBES[mark,kind,task] = (info["model"], info["account"]["id"])
        return dict(ready=True, model=info["model"], version=session.version)
    except Exception as exc:
        msg = failure(exc, "connecting")
        return dict(ready=False, reason=msg.zh, reason_en=msg.en)
    finally:
        if session:
            session.close()


def folder(jid):
    check(type(jid) is str and ID.fullmatch(jid))
    path = ROOT / jid
    check(not path.is_symlink())
    return path


def update(job, **changes):
    with LOCK:
        job.update(changes, updated=utc())
        path = folder(job["id"])/"job.json"
        tmp = path.with_suffix(".new")
        tmp.write_text(json.dumps(job,ensure_ascii=False,allow_nan=False),encoding="utf8")
        os.replace(tmp,path)
    if "results" in changes or changes.get("status") in ("done","stopped","error"):
        from . import experiment_records
        experiment_records.refresh()


def read(jid):
    path = folder(jid)/"job.json"
    if not path.is_file() or path.is_symlink():
        raise Problem("找不到该次试做。","Practice session not found.",404)
    job = hb.load(path)
    check(job["id"] == jid)
    with LOCK:
        if job["status"] in BUSY and jid not in RUNNING:
            job["status"] = "stopped"
    return job


def present(job):
    if not job:
        return None
    job = copy.deepcopy(job)
    if job["kind"]=="hand":
        for result in job["results"]:
            number = result["round"]
            video = folder(job["id"])/f"replay_{number}.mp4"
            if video.is_file():
                result["replay"] = replay_url(job, number)
            elif (job["id"], number) in RENDERING:
                result["rendering"] = True
    if job["kind"] == "object" and job.get("results"):
        if (folder(job["id"]) / "motion-1.json").is_file():
            job["has_review"] = True
    sub = job.get("submission")
    if sub and job["kind"]=="object":
        listed=object_trial._board(job["task"])
        sub["entries"]=len(listed)
        current=next((r for r in listed if r["run"]==sub["run"]),None)
        if current:
            sub["rank"]=current["rank"]
    if sub and job["kind"]=="hand":
        summary = hb.board(job["task"])
        for row in summary["rows"]+summary["recent"]:
            if row["report"] == "/api/handbench/report?run="+sub["run"]:
                sub.update(status=row.get("status","complete"),rank=row.get("rank"),score=row.get("score"))
                break
    return job


def find(kind, task, jid=None):
    if jid is not None:
        job = read(jid)
        check((kind,task)==(job["kind"],job["task"]))
        if kind == "object":
            check(job.get("object_version") == object_trial._version(task),
                  "旧模型的记录无法用于当前测试。", "The evaluator or model changed. Retest this grasp.")
        return job
    for f in sorted(ROOT.glob("bc-*/job.json"), key=lambda p:p.stat().st_mtime_ns, reverse=True):
        if not ID.fullmatch(f.parent.name) or f.is_symlink():
            continue
        job = read(f.parent.name)
        if (job["kind"],job["task"])==(kind,task):
            if kind == "object" and job.get("object_version") != object_trial._version(task):
                continue
            return job
    return None


def selected(job, number):
    check(type(number) is int and 1<=number<=len(job["results"]))
    result = job["results"][number-1]
    check(number==result["round"])
    return result


def snapshot(job, result):
    path = folder(job["id"])/("policy_%d.py"%result["round"])
    check(path.is_file() and not path.is_symlink()
          and hashlib.sha256(path.read_bytes()).hexdigest()==result["policy_sha256"],
          "策略快照已丢失或变更。","The policy snapshot is missing or has changed.")
    return path


def replay_url(job, number, index=None):
    query = f"kind={job['kind']}&task={job['task']}&id={job['id']}&round={number}"
    if index is not None:
        query += f"&index={index}"
    return "/api/bench-codex/replay?" + query


def render(dest, tool, args):
    """Keep the OpenGL context and all encoding off the scoring process."""
    with RENDER_QUEUE:
        if dest.is_file():
            return
        tmp = dest.with_suffix(".part.mp4")
        try:
            cmd=[sys.executable, "-B", str(hb.CLI.with_name(tool)), *args, "--output", str(tmp)]
            with (dest.parent / "render.log").open("ab") as log:
                subprocess.run(cmd, check=True, timeout=240, stdout=log, stderr=log,
                               stdin=subprocess.DEVNULL, env=dict(os.environ,CYBERSTUDIO_HOME=str(HOME)))
            if tmp.stat().st_size:
                tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)


def render_hand(jid, number, poses):
    key = (jid,number)
    def generate():
        try:
            render(folder(jid)/f"replay_{number}.mp4", "hand_replay.py",
                   ["--input",str(poses),"--home",str(HOME)])
        except (OSError,subprocess.SubprocessError) as exc:
            LOG.warning("Practice video unavailable: %s",exc)
        finally:
            RENDERING.discard(key)
    RENDERING.add(key)
    threading.Thread(target=generate,daemon=True,name="hand-replay").start()


def render_object(jid, number, index):
    job=read(jid)
    check(job["kind"]=="object" and type(index) is int and 0<=index<20)
    r=selected(job,number)
    object_trial._read(job["task"], r["run"])
    try:
        render(folder(jid)/f"grip_{number}_{index}.mp4", "object_replay.py",
               ["--object",job["task"],"--run",r["run"],"--index",str(index)])
    except (OSError,subprocess.SubprocessError):
        raise Problem("本机无法复现该次画面，测量记录仍可查看。",
                      "Replay unavailable. The original measurements are still available.",503)
    return replay_url(job,number,index)


def measure_object(job, candidate):
    task = job["task"]
    track = {}
    data = object_trial.handle({},dict(action="score",object=task,**candidate),recording=track)
    if track:
        track["run"] = data["result"]["run"]
        try:
            object_trial._write(folder(job["id"])/f"motion-{job['round']}.json", track)
        except OSError:
            LOG.warning("Unable to save the optional grip replay")
    result = experiment_names.decorate_objects(data)["result"]
    score = result["score"]
    starts = object_trial.spec.SCORE_STARTS_MM
    grid = [dict(held=x["held"], clean=x["clean"], friction=x["pad_friction"],
                 start=i%len(starts)+1) for i,x in enumerate(result["trials"])]
    return dict(candidate, run=result["run"], experiment_name=result.get("experiment_name"),
                held=score["held"], clean=score["clean"], trials=score["trials"], grid=grid,
                outcomes=score["stages"], by_friction=score["by_friction"], seconds=round(result["seconds"],2))


def practice_hand(job, cfg, case, context, proposal, cancel):
    import fcntl
    from . import hand_runner as hr
    task, n = job["task"],job["round"]
    data, digest = proposal
    path = folder(job["id"])/("policy_%d.py"%n)
    path.write_bytes(data)
    path.chmod(0o444)
    args = SimpleNamespace(action="try",task=task,policy=path,name=job["name"],case=case)
    run,state = hr.record_start(cfg, args)
    state.update(codex_job=job["id"], codex_round=n, model=job["model"])
    progress = dict(tick=0,budget=context["ticks"],trace=[])
    poses = []
    update(job,progress=copy.deepcopy(progress))
    last = [0.0]
    def observe(obs):
        t = obs["time_s"]
        if progress["trace"] and t < progress["trace"][-1]["t"] + 0.085:
            return
        force = obs["previous_normal_N"]
        half = len(force)//2
        poses.append({"t":t,"qpos":obs["qpos"]})
        progress["trace"].append(dict(t=round(t,4),left=round(sum(force[:half]),4),right=round(sum(force[half:]),4)))
        progress["tick"] = obs["tick"]
        if time.monotonic()-last[0] >= .5 and not cancel.is_set():
            last[0] = time.monotonic()
            update(job,progress=copy.deepcopy(progress))
    started = time.monotonic()
    with (run/"running.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        hr.execute(cfg,run,state,[case],observe=observe,cancel=cancel)
    r = hb.load(run/"reports"/(case+".json"))
    if poses:
        pose_file = folder(job["id"])/f"poses_{n}.json"
        hr.save(pose_file,dict(task=task,episode=case,frames=poses))
        if shutil.which("ffmpeg") and hb.CLI.with_name("hand_replay.py").is_file():
            render_hand(job["id"], n, pose_file)
    labels = hb.load(Path(cfg["evaluation"])/"feedback.json")
    feedback = {**labels["common"],**labels[task]}
    failures = [feedback.get(code,{"zh":"未通过任务检查","en":"Task check failed"})
                for code in r["failed"] if code!="complete" or len(r["failed"])==1]
    info = state["views"][task]
    return dict(run=run.name, policy_sha256=digest, passed=sum(r["gates"].values()),total=len(r["gates"]),
                identical=bool(info["identical"]),success=r["success"],failed=r["failed"],
                failures=failures, metrics=r["metrics"], gates=r["gates"], ticks=r["ticks"],budget=r["budget"],
                episode_id=case,seconds=round(time.monotonic()-started,2),trace=progress["trace"])


def solve(job, account, cancel):
    session = None
    kind, task = job["kind"], job["task"]
    try:
        session = decisions.Session(kind,task)
        info = session.open()
        check((info["model"],info["account"]["id"]) == (job["model"],account),
              "Codex 账号或模型已切换，请重新授权。","The model or account changed. Review access again.")
        update(job,version=session.version)
        if kind=="hand":
            from . import hand_runner as hr
            cfg=hb.config()
            hr.verify_release(Path(cfg["evaluation"]), task)
            case, context=decisions.hand_context(cfg,task)
            update(job,episode_id=case,image=cfg["image"],revision=hb.VERSION)
        else:
            context=decisions.object_context(task,job["seed"])
        for r in range(1,job["rounds"]+1):
            if cancel.is_set():
                break
            update(job,status="thinking",round=r,progress=None)
            question = decisions.hand_question if kind=="hand" else decisions.object_question
            answer,cost=session.decide(question(context,job["results"]),stop=cancel.is_set,timeout=180)
            if cancel.is_set():
                break
            if kind=="hand":
                proposal=decisions.policy(answer,job["results"])
            else:
                proposal=decisions.grasp(answer,context,job["results"])
            update(job,status="testing")
            if kind=="hand":
                result=practice_hand(job,cfg,case,context,proposal,cancel)
            else:
                result=measure_object(job,proposal)
            result.update(round=r,model_seconds=cost["seconds"])
            update(job,results=job["results"]+[result],progress=None)
        update(job,status="stopped" if cancel.is_set() else "done")
    except (Exception, KeyboardInterrupt) as exc:
        if cancel.is_set() or isinstance(exc,KeyboardInterrupt):
            update(job,status="stopped")
        else:
            err=failure(exc,job["status"])
            LOG.warning("Practice %s %s failed (%s): %s",kind,task,job["status"],str(exc)[:160])
            update(job,status="stopped" if job.get("results") else "error",error=err.zh,error_en=err.en)
    finally:
        if session:
            session.close()
        with LOCK:
            RUNNING.pop(job["id"],None)



def start(mark, payload):
    kind,task=scope(payload.get("kind"),payload.get("task"))
    keys={"action","kind","task","name","model","rounds","consent"}
    check(set(payload)==(keys|{"seed"} if kind=="object" else keys))
    check(payload["consent"]=="one-session","请先确认本轮授权。","Grant one practice session first.")
    name=payload["name"]
    check(isinstance(name,str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}",name),
          "请用字母或数字开头，最多 32 个英文字符、数字、下划线或短横线。",
          "Use up to 32 letters, digits, underscores or hyphens. Start with a letter or digit.")
    rounds=payload["rounds"]
    check(type(rounds) is int and 1<=rounds<=3)
    seed=payload.get("seed")
    if kind=="object":
        decisions.grasp(seed, {"allowed_pairs_per_grasp_mm":{
            a["id"]:[list(p) for p in object_trial.SETTINGS] for a in object_trial.spec.ATTRIBUTES}},[])
    ready(kind,task,seed)
    with LOCK:
        if RUNNING:
            raise Problem("已有 Codex 试做在进行。","A practice session is in progress.",409)
        auth=PROBES.get((mark,kind,task))
        check(auth and auth[0]==payload["model"],"请重新检查本机 Codex。","Check local Codex again.")
        PROBES.pop((mark,kind,task))
        jid="bc-"+secrets.token_hex(8)
        folder(jid).mkdir(mode=0o700,parents=True)
        job=dict(id=jid,kind=kind,task=task,name=name,model=auth[0],rounds=rounds,round=1,
                 seed=seed,created=utc(),status="connecting",results=[],submission=None,evidence="sim")
        if kind == "object":
            job.update(hand=object_trial.HAND, object_version=object_trial._version(task))
        update(job)
        cancel=threading.Event()
        RUNNING[jid]=cancel
        threading.Thread(target=solve,args=(job,auth[1],cancel),daemon=True,name="bench-"+task).start()
        return copy.deepcopy(job)


def stop(jid):
    with LOCK:
        job=read(jid)
        if jid in RUNNING and job["status"] in BUSY:
            RUNNING[jid].set()
            update(job,status="stopping")
        return job


def submit(jid, number):
    with LOCK:
        job=read(jid)
        row=selected(job,number)
        check(not job["submission"] and job["status"] in ("stopped","done"),
              "请选择尚未提交的已完成试做。","Select a completed practice that has not been submitted.")
        kind,task=scope(job["kind"],job["task"])
        ready(kind,task)
        if kind=="object":
            response=object_trial.handle({},dict(action="enter",object=task,run=row["run"],author=job["name"]))
            entry=response["entry"]
            sub=dict(status="complete",round=number,rank=entry["rank"],run=entry["run"],
                     score=entry["held"],added=response["added"])
        else:
            from . import hand_runner as hr
            cfg=hb.config()
            check(job["image"]==cfg["image"] and job["revision"]==cfg["revision"],
                  "评测环境已更新，请重新试做。","The evaluator changed. Try again first.")
            args=SimpleNamespace(action="enter",task=task,name=job["name"],policy=snapshot(job,row))
            run,state=hr.record_start(cfg,args)
            check(state["policy_sha256"]==row["policy_sha256"])
            state.update(codex_job=jid,codex_round=number,model=job["model"])
            spec=next(x for x in hb.load(Path(cfg["evaluation"])/"cases/catalog.json") if x["task_id"]==task)
            hr.detach(HOME, run, state, [x["episode_id"] for x in spec["cases"]])
            sub=dict(round=number,status="running",run=run.name)
        update(job,submission=sub,status="done")
        return job


def api(handler,path,qs,payload=None):
    """Only same-origin local workspaces can read trials, spend a model turn or enter a board."""
    send=handler._send_json
    addr=handler.client_address[0]
    headers=handler.headers
    try:
        guard.reader(addr,headers)
        if handler.command=="POST":
            mark=guard.writer(addr,headers)
            check(path=="/api/bench-codex" and not qs and type(payload) is dict
                  and headers.get_content_type()=="application/json")
            action=payload.get("action")
            if action=="start":
                return send({"job":start(mark,payload)})
            if action=="stop" and set(payload)=={"action","id"}:
                return send({"job":present(stop(payload["id"]))})
            if action=="replay" and set(payload)=={"action","id","round","index"}:
                return send({"url":render_object(payload["id"],payload["round"],payload["index"])})
            if action=="submit" and set(payload)=={"action","id","round"}:
                return send({"job":present(submit(payload["id"],payload["round"]))})
            raise Problem("不支持的操作。","Unsupported action.")
        check(all(len(values)==1 for values in qs.values()))
        query={key:values[0] for key,values in qs.items()}
        kind,task=scope(query.get("kind"),query.get("task"))
        if path=="/api/bench-codex" and "review" in query:
            from .object_motion import read_review
            check(kind=="object" and set(query)=={"kind","task","id","review"} and query["review"]=="1")
            job=find(kind,task,query["id"])
            return send(read_review(job,folder(job["id"])))
        if path=="/api/bench-codex/replay":
            keys={"kind","task","id","round"}
            check(set(query)==(keys if kind=="hand" else keys|{"index"}))
            check(query["round"] in ("1","2","3"))
            job=find(kind,task,query["id"])
            n=int(query["round"])
            selected(job,n)
            filename=f"replay_{n}.mp4"
            if kind=="object":
                check(re.fullmatch(r"[0-9]|1[0-9]",query["index"]))
                filename=f"grip_{n}_{query['index']}.mp4"
            video=folder(job["id"])/filename
            check(not video.is_symlink())
            return handler._serve_file(video)
        if path=="/api/bench-codex/policy":
            check(set(query)=={"kind","task","id","round"} and kind=="hand" and query["round"] in ("1","2","3"))
            job=find(kind,task,query["id"])
            src=snapshot(job,selected(job,int(query["round"]))).read_bytes()
            handler.send_response(200)
            handler.send_header("Content-Type","application/octet-stream")
            handler.send_header("X-Content-Type-Options","nosniff")
            handler.send_header("Content-Disposition",'attachment; filename="%s_round%s.py"'%(task,query["round"]))
            handler.send_header("Content-Length",str(len(src)))
            handler.send_header("Cache-Control","no-store")
            handler.end_headers()
            handler.wfile.write(src)
            return
        check(not set(query)-{"kind","task","id","check"})
        mark=guard.mark_of(headers.get("Cookie"))
        extra={}
        if not mark:
            cookie=guard.new_mark()
            mark=cookie["mark"]
            extra["Set-Cookie"]=cookie["header"]
        info=probe(mark,kind,task) if query.get("check")=="1" else {}
        return send(dict(info,header=guard.HEADER,token=guard.token(mark),job=present(find(kind,task,query.get("id")))),headers=extra)
    except Problem as exc:
        return send({"error":exc.zh,"error_en":exc.en},status=exc.status)
    except guard.Denied as exc:
        return send({"error":"请在当前本机网页内重新操作。","error_en":exc.say},status=exc.status)
    except (ValueError,TypeError,KeyError):
        return send({"error":"请检查任务和参数。","error_en":"Check the selected task and parameters."},status=400)
    except Exception:
        LOG.exception("Cannot complete benchmark request")
        return send({"error":"未完成请求，请检查本机评测环境。","error_en":"Check the local evaluation service."},status=503)
