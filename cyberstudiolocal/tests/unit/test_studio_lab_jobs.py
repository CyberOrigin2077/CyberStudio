"""Platform jobs for fresh F501 research: no method limits, idle-GPU choice, training curves, attempt records
and formal verification of frozen controllers. No server, model or kit needed; remote calls are stubbed."""
import hashlib
import json
import subprocess
from types import SimpleNamespace
import numpy as np
import pytest
from studio_session import lab_tools as L, lab_transport as T, lab_worker as K, attempts as A
from studio_session import env as E, gpu_remote as G, work as W

SID="studio-1221-000000-abcdef"
RID="1221-000000-aaaaaa"


# ---------- GPU choice on the server ----------

def smi(cards,apps=()):
    def query(cmd):
        if "--query-gpu=index,memory.used,utilization.gpu" in cmd:
            return "\n".join(f"{i}, {m}, {u}" for i,m,u in cards)
        idx=next(x.split("=")[1] for x in cmd if x.startswith("--id="))
        return "123\n" if idx in apps else ""
    return query


def test_gpu_preferred_if_idle_else_any_idle_card(tmp_path):
    idx,guard,notes=K.choose_gpu("3",0,tmp_path,smi([("0",1,0),("3",1,0)]))
    assert idx=="3" and not notes
    guard.close()
    idx,guard,notes=K.choose_gpu("3",0,tmp_path,smi([("0",1,0),("3",9000,80)]))
    assert idx=="0" and "首选卡 3 不空闲" in notes[0] and "9000 MiB" in notes[1]
    # Our own running job holds card 0: the next one takes card 5.
    idx2,guard2,_=K.choose_gpu("auto",0,tmp_path,smi([("0",1,0),("5",1,0)]))
    assert idx2=="5"
    guard.close(),guard2.close()
    idx,guard,_=K.choose_gpu("auto",0,tmp_path,smi([("0",1,0),("1",1,0)],apps=("0",)))
    assert idx=="1"
    guard.close()


def test_gpu_all_busy_queues_then_explains(tmp_path):
    now=[0.]
    logs=[]
    def sleep(t):now[0]+=t
    with pytest.raises(RuntimeError) as err:
        K.choose_gpu("2",60,tmp_path,smi([("0",5000,50),("2",300,0)]),sleep=sleep,clock=lambda:now[0],log=logs.append)
    assert "没有空闲的 GPU" in str(err.value) and "已排队 60 秒" in str(err.value) and "卡 2 显存 300 MiB" in str(err.value)
    assert logs and logs[0]["waiting_gpu"] and now[0]==60
    with pytest.raises(RuntimeError,match="未启动"):
        K.choose_gpu("auto",0,tmp_path,smi([("0",5000,50)]))


# ---------- training curve ----------

def test_curve_counts_episodes_falls_terms_and_losses(tmp_path):
    clock=iter(range(100)).__next__
    c=K.Curve({"balance":1,"effort":-.01},tmp_path/"train_log.jsonl",clock=lambda:float(clock()))
    assert not c.flush(0,{})
    for _ in range(4):c.add({"balance":.5,"effort":-.02})
    c.step([False],[{}])
    c.step([True],[{"episode":{"r":3.,"l":176},"TimeLimit.truncated":False}])
    c.step([True],[{"episode":{"r":5.,"l":491},"TimeLimit.truncated":True}])
    c.close(256)
    assert c.flush(40,{"train/value_loss":.5,"train/approx_kl":float("nan"),"time/fps":9})
    row=json.loads((tmp_path/"train_log.jsonl").read_text().splitlines()[0])
    assert row["episodes"]==row["episodes_total"]==2 and row["ep_return"]==4 and row["ep_len"]==333.5
    assert row["fall_rate"]==.5 and row["reward_terms"]=={"balance":.5,"effort":-.02}
    assert row["losses"]=={"value_loss":.5} and row["updates"]==40 and row["steps"]==256
    c.close(512)
    c.flush(80,{})
    second=json.loads((tmp_path/"train_log.jsonl").read_text().splitlines()[1])
    assert second["episodes"]==0 and second["ep_return"] is None and second["fall_rate"] is None and second["episodes_total"]==2
    assert c.rows==2 and c.total==2


