"""Thin, project-scoped adapter over the platform. The host chooses each step.
The local JSON is a display projection, not a substitute for platform CAS or the audit ledger.
"""
from __future__ import annotations
import hashlib
import json
import time

from . import env as E
from .env import A, B, LEAD, ROLES

PHASE={'repair':'revise','train':'train','inspect':'audit','diagnose':'diagnose'}
NAMES={'repair':'局部参考修复','train':'CPU 运动学模仿','inspect':'权重回读与双轨复验','diagnose':'动作参考诊断'}

def open_project(svc,goal,task,host,method='event',epochs=80,ref='review',scope='kinematic',iterations=6,mode='both',setup=None):
    if not goal.strip() or len(goal)>450 or task not in E.TITLES:raise ValueError('请输入任务和具体目标')
    if method not in ('event','bc') or ref not in ('seed','review') or epochs not in (40,80,120):raise ValueError('训练选择不合法')
    from .recipes import BY_ID
    spec=BY_ID[setup['recipe']] if setup and setup.get('recipe') else None
    dynamic,remote=scope=='dynamics',scope=='gpu'
    assets=E.settings()['assets']
    if spec and (task!=spec.task or scope!=spec.scope or not setup.get('approved')):
        raise ValueError('项目必须匹配终端用户已确认的任务')
    if remote and (not spec or not spec.remote):
        raise ValueError('仅在终端确认取枪与按压任务后可建立 GPU 研究')
    if dynamic and ((not spec and task!=A) or (spec.asset if spec else 'dynamics') not in assets):
        raise ValueError('缺少匹配的本机动力学快照')
    if spec and (spec.remote or mode not in spec.modes):
        mode='agent' if remote else 'both'
    rid=E.make_id()
    folder=E.run_path(rid)
    folder.mkdir(exist_ok=False,parents=True)
    title=spec.title if spec else ('在手承托与扣压' if dynamic else E.TITLES[task])
    project=svc.create_project('F501 · '+title,goal,spec.criteria if spec else '使用工作台场景与平台不可变产物。')
    pid=project['project_id']
    invariants=['原始资料与验收标准只读，不外发原始素材。']
    grant=setup.get('gpu_seconds') if remote else None
    if spec:
        invariants += [spec.limits, setup['mission']['budget'], '限指定设备和场景，严格隔离选参与复验。']
    else:
        invariants += ['本机 CPU 仿真，禁止硬件和远程作业。' if dynamic else '仅运动学参考准备，不作为物理证据。']
    extra={}
    if remote:
        perm=svc.team_role(LEAD)['doc']['permissions']
        extra['permissions']={'may':list(dict.fromkeys(perm['may']+['run.gpu'])),'must_not':perm['must_not']}
    top=svc.team_delegate(pid,dict(role=LEAD,objective=goal,why='用户发起研究。按新证据决定下一步并复核。',invariants=invariants,
        success_criteria=[spec.criteria if spec else '按目标给出可追溯结果或阻塞记录'],
        budget=(dict(runs=min(grant,10000),gpu_hours=grant/3600,depth=3) if grant else
                dict(runs=20,gpu_hours=3 if remote else 0,depth=3,tool_calls=600,cpu_minutes=30)),**extra))
    x=svc.team_role(LEAD)
    st=dict(id=rid,project_id=pid,root=top,created=E.stamp(),started=time.time(),elapsed=0,
            status='running',config={'host':host,'task':task,'prompt':goal,'method':method,
                'epochs':epochs,'ref':ref,'device':'local','hand':'CyberHand','robot':'Apollo'},
            host_session=svc.principal.session,origin='demo' if host=='本机演练' else 'mcp',assets=E.settings()['assets'],events=[],
            checks={},repairs={},history=[],rounds=[],metrics=None,predicted={},jobs=[],decisions={},
            reports={},delegations={top['delegation_id']:top},task_success=None,scope=scope)
    if dynamic:
        st['config'].update(iterations=iterations,mode=mode,method='feedback',ref='Flow15',epochs=iterations)
        st['dynamics']={}
        st['evidence_kind']='sim'
    if spec:
        st['config'].update(recipe=spec.key,task_title=spec.title,mode=mode,iterations=spec.iterations,
                         max_iterations=spec.iterations,device=spec.device,server=setup['server'],gpu=setup['gpu'],
                         ref=spec.window,robot=setup['robot'],hand=setup['hand'],epochs=spec.iterations)
        st['mission']=spec.brief()
    if remote:
        st['mission']=setup['mission']
        if not grant:
            st['gpu']={'jobs':[],'budget':dict(train=1,eval=1,recheck=1,iterations=500,episodes=32)}
            st['config'].update(iterations=500,max_iterations=500,epochs=500)
        else:
            st['config'].update(iterations=None,max_iterations=None,epochs=None)
            st['gpu']=dict(version=3 if setup.get("fresh") else 2,jobs=[],budget=dict(seconds=grant,episodes=5 if setup.get("fresh") else 32),
                           available_seconds=grant,imported=setup.get('imported'))
        st['config']['method']='rl'
        if setup.get("fresh"):
            st.update(fresh=True,kit=setup["kit"])
            st['config']['ref']="apollo_raw.npy"
    event(st,LEAD,'研究项目已建立',goal,source='平台委派',artifact=top['delegation_id'],phase='route',role_version=x['version'])
    E.write(E.home()/'projects'/(pid+'.json'),dict(session=rid))
    return status(st)

