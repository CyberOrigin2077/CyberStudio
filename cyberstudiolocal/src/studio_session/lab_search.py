"""Gradient-free policy search over whole rollouts. Not tied to any task, robot or simulator.

两种方法，都只要求一个打分函数，对整段回合打分，不需要梯度：
- ``ars``：对称扰动随机搜索（Mania 等 2018 的 ARS）。每轮取 ``samples`` 个随机方向 δ，参数 θ+σδ 与 θ−σδ
  各跑一整段（同一个种子），按分差 r⁺−r⁻ 沿 δ 更新：θ ← θ + step/(b·σ_R)·Σ(r⁺−r⁻)·(σ⊙δ)，
  b 是取分差最大的 ``top`` 个方向，σ_R 是这些分数的标准差。
- ``cem``：交叉熵法。每轮从 N(μ, s²) 采 ``samples`` 组参数，取分最高的 ``elite`` 组，重拟合均值与标准差
  （标准差按上一轮均值量，像 CMA-ES 那样，均值还在移动时不会过早收缩；``alpha`` 平滑，``sigma_min`` 兜底）。

用户提供 ``rollout(params, seed) -> dict``，至少含 ``score``（越大越好），可含任意指标。抛异常或分数非有限的回合
记为失败：ARS 里按本轮最低分计，CEM 里不进精英；一整轮全部失败就停下并报第一条错误。

进程数：``workers`` 不给时，本机取 1（本机只做单次轻量检查），服务器上取可用 CPU 数减 1。是否在服务器由
环境变量 ``CYBERSTUDIO_WHERE=server`` 或命令行带 ``--server`` 判断；``CYBERSTUDIO_SEARCH_WORKERS`` 可直接指定。
本机请求多于 1 个进程时按 1 执行并在记录里写明（用户自己设了 CYBERSTUDIO_SEARCH_WORKERS 时按它执行），
并行搜索放到用户选的服务器上跑。workers>1 时 rollout 要能被子进程调用：Linux 上用 fork，可直接用闭包；
macOS 上用 spawn，rollout 须是模块顶层函数，脚本主体放在 ``if __name__ == "__main__":`` 里。

输出目录 ``out`` 里：
- ``search.jsonl``：曲线，每轮一行：iteration、best（本轮最高分）、mean、min、center（当前参数的分数）、
  best_so_far、sigma、evals（累计回合数）、failed、本轮最优回合的数值指标、params（参数摘要）、scores（本轮全部分数）。
- ``best.json``：迄今最高分的参数、分数、指标和所在轮次。
- ``state.json``：断点。再次以同一 out 调用会从断点接着跑（``resume=False`` 则拒绝覆盖已有断点）。
- ``attempt.json``：这次搜索的尝试记录副本。本机且能导入 studio_session 时同时写进平台的 attempts.jsonl
  （method='policy-search'，曲线 kind='search'）；服务器上只写副本，同步回本机后由平台登记。

搜索出的最高分是开发数据，不是验收：正式验收用平台冻结的标准另行复验。

最小示例（线性反馈稳住离散倒立摆，两个增益）::

    import numpy as np
    import lab_search          # 工作区里没有这个文件时：from studio_session import lab_search；或用 studio.search

    def rollout(k, seed):
        rng = np.random.default_rng(seed)
        x = np.array([rng.uniform(-.1, .1), 0.])          # 摆角、角速度
        cost = 0.
        for t in range(300):
            u = -k @ x
            x = x + .02 * np.array([x[1], 9.81 * np.sin(x[0]) + np.clip(u, -20, 20)])
            cost += x @ x + 1e-3 * u * u
            if abs(x[0]) > 1: return {"score": -cost - (300 - t), "steps": t}   # 倒得越晚分越高
        return {"score": -cost, "steps": 300}

    if __name__ == "__main__":
        r = lab_search.run(rollout, np.zeros(2), method="ars", sigma=2., iterations=30, samples=6, out="out/pole")
        print(r["score"], r["best"])
"""
from __future__ import annotations
import datetime
import json
import math
import os
import secrets
import sys
import time
from pathlib import Path

