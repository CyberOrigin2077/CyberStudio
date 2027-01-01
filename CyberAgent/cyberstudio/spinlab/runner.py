"""Loopback-only MuJoCo runner. Only fixed local controllers, no uploaded code."""
import base64, json, math, re, sys, threading, mimetypes, os, zipfile, io
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent
WEB=ROOT/'web'
sys.path.insert(0,str(ROOT/'engine'))
from cyberstudio_tasks.benchmark import Task, suite, controller, trace, feedback_delta, replay_plan, np, mujoco
mimetypes.add_type('model/gltf-binary','.glb')
CODE=(ROOT/'engine/entries/feedback.py').read_text()
PROGRAM=compile(CODE,'feedback.py','exec')
LOCK=threading.Semaphore(2)
THREAD=threading.local()
STARTS=suite()

def parameters(body):
    bounds={'start':(1,100),'mass':(3,12),'mu':(.1,1.2),'at':(.1,3.8),'impulse':(-.45,.45)}
    if not isinstance(body,dict) or set(body)!=set(bounds):raise ValueError
    if not all(type(body[k]) in (int,float) and a<=body[k]<=b for k,(a,b) in bounds.items()):raise ValueError
    if int(body['start'])!=body['start']:raise ValueError
    return body

def experiment(cfg):
    if not hasattr(THREAD,'task'): THREAD.task=Task()
    t=THREAD.task
    seed=STARTS[int(cfg['start'])-1][0]
    opts={'mass':cfg['mass']/6.5,'friction':cfg['mu']}
    push={**opts,'push_frame':round(cfg['at']*50)+1,'push_v':cfg['impulse']}
    def play(options,control=None):
        if control is None:control=controller(PROGRAM,t,seed,options)
        result,buf,q=trace(t,control,seed,options)
        result['arc']=np.round(t.arc,3).tolist()
        result['touch']=t.contacts.astype(int).tolist()
        # Include the stop frame, including odd ticks at 50 Hz.
        result['frames']=base64.b64encode(np.pad(t.path,((0,0),(6,0))).astype('<f4').tobytes()).decode()
        result['hz']=50
        return result,q
    clean,q=play(opts)
    frozen,_=play(push,replay_plan(q))
    live,q1=play(push)
    live.update(feedback_delta(q,q1,push['push_frame']))
    return dict(config=cfg,clean=clean,frozen=frozen,live=live,engine=mujoco.__version__,evidence='sim',protocol='wuji-spin-1',seed=seed,initial={k:v for k,v in t.observe(seed).items() if k in ('x','y','angle')})

def kit(cfg):
    out=io.BytesIO()
    with zipfile.ZipFile(WEB/'files/spin.zip') as src,zipfile.ZipFile(out,'w',compression=8) as dest:
        for name in src.namelist():
            if name!='policy.py':dest.writestr(name,src.read(name))
        dest.writestr('policy.py',CODE)
        dest.writestr('original.py',CODE)
        dest.writestr('condition.json',json.dumps({**cfg,'seed':STARTS[int(cfg['start'])-1][0]},indent=2))
        dest.writestr('current.py',(ROOT/'current.py').read_bytes())
        dest.writestr('START.md','当前工作台使用反馈控制器 original.py。运行 python current.py 可在相同起点、物体参数及侧推下生成 result.json。调整 policy.py 后复跑，可将 JSON 导入工作台。其他开局按 README.md 使用 practice.py 单独检查。只在本机运行可信的代码。')
    return out.getvalue()