# ---------- transport ----------

def test_ssh_reuses_connection_and_retries_connection_failures(monkeypatch):
    calls=[]
    def run(cmd,**kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=255 if len(calls)<3 else 0,stdout="ok\n",stderr="reset")
    monkeypatch.setattr(subprocess,"run",run)
    monkeypatch.setattr(T.time,"sleep",lambda s:None)
    assert T._ssh({"host":"fixture"},"true")=="ok"
    assert len(calls)==3
    assert "ControlMaster=auto" in calls[0] and "ControlPath=none" not in calls[0]
    calls.clear()
    monkeypatch.setattr(subprocess,"run",lambda cmd,**kw:calls.append(1) or SimpleNamespace(returncode=1,stdout="",stderr="bad"))
    with pytest.raises(ValueError):T._ssh({"host":"fixture"},"false")
    assert len(calls)==1


def test_poll_charges_without_gpu_queue_and_train_log_prefix(monkeypatch,tmp_path):
    cfg=G.validate("fixture","/training","/jobs","/python","7")
    rec=dict(id=RID,session=SID,status="completed",action="train")
    monkeypatch.setattr(T,"_ssh",lambda *a,**k:"EXIT 0 99 40\n"+json.dumps(rec))
    out=T.poll(cfg,SID,RID)
    assert out["seconds"]==60 and out["queued_seconds"]==40 and out["status"]=="completed"
    monkeypatch.setattr(T,"_ssh",lambda *a,**k:'WAIT\n{"waiting_gpu": true}')
    assert T.poll(cfg,SID,RID)["waiting_gpu"]
    rows=b'{"a":1}\n{"a":2}\n'
    assert T.prefix_lines(rows+b'{"a":3}\n{"a"',2)==rows
    with pytest.raises(ValueError):T.prefix_lines(rows,3)
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path))
    def cat(cfg,path,out):out.write_bytes(rows+b'{"late":1}\n')
    monkeypatch.setattr(T,"_cat",cat)
    receipt=dict(action="train",train_log_rows=2,train_log_sha=hashlib.sha256(rows).hexdigest())
    T.fetch(cfg,SID,RID,receipt,tmp_path/"job")
    assert (tmp_path/"job"/"train_log.jsonl").read_bytes()==rows


def test_launch_is_idempotent_and_ships_parameter_files():
    cfg=G.validate("fixture","/training","/jobs/w","/python","7")
    doc=dict(id=RID,session=SID,kit="ab"*32,gpu=dict(prefer="7",wait=120))
    files={"job.json":b"{}","experiments/servo.py":b"x=1","experiments/gains.json":b"{}"}
    s=T.launch_script(cfg,doc,600,files)
    assert "mktemp -d" in s and "mv -T" in s and "mkdir launched" in s and "timeout --kill-after=10s 720 " in s
    assert "experiments/gains.json" in s and s.rstrip().endswith("fi")
    assert T.safe_file("gains.json") and T.safe_file("servo.py") and not T.safe_file("../x.json") and not T.safe_file("w.pt")


# ---------- platform records and formal verification ----------

def funnel(*states):
    return dict(funnel=[dict(name=n,state=s) for n,s in zip(("window","grasp","pull"),states)],
                first_failure=next((n for n,s in zip(("window","grasp","pull"),states) if s!="pass"),None),
                task_success=all(s=="pass" for s in states) or (False if "fail" in states else None),
                complete_window=states[0]=="pass",fallen=False,seconds=9.3,last_frame=1380)


