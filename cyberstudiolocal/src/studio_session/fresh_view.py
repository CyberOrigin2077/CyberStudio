"""Read-only progress page of a first-use research room (``E.home()/index.html``). No job endpoint.

The page is rebuilt from files only: ``run.json`` (platform jobs and team events), ``attempts.jsonl``
(every attempt, whoever ran it), ``guard.jsonl`` (processes the local guard stopped) and the curve and
artifact files those records point to. It labels where each thing came from: human demonstration,
kinematic candidate, physics on the server or locally, or an archived replay. The colleague baseline
sits in its own column and is drawn only as dashed reference lines. Steps an attempt never reached are
shown as "没走到", never as a failure or a zero. Files under out/, notes/ and remote/ that no attempt
references are counted so the agent can register them.
"""
from __future__ import annotations
from html import escape as esc
from pathlib import Path
import datetime
import os
import json
import subprocess
import time

from . import env as E, attempts as AT

WHERE={"local":"本机","server":"服务器","platform-job":"平台作业"}
METHOD={"rl-neural":"神经网络 RL","policy-search":"策略搜索","feedback-controller":"反馈控制器",
        "trajectory-optimization":"轨迹优化","kinematic":"运动学","analysis":"分析","other":"其他"}
SOURCE={"agent":"代理自写","colleague-method":"同事方法（移植）","colleague-archive":"同事存档","platform":"平台"}
EVIDENCE={"human":"人类示范","kinematic":"运动学候选","sim-server":"服务器物理仿真","sim-local":"本机物理仿真",
          "replay-archived":"存档重放"}
STATUS={"running":"进行中","finished":"已结束","failed":"运行出错","stopped":"已停止"}
STATE={"pass":"通过","fail":"失败","not_reached":"没走到","unknown":"未判定"}
VERDICT={"pass":"通过","accept":"通过","accept_dynamics":"通过","fail":"未通过","reject":"未通过",
         "insufficient":"证据不足","not_reached":"没走到","unknown":"未判定"}
GUARD={"term":"已终止（TERM）","kill":"已强制结束（KILL）","warn":"告警"}
VIDEO=(".mp4",".webm",".mov",".m4v")
UNREGISTERED=("out","notes","remote","remote-runs")
# Cost keys written by research_run (local), ./remote, platform jobs and lab_search. "gpu" of a platform job is a
# card index, not GPU seconds; server_seconds is the job's own duration on the server.
WALL=("wall_s","wall_seconds","wall","seconds","elapsed_s","server_seconds")
GPU_S=("gpu_s","gpu_seconds")
MEM=("peak_rss_mb","peak_child_rss_mb","peak_mb","rss_mb","peak_memory_mb","max_rss_mb")
COST={"cpu_s":"CPU 核秒","workers":"并行进程","rollouts":"整段仿真","gpu_ids":"GPU 卡","gpu":"GPU 卡号","device":"设备",
      "reserved_s":"预留","reserved_seconds":"预留","queued_seconds":"排队"}
TIMED=("cpu_s","reserved_s","reserved_seconds","queued_seconds")
SHOWN_CURVES=6


def _text(v,n=400):
    return esc(str(v)[:n]) if v not in (None,"") else ""


def _when(v):
    try:return datetime.datetime.fromisoformat(str(v)).strftime("%m-%d %H:%M:%S")
    except ValueError:return str(v)[:19]


def _val(v):
    if isinstance(v,bool):return "是" if v else "否"
    if isinstance(v,float):return f"{v:.4g}"
    if isinstance(v,(dict,list)):
        s=json.dumps(v,ensure_ascii=False,default=str)
        return s if len(s)<=80 else s[:79]+"…"
    return str(v)[:120]


def _duration(s):
    s=float(s)
    return f"{s:.1f} 秒" if s<120 else f"{s/60:.1f} 分钟" if s<7200 else f"{s/3600:.2f} 小时"


def _first(d,keys):
    return next((d[k] for k in keys if isinstance(d,dict) and d.get(k) not in (None,"")),None)


def _locate(value,root,ws,remote=False):
    """(path or None, shown text, note). Only files inside the research room are read or linked."""
    if isinstance(value,dict):value=value.get("path") or value.get("file") or ""
    text=str(value or "")
    if not text:return None,"","没写路径"
    if text.startswith(("server:","remote:")):return None,text,"只在服务器上"
    p=Path(text).expanduser()
    outside=False
    for c in ([p] if p.is_absolute() else [ws/p,root/p]):
        try:r=c.resolve()
        except OSError:continue
        if not r.is_relative_to(root):
            outside=True
            continue
        if r.exists():return r,text,""
    if outside:return None,text,"在研究目录外，未读取"
    return None,text,"文件缺失（服务器尝试，可能还没同步到本机）" if remote else "文件缺失"


def _list(v):
    return v if isinstance(v,list) else [v] if v not in (None,"",{}) else []


def _referenced(rows,root,ws):
    files,dirs=set(),[]
    for a in rows:
        for v in [*_artifacts(a),*_list(a.get("curves")),*_list(a.get("scripts"))]:
            p,_,_=_locate(v,root,ws)
            if p is None:continue
            if p.is_dir():dirs.append(p)
            else:files.add(p)
    return files,dirs


def unregistered(rows,root,ws,cap=20000):
    """Files under out/, notes/, remote/ that no attempt references: (count, examples, stopped early)."""
    files,dirs=_referenced(rows,root,ws)
    found,seen=[],0
    for d in UNREGISTERED:
        for top,subs,names in os.walk(ws/d):
            subs[:]=sorted(s for s in subs if not s.startswith(".") and s!="__pycache__")
            for n in sorted(names):
                if n.startswith("."):continue
                seen+=1
                if seen>cap:return len(found),_short(found,ws),True
                p=Path(top,n).resolve()
                if p in files or any(p.is_relative_to(x) for x in dirs):continue
                found.append(p)
    return len(found),_short(found,ws),False


def _short(found,ws):
    return [str(p.relative_to(ws)) if p.is_relative_to(ws) else p.name for p in found[:6]]


def guard_rows(root):
    rows,broken=[],0
    f=root/"guard.jsonl"
    if f.is_file():
        for raw in f.read_text(encoding="utf-8",errors="replace").splitlines():
            if not raw.strip():continue
            try:
                r=json.loads(raw)
                if isinstance(r,dict):rows.append(r)
                else:broken+=1
            except json.JSONDecodeError:broken+=1
    return rows,broken


