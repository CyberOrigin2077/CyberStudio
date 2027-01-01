"""Opt-in, one-job Codex policy writer for Pinch. Scoring uses the stock judge.
The model proposes a sparse joint schedule; no model code, paths, prompts, or URLs
are accepted from the web. Only explicit local entry uses the separate 84 trials.
"""
import json, datetime, threading, os, secrets, time, re, math
from pathlib import Path
from .agent_bridge.adapters import codex as cx
from .play import attempts, board, policy, run
from .play.level import load_level, require_physics, PlayError
from .paths import HOME

ROOT = HOME / 'pinch-codex'
VERSIONS = ('0.179.0','0.146.0')
LOCK = threading.RLock()
STOP = threading.Event()
RUNNING = ''
PREV = {}
def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
def obj(properties):
    return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
def array(items):
    return dict(type='array',items=items)
class IsolatedSession(cx.Session):
    """Common ephemeral app-server transport for numeric decisions and policy drafts."""
    def __init__(self):
        path=cx.binary()
        if not path or os.environ.get('CYBERSTUDIO_AGENTS','').lower() in ('off','false','0','no'):
            raise ValueError('Local Codex is unavailable. Use the external agent setup.')
        self.version=cx.version(path)
        if self.version not in VERSIONS:
            raise ValueError('This Codex version has not been checked. Use the external agent setup.')
        super().__init__(path=path)
        self.approval='on-request' if self.version=='0.179.0' else 'untrusted'
    def check_sources(self, sources):
        # New cli can report the user's own global AGENTS preferences even in an empty directory.
        return self.version=='0.179.0' and all(isinstance(x,str) and Path(x).resolve()==(cx.home()/'AGENTS.md').resolve() for x in sources)
    def command(self,path):
        args=cx.argv(path,cx.servers())
        if self.version=='0.179.0':
            args=[a.replace('approval_policy="untrusted"','approval_policy="on-request"') for a in args]
            args+=['--disable','multi_agent_v2','--disable','external_agent_memory_import','--disable','request_permissions_tool','--disable','mcp_connection_sharing']
        return args

class PolicySession(IsolatedSession):
    instructions = (
        "You author a sparse joint correction policy for one simulated three-finger Pinch task. "
        "Use only the task measurements provided. No tools, files, shell, network, or explanations. "
        "Return a new schedule of numeric corrections matching the schema. Never change evaluation or conditions.")
    def __init__(self, level):
        super().__init__()
        self.schema=obj({'changes':array(obj({'step':{'type':'integer'}, 'joint':{'type':'string','enum':level.doc['control']['joints']},'delta':{'type':'number'}}))})

def probe():
    session=None
    try:
        require_physics()
        session=PolicySession(load_level('pinch'))
        info=session.open()
        return {'ready':True,'model':info['model'],'version':session.version,'checks':info['isolation']}
    except (cx.AdapterError, ValueError, PlayError) as e:
        return {'ready':False,'reason':str(e)[:195]}
    finally:
        if session: session.close()

def correction(level, base, decision):
    """Add a linearly interpolated delta to the chosen schedule, preserving all other targets."""
    if not isinstance(decision,dict) or set(decision)!={'changes'}:raise ValueError('Expected changes.')
    items=decision['changes']
    if not isinstance(items,list) or not 1<=len(items)<=48:raise ValueError('Provide 1 to 48 joint changes.')
    names=level.doc['control']['joints']
    updates={}
    for row in items:
        if not isinstance(row,dict) or set(row)!={'joint','delta','step'}:raise ValueError('Invalid joint change.')
        joint,step,value=row['joint'],row['step'],row['delta']
        if joint not in names or type(step)!=int or not 1<=step<=331 or type(value) not in (int,float) or not math.isfinite(value) or abs(value)>1:
            raise ValueError('Use named joints, steps 1–331 and deltas from −1 to 1.')
        changes=updates.setdefault(names.index(joint),{0:0,332:0})
        if step in changes:raise ValueError('Each joint can have only one delta per step.')
        changes[step]=value
    def lerp(table, step):
        if step in table:return table[step]
        a=max((t for t in table if t<step),default=min(table))
        b=min((t for t in table if t>step),default=max(table))
        return table[a] if a==b else table[a]+(table[b]-table[a])*(step-a)/(b-a)
    byjoint=[{k['step']:k['action'][i] for k in base['knots']} for i in range(len(names))]
    times=sorted(set(byjoint[0]).union(*(set(steps) for steps in updates.values())))
    knots=[{'step':t,'action':[max(-1,min(1,lerp(values,t)+(lerp(updates[i],t) if i in updates else 0))) for i,values in enumerate(byjoint)]} for t in times]
    return run.normalize(level,{'kind':'schedule','knots':knots})

def question(level, seed, stats, job):
    if job['round']==1:
        task=level.doc
        prompt={
          'task':task['task'],'joints':task['control']['joints'],'scale':task['control']['action_scale'],'timeline':task['timeline'],
          'scoring':task['score']['checks'],'frictions':task['score']['pad_friction'],'starts_mm':task['score']['starts_mm'],
          'starting_policy':seed,'starting_score':stats,
          'starter_example':task['starter']['policy'],'starter_score':task['starter']['points'],
        }
        return ("Maximize total passes on this fixed 7 by 9 grid. Generate one original schedule correction. "
        "The starting policy is a linear interpolation between joint actions, each a residual to the recorded grasp, in joints order. "
        "Return 1 to 48 {step, joint, delta} changes, step integer 1 to 331 and delta in [-1,1]. "
        "For each joint you alter, your deltas interpolate linearly from 0 at step 0, through the steps you specify for that joint, back to 0 at step 332. "
        "They are ADDED to the same starting_policy before clamping; unmentioned joints are unchanged. To make a temporary pulse include zero points before and after. "
        "Focus on slight but material changes that improve grip under slip and maintain stable release. No all-zero or duplicate proposals. "
        "For a zero-residual start you may use the starter example as inspiration. You get feedback after each full grid. "
        "The featured start is a diagnostic. Your main goal is total grid score. "+json.dumps(prompt,separators=(',',':')))
    return ("Use the latest measured results to propose a DIFFERENT, complete set of changes relative to the original starting_policy. Preserve good rows, improve weak ones. "
            "Best score so far: "+str(max(r['points'] for r in job['results']))+". Last measured grid: "+
            json.dumps(job['results'][-1],separators=(',',':')))

