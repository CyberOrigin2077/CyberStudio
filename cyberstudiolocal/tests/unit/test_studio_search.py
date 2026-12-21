"""Gradient-free policy search (lab_search) and the attempt helpers of the workspace SDK (studio.record/search).

All searches here run in this process (workers=1). No process pools, no simulation."""
from pathlib import Path
import importlib.util
import json
import shutil
import sys
import numpy as np
import pytest
from studio_session import attempts as A, lab_charts as C, lab_search as S

TARGET=np.array([1.,-2.,.5,3.])
HERE=Path(S.__file__).resolve().parent


def quad(p,seed):
    return {"score":-float(np.sum((p-TARGET)**2)),"distance":float(np.linalg.norm(p-TARGET)),"note":"toy"}


def pole(k,seed):
    """Inverted pendulum under linear feedback u=-k·x; surviving longer scores higher."""
    rng=np.random.default_rng(seed)
    x=np.array([rng.uniform(-.1,.1),0.])
    cost=0.
    for t in range(300):
        u=-k@x
        x=x+.02*np.array([x[1],9.81*np.sin(x[0])+np.clip(u,-20,20)])
        cost+=x@x+1e-3*u*u
        if abs(x[0])>1:return {"score":-cost-(300-t),"steps":t}
    return {"score":-cost,"steps":300}


@pytest.fixture
def room(tmp_path,monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path/"room"))
    for k in ("CYBERSTUDIO_WHERE","CYBERSTUDIO_SEARCH_WORKERS"):monkeypatch.delenv(k,raising=False)
    monkeypatch.setattr(sys,"argv",["search-test"])
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _strict(line):
    return json.loads(line,parse_constant=lambda c:pytest.fail("non-finite number in curve: "+c))


def test_ars_and_cem_converge_on_a_quadratic(room):
    a=S.run(quad,np.zeros(4),method="ars",sigma=.3,samples=6,iterations=60,out="ars",evidence=None)
    c=S.run(quad,np.zeros(4),method="cem",sigma=1.,samples=16,iterations=60,out="cem",evidence=None)
    assert a["score"]>-.05 and np.linalg.norm(a["center"]-TARGET)<.4 and a["evals"]==60*(2*6+1)
    assert c["score"]>-1e-3 and np.linalg.norm(c["center"]-TARGET)<.05 and c["evals"]==60*(16+1)
    assert a["status"]==c["status"]=="finished" and a["metrics"]["note"]=="toy"


def test_linear_feedback_gains_stabilise_a_pendulum(room):
    r=S.run(pole,np.zeros(2),method="ars",sigma=2.,samples=6,iterations=30,out="pole",evidence=None)
    assert r["metrics"]["steps"]==300 and r["score"]>-.01 and (r["best"]>0).all()


def test_curve_file_best_parameters_and_attempt_record(room):
    r=S.run(quad,np.zeros(4),method="cem",sigma=1.,samples=8,iterations=12,out="out/s",title="toy",reason="check",evidence=None)
    lines=[_strict(x) for x in (room/"out/s/search.jsonl").read_text().splitlines()]
    assert [x["iteration"] for x in lines]==list(range(1,13))
    for x in lines:
        assert {"best","mean","min","center","best_so_far","sigma","evals","failed","distance","params","scores"}<=set(x)
        assert x["best"]>=x["mean"]>=x["min"] and len(x["scores"])==9 and x["params"]["n"]==4 and len(x["params"]["values"])==4
        assert "note" not in x and "m_score" not in x
    assert all(b["best_so_far"]>=a["best_so_far"] for a,b in zip(lines,lines[1:]))
    best=json.loads((room/"out/s/best.json").read_text())
    assert best["score"]==r["score"]==lines[-1]["best_so_far"] and np.allclose(best["params"],r["best"])
    rec=A.load()
    assert len(rec)==1 and rec[0]["id"]==r["attempt"]==best["attempt"]
    a=rec[0]
    assert (a["method"],a["where"],a["status"],a["control_source"],a["title"],a["reason"])==(
        "policy-search","local","finished","agent","toy","check")
    assert a["evidence"] is None and a["config"]["workers"]==1 and a["config"]["n_params"]==4 and a["finished"]
    assert a["curves"]==[dict(kind="search",path="out/s/search.jsonl",label=S.NAMES["cem"],x="iteration")]
    assert a["result"]["best_score"]==r["score"] and a["result"]["iterations"]==12 and a["cost"]["rollouts"]==12*9
    assert json.loads((room/"out/s/attempt.json").read_text())["recorded"] is True
    cols,broken=C.read_columns(room/"out/s/search.jsonl")
    assert broken==0 and cols["iteration"]==list(range(1,13)) and cols["best"]==[x["best"] for x in lines]
    assert C._charts("search",cols,a["curves"][0],"02_chair")[0][0].startswith("最优与均值")
    assert S.status("out/s")["iterations"]==12
    e=S.run(quad,np.zeros(4),sigma=.3,samples=2,iterations=1,out="out/e")
    assert A.get(e["attempt"])["evidence"]=="sim-local"
    with pytest.raises(ValueError,match="evidence"):S.run(quad,np.zeros(4),out="out/x",evidence="real")


