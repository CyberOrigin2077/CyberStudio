"""F501 short physical trials. A role requests one operation at a time.
Only immutable registered artifacts may cross from training to assessment.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import env as E, work as W
from .recipes import BY_ID

LABEL = {'baseline':'按原指令重新积分', 'train':'训练接触反馈控制器', 'evaluate':'同扰动配对复验'}
PHASE = {'baseline':'diagnose','train':'train','evaluate':'audit'}
LIMIT = '只验证在手承托与扣压短窗。未验证取枪、点亮、放回、拉椅或真机。'
DYN = 'dynamics'


def spec_for(s, a):
    recipe=s.get('config',{}).get('recipe','press')
    task=BY_ID[recipe]
    if s.get('scope')!=DYN or task.remote or task.asset not in s['assets']:
        raise ValueError('请以 scope=dynamics 和 task=01_ignite 新建项目')
    op=a.action
    inputs={'snapshot':s['assets'][task.asset]}
    config={}
    completed={j['action'] for j in s['jobs'] if j['status']=='succeeded'}
    if 'evaluate' in completed:
        raise ValueError('已查看留出结果，本项目只可审核与结案，不能用留出反馈继续选参。')
    if op!='baseline' and 'baseline' not in completed:
        raise ValueError('先执行 baseline 核对本项目的原控制')
    if op!='evaluate' and a.policy_id:
        raise ValueError('只有 evaluate 接受 policy_id')
    if op!='train' and (a.mode or a.iterations):
        raise ValueError('只有 train 可以设反馈通道和迭代次数')
    if op=='train':
        if sum(j['action']=='train' for j in s['jobs'])>=2:
            raise ValueError('已用完本次局部训练预算，请复验或结案。')
        if a.mode and a.mode not in task.modes:
            raise ValueError('本任务支持的反馈通道为 '+', '.join(task.modes))
        maximum=s['config'].get('max_iterations',s['config']['iterations'])
        n=a.iterations or maximum
        if n>maximum:raise ValueError(f'本项目每次最多 {maximum} 轮')
        config.update(iterations=n,mode=a.mode or s['config']['mode'])
    if op=='evaluate':
        parent=W.by_output(s,a.policy_id,'policy')
        if parent['action']!='train' or parent['delegation']==a.delegation_id:
            raise ValueError('请另行委派复验，使用本次训练产生的反馈策略')
        inputs['policy']='artifact:'+a.policy_id
    family='dynamic' if recipe=='press' else recipe
    node=W.node('work','ext.f501.'+family+'-'+op+'@0.1.0',inputs,**config)
    return dict(schema_version='RunSpec.v1',title=LABEL[op],nodes=[node],seed={'train':17,'baseline':0,'evaluate':911}[op],
                tags={'studio':s['id'],'delegation':a.delegation_id},conditions={'selected_scope':recipe})


def _path(svc,aid,expected=None):
    record=svc.artifact(aid)
    if record['stale'] or not record['integrity']['ok'] or (expected and expected!=record['sha256']):
        raise ValueError('物理实验文件已变化或校验失败')
    return svc.store.cas.path_for(record['sha256'])


def _trajectory(path,folder,recipe='press'):
    import numpy as np
    with np.load(path,allow_pickle=False) as data:
        q,forces,seeds=data['qpos'],data['forces'],data['seed']
        n,dim,channels,dt={'press':(300,89,7,.002),'release':(600,89,7,.002),'chair':(736,88,5,.020)}[recipe]
        if q.shape!=(10,n,dim) or forces.shape!=(10,n,channels) or not np.isfinite(q).all() or not np.isfinite(forces).all():
            raise ValueError('配对仿真回放缺失或形状不符')
        if not np.array_equal(seeds,np.repeat(np.arange(911,916),2)) or data['variant'].tolist()!=['baseline','trained']*5:
            raise ValueError('留出复验的对照或种子未配对')
        for i in range(0,len(seeds),2):
            row=dict(dt=dt,seed=int(seeds[i]),baseline=q[i].tolist(),policy=q[i+1].tolist(),
                     forces={'baseline':forces[i].tolist(),'policy':forces[i+1].tolist()})
            E.write(folder/f'trajectory-{seeds[i]}.json',row)
            if i==0:E.write(folder/'trajectory.json',row)


def _text(op,d,recipe='press'):
    if op=='train':
        return f"{d['mode']} · {d['iterations']} 轮策略搜索。只使用训练扰动。"
    a=d['baseline']
    if recipe!='press':
        txt=f"基线 {a['successes']}/{a['n']}"
        if op=='evaluate':
            b=d['trained']
            txt+=f" → 候选 {b['successes']}/{b['n']}"
        return txt+'。'+BY_ID[recipe].limits
    txt=f"原控制 {a['successes']}/{a['n']}，最大行程 {a['max_stroke_mm']:.3f} mm"
    if op=='evaluate':
        b=d['trained']
        txt+=f"。反馈控制 {b['successes']}/{b['n']}，最大行程 {b['max_stroke_mm']:.3f} mm"
    return txt+'。'+LIMIT


def step(svc,s,a):
    recipe=s['config'].get('recipe','press')
    doc=W.can_run(svc,s,a.delegation_id)
    op=a.action
    spec=spec_for(s,a)
    plan=svc.plan(spec)
    if not plan['ok']:raise ValueError(str(plan['errors'])[:600])
    fields=dict(phase=PHASE[op],source='MuJoCo · 本机仿真',delegation=a.delegation_id)
    job={'action':op,'delegation':a.delegation_id,'reason':a.reason,'status':'submitted','outputs':{},
         'policy_id':a.policy_id,'config':spec['nodes'][0]['config']}
    s['jobs'].append(job)
    W.event(s,doc['role'],'提交 · '+LABEL[op],a.reason,**fields)
    try:
        sub=svc.run(spec,project_id=s['project_id'],detach=False)
        rid=job['run_id']=sub.get('run_id')
        if not rid:raise ValueError(str(sub.get('errors','缺少运行回执'))[:480])
        rec=svc.store.run(rid)
        res=rec.get('result') or sub.get('result') or {}
        if rec['status']!='succeeded':raise ValueError(str(res.get('failure') or rec['status'])[:480])
        outs=job['outputs']={k.removeprefix('work.'):v for k,v in res['outputs'].items()}
        report=svc.store.read_json(outs['report'])
        if report.get('evidence_kind')!='sim' or report['action']!=op or report.get('task_success') is not None:
            raise ValueError('实验类型与回执不一致')
        if op=='evaluate':
            _trajectory(_path(svc,outs['replay']),E.run_path(s['id']),recipe)
            # If several candidates were tried, always display the one actually re-evaluated.
            fit=W.by_output(s,a.policy_id,'policy')
            s[DYN]['train']=svc.store.read_json(fit['outputs']['report'])
        job['status']='succeeded'
        s[DYN][op]=report
        if op in ('train','evaluate'):
            selected=s[DYN]['train']
            s['config'].update(mode=selected['mode'],iterations=selected['iterations'],epochs=selected['iterations'])
        W.event(s,doc['role'],LABEL[op]+' · 已完成',_text(op,report,recipe),artifact=rid,**fields)
        summary={k:v for k,v in report.items() if k not in ('history','files','inputs','trace')}
        return dict(project_id=s['project_id'],run_id=rid,outputs=outs,result=summary,
                    evidence_kind='sim',task_success=None,limits=BY_ID[recipe].limits)
    except Exception as exc:
        job.update(status='failed',error=str(exc)[:480])
        W.event(s,doc['role'],'中断 · '+LABEL[op],job['error'],tag='alert',**fields)
        raise


def finish(svc,s,a):
    if a.training_run:
        if W.pending_handoffs(s):raise ValueError('交回任务仍未收到接手回报')
        done={j['run_id']:j for j in s['jobs'] if j['status']=='succeeded'}
        train=done.get(a.training_run,{})
        check=done.get(a.inspection_run,{})
        if (train.get('action')!='train' or check.get('action')!='evaluate'
                or check['policy_id']!=train['outputs']['policy']):
            raise ValueError('请选择本项目实际配对的训练和动力学复验运行')
        reports=list(s['reports'].values())
        if not any(r['delegation_id']==s['root']['delegation_id'] and r['status'] in ('partial','done') for r in reports):
            raise ValueError('负责人需要先提交本轮回报')
        for job in (train,check):
            if not any(r['delegation_id']==job['delegation'] and job['run_id'] in r['runs'] and r['status'] in ('partial','done') for r in reports):
                raise ValueError('执行者和复验者需分别在回报中引用本轮真实运行')
        reviews=[r for r in reports if r['role']=='audit' and {a.training_run,a.inspection_run}<=set(r['runs'])]
        if not reviews or reviews[-1]['status']!='done' or reviews[-1].get('review_verdict')!='accept_dynamics':
            raise ValueError('需由 audit 在同一回报中引用两项运行，并明确给出 accept_dynamics 核对证据完整性')
        t,c=train['outputs'],check['outputs']
        meta,review=[svc.store.read_json(out['report']) for out in (t,c)]
        if meta['snapshot_sha256']!=review['snapshot_sha256'] or meta['policy_sha256']!=review['policy_sha256']:
            raise ValueError('训练和复验的场景或反馈参数不一致')
        files={'policy.npz':_path(svc,t['policy'],meta['policy_sha256']),'history.json':_path(svc,t['history']),
               'replay.npz':_path(svc,c['replay'])}
        for name,source in files.items():shutil.copyfile(source,E.run_path(s['id'])/name)
        s.update(selected={'training':a.training_run,'inspection':a.inspection_run},sha256=meta['policy_sha256'],
                 artifacts={'policy':t['policy'],'history':t['history'],'replay':c['replay'],'report':c['report']})
    task=BY_ID[s['config'].get('recipe','press')]
    conclusion=a.conclusion+' '+task.limits
    note=svc.memory_add('note','F501 · '+task.title+' · '+s['id'],conclusion,project_id=s['project_id'])
    s.update(status='done' if a.training_run else 'stopped',conclusion=conclusion,memory_id=note['item_id'])
    E.write(E.run_path(s['id'])/'memory.json',dict(item_id=s['memory_id'],project_id=s['project_id'],
            conclusion=conclusion,runs=s.get('selected'),task_success=None,scope=task.key,evidence_kind='sim'))
    W.event(s,E.LEAD,'已保存本轮物理证据',conclusion,phase='memory',source='研究记忆',artifact=s['memory_id'])
    return W.status(s)|dict(memory_id=s['memory_id'],sha256=s.get('sha256'),artifacts=s.get('artifacts',{}))


def demo_run(iterations=6,mode='both',*,notify=print,on_open=None,client=None,recipe="press"):
    """Example decision path. Real hosts use the same individual tools in their own order."""
    task=BY_ID[recipe]
    if task.remote:
        raise ValueError('离线演练仅限本机')
    if client is None:
        from .gateway import SessionGateway
        from . import selection
        session='demo-'+E.make_id()
        if recipe!='press':
            setup=selection.create('本机演练','Apollo','CyberHand','local',task.option,recipe=recipe)
            session=setup['id']
            selection.approve(session)
            iterations=min(iterations,task.iterations)
        client=SessionGateway('本机演练',session)
        client.client={'name':'cyberstudio-physical-example','version':'1'}
    def call(name,/,**args):
        out=client.call(name,args)
        if not out['ok']:raise ValueError(out['error']['message'])
        return out['result']
    info=call('studio_open',goal=task.goal,
              task=task.task,scope='dynamics',iterations=iterations,mode=mode)
    folder=E.run_path(info['session'])
    pid=info['project_id']
    if on_open:on_open(info)
    notify('本机仿真 · '+info['dashboard'])
    cards=[]
    def assign(role,title,why,based=None,back=False):
        notify('CyberAgent → '+E.ROLES[role]+'   '+title)
        receipt=call('team_delegate',project_id=pid,from_instance=info['lead_instance_id'],
                delegation=dict(role=role,objective=title,why=why,lessons_considered=cards,
                                budget=dict(runs=0 if role=='audit' else 1,cpu_minutes=3,tool_calls=30,gpu_hours=0),
                                based_on=[based] if based else []))
        did=receipt['delegation_id']
        if back:call('studio_decide',project_id=pid,report_id=based,decision='accept',reason=why,next_delegation_id=did)
        return did
    def run(did,op,reason,**args):
        item=call('studio_dynamics',delegation_id=did,action=op,reason=reason,**args)
        notify('  '+item['run_id']+' · '+_text(op,item['result'],recipe))
        return item
    def report(did,text,runs,audit=False,back=None):
        return call('team_report',delegation_id=did,**({'review_verdict':'accept_dynamics'} if audit else {}),
                    report=dict(status='done',work_done=text,results=[text],uncertainty=[task.limits],hand_back=back,
                                evidence={'runs':runs},lessons_used=[dict(item_id=mid,verdict='considered',
                                note='按固定脚本核验接触和同扰动对照，未测经验本身的因果贡献。') for mid in cards]))['report_id']
    try:
        call('skill_read',name='team-protocol')
        call('skill_read',name='dynamics-research')
        found=call('memory_search',tags=['dynamics'],task=task.task,robot='Apollo',scene='F501',limit=4)
        for card in found:
            call('memory_search',item_id=card['item_id'])
            cards.append(card['item_id'])
            notify('  经验 · '+card['title'])
        d=assign('physics-diag','复算无扰动基线','仅初始化一次位姿与速度，逐步检查接触与支撑。')
        base=run(d,'baseline','冻结控制与场景，核对末态和接触。')
        data=base['result']
        msg=f"运动重算与归档末帧目标物位置差 {data['archive_end_error_mm']:.3f} mm。"
        if not data['baseline']['successes']:
            report(d,msg+'标称基线未通过，先查状态、模型及控制时序。',[base['run_id']])
            call('studio_finish',project_id=pid,conclusion=msg+'未通过基线，暂停训练。')
            return E.read(folder/'run.json')
        pre=report(d,msg+'标称基线通过。检验控制偏置下能否保持。',[base['run_id']],back='cyber-mimic')
        d=assign('cyber-mimic','训练反馈参数','只改局部反馈，保留固定指令及动作偏置作对照。',pre,True)
        call('skill_read',name='training-handoff')
        fit=run(d,'train','按物理回报更新反馈增益。限制在开发扰动上选择候选。',iterations=iterations,mode=mode)
        pre=report(d,'已训练并保存反馈参数，下一步重载候选核对。',[fit['run_id']])
        d=assign('physics-eval','留出配对复验','同一偏置下分别积分原控制与反馈控制，核对退化。',pre)
        assessment=run(d,'evaluate','独立重载策略，不在留出样本选参。',policy_id=fit['outputs']['policy'])
        data=assessment['result']
        rows=data['episodes']
        pairs=list(zip(rows[::2],rows[1::2]))
        gains=[x['seed'] for x,y in pairs if not x['success'] and y['success']]
        losses=[x['seed'] for x,y in pairs if x['success'] and not y['success']]
        def reason(y):
            if recipe=='press':
                return '、'.join(k for k,v in [('承托中断',y['support_rate']<1),('超行程',y['overtravel_steps']>0),
                    ('未有效扣压',not y['press_steps'])] if v)
            if recipe=='chair':
                return f"外移 {y['outward_mm']:.1f} mm，撤手峰值 {y['last_second_peak_n']:.2f} N"
            return f"落点误差 {y['position_error_mm']:.1f} mm，漂移 {y['tail_drift_mm']:.2f} mm"
        fail=[str(y['seed'])+'（'+reason(y)+'）' for x,y in pairs if not y['success']]
        aa,bb=data['baseline'],data['trained']
        note=(f"局部留出通过 {aa['successes']}/{aa['n']} → {bb['successes']}/{bb['n']}。"
              f"救回 {len(gains)} 组，退化 {len(losses)} 组。")
        if fail:note+='未通过 '+ '、'.join(fail)+'。'
        if bb['successes']<=aa['successes'] or losses:note+='保留对照，不替换原控制。'
        else:note+='仅保留候选，需在未参与开发的条件下复验。'
        ids=[fit['run_id'],assessment['run_id']]
        pre=report(d,note,ids)
        d=assign('audit','核对两组实验记录','分开报告局部仿真与任务完成情况。',pre)
        call('skill_read',name='audit-checklist')
        if (data['train_seeds']!=fit['result']['train_seeds'] or set(data['train_seeds']) & set(data['holdout_seeds'])
                or fit['result']['policy_sha256']!=data['policy_sha256'] or len(pairs)!=5):
            raise ValueError('种子或策略复核不一致')
        report(d,'策略、种子、运行编号一致。'+note,ids,audit=True)
        report(info['root_delegation_id'],note,ids)
        call('studio_finish',project_id=pid,conclusion=note,training_run=ids[0],inspection_run=ids[1])
        notify(note)
        return E.read(folder/'run.json')
    except Exception as exc:
        with E.locked(folder):
            state=E.read(folder/'run.json')
            state.update(status='error',error=str(exc)[:450])
            W.save(state)
        raise

