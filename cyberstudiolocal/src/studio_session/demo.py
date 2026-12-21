"""Scripted example client. No LLM is involved. Uses the same tools and CAS as stdio sessions."""
from __future__ import annotations
from . import env as E
from .gateway import SessionGateway

def run(task='all', method='event', epochs=80, ref='review', notify=print, *, on_open=None, goal=None):
    gw=SessionGateway('本机演练','demo-'+E.make_id())
    gw.client={'name':'cyberstudio-local-demo','version':'1'}
    def call(name,/,**args):
        r=gw.call(name,args)
        if not r['ok']:raise ValueError(r['error']['message'])
        return r['result']
    info=call('studio_open',scope='kinematic',task=task,method=method,epochs=epochs,ref=ref,goal=goal or E.PROMPTS[task])
    pid=info['project_id'];lead=info['lead_instance_id'];folder=E.locate(pid)
    if on_open:on_open(info)
    notify('实验室   '+info['dashboard'])
    def delegate(role,title,why,refs=(),back=None,runs=2):
        notify('CyberAgent → '+E.ROLES[role]+'   '+title)
        d=call('team_delegate',project_id=pid,from_instance=lead,delegation={
              'role':role,'objective':title,'why':why,'based_on':list(refs),'rationale':why,
              'budget':{'runs':runs,'cpu_minutes':3 if runs else 0,'tool_calls':30,'gpu_hours':0}})
        if back:call('studio_decide',project_id=pid,report_id=back,decision='accept',next_delegation_id=d['delegation_id'],reason=why)
        return d['delegation_id']
    def step(did,action,reason,**kwargs):
        r=call('studio_step',delegation_id=did,action=action,reason=reason,**kwargs)
        notify(f"  {r['run_id']}   {reason}")
        return r
    def report(did,title,runs,back=None,used=(),audit=False):
        notify('  '+title[:140])
        return call('team_report',delegation_id=did,**({'review_verdict':'accept_kinematics'} if audit else {}),report={'status':'done','work_done':title,'results':[title],
          'evidence':{'runs':runs},'hand_back':back,'uncertainty':['仅开发集运动学复算，无真实任务成功证据'],
          'lessons_used':[{'item_id':m,'verdict':'considered','note':'本机规则演练读取，未做经验增益测试'} for m in used]})['report_id']
    def skill(name):call('skill_read',name=name)
    try:
        skill('team-protocol')
        chosen=[]
        for k in E.stage_names(task):
            cards=call('memory_search',task=k,scene='F501',robot='Apollo',limit=4)
            if cards:
                item=cards[0]['item_id']
                call('memory_search',item_id=item)
                chosen.append(item)
                notify('  经验 · '+cards[0]['title'])
        d=delegate('physics-diag','检查示范的几何事件','先检查时间顺序与动作缺口，再决定是否改参考。',runs=1)
        skill('physical-diagnosis')
        diag=step(d,'diagnose','定位最早可观测异常')
        hits=[k+' · '+str(v['id'])+' F'+str(v['first']) for k,v in diag['result'].items() if v.get('id')]
        repair=bool(hits) and ref=='review'
        pre=report(d,'；'.join(hits) or '未发现已定义的违规', [diag['run_id']],'cyber-scribe' if repair else None,chosen)
        reference=None
        if repair:
            why='检测到 '+', '.join(hits)+'。仅改允许窗口，保留原版与否决理由。'
            d=delegate('cyber-scribe','尝试局部候选',why,[pre],pre,1)
            skill('reference-repair-and-regression')
            patch=step(d,'repair','修复局部接触候选并检查窗口外变化')
            if patch['result']['accepted']:reference=patch['outputs']['reference']
            pre=report(d,' '.join(t['reason'] for t in patch['result']['tasks'].values())+
                      (' 使用局部候选。' if reference else ' 保留原始种子。'),[patch['run_id']])
        trials=[]
        for index in range(2):
            why=('用已选参考进行运动学模仿，确认短时接触能否保留。' if not index else
                 '首轮拟合丢失关键时序或引入额外接触。保持参考、留出和每轮预算，改用容量更高的局部表示。')
            d=delegate('cyber-mimic','局部拟合复试' if index else '首次训练',why,[pre],pre if index else None,1)
            skill('training-handoff')
            fit=step(d,'train',why,method=method,epochs=epochs,refine=bool(index),reference_id=reference)
            info_m=fit['result']
            pre=report(d,f"第 {epochs} 轮 · 留出帧平均关节误差 {info_m['final']['holdout_deg']:.4f}° · {info_m['model']}",[fit['run_id']])
            d=delegate('physics-eval','回读策略并检查预测动作','同时核对重建估计与工作参考。',[pre],runs=1)
            check=step(d,'inspect','按实际权重重算姿态，并核对双轨几何事件。',policy_id=fit['outputs']['policy'],poses_id=fit['outputs']['poses'])
            ev=check['result']
            flags={(k,v) for k,m in ev['checks'].items() for v in m['violations']}
            occurred={(k,name) for k,m in ev['checks'].items() for name,val in m['statuses'].items() if val=='occurred'}
            critical=any(('index_on_slider' in x or x in ('leg_push','single_hand_drag','both_armrests_contact')) for _,x in flags)
            retry=index==0 and reference and critical
            trials.append((fit['run_id'],check['run_id'],flags,occurred,ev))
            text=' · '.join(f"{k} / {name}" for k,name in sorted(flags)) or '未命中旧规格违规。仍须以双轨复验为准。'
            pre=report(d,('首轮存在退化，申请改派。' if retry else '复核记录。')+text,[fit['run_id'],check['run_id']],'cyber-mimic' if retry else None)
            if not retry:break
        pick=int(len(trials)==2 and trials[1][2]<trials[0][2] and trials[0][3]<=trials[1][3])
        fit_id,inspect_id,flags,_,v=trials[pick]
        d=delegate('audit','核实对照和版本','仅保留无新增违规、且保住已发生事件的候选。',[pre],runs=0)
        skill('audit-checklist')
        findings=[]
        for k,tracks in v['acceptance'].items():
            fields=('slider_contact_first_frame','slider_contact_proxy_first_frame') if k==E.A else ('leg_contact_frames',)
            world=tracks['T_world_object']['observations'];adjusted=tracks['T_task_object']['observations']
            if k==E.A:findings.append(f"重建轨迹单帧触滑块 F{world.get(fields[0])}，持续触滑块 F{world.get(fields[1])}，入孔和点亮未知。")
            else:findings.append(f"腿部几何接触分别为 {world.get(fields[0])} / {adjusted.get(fields[0])} 帧，施力未知。")
        conclusion=f'仅保留第 {pick+1} 次运动学拟合，任务未验收。'+''.join(findings)
        report(d,conclusion,[x for t in trials for x in t[:2]],audit=True)
        report(info['root_delegation_id'],conclusion,[fit_id,inspect_id])
        call('studio_finish',project_id=pid,conclusion=conclusion,training_run=fit_id,inspection_run=inspect_id)
        return E.read(folder/'run.json')
    except Exception as exc:
        with E.locked(folder):
            r=E.read(folder/'run.json')
            r.update(status='error',error=str(exc)[:560])
            E.write(folder/'run.json',r)
        raise