def save(s):
    s['elapsed']=round(time.time()-s['started'],3)
    E.write(E.run_path(s['id'])/'run.json',s)
def event(s,role,title,text,*,phase='route',tag='ok',**kw):
    s['events'].append(dict(no=len(s['events'])+1,role=role,role_name=ROLES.get(role,role),
        title=str(title)[:240],text=str(text)[:1100],phase=phase,tag=tag,elapsed=round(time.time()-s['started'],2),**kw))
    save(s)
def status(s):
    dynamic=s.get('scope')=='dynamics'
    if s.get('scope')=='gpu':
        return {k:s[k] for k in ('id','project_id','scope','status','gpu','mission')} | dict(
            task=s['config']['task'],session=s['id'],goal=s['config']['prompt'],lead_instance_id=s['root']['instance_id'],
            root_delegation_id=s['root']['delegation_id'],dashboard=('index.html' if s.get("fresh") else E.url()+'/#run/'+s['id']),
            decisions=s['decisions'],pending_handoffs=pending_handoffs(s),
            unresolved=[dict(report_id=i,hand_back=r['hand_back']) for i,r in s['reports'].items() if r.get('hand_back') and i not in s['decisions']],
            conclusion=s.get('conclusion'),task_success=s.get("task_success"))
    return {'mission':s.get('mission'),'scope':s.get('scope','kinematic'),'project_id':s['project_id'],'session':s['id'],'status':s['status'],'task':s['config']['task'],
        'lead_instance_id':s['root']['instance_id'],'root_delegation_id':s['root']['delegation_id'],
        'goal':s['config']['prompt'],'training_defaults':{k:s['config'].get(k) for k in (('mode','iterations') if dynamic else ('method','ref','epochs'))},'dashboard':E.url()+'/#run/'+s['id'],
        'actions':({'baseline':'原控制重新积分','train':'局部反馈策略搜索','evaluate':'固定扰动配对复测'} if dynamic else NAMES),'recent_runs':[{k:v for k,v in j.items() if k in ('action','run_id','outputs','status','delegation')} for j in s['jobs'][-7:]],
        'unresolved':[dict(report_id=i,hand_back=r['hand_back']) for i,r in s['reports'].items() if r.get('hand_back') and i not in s['decisions']],
        'pending_handoffs':pending_handoffs(s),'decisions':s['decisions'],'conclusion':s.get('conclusion'),'task_success':None}
def record(svc,s,did):
    if did not in s['delegations']:raise ValueError('该委派不在当前项目，先用 team_delegate 或 studio_open')
    r=svc.store.q1('SELECT project_id,to_instance,doc_json FROM team_delegations WHERE delegation_id=?',(did,))
    if not r or r['project_id']!=s['project_id']:raise ValueError('委派与项目不匹配')
    return json.loads(r['doc_json'])
def pending_handoffs(s):
    received={v['delegation_id'] for v in s['reports'].values() if v['status'] in ('partial','done')}
    return [dict(report_id=rid,delegation_id=row['delegation']) for rid,row in s['decisions'].items()
            if row['decision']=='accept' and row['delegation'] not in received]