def write(j):
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    with LOCK:
        tmp=ROOT/(j['id']+'.tmp')
        tmp.write_text(json.dumps(j,ensure_ascii=False,indent=1))
        tmp.replace(ROOT/(j['id']+'.json'))
def state(j,phase):
    j['phase']=phase
    j['updated']=now()
    j.setdefault('events',[]).append({'phase':phase,'round':j['round'],'at':j['updated']})
    write(j)
    from . import experiment_records
    experiment_records.refresh()

def solve(j):
    global RUNNING
    started=time.monotonic()
    session=None
    try:
        level=load_level('pinch')
        require_physics()
        if level.fingerprint()!=j['level']:raise ValueError('Level changed. Start a new attempt.')
        base=run.normalize(level,run.policy_of(level,j['seed']) or policy.zero(level.doc['control']['joints']))
        stats=level.doc['baseline'] if j['seed']=='reference' else next(r for r in level.doc['examples'] if r['id']==j['seed'])
        source={k:stats.get(k) for k in ('points','by_friction','grid')}
        j['base_points']=source['points']
        session=PolicySession(level)
        info=session.open()
        agent={'via':'codex-app-server','client':'Codex','client_version':session.version,'model':info['model']}
        j.update(agent=agent,checks=info['isolation'])
        if j['expected_model'] and info['model']!=j['expected_model']:raise ValueError('The model changed. Review the plan again.')
        ids={policy.sha256(base)}
        for number in range(1,j['rounds']+1):
            if STOP.is_set():break
            j['round']=number
            state(j,'designing')
            decision,cost=session.decide(question(level,base,source,j),stop=STOP.is_set,timeout=160)
            if STOP.is_set():break
            candidate=correction(level,base,decision)
            digest=policy.sha256(candidate)
            if digest in ids:raise ValueError('Codex repeated an earlier policy. Prior results are kept.')
            ids.add(digest)
            state(j,'scoring')
            got=attempts.scored(level,candidate,source=agent,challenge=j['challenge'])
            score=got['score']
            rows=score['cells']
            record={'run':got['run'],'points':score['points'],'by_friction':score['by_friction'],'grid':score['grid'],
                    'failed_checks':score['failed_checks'],'cell':got['attempt']['report']['cell'],
                    'per_row':[[sum(c[field] for c in rows if c['pad_friction']==mu) for field in ('lifted','carried','placed')] for mu in score['pad_friction']],
                    'changes':decision['changes'],'model_seconds':cost['seconds'],'sim_seconds':score['seconds'],
                    'attempt':got['attempt']['id'],'digest':digest,'certificate':got['certificate']['result_sha256']}
            j['results'].append(record)
            j['best']=max(j['results'],key=lambda k:k['points'])['run']
            state(j,'evaluated')
        state(j,'stopped' if STOP.is_set() else 'done')
    except Exception as exc:
        if not STOP.is_set():
            j['error']=str(exc)[:220] if isinstance(exc,(cx.AdapterError,ValueError,PlayError)) else 'Could not finish ('+type(exc).__name__+').'
        state(j,'stopped' if STOP.is_set() else 'error')
    finally:
        if session:session.close()
        j['seconds']=round(time.monotonic()-started,2)
        write(j)
        with LOCK:RUNNING=''
def start(seed,rounds,challenge,expected_model=None):
    global RUNNING
    level=load_level('pinch')
    if seed not in ('reference','random-search') or type(rounds)!=int or rounds not in (1,2,3,4,5):
        raise ValueError('Choose the reference or the built-in example and 1–5 rounds.')
    trial=attempts.where(level,challenge)
    with LOCK:
        if RUNNING:raise ValueError('A Codex session is already running.')
        j={'id':'cx-'+secrets.token_hex(6),'challenge':trial['ref'],'seed':seed,'level':level.fingerprint(),
           'rounds':rounds,'round':0,'results':[],'created':now(),'expected_model':expected_model}
        STOP.clear()
        state(j,'connecting')
        RUNNING=j['id']
        threading.Thread(target=solve,args=(j,),name='pinch-policy-writer',daemon=True).start()
        return {'id':j['id']}
def get(jid=None):
    with LOCK:
        if not jid:
            if not ROOT.exists():return None
            latest=max(ROOT.glob('cx-*.json'),key=lambda f:f.stat().st_mtime,default=None)
            if not latest:return None
            jid=latest.stem
        if not re.fullmatch('cx-[a-f0-9]{12}',str(jid)):raise ValueError('Invalid session ID.')
        file=ROOT/(jid+'.json')
        if not file.is_file():raise ValueError('Session not found.')
        j=json.loads(file.read_text())
        if j['phase'] not in ('done','stopped','error') and RUNNING!=jid:j['phase']='interrupted'
        return j
def stop(jid):
    with LOCK:
        if not jid or RUNNING!=jid:raise ValueError('No matching session in progress.')
        STOP.set()
        return {'stopping':True}
