"""Typed tools for fresh full-task research. Shared team, ledger, and approval with Studio.

Platform jobs on the user's training server: baseline, train, probe, verify. The platform does not limit how
the agent researches: several jobs may run at once, a delegation may submit any number of them, a GPU job takes
an idle card (the preferred one if idle), and a small network trains on CPU unless the config asks for CUDA.
What stays fixed is evidence: every job opens an attempt record (attempts.py) and closes it from the server
receipt, and verify re-runs a frozen object (trained policy, python_controller snapshot with its parameter
files and config, gait / whole-body support config, or the plain reference) under perturbations whose seeds the
platform draws afresh for every verify (same count and size each time), so no verify can be tuned against.
Every verify is listed, numbered, in its attempt record and in the conclusion. Server time comes from one ledger
shared with ./remote (lab_remote.ledger): reserved at submit, settled at actual time from the receipt.
"""
from __future__ import annotations
import hashlib
import json
import math
import secrets
import subprocess
from typing import Literal
from pydantic import Field,ConfigDict,BaseModel
from . import env as E, work as W, gpu_remote as G, selection, adaptive, lab_transport as T
from . import lab_physics as P,lab_program as L, attempts as A, lab_remote
from .lab_worker import PROBE_SEEDS,JITTER,VERIFY_EPISODES,VERIFY_SEED_MIN

FRESH=("full-chair","full-ignite")
BUSY={"reserved","running","interrupted"}
ROLE={"baseline":"physics-diag","train":"cyber-mimic","probe":"physics-eval","verify":"physics-eval"}
GPU_PARAMS=2_000_000          # actor + critic parameters from which config.device=auto trains on CUDA
# No per-delegation experiment cap in practice. The team ledger subtracts each child's runs from the lead's
# (min(granted seconds, 10000)), so a modest grant per delegation keeps room for many delegations.
RUNS_PER_DELEGATION=100
DATA_MAX,DATA_TOTAL=4<<20,8<<20
EVAL_SECONDS=1800             # default reservation of baseline / probe / verify
TRAIN_SECONDS=3600            # default reservation of train; the agent may ask for more with seconds


class Args(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)


class Edit(Args):
    first:int
    last:int
    joint:str|None=None
    delta_rad:float|None=None
    body:str|None=None
    chain:list[str]=[]
    xyz_m:tuple[float,float,float]|None=None


class Placement(Args):
    foot:Literal["L","R"]
    x:float
    y:float
    yaw:float
    z:float|None=None
    shift:float|None=Field(None,gt=0)
    swing:float|None=Field(None,gt=0)
    lift:float|None=Field(None,ge=0)


class Gait(Args):
    mode:Literal["stand","walk"]="walk"
    until_frame:int
    steps:list[Placement]=[]
    count:int=Field(16,ge=2)
    lead:Literal["L","R"]="L"
    width:float=Field(0,ge=0)
    smooth:float=Field(3.,ge=0)
    shift:float=Field(.30,gt=0)
    swing:float=Field(.465,gt=0)
    lift:float=Field(.048,ge=0)
    height:float=Field(1.03,gt=0)
    delay:float=Field(.65,ge=0)
    settle:float=Field(1.25,gt=0)
    sole_height:float|None=None
    turn_bias:float=0
    waist:tuple[float,float,float]|None=None
    knee:float=.72
    blend:float=Field(1.2,gt=0)
    preview:float=Field(3.1,gt=0)
    control_ms:int=Field(4,ge=1)
    com_kp:float=12.
    com_kd:float=7.
    foot_kp:float=1200.
    foot_kd:float=68.
    handoff:Literal["blend","hold"]="blend"
    transition:float=Field(.85,gt=0)


class Config(Args):
    gait:Gait|None=None
    python_controller:str|None=Field(None,description="工作区 experiments/ 下的 Python 控制器相对路径，详见 RESEARCH.md")
    action_gains:dict[str,float]={}
    algorithm:Literal["PPO","A2C"]="PPO"
    device:Literal["auto","cpu","cuda"]=Field("auto",description="训练设备。auto 按网络大小选：小网络在服务器 CPU 上训练，大网络用空闲的 GPU")
    rollout:int=Field(256,ge=2)
    batch:int=Field(64,ge=2)
    epochs:int=Field(5,ge=1)
    learning_rate:float=Field(.0003,gt=0)
    gamma:float=Field(.99,gt=0,le=1)
    seed:int=Field(1,ge=0,lt=2**32)
    hidden:list[int]=[256,256]
    reset_noise:float=Field(0,ge=0)
    edits:list[Edit]=[]
    action_space:Literal["residual","absolute"]="residual"
    action_scale:float=Field(.1,gt=0)
    lookahead:float=Field(.1,ge=0)
    observe:list[str]=["pose","velocity","target","delta","root","object","signals","previous"]
    features:list[str]=["balance","tracking","phase","left_load","right_load","nonhand_load","trigger"]
    reward:dict[str,float]={"balance":1.0,"tracking":1.0,"effort":-.01}
    program:str=Field("",max_length=6000)
    controller:str=Field("",max_length=6000)
    control_joints:list[str]=[]
    # Exploration clock (lab_physics). Formal probe / verify ignore episode_seconds and start_state.
    retime:float|list[dict[str,float]]|None=Field(None,description="整窗或分段重定时：倍速，或 [{last,speed}]，见 lab_physics 文件头")
    episode_seconds:float|None=Field(None,gt=0,le=3600)
    stop_on_success:bool=True
    start_state:str|None=Field(None,description="本机探索用的中段起步状态文件；平台作业都从任务起始状态运行")


class Lab(Args):
    action:Literal["catalog","sample","geometry","scan","gait","program","test","baseline","train","probe","verify","poll","inspect","record",
                   "route","experience","experience_add"]
    frame:int|None=None
    first:int|None=None
    last:int|None=None
    joints:list[str]=[]
    points:int=Field(10,ge=2,le=50)
    sample_times:list[float]=Field(default_factory=list,max_length=50,description="inspect 精确取回时间点，单位秒，按 20 ms 最近采样点返回实测时钟")
    compare_job_id:str|None=None
    reason:str|None=Field(None,max_length=500)
    delegation_id:str|None=None
    name:str|None=Field(None,pattern="^[a-z][a-z0-9_]{0,38}$")
    code:str|None=Field(None,max_length=6000)
    signals:dict[str,float]|None=None
    tool_id:str|None=None
    config:Config|None=None
    config_file:str|None=Field(None,description="工作区根目录 JSON 文件名。可直接提交本地试过的参数、步点与控制程序引用。")
    steps:int|None=Field(None,ge=2,description="RL 物理控制步数，需为 rollout 整数倍")
    seconds:int|None=Field(None,ge=1)
    parent:str|None=None
    lineage:Literal["new","resume","fork"]|None=None
    job_id:str|None=None
    gpu:str|None=Field(None,pattern="^(auto|[0-9]{1,2})$",description="GPU 作业的首选卡；不空闲时自动换一张空闲的卡。auto 表示任意空闲卡")
    gpu_wait:int=Field(300,ge=0,le=7200,description="所有卡都不空闲时最多排队的秒数，排队不计入作业时间")
    attempt:dict|None=Field(None,description="record：一次尝试的字段，见 catalog 的 record")
    attempt_id:str|None=Field(None,pattern="^att-[0-9]{4}-[0-9]{6}-[0-9a-f]{6}$",description="record：更新已有尝试时填")
    step:str|None=Field(None,description="推荐路线的第几步，如 S3。平台作业会写进尝试记录；experience 按这一步查经验。只是标记，不限制做法")
    segment:str|None=Field(None,description="哪个动作段，如 推。平台作业会写进尝试记录；experience 按这一段查经验")
    phenomenon:str|None=Field(None,description="这次看到的现象，一句话。平台作业会写进尝试记录；experience 没写 query 时按它查")
    query:str|None=Field(None,max_length=200,description="experience：几个关键词，按现象、判断、调法找相近的经验")
    row_id:str|None=Field(None,max_length=40,description="experience：按编号取一行经验的全文")
    limit:int=Field(4,ge=1,le=12,description="experience：最多返回几行")
    row:dict|None=Field(None,description="experience_add：新现象，{phenomenon, judgment, adjustment, confirm, result, step 或 segment, 可选 attempt、evidence、note}")


