"""Evidence labels and charts for the static research page (``index.html`` of a first-use room).

``chart`` draws the replay signals of platform jobs on one control clock (canvas, as before).
``curve_panel`` draws a curve an attempt registered in ``attempts.jsonl`` as inline SVG, so the
page reads without a server and without scripts. Accepted curve files:

- ``training``: JSONL, one object per line. The x axis is the curve's ``x`` or the first of
  step/steps/timesteps/update/updates/iteration/epoch; every other numeric key (or the curve's
  ``y``) is a selectable series.
- ``search``: JSONL, one object per round. The x axis is ``x`` or round/generation/iteration. The
  best and mean of the round (best/mean, max/avg, or a ``scores`` list) are drawn together.
- ``episode``: NPZ with ``names`` and ``signals`` (the rollout/replay layout), or JSONL/CSV rows
  with ``time``/``t``.

Colleague baselines are only ever dashed reference lines. They come from an archived control replay
in the colleague's older split scene and are never drawn as a series of this research.
"""
from __future__ import annotations
from html import escape
import csv
import json
import math

import numpy as np
from . import env as E

COLORS=("#94abbd","#71e9bd","#ffc975","#ae9aff","#66cffa","#ff9c77")
NAMES={"train":"训练","baseline":"物理诊断","verify":"独立复验","probe":"开发复测"}
REF_COLOR="#e7cf8a"
BASELINE_NOTE="存档控制重放 · 同事旧分段场景 · 不是本次代理产出 · 不能当合并场景的成功证明"
# Numbers copied from the colleague's own documents, with the line they come from.
BASELINE={
    E.B:dict(title="双手拉椅",facts=("椅子移动 35.93 cm（4 kg 模型，以拉出为主，最高上移 8.55 mm）",
                                   "核心 5.12 s 双手每步均超 1 N","其他身体部位对椅接触力峰值 0 N","末秒已松手，椅子静止"),
             method="参考、前馈与仿真中手-椅相对位置反馈；同事说明不能称为独立训练出的端到端搬椅策略",
             sources=("111/F501_PLAYBOOK.md 第 450 行","111/CyberStudio_F501_Training/README.md 第 50 行")),
    E.A:dict(title="点亮三根蜡烛",facts=("15.828、17.436、20.158 s 依次点亮 3、2、1",
                                     "Flow15 自己的时钟：10702 个 2 ms 物理步，共 21.404 s"),
             method="分段反馈控制与参数搜索（同事文档）",
             sources=("111/F501_PLAYBOOK.md 第 447 行","111/CyberStudio_F501_Training/README.md 第 50 行")),
}
_REFS={E.B:{"forward":(0.3593,"同事 35.93 cm"),"pull_m":(0.3593,"同事 35.93 cm"),"directed_pull_m":(0.3593,"同事 35.93 cm"),
            "forward_m":(0.3593,"同事 35.93 cm"),"pull_cm":(35.93,"同事 35.93 cm"),
            "left_load":(1.0,"同事核心段双手每步 >1 N"),"right_load":(1.0,"同事核心段双手每步 >1 N"),
            "nonhand_load":(0.0,"同事非手部位峰值 0 N"),"max_nonhand_load":(0.0,"同事非手部位峰值 0 N"),
            "nonhand_peak_n":(0.0,"同事非手部位峰值 0 N"),"both_loaded_frac":(1.0,"同事核心 5.12 s 内 100%")},
       E.A:{"lights":(3,"同事点亮 3 根"),"lit":(3,"同事点亮 3 根"),"lit_count":(3,"同事点亮 3 根")}}