@pytest.mark.parametrize("method",["ars","cem"])
def test_resume_after_interruption_matches_an_uninterrupted_run(room,method):
    kw=dict(method=method,sigma=.5,samples=6,evidence=None,seed=3)
    whole=S.run(quad,np.zeros(4),iterations=10,out="whole",**kw)
    def crash(line):
        if line["iteration"]==4:raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):S.run(quad,np.zeros(4),iterations=10,out="part",callback=crash,**kw)
    first=A.load()[-1]
    assert first["status"]=="stopped" and first["result"]["iterations"]==4
    with (room/"part/search.jsonl").open("a") as f:f.write(json.dumps(dict(iteration=5,best=0.))+"\n")
    again=S.run(quad,np.ones(4),iterations=10,out="part",**kw)
    assert again["attempt"]==first["id"] and np.array_equal(again["center"],whole["center"])
    assert np.array_equal(again["best"],whole["best"]) and again["evals"]==whole["evals"]
    drop=lambda f:[{k:v for k,v in _strict(x).items() if k!="seconds"} for x in (room/f).read_text().splitlines()]
    assert drop("part/search.jsonl")==drop("whole/search.jsonl")
    records=A.load()
    assert len(records)==2 and records[-1]["status"]=="finished" and records[-1]["finished"]
    assert S.run(quad,np.zeros(4),iterations=10,out="part",**kw)["evals"]==whole["evals"]
    with pytest.raises(ValueError,match="断点"):S.run(quad,np.zeros(4),iterations=10,out="part",resume=False,**kw)
    with pytest.raises(ValueError,match="不一致"):S.run(quad,np.zeros(3),iterations=10,out="part",**kw)


def test_failed_rollouts_and_worker_defaults(room,monkeypatch):
    def flaky(p,seed):
        if p[0]>.2:raise RuntimeError("仿真发散")
        return quad(p,seed)
    r=S.run(flaky,np.zeros(4),sigma=.3,samples=6,iterations=8,out="flaky",evidence=None,seeds=[1,2])
    lines=[_strict(x) for x in (room/"flaky/search.jsonl").read_text().splitlines()]
    assert sum(x["failed"] for x in lines)>0 and any("仿真发散" in x.get("error","") for x in lines)
    assert r["best"][0]<=.2 and r["evals"]==8*13*2 and A.get(r["attempt"])["seeds"]==[1,2]
    with pytest.raises(RuntimeError,match="仿真发散"):
        S.run(lambda p,s:flaky(p+1,s),np.zeros(4),iterations=3,out="dead",evidence=None)
    assert A.load()[-1]["status"]=="failed" and "仿真发散" in A.load()[-1]["result"]["error"]
    assert S.location()=="local" and S.default_workers()==1
    monkeypatch.setattr(S,"cpus",lambda:8)
    assert S.default_workers("server")==7
    monkeypatch.setenv("CYBERSTUDIO_WHERE","server")
    assert S.location()=="server" and S.default_workers()==7
    monkeypatch.setenv("CYBERSTUDIO_SEARCH_WORKERS","3")
    assert S.default_workers()==3
    monkeypatch.delenv("CYBERSTUDIO_SEARCH_WORKERS")
    monkeypatch.delenv("CYBERSTUDIO_WHERE")
    monkeypatch.setattr(sys,"argv",["x.py","--server"])
    assert S.location()=="server"
    monkeypatch.setattr(sys,"argv",["x.py"])
    capped=S.run(quad,np.zeros(4),sigma=.3,samples=2,iterations=1,workers=4,out="capped",evidence=None)
    a=A.get(capped["attempt"])
    assert a["config"]["workers"]==1 and a["config"]["requested_workers"]==4 and "本机只做单次轻量检查" in a["note"]


