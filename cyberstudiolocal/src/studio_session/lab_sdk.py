"""Copied to studio.py in a new research workspace. Edit and test freely.

environment/rollout/inspect/summary: run and read the F501 episode locally (single light checks).
record: report an attempt you ran yourself (method, control source, evidence, result funnel, curves, artifacts)
into the platform's attempts.jsonl, so the dashboard shows it. search: gradient-free policy search (lab_search).
review: record the recheck of one route step (exit checks, images); experience / route: colleagues' experience
and the recommended route (studio_session.playbook). The route is a recommendation, not a rule.
"""
from pathlib import Path
import json
import numpy as np
import mujoco as mj
import lab_gait as gait
import lab_physics as physics
from lab_pyctrl import Local
from lab_scan import scan as scan_frames
from studio_session.lab_tools import Config

ROOT=Path(__file__).resolve().parent
INPUTS=ROOT/"inputs"
TASK=json.loads((ROOT/"task.json").read_text())["task"]


def environment(config=None):
    if isinstance(config,(str,Path)):config=json.loads(Path(config).read_bytes())
    c=Config.model_validate(config or {}).model_dump(mode="json")
    m,s,q=physics.reference(INPUTS,TASK,c["edits"])
    e=physics.Episode(m,s,q,c)
    if c["python_controller"]:
        e.plugin=Local(ROOT/"experiments"/c["python_controller"],[m.actuator(i).name for i in range(m.nu)])
        e.reset()
    return e


def rollout(env,seconds=None,policy=None,seed=0,jitter=0.,out=None):
    """Local development only. No automatic remote submissions or passes for truncated tests."""
    x=env.reset(seed,jitter)
    observations=[]
    states=[env.initial]
    while seconds is None or env.d.time+1e-9<seconds:
        u=np.zeros(env.m.nu) if policy is None else np.asarray(policy(x,env),float)
        x,r,done,_=env.step(u)
        observations.append(env.s.copy())
        states.append(env.d.qpos.copy())
        if done:break
    if out:
        names=list(observations[0])
        np.savez_compressed(out,qpos=states,signals=[[r[k] for k in names] for r in observations],names=names,hz=50)
    return env.report(),observations


def inspect(path):
    with np.load(path,allow_pickle=False) as z:
        return z["qpos"],dict(zip(z["names"].tolist(),z["signals"].T))


def summary(rows):
    """Per-step development diagnostics. Peak slip is only meaningful on a loaded foot."""
    table=[]
    for step in sorted({int(r["step_number"]) for r in rows}):
        part=[r for r in rows if r["step_number"]==step]
        table.append(dict(step=step,end_s=round(part[-1]["time"],3),
            balance_error=max(r["com_error"] for r in part),foot_error=max(r["foot_error"] for r in part),
            max_slip=max(max(r["left_slip"],r["right_slip"]) for r in part),
            clearance=[max(r[s+"_clearance"] for r in part) for s in ("left","right")],
            load=[max(r[s+"_fz"] for r in part) for s in ("left","right")]))
    return table


def _attempts():
    from studio_session import attempts
    return attempts


def _search():
    try:
        import lab_search
    except ImportError:
        from studio_session import lab_search
    return lab_search


def _curves(items):
    out=[]
    for c in items or []:
        if isinstance(c,dict):out.append(dict(c))
        elif isinstance(c,(list,tuple)) and len(c) in (2,3):
            out.append(dict(kind=c[0],path=str(c[1]),**({"label":c[2]} if len(c)==3 else {})))
        else:raise ValueError("曲线写成 (kind, path) 或 (kind, path, label)，kind 是 training/search/episode")
    return out