def _guard(rows,broken):
    if not rows and not broken:return "",""
    stopped=[r for r in rows if r.get("action") in ("term","kill")]
    body="".join(f'<tr><td>{_when(r.get("at",""))}</td><td class="g-{_text(r.get("action"),8)}">{GUARD.get(r.get("action"),_text(r.get("action"),20))}</td>'
                 f'<td>{_text(r.get("pid"),12)} / {_text(r.get("pgid"),12)}</td><td>{_val(r["rss_mb"])+" MB" if isinstance(r.get("rss_mb"),(int,float)) else "未记录"}</td>'
                 f'<td><code>{_text(r.get("command"),160)}</code></td><td>{_text(r.get("note"),200)}</td></tr>' for r in reversed(rows[-40:]))
    more=f'<small>只列最近 40 条，共 {len(rows)} 条。</small>' if len(rows)>40 else ""
    bad=f'<small class="miss">guard.jsonl 有 {broken} 行无法解析</small>' if broken else ""
    table=(f'<section id="guard"><h2>本机守护</h2><small>本机只做单次轻量检查；超出内存或并行上限的进程会被守护终止。批量仿真和训练请放到所选服务器。</small>'
           f'<table class="grid"><tr><th>时间</th><th>动作</th><th>PID / 进程组</th><th>内存</th><th>命令</th><th>原因</th></tr>{body}</table>{more}{bad}</section>')
    banner=""
    if stopped:
        last=stopped[-1]
        banner=(f'<p class="alert">本机守护终止过 {len(stopped)} 个进程。最近一次 {_when(last.get("at",""))} · '
                f'<code>{_text(last.get("command"),90)}</code> · {_text(last.get("note"),160)}。'
                '本机只做单次轻量检查，重计算请放到服务器。<a href="#guard">详情 ↓</a></p>')
    return banner,table


def _funnel(steps):
    if not steps:return '<small>没有记录验收漏斗</small>'
    out=[]
    for s in steps:
        state=s.get("state") if s.get("state") in STATE else "unknown"
        name=_first(s,("name","step","event","label","title")) or "未命名"
        detail=""
        if state!="not_reached":
            extra={k:v for k,v in s.items() if k not in ("name","step","event","label","title","state")}
            detail=" · ".join(f"{esc(str(k))} {esc(_val(v))}" for k,v in list(extra.items())[:3])
        out.append(f'<li class="s-{state}"><span>{_text(name,60)}</span><em>{STATE[state]}</em>'+(f'<small>{detail}</small>' if detail else "")+'</li>')
    return '<ol class="funnel">'+"".join(out)+'</ol>'


def _failure(result):
    ff=_first(result,("first_failure","first_fail","first_failed"))
    if isinstance(ff,dict):
        name=_first(ff,("event","name","step","label")) or ""
        at=_first(ff,("at","time","t"))
        why=_first(ff,("reason","why","note","detail"))
        ff=" · ".join(x for x in (str(name),f"{_val(at)} s" if isinstance(at,(int,float)) else str(at or ""),str(why or "")) if x)
    if ff:return f'<p class="ff">首个失败事件：{_text(ff,240)}</p>'
    fail=next((s for s in result.get("funnel") or [] if isinstance(s,dict) and s.get("state")=="fail"),None)
    if fail:return f'<p class="ff">首个失败事件：{_text(_first(fail,("name","step","event","label","title")),80)}（漏斗里第一个失败项）</p>'
    return ""


def _metrics(result):
    m=result.get("metrics") if isinstance(result.get("metrics"),dict) else {k:v for k,v in result.items()
        if k not in ("funnel","metrics","first_failure","first_fail","first_failed","summary")}
    parts=[f'<span>{esc(str(k))}</span> {esc(_val(v))}' for k,v in list(m.items())[:12]]
    summary=f'<p>{_text(result.get("summary"),300)}</p>' if result.get("summary") else ""
    return summary+(f'<div class="kv">关键指标　{"　·　".join(parts)}</div>' if parts else "")


def _cost(a):
    c=a.get("cost") if isinstance(a.get("cost"),dict) else {}
    wall=_first(c,WALL)
    note="（服务器作业时长）" if wall is not None and _first(c,WALL[:-1]) is None else ""
    if wall is None and a.get("started") and a.get("finished"):
        try:
            wall=(datetime.datetime.fromisoformat(a["finished"])-datetime.datetime.fromisoformat(a["started"])).total_seconds()
            note="（按起止时间）"
        except (TypeError,ValueError):pass
    gpu=_first(c,GPU_S)
    mem=_first(c,MEM)
    parts=[f"墙钟 {_duration(wall)}{note}" if isinstance(wall,(int,float)) else "墙钟 未记录",
           f"GPU {_duration(gpu)}" if isinstance(gpu,(int,float)) else "GPU 未记录",
           f"峰值内存 {mem:.0f} MB" if isinstance(mem,(int,float)) else "峰值内存 未记录"]
    used={*WALL,*GPU_S,*MEM}
    parts+=[f"{esc(COST.get(k,str(k)))} {esc(_duration(v) if k in TIMED and isinstance(v,(int,float)) else _val(v))}"
            for k,v in c.items() if k not in used and v not in (None,"",[])][:6]
    return '<div class="cost">花费　'+"　·　".join(parts)+'</div>'


def _href(path):
    """A link that works both from file:// and from the local preview server that serves the research room.

    Files inside the room are linked relative to index.html. Files outside it (the kit's demonstration videos)
    get a symlink under media/ in the room, so the page never needs a file:// URL."""
    from urllib.parse import quote
    path=Path(path)
    root=E.home().resolve()
    try:
        rel=path.resolve().relative_to(root)
    except ValueError:
        import hashlib
        tag=hashlib.sha256(str(path.resolve().parent).encode()).hexdigest()[:10]
        link=root/"media"/tag/path.name
        if not link.is_symlink():
            link.parent.mkdir(parents=True,exist_ok=True)
            try:link.symlink_to(path.resolve())
            except FileExistsError:pass
        rel=link.relative_to(root)
    return quote(rel.as_posix())


def _link(v,root,ws,remote):
    p,shown,note=_locate(v,root,ws,remote)
    label=v.get("label") if isinstance(v,dict) and v.get("label") else Path(shown).name or shown
    if p is None:return f'<span class="miss">{_text(label,60)} · {esc(note)}</span>'
    kind="视频" if p.suffix.lower() in VIDEO else "数据" if p.suffix==".npz" else "目录" if p.is_dir() else "文件"
    return f'<a href="{esc(_href(p))}">{kind} · {_text(label,60)} ↗</a>'


def verdict_of(a):
    """(label, detail) of the formal verdict copied into an attempt, or None. A sentence verdict (platform
    verify) takes its pass/fail from result.task_success, which is true only if every episode passed."""
    v=a.get("verdict")
    if v in (None,"",{},[]):return None
    if isinstance(v,dict):
        state=_first(v,("state","verdict","result","status"))
        detail=" · ".join(f"{k} {_val(x)}" for k,x in v.items() if k not in ("state","verdict","result","status"))
        return VERDICT.get(str(state),str(state)),detail
    if str(v) in VERDICT:return VERDICT[str(v)],""
    ok=a["result"].get("task_success") if isinstance(a.get("result"),dict) else None
    return {True:"通过",False:"未通过"}.get(ok,"未判定"),str(v)