import numpy as np

try:
    from . import attempts as _attempts
except ImportError:
    try:
        from studio_session import attempts as _attempts
    except ImportError:
        _attempts=None

METHODS=("ars","cem")
NAMES={"ars":"对称扰动随机搜索（ARS）","cem":"交叉熵法（CEM）"}
RESERVED={"iteration","best","mean","min","center","best_so_far","sigma","evals","failed","seconds","elapsed",
          "params","scores","error","x"}


def location():
    """'server' or 'local'. The remote runner sets CYBERSTUDIO_WHERE=server; scripts may pass --server."""
    return "server" if os.environ.get("CYBERSTUDIO_WHERE")=="server" or "--server" in sys.argv else "local"


def cpus():
    try:return len(os.sched_getaffinity(0))
    except AttributeError:return os.cpu_count() or 1


def default_workers(where=None):
    if os.environ.get("CYBERSTUDIO_SEARCH_WORKERS"):return max(1,int(os.environ["CYBERSTUDIO_SEARCH_WORKERS"]))
    # Shared training machines: a polite default the agent can raise explicitly (workers=...).
    return max(1,min(16,cpus()-1)) if (where or location())=="server" else 1


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _dump(file,data):
    file=Path(file)
    tmp=file.with_name("."+file.name+"."+secrets.token_hex(4))
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    tmp.replace(file)


def _number(v):
    if isinstance(v,(bool,np.bool_)):return float(v)
    if isinstance(v,(int,float,np.integer,np.floating)) or (isinstance(v,np.ndarray) and v.ndim==0):
        x=float(v)
        return x if math.isfinite(x) else None
    return None


def _clean(v):
    """JSON-safe copy of a rollout's extra output. Non-finite numbers become None."""
    if isinstance(v,dict):return {str(k):_clean(x) for k,x in v.items()}
    if isinstance(v,(list,tuple)):return [_clean(x) for x in v]
    if isinstance(v,np.ndarray):return _clean(v.tolist())
    if isinstance(v,(str,type(None))):return v
    x=_number(v)
    return x if x is not None or not isinstance(v,(int,float,np.number)) else None


# One rollout, in this process or in a worker.
_ROLLOUT=None


def _init(fn):
    global _ROLLOUT
    _ROLLOUT=fn
    for k in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):os.environ.setdefault(k,"1")


def _evaluate(fn,params,seed):
    try:
        out=fn(np.array(params,dtype=float),int(seed))
        if not isinstance(out,dict):raise TypeError("rollout 要返回 dict，至少含 score")
        score=_number(out.get("score"))
        if score is None:raise ValueError(f"score 不是有限数：{out.get('score')!r}")
        return dict(_clean(out),score=score)
    except Exception as exc:
        return {"score":None,"error":f"{type(exc).__name__}: {exc}"[:300]}


def _call(task):
    return _evaluate(_ROLLOUT,*task)


