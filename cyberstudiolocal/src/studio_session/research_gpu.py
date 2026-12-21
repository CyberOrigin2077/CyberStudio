"""Bounded, agent-selected T2a jobs. No remote actions on selection, status, or a plan."""
from __future__ import annotations

import json
from . import env as E, work as W, gpu_remote as remote, gpu_job as J, selection

COST={'train':2.0,'eval':.5,'recheck':.5}
ROLE={'train':'cyber-mimic','eval':'physics-eval','recheck':'physics-eval'}
ACTIVE={'reserved','running','interrupted'}


def kind(action):
    return 'train' if action in J.TRAINERS else action


def delegate(svc,doc,s=None,parent=None):
    """Apply the terminal grant only to training or evaluation assignments in this project."""
    role=doc.get('role')
    if role not in ROLE.values():return
    if not doc.get('permissions'):
        base=svc.team_role(role)['doc']['permissions']
        doc['permissions']={**base,'may':list(dict.fromkeys(base['may']+['run.gpu']))}
    budget=doc.setdefault('budget',{})
    budget.setdefault('runs',1)
    if s and s['gpu'].get('version')==2:
        from . import adaptive
        adaptive.allocate(s,doc,parent)
        available=adaptive.remaining(s['gpu'])/3600
        budget.setdefault('gpu_hours',available if role=='cyber-mimic' else min(.5,available))
    else:
        budget.setdefault('gpu_hours',2 if role=='cyber-mimic' else .5)


def _training(s):
    return next((j for j in s['gpu']['jobs'] if j['action'] in J.TRAINERS),None)


def _job_view(job):
    return dict(job_id=job['id'],**job,task_success=None,limits=J.LIMIT)


def _check(setup,s):
    if (not setup.get('approved') or setup.get('state')!='active' or s['scope']!='gpu'
            or setup.get('recipe')!='pickup' or s['host_session']!=setup['id']
            or setup['project_id']!=s['project_id'] or setup['active_run']!=s['id']):
        raise ValueError('仅在终端确认开始研究的当前 T2a 项目内允许远端操作')
    W.pending(s)
    return remote._selection(setup['id'],check_files=True)[0]


def _poll(svc,s,cfg,key):
    if s['gpu'].get('version')==2:
        from .adaptive import poll
        return poll(svc,s,cfg,key)
    job=next((j for j in s['gpu']['jobs'] if j['id']==key),None)
    if not job:raise ValueError('作业不属于当前项目')
    if job['status'] not in ACTIVE:return _job_view(job)
    raw=remote._read(key,cfg)
    if (raw.get('session')!=s['host_session'] or raw.get('project')!=s['project_id']
            or raw['job']!=job['action'] or raw.get('parent')!=job.get('parent')):
        raise ValueError('作业、父策略或会话不匹配')
    try:
        if raw['status']=='failed':raise ValueError('远端作业已失败')
        info=raw if raw['status']=='completed' else remote.collect(key,expected_profile=cfg)
    except Exception as exc:
        failed=remote._read(key,cfg)['status']=='failed'
        job['status']='failed' if failed else 'interrupted'
        W.event(s,job['role'],'作业失败' if failed else '等待恢复连接',
                '保留作业编号与现场，不重新提交。',tag='alert',artifact=key)
        raise ValueError('远端未取得有效完成回执，请核对本作业状态') from exc
    if info['status']!='completed':
        recovered = job['status']=='interrupted'
        job.update(status='running',last_checked=E.stamp())
        for key_name in ('iteration','sim_steps'):
            number=remote._counter(info.get(key_name))
            if number is not None:
                job[key_name]=number
        if recovered:
            W.event(s,job['role'],'已恢复原作业进度同步','未新建作业。首条训练记录写入前不显示轮数。',phase='train',artifact=key)
        else:
            W.save(s)
        return _job_view(job)
    summary=info['summary']
    if job['action']=='recheck':
        parent=_training(s)
        if not parent or parent['id']!=job['parent'] or raw.get('parent_receipt_sha256')!=parent.get('receipt_sha256'):
            raise ValueError('未绑定到所选训练和权重')
    material=dict(job=key,project=s['project_id'],action=job['action'],summary=summary,
                  sha256=info['receipt_sha256'],parent=job.get('parent'),evidence_kind='sim',task_success=None)
    note=svc.memory_add('note','T2a · '+job['action']+' · '+key,json.dumps(material,ensure_ascii=False),project_id=s['project_id'])
    job.update(status='completed',summary=summary,receipt_sha256=info['receipt_sha256'],memory_id=note['item_id'])
    if kind(job['action'])=='train':
        job.update(iteration=J.TRAIN['iterations'],sim_steps=summary['steps'])
    W.event(s,job['role'],'GPU 回执已核验 · '+job['action'],'本轮证据 '+note['item_id'],phase='audit',artifact=key)
    return _job_view(job)