def catalog(s):
    money=ledger(s)
    return dict(actions="sample(frame) 看人体和触觉，scan(first,last,joints,points) 一次扫描整段运动、穿入与关节速度，geometry(frame,config.edits) 看单帧 IK，program(name,code) 注册自编数值工具，test(tool_id,signals) 验证。baseline / train / probe / verify 的委派角色见 roles，inspect(job_id,sample_times,compare_job_id) 从轨迹按同一时钟读取实测，不必插值。record 登记自己跑的尝试。",
        gait="gait 查看初态和规划。config.gait 支持 stand / walk，until_frame 指定示范交接帧，steps 为足底世界系 x,y,yaw 与 foot=L/R。支持重定时、重心预览、双足反馈。python_controller 可接入自行编写的完整 Python 函数。",
        roles=ROLE,algorithm=["PPO","A2C"],defaults=Config().model_dump(),signals=L.FIELDS,
        observe=P.BLOCKS,reference="运动学参考：素材包有 robot_seed 时用它（首帧与任务起始关键帧一致），否则用首轮 IK；来源见 geometry / 回执的 reference_source。平台作业都从任务起始状态开始。edits 支持 first,last,joint,delta_rad 或 first,last,body,chain,xyz_m 的位置 IK，F 帧号。",
        units="time 秒，phase 0–1，关节弧度，距离 m，trigger 毫米，load 为20ms窗口内法向力峰值N，tracking 与 balance 越大越好。动作是74个位置执行器，residual 叠加到原始参考，absolute 相对中值。",
        code="写逐行 Python 数值赋值，可含算术、比较、条件表达式及 "+", ".join(L.FN)+"。传 tool_id 或 config.program 可在每步计算新观测或回报分量，放入 features 或 reward 系数表。config.controller 额外接受 q,dq,target,index,previous,frame，在 control_joints 上输出 offset（弧度）。",
        jobs="baseline / train / probe / verify 都在用户选的服务器上跑，可以同时提交多个，同一委派可以提交多次，方法和顺序由你定。"
             "服务器时间与 ./remote 共用一个账本（server_time）：用户授权加终端延长，减去平台作业和 ./remote 运行，进行中的按预留计，结束后按实际用时结算。"
             "委派的 budget.gpu_hours 不填（0）就直接用项目剩余时间，填了是这份委派所有作业合计的上限。"
             "seconds 是本作业预留的服务器时间，也是它的时限（不填时 train 预留 min(剩余, 1 小时)，到时结束并保留最近的检查点，要更长请填 seconds；其余 30 分钟）。train 的 steps 是本次新增控制步。config.device=auto 时小网络在服务器 CPU 上训练，大网络取空闲 GPU；gpu 指定首选卡，"
             "忙时自动换空闲卡，都不空闲最多排队 gpu_wait 秒（排队不计时）。训练每个 rollout 写一行 train_log.jsonl（回合回报、长度、跌倒率、各奖励项、loss）。",
        evaluation=f"probe（开发，{len(PROBE_SEEDS)} 个固定扰动）与 verify（正式，{VERIFY_EPISODES} 个扰动回合，种子由平台每次新抽、代理不能指定，扰动幅度和回合数不变；另单独报告一个无扰动回合）都从任务起始状态重跑 parent 的冻结对象："
                   "train 作业 → 训练出的策略；baseline 作业 → 它的 python_controller 快照（含 experiments/ 下的参数文件，单个 ≤4 MB）与配置、步态与全身支撑配置或参考本身。"
                   "判据冻结，代理不能改；每次 verify 都编号记入尝试记录（含种子），看板和结案列出全部正式复验。",
        record="自己在本机或服务器上跑的尝试用 record 登记：attempt={where:'local'|'server',method:"+"/".join(A.METHODS)+
               ",title,reason,evidence:"+"/".join(A.EVIDENCE)+",command,scripts,config,seeds,result:{funnel:[{name,state}],first_failure,metrics},curves:[{kind,path}],artifacts,cost}；"
               "返回 attempt_id，之后传 attempt_id 与要更新的字段。平台作业由平台自动登记。"
               "可加 step（路线的第几步，如 S3）、segment（动作段）、phenomenon（一句话现象）、review（{checks:[{name,state,note}],images:[路径]}，一步做完后的复看）。",
        route="route：推荐路线全文、走到哪一步、已经定下来的事；推荐，不强制。",
        experience="experience(step, segment, query 或 row_id, limit)：查同事在这一步、这一段遇到过的类似现象和调法。",
        experience_add="experience_add(row)：遇到表里没有的新现象，解决后照同样格式记回来。这三个动作不占服务器时间、不需要委派。"
                       "baseline / train / probe / verify 也可以带 step、segment、phenomenon，写进这次作业的尝试记录。",
        available_seconds=money["remaining_s"],server_time=money,programs=list(s["gpu"].get("programs",{})))


def ledger(s):
    """This session's server-time account (lab_remote.ledger): the grant and the user's extensions, minus
    platform jobs and ./remote runs."""
    return lab_remote.ledger(s["host_session"],s["gpu"]["budget"]["seconds"],s["gpu"]["jobs"])


