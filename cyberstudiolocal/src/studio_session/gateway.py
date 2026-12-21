"""Interactive research session backend, using the existing stdio MCP runtime.

A tool receipt records an action, not proof that a separate model ran. Claude/Codex
own model selection and spawning. This module never invokes a model.
"""
from __future__ import annotations
import hashlib
from typing import Literal

from pydantic import Field
from cyberstudio.agent import mcp_server as M, tools as T
from . import env as E, work as W, selection

INSTRUCTIONS="""如果收到 dlg- 委派号，你是被委派的专业角色。先 team_view 读委派，只做分配的工作并 team_report，勿新建项目。否则你是本机 CyberStudio 的研究负责人。先用 studio_status 查看可继续的项目，或 studio_open 写入用户目标并得到主委派号。只有用户要求研究时才运行。
通过 skill_read 读取 team-protocol 和相关技能，memory_search 用 task=01_ignite 或 02_chair、robot=Apollo、scene=F501 查询，并按 item_id 核对全文。studio_archive 可查同事归档摘要。
默认研究动力学。studio_open(task=01_ignite,scope=dynamics) 仅覆盖 Flow15 在手承托与扣压短窗。先给出 dashboard。
读 dynamics-research，查 tags=["dynamics"]。先 team_delegate，从 lead_instance_id 委派并给足 budget.runs，再使用宿主子代理，登记不能代替启动。无法启动请说明兼任。宿主可在工作区编写代码、运行调试。不要向未授权的外部服务发送原始素材。
studio_dynamics 一次一步，baseline 复算原控制。依物理证据选择训练或停止。train 调整 support/index/both 反馈，告知理由。另行委派 evaluate 并传入 policy_id，留出结果只能看一次，不能再选参。每个执行委派用 team_report 并引用自己的运行。hand_back 要由 studio_decide 处置，接受时先派匹配角色，based_on 引用原回报。
audit 完成后给 team_report 顶层 review_verdict=accept_dynamics 表示证据允许归档，不代表性能改善，须在 done 的 evidence.runs 引用实际训练和评测编号。负责人也需回报根委派，最后 studio_finish 指定 training_run 和 inspection_run，或均省略仅记录阻塞。
大规模 T2a 强化学习另走 studio_gpu，只提供预检与计划，主机执行由用户在终端发起。scope=kinematic 仅在用户要求时使用 studio_step 做参考检查、修复或拟合，导出须 accept_kinematics。禁止把任何局部结果写成点火全程或真实机器人成功。"""

class Open(T._Args):
    goal:str=Field(min_length=1,max_length=450,description="用户的一句话研究目标")
    task:Literal['01_ignite','02_chair','all']='01_ignite'
    scope:Literal['dynamics','kinematic','gpu']='dynamics'
    iterations:int=Field(6,ge=1,le=10,description='本机每次反馈搜索轮数上限')
    mode:Literal['support','index','both','arm','fingers','release']='both'
    method:Literal['event','bc']='event'
    epochs:Literal[40,80,120]=80
    ref:Literal['seed','review']='review'

class Dynamic(T._Args):
    delegation_id:str
    action:Literal['baseline','train','evaluate']
    reason:str=Field(min_length=2,max_length=400)
    mode:Literal['support','index','both','arm','fingers','release']|None=None
    iterations:int|None=Field(None,ge=1,le=10)
    policy_id:str|None=None


class Correction(T._Args):
    joint:str=Field(pattern=r'^L_J([0-9]|1[0-9]|2[0-2])$')
    start:int=Field(ge=0,le=420)
    peak:int=Field(ge=1,le=421)
    end:int=Field(ge=2,le=422)
    delta_rad:float=Field(allow_inf_nan=False)


class GPU(T._Args):
    action:Literal['check','plan','results','submit','poll','reference','inspect']
    iterations:int|None=Field(None,ge=1,description="本次新增训练轮数。由研究团队按剩余授权时间决定")
    parent_job_id:str|None=None
    checkpoint:int|None=Field(None,ge=1)
    mode:Literal['initial','resume','fork']|None=None
    options:dict[str,int|float]|None=None
    edits:list[Correction]|None=None
    sample:int|None=Field(None,ge=0,le=422)
    seconds:int|None=Field(None,ge=1)
    delegation_id:str|None=None
    reason:str|None=Field(None,min_length=2,max_length=400)
    job_id:str|None=None
    job:Literal['eval','train-base','train-contact','probe','recheck']|None=None