def _verdict(a):
    got=verdict_of(a)
    if not got:return ""
    label,detail=got
    tone="pass" if label=="通过" else "fail" if label=="未通过" else "unknown"
    return f'<p class="verdict v-{tone}">正式验收（冻结标准）：<b>{esc(label)}</b>{" · "+_text(detail,500) if detail else ""}</p>'


def _artifacts(a):
    """Artifact entries as paths or {path, label}. ./remote records a pulled run as {pulled_to, files, not_pulled}."""
    out=[]
    for v in _list(a.get("artifacts")):
        if isinstance(v,dict) and "pulled_to" in v:
            base=str(v.get("pulled_to") or "")
            files=v.get("files") if isinstance(v.get("files"),dict) else {}
            out.append(dict(path=base,label=f"服务器运行拉回 · {len(files)} 个文件"))
            out+=[dict(path=f"{base}/{rel}",label=rel) for rel in files if Path(rel).suffix.lower() in (*VIDEO,".npz")][:8]
            left=v.get("not_pulled") if isinstance(v.get("not_pulled"),list) else []
            if left:out.append(dict(path="server:"+str((left[0] or {}).get("path","") if isinstance(left[0],dict) else left[0]),
                                    label=f"{len(left)} 个大文件留在服务器"))
        else:out.append(v)
    return out


def _card(i,a,root,ws,route=None):
    if a.get("id")=="att-unreadable":return f'<article class="att"><p class="miss">{_text(a.get("note"))}</p></article>'
    result=a.get("result") if isinstance(a.get("result"),dict) else {}
    src=a.get("control_source") or "agent"
    remote=a.get("where")=="server"
    head=(f'<div class="att-head"><b>#{i}　{_text(a.get("title") or "未命名尝试",120)}</b>'
          f'<span class="badge b-{esc(str(src))}">{esc(SOURCE.get(src,str(src)))}{" · 不是代理产出" if src=="colleague-archive" else ""}</span>'
          f'<span class="tag">{esc(METHOD.get(a.get("method"),str(a.get("method") or "方法未写")))}{" · "+_text(a.get("method_detail"),80) if a.get("method_detail") else ""}</span>'
          f'<span class="tag ev">{esc(EVIDENCE.get(a.get("evidence"),"证据类型未写"))}</span>'
          f'<span class="tag">{esc(WHERE.get(a.get("where"),str(a.get("where") or "")))}</span>'
          +(f'<span class="tag step">{esc(_step_name(str(a["step"]),route))}</span>' if a.get("step") else "")
          +(f'<span class="tag">{esc(_seg_name(str(a["segment"]),route))}</span>' if a.get("segment") else "")+
          f'<span class="st st-{esc(str(a.get("status")))}">{esc(STATUS.get(a.get("status"),str(a.get("status") or "")))}</span></div>')
    when=f'{_when(a.get("started",""))} → {_when(a["finished"]) if a.get("finished") else "未结束"}'
    ids=" · ".join(x for x in (_text(a.get("id"),40),"接续 "+_text(a.get("parent"),40) if a.get("parent") else "",
                               "作业 "+_text(a.get("job_id"),40) if a.get("job_id") else "",
                               "委派 "+_text(a.get("delegation_id"),40) if a.get("delegation_id") else "",
                               "角色 "+_text(a.get("role"),30) if a.get("role") else "") if x)
    reason=f'<p>假设与理由：{_text(a.get("reason"),600)}</p>' if a.get("reason") else '<p class="miss">没写假设与理由</p>'
    if a.get("phenomenon"):reason+=f'<p class="phen">看到的现象：{_text(a["phenomenon"],400)}</p>'
    links=[_link(v,root,ws,remote) for v in _artifacts(a)]
    curves=[_link(c,root,ws,remote) for c in _list(a.get("curves")) if isinstance(c,dict)]
    files=(f'<div class="links">产物　{"　".join(links)}</div>' if links else '<small>没有登记产物</small>')+(f'<div class="links">曲线　{"　".join(curves)}</div>' if curves else "")
    detail=[]
    if a.get("command"):detail.append(f'<b>命令</b><pre>{_text(a["command"] if isinstance(a["command"],str) else " ".join(map(str,a["command"])),800)}</pre>')
    if a.get("scripts"):detail.append('<b>脚本</b> '+"　".join(_link(s,root,ws,remote) for s in _list(a["scripts"])))
    for key,label in (("config","配置"),("seeds","种子"),("task","任务"),("remote_run","服务器运行"),("exit_code","退出码"),("extra","其他")):
        if a.get(key) not in (None,"",{},[]):
            detail.append(f'<b>{label}</b><pre>{_text(json.dumps(a[key],ensure_ascii=False,indent=1,default=str),1500)}</pre>')
    more=f'<details><summary>命令、脚本与配置</summary>{"".join(detail)}</details>' if detail else ""
    note=f'<small>{_text(a.get("note"),300)}</small>' if a.get("note") else ""
    return (f'<article class="att" id="{_text(a.get("id"),40)}">{head}<small>{when}　·　{ids}</small>{reason}{_failure(result)}'
            f'{_funnel(result.get("funnel"))}{_metrics(result)}{_cost(a)}{files}{_review(a,root,ws,remote)}{_verdict(a)}{note}{more}</article>')


REVIEW={"pass":"已复看 · 通过","fail":"已复看 · 有没过的项","partial":"已复看 · 部分通过"}
CHECK={"pass":"通过","fail":"没过","not_reached":"没走到","unknown":"未判定"}
IMAGE=(".png",".jpg",".jpeg",".gif",".webp",".svg")
PUSHES=30


def _why(w):
    w=str(w or "")
    if w.startswith("funnel:"):return f"验收漏斗里「{w[7:].strip()[:40]}」没过"
    return {"phenomenon":"代理报了现象","review":"复看有没过的项","lookup":"代理主动查的"}.get(w,w[:40] or "原因未写")


def route_data(tried,root,task):
    """Everything the page shows about the recommended route, read through ``playbook`` in one place.
    None when there is no route or the module is missing or broken: the page then simply has no route parts."""
    try:
        from . import playbook as P
        prog=P.progress(tried,task) or {}
        steps=[s for s in prog.get("steps") or [] if isinstance(s,dict) and s.get("id")]
        segs={}
        wf=P.workflow(task) or {}
        for s in ((wf.get("tasks") or {}).get(task) or {}).get("segments") or []:
            if isinstance(s,dict) and s.get("id"):segs[s["id"]]=s.get("title") or ""
        pushed=[p for p in P.pushed(root) or [] if isinstance(p,dict)]
        new=[r for r in P.new_rows(root) or [] if isinstance(r,dict)]
        brief={}
        for p in sorted(pushed,key=lambda p:str(p.get("at") or ""),reverse=True)[:PUSHES]:
            for rid in _list(p.get("rows")):
                if isinstance(rid,str) and rid not in brief:
                    hit=P.lookup(row_id=rid) or []
                    brief[rid]=str(hit[0].get("phenomenon") or "")[:40] if hit and isinstance(hit[0],dict) else ""
        return dict(steps=steps,current=prog.get("current"),skipped=list(prog.get("skipped") or []),unstaged=int(prog.get("unstaged") or 0),
                    cards={s["id"]:P.step_card(s["id"],task) or {} for s in steps},segs=segs,pushed=pushed,new=new,brief=brief)
    except Exception:
        return None