def config_for(s,a,parent):
    if a.action in ("verify","probe") or a.lineage=="resume":
        if a.config is not None or a.tool_id:
            raise ValueError("复测与续训沿用父作业条件。调整参数使用 fork")
        return parent["request"]["config"]
    conf=(a.config or Config()).model_dump(mode="json")
    if a.tool_id:
        item=s["gpu"].get("programs",{}).get(a.tool_id)
        if not item:raise ValueError("工具未在当前项目登记")
        conf["program"]=item["source"]+"\n"+conf["program"]
    prog=L.Program(conf["program"])
    known=set(L.FIELDS)|set(prog.outputs)
    if (not conf["reward"] or not set(conf["reward"])<=known or not set(conf["features"])<=known
            or not conf["observe"] or not set(conf["observe"])<=set(P.BLOCKS) or not any(conf["reward"].values())):
        raise ValueError("观测或奖励包含未定义信号，请查 catalog")
    if conf.get("gait") and conf["action_space"]!="residual":
        raise ValueError("使用支撑控制器时，策略输出是叠加在支撑上的 residual")
    if conf["controller"]:
        ctrl=L.Program(conf["controller"],(*known,*L.EXTRA))
        if "offset" not in ctrl.outputs or not conf["control_joints"]:raise ValueError("控制程序必须指定关节并输出 offset")
    if conf.get("start_state") and a.action in ROLE:
        raise ValueError("平台作业从任务起始状态运行；中段起步请在本机或自己的服务器脚本里用 start_state")
    if not conf["hidden"] or any(k<=0 for k in conf["hidden"]):
        raise ValueError("无效网络尺寸")
    for e in conf["edits"]:
        if bool(e["joint"])==bool(e["body"]) or (e["body"] and (not e["chain"] or e["xyz_m"] is None)) or (e["joint"] and e["delta_rad"] is None):
            raise ValueError("请选择一个关节改动或指定位置 IK 的关节链")
    return conf


def get_job(s,key):
    j=next((v for v in s["gpu"]["jobs"] if v["id"]==key),None)
    if not j:raise ValueError("当前研究未登记此作业")
    return j


def brief(j):
    return {k:v for k,v in j.items() if k not in ("request","direct","signature","raw")}


def target_of(parent):
    """What probe / verify re-run: the frozen object behind the parent job."""
    conf=parent["request"]["config"]
    if parent["action"]=="train":
        if parent["status"] not in ("completed","partial") or not parent.get("policy_sha"):
            raise ValueError("该训练作业没有可复验的检查点")
        return dict(kind="policy",parent=parent["id"],sha256=parent["policy_sha"])
    if parent["action"]!="baseline" or parent["status"]!="completed":
        raise ValueError("probe / verify 的 parent 须是本项目已完成的 train（复验策略）或 baseline（复验控制器、步态或参考）")
    kind=("controller" if conf.get("python_controller") or conf.get("controller") else "gait" if conf.get("gait") else "reference")
    return dict(kind=kind,parent=parent["id"],
                sha256=G._digest(dict(config=conf,controller_files=parent["request"].get("controller_files",{}))))


def method_of(action,conf,target=None):
    """attempts.METHODS label: what produced the actions in this job."""
    if action=="train" or (target or {}).get("kind")=="policy":return "rl-neural"
    if conf.get("python_controller") or conf.get("controller") or conf.get("gait"):return "feedback-controller"
    return "kinematic"


def parameters(conf,obs):
    sizes=[obs,*conf["hidden"]]
    body=sum(a*b+b for a,b in zip(sizes,sizes[1:]))
    return 2*body+conf["hidden"][-1]*75+75


def device_of(conf,obs):
    if conf.get("device","auto")!="auto":return conf["device"]
    return "cuda" if parameters(conf,obs)>=GPU_PARAMS else "cpu"


def freeze(parent,jid):
    """Copy the parent's controller snapshot (sources and parameter files) unchanged."""
    want=parent["request"].get("controller_files",{})
    src,dest=E.home()/"code"/parent["id"],E.home()/"code"/jid
    dest.mkdir(mode=0o700,parents=True,exist_ok=False)
    got={}
    for name in want:
        f=src/name
        if not T.safe_file(name) or f.is_symlink() or not f.is_file():raise ValueError("父作业的控制器快照缺失 "+name)
        buf=f.read_bytes()
        (dest/name).write_bytes(buf)
        got[name]=hashlib.sha256(buf).hexdigest()
    if got!=want:raise ValueError("跨实验控制器快照不一致")
    return got


def snapshot(sid,jid,entry):
    """Controller sources via lab_workspace, plus the parameter / config files beside them in experiments/."""
    from .lab_workspace import snapshot as sources,area
    files=sources(sid,jid,entry)
    src,dest,total=area(sid)/"experiments",E.home()/"code"/jid,0
    for f in sorted(src.iterdir()):
        if f.name.endswith(".py") or not f.name.endswith(T.DATA_SUFFIX):continue
        if not T.safe_file(f.name) or f.is_symlink() or not f.is_file():raise ValueError("experiments/ 下的参数文件请用普通文件、简单文件名："+f.name)
        size=f.stat().st_size
        total+=size
        if size>DATA_MAX or total>DATA_TOTAL:
            raise ValueError("experiments/ 下的参数文件随控制器一起冻结，单个不超过 4 MB、合计不超过 8 MB。大数据请移出 experiments/："+f.name)
        buf=f.read_bytes()
        (dest/f.name).write_bytes(buf)
        files[f.name]=hashlib.sha256(buf).hexdigest()
    return files


def draw_seeds():
    """Perturbation seeds for one formal verify, drawn by the platform. Never the probe seeds or 0 (nominal)."""
    out=[]
    while len(out)<VERIFY_EPISODES:
        x=VERIFY_SEED_MIN+secrets.randbelow(2**31-VERIFY_SEED_MIN)
        if x not in out:out.append(x)
    return out


def seeds_of(action,conf,holdout=None):
    if action=="verify":return dict(perturbed=list(holdout["seeds"]),jitter_rad=JITTER,nominal=0,drawn_by="platform")
    if action=="probe":return dict(perturbed=list(PROBE_SEEDS),jitter_rad=JITTER)
    return [conf["seed"]] if action=="train" else [0]


def submit(svc,s,setup,a):
    sig=G._digest(a.model_dump(mode="json"))
    for j in s["gpu"]["jobs"]:
        if j["signature"]==sig:return brief(j)
    if not a.reason or not a.delegation_id:raise ValueError("请提供 reason 和 delegation_id")
    d=W.can_run(svc,s,a.delegation_id,"run.gpu")
    if d["role"]!=ROLE[a.action]:raise ValueError("需要委派 "+ROLE[a.action])
    # The reservation is checked and written under the ledger lock ./remote run also takes; the launch is not.
    with lab_remote.booking(setup["id"]):
        j,cfg,seconds=reserve(svc,s,setup,a,d,sig)
    try:
        T.submit(cfg,j["request"],seconds)
        j.update(status="running",confirmed=True)
    except Exception as ex:
        j.update(status="interrupted",error=str(ex)[-350:])
    W.save(s)
    return brief(j)