def _submit(svc,s,cfg,a):
    if not a.delegation_id or not a.reason or not a.job:raise ValueError('提交需给出 job、delegation_id 和 reason')
    action=a.job
    group=kind(action)
    jobs=s['gpu']['jobs']
    prior=next((j for j in jobs if kind(j['action'])==group),None)
    if prior:
        if prior['delegation']==a.delegation_id and prior['action']==action:return _job_view(prior)
        raise ValueError('本项目该项预算已分配，禁止重复提交')
    if any(j['status'] in ACTIVE for j in jobs):
        raise ValueError('已有未完成作业，请先查询该作业')
    if any(j['status']=='failed' for j in jobs):raise ValueError('已有失败作业，请记录阻塞原因')
    doc=W.can_run(svc,s,a.delegation_id,'run.gpu')
    if doc['role']!=ROLE[group] or (doc['budget'].get('gpu_hours') or 0)<COST[group]:
        raise ValueError(f"此操作需要 {ROLE[group]} 的单独委派与 {COST[group]} GPU 小时预算")
    fit=_training(s)
    if group=='recheck' and (not fit or fit['status']!='completed'):
        raise ValueError('必须先取得本会话训练回执')
    if group=='eval' and fit:raise ValueError('训练前检查只能在选定训练策略之前执行')
    remote._preflight(cfg)
    job=dict(action=action,role=doc['role'],delegation=a.delegation_id,reason=a.reason,
             status='reserved',iteration=None,sim_steps=None)
    if group=='recheck':job['parent']=fit['id']
    def reserve(key):
        # Persist before SSH launch. Loss of the acknowledgement must never submit a second job.
        job['id']=key
        record=remote._read(key,cfg)
        record.update(session=s['host_session'],project=s['project_id'])
        E.write(remote._file(key),record)
        jobs.append(job)
        W.event(s,doc['role'],'提交 GPU 作业 · '+action,a.reason,phase='train' if group=='train' else 'audit',
                artifact=key,delegation=a.delegation_id)
    try:
        remote.submit(action,execute=True,parent=job.get('parent'),before_launch=reserve,expected_profile=cfg,
                      max_seconds=int(COST[group]*3600))
    except Exception as exc:
        if 'id' in job:
            job['status']='interrupted'
            W.save(s)
        raise ValueError('服务器未确认启动，请保留已有作业编号并核查连接。') from exc
    job['status']='running'
    W.save(s)
    return _job_view(job)


def dispatch(svc,setup,request):
    from . import adaptive
    modern=bool(setup.get('gpu_seconds'))
    if not modern and (request.job=='probe' or request.model_fields_set-{'job','action','delegation_id','reason','job_id'}):
        raise ValueError('旧会话保留原授权。请新建自主研究后再选择历史策略。')
    if request.action in ('check','plan'):
        selection.validate(setup)
        if modern:return adaptive.plan(setup)
        return dict(executed=False,actions=list(J.ACTIONS),training=J.TRAIN,evaluation=J.EVAL,
                    limits=J.LIMIT,budget='仅一种配方、最多一次原权重评测和一次重评。提交时检查空闲卡。')
    if not setup.get('active_run'):
        if request.action=='results':return {'status':'no_results','executed':False}
        raise ValueError('须先建立本次任务的研究项目')
    folder=E.run_path(setup['active_run'])
    with E.locked(folder):
        s=E.read(folder/'run.json')
        if s['host_session']!=setup['id'] or s['project_id']!=setup['project_id']:raise ValueError('项目不匹配')
        if request.action=='results':return s['gpu']
        cfg=_check(selection.read(setup['id']),s)
        if modern:
            if s['gpu'].get('version')!=2 or s['gpu']['budget']['seconds']!=setup['gpu_seconds']:
                raise ValueError('项目与终端授权不匹配')
            if request.action=='reference':
                return adaptive.reference([e.model_dump() for e in (request.edits or [])], request.sample)
            if request.action=='inspect':
                return adaptive.inspect(s,cfg,request.job_id)
            if request.action=='submit':
                return adaptive.submit(svc,s,cfg,request)
        if request.action=='poll':
            return _poll(svc,s,cfg,request.job_id)
        if request.action=='submit':
            return _submit(svc,s,cfg,request)
        raise ValueError('未知实验请求')