def scoped_refs(s,refs):
    allowed=set(s['reports']) | set(s['delegations']) | {x['instance_id'] for x in s['delegations'].values()}
    allowed.update(x.split(':')[-1] for x in s['assets'].values())
    for j in s['jobs']:
        if j.get('run_id'):allowed.add(j['run_id'])
        allowed.update(j['outputs'].values())
    if any(not i.startswith('mem-') and i not in allowed for i in refs):
        raise ValueError('引用的证据不在本项目；跨项目复用请引用有来源的经验编号')
def pending(s):
    if s['status']!='running':raise ValueError('项目已结案，请使用 studio_open 新建研究，或查询历史记录')
def node(node_id,op,inputs,**config):
    return dict(id=node_id,op=op,inputs=inputs,config=config,cache='off')
def by_output(s,key,slot):
    if not key:raise ValueError('请提供本项目的 '+slot+' 产物编号')
    for j in s['jobs']:
        if j.get('status')=='succeeded' and j['outputs'].get(slot)==key:return j
    raise ValueError('未找到本项目中的 '+slot+' 产物，请查 studio_status')
def spec_for(s,a):
    task=s['config']['task']
    ps=E.stage_names(task)
    ids=s['assets']
    inp=dict(package=ids['package'],task=ids[ps[0]])
    if len(ps)>1:inp['next_task']=ids[B]
    cfg={}
    if a.action=='diagnose':
        nodes=[node('observation'+str(i),'ext.physdiag.event-check@0.2.0',
                dict(package=ids['package'],task=ids[k]),preset='f501-apollo/'+k,stride=1)
                for i,k in enumerate(ps)]
    else:
        if a.action=='train':
            if a.reference_id:
                parent=by_output(s,a.reference_id,'reference')
                if not parent.get('accepted'):raise ValueError('该修复没有整体通过，请明确选择原始参考或另做候选')
                inp['reference']='artifact:'+a.reference_id
            # Host decisions may choose a smaller run than the requested maximum.
            config=s['config']
            cap=config.get('epochs',120)
            n=a.epochs if 'epochs' in a.model_fields_set else config.get('epochs',a.epochs)
            if n>cap:raise ValueError(f'单次训练超出本项目约定的 {cap} 轮')
            method=a.method if 'method' in a.model_fields_set else config.get('method',a.method)
            cfg=dict(epochs=n,method=method,refine=a.refine)
        if a.action=='inspect':
            train=by_output(s,a.policy_id,'policy')
            if a.poses_id and a.poses_id!=train['outputs']['poses']:raise ValueError('权重与快照并非同一次训练的产物')
            inp['policy']='artifact:'+a.policy_id
            inp['poses']='artifact:'+train['outputs']['poses']
        nodes=[node('work','ext.f501.'+a.action+'@0.1.0',inp,**cfg)]
    return dict(schema_version='RunSpec.v1',title=NAMES[a.action]+' · '+E.TITLES[task],nodes=nodes,seed=0,
                tags={'studio':s['id'],'delegation':a.delegation_id},conditions={'selected_scope':task})
def can_run(svc,s,did,permission='run.cpu'):
    pending(s)
    doc=record(svc,s,did)
    if doc['role']=='audit':raise ValueError('audit 只能复核，不得兼任本次实验的执行者')
    if permission not in doc['permissions']['may']:raise ValueError('该委派没有 '+permission+' 权限')
    if any(did==v['delegation_id'] for v in s['reports'].values()):raise ValueError('已交回的委派不能继续执行，需新委派')
    if any(did in j.get('replaces',[]) for j in s['delegations'].values()):raise ValueError('该委派已被替代')
    used=sum(j['delegation']==did for j in s.get('gpu',s)['jobs'])
    if (s.get('scope')!='gpu' and len(s['jobs'])>=20) or used >= (doc['budget'].get('runs') or 0):
        raise ValueError('本项目或委派运行预算已用完')
    return doc

