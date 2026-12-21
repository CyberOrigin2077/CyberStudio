"""Cold start profile: one empty research library per request, shared read-only demonstration."""
from __future__ import annotations
from contextlib import closing
from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from . import env as E, gpu_remote as G, recipes, selection as S, lab_tools, lab_transport as transport
from .fresh_assets import verify,make

# Must-read cards per task, checked by lesson_id (never by a search's first N rows) and listed in the guide.
CORE={E.A:("f501-new-ignite-lift-before-index","f501-dynamics-support","f501-dynamics-index-feedback",
           "f501-dynamics-policy-search","f501-dynamics-rl-route","f501-dynamics-edge-pickup","f501-compute-parallel-search"),
      E.B:("f501-new-chair-armrest","f501-dynamics-chair-load","apollo-chair-load-localization",
           "locomotion-stance","locomotion-transfer","locomotion-search","locomotion-handoff",
           "f501-dynamics-chair-controller","f501-dynamics-policy-search","f501-dynamics-rl-route",
           "f501-dynamics-scene-switch","f501-compute-parallel-search")}
SCENES=("F501","F501-history")
ALLOWED={"f501-new-apollo","f501-apollo-dynamics","f501-apollo-archive","protocol-review","f501-apollo-locomotion"}
TOOLS={"capability_search","capability_describe","artifact_search","artifact_describe","run_plan","run_status","run_list","run_wait","compare_runs","project_describe",
       "team_view","team_delegate","team_report","skill_read","skill_list","memory_search","memory_add",
       "studio_lab","studio_status","studio_open","studio_decide","studio_finish"}


def _inputs(s):
    """What inputs/ really holds for this kit, so the guide never promises a file that is not there."""
    try:
        kit=E.read(E.package()/"kit.json")
        files=set(kit["files"])
    except (OSError,ValueError,KeyError,TypeError):
        kit,files=None,None
    # F501.Demonstration.v2 keeps the colleague's seed inside source.npz (key robot_seed, kit.json reference_default).
    seed=kit is None or kit.get("reference_default")=="robot_seed"
    data=next((f for f in files or () if f.endswith("DATA.md")),None) if files is not None else "DATA.md"
    rows=["source.npz：人体、双手、物体位姿与触觉标注，另含首轮 IK（raw_ik）","tasks.json：两段任务的帧范围与说明","scene.xml：场景与模型"]
    if seed:
        rows[0]+="和同事的运动学种子（robot_seed）"
        rows.append("参考动作默认用 robot_seed（首帧与任务起始关键帧一致），raw_ik 作备选；两者都是运动学参考，不是物理结果")
    else:rows[0]+="，参考动作用它"
    if data:rows.append(f"{data}：数据说明（坐标系、字段、单位）")
    if files and "KIT.md" in files:rows.append("KIT.md：素材包字段、证据类型和没带的文件")
    rows.append(f"{s.get('task','本任务')}-ego.mp4：本任务的第一人称原片（服务器上要用先 ./remote push-media）")
    return "；".join(rows)


def _server(s):
    try:
        info=E.read(E.home()/"remote"/s["id"]/"server.json")
    except (OSError,ValueError,KeyError):
        info={}
    size="、".join(x for x in ((f"{info['cores']} 核" if info.get("cores") else ""),(f"{info['mem_gb']} GB 内存" if info.get("mem_gb") else ""),
                               (f"{info['gpus']} 张卡" if info.get("gpus") else "")) if x)
    return s["server"]+(f"（{size}）" if size else "")


def _must_read(s,task):
    """The task's must-read cards and how to read each by its number. create() stores lesson_id -> item_id."""
    core=s.get("core") or {}
    if core:
        rows="；".join(f"{k}（item_id {v}）" for k,v in core.items())
        return (f"本任务必读的 {len(core)} 张经验卡：{rows}。逐张用 memory_search(item_id='…') 读全文（给了 item_id 其余参数不看），"
                "返回里的 lesson.lesson_id 应与上面一致。")
    return (f"本任务必读的经验卡（lesson_id）：{'、'.join(CORE[task])}。在 memory_search 返回的卡片里按 lesson_id 找到对应的 item_id，"
            "再用 memory_search(item_id='…') 读全文。")


def _scoped(card,task):
    """Scope check of one card the same way memory_search filters: this task, Apollo, scene F501 or F501-history."""
    from cyberstudio.lessons import _scope_match
    a=card.get("applies_to") or {}
    return (_scope_match(task,a.get("tasks",[]),exact=False) is not None
            and _scope_match("Apollo",a.get("robots",[]),exact=False) is not None
            and any(_scope_match(x,a.get("scenes",[]),exact=True) for x in SCENES))


