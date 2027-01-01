"""Run trusted local controllers on matched starts. No HTTP policy execution."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import platform
from pathlib import Path

import mujoco
import numpy as np

from .spin import Task

LEGACY=(627371,982311,501671,198186,717091,766389,738772,451117,310761,307950,740159,125218,751909,111633,229759,631635,312260,474392,226600,632271)
# These starts are shared by all policies and never supplied as observations.
N=100
RNG_KEY=74715753
PROTOCOL="wuji-spin-1"
TRIAL_BYTES=101*33*4
def digest(data):
    return hashlib.sha256(data).hexdigest()

def suite(n=N):
    rng=np.random.default_rng(RNG_KEY)
    starts=rng.choice(50000000,size=N,replace=False)+11000000
    impulses=rng.integers(21,82,N)
    signs=rng.permutation([-.24,.24]*(N//2))
    masses=rng.uniform(.8,1.2,N)
    mus=rng.uniform(.4,.95,N)
    return [(int(start),dict(push_frame=int(t),push_v=float(v)),
                 dict(mass=round(float(m),5),friction=round(float(f),5)))
            for start,t,v,m,f in zip(starts,impulses,signs,masses,mus)][:n]

def controller(code,env,seed,opts):
    ns={'np':np,'math':math}
    exec(code,ns)
    if callable(ns.get("step")):
        return ns["step"]
    return ns["plan"](env.observe(seed,opts))

def trace(task,control,seed,opts):
    result,clip=task.run(control,seed,opts)
    # Always set the same precision on disk, including on big-endian hosts.
    buf=clip.astype('<f4').tobytes()
    q=np.array(task.commands)
    rec={**result,**opts,"seed":seed,"motion":digest(buf)[:16],"commands":digest(q.astype('<f8').tobytes())[:16]}
    if "push_frame" in opts:
        j=opts['push_frame']-1
        arrived=len(q)>j
        rec['hit']=arrived
        rec['post_deg']=round(float(abs(task.arc[-1]-task.arc[j])),2) if arrived else None
        rec['continued']=bool(arrived and rec["held"] and rec['post_deg']>=90.)
    return rec,buf,q

def replay_plan(commands):
    # For failures the unperturbed trajectory may end early. Hold the last target.
    arr=np.pad(commands,((0,200-len(commands)),(0,0)),mode='edge')
    return np.pad(arr,((0,0),(6,0)))

def feedback_delta(clean,pushed,frame):
    n=min(len(clean),len(pushed))
    d=np.max(np.abs(clean[:n]-pushed[:n]),axis=1)
    if np.any(d[:frame]>1e-10):
        raise ValueError('Policy diverged before the impulse. Reset its state and check determinism.')
    diff=np.flatnonzero(d>1e-6)
    return dict(reaction_ms=int(20*(diff[0]-frame+1)) if len(diff) else None,
                change_rad=round(float(np.max(d)),5))

def summary(rows):
    pairs=list(zip(rows["clean"],rows["push"]))
    good=[b for a,b in pairs if a["held"]]
    both=sum(b["held"] for b in good)
    out={g:sum(r["held"] for r in group) for g,group in rows.items()}
    out.update(paired=both,continued=sum(b["continued"] for b in good),
               hit=sum(b["hit"] for a,b in pairs),changed=sum(b['reaction_ms'] is not None for a,b in pairs))
    if "frozen" in rows:
        out.update(rescued=sum(b['held'] and not a['held'] for a,b in zip(rows["frozen"],rows["push"])),
                   cost=sum(a['held'] and not b['held'] for a,b in zip(rows["frozen"],rows["push"])),
                   frozen_paired=sum(a['held'] and b['held'] for a,b in zip(rows["clean"],rows["frozen"])))
    return out

def run(file,output,key,practice=None,n=N,verify=False):
    if not 1<=n<=N:raise ValueError('Use 1 to 100 starts')
    if not key.isascii() or not key.replace('-','').isalnum():raise ValueError('Check entry name')
    source=Path(file).read_bytes()
    code=compile(source.decode("utf8"),'policy.py','exec')
    task=Task()
    closed=callable(controller(code,task,LEGACY[0],{}))
    groups=['legacy','clean','push','vary']
    if closed:groups.append("frozen")
    if practice is not None:groups.append('practice')
    rows={k:[] for k in groups}
    folder=Path(output)/key
    folder.mkdir(parents=True,exist_ok=True)
    def add(group,seed,opts,control=None):
        policy=control if control is not None else controller(code,task,seed,opts)
        rec,buf,commands=trace(task,policy,seed,opts)
        if verify:
            again=control if control is not None else controller(code,task,seed,opts)
            second,b2,_=trace(task,again,seed,opts)
            if second!=rec or buf!=b2:raise ValueError("Non-reproducible run")
        j=len(rows[group])
        filename=f"{group}-{j//10:02d}.bin"
        if len(buf)!=TRIAL_BYTES:raise ValueError("Bad trajectory size")
        with (folder/filename).open('ab' if j%10 else 'wb') as f:f.write(buf)
        rows[group].append(dict(rec,path=f"data/spin/{key}/{filename}",offset=(j%10)*TRIAL_BYTES))
        return commands
    if practice is not None:add("practice",practice,{})
    for s in LEGACY:add("legacy",s,{})
    for i,(s,push,alt) in enumerate(suite(n)):
        clean=add("clean",s,{})
        perturbed=add("push",s,push)
        rows['push'][-1].update(feedback_delta(clean,perturbed,push['push_frame']))
        if closed:
            add("frozen",s,push,replay_plan(clean))
        add("vary",s,alt)
        if i%20==19:print(key,i+1,summary(rows),flush=True)
    scene=dict(base=task.base,objects=task.objects)
    world=Path(__file__).parent/'scenes/spin/world.xml'
    data=dict(kind="spin",id=key,author="Codex",protocol=PROTOCOL,evidence='sim',closed=closed,
        bytes=len(source),source=source.decode('utf8'),digest=digest(source),world=digest(world.read_bytes()),
        python=platform.python_version(),mujoco=mujoco.__version__,numpy=np.__version__,
        repeated=verify,scene=scene,summary=summary(rows),groups=rows)
    (folder/'score.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding="utf8")
    return data

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("policy",type=Path)
    p.add_argument("--output",type=Path,default=Path("results"))
    p.add_argument("--key",default="local")
    p.add_argument("--practice",type=int)
    p.add_argument("--starts",type=int,default=N)
    p.add_argument("--verify",action="store_true")
    a=p.parse_args()
    print(run(a.policy,a.output,a.key,a.practice,a.starts,a.verify)['summary'])