def record(title=None,method=None,*,attempt=None,where=None,evidence=None,source=None,detail=None,reason=None,
           funnel=None,result=None,curves=None,artifacts=None,status=None,root=None,**fields):
    """Report an attempt to the platform. Returns its id; pass it back as ``attempt=`` to add or change fields.

    method: rl-neural / policy-search / feedback-controller / trajectory-optimization / kinematic / analysis / other.
    source (control source): agent / colleague-method / colleague-archive / platform.
    evidence: human / kinematic / sim-server / sim-local / replay-archived.
    funnel: [{"name": "双手同时受力", "state": "pass"/"fail"/"not_reached"/"unknown", ...}] goes into result["funnel"].
    curves: [("search", "out/s/search.jsonl"), ("episode", "out/run.npz", "标签")] or dicts with kind/path.
    status: running (default for a new attempt) / finished / failed / stopped. Other attempts fields pass through.
    step / segment / phenomenon: where on the recommended route (step='S3', segment='推') and what you saw, one sentence.
    With phenomenon, colleagues' similar rows are printed (full text of the best few, an index of the rest) and logged
    as pushed, like ./research --phenomenon; only once per attempt and phenomenon. The step's exit checks are not
    printed here (record may run in a loop): ./research shows them at the end, studio.review after a step.
    Records describe what was tried; formal acceptance is decided by the platform's frozen criteria, not here.
    """
    A=_attempts()
    body=dict(fields)
    # Same rule as studio_lab(action='record'): ids, job ids and verdicts belong to the platform.
    for key in ("id","job_id","verdict"):
        if key in body:raise ValueError(key+" 由平台填写")
    if where=="platform-job" or "platform" in (source,body.get("control_source")):raise ValueError("平台作业的记录由平台根据服务器回执写")
    if attempt is not None:
        try:cur=A.get(attempt,root)
        except KeyError:raise ValueError("没有这条尝试记录："+str(attempt)) from None
        if cur.get("where")=="platform-job":raise ValueError("平台作业的记录由平台根据服务器回执写，代理不能改")
    for key,value in (("title",title),("method",method),("where",where),("evidence",evidence),("control_source",source),
                      ("method_detail",detail),("reason",reason),("artifacts",None if artifacts is None else [str(a) for a in artifacts]),
                      ("status",status)):
        if value is not None:body[key]=value
    if curves is not None:body["curves"]=_curves(curves)
    body,notes=A.clean_route(body)
    for n in notes:print(n)
    if result is not None or funnel is not None:
        body["result"]=dict(result or {})
        if funnel is not None:body["result"]["funnel"]=list(funnel)
    if attempt is None:
        body.setdefault("where",_search().location())
        if not body.get("method"):raise ValueError("新尝试要写 method")
        if body.get("status") in ("finished","failed","stopped"):body.setdefault("finished",A.now())
        aid=A.start(root,**body)
        _phenomenon(aid,body,None,root)
        return aid
    before=cur.get("phenomenon")
    A.update(attempt,root,**body)
    _phenomenon(attempt,{**cur,**body},before,root)
    return attempt


def _phenomenon(aid,att,before,root):
    """Colleagues' rows for a phenomenon reported through record; once per attempt and phenomenon. Never raises."""
    said=att.get("phenomenon")
    if not said or said==before:return
    try:
        from studio_session.research_run import phenomenon_lines
        lines=phenomenon_lines(_playbook(),aid,TASK,att.get("step"),att.get("segment"),said,_root(root),once=True)
        if lines:print("\n".join(lines))
    except Exception as exc:
        print(f"（同事经验没能查到：{type(exc).__name__} {str(exc)[:160]}；记录已经写好）")


def _playbook():
    from studio_session import playbook
    return playbook


def _root(root):
    from studio_session import env
    return Path(root) if root else env.home()


TAKE="取全文：studio_lab(action='experience', row_id='编号')，脚本里是 studio.experience(row_id='编号')"


def _index(PB,step,segment,shown):
    """The rest of the segment's (or the step's general) phenomena, ids and openings only."""
    fn=getattr(PB,"index_text",None)
    text=fn(task=TASK,step=step,segment=segment,exclude=list(shown)) if fn else ""
    return text+"\n"+TAKE if text else ""


def _rows(PB,rows,root,aid,why,step=None,segment=None,head="同事遇到过的类似现象：\n"):
    shown=[r.get("id") for r in rows]
    if rows:print(head+PB.render_rows(rows))
    index=_index(PB,step,segment,shown)
    if index:print(index)
    if rows:PB.log_push(_root(root),aid,shown,why)
    elif PB.steps():print("表里没有找到类似的现象；解决后可以用 studio_lab(action='experience_add') 记回来")
    return shown