LIGHTS=(15.828,17.436,20.158)
SIGNALS={"time":"时间 · s","root_error":"根部位置误差 · m","height":"根部高度 · m","left_load":"左扶手法向力 · N",
         "right_load":"右扶手法向力 · N","left_fz":"左足竖直反力 · N","right_fz":"右足竖直反力 · N",
         "left_clearance":"左脚底净空 · m","right_clearance":"右脚底净空 · m","actual_left":"实测左脚载荷占比",
         "desired_left":"计划左脚载荷占比","com_error":"质心跟踪误差 · m","foot_error":"脚位跟踪误差 · m",
         "left_slip":"左支撑脚水平速度 · m/s","right_slip":"右支撑脚水平速度 · m/s","step_number":"规划步号",
         "forward":"沿目标方向外拉 · m","nonhand_load":"非手触椅载荷 · N","back_load":"手部触靠背载荷 · N",
         "lit":"已点亮蜡烛数","lit_count":"已点亮蜡烛数","lights":"已点亮蜡烛数"}
XKEYS={"training":("step","steps","timesteps","env_steps","global_step","update","updates","iteration","iter","epoch","round"),
       "search":("round","generation","gen","iteration","iter","epoch","step"),"episode":("time","t")}
XNAMES={"step":"步数","steps":"步数","timesteps":"步数","env_steps":"环境步数","global_step":"步数","update":"更新次数",
        "updates":"更新次数","iteration":"迭代","iter":"迭代","epoch":"轮","round":"轮次","generation":"代","gen":"代",
        "time":"时间 · s","t":"时间 · s"}
SKIP={"time","t","at","wall","wall_s","elapsed","seconds","timestamp","seed","pid"}
BEST=("best","best_score","max","top","elite_best")
MEAN=("mean","mean_score","avg","average","elite_mean")
# Extra lines of the search chart, e.g. lab_search's search.jsonl.
TRACK=(("best_so_far","迄今最优"),("center","当前参数"))
FIRST=("forward","left_load","right_load","nonhand_load","back_load","lit","lit_count","lights")
# Training logs (lab_worker's train_log.jsonl and the like): returns first, progress counters last.
PREFER=("ep_return","mean_return","return","episode_return","reward","score","success_rate","success","fall_rate","ep_len")
COUNTERS=("rollout","steps","updates","episodes","episodes_total","evals","iteration","step","update")
LABELS={"ep_return":"回合回报均值","ep_len":"回合长度均值","fall_rate":"跌倒比例","episodes":"本批结束回合数",
        "episodes_total":"累计回合数","rollout":"采样批次","updates":"更新次数","steps":"步数","min":"每轮最差",
        "sigma":"扰动幅度 σ","evals":"累计整段仿真","failed":"失败回合数","best_so_far":"迄今最优","center":"当前参数得分"}
NESTED={"losses":"损失","reward_terms":"奖励项","metrics":"指标"}
LIMIT=40*2**20


def label(k):
    head,_,tail=k.partition(".")
    return SIGNALS.get(k) or LABELS.get(k) or (f"{NESTED[head]} · {tail}" if tail and head in NESTED else k)


def job_name(i,j):
    return f"{i:02d}　{NAMES[j['action']]}"+(" · 调整后参考" if j["request"]["config"]["edits"] else "")


def refs(task,key,episode=False):
    """Dashed colleague reference lines for one signal or metric of the current task."""
    if task==E.A and episode and key in ("lit","lit_count","lights"):
        pts=[(0.,0.)]+[p for n,t in enumerate(LIGHTS,1) for p in ((t,n-1.),(t,float(n)))]+[(21.404,3.)]
        return [dict(points=pts,label="同事点亮时刻（Flow15 自己的时钟）")]
    hit=_REFS.get(task,{}).get(key)
    return [dict(y=hit[0],label=hit[1])] if hit else []