def reserve(svc,s,setup,a,d,sig):
    """Validate a job, open its attempt and write it into run.json as reserved. Returns (job, profile, seconds)."""
    action=a.action
    gpu=s["gpu"]
    jobs=gpu["jobs"]
    # Server time: the session ledger shared with ./remote. A delegation's gpu_hours, if the lead set one, caps
    # the sum of its own jobs.
    money=ledger(s)
    cap=d["budget"].get("gpu_hours") or 0
    own=int(3600*cap)-lab_remote.held([j for j in jobs if j["delegation"]==a.delegation_id]) if cap>0 else None
    grant=money["remaining_s"] if own is None else max(0,min(money["remaining_s"],own))
    # Unspecified time: training reserves up to an hour, a replay / holdout job half an hour. Unused time is refunded.
    asked=a.seconds or (TRAIN_SECONDS if action=="train" else EVAL_SECONDS)
    seconds=a.seconds or min(grant,asked)
    if not 0<seconds<=grant:
        if own is not None and own<money["remaining_s"]:
            raise ValueError(f"这份委派的 gpu_hours 上限还剩 {max(0,own)} 秒，不够这次申请的 {asked} 秒；并行作业请用 seconds 分配时间")
        raise ValueError(lab_remote.short(setup["id"],money,asked,"可以减小 seconds，"))
    mode=a.lineage or ("resume" if a.parent else "new")
    parent=get_job(s,a.parent) if a.parent else None
    target=None
    if action in ("verify","probe"):
        if a.lineage or not parent:
            raise ValueError("probe / verify 需要 parent：本项目的 train 作业（复验策略）或 baseline 作业（复验控制器、步态或参考）")
        mode="reload"
        target=target_of(parent)
    elif action=="baseline":
        if a.parent or a.lineage:raise ValueError("baseline 从任务起始状态运行，不带 parent")
    else:
        if (mode=="new")!=(parent is None):raise ValueError("续训或分支要给 parent；新训练不带 parent")
        if parent and (parent["status"] not in ("completed","partial") or parent["action"]!="train" or not parent.get("policy_sha")):
            raise ValueError("没有本项目训练检查点")
    conf=config_for(s,a,parent)
    if action=="train" and (not a.steps or a.steps%conf["rollout"] or (conf["algorithm"]=="PPO" and conf["rollout"]%conf["batch"])):
        raise ValueError("需要 steps，且为 rollout 的整倍数。PPO 的 rollout 需整除成批次")
    if action!="train" and a.steps:raise ValueError("仅训练填写 steps")
    cfg=G.profile()
    if G._digest(cfg)!=setup["profile_digest"]:raise ValueError("授权主机已变")
    kit=E.package()
    meta=E.read(kit/"kit.json")
    if meta["digest"]!=setup["kit"]:raise ValueError("素材与新建研究不符")
    model,task,q=P.reference(kit,setup["task"],[])
    raw_sha=hashlib.sha256(q.tobytes()).hexdigest()
    if conf["edits"]:model,task,q=P.reference(kit,setup["task"],conf["edits"])
    obs=P.Episode(model,task,q,conf).observation().shape[0]
    if action=="train":device=device_of(conf,obs)
    elif target and target["kind"]=="policy":device=parent.get("device") or parent["request"].get("device") or "cuda"
    else:device="cpu"
    if a.gpu and device!="cuda":raise ValueError("这个作业在服务器 CPU 上运行，不占 GPU。要用 GPU 训练请设 config.device='cuda'")
    jid=E.make_id()
    controllers={}
    if conf.get("python_controller"):
        controllers=freeze(parent,jid) if mode in ("resume","reload") else snapshot(setup["id"],jid,conf["python_controller"])
    req=dict(controller_files=controllers,id=jid,session=setup["id"],task=setup["task"],action=action,kit=setup["kit"],raw_sha=raw_sha,
             config=conf,plan=dict(steps=a.steps,lineage=mode),parent=a.parent,
             parent_sha=parent["policy_sha"] if parent and (action=="train" or target["kind"]=="policy") else None,
             code={p:E.sha(E.HERE/p) for p in T.MODULES},device=device,target=target,
             gpu=dict(prefer=a.gpu or cfg["gpu"],wait=a.gpu_wait) if device=="cuda" else None)
    # Formal verify: fresh seeds for this job only, drawn here; the request digest binds the receipt to them.
    if action=="verify":req["holdout"]=dict(seeds=draw_seeds(),jitter_rad=JITTER)
    n=sum(x["action"]=="verify" for x in jobs)+1
    method=method_of(action,conf,target)
    detail=(conf["algorithm"]+" · "+device if method=="rl-neural" else
            "python_controller "+conf["python_controller"] if conf.get("python_controller") else
            "控制程序" if conf.get("controller") else "步态与全身支撑 "+conf["gait"]["mode"] if conf.get("gait") else "参考零残差跟踪")
    tags,notes=A.clean_route({k:v for k,v in (("step",a.step),("segment",a.segment),("phenomenon",a.phenomenon)) if v})
    j=dict(id=jid,job_id=jid,action=action,status="reserved",reason=a.reason,signature=sig,request=req,
           mode=mode,algorithm=conf["algorithm"] if method=="rl-neural" else None,method=method,device=device,target=target,
           planned_steps=a.steps,parent=a.parent,role=d["role"],
           reserved_seconds=seconds,delegation=a.delegation_id,direct=True)
    if notes:j["route_notes"]=notes
    if setup.get("contract"):
        from .lab_contract import prepare
        j["plan_record"]=prepare(svc,s["project_id"],a.delegation_id,req)
    j["attempt"]=A.start(where="platform-job",job_id=jid,method=method,method_detail=detail,control_source="agent",evidence="sim-server",
                title=action+" · "+detail+(" · 复验 "+target["parent"] if target else "")+(f" · 第 {n} 次正式复验" if action=="verify" else ""),
                reason=a.reason,task=setup["task"],
                config=dict(sha256=G._digest(conf),file=a.config_file,device=device,lineage=mode,steps=a.steps,
                            python_controller=conf.get("python_controller"),gait=(conf.get("gait") or {}).get("mode"),edits=len(conf["edits"])),
                scripts=controllers or None,seeds=seeds_of(action,conf,req.get("holdout")),role=d["role"],delegation_id=a.delegation_id,
                parent=parent.get("attempt") if parent else None,extra=dict(target=target) if target else None,
                **tags)
    jobs.append(j)
    gpu["available_seconds"]=ledger(s)["remaining_s"]
    W.event(s,d["role"],"提交 "+action,a.reason,artifact=jid,phase="train" if action=="train" else "diagnose")
    return j,cfg,seconds