def validate_report(s,did,evidence,verdict):
    jobs=s['gpu']['jobs']
    if any(j['delegation']==did and j['status'] in ACTIVE for j in jobs):
        raise ValueError('请等待真实回执再提交该委派的回报')
    if verdict=='accept_dynamics':
        ids={j.get('memory_id') for j in jobs if kind(j['action']) in ('train','recheck') and j['status']=='completed'}
        if s['gpu'].get('version')==2:
            from .adaptive import pair
            ids={j['memory_id'] for j in pair(s)}
        if len(ids)!=2 or not ids.issubset(evidence.get('memory',[])):
            raise ValueError('审核需同时引用本次训练、重评的两个 evidence.memory 编号')


def finish(svc,s,a):
    jobs=s['gpu']['jobs']
    modern=s['gpu'].get('version')==2
    if not modern and (a.training_run or a.inspection_run):raise ValueError('T2a 按本会话回执结案，无需 CPU 运行编号')
    if any(j['status'] in ACTIVE for j in jobs):raise ValueError('仍有在途作业，暂不能结案')
    pair=[j for j in jobs if j['status']=='completed' and kind(j['action']) in ('train','recheck')]
    if modern:
        from . import adaptive
        pair=adaptive.pair(s)
        if a.training_run and [a.training_run,a.inspection_run]!=[j['id'] for j in pair]:
            raise ValueError('结案须指定同一策略的训练、正式复验编号')
    reports=list(s['reports'].values())
    root=s['root']['delegation_id']
    if not any(r['delegation_id']==root for r in reports):raise ValueError('先提交根委派回报')
    if len(pair)==2:
        if W.pending_handoffs(s):raise ValueError('请补齐接手回报')
        proof={j['memory_id'] for j in pair}
        for j in pair:
            if not any(r['delegation_id']==j['delegation'] and j['memory_id'] in r['memory'] and
                       r['status'] in ('partial','done') for r in reports):
                raise ValueError('需由训练与评测委派分别引用各自的 evidence.memory')
        decisions=[r for r in reports if r['role']=='audit' and proof<=set(r['memory'])]
        if not decisions or decisions[-1]['status']!='done' or decisions[-1]['review_verdict']!='accept_dynamics':
            raise ValueError('等待审核同时核对训练与评测回执')
    if modern and pair:
        fit,check=pair
        s['selected']=dict(training=fit['id'],inspection=check['id'],
                           checkpoint=check['spec']['source_iteration'],sha256=check['spec']['source_sha256'])
        s['gpu']['selected']=s['selected']
    text=a.conclusion+' '+J.LIMIT
    note=svc.memory_add('note','T2a 研究 · '+s['id'],text,project_id=s['project_id'])
    s.update(status='done' if len(pair)==2 else 'stopped',memory_id=note['item_id'],conclusion=text)
    E.write(E.run_path(s['id'])/'memory.json',dict(item_id=note['item_id'],project_id=s['project_id'],
            selected=s.get('selected'),receipts=[j['memory_id'] for j in jobs if j.get('memory_id')],conclusion=text,task_success=None))
    W.event(s,E.LEAD,'研究记录已保存',text,phase='memory',artifact=note['item_id'])
    return W.status(s)|{'memory_id':note['item_id']}


def follow_existing(session, key):
    """Synchronise one already submitted job. Never activate a host or submit another job."""
    import time
    from contextlib import closing
    from cyberstudio.service import Cyber
    E.bind()
    E.run_path(key)
    original=selection.read(session)
    if (not original or original.get('recipe')!='pickup' or not original.get('approved')
            or not original.get('active_run') or original['state']!='returned'):
        raise ValueError('仅可接回已离开终端的取枪训练')
    folder=E.run_path(original['active_run'])
    cfg,_=remote._selection(session,check_files=True)
    previous=None
    errors=0
    with remote._exclusive(folder/('observer-'+key+'.json')), closing(Cyber(role='researcher',session=session)) as svc:
        while True:
            with E.locked(folder):
                row=selection.read(session)
                if row!=original:
                    print('终端已接管或会话已变化，停止旁路同步。',flush=True)
                    return
                s=E.read(folder/'run.json')
                if (s['status']!='running' or s['scope']!='gpu' or s['host_session']!=session
                        or s['project_id']!=row['project_id'] or s['id']!=row['active_run']):
                    raise ValueError('项目已结束或身份变化')
                try:
                    data=_poll(svc,s,cfg,key)
                    errors=0
                except ValueError:
                    if remote._read(key,cfg).get('status')=='failed' or errors>=3:
                        raise
                    errors+=1
                    data=None
                if data:
                    status=(data['status'],data.get('iteration'),data.get('sim_steps'))
                    if previous!=status:
                        print(E.stamp(),key,*status,flush=True)
                        previous=status
                    if data['status'] not in ACTIVE:
                        return
            time.sleep(20)