def _route(task):
    """The recommended route for the opening guide; empty when the platform has no route content."""
    from . import playbook
    text=playbook.route_text(task)
    return f"推荐路线\n{text}\n" if text else ""


def guide(s):
    t=recipes.BY_ID[s["recipe"]]
    route=_route(t.task)
    return (f"你是 CyberAgent，用户已选择 Apollo × CyberHand 的 F501 {t.task} {t.window}。{t.goal}{t.criteria}\n"
        "目标：在物理仿真里完成这个任务并通过正式验收。方法不限，由你按证据选择：神经网络强化学习、无梯度策略搜索、反馈控制器、轨迹优化，或者组合。"
        "如实标注每次尝试的方法类别（rl-neural / policy-search / feedback-controller / trajectory-optimization / kinematic / analysis / other）和控制来源。\n"
        "资源\n"
        f"- 算力：用户选的服务器 {_server(s)}，用 ./remote 使用。核数和并行度由你定；显卡由 ./remote run --gpus auto 现场挑空闲的（没有进程、几乎不占显存），共享服务器上只用空闲的卡。"
        f"本次共授权 {s['gpu_seconds']} 秒服务器时间，./remote 运行和 studio_lab 作业的墙钟都计入，给正式验收留出时间；不够时 ./remote 会拒绝新运行，请用户在终端延长。\n"
        "- 本机：只做单次轻量检查（读数据、短仿真、画图、测试），用 ./research 运行 Python。训练、搜索、批量或并行仿真都放到服务器，别把用户的电脑拖垮；"
        "终端有内存守护，计算进程占内存过多会被终止并记入 guard.jsonl。\n"
        "- ./remote：push 同步工作区，run [--name] [--gpus none|auto|auto:N|0,1] [--hours H] --method 类别 --reason 目的 -- 命令 在服务器后台启动，"
        "status / logs / pull / stop 查看和取回，report 把结果 JSON 和曲线附到那次运行的记录上。命令在服务器上各自的运行目录里执行，工作区文件都在，"
        "写出的文件随运行结束自动拉回 remote-runs/<名字>/。\n"
        f"- 素材（inputs/）：{_inputs(s)}。\n"
        "- 经验："+("推荐路线每一步对应的同事经验用 studio_lab(action='experience', step=…, query=…) 查，按步骤和现象排好；下列经验卡整理得较早，作补充。" if route else "")
        +f"{_must_read(s,t.task)}"
        f"其余经验带标签或查询词检索：memory_search(task='{t.task}',scene='F501',robot='Apollo',tags=['dynamics'] 或 ['locomotion'] 或 ['compute'],query='几个关键词')，"
        "scene='F501-history' 单独查历史方法与反例；返回太多会截断并标 truncated，换更具体的标签或查询词再查，要用哪张先按 item_id 读全文。"
        "经验只当先验，按本次实测核对。绕行或站立先查 tags=['locomotion'] 的卡。\n"
        "- 工具：先读本项目 RESEARCH.md 和 studio.py（environment、rollout、scan_frames、gait、inspect、record、search 等），lab_*.py 可直接改；"
        "studio_lab(action='catalog') 列出平台接口，区间诊断可以用 scan 一次检查整段，时间点比较用 inspect 的 sample_times 和 compare_job_id。缺的工具自己写。"
        "宿主原生工具、文件编辑、终端、脚本、调试、检索与子代理都可以按原权限使用。\n"
        +route+
        "记录\n"
        "- 每次尝试都要留下记录：./research 和 ./remote run 自动各记一条，用 --method 和 --reason 写清方法类别和这次要验证什么；照同事文档里的方法自己实现的写 --source colleague-method。"
        "脚本里也可以用 studio.record 记录和补充漏斗、指标、曲线。阶段结论和下一步假设写在 notes/，便于接续。"
        +("建议记录时写上 --step 和 --segment（脚本里 studio.record(step=…, segment=…)），每一步做完用 studio.review 复看；不写也能运行，只是看板上看不出走到哪一步。" if route else "")+"\n"
        "- 不导入同事的存档答案（存档控制序列、调好的参数文件、权重）、旧运行或现成策略；不得改变验收条件或改用回放。勿外发私有材料。\n"
        "正式验收\n"
        "- 用 studio_lab 的 verify：可以复验训练出的网络，也可以复验冻结的控制器与参数（experiments/ 下的 python_controller 和 config_file 快照）。"
        "验收标准是冻结的，代理改不了；不能用留出结果调参。真实失败如实报告。\n"
        "团队\n"
        "- 如果收到 dlg- 委派编号，先查自己的委派，按职责执行。主代理通过 studio_status 读取本次项目，用 team_delegate 从 lead_instance_id 委派，"
        "先登记再实际使用宿主子代理。不能启动子代理时如实记录兼任。不要把登记当成启动。每个委派做多少次实验由执行者按证据决定，提交平台作业时给 reason 和 delegation_id。"
        f"读 skill_read(name='open-research')。\n"
        "- 启动 ./remote 运行或平台作业后可以结束本轮，终端会在它们结束时唤醒你接着做，不必用模型轮询。接续时先看 ./remote status、ledger.json 和团队回报，完成 team_report，引用 evidence.memory 的 memory_id。"
        "失效时检查日志和 inspect，决定改派、补实验或记录失败。\n"
        "- 审核角色 audit 要引用本次所选方案的实验记录和正式复验的 memory_id，顶层 review_verdict 可选 accept_dynamics、insufficient 或 reject。"
        "accept_dynamics 是证据审核。处理 hand_back，根委派回报，studio_finish 保存结论。\n"
        "简洁说明当前进度、证据与关键决策。工具回报与研究代码可以详尽。")