def test_funnel_combines_strictly_and_reads_legacy_reports():
    out=L.combine([funnel("pass","pass","pass"),funnel("pass","fail","not_reached"),funnel("pass","pass","unknown")])
    assert [x["state"] for x in out["funnel"]]==["pass","fail","not_reached"]
    assert out["first_failure"]=="grasp" and out["first_unpassed"]=="grasp" and out["task_success"] is False
    assert out["passed"]==1 and out["of"]==3 and out["per_episode"]==[None,"grasp","pull"] and out["first_failure_episodes"]==1
    # Earliest failed event as the criteria report it, even when an earlier stage was never reached.
    fell=dict(funnel=[dict(event="chair_moved",state="not_reached"),dict(event="no_fall",state="fail")],first_failure="no_fall",task_success=False)
    both=L.combine([fell,fell])
    assert both["first_failure"]=="no_fall" and both["first_failure_episodes"]==2 and both["first_unpassed"]=="chair_moved"
    legacy=L.combine([dict(complete_window=False,task_success=False),dict(complete_window=True,task_success=None)])
    assert legacy["source"]=="legacy" and legacy["funnel"][0]=={"name":"complete_window","state":"fail","passed":1,"of":2}
    assert L.combine([funnel("pass","pass","pass")])["task_success"] is True


def test_devices_targets_and_methods():
    small=L.Config().model_dump(mode="json")
    assert L.device_of(small,418)=="cpu" and L.device_of(small|{"device":"cuda"},418)=="cuda"
    assert L.device_of(small|{"hidden":[1024,1024]},418)=="cuda"
    ctrl=dict(action="baseline",status="completed",id=RID,request=dict(config=small|{"python_controller":"servo.py"},controller_files={"servo.py":"x"}))
    assert L.target_of(ctrl)["kind"]=="controller" and L.method_of("verify",ctrl["request"]["config"],L.target_of(ctrl))=="feedback-controller"
    gait=dict(ctrl,request=dict(config=small|{"gait":{"mode":"walk"}}))
    assert L.target_of(gait)["kind"]=="gait"
    plain=dict(ctrl,request=dict(config=small))
    assert L.target_of(plain)["kind"]=="reference" and L.method_of("baseline",small)=="kinematic"
    pol=dict(action="train",status="partial",id=RID,policy_sha="p",request=dict(config=small))
    assert L.target_of(pol)=={"kind":"policy","parent":RID,"sha256":"p"} and L.method_of("train",small)=="rl-neural"
    with pytest.raises(ValueError):L.target_of(dict(ctrl,status="failed"))
    with pytest.raises(ValueError):L.target_of(dict(ctrl,action="verify"))


