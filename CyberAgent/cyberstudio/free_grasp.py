"""Free Grasp: local-only policy search, frozen control arrays and a separate replay-checked board."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache
from importlib import metadata
from pathlib import Path

from . import free_codex
from .attributes import library, catalog, spec
from .paths import HOME
from .play.level import physics_ready

ROOT = HOME / "free-grasp" / "ladle"
SCHEMA = "cyberstudio.free-grasp/v1"
IDENTIFIER = re.compile(r"fg-[0-9a-f]{16}")
CANDIDATE = re.compile(r"r[1-9][0-9]?-[1-4]|final")
PRACTICE = spec.SEARCH_STARTS_MM[:2]
FINAL = spec.SCORE_STARTS_MM
LOCK = threading.RLock()
BUSY = ("connecting","thinking","testing","evaluating","submitting")
WORK = {}
ACCESS = {}
LOG=logging.getLogger(__name__)


class Problem(ValueError):
    def __init__(self, zh, en, status=400):
        self.zh,self.en,self.status=zh,en,status
        super().__init__(en)


def require(ok, zh="请检查挑战参数。", en="Check the challenge settings.", status=400):
    if not ok:
        raise Problem(zh,en,status)


def clock():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def binary(doc):
    return json.dumps(doc,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()


def save(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name("."+path.name+'.'+secrets.token_hex(4))
    try:
        tmp.write_bytes(data if isinstance(data,bytes) else binary(data))
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path):
    require(path.is_file() and not path.is_symlink(),"这份记录不存在。","Record unavailable.",404)
    return json.loads(path.read_bytes())


def deps():
    try:
        return dict(mujoco=metadata.version("mujoco"),numpy=metadata.version("numpy"),architecture=platform.machine())
    except metadata.PackageNotFoundError:
        return {}


@lru_cache(maxsize=1)
def version():
    # Separate editions if the simulation, hand, object, offsets or score implementation change.
    key=[SCHEMA,catalog.fingerprint(),library.digest("ladle"),deps(),spec.SCORE_STARTS_MM,
         hashlib.sha256(Path(__file__).with_name("free_sim.py").read_bytes()).hexdigest()]
    return hashlib.sha256(binary(key)).hexdigest()


@lru_cache(maxsize=1)
def baseline():
    raw=read(catalog.ASSETS/'library-grasps.json')
    row=next(r for r in raw['objects'] if r['slug']=='ladle')
    return dict(cells=len(row['cells']), trials=sum(c['score']['trials'] for c in row['cells']),
                held=sum(c['score']['held'] for c in row['cells']), engine=raw["engine"])


def folder(jid):
    require(type(jid) is str and IDENTIFIER.fullmatch(jid))
    path=ROOT/version()/jid
    require(not path.is_symlink())
    return path


def commit(job,**changes):
    with LOCK:
        job.update(changes,updated=clock())
        save(folder(job['id'])/'job.json',job)


def get(jid):
    job=read(folder(jid)/'job.json')
    require(job['id']==jid and job['version']==version())
    if job['status'] in BUSY and jid not in WORK:
        job['status']={'submitting':'evaluated','evaluating':'frozen'}.get(job['status'],'stopped')
    return job


def board():
    f=ROOT/version()/'board.json'
    return read(f) if f.exists() else []


def state(jid=None):
    with LOCK:
        history=[]
        entries=board()
        ranks={e['id']:e['rank'] for e in entries}
        active=None
        locations=(ROOT/version()).glob('fg-*/job.json')
        for path in locations:
            if not IDENTIFIER.fullmatch(path.parent.name) or path.parent.is_symlink() or path.is_symlink():
                continue
            job=get(path.parent.name)
            score=job['final']['score']['held'] if job.get('final') else None
            history.append(dict(id=job['id'],name=job['name'],status=job['status'],created=job['created'],
                                mode=job.get('mode','tune' if job['rounds'] else 'import'),
                                points=score,rounds=job['rounds'],round=job['round'],rank=ranks.get(job['id'])))
            if job['id']==jid or (not jid and (active is None or job['created']>active['created'])):
                active=job
        if jid is not None and not active:
            raise Problem("找不到当前版本的试验。","No such session for this edition.",404)
        if active:
            active['rank']=ranks.get(active['id'])
            if active['rank'] is not None:active['status']='ranked'
        item=library.ITEMS['ladle']
        return dict(job=active,history=sorted(history,key=lambda x:x['created'],reverse=True),
                    board=entries,version=version(),object=library.public(item),baseline=baseline(),engine=deps(),
                    rules=dict(frictions=spec.PAD_FRICTION,starts_mm=FINAL,practice_starts_mm=PRACTICE,hold_s=1,
                    rise_min_mm=96,drift_below_mm=10,speed_below_mm_s=20,clean_max_deg=30,
                    duration_s=4,step_s=.02,rank_by='held',scope='local',continuous_contact=True))


def motion(jid,candidate):
    require(type(candidate) is str and CANDIDATE.fullmatch(candidate))
    job=get(jid)
    choices=[c for r in job['history'] for c in r['candidates']]+[job.get('final')]
    item=next((c for c in choices if c and c['id']==candidate and c['status']=='ok'),None)
    require(item is not None,"这个方案没有回放。","No replay for this pose.",404)
    path=folder(jid)/(candidate+'.bin')
    require(not path.is_symlink() and path.is_file() and
            hashlib.sha256(path.read_bytes()).hexdigest()==item['motion_sha256'],
            "回放文件不完整。","Replay data incomplete.",409)
    return path


def practice_kit():
    from . import free_kit
    check_engine()
    path=ROOT/version()/'ladle-practice.zip'
    save(path,free_kit.archive(free_kit.files()))
    return path


def source_file(jid):
    job=get(jid)
    path=folder(jid)/'ladle-source.zip'
    require(job.get('source_ready') and path.is_file() and not path.is_symlink()
            and hashlib.sha256(path.read_bytes()).hexdigest()==job.get('source_sha256'),
            '没有可下载的程序。','No program available.',404)
    return path


def policy_file(jid):
    job=get(jid)
    path=folder(jid)/'policy.json'
    require(job.get('policy_sha256') and path.is_file() and not path.is_symlink()
            and hashlib.sha256(path.read_bytes()).hexdigest()==job['policy_sha256'],
            "请先冻结有效策略。","A valid frozen policy is required.",409)
    return path


def check_engine():
    require(physics_ready()[0] and deps(),"请检查 MuJoCo 和 NumPy。","Check MuJoCo and NumPy.",503)


def probe(mark):
    session=None
    try:
        check_engine()
        session=free_codex.Session()
        info=session.open()
        with LOCK:
            now=time.monotonic()
            for k in list(ACCESS):
                if now-ACCESS[k][2]>900:ACCESS.pop(k)
            ACCESS[mark]=(info['model'],info['account']['id'],now)
        return dict(ready=True,model=info['model'],version=session.version,
                    code_ready=session.version=='0.179.0' and os.name=='posix')
    except Exception:
        return dict(ready=False,reason="请检查本机 Codex 登录及仿真环境。",reason_en="Check local Codex sign-in and the simulator.")
    finally:
        if session:session.close()


def policy(q):
    return dict(schema=SCHEMA,object='ladle',hand='wuji22-left',version=version(),targets=q.tolist())


def validate_policy(sim,doc):
    from .free_sim import Invalid
    require(isinstance(doc,dict) and set(doc)=={'schema','object','hand','version','targets'}
            and doc['schema']==SCHEMA and doc['object']=='ladle' and doc['hand']=='wuji22-left' and doc['version']==version(),
            '请选择当前版本的水勺自由抓取策略。','Choose a free-grasp ladle policy from this edition.')
    try:
        return sim.validate(doc['targets'])
    except Invalid as exc:
        raise Problem(exc.zh,exc.en) from None


def freeze(job,targets):
    raw=binary(policy(targets))
    save(folder(job['id'])/'policy.json',raw)
    commit(job,policy_sha256=hashlib.sha256(raw).hexdigest(),status='frozen',progress=None)


def summary(records):
    from collections import Counter
    return dict(held=sum(t['held'] for t in records),clean=sum(t['clean'] for t in records),trials=len(records),
                by_friction=[sum(t['held'] for t in records if t['pad_friction']==v) for v in spec.PAD_FRICTION],
                stages=dict(Counter(t['stage'] for t in records)))


def check_stop(stop):
    if stop.is_set():
        raise InterruptedError()


def run_candidate(sim,job,item,q,starts,stop,verify=False):
    from .free_sim import BASE
    trials=[]
    motion_bytes=bytearray(20*101*33*4)
    for mu in spec.PAD_FRICTION:
        for start in starts:
            check_stop(stop)
            result,poses=sim.trial(q,mu,start)
            n=len(trials)
            trials.append(result)
            size=101*33*4
            if poses.shape!=(101,33) or poses.nbytes!=size:
                raise ValueError("Unexpected replay shape")
            motion_bytes[n*size:(n+1)*size]=poses.tobytes()
            if starts==FINAL and len(trials)%5==0:
                commit(job,progress=dict(done=len(trials),total=20))
    item.update(status='ok',trials=trials,score=summary(trials),base=BASE,
                motion_sha256=hashlib.sha256(motion_bytes).hexdigest())
    if not verify:save(folder(job['id'])/(item['id']+'.bin'),bytes(motion_bytes))
    return item


def order(item):
    # Freeze using exploration only. No evaluation trials have been run at this point.
    t=item['trials'];s=item['score']
    return (s['held'],s['clean'],-s['stages'].get('unstable',0),
            sum(x['hold_contact_samples'] for x in t),sum(x['min_hold_mm'] for x in t),
            sum(min(x['peak_mm'],150) for x in t))


def search(sim,job,stop,auth):
    from .free_sim import Invalid,parameters
    directory=folder(job["id"])
    session=free_codex.Session()
    best=best_q=None
    seen=set()
    try:
        info=session.open()
        require((info['model'],info['account']['id'])==auth[:2],"Codex 账号或模型已改变，请重新连接。","Reconnect the selected Codex account and model.")
        geo=sim.info()
        save(directory/'geometry.json',geo)
        commit(job,cli_version=session.version)
        for n in range(1,job['rounds']+1):
            check_stop(stop)
            commit(job,status='thinking',round=n,progress=None)
            prompt=free_codex.question(geo,job['history'],n,job['rounds'],PRACTICE)
            answer,cost=session.decide(prompt,stop=stop.is_set,timeout=180)
            check_stop(stop)
            raw=answer.get('candidates') if isinstance(answer,dict) else None
            require(type(raw) is list and 1<=len(raw)<=4,"本轮方案数量无效。","Invalid number of proposals.")
            save(directory/f'decision-{n}.json',dict(prompt=prompt,answer=answer,model_seconds=cost['seconds']))
            block=dict(round=n,candidates=[],best=None,model_seconds=cost['seconds'])
            job['history'].append(block)
            commit(job,status='testing')
            for index,proposal in enumerate(raw,1):
                check_stop(stop)
                item=dict(id=f'r{n}-{index}',params=None,score=None,trials=[],status='invalid',
                          note='',note_en='',reason='',reason_en='')
                try:
                    if not isinstance(proposal,dict):
                        raise Invalid('没有有效动作。','Missing pose.')
                    p=parameters(proposal.get('params'))
                    item.update(params=p,note=str(proposal.get('note',''))[:100],note_en=str(proposal.get('note_en',''))[:160])
                    key=binary(p)
                    if key in seen:raise Invalid('与之前的方案相同。','Already tried.')
                    seen.add(key)
                    q,axis=sim.pose(p)
                    item['axis']=axis
                    run_candidate(sim,job,item,q,PRACTICE,stop)
                    if best is None or order(item)>order(best):
                        best,best_q=item,q.copy()
                except Invalid as exc:
                    item.update(reason=exc.zh,reason_en=exc.en)
                block['candidates'].append(item)
                good=[c for c in block['candidates'] if c['status']=='ok']
                if good:block['best']=max(good,key=order)['id']
                commit(job,best=best['id'] if best else None,progress=dict(done=index,total=len(raw)))
        check_stop(stop)
        require(best is not None,"所有候选都未通过几何检查，请重新探索。","No feasible pose was found. Try another session.")
        freeze(job,best_q)
    finally:
        session.close()


def final_item(job):
    source=next((c for r in job['history'] for c in r['candidates'] if c['id']==job['best']),None)
    return dict(id='final',params=source['params'] if source else None,
                note=source['note'] if source else '',note_en=source['note_en'] if source else '',
                axis=source['axis'] if source else [1,0,0],reason='',reason_en='')


def judge(sim,job,stop,checking):
    targets=validate_policy(sim,read(policy_file(job['id'])))
    item=run_candidate(sim,job,final_item(job),targets,FINAL,stop,checking)
    check_stop(stop)
    if not checking:
        return commit(job,status='evaluated',final=item,progress=None)
    require(item==job['final'],'复测与保存成绩不一致，未加入榜单。','Results differ on replay. No entry was added.',409)
    with LOCK:
        check_stop(stop)
        rows=board()
        require(not any(r['policy']==job['policy_sha256'] for r in rows),
                '相同策略已经在榜上。','This policy is already on the board.',409)
        rows.append(dict(id=job['id'],name=job['name'],created=clock(),points=item['score']['held'],
                         clean=item['score']['clean'],policy=job['policy_sha256']))
        rows.sort(key=lambda r:-r['points'])
        for i,r in enumerate(rows):
            r['rank']=i+1 if i==0 or r['points']!=rows[i-1]['points'] else rows[i-1]['rank']
        save(ROOT/version()/'board.json',rows)
        commit(job,status='ranked',verified=clock(),progress=None)


def work(job,stop,auth=None):
    initial=job['status']
    fallback={'evaluating':'frozen','submitting':'evaluated'}.get(initial,'error')
    try:
        from .free_sim import Simulator
        sim=Simulator()
        if initial=='connecting' and job.get('mode')=='code':
            from . import free_coding
            free_coding.search(sim,job,stop,auth)
        elif initial=='connecting':search(sim,job,stop,auth)
        else:judge(sim,job,stop,initial=='submitting')
    except Exception as exc:
        if stop.is_set():
            commit(job,status='stopped' if initial=='connecting' else fallback,progress=None)
        else:
            LOG.warning("Free grasp task failed: %s",type(exc).__name__,exc_info=True)
            error=exc if isinstance(exc,Problem) else Problem("本轮中断，已保存完成的试验。","Run interrupted. Completed trials are saved.")
            commit(job,status=fallback,error=error.zh,error_en=error.en,progress=None)
    finally:
        with LOCK:WORK.pop(job['id'],None)


def action(mark,payload):
    with LOCK:
        act=payload.get('action')
        if act=='stop':
            jid=payload.get('id')
            require(jid in WORK,"本次试验已结束。","The session has already finished.",409)
            WORK[jid].set()
            return jid
        require(not WORK,"已有自由抓取试验在进行。","Another free-grasp session is running.",409)
        check_engine()
        auth=None
        if act in ('start','start-code','import'):
            name=payload.get('name')
            require(isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}',name))
            jid='fg-'+secrets.token_hex(8)
            if act in ('start','start-code'):
                rounds=0 if act=='start-code' else payload.get('rounds')
                if act=='start-code':
                    require(payload.get('consent')=='code-session')
                else:
                    require(type(rounds) is int and 1<=rounds<=8 and payload.get('consent')=='one-session')
                auth=ACCESS.get(mark)
                require(auth and auth[0]==payload.get('model') and time.monotonic()-auth[2]<=900,
                        "请重新检查本机 Codex。","Check local Codex again.",409)
                ACCESS.pop(mark)
            else:
                from .free_sim import Simulator
                q=validate_policy(Simulator(),payload.get('policy'))
            job=dict(id=jid,version=version(),evidence='sim',name=name,created=clock(),round=0,rounds=rounds if auth else 0,
                     model=auth[0] if auth else 'JSON',history=[],final=None,best=None,progress=None,rank=None,
                     error='',error_en='',status='connecting')
            if act=='start-code':
                job['mode']='code'
            if act=='import':
                freeze(job,q)
                return jid
        else:
            require(act in ('evaluate','submit'))
            jid=payload['id']
            job=get(jid)
            needed='frozen' if act=='evaluate' else 'evaluated'
            require(job['status']==needed,"请按先冻结、再评测、最后提交的顺序操作。","Freeze, evaluate, then submit.",409)
            if act=='submit':
                require(not any(r['policy']==job.get('policy_sha256') for r in board()),
                        '相同策略已经在榜上。','This policy is already on the board.',409)
            job.update(status='evaluating' if act=='evaluate' else 'submitting',error='',error_en='',progress=None)
        stop=threading.Event()
        WORK[jid]=stop
        try:
            commit(job)
            threading.Thread(target=work,args=(job,stop,auth),name='free-grasp',daemon=True).start()
        except BaseException:
            WORK.pop(jid,None)
            raise
        return jid