def _step_name(step,route):
    ids=[s["id"] for s in (route or {}).get("steps") or []]
    if step in ids:return f'第 {ids.index(step)+1} 步 {route["steps"][ids.index(step)].get("title") or ""}'.strip()
    return f"步骤 {step}"


def _seg_name(seg,route):
    title=((route or {}).get("segs") or {}).get(seg)
    return f"{seg} · {title}" if title else f"动作段 {seg}"


def _flow(route):
    if not route or not route["steps"]:return ""
    ids=[s["id"] for s in route["steps"]]
    cells=[]
    for i,s in enumerate(route["steps"],1):
        n=int(s.get("attempts") or 0)
        review=s.get("review") if s.get("review") in REVIEW else "none"
        state=REVIEW.get(review) or (f"有 {n} 次尝试 · 还没复看" if n else "还没开始")
        tone=review if review in REVIEW else "todo" if n else "idle"
        cur=s["id"]==route["current"]
        card=route["cards"].get(s["id"]) or {}
        body="".join(f'<b>{label}</b><p>{_text(card.get(k),600)}</p>' for k,label in (("do","做什么"),("deliver","交出什么")) if card.get(k))
        if card.get("exit"):body+='<b>怎么算过</b>'+"".join(f'<p class="ex">· {_text(x,200)}</p>' for x in card["exit"])
        level=f'<small class="lv">鲁棒等级 {_text(s.get("robust_level"),20)}</small>' if s.get("robust_level") else ""
        when=f'<small>{_when(s["review_at"])}</small>' if s.get("review_at") and review in REVIEW else ""
        cells.append(f'<div class="fs f-{tone}{" cur" if cur else ""}">{"<em class=now>当前在这一步</em>" if cur else ""}'
                     f'<details><summary>第 {i} 步　{_text(s.get("title"),40)}</summary><div class="fs-card">{body or "<small>没有这一步的说明</small>"}</div></details>'
                     f'{level}<small>{n} 次尝试</small><span class="fs-st">{esc(state)}</span>{when}</div>')
    notes=[]
    skipped=[ids.index(x)+1 for x in route["skipped"] if x in ids]
    if skipped and route["current"] in ids:
        notes.append(f'第 {"、".join(map(str,skipped))} 步还没有复看记录，已经在做第 {ids.index(route["current"])+1} 步。')
    if route["unstaged"]:notes.append(f'有 {route["unstaged"]} 次尝试没有标步骤，不计入上面的进度。')
    return (f'<section id="flow"><h2>推荐路线走到哪一步</h2><div class="flow">{"".join(cells)}</div>'
            +"".join(f'<p class="fnote">{esc(x)}</p>' for x in notes)+
            '<small>路线是推荐，不强制。每一步的复看由代理自己做并记录，正式验收仍用冻结标准。点步骤名看这一步做什么、交出什么、怎么算过。</small></section>')


def _review(a,root,ws,remote):
    r=a.get("review")
    if not isinstance(r,dict):return ""
    rows="".join(f'<tr><td>{_text(c.get("name") or "未命名",80)}</td><td class="c-{esc(str(c.get("state") if c.get("state") in CHECK else "unknown"))}">{CHECK.get(c.get("state"),"未判定")}</td>'
                 f'<td>{_text(c.get("note"),300)}</td></tr>' for c in _list(r.get("checks")) if isinstance(c,dict))
    pics=[]
    for v in _list(r.get("images"))[:12]:
        p,shown,note=_locate(v,root,ws,remote)
        if p is not None and p.is_file() and p.suffix.lower() in IMAGE:
            pics.append(f'<a href="{esc(_href(p))}"><img src="{esc(_href(p))}" alt="{_text(Path(shown).name,60)}" loading="lazy"></a>')
        else:pics.append(_link(v,root,ws,remote))
    note=f'<small>{_text(r.get("note"),400)}</small>' if r.get("note") else ""
    return (f'<div class="review"><b>这一步的复看</b>'+(f'<table class="grid"><tr><th>检查</th><th>结果</th><th>备注</th></tr>{rows}</table>' if rows else '<small>复看没有列检查项</small>')
            +(f'<div class="shots">{"".join(pics)}</div>' if pics else "")+note+'</div>')


def _pushed(route,tried):
    items=(route or {}).get("pushed") or []
    if not items:return ""
    index={a.get("id"):i for i,a in enumerate(tried,1)}
    order=sorted(items,key=lambda p:str(p.get("at") or ""),reverse=True)
    rows=[]
    for p in order[:PUSHES]:
        att=p.get("attempt")
        who=f'#{index[att]}' if att in index else _text(att,40) if att else "—"
        got=[]
        for rid in _list(p.get("rows")):
            text=route["brief"].get(rid) if isinstance(rid,str) else ""
            got.append(f'<code>{_text(rid,40)}</code>'+(f' {_text(text,40)}' if text else ""))
        rows.append(f'<tr><td>{_when(p.get("at",""))}</td><td>{who}</td><td>{esc(_why(p.get("why")))}</td><td>{"<br>".join(got) or "—"}</td></tr>')
    more=f'<small>更早的还有 {len(order)-PUSHES} 条。</small>' if len(order)>PUSHES else ""
    return (f'<section id="pushed"><h2>平台给过代理的同事经验</h2><small>代理记录尝试、复看或主动查询时，平台从两位同事的经验表里挑出的条目。</small>'
            f'<table class="grid"><tr><th>时间</th><th>尝试</th><th>原因</th><th>给了哪几条</th></tr>{"".join(rows)}</table>{more}</section>')


def _new_rows(route,tried):
    items=(route or {}).get("new") or []
    if not items:return ""
    index={a.get("id"):i for i,a in enumerate(tried,1)}
    out=[]
    for r in reversed(items):
        where=" · ".join(x for x in (_step_name(r["step"],route) if r.get("step") else "",_seg_name(r["segment"],route) if r.get("segment") else "",
                                     (f'#{index[r["attempt"]]}' if r.get("attempt") in index else "尝试 "+str(r["attempt"])) if r.get("attempt") else "") if x)
        body="".join(f'<div><span>{label}</span>　{_text(r.get(k),500)}</div>' for k,label in
                     (("judgment","判断"),("adjustment","调法"),("confirm","怎么确认"),("result","结果")) if r.get(k))
        out.append(f'<article class="newrow"><b>{_text(r.get("phenomenon") or "现象未写",300)}</b><small>{esc(where)}{"　·　"+_when(r["at"]) if r.get("at") else ""}</small>{body}</article>')
    return (f'<section id="new-rows"><h2>这次新记下的现象</h2><p class="warn-note">代理在这次研究里记的，还没有经人核对。</p>{"".join(out)}</section>')