def test_cpu_training_and_frozen_controller_verification_receipts():
    conf=L.Config(python_controller="servo.py").model_dump(mode="json")
    parent=dict(id="1221-000000-111111",action="baseline",status="completed",reference="ref",controller_image="img",
                request=dict(config=conf,controller_files={"servo.py":"c","gains.json":"g"}))
    target=L.target_of(parent)
    seeds=L.draw_seeds()
    req=dict(raw_sha="ref",task=E.B,kit="kit",config=conf,controller_files=parent["request"]["controller_files"],
             plan=dict(lineage="reload",steps=None),device="cpu",target=target,holdout=dict(seeds=seeds,jitter_rad=K.JITTER))
    j=dict(id="1221-000000-222222",action="verify",parent=parent["id"],request=req)
    s=dict(host_session="trial",gpu=dict(jobs=[parent,j]))
    rec=dict(id=j["id"],session="trial",request=G._digest(req),kit="kit",task=E.B,action="verify",evidence="sim",
             parent=parent["id"],protocol=L.P.PROTOCOL,initial=E.B,native_dt=.001,actions=74,reference="ref",
             controller_files=req["controller_files"],controller_image="img",config_sha=G._digest(conf),
             protocol_kind="verify",conditions=[funnel("pass","pass","pass")]*5,nominal=funnel("pass","pass","pass"),jitter_rad=.003,
             seeds=seeds)
    L.check(s,j,rec)
    for change in ({"conditions":rec["conditions"][:3]},{"nominal":None},{"controller_image":"other"},{"config_sha":"x"},
                   {"jitter_rad":0.},{"reference":"other"},{"seeds":[631,632,633,634,635]},{"seeds":None}):
        with pytest.raises(ValueError):L.check(s,j,rec|change)
    parent["request"]["config"]=conf|{"action_scale":.2}
    with pytest.raises(ValueError):L.check(s,j,rec)
    # A small network trained on CPU is a real update when CPU was requested; a mismatch is not.
    treq=dict(raw_sha="raw",task=E.B,kit="scene",config={"edits":[]},plan={"lineage":"new","steps":128},device="cpu")
    t=dict(id="job",request=treq,parent=None,action="train")
    r=dict(id="job",session="trial",request=G._digest(treq),kit="scene",task=E.B,action="train",evidence="sim",
           parent=None,protocol=L.P.PROTOCOL,initial=E.B,native_dt=.001,actions=74,reference="raw",updates=1,
           steps=128,start=0,actor_sha="new",initial_actor="old",policy_device="cpu",origin="new",status="completed")
    L.check({"host_session":"trial"},t,r)
    with pytest.raises(ValueError):L.check({"host_session":"trial"},t,r|{"policy_device":"cuda:0"})


def test_delegation_has_no_experiment_count():
    s=dict(root=dict(instance_id="lead"),gpu=dict(jobs=[],budget=dict(seconds=100)),reports={},delegations={})
    svc=SimpleNamespace(team_role=lambda r:{"doc":{"permissions":{"may":["run.cpu"]}}})
    doc=dict(role="cyber-mimic",budget=dict(runs=1))
    L.delegate(svc,s,doc,"lead")
    assert doc["budget"]["runs"]>=L.RUNS_PER_DELEGATION and "run.gpu" in doc["permissions"]["may"]


@pytest.fixture
def room(tmp_path,monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path))
    kit=tmp_path/"kit"
    kit.mkdir()
    E.write(kit/"kit.json",dict(digest="d"*64))
    cfg=G.validate("fixture","/training","/jobs","/python","7")
    setup=dict(id=SID,task=E.B,kit="d"*64,profile_digest=G._digest(cfg),contract=False)
    s=dict(id=RID,host_session=SID,project_id="proj-x",started=0,events=[],status="running",reports={},delegations={},
           gpu=dict(jobs=[],budget=dict(seconds=3600),available_seconds=3600))
    posted=[]
    monkeypatch.setattr(G,"profile",lambda:cfg)
    monkeypatch.setattr(E,"package",lambda:kit)
    monkeypatch.setattr(W,"can_run",lambda svc,s,did,perm:dict(role={"dlg-a":"physics-diag","dlg-e":"physics-eval","dlg-m":"cyber-mimic"}[did],budget=dict(gpu_hours=1)))
    monkeypatch.setattr(L.P,"reference",lambda kit,task,edits:(None,{},np.zeros((3,81))))
    monkeypatch.setattr(L.P,"Episode",lambda m,t,q,c:SimpleNamespace(observation=lambda:np.zeros(418)))
    monkeypatch.setattr(T,"submit",lambda cfg,req,seconds:posted.append((req,seconds)))
    exp=tmp_path/"workspace"/SID/"experiments"
    exp.mkdir(parents=True)
    (exp/"servo.py").write_text("import json\ndef control(ctx):\n return {}\n")
    (exp/"gains.json").write_text('{"k": 2}')
    return SimpleNamespace(s=s,setup=setup,posted=posted,exp=exp,path=tmp_path)