def step(svc,s,a):
    if s.get('scope')=='dynamics':
        raise ValueError('本项目用 studio_dynamics 进行真实动力学检查。运动学准备需另开 scope=kinematic。')
    did=a.delegation_id
    doc=can_run(svc,s,did)
    if a.action!='train' and (a.reference_id or a.refine):raise ValueError('仅 train 接受参考候选与 refine 参数')
    if a.action!='inspect' and (a.policy_id or a.poses_id):raise ValueError('仅 inspect 接受策略及回放参数')
    spec=spec_for(s,a)
    plan=svc.plan(spec)
    if not plan['ok']:raise ValueError(str(plan['errors'])[:700])
    role=doc['role']
    evargs=dict(phase=PHASE[a.action],source='平台运行',delegation=did)
    event(s,role,'提交 · '+NAMES[a.action],a.reason,**evargs)
    j=dict(action=a.action,delegation=did,reason=a.reason,status='submitted',outputs={},
           reference_id=a.reference_id if a.action=='train' else None,
           policy_id=a.policy_id if a.action=='inspect' else None)
    s['jobs'].append(j);save(s)
    try:
        sub=svc.run(spec,project_id=s['project_id'],detach=False)
        if sub.get('errors') or not sub.get('run_id'):raise ValueError(str(sub.get('errors','运行提交失败')))
        rid=j['run_id']=sub['run_id']
        rec=svc.store.run(rid)
        result=rec.get('result') or sub.get('result') or {}
        if rec['status']!='succeeded':raise ValueError(str(result.get('failure') or rec['status'])[:500])
        j['status']='succeeded'
        outs=result.get('outputs',{})
        j['outputs']={k.split('.',1)[-1] if k.startswith('work.') else k:v for k,v in outs.items()}
        evargs['artifact']=rid
        if a.action=='diagnose':
            info={}
            for i,k in enumerate(E.stage_names(s['config']['task'])):
                d=svc.store.read_json(outs[f'observation{i}.report'])
                issue=d['earliest_failure'] or {}
                obs={row['id']:row.get('source_frame') for row in d['events']}
                flags={row['id']:row.get('frames_true') for row in d['forbidden'] if row['status']=='violated'}
                info[k]={'first':issue.get('source_frame'),'id':issue.get('id'),'observed':obs,'flags':flags,'order':d['order']['ok']}
                title='首个异常 · F'+str(issue['source_frame']) if issue.get('source_frame') else '没有检出明确违规'
                event(s,role,title,('几何触椅，施力未知' if issue.get('id')=='leg_push' else issue.get('why','仍需验证受力与稳定性。'))+' · 重建物体轨迹',
                      tag='alert' if issue else 'info',frame=issue.get('source_frame'),**evargs)
            s['checks']=info
        else:
            d=svc.store.read_json(outs['work.report'])
            if a.action=='repair':
                j['accepted']=d['accepted']
                info={'accepted':d['accepted'],'changed_frames':d['changed_frames'],'tasks':{}}
                for k,v in d['repairs'].items():
                    info['tasks'][k]={n:v.get(n) for n in ['accepted','window','outside_changed','reason','decision']}
                    event(s,role,v['decision'],v['reason']+' 窗外变动 '+str(v['outside_changed'])+' 帧。仅用于几何候选。',
                          frame=v['window'][0],tag='ok' if v['accepted'] else 'return',**evargs)
                s['repairs']=d['repairs']
            elif a.action=='train':
                q=d['summary']
                info={k:q[k] for k in ('first','final','model','epochs','holdout_frames')}
                info.update(sha256=d['policy_sha256'])
                event(s,role,'已保存策略 · '+str(q['epochs'])+' 轮',
                      f"同一示范的留出关节误差 {q['first']['holdout_deg']:.3f}° → {q['final']['holdout_deg']:.3f}°。物理任务待验证。",
                      **evargs)
            else:
                info={k:d.get(k) for k in ['roundtrip','checks','acceptance','task_success']}
                for k,z in d['checks'].items():
                    e=z['events']
                    point=e.get('index_on_slider') if k==A else e.get('both_armrests_contact')
                    first=z.get('earliest') or {}
                    message=('滑块接触 '+str(point)+'，组合净空 '+str(e.get('clearance')) if k==A else
                             '双手接触 '+str(point)+'，腿部接触 '+str(z['counts'].get('leg_push',0))+' 帧')
                    event(s,role,'预测复验 · '+E.TITLES[k],message+'。先查双轨差异与缺测。'+('异常 '+str(first.get('id')) if first else '没有检出不代表成功。'),
                          frame=point,tag='warn',**evargs)
        save(s)
        return dict(project_id=s['project_id'],run_id=rid,outputs=j['outputs'],result=info,evidence_kind='human',task_success=None,
                    limits='仅运动学派生；道具随参考。未验证物理接触、平衡、触发行程和任务成功。')
    except Exception as exc:
        j.update(status='failed',error=str(exc)[:480])
        event(s,role,'运行失败 · '+NAMES[a.action],j['error'],tag='alert',**evargs)
        raise