def review(step,checks,*,images=None,note=None,segment=None,attempt=None,root=None):
    """Recheck one route step once it is done. Writes an analysis attempt (or updates ``attempt=``) and prints
    the step's exit checks and next step; for failed checks also colleagues' similar phenomena.

    checks: [("名字", "pass"/"fail"/"not_reached"/"unknown"), ("名字", "fail", "备注")] or dicts with name/state/note.
    images: paths of the pictures you looked at. Returns {"attempt", "review": pass/fail/partial, "pushed": [行编号]}.
    """
    items=[]
    for c in checks or []:
        if isinstance(c,dict):name,state,why=c.get("name"),c.get("state"),c.get("note")
        elif isinstance(c,(list,tuple)) and len(c) in (2,3):name,state,why=(*c,None)[:3]
        else:raise ValueError("检查写成 (名字, 状态) 或 (名字, 状态, 备注)，状态是 pass/fail/not_reached/unknown")
        if not name:raise ValueError("每项检查要写名字")
        items.append(dict(name=str(name),state=state,**({"note":str(why)} if why else {})))
    PB=_playbook()
    try:card=PB.step_card(step,TASK)
    except Exception:card=None
    body=dict(step=step,review=dict(checks=items,images=[str(i) for i in images or []]))
    if segment:body["segment"]=segment
    if note:body["note"]=note
    funnel=[dict(event=c["name"],state=c["state"],**({"note":c["note"]} if "note" in c else {})) for c in items]
    if attempt is None:
        aid=record("复看 "+str(step)+(" "+card["title"] if card and card.get("title") else ""),"analysis",status="finished",
                   funnel=funnel,root=root,**body)
    else:
        try:result=dict(_attempts().get(attempt,root).get("result") or {})
        except KeyError:raise ValueError("没有这条尝试记录："+str(attempt)) from None
        result.setdefault("funnel",funnel)       # a run's own funnel stays; the review is kept in review
        aid=record(attempt=attempt,result=result,root=root,**body)
    states=[c["state"] for c in items]
    verdict="pass" if states and all(s=="pass" for s in states) else "fail" if "fail" in states else "partial"
    pushed=[]
    try:
        known=PB.steps()
        if known and step not in known:print(f"{step} 不在推荐路线里（可用的步骤：{'、'.join(known)}），这次照常记下了。")
        text=PB.render_step(step,TASK)
        if text:print(text)
        bad=[c for c in items if c["state"]=="fail"]
        if bad:
            query="；".join(c["name"]+(" "+c["note"] if c.get("note") else "") for c in bad)
            pushed=_rows(PB,PB.lookup(task=TASK,step=step,segment=segment,query=query,limit=4),root,aid,"review",step,segment)
    except Exception as exc:
        print(f"（流程提示没能生成：{type(exc).__name__} {str(exc)[:160]}；复看已经记下）")
    return dict(attempt=aid,review=verdict,pushed=pushed)


def experience(step=None,segment=None,query=None,row_id=None,limit=4,root=None):
    """Colleagues' experience rows for a step / action segment / keywords (or one row by id). Prints and returns them."""
    PB=_playbook()
    rows=PB.lookup(task=TASK,step=step,segment=segment,query=query,row_id=row_id,limit=limit)
    if row_id is not None:
        if rows:
            print(PB.render_rows(rows))
            PB.log_push(_root(root),None,[r.get("id") for r in rows],"lookup")
        elif PB.steps():print("没有这个编号的经验")
        return rows
    _rows(PB,rows,root,None,"lookup",step,segment,head="")
    return rows


def route():
    """The recommended route for this task (None when this install has none)."""
    return _playbook().workflow(TASK)


def search(rollout,init,**options):
    """Gradient-free policy search (ARS or CEM) over whole rollouts. See lab_search.run for the options.

    Records one policy-search attempt whose search curve is out/search.jsonl; resumes from out/state.json."""
    return _search().run(rollout,init,**options)


if __name__=="__main__":
    env=environment()
    print(TASK,env.a,env.b,env.m.nu,"actuators")
    print("feet x,y,z,yaw",gait.footprints(env.m,env.d))
    print("CoM",env.d.subtree_com[gait.layout(env.m).root],"state fields",list(env.s))