class Step(T._Args):
    delegation_id:str
    action:Literal['diagnose','repair','train','inspect']
    reason:str=Field(min_length=2,max_length=400,description="这次用什么观察区分哪几种原因")
    reference_id:str|None=Field(None,description="train 时可显式给 repair 的 reference 产物 ID，省略即用原种子")
    policy_id:str|None=Field(None,description="inspect 的 policy 产物 ID")
    poses_id:str|None=Field(None,description="可选，必须与 policy 来自同一 run，默认自动配对")
    method:Literal['bc','event']='event'
    epochs:int=Field(80,ge=1,le=120,description='省略时继承 studio_open 指定的单次上限，允许缩短')
    refine:bool=Field(False,description="换用参数更多的局部六邻点表示。是否值得重试由负责人选择。")

class Decide(T._Args):
    project_id:str
    report_id:str
    decision:Literal['accept','defer','reject']
    reason:str=Field(min_length=2,max_length=500)
    next_delegation_id:str|None=None

class Status(T._Args):
    project_id:str|None=None

class Finish(T._Args):
    project_id:str
    conclusion:str=Field(min_length=2,max_length=900)
    training_run:str|None=None
    inspection_run:str|None=None

class Archive(T._Args):
    section:Literal['alignment','flow15','training','chair','limitations']='limitations'

from . import lab_tools
EXT={
    'studio_lab':(lab_tools.Lab,'spend','完整任务工具。catalog 查配置，sample 读示范，geometry 验 IK，program / test 写工具。baseline、train、probe、verify 带 delegation_id 异步提交，inspect 查证据，record 登记自己跑的尝试。route 看推荐路线和走到哪一步，experience 查同事遇到过的类似现象，experience_add 记回新现象。'),
    'studio_dynamics':(Dynamic,'spend','本机 MuJoCo 实验。先 baseline，再按证据 train，最后由新委派 evaluate(policy_id) 在留出扰动配对复验。只看承托与按压。'),
    'studio_gpu':(GPU,'spend','用户在取枪任务确认开始后，按 plan 和委派提交一项作业。训练传 iterations，续训传 parent_job_id。reference(sample) 检查目标，inspect(job_id) 诊断失败。probe 为开发评估，recheck 为正式复验。'),
    'studio_open':(Open,'write','创建本机受控项目和主委派，返回项目、主实例和工作台 URL。终端已选任务时只传 goal 即可。用户确认范围由平台自动绑定。'),
    'studio_step':(Step,'spend','运行一项确定性工具并等待真实平台回执。diagnose 检查原参考，repair 生成局部候选，train 拟合姿态，inspect 回读权重并核对两套物轨。不会自行决定下一步。'),
    'studio_decide':(Decide,'write','处理 hand_back。接受需新委派的 ID、角色匹配、based_on 含原 report_id；也可说明为何暂缓或拒绝。'),
    'studio_status':(Status,'read','不给参数列项目。给 project_id 看真实运行、产物、交回状态和结果链接，支持跨会话恢复。'),
    'studio_finish':(Finish,'write','保存结论和本地记忆。训练结果需 training_run 与 inspection_run 经 audit 回报引用。没有可选策略时省略两项，仅保存结论。'),
    'studio_archive':(Archive,'read','查询同事的历史实验摘要。alignment 原始映射，training 短程学习，flow15 点火控制，chair 拉椅，limitations 局限。没有本轮结果。')
}

def archive_view(section):
    file=E.home()/'archive.json'
    if not file.is_file():raise ValueError('未配置历史包')
    def small(x):
        if isinstance(x,dict):return {k:small(v) for k,v in x.items() if k not in ('log','curve','valid_lengths')}
        if isinstance(x,list):return [small(v) for v in x[:30]]
        return x
    return {'archive_only':True,'section':section,'data':small(E.read(file)[section]),'url':E.url()+'/archive.html'}

def install():
    # Called only inside the dedicated session process.
    for key,(model,eff,desc) in EXT.items():
        T.TOOLS[key]=T.Tool(key,desc,model,eff,lambda *_:None)

