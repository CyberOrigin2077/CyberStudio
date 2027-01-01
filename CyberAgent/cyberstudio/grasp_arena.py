"""Program submissions for the local Wuji library. Only bounded targets reach MuJoCo."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import re
import secrets
import threading
import time
from functools import lru_cache
from pathlib import Path

from . import free_grasp as old
from .attributes import library, spec
from .paths import HOME
from .free_grasp import Problem, binary, clock, require, save

ROOT = HOME / "grasp-arena"
PACKAGE = Path(__file__).parent
RUN_ID = re.compile(r"[a-f0-9]{16}")
WORK_ID = re.compile(r"(?:baseline|reference|[a-f0-9]{16})")
MASS = (.6, .8, 1.2, 1.4, 1.6)
GRID = tuple((mu, pos, 1.) for mu in spec.PAD_FRICTION for pos in spec.SCORE_STARTS_MM)
STRESS = tuple((mu, pos, MASS[i]) for mu in spec.PAD_FRICTION
               for i,pos in enumerate(spec.SCORE_STARTS_MM))
TRANSFER = tuple(GRID[6*i] for i in range(4))
PRACTICE = tuple((mu, pos, 1.) for mu in spec.PAD_FRICTION for pos in old.PRACTICE)
LOCK = threading.RLock()
CPU = threading.Lock()
ACTIVE = {}
GRANTS = {}
LOG = logging.getLogger(__name__)
SUMMARY = ("id","name","object","bytes","kind","parent","parent_name","score","robust",
           "coverage","created","job_id","digest","verified","evidence")


@lru_cache(maxsize=1)
def roster():
    from .arena_sim import objects
    return {row["slug"]:row for row in objects()}


@lru_cache(maxsize=1)
def edition():
    # Any change in the hand, solver, object set or scored conditions creates a different league.
    inputs = ["grasp-arena-v1",old.version(),GRID,STRESS,TRANSFER,
              [(s,library.digest(s)) for s in roster()],
              digest((PACKAGE/"arena_sim.py").read_bytes())]
    return digest(binary(inputs))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_slug(slug):
    require(type(slug) is str and slug in roster(), "请选择可参赛的物体。","Select an eligible object.",404)
    return slug


def root():
    return ROOT/edition()


def work_dir(slug,wid):
    check_slug(slug)
    require(type(wid) is str and WORK_ID.fullmatch(wid))
    d = root()/slug/wid
    require(not d.is_symlink())
    return d


def job_dir(jid):
    require(type(jid) is str and RUN_ID.fullmatch(jid))
    d = root()/"runs"/jid
    require(not d.is_symlink())
    return d


def slim(row):
    return {k:row.get(k) for k in SUMMARY}


def read_work(slug,wid):
    row = old.read(work_dir(slug,wid)/"work.json")
    require(row["id"]==wid and row["object"]==slug and row["edition"]==edition()
            and row["digest"]==digest(row["source"].encode()),
            "作品记录不完整。","The entry is incomplete.",409)
    return row


def store(row, motions):
    d = work_dir(row["object"],row["id"])
    for key,data in motions.items():
        save(d/(key+".bin"),data)
    save(d/"work.json",row)


def motion(slug,wid,stress=False):
    row = read_work(slug,wid)
    tag = "robust" if stress else "normal"
    path = work_dir(slug,wid)/(tag+".bin")
    require(not path.is_symlink() and path.is_file() and path.stat().st_size==20*101*33*4
            and row["clips"].get(tag)==digest(path.read_bytes()),
            "未找到这组回放。","No replay for this set.",404)
    return path


def new_row(slug,name,source,kind,parent=None,wid=None,job_id=None):
    raw = source.encode("utf-8")
    require(0<len(raw)<=32768,"程序上限为 32 KiB。","Programs must fit in 32 KiB.")
    return dict(id=wid or secrets.token_hex(8),edition=edition(),object=check_slug(slug),name=name,
                kind=kind,created=clock(),evidence="sim",bytes=len(raw),source=source,digest=digest(raw),
                parent=parent["id"] if parent else None,parent_name=parent["name"] if parent else None,
                job_id=job_id,score=None,robust=None,coverage=None,verified=False,clips={})


def program(sim,source):
    from .arena_runner import run_policy, RunnerError
    from .free_sim import Invalid
    try:
        return sim.validate(run_policy(source,sim.observe()))
    except RunnerError as exc:
        raise Problem(exc.zh,exc.en,503 if exc.kind in ("sandbox","busy") else 400) from None
    except Invalid as exc:
        raise Problem(exc.zh.replace("水勺","物体"),exc.en.replace("ladle","object")) from None


def simulate(sim,q,conditions,progress=None):
    records = []
    buf = bytearray(20*101*33*4)
    for i,(mu,pos,mass) in enumerate(conditions):
        row,poses = sim.trial(q,mu,pos,mass=mass)
        if poses.shape!=(101,33) or poses.nbytes!=101*33*4:
            raise RuntimeError("Invalid trial motion")
        records.append(dict(row,mass=mass))
        buf[i*poses.nbytes:(i+1)*poses.nbytes] = poses.tobytes()
        if progress: progress(i+1)
    return records,bytes(buf)


def performance(sim,q,row,sets,progress=None):
    motions={}
    row.update(obs=sim.observe(),axis=sim.axis,base=sim.base,targets_sha=digest(q.astype("<f8").tobytes()))
    for name,cases in sets:
        def advance(i):
            if progress: progress(name,i,len(cases))
        if progress: advance(0)
        ts,buf=simulate(sim,q,cases,advance)
        normal=name=="score"
        row["trials" if normal else "robust_trials"]=ts
        row[name]=old.summary(ts)
        key="normal" if normal else "robust"
        motions[key]=buf
        row["clips"][key]=digest(buf)
    return motions


def _coverage_path(signature,target,replay):
    check_slug(target)
    for value in (signature,replay):
        require(isinstance(value,str) and re.fullmatch("[a-f0-9]{64}",value),
                "这次评测还没有回放。","This evaluation has no saved replay.",404)
    folder=root()/"coverage"/signature/target
    require(not folder.is_symlink() and not folder.parent.is_symlink())
    return folder/replay


def coverage_result(row,target):
    """Only read the exact version and trial set recorded by the work. Never run code on GET."""
    check_slug(target)
    require(row["edition"]==edition() and row["digest"]==digest(row["source"].encode()))
    summary=next((r for r in (row.get("coverage") or {}).get("rows",[]) if r["object"]==target),None)
    require(summary is not None,"这份作品没有该物体的评测。","This object was not tested.",404)
    require(not summary.get("invalid"),"程序没有生成有效动作，未开始抓取。",
            "No valid motion was produced. The grasp did not start.",422)
    replay=summary.get("replay")
    path=_coverage_path(row["digest"],target,replay)
    result=old.read(path.with_suffix(".json"))
    require(digest(binary(result))==replay and result["edition"]==edition()
            and result["digest"]==row["digest"] and result["object"]==target
            and result["held"]==summary["held"]==sum(t["held"] for t in result["trials"])
            and len(result["trials"])==summary["trials"]==len(TRANSFER),
            "回放与成绩不一致。","Replay and score do not match.",409)
    return result


def coverage_motion(row,target):
    result=coverage_result(row,target)
    path=_coverage_path(row["digest"],target,digest(binary(result))).with_suffix(".bin")
    require(not path.is_symlink() and path.is_file() and path.stat().st_size==len(TRANSFER)*101*33*4
            and digest(path.read_bytes())==result["motion_sha256"],
            "回放文件不完整。","Incomplete replay.",404)
    return path


def coverage(source,progress=None):
    """A fixed roster and denominator. A rejected plan on another object fails its four cases."""
    from .arena_sim import ArenaSim
    rows=[]
    signature=digest(source.encode("utf-8"))
    for slug in roster():
        if progress: progress("coverage",len(rows),len(roster()))
        sim=ArenaSim(slug)
        try:
            q=program(sim,source)
        except Problem as exc:
            if exc.status==503: raise
            rows.append(dict(object=slug,held=0,trials=len(TRANSFER),invalid=True))
            continue
        trials,buf=simulate(sim,q,TRANSFER)
        buf=buf[:len(trials)*101*33*4]
        held=sum(t["held"] for t in trials)
        record=dict(object=slug,edition=edition(),digest=signature,base=sim.base,axis=sim.axis,
                    held=held,trials=trials,targets_sha=digest(q.astype("<f8").tobytes()),
                    motion_sha256=digest(buf))
        replay=digest(binary(record))
        path=_coverage_path(signature,slug,replay)
        save(path.with_suffix(".bin"),buf)
        save(path.with_suffix(".json"),record)
        rows.append(dict(object=slug,held=held,trials=len(trials),replay=replay))
    if progress: progress("coverage",len(rows),len(roster()))
    return dict(rows=rows,objects=len(rows),cleared=sum(r["held"]>=3 for r in rows),
                trials=len(rows)*len(TRANSFER),held=sum(r["held"] for r in rows))


def builtin(slug,kind="baseline",rebuild=False):
    """Generate deterministic, non-user examples on install. No agent calls."""
    from .arena_sim import ArenaSim
    require(kind=="baseline" or kind=="reference" and slug=="ladle")
    file="arena_baseline.py" if kind=="baseline" else "arena_ladle.py"
    source=(PACKAGE/file).read_text()
    path=work_dir(slug,kind)/"work.json"
    if not rebuild and path.exists():
        current=read_work(slug,kind)
        if current["source"]==source:
            return current
    row=new_row(slug,"Baseline" if kind=="baseline" else "Codex · 14",source,kind,wid=kind)
    sim=ArenaSim(slug)
    q=program(sim,source)
    motions=performance(sim,q,row,[("score",GRID),("robust",STRESS)])
    row["verified"]=True
    store(row,motions)
    return row


def prepare():
    # No launch-on-read for user programs. Prepare once for the installed asset set.
    for slug in ["ladle"]+[s for s in roster() if s!="ladle"]:
        for kind in (("baseline","reference") if slug=="ladle" else ("baseline",)):
            example=builtin(slug,kind)
            print(slug,kind,example["bytes"],example["score"]["held"],example["robust"]["held"],flush=True)
    for kind in ("baseline","reference"):
        first=read_work("ladle",kind)
        result=first.get("coverage")
        if not result or any(not (r.get("replay") or r.get("invalid")) for r in result["rows"]):
            result=coverage(first["source"])
        print(kind,result["cleared"],result["held"],flush=True)
        for slug in (roster() if kind=="baseline" else ["ladle"]):
            item=read_work(slug,kind)
            if item["digest"]==first["digest"]:
                item["coverage"]=result
                store(item,{})


def state(slug,wid=None):
    check_slug(slug)
    if not (work_dir(slug,"baseline")/"work.json").exists():
        # Fresh checkout: only the trusted example, once. No leaderboard writes.
        with CPU: builtin(slug)
    if slug=="ladle" and not (work_dir(slug,"reference")/"work.json").exists():
        with CPU: builtin(slug,"reference")
    row=read_work(slug,wid or "baseline")
    all_rows=[]
    for path in root().glob("*/*/work.json"):
        obj=path.parent.parent.name
        key=path.parent.name
        if obj not in roster() or not WORK_ID.fullmatch(key):continue
        try:
            r=read_work(obj,key)
        except (OSError,ValueError):
            continue
        if r["kind"]!="step":
            all_rows.append(slim(r))
    all_rows.sort(key=lambda r:r["created"],reverse=True)
    works=[r for r in all_rows if r["object"]==slug]
    ranked=[r for r in all_rows if r["kind"] in ("entry","reference") and r["verified"]]
    general={}
    for r in ranked:
        if r.get("coverage"): general.setdefault(r["digest"],r)
    with LOCK:
        active=next(iter(ACTIVE),None)
    return dict(objects=list(roster().values()),object=roster()[slug],work=row,obs=row["obs"],
                works=works,board=[r for r in ranked if r["object"]==slug],
                global_board=list(general.values()),job=get_job(active) if active else None)


def play(payload):
    from .arena_sim import ArenaSim
    require(CPU.acquire(blocking=False),"正在评测，稍后再试抓。","A test is running. Try again shortly.",409)
    try:
        sim=ArenaSim(payload["object"])
        q=program(sim,payload["source"])
        rows,buf=simulate(sim,q,[(payload["mu"],(payload["x"],payload["y"]),payload["mass"])])
        return dict(trial=rows[0],motion=base64.b64encode(buf).decode("ascii"),base=sim.base,axis=sim.axis)
    finally:
        CPU.release()



def update(job,**changes):
    with LOCK:
        job.update(changes,updated=clock())
        save(job_dir(job["id"])/"job.json",job)


def get_job(jid):
    with LOCK:
        job=old.read(job_dir(jid)/"job.json")
        if jid not in ACTIVE and job["status"] in ("testing","thinking"):
            job["status"]="stopped"
        return job


def probe(mark):
    session=None
    try:
        old.check_engine()
        session=old.free_codex.Session()
        info=session.open()
        if session.version!="0.179.0":
            return dict(ready=False)
        with LOCK:
            now=time.monotonic()
            for k,x in list(GRANTS.items()):
                if now-x[-1]>900:GRANTS.pop(k,None)
            GRANTS[mark]=(info["model"],info["account"]["id"],now)
        return dict(ready=True,model=info["model"])
    except Exception:
        return dict(ready=False)
    finally:
        if session:session.close()


def matching(slug,signature):
    for path in (root()/slug).glob("*/work.json"):
        if not WORK_ID.fullmatch(path.parent.name): continue
        row=read_work(slug,path.parent.name)
        if row["kind"] in ("entry","reference","baseline") and row["digest"]==signature:
            return row
    return None


def evaluate(job,source,parent,stop,original=None):
    """Rebuild from the submitted program in a new process on every publication."""
    from .arena_sim import ArenaSim
    slug=job["object"]
    def progress(stage,i,n):
        old.check_stop(stop)
        update(job,status="testing",stage="verify" if original else stage,done=i,total=n,
               verify_stage=stage if original else None)

    progress("score",0,20)
    sim=ArenaSim(slug)
    row=new_row(slug,job["name"],source,"draft",parent,job_id=job["id"])
    q=program(sim,source)
    motions=performance(sim,q,row,[("score",GRID),("robust",STRESS)],progress)
    if job["all"]:
        row["coverage"]=coverage(source,progress)
    with LOCK:
        old.check_stop(stop)
        if original:
            require(all(row[k]==original[k] for k in ("digest","targets_sha","trials","robust_trials",
                                                      "score","robust","coverage","clips")),
                    "复测不一致，请检查程序是否每次返回相同的动作。",
                    "The rerun differed. Return the same motion for the same input.",409)
            duplicate=matching(slug,row["digest"])
            if duplicate:
                # A resubmission may add a transfer score, never replace the author's identity.
                if not duplicate.get("coverage") and row.get("coverage"):
                    duplicate["coverage"]=row["coverage"]
                    store(duplicate,{})
                return duplicate["id"]
            row=original
            row.update(kind="entry",verified=True,published=clock())
        store(row,motions)
        return row["id"]


def run(job,stop,payload,grant):
    try:
        original=None
        if job["action"]=="publish":
            original=read_work(job["object"],payload["id"])
            source=original["source"]
            parent_id=original["parent"]
        else:
            source=payload.get("source")
            parent_id=payload.get("parent")
        parent=read_work(job["object"],parent_id) if parent_id else None
        if job["action"]=="codex":
            from . import arena_coding
            source=arena_coding.explore(job,parent,stop,grant)
        old.check_stop(stop)
        with CPU:
            wid=evaluate(job,source,parent,stop,original)
        update(job,status="done",work_id=wid)
    except Exception as exc:
        if stop.is_set():
            update(job,status="stopped")
        else:
            if not isinstance(exc,Problem):
                LOG.exception("Grasp program run interrupted")
                exc=Problem("本次运行中断，请重试。","Run interrupted. Please retry.")
            update(job,status="error",error=exc.zh,error_en=exc.en)
    finally:
        with LOCK: ACTIVE.pop(job["id"],None)


def start(mark,payload):
    with LOCK:
        op=payload["action"]
        if op=="stop":
            jid=payload["id"]
            require(jid in ACTIVE,"这次挑战已结束。","This run has ended.",409)
            ACTIVE[jid].set()
            return get_job(jid)
        require(not ACTIVE,"已有挑战在进行。","A challenge is already running.",409)
        old.check_engine()
        grant=None
        if op=="publish":
            # Work ids are resolved only under this edition, never treated as paths.
            wid=payload["id"]
            require(type(wid) is str and RUN_ID.fullmatch(wid))
            candidates=[s for s in roster() if (work_dir(s,wid)/"work.json").is_file()]
            require(len(candidates)==1,"找不到待发布的作品。","No draft to publish.",404)
            item=read_work(candidates[0],wid)
            require(item["kind"]=="draft","请选择待发布的作品。","Choose a draft.",409)
            name,slug,all_objects=item["name"],item["object"],bool(item["coverage"])
        else:
            require(op in ("score","codex"))
            name,slug,all_objects=payload["name"],check_slug(payload["object"]),payload["all"]
            if payload.get("parent"):read_work(slug,payload["parent"])
            if op=="codex":
                require(payload.get("consent")=="code-session")
                grant=GRANTS.pop(mark,None)
                require(grant and time.monotonic()-grant[-1]<=900,"请重新连接本机 Codex。",
                        "Reconnect local Codex.",409)
        jid=secrets.token_hex(8)
        job=dict(id=jid,object=slug,action=op,name=name,all=all_objects,created=clock(),
                 stage={"publish":"verify","codex":"code","score":"score"}[op],
                 status="thinking" if op=="codex" else "testing",done=0,total=0,history=[],
                 practice_count=0,work_id=None,error="",error_en="")
        stop=ACTIVE[jid]=threading.Event()
        try:
            update(job)
            threading.Thread(target=run,args=(job,stop,payload,grant),name="grasp-arena",daemon=True).start()
        except Exception:
            ACTIVE.pop(jid,None)
            raise
        return dict(job)


if __name__=="__main__":
    prepare()