class _Runner:
    def __init__(self,fn,workers,context):
        self.fn=fn
        self.workers=workers
        self.pool=None
        if workers>1:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            for k in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):os.environ.setdefault(k,"1")
            context=context or ("fork" if sys.platform.startswith("linux") else "spawn")
            self.pool=ProcessPoolExecutor(workers,mp_context=mp.get_context(context),initializer=_init,initargs=(fn,))

    def map(self,tasks):
        if self.pool is None:return [_evaluate(self.fn,*t) for t in tasks]
        from concurrent.futures.process import BrokenProcessPool
        try:return list(self.pool.map(_call,tasks,chunksize=max(1,len(tasks)//(4*self.workers))))
        except BrokenProcessPool as exc:
            pids=set(getattr(self.pool,"_processes",{}) or ())
            raise RuntimeError("搜索的子进程被终止"+_guard_note(pids)) from exc

    def close(self):
        if self.pool is not None:self.pool.shutdown(cancel_futures=True)


def _guard_note(pids):
    """Explain a killed worker from the local guard's log, if it recorded one."""
    try:
        from . import env as E
    except ImportError:
        try:from studio_session import env as E
        except ImportError:return ""
    file=E.home()/"guard.jsonl"
    if not file.is_file():return ""
    try:group=os.getpgid(0)
    except OSError:group=None
    hits=[]
    for raw in file.read_text(encoding="utf-8",errors="replace").splitlines()[-400:]:
        try:e=json.loads(raw)
        except json.JSONDecodeError:continue
        if e.get("pid") in pids or e.get("pid")==os.getpid() or (group is not None and e.get("pgid")==group):hits.append(e)
    if not hits:return ""
    e=hits[-1]
    return f"：本机守护在 {e.get('at')} {e.get('action')} 了进程 {e.get('pid')}（{e.get('rss_mb')} MB，{e.get('note') or ''}）。本机只做单次轻量检查，并行搜索请放到服务器。"


def _record(aid,where,fields,out,root=None,start=False):
    """Write the attempt to attempts.jsonl when possible and always keep a copy in out/attempt.json."""
    copy_file=out/"attempt.json"
    copy=json.loads(copy_file.read_text(encoding="utf-8")) if copy_file.is_file() else {"id":aid}
    copy.update(fields)
    if fields.get("status") in ("finished","failed","stopped") and "finished" not in fields:copy["finished"]=_now()
    _dump(copy_file,copy)
    if where!="local" or _attempts is None:return copy.get("recorded",False)
    try:
        if start and not copy.get("recorded"):
            _attempts.start(root,id=aid,**{k:v for k,v in copy.items() if k not in ("id","recorded")})
            copy["recorded"]=True
            _dump(copy_file,copy)
        elif copy.get("recorded"):
            _attempts.update(aid,root,**{k:v for k,v in fields.items() if k!="id"})
    except (OSError,ValueError) as exc:
        print("尝试记录没有写进平台："+str(exc)[:200],file=sys.stderr)
    return copy.get("recorded",False)


def _show(path):
    p=Path(path).resolve()
    try:return str(p.relative_to(Path.cwd().resolve()))
    except ValueError:return str(p)


def _summary(theta,previous=None):
    out=dict(n=int(theta.size),norm=float(np.linalg.norm(theta)),min=float(theta.min()),max=float(theta.max()))
    if previous is not None:out["step"]=float(np.linalg.norm(theta-previous))
    if theta.size<=16:out["values"]=[float(x) for x in theta]
    return out


def run(rollout,init,*,method="ars",sigma=.05,iterations=50,samples=8,top=None,step=1.,elite=None,alpha=.7,
        sigma_min=0.,bounds=None,center=True,seed=0,seeds=None,workers=None,context=None,out="search",
        resume=True,title=None,reason=None,evidence="auto",control_source="agent",task=None,note=None,callback=None,
        root=None):
    """Search parameters that maximise ``rollout(params, seed)["score"]``. Returns the best parameters and the record.

    method: 'ars' or 'cem'. sigma: exploration scale, scalar or one per parameter (CEM: initial std).
    samples: directions per round (ARS, two rollouts each) or candidates per round (CEM). top: ARS keeps the
    ``top`` directions with the largest max(r⁺, r⁻) (default all). step: ARS step in units of sigma.
    elite: CEM elites (default 20 % of samples, at least 2). alpha: CEM smoothing of mean and std.
    bounds: (lower, upper) applied to every evaluated candidate. center: also score the current parameters
    every round (one more rollout; gives the "current policy" curve). seeds: None draws a fresh seed per
    direction/candidate (shared by the ± pair); an int fixes every rollout's seed; a list scores each candidate
    on all of them and averages numeric outputs. evidence: 'auto' writes sim-server/sim-local; pass the right
    value (or None) when the rollout is not a physics simulation. callback(line) is called after each round;
    returning False stops the search. root: attempts.jsonl folder (default: the research room).
    """
    if method not in METHODS:raise ValueError("method 只能是 "+"/".join(METHODS))
    theta=np.array(init,dtype=float).ravel()
    if theta.size==0 or not np.isfinite(theta).all():raise ValueError("初始参数要是有限数的非空向量")
    n=theta.size
    scale=np.broadcast_to(np.asarray(sigma,dtype=float),(n,)).copy()
    if not (scale>0).all():raise ValueError("sigma 要大于 0")
    if samples<(2 if method=="cem" else 1):raise ValueError("samples 太少")
    top=min(samples,top or samples)
    elite=min(samples,elite or max(2,round(.2*samples)))
    lo,hi=(np.full(n,-np.inf),np.full(n,np.inf)) if bounds is None else (np.broadcast_to(np.asarray(b,float),(n,)) for b in bounds)
    fixed=[int(s) for s in seeds] if isinstance(seeds,(list,tuple)) else None
    if _attempts is not None:
        if evidence not in ("auto",None,*_attempts.EVIDENCE):raise ValueError("evidence 只能是 auto/"+"/".join(_attempts.EVIDENCE))
        if control_source not in _attempts.SOURCES:raise ValueError("control_source 只能是 "+"/".join(_attempts.SOURCES))
    if fixed is not None and not fixed:raise ValueError("seeds 列表不能为空")
    where=location()
    asked=workers
    workers=default_workers(where) if workers is None else max(1,int(workers))
    warn=None
    if where=="local" and workers>1 and not os.environ.get("CYBERSTUDIO_SEARCH_WORKERS"):
        warn=f"本机只做单次轻量检查：请求 {workers} 个进程，按 1 个执行；并行搜索请放到服务器（--server 或 ./remote）"
        print(warn,file=sys.stderr)
        workers=1
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=True)
    curve,state_file=out/"search.jsonl",out/"state.json"
    rng=np.random.default_rng(seed)
    started=time.time()
    sig=dict(method=method,n=n)
    if state_file.is_file():
        if not resume:raise ValueError(f"{_show(out)} 里已有断点；换一个 out 目录，或 resume=True 接着跑")
        st=json.loads(state_file.read_text(encoding="utf-8"))
        if {k:st.get(k) for k in sig}!=sig:raise ValueError(f"断点是 {st.get('method')}、{st.get('n')} 个参数，和本次设置不一致")
        theta=np.array(st["theta"],dtype=float)
        if method=="cem":scale=np.array(st["scale"],dtype=float)
        rng.bit_generator.state=st["rng"]
        done,evals,aid=st["iteration"],st["evals"],st["attempt"]
        best=dict(score=st["best_score"],params=np.array(st["best"],dtype=float)) if st.get("best") is not None else None
        elapsed=st.get("elapsed",0.)
        if curve.is_file():
            keep=[r for r in curve.read_text(encoding="utf-8").splitlines() if r.strip() and json.loads(r).get("iteration",0)<=done]
            curve.write_text("".join(r+"\n" for r in keep),encoding="utf-8")
    else:
        done,evals,best,elapsed=0,0,None,0.
        aid="att-"+datetime.datetime.now().strftime("%m%d-%H%M%S-")+secrets.token_hex(3)
        for f in (out/"best.json",out/"attempt.json"):f.unlink(missing_ok=True)
        curve.write_text("",encoding="utf-8")
    given=np.ravel(np.asarray(sigma,dtype=float))
    config=dict(method=method,sigma=float(given[0]) if given.size==1 else [float(x) for x in given] if given.size<=64 else float(given.mean()),
                iterations=iterations,samples=samples,top=top if method=="ars" else None,step=step if method=="ars" else None,
                elite=elite if method=="cem" else None,alpha=alpha if method=="cem" else None,sigma_min=sigma_min or None,
                center=center,seed=seed,seeds=seeds,workers=workers,requested_workers=asked,n_params=n,
                bounds=None if bounds is None else "set")
    detail=(f"{NAMES[method]}，{n} 个参数，每轮 {samples} 个{'方向（正反各一回合）' if method=='ars' else '候选'}，"
            f"{iterations} 轮，σ≈{float(scale.mean()):.4g}，{workers} 个进程")
    fields=dict(where=where,status="running",title=title or f"{NAMES[method]} · {out.name}",method="policy-search",
                method_detail=detail,control_source=control_source,
                evidence=(("sim-server" if where=="server" else "sim-local") if evidence=="auto" else evidence),
                command=" ".join([Path(sys.executable).name,*sys.argv]) if sys.argv and sys.argv[0] else None,
                scripts=[_show(sys.argv[0])] if sys.argv and sys.argv[0] and Path(sys.argv[0]).is_file() else [],
                config=config,curves=[dict(kind="search",path=_show(curve),label=NAMES[method],x="iteration")],
                artifacts=[_show(out/"best.json"),_show(state_file)])
    for k,v in (("reason",reason),("task",task),("seeds",fixed),("note","；".join(x for x in (note,warn) if x) or None)):
        if v is not None:fields[k]=v
    _record(aid,where,fields,out,root,start=True)
    if done:_record(aid,where,dict(status="running",finished=None,note=f"从第 {done} 轮的断点接着跑"),out,root)
    runner=_Runner(rollout,workers,context)
    outcome,error,stop=None,None,False
    try:
        while done<iterations and not stop:
            t0=time.time()
            if method=="ars":
                delta=rng.standard_normal((samples,n))
                cands=[np.clip(theta+s*scale*delta[k],lo,hi) for k in range(samples) for s in (1,-1)]
                pair=rng.integers(0,2**31-1,samples)
                pseeds=[int(pair[k]) for k in range(samples) for _ in (1,-1)]
            else:
                eps=rng.standard_normal((samples,n))
                cands=[np.clip(theta+scale*e,lo,hi) for e in eps]
                pseeds=[int(x) for x in rng.integers(0,2**31-1,samples)]
            if center:
                cands.append(np.clip(theta,lo,hi))
                pseeds.append(int(rng.integers(0,2**31-1)))
            plan=[(c,s) for c,ps in zip(cands,pseeds) for s in (fixed or [seeds if isinstance(seeds,int) else ps])]
            raw=runner.map([(c.tolist(),s) for c,s in plan])
            evals+=len(raw)
            per=len(fixed or [0])
            results=[_merge(raw[i*per:(i+1)*per]) for i in range(len(cands))]
            scores=np.array([np.nan if r["score"] is None else r["score"] for r in results])
            ok=np.isfinite(scores)
            if not ok.any():
                error=next((r.get("error") for r in results if r.get("error")),"没有有效分数")
                outcome="failed"
                break
            floor=scores[ok].min()
            filled=np.where(ok,scores,floor)
            k=int(np.flatnonzero(ok)[np.argmax(scores[ok])])
            previous=theta.copy()
            if method=="ars":
                plus,minus=filled[0:2*samples:2],filled[1:2*samples:2]
                order=np.argsort(-np.maximum(plus,minus))[:top]
                spread=np.concatenate([plus[order],minus[order]]).std()
                if spread>0:
                    theta=np.clip(theta+step/(top*spread)*((plus[order]-minus[order])@(scale*delta[order])),lo,hi)
            else:
                pool=np.flatnonzero(ok[:samples])
                chosen=pool[np.argsort(-scores[pool])[:elite]]
                if len(chosen)>=2:
                    picks=np.array([cands[i] for i in chosen])
                    # Spread measured around the previous mean, as CMA-ES does, so it does not collapse while the mean moves.
                    spread=np.sqrt(np.mean((picks-theta)**2,axis=0))
                    theta=alpha*picks.mean(0)+(1-alpha)*theta
                    scale=np.maximum(alpha*spread+(1-alpha)*scale,sigma_min)
            if best is None or filled[k]>best["score"]:
                best=dict(score=float(filled[k]),params=np.array(cands[k]))
                _dump(out/"best.json",dict(score=best["score"],iteration=done+1,seed=pseeds[k] if not fixed else fixed,
                                           params=best["params"].tolist(),metrics=results[k],attempt=aid,at=_now()))
            done+=1
            line=dict(iteration=done,best=float(filled[k]),mean=float(scores[ok].mean()),min=float(scores[ok].min()),
                      center=float(scores[-1]) if center and ok[-1] else None,best_so_far=best["score"],
                      sigma=float(scale.mean()),evals=evals,failed=int((~ok).sum()))
            for key,v in results[k].items():
                x=_number(v)
                if x is not None and key!="score":line[key if key not in RESERVED else "m_"+key]=x
            if not ok.all():line["error"]=next(r.get("error") for r in results if r.get("error"))
            line.update(seconds=round(time.time()-t0,3),params=_summary(theta,previous),scores=[None if not o else float(s) for s,o in zip(scores,ok)])
            with curve.open("a",encoding="utf-8") as f:f.write(json.dumps(line,ensure_ascii=False,allow_nan=False)+"\n")
            _dump(state_file,dict(method=method,n=n,iteration=done,evals=evals,theta=theta.tolist(),scale=scale.tolist(),
                                  rng=rng.bit_generator.state,best=best["params"].tolist(),best_score=best["score"],
                                  attempt=aid,elapsed=elapsed+time.time()-started,at=_now()))
            if callback is not None and callback(line) is False:stop=True
        outcome=outcome or ("stopped" if stop else "finished")
    except KeyboardInterrupt:
        outcome="stopped"
        raise
    except BaseException as exc:
        outcome,error="failed",f"{type(exc).__name__}: {exc}"[:400]
        raise
    finally:
        runner.close()
        result=dict(best_score=None if best is None else best["score"],iterations=done,evals=evals,
                    best_metrics=_best_metrics(out))
        if error:result["error"]=error
        _record(aid,where,dict(status=outcome or "failed",result=result,
                               cost=dict(seconds=round(elapsed+time.time()-started,1),rollouts=evals,workers=workers)),out,root)
    if outcome=="failed" and error:raise RuntimeError("搜索停止："+error)
    return dict(best=None if best is None else best["params"],score=None if best is None else best["score"],
                center=theta,iterations=done,evals=evals,status=outcome,out=out,attempt=aid,
                metrics=_best_metrics(out))


def _merge(rows):
    """Average a candidate's rollouts over fixed seeds. Any failed seed fails the candidate."""
    if len(rows)==1:return rows[0]
    bad=[r for r in rows if r.get("score") is None]
    if bad:return bad[0]
    out={}
    for key in rows[0]:
        xs=[_number(r.get(key)) for r in rows]
        out[key]=float(np.mean(xs)) if all(x is not None for x in xs) else rows[0][key]
    return out


def _best_metrics(out):
    f=Path(out)/"best.json"
    return json.loads(f.read_text(encoding="utf-8")).get("metrics") if f.is_file() else None


def status(out="search"):
    """Progress of a search directory: last curve line, best score, attempt id. Reads files only."""
    out=Path(out)
    rows=[json.loads(r) for r in (out/"search.jsonl").read_text(encoding="utf-8").splitlines() if r.strip()] if (out/"search.jsonl").is_file() else []
    st=json.loads((out/"state.json").read_text(encoding="utf-8")) if (out/"state.json").is_file() else {}
    return dict(iterations=st.get("iteration",0),evals=st.get("evals",0),best_score=st.get("best_score"),
                attempt=st.get("attempt"),last=rows[-1] if rows else None)