def _baseline(task):
    from .lab_charts import BASELINE,BASELINE_NOTE
    keys=[task] if task in BASELINE else list(BASELINE)
    body=""
    for k in keys:
        b=BASELINE[k]
        body+=(f'<b>{esc(b["title"])}</b>'+"".join(f'<div class="fact">{esc(x)}</div>' for x in b["facts"])+
               f'<small>方法：{esc(b["method"])}</small><small>来源：{"；".join(map(esc,b["sources"]))}</small>')
    return (f'<aside class="baseline"><h2>同事基线</h2><p class="warn">{BASELINE_NOTE}</p>{body}'
            '<small>只作参考，在相关曲线上画成虚线。不导入同事的存档控制、调好的参数或权重。</small></aside>')


def _curves(rows,root,ws,task):
    from .lab_charts import curve_panel
    found={"training":[],"search":[],"episode":[]}
    for i,a in enumerate(rows,1):
        for c in _list(a.get("curves")):
            if isinstance(c,dict) and c.get("kind") in found:found[c["kind"]].append((i,a,c))
    titles={"training":"训练曲线","search":"搜索曲线","episode":"单回合信号"}
    out=[]
    for kind,items in found.items():
        if not items:continue
        panels=[]
        for i,a,c in reversed(items[-SHOWN_CURVES:]):
            p,shown,note=_locate(c,root,ws,a.get("where")=="server")
            head=f'#{i} {a.get("title") or "未命名"} · {c.get("label") or METHOD.get(a.get("method"),"")} · {EVIDENCE.get(a.get("evidence"),"证据类型未写")}'
            panels.append(curve_panel(kind,p if p and p.is_file() else None,shown,head,task,c,note or ("是目录，不是曲线文件" if p else "")))
        older=items[:-SHOWN_CURVES]
        rest=(f'<details><summary>另有 {len(older)} 条较早的曲线</summary>'+"".join(f'<div>#{i} {_text(a.get("title"),80)} · {_link(c,root,ws,a.get("where")=="server")}</div>' for i,a,c in older)+'</details>') if older else ""
        out.append(f'<h3>{titles[kind]}</h3>{"".join(panels)}{rest}')
    if not out:return '<section id="attempt-curves"><h2>曲线</h2><small>还没有尝试登记曲线文件。</small></section>'
    return '<section id="attempt-curves"><h2>曲线</h2>'+"".join(out)+'</section>'


def changed(seen,every=20.):
    """For the caller's polling loop: True when attempts.jsonl or guard.jsonl changed, or at most every
    ``every`` seconds while attempts exist, so growing curve files show up without a new record."""
    root=E.home()
    sig=[]
    for name in ("attempts.jsonl","guard.jsonl"):
        try:
            st=(root/name).stat()
            sig.append((st.st_size,st.st_mtime_ns))
        except OSError:sig.append(None)
    now=time.monotonic()
    old=seen.get("dashboard")
    if old is None or old[0]!=sig or (sig[0] and now-old[1]>=every):
        seen["dashboard"]=(sig,now)
        return True
    return False