def finish_job(room,j,**receipt):
    j.update(status="completed",reference="ref",controller_image=None,**receipt)
    folder=E.run_path(room.s["id"])/j["id"]
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"replay.npz").write_bytes(b"x")


def test_concurrent_jobs_records_and_controller_verify(room):
    lab=lambda **k:L.Lab(**k)
    one=L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-a",reason="零残差",seconds=60,
                 step="S4",segment="椅",phenomenon="零残差先看能不能站住"))
    two=L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-a",reason="带控制器",seconds=60,
                 config=L.Config(python_controller="servo.py")))
    assert one["status"]==two["status"]=="running" and len(room.posted)==2
    req=room.posted[1][0]
    assert req["controller_files"]["gains.json"]==hashlib.sha256(b'{"k": 2}').hexdigest() and req["device"]=="cpu"
    big=L.submit(None,room.s,room.setup,lab(action="train",delegation_id="dlg-m",reason="大网络",steps=512,seconds=600,gpu="auto",
                 config=L.Config(hidden=[1024,1024])))
    assert room.posted[2][0]["device"]=="cuda" and room.posted[2][0]["gpu"]=={"prefer":"auto","wait":300}
    with pytest.raises(ValueError,match="CPU"):
        L.submit(None,room.s,room.setup,lab(action="train",delegation_id="dlg-m",reason="小网络",steps=512,seconds=60,gpu="3"))
    rows={r["job_id"]:r for r in A.load()}
    assert rows[one["id"]]["method"]=="kinematic" and rows[two["id"]]["method"]=="feedback-controller"
    assert (rows[one["id"]]["step"],rows[one["id"]]["segment"])==("S4","椅") and "step" not in rows[two["id"]]
    long=L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-a",reason="长标记",seconds=60,step="第四步：参考的物理检查"))
    assert "step" not in A.get(long["attempt"]) and "没写进记录" in long["route_notes"][0]
    assert rows[big["id"]]["method"]=="rl-neural" and rows[two["id"]]["scripts"]["gains.json"]
    # The workspace changes after the baseline; verify re-runs the frozen snapshot, not the new files.
    (room.exp/"gains.json").write_text('{"k": 9}')
    with pytest.raises(ValueError,match="parent"):
        L.submit(None,room.s,room.setup,lab(action="verify",delegation_id="dlg-e",reason="正式",seconds=60))
    jobs={j["id"]:j for j in room.s["gpu"]["jobs"]}
    finish_job(room,jobs[two["id"]])
    v=L.submit(None,room.s,room.setup,lab(action="verify",delegation_id="dlg-e",reason="正式复验控制器",parent=two["id"],seconds=60))
    vreq=room.posted[-1][0]
    assert vreq["target"]["kind"]=="controller" and vreq["controller_files"]==req["controller_files"]
    assert (E.home()/"code"/v["id"]/"gains.json").read_text()=='{"k": 2}'
    assert vreq["parent_sha"] is None and vreq["plan"]["lineage"]=="reload" and vreq["device"]=="cpu"
    # Completion writes result, curves, artifacts and the formal verdict into the attempt record.
    j=jobs[v["id"]]=room.s["gpu"]["jobs"][-1]
    receipt=dict(conditions=[funnel("pass","fail","not_reached")]+[funnel("pass","pass","pass")]*4,
                 nominal=funnel("pass","pass","pass"),replay_sha="r",action="verify")
    finish_job(room,j,**receipt)
    j.update(seconds=30,exit=0)
    L.close_attempt(room.s,j,receipt)
    att=A.get(j["attempt"])
    assert att["status"]=="finished" and att["result"]["first_failure"]=="grasp" and att["result"]["passed"]==4
    assert att["result"]["nominal"]["task_success"] is True and att["method"]=="feedback-controller"
    assert "正式复验" in att["verdict"] and "通过 4/5" in att["verdict"] and "最早失败 grasp（1/5 回合）" in att["verdict"]
    assert "无扰动回合单独报告：通过" in att["verdict"]
    assert {"kind":"episode","path":f"sessions/{RID}/{j['id']}/replay.npz"} in att["curves"]
    # Selection, audit and finish accept a frozen controller as the formal object.
    for x,mem in ((jobs[two["id"]],"mem-1"),(j,"mem-2")):x["memory_id"]=mem
    assert [r["id"] for r in L.selected(room.s)]==[two["id"],v["id"]]
    L.report(room.s,"dlg-z",{"memory":["mem-1","mem-2"]},"accept_dynamics")
    with pytest.raises(ValueError):L.report(room.s,"dlg-z",{"memory":["mem-2"]},"accept_dynamics")