def chart(folder,jobs,task=None):
    traces=[]
    optional=(("left_fz","左足竖直反力 · N"),("right_fz","右足竖直反力 · N"),
              ("left_clearance","左脚底净空 · m"),("right_clearance","右脚底净空 · m"),
              ("actual_left","实测左脚载荷占比"),("desired_left","计划左脚载荷占比"),
              ("com_error","质心跟踪误差 · m"),("foot_error","脚位跟踪误差 · m"),
              ("left_slip","左支撑脚水平速度 · m/s"),("right_slip","右支撑脚水平速度 · m/s"),
              ("step_number","规划步号"),("forward","沿目标方向外拉 · m"),("nonhand_load","非手触椅载荷 · N"),
              ("back_load","手部触靠背载荷 · N"))
    fields=["time","root_error","height","left_load","right_load"]
    for i,j in enumerate(jobs,1):
        loc=folder/j["id"]
        if not j.get("receipt_sha") or not (loc/"replay.npz").is_file():continue
        if E.sha(loc/"receipt.json")!=j["receipt_sha"]:continue
        doc=E.read(loc/"receipt.json")
        if E.sha(loc/"replay.npz")!=doc.get("replay_sha"):continue
        with np.load(loc/"replay.npz",allow_pickle=False) as z:
            names=z["names"].tolist()
            data=z["signals"]
            if not traces:
                fields.extend(k for k,label in optional if k in names)
            vals=[data[:,names.index(k)].round(5).tolist() if k in names else [] for k in fields]
        traces.append({"name":job_name(i,j),"color":COLORS[(i-1)%len(COLORS)],"sets":vals})
    if not traces:return ""
    labels=dict(optional)
    marks={i:[r for r in refs(task,k,True) if "y" in r] for i,k in enumerate(fields)}
    marks={i:v for i,v in marks.items() if v}
    opts="".join(f'<option value="{i}">{labels[k]}</option>' for i,k in enumerate(fields) if k in labels)
    return """<article id="curves"><div class="head"><b>各次实测 · 从起步计时</b>
<select id="measure" aria-label="信号"><option value="1">根部位置误差 · m</option><option value="2">根部高度 · m</option><option value="3">左扶手法向力 · N</option><option value="4">右扶手法向力 · N</option>"""+opts+"""</select></div>
<canvas id="plot" width="1800" height="375"></canvas><div id="legend"></div>
<small>重定时的轨迹可按步号对照。曲线在各自的终止时刻截止。多回合评测只画第一个回合，完整结果见下方回执。虚线是同事基线："""+BASELINE_NOTE+"""。</small>
<script>
(()=>{const traces="""+json.dumps(traces,ensure_ascii=False)+""",refs="""+json.dumps(marks,ensure_ascii=False)+""";
const c=document.getElementById('plot'),p=c.getContext('2d'),sel=document.getElementById('measure'),legend=document.getElementById('legend')
const end=Math.max(...traces.map(t=>t.sets[0].at(-1)))
function draw(at){
 const axis=+sel.value,rs=refs[axis]||[]
 let top=.01,bottom=0
 for(const t of traces)for(const v of t.sets[axis]){top=Math.max(top,v);bottom=Math.min(bottom,v)}
 for(const r of rs){top=Math.max(top,r.y);bottom=Math.min(bottom,r.y)}
 top*=1.08;bottom*=1.08
 const x=t=>90+1650*t/end,y=h=>313-275*(h-bottom)/(top-bottom)
 p.clearRect(0,0,c.width,c.height);p.font='21px monospace';p.textAlign='right'
 for(let i=0;i<=4;i++){
   let h=bottom+(top-bottom)*i/4;p.fillStyle='#a6bbb3';p.fillText(h.toFixed(2),77,y(h)+6)
   p.fillStyle='#294139';p.fillRect(90,y(h),1650,1.8)
   p.fillStyle='#a6bbb3';p.fillText((end*i/4).toFixed(2)+' s',x(end*i/4)+38,354)
 }
 for(const r of rs){p.save();p.setLineDash([14,10]);p.strokeStyle='"""+REF_COLOR+"""';p.lineWidth=2.5;p.beginPath();p.moveTo(90,y(r.y));p.lineTo(1740,y(r.y));p.stroke()
   p.textAlign='left';p.fillStyle='"""+REF_COLOR+"""';p.fillText(r.label,100,y(r.y)-9);p.restore()}
 legend.replaceChildren()
 for(const t of traces){
   const [ts]=t.sets, v=t.sets[axis]
   if(!v.length)continue
   p.beginPath();p.lineWidth=4;p.strokeStyle=t.color
   ts.forEach((a,i)=>i?p.lineTo(x(a),y(v[i])):p.moveTo(x(a),y(v[i])));p.stroke()
   let n=at==null?ts.length-1:Math.round(at*50)-1
   let valid=n>=0&&n<ts.length
   if(valid){p.fillStyle=t.color;p.beginPath();p.arc(x(ts[n]),y(v[n]),7,0,2*Math.PI);p.fill()}
   let el=document.createElement('span');el.style.color=t.color;el.textContent=t.name+'　'+(valid?ts[n].toFixed(2)+'s  /  '+v[n].toFixed(3):'—');legend.append(el)
 }
 if(rs.length){let el=document.createElement('span');el.style.color='"""+REF_COLOR+"""';el.textContent='虚线 · 同事基线（存档重放 · 旧分段场景，不是本次产出）';legend.append(el)}
}
sel.onchange=()=>draw(null); c.onpointermove=e=>draw(Math.max(.02,Math.min(end,(e.offsetX*1800/c.clientWidth-90)/1650*end))); c.onpointerleave=()=>draw(null);draw(null)})()
</script></article>"""