def write(setup,state):
    root=E.home()
    folder=E.run_path(state["id"])
    kit=E.package()
    g=state["gpu"]
    status=state["status"]
    start,end=(0,29.56) if setup["task"]==E.A else (29.56224,38.896)
    cut=kit/(setup["task"]+"-ego.mp4")
    video=_href(cut) if cut.exists() else _href(kit/"ego.mp4")+f"#t={start},{end}"
    times={"running":"研究进行中","done":"研究已归档","stopped":"研究已停止"}
    lines=[]
    for e in state["events"]:
        lines.append(f'<li><span>{esc(str(e.get("role_name",e["role"])))}</span><div>{esc(e["title"])}<small>{esc(e.get("text","")[:230])}</small></div></li>')
    sections=[]
    workspace=root/"workspace"/setup["id"]
    code_dir=root/"code"
    try:
        tried=AT.load(root)
        trouble=""
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        tried=[]
        trouble=f'<p class="alert">attempts.jsonl 读取失败：{esc(str(exc)[:200])}。尝试记录暂不可见，文件本身没有改动。</p>'
    tried=[a for a in tried if isinstance(a,dict)]
    scripts=[]
    for f in sorted(list(workspace.glob("*.py"))+list((workspace/"experiments").glob("*.py"))):
        if f.is_symlink() or not f.is_file() or f.name in ("studio.py","lab_gait.py","lab_scan.py","lab_program.py","lab_pyctrl.py","lab_physics.py","lab_search.py"):continue
        scripts.append(f'<a href="{_href(f)}">{esc(str(f.relative_to(workspace)))} ↗</a>')
    research=('<details><summary>工作区研究脚本 · '+str(len(scripts))+' 个</summary><p>'+"　".join(scripts)+'</p><small>列出工作区内的 Python 脚本，实际提交版本由服务器回执和代码摘要确定。</small></details>') if scripts else ""
    budget=g["budget"].get("seconds",0)
    charged=sum(j.get("seconds",0) for j in g["jobs"])
    in_flight=sum(j["status"] in ("reserved","running","interrupted") for j in g["jobs"])
    budget_text=f"服务器预算 {budget//60} 分钟　·　已结算 {charged} 秒　·　在途 {in_flight} 项"
    for j in reversed(g["jobs"]):
        p=folder/j["id"]
        links=[]
        for name,label in (("policy.pt","策略权重"),("receipt.json","实验回执"),("initial.npz","训练前"),("replay.npz","本次轨迹")):
            if (p/name).is_file():links.append(f'<a href="{_href(p/name)}">{label} ↗</a>')
        metrics=j.get("metrics",{})
        parts=[]
        for name,sha in j.get("controller_files",{}).items():
            src=code_dir/j["id"]/name
            if src.is_file() and E.sha(src)==sha:links.append(f'<a href="{_href(src)}">{esc(name)} · 提交版 ↗</a>')
        if j.get("steps"):parts.append(f'{j["steps"]} 控制步')
        if metrics:
            parts+=["已跑完时间窗" if metrics["complete_window"] else "未已跑完时间窗",
                    "跌倒" if metrics["fallen"] else "未触发跌倒",
                    f'持续 {metrics["seconds"]} s', f'参考进度 F{metrics["last_frame"]}']
            if "directed_pull_m" in metrics:
                parts+=[f'沿目标方向 {metrics["directed_pull_m"]*100:.2f} cm',f'双侧受力 {metrics["both_loaded_windows"]} 个采样窗']
            else:parts.append("点亮顺序 "+str(metrics["lights"]))
            if j.get("conditions"):
                parts.append(f'复测 {len(j["conditions"])} 回合 · 未满足必要条件 {sum(x["task_success"] is False for x in j["conditions"])} 回合')
        if "last_step" in metrics:
            parts.append(f'步号 {metrics["last_step"]} · 质心峰值误差 {metrics["peak_com_error"]:.3f} m · 非手触椅峰值 {metrics["max_nonhand_load"]:.1f} N')
        if j.get("error"):parts.append(str(j["error"])[:200])
        program=j.get("request",{}).get("config",{})
        evidence=""
        if j["action"]=="train":
            settings={name:program.get(name) for name in ("algorithm","observe","features","action_space","action_scale","hidden","reward","program","controller","edits","python_controller","gait","action_gains")}
            code=json.dumps(settings,ensure_ascii=False,indent=2).replace("\\n","\n")
            evidence='<details><summary>查看团队选择的方案和编写的公式</summary><pre>'+esc(code)+'</pre></details>'
            parts.insert(0,f'{j.get("algorithm","")} · {j.get("planned_steps","")} 步计划')
            if j.get("updates"):parts.append(f'{j["updates"]} 次优化轮')
            if j.get("before"):
                parts.append(f'更新前持续 {j["before"]["seconds"]} s')
        if j.get("conditions"):
            detail="".join(f'<tr><td>{i+1}</td><td>{r["seconds"]} s</td><td>F{r["last_frame"]}</td><td>{"跌倒" if r["fallen"] else "未跌倒"}</td></tr>' for i,r in enumerate(j["conditions"]))
            evidence+=f'<details><summary>各回合有效时长</summary><table>{detail}</table></details>'
        pair=p/"training-comparison.mp4"
        if pair.is_file():
            evidence=f'<p>左 · 训练前　/　右 · 本次训练后　<small>只播放双方均有记录的时间</small></p><video style="aspect-ratio:3.2" src="{_href(pair)}" controls muted playsinline></video>'+evidence
        sections.append(f'<article><b>{esc(j["action"])}　{esc(j["status"])}</b>　<code>{j["id"]}</code><p>{esc(j["reason"])}</p><strong>{esc(" · ".join(parts))}</strong><div>{"　".join(links)}</div>{evidence}</article>')
    from .lab_charts import chart,job_name
    media=[]
    ref=kit/(setup["task"]+".mp4")
    if not ref.is_file():ref=folder/"reference.mp4"
    if ref.is_file():media.append((_reference_label(kit)+" · 运动学候选 · 未经物理验证",ref))
    opts={"initial":"更新前","replay":"仿真回放","baseline":"参考控制","candidate":"调整的参考"}
    for i,j in enumerate(g["jobs"],1):
        for key,title in opts.items():
            f=folder/j["id"]/(key+".mp4")
            if f.is_file():media.append((job_name(i,j)+" · 平台作业 · "+title,f))
    for i,a in enumerate(tried,1):
        for v in _artifacts(a):
            f,_,_=_locate(v,root,workspace)
            if f and f.is_file() and f.suffix.lower() in VIDEO:
                media.append((f'#{i} {str(a.get("title") or "尝试")[:40]} · {EVIDENCE.get(a.get("evidence"),"证据类型未写")} · {SOURCE.get(a.get("control_source") or "agent","")}',f))
    choices="".join(f'<option value="{esc(_href(p))}">{esc(label)}</option>' for label,p in media)
    poster=_href(cut.with_suffix(".jpg")) if cut.with_suffix(".jpg").is_file() else ""
    initial=_href(ref.with_suffix(".jpg")) if ref.with_suffix(".jpg").is_file() else ""
    other=(f'<div><select id="scene" aria-label="回放" onchange="const v=document.getElementById(\'result\');v.removeAttribute(\'poster\');v.src=this.value;v.load()">{choices}</select>'
           f'<video id="result" controls muted playsinline preload="auto" poster="{initial}" src="{esc(_href(media[0][1]))}"></video></div>') if media else ""
    compact=[]
    for row in lines:
        if "参考预检 · F" in row and compact and isinstance(compact[-1],list):compact[-1].append(row)
        elif "参考预检 · F" in row:compact.append([row])
        else:compact.append(row)
    lines=[row if isinstance(row,str) else (row[0] if len(row)==1 else f'<details><summary>连续几何检查 · {len(row)} 次</summary>{"".join(row)}</details>') for row in compact]
    pairfiles=sorted(folder.glob("first-vs-*.mp4"))
    comparison=(f'<details><summary>同步比较 · 左侧首轮训练，右侧最近一轮训练</summary><video style="aspect-ratio:3.2" controls muted playsinline src="{_href(pairfiles[-1])}"></video><small>只展示两者共有的实测时间段，单轮完整回放在上方切换。</small></details>'
                if pairfiles else "")
    title=esc(setup["title"])
    host=root/"host-events.jsonl"
    observed=[]
    if host.exists():
        for row in host.read_text().splitlines():
            try:observed.append(json.loads(row))
            except ValueError:pass
    spawned=sum(x.get("spawned",0) for x in observed)
    hostlabel=(f'宿主已记录 {spawned} 次子代理启动 · {len(state["delegations"])-1} 份业务委派' if setup["host"]=="Codex" and spawned
               else "委派记录与实际启动的子代理分开核对。")
    now=times.get(status,status)
    if status=="running" and (E.home()/"selections"/(setup["id"]+".json")).exists():
        if E.read(E.home()/"selections"/(setup["id"]+".json"))["state"]!="active":now="本地调度暂停 · 等待明确接续"
    guards,gbroken=guard_rows(root)
    banner,guard=_guard(guards,gbroken)
    count,examples,cut_short=unregistered(tried,root,workspace)
    hint=(f'<p class="hint">工作区 out/、notes/、remote/ 下有{"至少" if cut_short else ""} {count} 个文件没有被任何尝试的产物或曲线引用'
          f'（例：{"、".join(map(esc,examples))}）。请用 studio.record 或 ./remote report 补记，看板和最终审查只认 attempts.jsonl。</p>') if count else ""
    real=[a for a in tried if a.get("id")!="att-unreadable"]
    where=" / ".join(f"{WHERE[k]} {n}" for k in WHERE if (n:=sum(a.get("where")==k for a in real)))
    walls=[w for a in real if isinstance(w:=_first(a.get("cost") or {},WALL),(int,float))]
    gpus=[w for a in real if isinstance(w:=_first(a.get("cost") or {},GPU_S),(int,float))]
    passed=sum((verdict_of(a) or ("",))[0]=="通过" for a in real)
    stopped=sum(r.get("action") in ("term","kill") for r in guards)
    strip=("<div class=\"strip\">"+f'<span>尝试 {len(real)} 次{"（"+where+"）" if where else ""}</span>'
           f'<span>进行中 {sum(a.get("status")=="running" for a in real)}</span><span>正式验收通过 {passed}</span>'
           f'<span>已记录墙钟 {_duration(sum(walls)) if walls else "无"}</span><span>已记录 GPU {_duration(sum(gpus)) if gpus else "无"}</span>'
           f'<span>未登记产物 {count}</span><span>本机守护终止 {stopped}</span></div>')
    route=route_data(tried,root,setup["task"])
    try:flow,pushed,noted=_flow(route),_pushed(route,tried),_new_rows(route,tried)
    except Exception:flow=pushed=noted=""
    cards="".join(_card(i,a,root,workspace,route) for i,a in reversed(list(enumerate(tried,1)))) or '<small>还没有尝试记录。代理每跑一次（本机、服务器或平台作业）都会记在 attempts.jsonl。</small>'
    html=f"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CyberStudio · {title}</title><style>