def test_agent_records_own_attempts(room):
    W.save(room.s)
    (room.exp.parent/"out").mkdir()
    (room.exp.parent/"out"/"r1.npz").write_bytes(b"np")
    a=L.Lab(action="record",reason="本机步点网格",attempt=dict(where="local",method="policy-search",title="步点网格",
            evidence="sim-local",curves=[dict(kind="search",path="out/r1.npz")],artifacts=["out/missing.npz"]))
    out=L.record(room.s,room.setup,a)
    att=A.get(out["attempt_id"])
    assert att["curves"][0]["checked"] and att["curves"][0]["sha256"]==hashlib.sha256(b"np").hexdigest()
    assert att["artifacts"][0]=={"path":"out/missing.npz","checked":False} and att["reason"]=="本机步点网格"
    L.record(room.s,room.setup,L.Lab(action="record",attempt_id=out["attempt_id"],attempt=dict(status="finished",
             result=dict(funnel=[dict(name="pull",state="fail")],first_failure="pull"))))
    assert A.get(out["attempt_id"])["status"]=="finished"
    for bad in (dict(where="platform-job",method="other"),dict(where="local",method="other",verdict="通过"),
                dict(where="local",method="other",evidence="sim-server"),dict(where="local",method="magic"),dict(where="local")):
        with pytest.raises(ValueError):L.record(room.s,room.setup,L.Lab(action="record",attempt=bad))
    pid=A.start(where="platform-job",method="rl-neural",job_id=RID)
    with pytest.raises(ValueError,match="平台"):
        L.record(room.s,room.setup,L.Lab(action="record",attempt_id=pid,attempt=dict(status="finished")))


# ---------- one server-time ledger with ./remote ----------