def create(profile,host,key,seconds):
    from cyberstudio.seed import ensure_tokens
    from cyberstudio.service import Cyber
    from research_team import provider
    from cyberstudio.ids import digest
    kit=Path(profile["kit"])
    meta=verify(kit,media=True)
    if meta["digest"]!=profile["digest"]:raise ValueError("素材版本不一致")
    if not isinstance(seconds,int) or not 0<seconds<=360000000:raise ValueError("请输入有效的授权时长")
    t=recipes.BY_ID[key]
    cfg=G.validate(**profile["server"])
    sid="studio-"+E.make_id()
    folder=Path(profile["runs"])/sid
    folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    os.environ["CYBERSTUDIO_ROOM"]=str(folder)
    E.bind()
    ensure_tokens()
    E.write(G._profile_path(),cfg)
    G._profile_path().chmod(0o600)
    E.write(folder/"room.json",dict(session=sid,fresh=True,package=str(kit),kit=meta["digest"],assets={},port=4343))
    cards=[c for c in provider.lessons() if c["source"]["experiment"] in ALLOWED]
    with closing(Cyber(role="platform",session="new-"+sid)) as svc:
        svc.init()
        from .lab_contract import register
        register(svc)
        if svc.store.memory(kind="lesson",limit=1):raise ValueError("研究库必须为空")
        svc.provider_setup("research_team",experience="0")
        svc.register_skills_dir("research_skills",provider.SKILLS)
        svc.register_skills_dir("openlab",E.HERE/"skills")
        ids={c["lesson_id"]:svc.lesson_record(c)["item_id"] for c in cards}
        expected={c["lesson_id"]:digest(c) for c in cards}
        roles=svc.team_roles()
        skills=svc.skills()
        matches,core={},{}
        for task in CORE:
            # Each must-read card by its number: in this library, same digest as the package, scoped to the task.
            for k in CORE[task]:
                item=svc.memory_read(ids[k]) if k in ids else {}
                lesson=item.get("lesson") or {}
                if (item.get("status")=="superseded" or lesson.get("lesson_id")!=k
                        or item.get("lesson_sha256")!=expected.get(k) or not _scoped(lesson,task)):
                    raise ValueError(f"关键经验 {k} 不在本库、摘要不符或不适用于 {task}")
            matches[task]={k:expected[k] for k in CORE[task]}
            core[task]={k:ids[k] for k in CORE[task]}
        if not set(E.ROLES)<=set(r["role"] for r in roles) or not any(x["name"]=="open-research" for x in skills):
            raise ValueError("缺少团队角色或研究工具协议")
        E.write(folder/"audit.json",dict(kit=meta["digest"],lessons=len(cards),roles=len(roles),
              skills=[x["name"] for x in skills],matched=matches,core=core,prior_projects=0,history_imported=False))
    mission=t.brief()|dict(budget=recipes.grant(seconds))
    setup=dict(id=sid,contract=True,host=host,scene="F501",robot="Apollo",hand="CyberHand",device="server",task=t.task,
               title=t.title,scope="gpu",mode="agent",iterations=None,recipe=key,fresh=True,kit=meta["digest"],
               gpu_seconds=seconds,server=cfg["host"],gpu=cfg["gpu"],profile_digest=G._digest(cfg),assets={},
               active_run=None,project_id=None,mission=mission,approved=False,state="ready",created=E.stamp(),
               core=core[t.task])
    E.write(S._path(sid),setup)
    return setup


def client_for(setup):
    from .gateway import SessionGateway
    cli=SessionGateway(setup["host"],setup["id"])
    cli.client={"name":"cyberstudio-terminal","version":"1"}
    return cli