def _number(v):
    if isinstance(v,bool) or v is None:return math.nan
    try:return float(v)
    except (TypeError,ValueError):return math.nan


def read_columns(path):
    """Columns of a curve file as {name: float list} and the count of unreadable rows."""
    if path.stat().st_size>LIMIT:raise ValueError(f"文件超过 {LIMIT>>20} MB，未绘制")
    if path.suffix==".npz":
        with np.load(path,allow_pickle=False) as z:
            if "names" in z.files and "signals" in z.files:
                data=np.asarray(z["signals"],float)
                return {str(n):data[:,i].tolist() for i,n in enumerate(z["names"].tolist())},0
            return {k:np.asarray(z[k],float).ravel().tolist() for k in z.files
                    if z[k].ndim==1 and np.issubdtype(z[k].dtype,np.number)},0
    broken=0
    if path.suffix==".csv":
        with path.open(newline="",encoding="utf-8") as f:rows=list(csv.DictReader(f))
    elif path.suffix==".json":
        doc=json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc,dict) and isinstance(doc.get("rows"),list):doc=doc["rows"]
        if isinstance(doc,dict):
            return {k:[_number(x) for x in v] for k,v in doc.items() if isinstance(v,list)},0
        rows=doc if isinstance(doc,list) else []
    else:
        rows=[]
        for raw in path.read_text(encoding="utf-8",errors="replace").splitlines():
            if not raw.strip():continue
            try:rows.append(json.loads(raw))
            except json.JSONDecodeError:broken+=1
    rows=[r for r in rows if isinstance(r,dict)]
    for r in rows:
        for k,v in list(r.items()):
            if isinstance(v,dict) and k!="params":r.update({f"{k}.{kk}":vv for kk,vv in v.items() if not isinstance(vv,(dict,list))})
        scores=[x for x in (_number(v) for v in r.get("scores") or []) if math.isfinite(x)] if isinstance(r.get("scores"),list) else []
        if scores:
            r.setdefault("best",max(scores))
            r.setdefault("mean",sum(scores)/len(scores))
    keys=[]
    for r in rows:
        keys.extend(k for k,v in r.items() if k not in keys and not isinstance(v,bool) and isinstance(v,(int,float,str)) and math.isfinite(_number(v)))
    return {k:[_number(r.get(k)) for r in rows] for k in keys},broken


def _tick(v):
    a=abs(v)
    return "0" if a<1e-12 else f"{v:.0f}" if a>=100 else f"{v:.4g}"


def _nice(lo,hi,n=5):
    """Round tick values covering [lo, hi]."""
    raw=(hi-lo)/n
    mag=10**math.floor(math.log10(raw))
    step=next(m*mag for m in (1,2,2.5,5,10) if m*mag>=raw)
    first=math.floor(lo/step+1e-9)*step
    ticks=[first]
    while ticks[-1]<hi-1e-9*step:ticks.append(first+len(ticks)*step)
    return ticks