def check(s,j,rec):
    doc=j["request"]
    if (rec["request"]!=G._digest(doc) or rec["session"]!=s["host_session"] or rec["id"]!=j["id"]
            or rec["kit"]!=doc["kit"] or rec["task"]!=doc["task"] or rec["action"]!=j["action"]
            or rec["protocol"]!=P.PROTOCOL or rec["parent"]!=j["parent"] or rec["evidence"]!="sim"
            or rec["actions"]!=74 or rec["initial"]!=doc["task"] or rec["native_dt"]!=.001):
        raise ValueError("实验绑定或物理协议不一致")
    if not doc["config"]["edits"] and rec["reference"]!=doc["raw_sha"]:
        raise ValueError("参考与提交时绑定的不一致")
    if doc.get("controller_files",{})!=rec.get("controller_files",{}):
        raise ValueError("控制器摘要不一致")
    if rec.get("config_sha") is not None and rec["config_sha"]!=G._digest(doc["config"]):
        raise ValueError("配置摘要不一致")
    want=doc.get("device") or ("cpu" if j["action"]=="baseline" else "cuda")
    if j['action'] in ('probe','verify') and doc.get('controller_files'):
        parent=get_job(s,j["parent"])
        if rec.get("controller_image")!=parent.get("controller_image"):
            raise ValueError("正式策略控制器运行环境发生变化")
    if j["action"]=="train":
        if (rec["updates"]<1 or rec["steps"]<=rec["start"] or rec["actor_sha"]==rec["initial_actor"]
                or not rec["policy_device"].startswith(want) or rec["origin"]!=doc["plan"]["lineage"]
                or (rec["status"]=="completed" and rec["steps"]-rec["start"]!=doc["plan"]["steps"])):
            raise ValueError("缺少真实策略更新、设备或步数不匹配")
    if j["action"] in ("probe","verify"):
        parent=get_job(s,j["parent"])
        kind=(doc.get("target") or {}).get("kind","policy")
        # Verify runs the seeds the platform drew for this job (requests from before 12-21 carry none).
        seeds=list(PROBE_SEEDS) if j["action"]=="probe" else (doc.get("holdout") or {}).get("seeds")
        if (rec["protocol_kind"]!=j["action"] or len(rec["conditions"])!=(VERIFY_EPISODES if j["action"]=="verify" else len(PROBE_SEEDS))
                or not all(c.get("formal",True) for c in rec["conditions"]+[rec.get("nominal") or {}])
                or rec.get("jitter_rad",JITTER)!=JITTER or rec["reference"]!=parent["reference"]
                or (seeds is not None and rec.get("seeds")!=seeds)
                or (doc.get("target") and j["action"]=="verify" and not rec.get("nominal"))):
            raise ValueError("复验条件、种子、参考或样本数不符")
        if kind=="policy":
            if rec["policy_sha"]!=parent["policy_sha"] or rec["actor_sha"]!=parent["actor_sha"]:
                raise ValueError("复验权重与训练作业不符")
        elif (parent["request"]["config"]!=doc["config"] or parent["request"].get("controller_files",{})!=doc.get("controller_files",{})
                or doc["target"]["sha256"]!=target_of(parent)["sha256"]):
            raise ValueError("复验的控制器、参数或配置与冻结对象不符")


def name_of(step):
    return str(next((step[k] for k in ("name","event","key","id","label") if step.get(k)),"?"))


def funnel_of(report):
    """Read the criteria funnel and first failure. Older reports only tell the window and the decisive necessary check."""
    steps=report.get("funnel")
    if isinstance(steps,list) and steps:
        out=[dict(x,state=x.get("state") if x.get("state") in A.STATES else "unknown") for x in steps if isinstance(x,dict)]
        return out,report.get("first_failure"),"funnel"
    done=bool(report.get("complete_window"))
    ok=report.get("task_success")
    window="pass" if done else "fail"
    necessary="not_reached" if not done else "fail" if ok is False else "pass" if ok else "unknown"
    first="complete_window" if not done else "necessary_conditions" if ok is False else None
    return [dict(name="complete_window",state=window),dict(name="necessary_conditions",state=necessary)],first,"legacy"


def combine(rows):
    """Formal funnel over several episodes: a stage passes only if it passes in every episode."""
    parts=[funnel_of(r) for r in rows]
    names=list(dict.fromkeys(name_of(x) for f,_,_ in parts for x in f))
    out=[]
    for n in names:
        states=[next((x["state"] for x in f if name_of(x)==n),"unknown") for f,_,_ in parts]
        state=next((k for k in ("fail","not_reached","unknown") if k in states),"pass")
        out.append(dict(name=n,state=state,passed=states.count("pass"),of=len(states)))
    flags=[r.get("task_success") for r in rows]
    success=False if False in flags else True if flags and all(x is True for x in flags) else None
    # first_failure keeps the report's meaning (earliest failed event); first_unpassed is the first stage not passed everywhere.
    per=[ff if ff is None or isinstance(ff,str) else name_of(ff) for _,ff,_ in parts]
    first=next((x for x in per if x),None)
    return dict(funnel=out,first_failure=first,first_failure_episodes=sum(x==first for x in per) if first else 0,
                first_unpassed=next((x["name"] for x in out if x["state"]!="pass"),None),task_success=success,
                passed=sum(x is True for x in flags),of=len(rows),per_episode=per,
                source="funnel" if all(src=="funnel" for *_,src in parts) else "legacy")


def summary(report):
    keep=("acceptance","end_reason","first_failure","formal","reference_source","complete_window","fallen","seconds",
          "last_frame","final_height","directed_pull_m","both_loaded_windows","both_loaded_substeps","final_displacement_m",
          "left_peak_N","right_peak_N","peak_backrest_N","max_nonhand_load","neighbour_contact_N","lights",
          "max_trigger_mm","max_lift_m","released","stable_after_release","final_upright","task_success")
    return {k:report[k] for k in keep if k in report}


def close_attempt(s,j,receipt):
    """Copy the receipt into the job's attempt record. Formal verify also writes its verdict."""
    if not j.get("attempt"):return
    folder=E.run_path(s["id"])/j["id"]
    rel=lambda n:str((folder/n).relative_to(E.home()))
    status={"completed":"finished","partial":"stopped","stopped":"stopped"}.get(j["status"],"failed")
    fields=dict(status=status,exit_code=j.get("exit"),
                cost=dict(server_seconds=j.get("seconds"),queued_seconds=j.get("queued_seconds",0),
                          reserved_seconds=j["reserved_seconds"],device=j.get("device"),gpu=(receipt or {}).get("gpu_index")))
    if j.get("error"):fields["note"]=str(j["error"])[-400:]
    if receipt:
        if j["action"] in ("probe","verify"):
            result=combine(receipt["conditions"])|dict(episodes=[summary(r) for r in receipt["conditions"]])
            if receipt.get("nominal"):
                result["nominal"]=dict(combine([receipt["nominal"]]),metrics=summary(receipt["nominal"]))
        else:
            one=combine([receipt["metrics"]])
            result=dict(funnel=one["funnel"],first_failure=one["first_failure"],first_unpassed=one["first_unpassed"],
                        task_success=one["task_success"],metrics=summary(receipt["metrics"]),source=one["source"])
        if j["action"]=="train":
            result["training"]={k:receipt.get(k) for k in ("steps","start","updates","episodes","train_log_rows","policy_device")}
        fields["result"]=result
        fields["artifacts"]=[dict(path=rel(n),sha256=receipt[f]) for n,f in T.ARTIFACTS.items()
                             if f in receipt and (folder/n).is_file()]
        curves=[dict(kind="training",path=rel("train_log.jsonl"))] if (folder/"train_log.jsonl").is_file() else []
        curves+=[dict(kind="episode",path=rel(n)) for n in ("replay.npz","nominal.npz") if (folder/n).is_file()]
        fields["curves"]=curves
        if j["action"]=="verify":
            target=j.get("target") or dict(kind="policy",parent=j["parent"])
            nominal=result.get("nominal") or {}
            label={"policy":"训练出的策略","controller":"冻结的控制器","gait":"冻结的步态与全身支撑配置","reference":"参考零残差跟踪"}[target["kind"]]
            drawn=(j["request"].get("holdout") or {}).get("seeds")
            order=[x["id"] for x in s["gpu"]["jobs"] if x["action"]=="verify"]
            where=(f"平台为本次新抽的 {result['of']} 个扰动回合，种子 {'、'.join(map(str,drawn))}" if drawn
                   else f"{result['of']} 个固定扰动回合")
            fields["verdict"]=((f"本项目第 {order.index(j['id'])+1} 次" if j["id"] in order else "")
                               +f"正式复验（{label}，parent {target['parent']}，{where}）：通过 {result['passed']}/{result['of']}"
                               +(f"；最早失败 {result['first_failure']}（{result['first_failure_episodes']}/{result['of']} 回合）" if result["first_failure"] else "")
                               +("；任务成功（仿真）" if result["task_success"] else "；未证实任务成功" if result["task_success"] is None else "；任务未完成")
                               +(f"。无扰动回合单独报告：{'通过' if nominal.get('task_success') else '未通过' if nominal.get('task_success') is False else '未知'}，不计入结论" if nominal else ""))
    A.update(j["attempt"],**fields)