class SessionGateway(M.Gateway):
    # The rest of the generic MCP suite is unchanged for normal platform users.
    hidden={'asset_register','run_submit','run_cancel','project_update'}
    instructions=INSTRUCTIONS

    def __init__(self,host,session):
        super().__init__(home=str(E.home()/'lab/var'),session=session,redact_paths=True,max_submits=0)
        self.host=host
        self.active=None
        self.setup=selection.read(session)
        if self.setup:
            if self.setup['host']!=host:
                raise ValueError('宿主与当前 CyberStudio 会话不符')
            selection.validate(self.setup)
            self.active=self.setup.get('project_id')
            scope=self.setup['scope']
            excluded={'gpu':{'studio_open','studio_step','studio_dynamics','studio_finish','studio_decide'},
                      'dynamics':{'studio_step'},'kinematic':{'studio_dynamics'}}
            if self.setup.get('recipe')=='pickup' and self.setup.get('approved'):
                excluded['gpu']={'studio_dynamics','studio_step'}
            self.hidden=self.hidden|excluded[scope]
            self.instructions=(INSTRUCTIONS if scope=='dynamics' and not self.setup.get('recipe') else INSTRUCTIONS.partition('默认研究动力学')[0])+selection.guide(self.setup)
        if self.setup and self.setup.get("fresh"):
            self.hidden=(self.hidden-{"studio_open","studio_finish","studio_decide"})|{"studio_gpu","studio_archive","studio_dynamics","studio_step"}
            self.instructions=selection.guide(self.setup)
        else:self.hidden=self.hidden|{"studio_lab"}
        install()
    def call(self,name,arguments=None,meta=None):
        # Keep only the observed host role/thread association, not its message.
        who=M.client_identity(self.client,meta or {})
        out=super().call(name,arguments,meta)
        if self.host=='Codex' and who.get('agent_instance') and who.get('parent_instance'):
            import re,json
            if re.fullmatch(r'studio-[0-9]{4}-[0-9]{6}-[0-9a-f]{6}',self.session):
                obs=E.home()/'observations'
                stamp=dict(time=E.stamp(),kind='child.tool',agent=who['agent_instance'],role='Codex')
                with E.locked(obs):
                    with (obs/(self.session+'.jsonl')).open('a') as f:print(json.dumps(stamp),file=f)
        return out

    def tool_specs(self):
        ts=[t for t in super().tool_specs() if t['name'] not in self.hidden]
        if self.setup and self.setup.get("fresh"):
            from .fresh import TOOLS
            ts=[t for t in ts if t['name'] in TOOLS]
            for t in ts:
                if t['name']=="studio_open":t["description"]="本次完整任务项目。已由终端创建，勿重复建立。"
                if t['name']=="studio_finish":t["description"]="独立审核后按 project_id 和 conclusion 结案，真实失败也可记录。"
        for t in ts:
            if t['name']=='studio_gpu' and not (self.setup or {}).get('gpu_seconds'):
                t['description']='旧授权请按 plan 的范围执行，仅传 action、job、delegation_id、reason 或 job_id。'
            if t['name']=='team_report':
                t['input_schema']['properties']['review_verdict']={
                    'type':'string','enum':['accept_dynamics','accept_kinematics','reject','insufficient'],
                    'description':'只给 audit 使用。审核完成与同意导出分开记录。accept_dynamics 核对动力学证据，accept_kinematics 仅认可姿态模型。'}
        return ts
    def _call(self,svc,name,args):
        try:
            result=self.dispatch(svc,name,args)
            if name in EXT:
                import json
                raw=T._no_local_paths(json.dumps(result,ensure_ascii=False,default=str))
                return dict(ok=True,result=json.loads(raw))
            return result
        except Exception as exc:
            return {'ok':False,'error':{'type':type(exc).__name__,'message':T._no_local_paths(str(exc))[:680]}}
    def dispatch(self,svc,name,args):
        if self.setup and self.setup.get("fresh"):
            from .fresh import TOOLS
            if name not in TOOLS:raise ValueError("本次首用不提供历史实验入口")
        if name in self.hidden:raise ValueError('当前配置不支持此操作，请用 studio_status 查看已选任务与计算环境')
        setup=selection.read(self.session) if self.setup else None
        if self.setup and not setup:
            raise ValueError('会话配置缺失，请返回实验工作区重新选择')
        req=EXT[name][0].model_validate(args) if name in EXT else None
        if name=='studio_lab':
            return lab_tools.dispatch(svc,setup,req)
        if name=='studio_gpu':
            from .gpu_remote import plan, local_result
            if setup and setup.get('recipe')=='pickup':
                from . import research_gpu
                return research_gpu.dispatch(svc,setup,req)
            if req.action in ('submit','poll','reference','inspect') or req.job=='probe':
                raise ValueError('请在终端选择取枪与按压并确认开始研究')

            if setup:
                if setup['scope']!='gpu':
                    return {'status':'local','executed':False,'message':'当前使用本机。请返回计算环境选择服务器。'}
                selection.validate(setup)
                from .gpu_remote import compare,session_study
                if req.action=='results':
                    return session_study(self.session) or {'status':'no_results','executed':False}
                if req.action=='plan':
                    return compare(execute=False,session=self.session)
                return plan(req.job or 'eval',True)
            if req.action=='results':return local_result()
            return plan(req.job or 'eval',req.action=='check')
        if name=='studio_archive':return archive_view(req.section)
        if name=='studio_open':
            values=req.model_dump()
            if setup:
                selection.validate(setup)
                for key in ('task','scope'):
                    if key in req.model_fields_set and values[key]!=setup[key]:
                        raise ValueError('与已选任务或研究范围不符，请查看 studio_status 的 selection。')
                    values[key]=setup[key]
                if setup.get('recipe'):
                    if not setup.get('approved'):
                        raise ValueError('请先在终端确认开始研究')
                    if 'iterations' not in req.model_fields_set:
                        values['iterations']=setup['iterations']
                    values['setup']=setup
                if setup['scope']=='dynamics' and values['iterations']>setup['iterations']:
                    raise ValueError('超过本次配置的搜索轮数上限。')
                with E.locked(E.home()/'selections'/self.session):
                    current=selection.read(self.session)
                    if current.get('active_run'):
                        existing=E.read(E.run_path(current['active_run'])/'run.json')
                        if existing['status']=='running' or setup.get('recipe'):
                            self.active=existing['project_id']
                            return W.status(existing)|{'reused':True,'notice':'当前工作区已有进行中的项目，请按编号接续。'}
                    data=W.open_project(svc,host=self.host,**values)
                    selection.update(self.session,active_run=data['session'],project_id=data['project_id'])
            else:
                data=W.open_project(svc,host=self.host,**values)
            self.active=data['project_id']
            return data
        if name=='studio_status' and not req.project_id:
            if setup:
                self.active=setup['project_id']
                return dict(selection=selection.public(setup), instructions=self.instructions,
                            project=W.status(E.read(E.run_path(setup['active_run'])/'run.json')) if self.active else None,
                            dynamics_ready=setup['scope']=='dynamics')
            # Offline handoff packages share the display index, but have no platform project.
            from itertools import islice
            projects = (r for r in E.records() if r.get('project_id'))
            return {'projects':[dict(project_id=r['project_id'],task=r['config']['task'],status=r['status'],source=r['origin'],scope=r.get('scope','kinematic'),
                      url=E.url()+'/#run/'+r['id']) for r in islice(projects,20)],
                    'instructions':INSTRUCTIONS,'tasks':E.TITLES,'limits':'本机限承托与按压短窗。GPU 训练须由用户授权。','dynamics_ready':(E.home()/'room.json').is_file() and 'dynamics' in E.settings()['assets']}
        pid=args.get('project_id') or (setup['project_id'] if setup else self.active)
        if args.get('delegation_id'):
            row=svc.store.q1('SELECT project_id FROM team_delegations WHERE delegation_id=?',(args['delegation_id'],))
            if row:pid=row['project_id']
        if name not in EXT and name not in ('team_delegate','team_report','team_view','skill_read','memory_search','memory_add'):
            return super()._call(svc,name,args)
        if not pid:
            if name in EXT or name in ('team_delegate','team_report'):raise ValueError('请先 studio_open 或引用本库中的项目与委派')
            return super()._call(svc,name,args)
        if setup and name in ('studio_step','studio_dynamics','studio_decide','studio_finish','team_delegate','team_report','memory_add'):
            if pid!=setup.get('project_id'):
                raise ValueError('操作指向其他实验，请使用当前会话返回的项目编号。')
        folder=E.locate(pid)
        self.active=pid
        with E.locked(folder):
            rec=E.read(folder/'run.json')
            if name=='studio_status':return W.status(rec)
            if name=='studio_dynamics':
                from .dynamics import step
                return step(svc,rec,req)
            if name=='studio_step':return W.step(svc,rec,req)
            if name=='studio_decide':return W.decide(svc,rec,req)
            if name=='studio_finish':
                if setup and setup.get("fresh"):
                    if rec["status"]!="running":return W.status(rec)
                    if W.status(rec)["unresolved"]:raise ValueError("请先处理所有交回")
                    return lab_tools.finish(svc,rec,req)
                return W.finish(svc,rec,req)
            verdict=None
            if name=='team_delegate':
                W.pending(rec)
                doc=args.get('delegation') or {}
                if rec.get('scope')=='gpu' and isinstance(doc,dict):
                    from .research_gpu import delegate
                    if setup and setup.get("fresh"):
                        lab_tools.delegate(svc,rec,doc,args.get("from_instance"))
                    else:delegate(svc,doc,rec,args.get('from_instance'))
                if isinstance(doc,dict):
                    W.scoped_refs(rec,doc.get('based_on',[])+doc.get('replaces',[]))
                if args.get('from_instance','user')=='user':raise ValueError('主委派已由 studio_open 建立，from_instance 应传主实例编号')
            if name=='team_report':
                W.pending(rec)
                doc=W.record(svc,rec,args['delegation_id'])
                verdict=args.pop('review_verdict',None)
                accepted='accept_dynamics' if rec.get('scope') in ('dynamics','gpu') else 'accept_kinematics'
                if verdict is not None and (doc['role']!='audit' or verdict not in (accepted,'reject','insufficient')):
                    raise ValueError('review_verdict 只允许 audit 明确给出认可、拒绝或待证')
                evidence=args.get('report',{}).get('evidence') or {}
                if rec.get('scope')=='gpu':
                    from .research_gpu import validate_report
                    (lab_tools.report if setup and setup.get("fresh") else validate_report)(rec,args['delegation_id'],evidence,verdict)
                W.scoped_refs(rec,evidence.get('artifacts',[])+evidence.get('reports',[]))
                if evidence.get('comparisons'):raise ValueError('工作台暂只接受本项目运行、产物、回报与可溯源经验')
                if verdict==accepted and any(j.get('run_id') in evidence.get('runs',[]) and j['status']!='succeeded' for j in rec['jobs']):
                    raise ValueError('audit 不能认可失败运行作为导出依据')
                if (args.get('report',{}).get('evidence') or {}).get('files'):
                    raise ValueError('本次只接受平台内的证据编号')
                for run_id in (args.get('report',{}).get('evidence') or {}).get('runs',[]):
                    if not any(j.get('run_id')==run_id for j in rec['jobs']):raise ValueError('回报引用的运行不属于本次研究')
            res=super()._call(svc,name,args)
            if not res['ok'] or rec['status']!='running':return res
            out=res.get('result') or {}
            if name=='team_delegate':
                doc=args['delegation'];did=out['delegation_id']
                rec['delegations'][did]=out|{'replaces':doc.get('replaces',[])}
                W.event(rec,doc['role'],'收到委派 · '+doc['objective'][:75],doc['why'],artifact=did,source='协作协议',
                        based_on=doc.get('based_on',[]),role_version=svc.team_role(doc['role'])['version'])
            elif name=='team_report':
                did=args['delegation_id'];role=rec['delegations'][did]['role'];r=args['report']
                rec['reports'][out['report_id']]=dict(role=role,delegation_id=did,status=r['status'],
                        runs=(r.get('evidence') or {}).get('runs',[]),memory=(r.get('evidence') or {}).get('memory',[]),review_verdict=verdict,hand_back=r.get('hand_back'))
                if verdict:
                    memory=svc.memory_add('note','审核处置 · '+verdict,out['report_id']+' / '+verdict,project_id=pid)
                    rec['reports'][out['report_id']]['verdict_memory']=memory['item_id']
                    out['review_verdict']=verdict
                W.event(rec,role,'回报 · '+r['work_done'][:100],' '.join(r.get('results',[])+r.get('uncertainty',[]))[:800],
                        artifact=out['report_id'],source='协作协议',tag='return' if r.get('hand_back') else 'ok',
                        phase='audit' if role=='audit' else 'route')
            elif name=='skill_read':
                k=args['name']
                W.event(rec,'MCP','已读取技能 · '+k,out.get('description',''),source='工具回执',skill=k,skill_name=k,
                        skill_summary=out.get('description',''),skill_hash=hashlib.sha256(out.get('content','').encode()).hexdigest()[:12])
            elif name=='memory_search':
                if args.get('item_id'):
                    item=svc.store.memory_item(args['item_id'])
                    card=(item.get('links') or {}).get('lesson')
                    small={k:card.get(k) for k in ('lesson_id','version','title','boundary','cheapest_validation')} if card else None
                    W.event(rec,'memory-curator','读取 · '+item['title'][:70],item['status'],lesson=small,
                            source='工具回执',artifact=item['item_id'])
                else:
                    W.event(rec,'memory-curator','已检索经验','查询范围 · '+str(args.get('task') or '全部任务')+
                        '，返回 '+str(len(out) if isinstance(out,list) else len(out.get('items',[])))+' 条可见记录。',source='工具回执')
            elif name=='memory_add':
                W.event(rec,'memory-curator','已写入研究记忆',out.get('title',''),artifact=out.get('item_id'),source='工具回执',phase='memory')
            return res

def serve(host,session):
    E.bind()
    M.serve_stdio(SessionGateway(host,session))