def decide(svc,s,a):
    pending(s)
    report=s['reports'].get(a.report_id)
    if not report or not report.get('hand_back'):raise ValueError('请指定该项目中带 hand_back 的回报')
    if a.report_id in s['decisions']:raise ValueError('该交回已处理')
    if a.decision=='accept':
        doc=record(svc,s,a.next_delegation_id or '')
        if any(r.get('delegation')==a.next_delegation_id for r in s['decisions'].values()):
            raise ValueError('一个接手编号只处理一条交回')
        if doc['role']!=report['hand_back'] or a.report_id not in doc['based_on']:
            raise ValueError('接手角色须与 hand_back 一致，且新委派 based_on 必须引用此回报')
    elif a.next_delegation_id:raise ValueError('暂缓或拒绝无需接手编号')
    memory=svc.memory_add('note','交回处置 · '+a.decision,
            json.dumps(a.model_dump(),ensure_ascii=False),project_id=s['project_id'])
    value=dict(decision=a.decision,reason=a.reason,delegation=a.next_delegation_id,memory=memory['item_id'])
    s['decisions'][a.report_id]=value
    event(s,LEAD,{'accept':'接受并转交','defer':'暂缓','reject':'拒绝'}[a.decision]+' → '+ROLES.get(report['hand_back'],report['hand_back']),
          a.reason,artifact=a.report_id,source='交回处置',tag='return',phase='revise')
    return value


def inspect_doc(svc,j):
    return svc.store.read_json(j['outputs']['report'])

def assess(report,task):
    """Observations for the display. Never infer closed-loop success."""
    flags=[]
    for k in E.stage_names(task):
        ck=report['checks'][k]
        flags+=ck['violations']
    return sorted(set(flags))

def export_run(svc,s,training_run,inspection_run):
    import numpy as np
    import shutil
    jobs=[x for x in s['jobs'] if x['status']=='succeeded']
    fits=[x for x in jobs if x['action']=='train']
    picked=next((f for f in fits if f['run_id']==training_run),None)
    check=next((f for f in jobs if f['action']=='inspect' and f['run_id']==inspection_run),None)
    if not picked or not check or check['policy_id']!=picked['outputs']['policy']:
        raise ValueError('必须提供同一项目的训练编号及其对应的权重复验编号')
    folder=E.run_path(s['id'])
    qo=picked['outputs']
    verification=inspect_doc(svc,check)
    report=inspect_doc(svc,picked)
    if verification.get('roundtrip') is None or verification['roundtrip']>1e-4:
        raise ValueError('缺少实际回读验证或误差超限')
    for name in ['policy','poses']:
        asset=svc.artifact(qo[name])
        if asset['stale'] or not asset['integrity']['ok'] or report[name+'_sha256']!=asset['sha256']:
            raise ValueError(name+' 已失效或摘要不匹配')
        shutil.copyfile(svc.store.cas.path_for(asset['sha256']),folder/(name+'.npz'))
    if E.sha(folder/'policy.npz')!=verification['policy_sha256']:raise ValueError('复验与导出文件不一致')
    metrics=report['summary']
    history=svc.store.read_json(qo['history'])['history']
    def binary(key,a):
        if not np.isfinite(a).all():raise ValueError('姿态含非有限数值')
        np.ascontiguousarray(a,dtype='<f4').tofile(folder/(key+'.bin'))
    with np.load(folder/'poses.npz',allow_pickle=False) as data:
        binary('reference',data['reference'])
        for n,pose in zip(data['epochs'],data['qpos']):binary(str(n),pose)
    rounds=[]
    for fit in fits:
        out=fit['outputs']
        paired=next((v for v in jobs if v['action']=='inspect' and v['policy_id']==out['policy']),None)
        if not paired:continue
        summary=inspect_doc(svc,fit)['summary']
        report_i=inspect_doc(svc,paired)
        # Only compare on the same nominated reference.
        if summary['reference_sha256']!=metrics['reference_sha256']:continue
        with np.load(svc.store.cas.path_for(svc.artifact(out['poses'])['sha256']),allow_pickle=False) as z:
            binary('trial'+str(len(rounds)),z['qpos'][-1])
        notes=[]
        for key,checked in report_i['checks'].items():
            if key==A:
                first=report_i['acceptance'][key]['T_world_object']['observations'].get('slider_contact_first_frame')
                notes.append(f'初触 {first} / 连续 {checked["events"].get("index_on_slider")}')
            else:notes.append(f'触椅 {checked["counts"].get("leg_push")} 帧')
        rounds.append(dict(name=('局部' if summary.get('refine') else '全局')+'拟合 · '+str(summary['epochs'])+'轮',
                           note=' · '.join(notes),error=summary['final']['holdout_deg'],chosen=fit==picked,
                           checks=report_i['checks'],flags=assess(report_i,s['config']['task']),model=summary['model'],
                           run=fit['run_id'],inspection=paired['run_id']))
    accepted_ref=picked['reference_id']
    repairs=inspect_doc(svc,by_output(s,accepted_ref,'reference')) if accepted_ref else {}
    export=dict(policy=qo['policy'],poses=qo['poses'],inspection=check['outputs']['details'],metrics=qo['history'])
    s.update(rounds=rounds,repairs=repairs.get('repairs',{}),changed=repairs.get('changed_frames',0),
             retry_reason=next((j['reason'] for j in fits[1:]),''),metrics=metrics,history=history,
             sha256=report['policy_sha256'],roundtrip=verification['roundtrip'],
             predicted={k:{event_name:dict(frame=v,status=doc['statuses'].get(event_name)) for event_name,v in doc['events'].items()} for k,doc in verification['checks'].items()},
             actual_ref='局部候选' if accepted_ref else '原始机器人参考',acceptance=verification['acceptance'],
             selected=dict(training=training_run,inspection=inspection_run),artifacts=export)
    E.write(folder/'metrics.json',{'summary':metrics,'history':history,'runs':rounds})