def flow_of(setup,j):
    """For a finished job whose result has a first failure: the step's exit checks, the action segments that event
    belongs to and where to look up experience. A hint in the reply only; acceptance is untouched. Never raises."""
    try:
        aid=j.get("attempt")
        if not aid or j["status"] in BUSY:return None
        att=A.get(aid)
        event=(att.get("result") or {}).get("first_failure")
        if not isinstance(event,str) or not event:return None
        from . import playbook as PB
        task=setup.get("task")
        segs=PB.for_funnel(task,event).get("segments") or []
        if not segs:return None
        out={}
        if att.get("step"):
            text=PB.render_step(att["step"],task)
            if text:out["step"]=text
        out.update(segments=segs,hint=f"查这一段的经验：studio_lab(action='experience', segment='{segs[0]['id']}', query='几个关键词')")
        why="funnel:"+event
        if not any(x.get("attempt")==aid and x.get("why")==why for x in PB.pushed(E.home())):
            PB.log_push(E.home(),aid,[],why)
        return out
    except Exception:
        return None


def with_flow(setup,j):
    out=brief(j)
    f=flow_of(setup,j)
    if f:out["flow"]=f
    return out


def poll(svc,s,setup,key):
    j=get_job(s,key)
    if j["status"] not in BUSY:return with_flow(setup,j)
    cfg=G.profile()
    if G._digest(cfg)!=setup["profile_digest"]:raise ValueError("授权主机已变")
    try:
        may_restore=not j.get("confirmed") and j["status"] in ("interrupted","reserved") and not j.get("steps")
        res=T.poll(cfg,setup["id"],key,request=j["request"] if may_restore else None,seconds=j["reserved_seconds"])
        if res["status"]=="running":
            j.update(res)
            j.pop("error",None)
            s["gpu"]["available_seconds"]=ledger(s)["remaining_s"]      # ./remote runs move it too
            W.save(s)
            return brief(j)
        receipt=res.get("receipt")
        if receipt:
            check(s,j,receipt)
            folder=E.run_path(s["id"])/key
            T.fetch(cfg,setup["id"],key,receipt,folder)
            j.update({k:v for k,v in receipt.items() if k in ("policy_sha","actor_sha","reference","steps","updates",
                       "metrics","before","policy_device","episodes","conditions","nominal","task_success","controller_image",
                       "controller_files","window_seconds","gpu_index","gpu_notes","train_log_rows","seeds","jitter_rad","config_sha")})
            j["receipt_sha"]=E.sha(folder/"receipt.json")
        else:
            j["error"]=res["error"]
    except (G.ConnectionInterrupted,subprocess.TimeoutExpired,subprocess.CalledProcessError) as ex:
        j.update(status="interrupted",error=str(ex)[-230:],retryable=True)
        W.save(s)
        return brief(j)
    j.update(status=res["status"],seconds=min(j["reserved_seconds"],res["seconds"]),exit=res["exit"],
             queued_seconds=res.get("queued_seconds",0))
    j.pop("retryable",None)
    if receipt:j.pop("error",None)
    s["gpu"]["available_seconds"]=ledger(s)["remaining_s"]
    close_attempt(s,j,receipt)
    record=svc.memory_add("note","自主研究 · "+key,json.dumps(brief(j),ensure_ascii=False),project_id=s["project_id"])
    j["memory_id"]=record["item_id"]
    W.event(s,j["role"],"收到 "+j["action"]+" · "+j["status"],j.get("error") or record["item_id"],
            phase="audit",artifact=key,tag="alert" if not receipt else "ok")
    return with_flow(setup,j)


def record(s,setup,a):
    """The agent's own attempt (local script, self-managed server run). Platform jobs are recorded by the platform."""
    doc=dict(a.attempt or {})
    if len(json.dumps(doc,ensure_ascii=False,default=str))>20000:raise ValueError("尝试记录过长，曲线和大结果请写成文件，在 curves / artifacts 里给路径")
    for key in ("id","job_id","verdict","started","finished"):
        if key in doc:raise ValueError(key+" 由平台填写")
    if doc.get("control_source")=="platform":raise ValueError("control_source 不能是 platform")
    if a.attempt_id:
        try:cur=A.get(a.attempt_id)
        except KeyError:raise ValueError("没有这条尝试记录") from None
        if cur.get("where")=="platform-job":raise ValueError("平台作业的记录由平台根据服务器回执写，代理不能改")
        if "where" in doc and doc["where"]!=cur["where"]:raise ValueError("不能改 where")
        where=cur["where"]
    else:
        where=doc.get("where")
        if where not in ("local","server"):raise ValueError("代理自报的尝试 where 只能是 local（本机）或 server（自己在服务器上跑的）")
        if not doc.get("method"):raise ValueError("请写 method："+"/".join(A.METHODS))
    if where=="local" and doc.get("evidence")=="sim-server":raise ValueError("本机运行的证据类型是 sim-local")
    for key in ("step","segment","phenomenon"):
        if getattr(a,key):doc.setdefault(key,getattr(a,key))
    doc,notes=A.clean_route(doc)
    doc=attach_digests(setup,doc)
    if a.attempt_id:
        A.update(a.attempt_id,**doc)
        return dict(attempt_id=a.attempt_id,op="update",**({"notes":notes} if notes else {}))
    if a.reason:doc.setdefault("reason",a.reason)
    if a.delegation_id:doc.setdefault("delegation_id",a.delegation_id)
    doc.setdefault("task",setup["task"])
    aid=A.start(**doc)
    W.event(s,E.LEAD,"登记尝试 · "+str(doc.get("title") or doc["method"])[:80],str(doc.get("reason") or "")[:300],
            phase="diagnose",artifact=aid,source="代理自报")
    return dict(attempt_id=aid,op="start",**({"notes":notes} if notes else {}))


def route(setup):
    """The recommended route, where the attempts stand on it, and what is already settled. A recommendation."""
    from . import playbook as PB
    task=setup.get("task")
    wf=PB.workflow(task)
    if wf is None:return dict(workflow=None,note="这个安装没有随包的推荐路线")
    return dict(workflow=wf,progress=PB.progress(A.load(),task),settled=PB.settled(task),text=PB.route_text(task))