def test_platform_jobs_and_remote_runs_share_one_ledger(room,monkeypatch):
    from studio_session import lab_remote as R
    taken=[]
    real=R.booking
    monkeypatch.setattr(R,"booking",lambda sid:taken.append(sid) or real(sid))
    cap={"dlg-c":.5}
    monkeypatch.setattr(W,"can_run",lambda svc,s,did,perm:dict(role="physics-diag" if did in ("dlg-a","dlg-c") else "cyber-mimic",
                                                                  budget=dict(gpu_hours=cap.get(did,0))))
    lab=lambda **k:L.Lab(**k)
    # A ./remote run holds its --hours while it runs; an unspecified train then reserves what is left.
    E.write(E.home()/"remote"/SID/"runs"/"r01.json",dict(name="r01",status="running",reserved_s=1800,attempt="att-x"))
    one=L.submit(None,room.s,room.setup,lab(action="train",delegation_id="dlg-m",reason="默认预留",steps=512))
    assert room.posted[-1][1]==one["reserved_seconds"]==1800 and room.s["gpu"]["available_seconds"]==0 and taken==[SID]
    with pytest.raises(ValueError,match="research-lab extend "+SID):
        L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-a",reason="没时间了",seconds=60))
    # The user's terminal extension is in the same account. Unspecified train reserves at most an hour; more is asked for.
    R.extend(SID,10800)
    assert L.ledger(room.s)=={"authorized_s":14400,"granted_s":3600,"extended_s":10800,"platform_s":1800,"remote_s":1800,"remaining_s":10800}
    hour=L.submit(None,room.s,room.setup,lab(action="train",delegation_id="dlg-m",reason="默认最多一小时",steps=512))
    long=L.submit(None,room.s,room.setup,lab(action="train",delegation_id="dlg-m",reason="显式加长",steps=512,seconds=5400))
    rest=L.submit(None,room.s,room.setup,lab(action="train",delegation_id="dlg-m",reason="默认取剩余",steps=512))
    assert [x["reserved_seconds"] for x in (hour,long,rest)]==[3600,5400,1800] and L.ledger(room.s)["remaining_s"]==0
    # Both sides settle at actual time: the ./remote run used 10 minutes, the first train job 100 s.
    E.write(E.home()/"remote"/SID/"runs"/"r01.json",dict(name="r01",status="finished",reserved_s=1800,wall_s=600,attempt="att-x"))
    monkeypatch.setattr(T,"poll",lambda cfg,sid,key,**kw:dict(status="failed",exit=1,seconds=100,queued_seconds=7,error="boom"))
    svc=SimpleNamespace(memory_add=lambda *a,**k:{"item_id":"mem-1"})
    L.poll(svc,room.s,room.setup,one["id"])
    assert room.s["gpu"]["available_seconds"]==L.ledger(room.s)["remaining_s"]==14400-100-3600-5400-1800-600
    att=A.get(next(j for j in room.s["gpu"]["jobs"] if j["id"]==one["id"])["attempt"])
    assert att["status"]=="failed" and att["cost"]["server_seconds"]==100 and att["cost"]["reserved_seconds"]==1800
    # A delegation's own gpu_hours caps the sum of its jobs, not each job.
    L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-c",reason="上限内",seconds=1200))
    with pytest.raises(ValueError,match="上限还剩 600 秒"):
        L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-c",reason="超出委派上限",seconds=1200))
    assert "server_time" in L.catalog(room.s) and L.catalog(room.s)["available_seconds"]==L.ledger(room.s)["remaining_s"]


# ---------- formal verify: fresh seeds every time, every verify listed ----------