def invoke(client,tool,**args):
    r=client.call(tool,args)
    if not r["ok"]:raise ValueError(r["error"]["message"])
    return r["result"]


def cohort_audit(client,s):
    """The researcher reads every must-read card through MCP by its item_id, as the guide tells it to."""
    info=E.read(E.home()/"audit.json")
    ids=(info.get("core") or {}).get(s["task"]) or {}
    sha=(info.get("matched") or {}).get(s["task"]) or {}
    matches=[]
    for k in CORE[s["task"]]:
        item=invoke(client,"memory_search",item_id=ids[k]) if k in ids else {}
        lesson=item.get("lesson") or {}
        if (lesson.get("lesson_id")==k and item.get("lesson_sha256")==sha.get(k) and item.get("status")!="superseded"
                and _scoped(lesson,s["task"])):
            matches.append(k)
    if len(matches)!=len(CORE[s["task"]]):
        raise ValueError("研究者通过 MCP 按编号未读到关键经验 "+str(sorted(set(CORE[s["task"]])-set(matches))))
    info["researcher_visible"]=matches
    E.write(E.home()/"audit.json",info)
    return info


def summary(s):
    return dict(project=s["id"],status=s["status"],remaining=lab_tools.ledger(s)["remaining_s"],
                jobs=[lab_tools.brief(j) for j in s["gpu"]["jobs"]])



def host_receipt(host,output,stderr,rc,setup):
    """Record public event types and usage, never prompt, raw output, credentials or private reasoning."""
    events={}
    children=set()
    usage={}
    failures=[]
    for line in output.splitlines():
        try:r=json.loads(line)
        except ValueError:continue
        if not isinstance(r,dict):continue
        item=r.get("item") or {}
        key=(r.get("type","")+"."+str(item.get("type") or "")).rstrip(".")
        events[key]=events.get(key,0)+1
        if item.get("type")=="command_execution" and r.get("type")=="item.completed":
            outcome="command.ok" if item.get("exit_code")==0 else "command.error"
            events[outcome]=events.get(outcome,0)+1
        if key=="turn.completed":usage=r.get("usage") or {}
        if item.get("type")=="collab_tool_call" and item.get("tool")=="spawn_agent" and item.get("status")=="completed":
            children.update(item.get("receiver_thread_ids",[]))
        if key in ("turn.failed","error"):
            failures.append(str(r.get("message") or (r.get("error") or {}).get("message",""))[:260])
    if rc and not failures:
        failures=[s[:240] for s in stderr.splitlines() if any(x in s.lower() for x in
                  ("error:","not trusted","unauthorized","not logged","denied","failed to","requires"))][-2:]
    import re
    failures=[re.sub(r"sk-[A-Za-z0-9_-]+|Bearer\s+\S+","[redacted]",t) for t in failures]
    row=dict(time=E.stamp(),host=host,exit_code=rc,events=events,usage=usage,spawned=len(children),errors=failures)
    with (E.home()/"host-events.jsonl").open("a") as f:print(json.dumps(row,ensure_ascii=False),file=f)
    if rc and failures:print("  宿主反馈 · "+failures[-1][:180],flush=True)


def start(profile,host,key,seconds):
    from . import launcher
    s=create(profile,launcher.HOSTS[host],key,seconds)
    s=S.approve(s["id"])
    return execute(s)


def refresh(s,state):
    from . import fresh_view
    fresh_view.write(s,state)


def _remote(s):
    """The session's ./remote view, or None when it cannot be opened (the host still runs)."""
    from . import lab_remote
    try:
        return lab_remote.Lab.load(s["id"])
    except (ValueError,OSError,KeyError) as exc:
        print("  ./remote 暂不可用 · "+str(exc)[:160],flush=True)
        return None


def _recap(s):
    """Progress handed to a new host conversation when the earlier one cannot be continued."""
    from . import attempts
    rows=attempts.load()[-12:]
    lines=[f"{a['id']} · {a.get('where')} · {a.get('method')} · {a.get('title') or ''} · {a.get('status')}"
           +(f" · 退出码 {a['exit_code']}" if a.get("exit_code") is not None else "") for a in rows]
    return ("这是同一研究的新一段对话，上一段对话无法接续。先读 notes/、./remote status、ledger.json 和 studio_status 了解进展。"
            +("最近的尝试记录：\n"+"\n".join(lines) if lines else "还没有尝试记录。"))