def svg_plot(series,marks=(),xlabel="",w=960,h=250):
    """Inline SVG line chart. ``marks`` are dashed colleague references, never data of this research."""
    pts=[(x,y) for s in series for x,y in zip(s["x"],s["y"]) if math.isfinite(x) and math.isfinite(y)]
    if not pts:return ""
    xs=[p[0] for p in pts]+[x for m in marks for x,_ in m.get("points",())]
    ys=[p[1] for p in pts]+[m["y"] for m in marks if "y" in m]+[y for m in marks for _,y in m.get("points",())]
    x0,x1,y0,y1=min(xs),max(xs),min(ys),max(ys)
    if x1==x0:x1=x0+1
    if y1==y0:y0,y1=y0-(abs(y0)*.1 or 1),y1+(abs(y1)*.1 or 1)
    yt=_nice(y0,y1)
    y0,y1=yt[0],yt[-1]
    xt=[x for x in _nice(x0,x1) if x0-1e-9<=x<=x1+1e-9]
    L,R,T,B=74,w-30,14,h-40
    X=lambda x:L+(R-L)*(x-x0)/(x1-x0)
    Y=lambda y:B-(B-T)*(y-y0)/(y1-y0)
    out=[f'<svg class="plot" viewBox="0 0 {w} {h}" role="img" font-family="monospace" font-size="13">']
    for y in yt:
        out.append(f'<line x1="{L}" x2="{R}" y1="{Y(y):.1f}" y2="{Y(y):.1f}" stroke="#294139"/>'
                   f'<text x="{L-8}" y="{Y(y)+4:.1f}" fill="#a6bbb3" text-anchor="end">{_tick(y)}</text>')
    for x in xt:
        out.append(f'<text x="{X(x):.1f}" y="{B+18}" fill="#a6bbb3" text-anchor="middle">{_tick(x)}</text>')
    out.append(f'<text x="{R}" y="{h-4}" fill="#a6bbb3" text-anchor="end">{escape(xlabel)}</text>')
    for m in marks:
        if "y" in m:
            out.append(f'<line class="ref" x1="{L}" x2="{R}" y1="{Y(m["y"]):.1f}" y2="{Y(m["y"]):.1f}" stroke="{REF_COLOR}" stroke-width="2" stroke-dasharray="9 7"/>'
                       f'<text x="{L+8}" y="{Y(m["y"])-6:.1f}" fill="{REF_COLOR}">{escape(m["label"])}</text>')
        else:
            line=" ".join(f"{X(x):.1f},{Y(y):.1f}" for x,y in m["points"])
            out.append(f'<polyline class="ref" points="{line}" fill="none" stroke="{REF_COLOR}" stroke-width="2" stroke-dasharray="9 7"/>'
                       f'<text x="{L+8}" y="{T+12}" fill="{REF_COLOR}">{escape(m["label"])}</text>')
    for s in series:
        step=max(1,len(s["x"])//1200)
        segs,cur=[],[]
        for k in range(0,len(s["x"]),step):
            x,y=s["x"][k],s["y"][k]
            if math.isfinite(x) and math.isfinite(y):cur.append(f"{X(x):.1f},{Y(y):.1f}")
            elif cur:segs.append(cur);cur=[]
        if cur:segs.append(cur)
        for seg in segs:
            if len(seg)==1:
                cx,cy=seg[0].split(",")
                out.append(f'<circle cx="{cx}" cy="{cy}" r="3.5" fill="{s["color"]}"/>')
            else:out.append(f'<polyline points="{" ".join(seg)}" fill="none" stroke="{s["color"]}" stroke-width="{s.get("width",2.4)}"/>')
    out.append("</svg>")
    return "".join(out)


def _legend(series,marks):
    parts=[f'<span style="color:{s["color"]}">━ {escape(s["name"])}</span>' for s in series]
    if marks:parts.append(f'<span style="color:{REF_COLOR}">┅ 同事基线（{BASELINE_NOTE}）</span>')
    return '<div class="legend">'+"".join(parts)+"</div>"


def _xaxis(kind,cols,spec):
    want=spec.get("x")
    key=want if want in cols else next((k for k in XKEYS[kind] if k in cols),None)
    n=max((len(v) for v in cols.values()),default=0)
    if key is None:return None,list(range(n)),"记录序号"
    return key,cols[key],XNAMES.get(key,key)


def _charts(kind,cols,spec,task):
    """[(label, svg, legend)] for one curve file."""
    xkey,xs,xlabel=_xaxis(kind,cols,spec)
    asked=spec.get("y")
    asked=[asked] if isinstance(asked,str) else list(asked or [])
    keys=[k for k in asked if k in cols] or [k for k in cols if k!=xkey and k not in SKIP]
    metric=spec.get("metric")
    out=[]
    if kind=="search":
        best=next((k for k in BEST if k in keys),None)
        mean=next((k for k in MEAN if k in keys),None)
        if best or mean:
            series=[dict(name="每轮最优 · "+best,x=xs,y=cols[best],color=COLORS[1],width=3)] if best else []
            if mean:series.append(dict(name="每轮均值 · "+mean,x=xs,y=cols[mean],color=COLORS[0],width=2))
            series+=[dict(name=name,x=xs,y=cols[k],color=COLORS[n],width=1.6) for n,(k,name) in enumerate(TRACK,2) if k in keys]
            marks=refs(task,metric) if metric else []
            title="最优与均值"+(f" · {metric}" if metric else "")
            out.append((title,svg_plot(series,marks,xlabel),_legend(series,marks)))
            keys=[k for k in keys if k not in (best,mean,*dict(TRACK))]
    if kind=="episode":
        keys=sorted(keys,key=lambda k:(FIRST.index(k) if k in FIRST else len(FIRST)+list(SIGNALS).index(k) if k in SIGNALS else 99))
    else:
        keys=sorted(keys,key=lambda k:PREFER.index(k) if k in PREFER else 99 if k in COUNTERS else 50 if "." in k else len(PREFER))
    for i,k in enumerate(keys[:12]):
        marks=refs(task,k,kind=="episode") or (refs(task,metric) if metric and len(keys)==1 else [])
        series=[dict(name=label(k),x=xs,y=cols[k],color=COLORS[(i+1)%len(COLORS)])]
        out.append((label(k),svg_plot(series,marks,xlabel),_legend(series,marks)))
    return [c for c in out if c[1]]


def curve_panel(kind,file,shown,head,task,spec=None,note=""):
    """One registered curve. A file that cannot be read says so instead of drawing nothing."""
    spec=spec or {}
    top=f'<div class="head"><b>{escape(head)}</b><small>{escape(shown)}</small>'
    if file is None:
        return f'<article class="curve missing">{top}</div><p class="miss">{escape(note or "文件缺失")} · {escape(shown)}</p></article>'
    try:
        cols,broken=read_columns(file)
        charts=_charts(kind,cols,spec,task)
    except (OSError,ValueError,KeyError,IndexError,TypeError) as exc:
        return f'<article class="curve missing">{top}</div><p class="miss">无法读取 · {escape(str(exc)[:160])}</p></article>'
    if not charts:
        return f'<article class="curve missing">{top}</div><p class="miss">文件里没有可画的数值</p></article>'
    pick=""
    if len(charts)>1:
        opts="".join(f'<option value="{i}">{escape(c[0])}</option>' for i,c in enumerate(charts))
        pick=('<select aria-label="曲线" onchange="for(const f of this.closest(\'article\').querySelectorAll(\'figure\'))'
              f'f.hidden=f.dataset.i!==this.value">{opts}</select>')
    figs="".join(f'<figure data-i="{i}"{" hidden" if i else ""}>{svg}{legend}</figure>' for i,(_,svg,legend) in enumerate(charts))
    warn=f'<small class="miss">{broken} 行无法解析，已跳过</small>' if broken else ""
    return f'<article class="curve">{top}{pick}</div>{figs}{warn}</article>'