def test_server_runs_keep_the_record_beside_the_curve(room,monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_WHERE","server")
    r=S.run(quad,np.zeros(4),sigma=.3,samples=2,iterations=2,workers=1,out="remote")
    copy=json.loads((room/"remote/attempt.json").read_text())
    assert A.load()==[] and copy["id"]==r["attempt"] and copy["where"]=="server" and copy["evidence"]=="sim-server"
    assert copy["status"]=="finished" and copy["method"]=="policy-search" and copy["curves"][0]["kind"]=="search"
    assert not copy.get("recorded")


@pytest.fixture
def studio(room,monkeypatch):
    """A research workspace laid out like lab_workspace.initialize: studio.py plus the lab_* copies."""
    ws=room/"workspace"
    ws.mkdir()
    shutil.copyfile(HERE/"lab_sdk.py",ws/"studio.py")
    for name in ("lab_physics.py","lab_program.py","lab_gait.py","lab_scan.py","lab_pyctrl.py"):
        shutil.copyfile(HERE/name,ws/name)
    (ws/"task.json").write_text(json.dumps(dict(task="02_chair")))
    monkeypatch.chdir(ws)
    monkeypatch.syspath_prepend(str(ws))
    names=("studio","lab_physics","lab_program","lab_gait","lab_scan","lab_pyctrl","lab_search")
    for n in names:monkeypatch.delitem(sys.modules,n,raising=False)
    spec=importlib.util.spec_from_file_location("studio",ws/"studio.py")
    module=importlib.util.module_from_spec(spec)
    sys.modules["studio"]=module
    spec.loader.exec_module(module)
    yield module
    for n in names:sys.modules.pop(n,None)


def test_studio_record_round_trips_through_attempts(studio,room):
    aid=studio.record("手写反馈 · 拉椅","feedback-controller",evidence="sim-local",source="agent",
                      detail="手-椅相对位置反馈加前馈，23 个参数",reason="先看双手能否同时受力",
                      curves=[("episode","out/a.npz","单回合"),dict(kind="search",path="out/s/search.jsonl")],
                      artifacts=[Path("out/a.npz")],config=dict(gain=.4))
    studio.record(attempt=aid,status="finished",result=dict(pull_m=.12),
                  funnel=[dict(name="双手同时受力",state="fail",value=.3),dict(name="外拉 35 cm",state="not_reached")])
    a=A.get(aid)
    assert (a["title"],a["method"],a["evidence"],a["control_source"],a["where"],a["status"])==(
        "手写反馈 · 拉椅","feedback-controller","sim-local","agent","local","finished")
    assert a["curves"]==[dict(kind="episode",path="out/a.npz",label="单回合"),dict(kind="search",path="out/s/search.jsonl")]
    assert a["artifacts"]==["out/a.npz"] and a["config"]=={"gain":.4} and a["finished"]
    assert a["result"]=={"pull_m":.12,"funnel":[dict(name="双手同时受力",state="fail",value=.3),dict(name="外拉 35 cm",state="not_reached")]}
    done=studio.record("一次性分析","analysis",status="finished",evidence="kinematic")
    assert A.get(done)["finished"] and A.get(done)["status"]=="finished"
    with pytest.raises(ValueError,match="method"):studio.record("没写方法")
    with pytest.raises(ValueError,match="method"):studio.record("乱写","neural-magic")
    with pytest.raises(ValueError,match="曲线"):studio.record("坏曲线","other",curves=["out/a.npz"])
    with pytest.raises(ValueError,match="state"):studio.record(attempt=aid,funnel=[dict(name="x",state="ok")])
    r=studio.search(quad,np.zeros(4),sigma=.3,samples=2,iterations=2,out="out/s",evidence=None)
    assert A.get(r["attempt"])["method"]=="policy-search" and (room/"workspace/out/s/search.jsonl").is_file()
    assert len(A.load())==3