def _poll(c,s,folder,previous,renderer):
    """One pass over the platform jobs in flight. ``poll`` closes the attempt of a job that ended.
    Returns the jobs that were busy and a note for each that ended."""
    news=[]
    state=E.read(folder/"run.json")
    busy=[j for j in state["gpu"]["jobs"] if j["status"] in lab_tools.BUSY]
    for job in busy:
        out=invoke(c,"studio_lab",action="poll",job_id=job["id"])
        tick=out["status"],out.get("steps")
        if previous.get(job["id"])!=tick:
            status,steps=tick
            denom=job.get("planned_steps")
            label={"running":"运行中","completed":"已完成","partial":"已保存中途策略",
                   "failed":"执行失败","interrupted":"网络暂时中断，自动重连原作业"}.get(status,status)
            progress=f" · {steps} 步" if steps else ""
            if steps and denom and job["mode"]=="new":progress=f" · {steps}/{denom} 步"
            end="\033[K\r" if sys.stdout.isatty() and status in lab_tools.BUSY else "\n"
            print("  "+out["action"]+" · "+label+progress,flush=True,end=end)
            refresh(s,E.read(folder/"run.json"))
            previous[job["id"]]=tick
        if out["status"] not in lab_tools.BUSY:
            news.append(f"平台作业 {out['id']}（{out['action']}）状态 {out['status']}，记录 {out.get('memory_id')}，从 studio_status 取回并完成相应回报。")
            if renderer[0] is None or renderer[0].poll() is not None:
                with (E.home()/"render.log").open("ab") as f:
                    renderer[0]=subprocess.Popen([sys.executable,"-B","-m","studio_session.lab_render"],
                            cwd=E.home(),env=os.environ.copy(),stdin=subprocess.DEVNULL,
                            stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
    return busy,news


def _wait(c,s,folder,lab,renderer):
    """Wait locally while platform jobs or ./remote runs are going. Returns what ended, for the next prompt."""
    news,previous,shown,last_remote,lost=[],{},{},0.,None
    while True:
        busy,ended=_poll(c,s,folder,previous,renderer)
        news+=ended
        waiting=[]
        if lab and (time.monotonic()-last_remote>=30 or not news):
            last_remote=time.monotonic()
            try:
                lab.refresh(pull=True)
                ended=lab.news()
                waiting=lab.waiting()
                lost=None
            except Exception as exc:               # a dropped tunnel only delays the wake-up
                print("  ./remote 查询暂时失败，稍后重试 · "+str(exc)[-160:],flush=True)
                ended,waiting=[],lab.waiting()
                lost=lost or time.monotonic()
                if time.monotonic()-lost>1800:
                    news.append("服务器已经 30 分钟连不上，"+"、".join(r["name"] for r in waiting)+" 的状态未知，记录仍标为运行中。")
                    return news
            for r in waiting:
                minutes=int((r.get("wall_s") or 0)//300)*5
                if shown.get(r["name"])!=minutes:
                    print(f"  ./remote {r['name']} · 运行中 · 已用 {minutes} 分钟",flush=True)
                    shown[r["name"]]=minutes
            for r in ended:
                print(f"  ./remote {r['name']} · {r['status']}"+(f" · 退出码 {r['exit_code']}" if r.get("exit_code") is not None else ""),flush=True)
                news.append(f"服务器运行 {r['name']} 已结束：{r['status']}"
                            +(f"，退出码 {r['exit_code']}" if r.get("exit_code") is not None else "")
                            +f"，用时 {r.get('wall_s',0)} 秒，记录 {r['attempt']}"
                            +(f"，结果已拉回 {r['pulled']}/（日志 run.log）" if r.get("pulled") else "，结果还没拉回，用 ./remote pull")+"。")
            if ended:lab.mark_notified([r["name"] for r in ended])
        else:
            waiting=lab.waiting() if lab else []
        from . import fresh_view
        if fresh_view.changed(previous):refresh(s,E.read(folder/"run.json"))   # attempts / guard / growing curves
        if news:
            if waiting:news.append("仍在运行："+"、".join(r["name"] for r in waiting)+"，结束时还会唤醒你。")
            return news
        if not busy and not waiting:return news
        time.sleep(6 if busy else 10)


def _ready(s):
    """Everything execute() does before it starts a host, shared with app_mode.prepare: the MCP-side audit of
    a new library, the active run, the server inputs and the workspace (guide, launchers, roles and agents)."""
    from . import launcher
    sid=s["id"]
    if s["active_run"]:
        print("  接回指定研究 "+s["active_run"],flush=True)
    else:
        info=cohort_audit(client_for(s),s)
        print(f"  独立空库已核对 · {info['roles']} 个角色 · {info['lessons']} 条经验 · 无预训练策略",flush=True)
    s=S.update(sid,state="active")
    c=client_for(s)
    if not s["active_run"]:
        invoke(c,"studio_open",goal=s["mission"]["goal"])
        s=S.read(sid)
    folder=E.run_path(s["active_run"])
    lab=_remote(s)
    if lab:
        try:
            info=lab.ensure_inputs()
            print("  服务器素材已同步 · "+s["server"]+(f" · {info['cores']} 核" if info.get("cores") else ""),flush=True)
        except Exception as exc:
            print("  服务器素材暂未核对，./remote 首次运行时会重试 · "+str(exc)[-160:],flush=True)
    path=launcher._prepare(sid,s)
    return s,c,folder,lab,path


def _finish(sid,renderer):
    """When nobody follows the research any more: hand it back, let the renderer end, draw the final view."""
    S.update(sid,state="returned")
    if renderer[0] and renderer[0].poll() is None:
        renderer[0].wait()
    if S.read(sid).get("active_run"):
        try:
            from .lab_render import materialize
            current=S.read(sid)
            record=E.read(E.run_path(current["active_run"])/"run.json")
            from .lab_workspace import sync
            sync(current)
            materialize(current,record)
            refresh(current,record)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            print("  可视化暂未生成，训练回执已独立保留 · "+str(exc)[:180])


def execute(s):
    from . import launcher,conversation
    host=next(k for k,v in launcher.HOSTS.items() if v==s["host"])
    sid=s["id"]
    print("  "+s["title"]+" · "+s["host"]+" · "+s["server"]+" / GPU "+s["gpu"],flush=True)
    print("  研究目录 "+str(E.home()),flush=True)
    print("  可写工作区 "+str(E.home()/"workspace"/sid),flush=True)
    with G._exclusive(E.home()/"controller.json"):
        renderer=[None]
        resumed=bool(s["active_run"])
        try:
            s,c,folder,lab,path=_ready(s)
            cmd=launcher._command(host,sid,path,"",s)
            env={k:v for k,v in os.environ.items() if not k.startswith(("CYBER_","F501_","CYBERSTUDIO_")) and k not in ("TR","W","RR","SF","LAB")}
            env.update(launcher._environment())
            prompt=recipes.mission(s)
            print("  新研究 · 原始示范和运动学参考" if not E.read(folder/"run.json")["gpu"]["jobs"] else "  已核对当前项目",flush=True)
            print("  本次进度 "+(E.home()/"index.html").as_uri(),flush=True)
            first,carry=True,[]
            if resumed:prompt="用户接续了这次研究。先看 notes/、./remote status、ledger.json 和 studio_status，再按目标继续。"+prompt
            while True:
                state=E.read(folder/"run.json")
                refresh(s,state)
                if state["status"]!="running":return 0
                news=carry+_wait(c,s,folder,lab,renderer)
                carry=[]
                if news:
                    prompt="继续同一研究。"+"".join(news)+"依据实测决定下一步；正式复验结束则独立审核并归档。"
                elif not first:
                    print(f"  已保留实验。需要时运行 cyberstudio studio research-lab resume {sid}")
                    return 0
                if (resumed or not first) and not conversation.thread(host,s):prompt=_recap(s)+"\n\n"+prompt
                from .lab_workspace import sync
                sync(s)
                before={j["id"] for j in state["gpu"]["jobs"]}
                rc=conversation.run(host,cmd,prompt,path,env,s,recap=lambda:_recap(s))
                first=False
                final=E.read(folder/"run.json")
                carry=[f"平台作业 {j['id']}（{j['action']}）在上一轮里已经结束，状态 {j['status']}，核对回执后继续。"
                       for j in final["gpu"]["jobs"] if j["id"] not in before and j["status"] not in lab_tools.BUSY]
                refresh(s,final)
                if final["status"]!="running":
                    sel=final.get("selected")
                    if sel and sel.get("kind","policy")=="policy":print("  策略 "+str(folder/sel["training"]/"policy.pt"))
                    elif sel:print(f"  复验对象 {sel['kind']} · 作业 {sel['training']}")
                    return rc
                if rc:
                    print(f"  宿主这一轮没有完成，服务器上的运行照常继续并记录。接续：cyberstudio studio research-lab resume {sid}")
                    return rc
        except KeyboardInterrupt:
            # SIGINT is an explicit stop here. A closed terminal without SIGINT is resumable.
            stop(sid)
            return 130
        finally:
            _finish(sid,renderer)


def stop(sid):
    s=S.read(sid)
    if not s or not s.get("fresh"):return
    lab=_remote(s)
    if lab:
        try:
            for name,result in lab.stop_all().items():print(f"  ./remote {name} · 已停止 · {result}",flush=True)
        except Exception as exc:
            print("  服务器运行没能确认停止，请用 ./remote status 核对 · "+str(exc)[-160:],flush=True)
    if not s.get("active_run"):return
    folder=E.run_path(s["active_run"])
    cfg=G.profile()
    if G._digest(cfg)!=s["profile_digest"]:raise ValueError("授权主机发生变化")
    with E.locked(folder):
        state=E.read(folder/"run.json")
        if state["status"]!="running":return
        for j in state["gpu"]["jobs"]:
            if j["status"] in lab_tools.BUSY:
                transport.cancel(cfg,sid,j["id"])
                for _ in range(18):
                    result=transport.poll(cfg,sid,j["id"])
                    if result["status"]!="running":break
                    time.sleep(1)
                else:raise ValueError("尚未确认远端停止，请按原编号核查")
                j.update(status="stopped",stop_reason="user",seconds=result["seconds"])
                lab_tools.close_attempt(state,j,None)
        state.update(status="stopped",conclusion="用户停止，保留已有实验产物。")
        from .work import event
        event(state,E.LEAD,"已停止","用户主动停止",tag="alert")
        refresh(s,state)


def main(argv):
    p=argparse.ArgumentParser(prog="cyberstudio studio research-lab")
    subs=p.add_subparsers(dest="cmd",required=True)
    init=subs.add_parser("prepare")
    init.add_argument("--training")
    init.add_argument("--research")
    init.add_argument("--kit",required=True)
    init.add_argument("--runs",required=True)
    for flag in ("server","work","python","gpu"):init.add_argument("--"+flag)
    init.add_argument("--install-backend",action="store_true")
    init.add_argument("--activate",action="store_true")
    init.add_argument("--python-controllers",action="store_true",help="在服务器上配置独立 Python 控制器运行时")
    go=subs.add_parser("start")
    go.add_argument("--host",choices=["codex","claude"],required=True)
    go.add_argument("--task",choices=["ignite","chair"],required=True)
    go.add_argument("--minutes",type=int,required=True)
    go.add_argument("--execute",action="store_true")
    app=subs.add_parser("prepare-app",help="为 Claude 桌面 app 的新对话准备研究工作区（MCP、钩子、说明），不启动宿主")
    app.add_argument("--task",choices=["ignite","chair"],required=True)
    app.add_argument("--minutes",type=int,required=True)
    look=subs.add_parser("watch",help="在 app 会话旁看守：本机内存、看板、服务器运行与平台作业")
    look.add_argument("session")
    look.add_argument("--host-pid",type=int,help="app 会话的 claude 进程号；不给就按工作目录查找")
    look.add_argument("--guard-mb",type=float,help="本机计算进程的内存上限（MB），默认沿用守护的上限")
    for op in ("resume","stop","status"):
        sub=subs.add_parser(op)
        sub.add_argument("session")
    more=subs.add_parser("extend",help="为这次研究延长服务器授权时间（只在终端由用户确认）")
    more.add_argument("session")
    more.add_argument("--minutes",type=int,required=True)
    a=p.parse_args(argv)
    base=E.home()/"first-use.json"
    if a.cmd=="prepare":
        kit=Path(a.kit).resolve()
        if not kit.exists():
            if not a.training or not a.research:p.error("请提供示范包与原片目录")
            make(a.training,a.research,kit)
        meta=verify(kit,True)
        from .fresh_view import build_preview
        build_preview(kit)
        if any((a.server,a.work,a.python,a.gpu)):
            if not all((a.server,a.work,a.python,a.gpu)):p.error("请同时指定 --server --work --python --gpu")
            root=Path(a.work).parent/"openlab-v1"/("inputs-"+meta["digest"][:12])
            cfg=G.validate(a.server,str(root),a.work,a.python,a.gpu)
        else:cfg=G.profile()
        if a.install_backend:transport.provision(kit,cfg)
        if a.python_controllers:transport.provision_controller(cfg)
        profile=dict(kit=str(kit),digest=meta["digest"],server=cfg,runs=str(Path(a.runs).resolve()),active=a.activate)
        E.write(base,profile)
        print("已登记原始示范与运动学参考 · "+meta["digest"][:12])
        return 0
    profile=E.read(base)
    if a.cmd=="start":
        if not a.execute:p.error("请明确 --execute 才能开始使用模型与训练机")
        if a.minutes<=0:p.error("请指定正数分钟")
        return start(profile,"claude-code" if a.host=="claude" else "codex","full-"+a.task,a.minutes*60)
    if a.cmd=="prepare-app":
        if a.minutes<=0:p.error("请指定正数分钟")
        from . import app_mode
        print(json.dumps(app_mode.prepare(profile,a.task,a.minutes),ensure_ascii=False))
        return 0
    if not S.SESSION.fullmatch(a.session):p.error("无效会话号")
    root=Path(profile["runs"])/a.session
    if not (root/"room.json").is_file():p.error("找不到此实验")
    os.environ["CYBERSTUDIO_ROOM"]=str(root)
    E.bind()
    s=S.read(a.session)
    if a.cmd=="resume":return execute(s)
    if a.cmd=="watch":
        from . import app_mode
        return app_mode.watch(a.session,a.host_pid,a.guard_mb)
    if a.cmd=="extend":
        if not sys.stdin.isatty():p.error("延长授权要在终端由用户确认")
        if not 0<a.minutes<=6000000:p.error("请指定正数分钟")
        if input(f"  为 {a.session} 再授权 {a.minutes} 分钟服务器时间？[y/N] ").strip().lower()!="y":return 1
        from . import lab_remote
        lab_remote.extend(a.session,a.minutes*60)
        lab=_remote(s)
        if lab:print("  已延长 · 剩余 "+str(lab.budget()["remaining_s"])+" 秒")
        return 0
    if a.cmd=="stop":stop(a.session)
    else:
        out=summary(E.read(E.run_path(s["active_run"])/"run.json"))
        lab=_remote(s)
        if lab:out.update(server_budget=lab.budget(),remote=[{k:r.get(k) for k in ("name","status","exit_code","wall_s","gpus","method","attempt")}
                                                              for r in lab.records()])
        print(json.dumps(out,ensure_ascii=False))
    return 0



def menu(profile,initial=None,initial_task=None):
    """No history or resume choice on the new-research path. Resume is explicit by session."""
    from . import workspace as ui,launcher
    import webbrowser
    O=ui.Option
    root=E.home()
    opts=[O(t.title,t.window) for t in recipes.RESEARCH_TASKS]
    os.environ["CYBERSTUDIO_FIRST_USE"]="1"
    host=initial
    while True:
        if not host:
            choice=launcher._menu()
            if choice is None:return 0
            if choice in ("web","demo"):
                if choice=="demo":
                    webbrowser.open((Path(profile["kit"])/"index.html").as_uri())
                else:
                    pages=sorted(Path(profile["runs"]).glob("studio-*/index.html"),reverse=True)
                    if not pages:
                        print("  还没有研究记录。")
                        continue
                    n=ui.pick("CyberStudio",2,"仅查看历史记录",[O(p.parent.name) for p in pages])
                    if isinstance(n,int):webbrowser.open(pages[n].as_uri())
                continue
            host=launcher._host(choice)
        label=launcher.HOSTS[host]
        if initial_task:
            i=1 if initial_task in ("chair","full-chair") else 0
            initial_task=None
        else:
            i=ui.pick(label,0,"选择完整任务",opts,["Apollo × CyberHand（CyberDex） · F501"],
                      "新研究读取人类示范与标注、运动学参考和同事经验，不导入现成答案。")
        if i=="quit":return 0
        if i=="back":
            host=None
            continue
        task=recipes.RESEARCH_TASKS[i]
        minutes=180
        while True:
            cfg=profile["server"]
            rows=[f"{cfg['host']} / GPU {cfg['gpu']}  ·  Apollo + CyberHand",task.goal,
                  "方法、实验次数、并行度由代理按证据决定",f"授权 {minutes} 分钟服务器作业时间",
                  "独立空库 · 不导入存档答案或现成策略"]
            selected=ui.pick(label,1,task.title,
                    [O("开始新研究","连接 "+label+"，按完整任务研究与正式验收"),
                     O("看示范和运动学参考","原片与运动学映射，未训练"),
                     O("调整作业预算",str(minutes)+" 分钟"),
                     O("训练服务器",cfg["host"]+" / GPU "+cfg["gpu"])],rows,
                    "仅开始新研究会调用模型并授权提交实验。")
            if selected=="quit":return 0
            if selected=="back":break
            if selected==0:
                return start(profile,host,task.key,minutes*60)
            if selected==1:
                webbrowser.open((Path(profile["kit"])/"index.html").as_uri()+"#"+task.task)
            if selected==2:
                v=input("  分钟数，回车保留当前值 › ").strip()
                if v.isdecimal() and 0<int(v)<=6000000:minutes=int(v)
            if selected==3:
                change={}
                for k,title in (("host","SSH 别名"),("python","训练解释器"),("work","作业目录"),("gpu","分配的 GPU")):
                    v=input(f"  {title} [{cfg[k]}] · q 返回 › ").strip()
                    if v.lower() in ("q","/q"):break
                    change[k]=v or cfg[k]
                else:
                    new=G.validate(**(cfg|change))
                    if input("  将示范数据和训练环境部署到所选服务器并保存？[y/N] ").strip().lower()=="y":
                        transport.provision(Path(profile["kit"]),new)
                        profile["server"]=new
                        E.write(root/"first-use.json",profile)