def experience(setup,a):
    """Colleagues' experience rows by step, action segment, keywords or id; logged as pushed to the agent."""
    from . import playbook as PB
    task=setup.get("task")
    rows=PB.lookup(task=task,step=a.step,segment=a.segment,query=a.query or a.phenomenon,row_id=a.row_id,limit=a.limit)
    out=dict(rows=rows,text=PB.render_rows(rows))
    if a.row_id is None:
        from .research_run import index_lines
        out["index"]="\n".join(index_lines(PB,task,a.step,a.segment,[r.get("id") for r in rows]))
    if a.segment:out["settled"]=[x for x in PB.settled(task,a.segment) if x.get("segment")==a.segment]
    if rows:PB.log_push(E.home(),None,[r.get("id") for r in rows],"lookup")
    else:out["note"]=("表里没有找到。换几个关键词，或只按 step、segment 看全部；"
                      "解决后可以用 studio_lab(action='experience_add', row={…}) 记回来。")
    return out


def experience_add(setup,a):
    """A phenomenon the agent met and solved, in the colleagues' format, kept for the next researcher."""
    from . import playbook as PB
    if not isinstance(a.row,dict):
        raise ValueError("experience_add 要写 row：{phenomenon, judgment, adjustment, confirm, result, step 或 segment}")
    row=dict(a.row)
    for key in ("step","segment"):
        if getattr(a,key) and key not in row:row[key]=getattr(a,key)
    row["task"]=setup["task"]
    return PB.add_row(E.home(),row)


def attach_digests(setup,doc):
    """Files inside the research workspace get their SHA-256; other paths are kept as reported and marked unverified."""
    from .lab_workspace import area
    root=area(setup["id"]).resolve()
    def mark(item):
        if isinstance(item,str):item=dict(path=item)
        if not isinstance(item,dict) or not item.get("path"):return item
        p=(root/str(item["path"])).resolve()
        if p.is_relative_to(root) and p.is_file():
            item=dict(item,sha256=E.sha(p),bytes=p.stat().st_size,checked=True)
        else:item=dict(item,checked=False)
        return item
    for key in ("artifacts","curves","scripts"):
        if isinstance(doc.get(key),list):doc[key]=[mark(x) for x in doc[key]]
    return doc


def dispatch(svc,setup,a):
    if not setup.get("approved") or setup["state"]!="active" or not setup.get("active_run"):
        raise ValueError("需要终端授权和本次研究编号")
    selection.validate(setup)
    if a.config_file:
        if a.config is not None:raise ValueError("config 与 config_file 任选一项")
        from .lab_workspace import config_file
        a=a.model_copy(update={"config":Config.model_validate(config_file(setup["id"],a.config_file))})
    with E.locked(E.run_path(setup["active_run"])):
        s=E.read(E.run_path(setup["active_run"])/"run.json")
        if (s["host_session"]!=setup["id"] or s["project_id"]!=setup["project_id"] or
                s["gpu"]["budget"]["seconds"]!=setup["gpu_seconds"]):
            raise ValueError("研究会话与授权不匹配")
        if a.action=="catalog":return catalog(s)
        if a.action=="inspect":
            j=get_job(s,a.job_id)
            info=dict(job=brief(j),config=j["request"]["config"])
            return inspect_clocks(s,j,a,info)
        if a.action=="record":return record(s,setup,a)
        if a.action=="route":return route(setup)
        if a.action=="experience":return experience(setup,a)
        if a.action=="experience_add":return experience_add(setup,a)
        W.pending(s)
        if a.action=="poll":return poll(svc,s,setup,a.job_id)
        if a.action in ROLE:return submit(svc,s,setup,a)
        if a.action=="program":
            if not a.name or not a.code or not a.reason:raise ValueError("提供 name、code、reason")
            prog=L.Program(a.code)
            if not prog.outputs:raise ValueError("未产生新字段")
            key=a.name+"-"+G._digest(a.code)[:12]
            row=dict(tool_id=key,name=a.name,outputs=prog.outputs,source=a.code,reason=a.reason)
            s["gpu"].setdefault("programs",{})[key]=row
            E.write(E.run_path(s["id"])/"tools"/(key+".json"),row)
            W.event(s,E.LEAD,"新工具 · "+a.name,a.reason,phase="revise",artifact=key)
            return row
        if a.action=="test":
            item=s["gpu"]["programs"][a.tool_id]
            return dict(evidence="fixture",tool_id=a.tool_id,outputs=L.Program(item["source"])(a.signals or {}))
        kit=E.package()
        if a.action=="sample":
            import numpy as np
            task=E.read(kit/"tasks.json")[setup["task"]]
            lo,hi=task["frame_inclusive"]
            f=a.frame if a.frame is not None else lo
            if not lo<=f<=hi:raise ValueError("frame 超出任务范围")
            i=f-206
            with np.load(kit/"source.npz",allow_pickle=False) as z:
                return dict(evidence="human",frame=f,ego_frame=f+129,windows=task["reference_windows"],
                            body=z["body55"][i,[0,12,15,16,17,18,19,20,21]].round(4).tolist(),
                            hands=z["hand21"][i].round(4).tolist(),tactile=z["tactile_signal"][i].round(3).tolist(),
                            tactile_valid=z["tactile_valid"][i].tolist(),units="m，触觉为示范归一化信号，非牛顿",
                            objects={n:z["T_world_object"][i,k].round(5).tolist() for k,n in enumerate(z["object_names"].tolist())
                                     if n in ("chair0","igniter","wax1","wax2","wax3","table")})
        if a.action in ("geometry","scan","gait"):
            conf=config_for(s,a,None)
            if a.action=="gait":
                from .lab_gait import footprints
                m,spec,q=P.reference(kit,setup["task"],conf["edits"])
                ep=P.Episode(m,spec,q,conf)
                g=ep.support
                return dict(source="kinematics",sole_xyzyaw=footprints(m,ep.d).round(5).tolist(),
                    com=ep.d.subtree_com[1].round(5).tolist(),duration=ep.duration,
                    placements=g.steps if g else [],support_s=g.duration if g else None,
                    note="给出 config.gait.until_frame 可按示范生成步点或指定 steps，世界坐标 m、yaw 弧度。需物理验证。")
            if a.action=="scan":
                from .lab_scan import scan
                report=scan(*P.reference(kit,setup["task"],conf["edits"]),a.first,a.last,a.joints,a.points)
                W.event(s,"cyber-scribe",f"扫描 F{report['first']}–{report['last']}",
                        f"已检查 {report['checked']} 个参考帧，仅几何证据。",phase="diagnose",artifact=report["reference_sha256"])
                return report
            report=P.fk_report(*P.reference(kit,setup["task"],conf["edits"]),sample=a.frame)
            W.event(s,"cyber-scribe","参考预检 · F"+str(report["frame"]),
                    "几何证据，越界帧 "+str(report["out_of_range_frames"]),phase="diagnose",artifact=report["reference_sha256"])
            return report
        raise ValueError("未知操作")


def delegate(svc,s,doc,parent):
    role=doc.get("role")
    if role not in ROLE.values():return
    if parent!=s["root"]["instance_id"]:
        raise ValueError("本次计算授权仅允许主代理直接委派")
    if not doc.get("permissions"):
        perm=svc.team_role(role)["doc"]["permissions"]
        doc["permissions"]={**perm,"may":list(dict.fromkeys(perm["may"]+["run.gpu"]))}
    budget=doc.setdefault("budget",{})
    # The agent decides how many jobs a line of work needs; budget.runs=1 from older prompts is raised.
    budget["runs"]=max(budget.get("runs") if isinstance(budget.get("runs"),int) else 0,RUNS_PER_DELEGATION)
    # 0 = no own cap: jobs draw on the project's authorized server time, so parallel delegations do not starve
    # each other in the team ledger (which hands each child a slice of the lead's budget).
    budget.setdefault("gpu_hours",0)
    adaptive.allocate(s,doc,parent)