def test_verify_draws_new_seeds_and_every_verify_is_listed(room,monkeypatch):
    lab=lambda **k:L.Lab(**k)
    base=L.submit(None,room.s,room.setup,lab(action="baseline",delegation_id="dlg-a",reason="控制器",seconds=60,
                  config=L.Config(python_controller="servo.py")))
    jobs={j["id"]:j for j in room.s["gpu"]["jobs"]}
    finish_job(room,jobs[base["id"]])
    with pytest.raises(Exception):lab(action="verify",delegation_id="dlg-e",reason="自选种子",parent=base["id"],seeds=[1,2,3,4,5])
    ask=dict(action="verify",delegation_id="dlg-e",parent=base["id"],seconds=60)
    first=L.submit(None,room.s,room.setup,lab(reason="第一次",**ask))
    a=room.posted[-1][0]["holdout"]
    second=L.submit(None,room.s,room.setup,lab(reason="第二次",**ask))
    b=room.posted[-1][0]["holdout"]
    for h in (a,b):
        assert len(h["seeds"])==K.VERIFY_EPISODES==len(set(h["seeds"])) and h["jitter_rad"]==K.JITTER
        assert all(type(x) is int and K.VERIFY_SEED_MIN<=x<2**31 for x in h["seeds"])
    assert a["seeds"]!=b["seeds"]
    # The same request again is the same job; the worker runs exactly the drawn seeds and nothing else.
    assert L.submit(None,room.s,room.setup,lab(reason="第一次",**ask))["id"]==first["id"] and len(room.posted)==3
    assert K.holdout_seeds(dict(action="verify",holdout=a))==tuple(a["seeds"])
    for bad in (None,dict(seeds=a["seeds"][:4],jitter_rad=K.JITTER),dict(seeds=[1,2,3,4,5],jitter_rad=K.JITTER),
                dict(seeds=a["seeds"],jitter_rad=0.),dict(seeds=[a["seeds"][0]]*5,jitter_rad=K.JITTER)):
        with pytest.raises(ValueError,match="种子"):K.holdout_seeds(dict(action="verify",holdout=bad))
    probe=L.submit(None,room.s,room.setup,lab(action="probe",delegation_id="dlg-e",reason="开发",parent=base["id"],seconds=60))
    assert "holdout" not in room.posted[-1][0] and K.holdout_seeds(room.posted[-1][0])==K.PROBE_SEEDS
    rows={r["job_id"]:r for r in A.load()}
    assert rows[second["id"]]["seeds"]=={"perturbed":b["seeds"],"jitter_rad":K.JITTER,"nominal":0,"drawn_by":"platform"}
    assert "第 2 次正式复验" in rows[second["id"]]["title"] and rows[probe["id"]]["seeds"]["perturbed"]==list(K.PROBE_SEEDS)
    # The verdict names the drawn seeds and which verify of the project it is.
    j1,j2=(next(j for j in room.s["gpu"]["jobs"] if j["id"]==x["id"]) for x in (first,second))
    receipt=dict(conditions=[funnel("pass","pass","pass")]*5,nominal=funnel("pass","fail","not_reached"),seeds=a["seeds"],
                 replay_sha="r",action="verify")
    finish_job(room,j1,**receipt)
    j1.update(seconds=30,exit=0)
    L.close_attempt(room.s,j1,receipt)
    v=A.get(j1["attempt"])["verdict"]
    assert v.startswith("本项目第 1 次正式复验") and "平台为本次新抽的 5 个扰动回合" in v and str(a["seeds"][3]) in v
    assert "通过 5/5" in v and "无扰动回合单独报告：未通过" in v
    j2.update(status="failed",error="服务器断开",seconds=12)
    listed=L.formal(room.s)
    assert [(r["n"],r["id"],r["passed"],r["of"],r["nominal"]) for r in listed]==[(1,first["id"],5,5,False),(2,second["id"],None,None,None)]
    assert "没有回执" in L.formal_line(listed[1]) and str(b["seeds"][0]) in L.formal_line(listed[1])
    # The conclusion lists every formal verify, the failed one too, not only the one chosen.
    for x,mem in ((jobs[base["id"]],"mem-1"),(j1,"mem-2"),(j2,"mem-3")):x["memory_id"]=mem
    next(j for j in room.s["gpu"]["jobs"] if j["id"]==probe["id"]).update(status="completed")
    room.s.update(root=dict(delegation_id="dlg-root",instance_id="lead"),decisions={},reports={
        "r0":dict(delegation_id="dlg-root",status="done",role="lead",memory=[]),
        "r1":dict(delegation_id="dlg-a",status="done",role="physics-diag",memory=["mem-1"]),
        "r2":dict(delegation_id="dlg-e",status="done",role="physics-eval",memory=["mem-2","mem-3"]),
        "r3":dict(delegation_id="dlg-z",status="done",role="audit",memory=["mem-1","mem-2"],review_verdict="accept_dynamics")})
    notes=[]
    monkeypatch.setattr(W,"status",lambda s:s)
    svc=SimpleNamespace(memory_add=lambda kind,title,body,project_id:notes.append(body) or {"item_id":"mem-9"})
    out=L.finish(svc,room.s,SimpleNamespace(inspection_run=first["id"],training_run=None,conclusion="接口测试"))
    assert "共做了 2 次正式复验，全部列出" in notes[0] and first["id"]+"（结案所选）" in notes[0] and second["id"] in notes[0]
    assert str(b["seeds"][0]) in notes[0] and out["selected"]["formal_verifications"]==2 and len(out["gpu"]["formal"])==2