def finish(svc,s,a):
    if s['status']!='running':return status(s)
    if status(s)['unresolved']:raise ValueError('有未处理的 hand_back，请先 studio_status 核对，然后 studio_decide。')
    if bool(a.training_run)!=bool(a.inspection_run):raise ValueError('选择策略时训练和复验的编号须成对提供')
    selected=bool(a.training_run)
    if s.get('scope')=='gpu':
        from .research_gpu import finish as close_remote
        return close_remote(svc,s,a)
    if s.get('scope')=='dynamics':
        from .dynamics import finish as close_dynamic
        return close_dynamic(svc,s,a)
    if selected:
        proof={a.training_run,a.inspection_run}
        # Require an explicit review of these two actual submissions. A template alone is no evidence.
        if pending_handoffs(s):raise ValueError('接手委派缺少实际回报，请补齐或只保存未完成结论')
        reviews=[r for r in s['reports'].values() if r['role']=='audit' and proof.issubset(r['runs'])]
        audited=bool(reviews and reviews[-1]['status']=='done' and reviews[-1].get('review_verdict')=='accept_kinematics')
        if not audited:raise ValueError('请先由 audit 提交 done 审核回报，顶层 review_verdict=accept_kinematics，evidence.runs 引用待发布的训练和复验编号。审核只确认运动学证据。')
        if not any(r['delegation_id']==s['root']['delegation_id'] and r['status'] in ('done','partial') for r in s['reports'].values()):
            raise ValueError('请由主代理先对 root_delegation_id 调用 team_report，明确结果及未解决项')
        export_run(svc,s,a.training_run,a.inspection_run)
    body=a.conclusion+'\n'+('运动学权重已回读，尚无动力学成功结论。' if selected else '未选用策略。')
    note=svc.memory_add('note',E.TITLES[s['config']['task']]+' · '+s['id'],body,project_id=s['project_id'])
    s.update(status='done' if selected else 'stopped',conclusion=a.conclusion,memory_id=note['item_id'])
    E.write(E.run_path(s['id'])/'memory.json',dict(item_id=note['item_id'],project_id=s['project_id'],
            conclusion=a.conclusion,runs=s.get('selected'),verified_physics=False))
    event(s,LEAD,'研究记录已保存' if selected else '已停止，保留现场',body,phase='memory',artifact=note['item_id'],source='项目记忆')
    return status(s)|{'policy':s.get('artifacts',{}).get('policy'),'sha256':s.get('sha256'),'memory_id':note['item_id']}