*{{box-sizing:border-box}}body{{margin:26px auto;padding:0 22px;max-width:1250px;background:#091411;color:#edf7ef;font:15px/1.6 system-ui}}
main,.video{{display:grid;grid-template-columns:1.25fr 1fr;gap:20px}}.video{{grid-template-columns:repeat(2,1fr)}}video{{width:100%;border-radius:10px;display:block;background:#000;aspect-ratio:1.6}}
h1{{font-size:30px;margin:6px 0}}h2{{font-size:19px}}h3{{font-size:16px;margin:14px 0 4px;color:#cfe3da}}header{{display:flex;align-items:center;justify-content:space-between;gap:15px;flex-wrap:wrap}}article,ul{{border:1px solid #273e35;border-radius:14px;background:#101f19;padding:15px;margin:8px 0}}
a,b,strong,span{{color:#7ee6be}}a{{text-decoration:none;font-size:14px}}small,code,p{{color:#a7bdb4;overflow-wrap:anywhere}}small{{display:block;padding:4px 0}}li{{list-style:none;display:grid;grid-template-columns:108px 1fr;padding:10px 0;border-bottom:1px solid #293932;overflow-wrap:anywhere}}
select{{background:#132820;color:#b9f4db;border:1px solid #2f544a;border-radius:6px;padding:4px 8px;max-width:100%;height:28px}}.video small{{height:28px}}.head,#legend,.legend{{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}}#legend,.legend{{font-size:13px;justify-content:start;gap:17px}}#plot{{display:block;width:100%;cursor:crosshair}}details{{margin-top:10px}}summary{{cursor:pointer;color:#a5ded0}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 Menlo,monospace}}td{{padding:3px 14px}}video{{background:#020a08}}
.strip{{display:flex;gap:8px 20px;flex-wrap:wrap;font-size:14px;margin:8px 0}}.strip span{{color:#cfe3da}}.rules{{color:#8fa69d;font-size:13px}}
.alert{{border:1px solid #7a3b2e;background:#24120e;color:#ffc2a8;border-radius:12px;padding:10px 14px}}.hint{{border:1px solid #6b5a22;background:#1d190b;color:#f1dc9a;border-radius:12px;padding:10px 14px}}
.cols{{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:20px;align-items:start}}.baseline{{position:sticky;top:12px;border:1px dashed #8a7a45;border-radius:14px;background:#15140b;padding:14px;margin:8px 0}}.baseline b{{color:#e7cf8a;display:block;margin-top:8px}}.baseline .warn{{color:#f1dc9a;font-size:13px;border-left:3px solid #8a7a45;padding-left:8px}}.fact{{color:#e9e2c4;font-size:14px;padding:2px 0}}
.att-head{{display:flex;flex-wrap:wrap;gap:6px;align-items:center}}.att-head b{{margin-right:6px}}.badge{{font-size:12px;border-radius:999px;padding:1px 9px;border:1px solid}}.b-agent{{color:#7ee6be;border-color:#2f6d57}}.b-colleague-method{{color:#ffcf7a;border-color:#7a5d24}}.b-colleague-archive{{color:#ff9f86;border-color:#7d3b2c}}.b-platform{{color:#9cc7ff;border-color:#2e4f78}}
.tag{{color:#cfe3da;background:#152a22;border-radius:6px;padding:1px 7px;font-size:12px}}.tag.ev{{background:#1b2635;color:#b9d3f5}}.st{{font-size:12px;color:#a7bdb4}}.st-failed{{color:#ffab95}}.st-running{{color:#ffd88a}}
ol.funnel{{display:flex;flex-wrap:wrap;gap:6px;padding:0;margin:8px 0}}.funnel li{{display:block;border:1px solid;border-radius:8px;padding:3px 9px;font-size:13px}}.funnel li span{{color:inherit}}.funnel em{{font-style:normal;margin-left:6px;font-weight:600}}.funnel small{{padding:0;font-size:12px}}
.s-pass{{border-color:#2f6d57!important;color:#8ff0c6}}.s-fail{{border-color:#8a3a2c!important;color:#ffab95;background:#2a120d}}.s-not_reached{{border:1px dashed #44564f!important;color:#7f938b}}.s-unknown{{border-color:#44564f!important;color:#a7bdb4}}
.ff{{color:#ffb9a3}}.kv,.cost,.links{{font-size:13px;color:#a7bdb4;margin:4px 0}}.kv span{{color:#cfe3da}}.miss{{color:#f0b37e}}.verdict{{font-size:14px}}.v-pass b{{color:#8ff0c6}}.v-fail b{{color:#ffab95}}
.flow{{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:6px;margin:8px 0}}.fs{{position:relative;border:1px solid #2b4038;border-radius:10px;padding:7px 9px;background:#101f19;font-size:13px}}.fs small{{padding:0;font-size:12px}}.fs summary{{color:#e2f3ea;font-weight:600}}.fs details{{margin:0}}
.fs-card{{position:absolute;z-index:5;left:0;top:100%;width:340px;max-width:90vw;border:1px solid #3a5a4e;border-radius:10px;background:#0c1a15;padding:10px 12px;box-shadow:0 8px 24px #000a}}.fs:nth-child(n+5) .fs-card{{left:auto;right:0}}.fs-card p{{margin:2px 0 6px;color:#cfe3da}}.fs-card .ex{{margin:1px 0}}
.fs-st{{display:block;margin-top:3px;font-size:12px;font-weight:600}}.lv{{color:#b9d3f5!important}}.fs .now{{display:block;font-style:normal;font-size:12px;color:#091411;background:#7ee6be;border-radius:5px;padding:0 6px;margin-bottom:4px;width:max-content}}.fs.cur{{border:2px solid #7ee6be}}
.f-pass .fs-st{{color:#8ff0c6}}.f-fail .fs-st{{color:#ffab95}}.f-fail{{background:#22130f}}.f-partial .fs-st{{color:#f1dc9a}}.f-todo .fs-st{{color:#b9d3f5}}.f-idle{{border-style:dashed}}.f-idle .fs-st{{color:#8fa69d}}
.fnote{{color:#e2f3ea;margin:6px 0}}.tag.step{{background:#16302a;color:#b9f4db}}.phen{{color:#e9e2c4}}.review{{font-size:13px;margin:6px 0;border-left:3px solid #2f6d57;padding-left:10px}}.c-pass{{color:#8ff0c6}}.c-fail{{color:#ffab95}}.c-not_reached,.c-unknown{{color:#8fa69d}}
.shots{{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0}}.shots img{{height:110px;border-radius:6px;border:1px solid #273e35}}.newrow div{{font-size:13px;color:#cfe3da;padding:1px 0}}.newrow div span{{color:#a5ded0}}.warn-note{{color:#f1dc9a;font-size:13px}}
.plot{{display:block;width:100%;height:auto}}figure{{margin:6px 0}}table.grid{{width:100%;border-collapse:collapse;font-size:13px}}table.grid td,table.grid th{{border-bottom:1px solid #293932;text-align:left;vertical-align:top}}.g-term,.g-kill{{color:#ffab95}}.g-warn{{color:#f1dc9a}}
@media(max-width:1100px){{.flow{{grid-template-columns:repeat(4,minmax(0,1fr))}}.fs:nth-child(n) .fs-card{{left:0;right:auto}}.fs:nth-child(4n) .fs-card,.fs:nth-child(4n-1) .fs-card{{left:auto;right:0}}}}
@media(max-width:810px){{main,.video,.cols{{grid-template-columns:1fr}}.flow{{grid-template-columns:repeat(2,minmax(0,1fr))}}.fs-card{{position:static;width:auto}}}}
</style><header><b>CyberStudio　/　F501　·　{setup["host"]}</b><span>{now}　·　<a href="">刷新记录 ↻</a></span></header>
<h1>{title}</h1><p> Apollo × CyberHand　·　{esc(setup["server"])} / GPU {setup["gpu"]}　·　独立项目　·　方法由代理按资源自行选择</p><small>{budget_text}</small>
<small class="rules">本机只做单次轻量检查，重计算在所选服务器 · 共享服务器只用空闲 GPU · 每次尝试都记录，正式验收用冻结标准</small>
{strip}{trouble}{banner}{hint}{flow}
<div class="video"><div><small>人类示范 · 原始相机左目</small><video src="{video}" preload="auto" poster="{poster}" controls muted playsinline></video></div>{other}</div>
<p>{esc(state.get("conclusion","本页仅展示真实记录。不同轨迹各用自己的时钟。"))}</p>
<div class="cols"><section id="attempts"><h2>尝试记录</h2>{cards}</section>{_baseline(setup["task"])}</div>
{_curves(tried,root,workspace,setup["task"])}
{comparison}{chart(folder,g["jobs"],setup["task"])}<main><section><h2>平台作业与产物</h2>{''.join(sections) or '尚未提交平台作业'}</section>
<section><h2>调度、技能与经验</h2><small>{hostlabel}</small>{research}<ul>{''.join(reversed(lines))}</ul></section></main>
{pushed}{noted}
{guard}
<p><code>{setup["id"]}</code>　<a href="audit.json">首用检查 ↗</a></p></html>"""
    tmp=root/("view-"+str(os.getpid())+".tmp")
    tmp.write_text(html,encoding="utf-8")
    tmp.replace(root/"index.html")



def _reference_label(kit):
    """Which kinematic reference lab_render drew: the colleague seed (v2 kits) or the first-round IK (v1)."""
    try:return "同事运动学种子" if E.read(Path(kit)/"kit.json").get("reference_default")=="robot_seed" else "首轮 IK"
    except (OSError,ValueError):return "运动学参考"


def build_preview(kit):
    """Offline human and raw IK previews only. No control/derived training data."""
    from . import lab_render
    kit=Path(kit)
    tasks=E.read(kit/"tasks.json")
    parts=[]
    for task in (E.A,E.B):
        p=kit/(task+".mp4")
        if not p.is_file():
            lab_render.render(kit,task,p)
        a,b=tasks[task]["frame_inclusive"]
        left=kit/(task+"-ego.mp4")
        if not left.is_file():
            subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(kit/"ego.mp4"),"-an","-vf",
                 f"trim=start_frame={a-210}:end_frame={b-209},setpts=PTS-STARTPTS","-threads","4","-c:v","libx264",
                 "-preset","veryfast","-crf","17","-movflags","+faststart","-pix_fmt","yuv420p",str(left)],check=True)
        pair=kit/(task+"-pair.mp4")
        if not pair.exists():
            subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(left),"-i",str(p),"-filter_complex",
             "[0:v]scale=800:500[l];[l][1:v]hstack=inputs=2:shortest=1[v]","-map","[v]","-c:v","libx264",
             "-threads","4","-preset","veryfast","-crf","16","-pix_fmt","yuv420p","-movflags","+faststart",str(pair)],check=True)
        for source in (left,p,pair):
            thumb=source.with_suffix(".jpg")
            if not thumb.exists():
                subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(source),"-frames:v","1","-q:v","2",str(thumb)],check=True)
        n=subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=nb_frames","-of","csv=p=0",str(pair)])
        if int(n)!=b-a+1:raise ValueError("原片与 IK 采样数量不符")
        marks=" ".join(f'<button data-time="{(r["first"]-a)*519/15625}">{esc(r["action"])}</button>' for r in tasks[task]["reference_windows"])
        parts.append(f'<section id="{task}"><h2>{esc(tasks[task]["title"])}</h2><p>{task}　/　F{a}–{b}</p>'
                      f'<div>原始相机左目<span>{_reference_label(kit)} · 物体按重建数据回放</span></div>'
                      f'<video controls preload="auto" poster="{pair.with_suffix(".jpg").name}" muted playsinline src="{pair.name}"></video>{marks}</section>')
    text="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CyberStudio · 初始示范</title><style>
body{background:#071510;color:#eefaf5;font:16px/1.6 system-ui;max-width:1280px;margin:24px auto;padding:0 20px}
h2{margin:16px 0 0}p{color:#aec6bb;margin:4px 0 16px}video{width:100%;margin:9px 0;border-radius:10px}span{float:right}
nav{display:flex;gap:24px}a{color:#78f0c1}div{color:#93ebbe}button{background:#17312b;color:white;border:0;border-radius:6px;padding:9px;margin:0 4px 6px 0;cursor:pointer}
</style><nav><b>CyberStudio / F501</b><a href="#01_ignite">点烛与放回</a><a href="#02_chair">双手拉椅</a></nav>"""+"".join(parts)+"<p>左侧保留原片鱼眼。右侧是"+esc(_reference_label(kit))+"""（source.npz 里的运动学参考）加重建物体位姿的回放，只展示运动学映射，未验证接触或控制。</p>
<script>function select(){for(const s of document.querySelectorAll('section')){s.hidden=s.id!==(location.hash.slice(1)||'01_ignite');s.querySelector('video').pause()}}
for(const b of document.querySelectorAll('button'))b.onclick=()=>{const v=b.parentElement.querySelector('video');v.pause();v.currentTime=Number(b.dataset.time)}
window.onhashchange=select;select()</script></html>"""
    (kit/"index.html").write_text(text,encoding="utf-8")