def verifies(s):
    return [x for x in s["gpu"]["jobs"] if x["action"]=="verify" and x["status"]=="completed"]


def formal(s):
    """Every formal verify of this project in submission order, whatever came of it. The conclusion lists all."""
    out=[]
    for n,x in enumerate((v for v in s["gpu"]["jobs"] if v["action"]=="verify"),1):
        flags=[c.get("task_success") for c in x.get("conditions") or []]
        out.append(dict(n=n,id=x["id"],status=x["status"],kind=(x.get("target") or {}).get("kind","policy"),parent=x.get("parent"),
                        seeds=(x["request"].get("holdout") or {}).get("seeds") or x.get("seeds"),
                        passed=sum(f is True for f in flags) if flags else None,of=len(flags) or None,
                        nominal=(x.get("nominal") or {}).get("task_success"),attempt=x.get("attempt"),memory_id=x.get("memory_id")))
    return out


def formal_line(r,chosen=None):
    nominal={True:"通过",False:"未通过"}.get(r["nominal"],"未知")
    return (f"第 {r['n']} 次 {r['id']}"+("（结案所选）" if r["id"]==chosen else "")+f" · {r['kind']} · parent {r['parent']} · {r['status']}"
            +(f" · 通过 {r['passed']}/{r['of']} · 无扰动 {nominal}" if r["of"] else " · 没有回执")
            +(f" · 种子 {'、'.join(map(str,r['seeds']))}" if r["seeds"] else ""))


def selected(s,key=None):
    """[frozen object's job, formal verify]: the named verify, else the latest completed one."""
    rows=verifies(s)
    if key:
        rows=[x for x in rows if x["id"]==key]
        if not rows:raise ValueError("inspection_run 不是本项目已完成的正式复验")
    if not rows:return []
    j=rows[-1]
    p=get_job(s,j["parent"])
    kind=(j.get("target") or {}).get("kind","policy")
    if kind=="policy":
        if p.get("policy_sha")!=j.get("policy_sha") or p["action"]!="train":raise ValueError("策略与复验不一致")
    elif (p["request"]["config"]!=j["request"]["config"]
            or p["request"].get("controller_files",{})!=j["request"].get("controller_files",{})):
        raise ValueError("控制器或配置与复验不一致")
    return [p,j]


def report(s,did,evidence,verdict):
    if any(j["delegation"]==did and j["status"] in BUSY for j in s["gpu"]["jobs"]):
        raise ValueError("等待本次作业真实回执")
    if verdict=="accept_dynamics":
        cited=set(evidence.get("memory",[]))
        if not any({r["memory_id"] for r in selected(s,v["id"])}<=cited for v in verifies(s)):
            raise ValueError("审核必须引用被复验对象的作业和正式复验这两个 memory_id")


def finish(svc,s,a):
    rows=selected(s,a.inspection_run)
    if any(j["status"] in BUSY for j in s["gpu"]["jobs"]):raise ValueError("仍有在途实验")
    reports=list(s["reports"].values())
    if not any(r["delegation_id"]==s["root"]["delegation_id"] for r in reports):
        raise ValueError("需要完成主委派回报")
    if rows:
        if a.training_run and a.training_run!=rows[0]["id"]:
            raise ValueError("training_run 应是被复验对象所在的作业 "+rows[0]["id"])
        ids={row["memory_id"] for row in rows}
        for row in rows:
            if not any(r["delegation_id"]==row["delegation"] and row["memory_id"] in r["memory"] for r in reports):
                raise ValueError("缺少执行者对该作业或复验的回报")
        reviews=[r for r in reports if r["role"]=="audit" and ids<=set(r["memory"]) and r["review_verdict"]]
        if not reviews:raise ValueError("缺少独立审核者对该作业和正式复验的回报")
        target=rows[1].get("target") or dict(kind="policy",sha256=rows[0]["policy_sha"])
        s["gpu"]["review"]=reviews[-1]["review_verdict"]
        flags=[x.get("task_success") for x in rows[1]["conditions"]]
        s["task_success"]=False if False in flags else True if flags and all(x is True for x in flags) else None
        s["selected"]=dict(training=rows[0]["id"],inspection=rows[1]["id"],kind=target["kind"],sha256=target["sha256"],
                           formal_verifications=len(formal(s)),attempt=rows[1].get("attempt"))
    if W.pending_handoffs(s):raise ValueError("尚有交接未回报")
    outcome=s.get("task_success")
    message=a.conclusion+" · "+("存在失败样本" if outcome is False else "正式复验各回合通过（仿真）" if outcome else "任务成功未证实")
    # All formal verifies, good or bad, each with its seeds: a better one cannot be reported alone.
    listed=formal(s)
    s["gpu"]["formal"]=listed
    if listed:message+=f" · 本项目共做了 {len(listed)} 次正式复验，全部列出："+"；".join(formal_line(r,rows[1]["id"] if rows else None) for r in listed)
    note=svc.memory_add("note","F501 从零研究 · "+s["id"],message,project_id=s["project_id"])
    s.update(status="done" if rows else "stopped",memory_id=note["item_id"],conclusion=message)
    W.event(s,E.LEAD,"研究归档",message,phase="memory",artifact=note["item_id"])
    return W.status(s)


def inspect_clocks(s,j,a,info):
    """Compare only measured states on the common clock; never interpolate past a fall."""
    import numpy as np
    records=[j]+([get_job(s,a.compare_job_id)] if a.compare_job_id else [])
    rows=[]
    keys=None
    for job in records:
        loc=E.run_path(s["id"])/job["id"]
        path=loc/"replay.npz"
        if not path.is_file():
            if len(records)>1:raise ValueError("缺少完整回放，不能比较")
            return info
        if E.sha(loc/"receipt.json")!=job.get("receipt_sha") or E.sha(path)!=E.read(loc/"receipt.json").get("replay_sha"):
            raise ValueError("回放或记录摘要发生变化")
        with np.load(path,allow_pickle=False) as data:
            names=data["names"].tolist()
            if int(data["hz"])!=50 or (keys and keys!=names):raise ValueError("测量字段或时钟不符")
            keys=names
            rows.append(data["signals"])
    n=min(len(v) for v in rows)
    if a.sample_times:
        if min(a.sample_times)<.02 or max(a.sample_times)>n*.02+1e-7:
            raise ValueError(f"有效共同时间窗 0.02–{n*.02:g} 秒")
        ix=np.unique(np.rint(np.multiply(a.sample_times,50)).astype(int)-1)
    else:
        ix=np.unique(np.linspace(0,n-1,6).astype(int))
    for label,trace in zip(("trace","comparison"),rows):
        info[label]=[dict(zip(keys,row.round(5).tolist())) for row in trace[ix]]
    if len(rows)>1:
        info.update(comparison_job=records[1]["id"],common_end=n*.02)
    return info

