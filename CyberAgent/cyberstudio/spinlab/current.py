"""Extracted local practice kit only. Run after reviewing policy.py."""
import json
from pathlib import Path
from practice import episode, Task, SCHEMA, np, math, base64
here=Path(__file__).parent
c=json.loads((here/'condition.json').read_text())
src=(here/'policy.py').read_bytes()
prog=compile(src.decode(),'policy.py','exec')
env=Task()
opt={'mass':c['mass']/6.5,'friction':c['mu']}
frame=round(c['at']*50)+1
seed=c['seed']
scope={"np":np,"math":math}
exec(prog,scope)
if callable(scope.get('step')):
    act=scope['step']
    mode='closed'
else:
    act=scope['plan'](env.observe(seed,opt))
    mode='open'
clean,frames=env.run(act,seed,opt)
clean['frames']=base64.b64encode(frames.astype('<f4',copy=False).tobytes()).decode('ascii')
_,push=episode(env,prog,seed,{**opt,'push_frame':frame,'push_v':c['impulse']})
trial=dict(seed=seed,frame=frame,dv=c['impulse'],clean=clean,push=push)
out=dict(schema=SCHEMA,kind='spin',evidence='sim',source=src.decode(),mode=mode,bytes=len(src),trials=[trial],condition=c,count=1)
(here/'result.json').write_text(json.dumps(out,allow_nan=False))
print('Clean',clean['stage'],clean['turns'],'Nudged',push['stage'],push['turns'])
