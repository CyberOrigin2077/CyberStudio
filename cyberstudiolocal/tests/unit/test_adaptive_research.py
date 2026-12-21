"""Exercise real project, delegation, SSH script construction and receipt validation.
SSH responses are fixtures; no training, model, network, or actual lab access."""
import hashlib
import json
import re

import pytest
from studio_session import adaptive as A, conversation as C, env as E, gateway, gpu_job as J
from studio_session import gpu_remote as G, recipes, rl_round as R, selection as S
from tests.unit.test_research_gpu import wire, configured, call, refused, report, connect


@pytest.fixture
def lab(wire,monkeypatch):
    flags={}
    calls=[]
    def ssh(cfg,script):
        if "run_t2a.py check" in script:
            return wire(cfg,script)
        key=re.search(r"/cyberstudio-(\d{4}-\d{6}-[a-f0-9]{6})",script)[1]
        rec=G._read(key,cfg)
        spec=rec["spec"]
        if "nohup" in script:
            assert "rl_round.py" in script and "spec.json" in script
            assert f"timeout --kill-after=15s {rec['max_seconds']}" in script
            if rec.get("parent"):
                assert rec["parent"] in script and rec["parent_receipt_sha256"] in script
            calls.append(key)
            return "111"
        if flags.pop("offline",False):
            raise G.ConnectionInterrupted("offline")
        if flags.pop("failed",False):
            return "DURATION 78\nFAILED 1 CUDA out of memory"
        if flags.pop("empty",False):
            return "PROGRESS"
        digest=G._digest(key)
        doc=dict(schema="T2aJob.v1",bundle=J.BUNDLE,runner_sha256=hashlib.sha256(G._package()[0]).hexdigest(),
                 environment=dict(cuda_verified=True),status="completed",task_success=None,action=rec["job"],
                 input_checkpoints={k:"a"*64 for k in J.WEIGHTS},parent_receipt_sha256=rec.get("parent_receipt_sha256"))
        if rec["job"] in J.TRAINERS:
            partial=flags.pop("partial",False)
            n=spec["start"]+500 if partial else spec["target"]
            filename=f"model_{n}.pt" if partial else "model_final.pt"
            points={filename:dict(sha256=digest,iteration=n)}
            if not partial and spec["start"]==0 and n>500:
                points["model_500.pt"]=dict(sha256=G._digest("early"),iteration=500)
            doc.update(schema=R.SCHEMA,spec=spec,driver_sha256=rec["driver_sha256"],checkpoint_file=filename,
                       status="partial" if partial else "completed",checkpoints=points,policy_updated=True,
                       checkpoint_sha256=digest,checkpoint_iteration=n,log_sha256=digest,
                       reference_sha256="a"*64,trend=[],logged_sim_steps=100000)
        else:
            doc.update(protocol=R.DEV if spec["mode"]=="probe" else J.EVAL,metrics={
                "trained":dict(checkpoint_sha256=spec["source_sha256"],n=32,completed=2,held=1,
                combined=0,combined_ids=[],index_press_while_held=0,original_success=1,initial_sha256=digest)})
        return "DURATION 120\nRECEIPT\n"+json.dumps(doc)
    monkeypatch.setattr(G,"_ssh",ssh)
    # Extend the legacy isolated manifest with the training reference.
    package=G._package()
    manifest=json.loads(package[1])
    manifest["assets"][str(J.REF)]="a"*64
    monkeypatch.setattr(G,"_package",lambda:(package[0],json.dumps(manifest).encode()))
    return flags,calls


def start(parent=None):
    sid=S.create("Codex","Apollo","CyberHand","server",recipes.BY_ID["pickup"].option,
                 G.profile(),recipe="pickup",parent=parent)["id"]
    S.approve(sid)
    return S.update(sid,state="active")


def assign(g,p,role):
    return call(g,"team_delegate",project_id=p["project_id"],from_instance=p["lead_instance_id"],
                delegation=dict(role=role,objective="测试可追溯训练",why="核对策略选择与回执"))["delegation_id"]


def test_real_gateway_rounds_recovery_fork_and_audit(lab,monkeypatch):
    flags,calls=lab
    monkeypatch.setattr(A,"fetch",lambda *a,**k:None)
    setup=start()
    turns=[]
    notes=[]
    def model(host,cmd,prompt,path,env,current):
        turns.append(prompt)
        g=connect(current["id"])
        p=call(g,"studio_status")["project"]
        jobs=p["gpu"]["jobs"]
        n=len(jobs)
        if jobs:
            last=jobs[-1]
            assert last["memory_id"] in prompt
            assert last["status"]==("failed" if n==1 else "partial" if n==2 else "completed")
            assert p["gpu"]["available_seconds"]==10800-79-(n-1)*121
            notes.append(last["memory_id"])
            call(g,"team_report",delegation_id=last["delegation"],report=report(last["memory_id"]))
        if n==6:
            did=assign(g,p,"audit")
            refused(g,"team_report",delegation_id=did,report=report(notes[2],notes[-1]),review_verdict="accept_dynamics")
            call(g,"team_report",delegation_id=did,report=report(notes[4],notes[5]),review_verdict="accept_dynamics")
            call(g,"team_report",delegation_id=p["root_delegation_id"],report=report(*notes))
            call(g,"studio_finish",project_id=p["project_id"],conclusion="仅接口测试，非实测。")
            return 0
        kwargs=dict(action="submit",reason="根据上一轮调整训练",job="train-contact",iterations=1250,
                    delegation_id=assign(g,p,"physics-eval" if n in (3,5) else "cyber-mimic"))
        if n==0:
            refused(g,"studio_gpu",**(kwargs|{"iterations":50}))
            refused(g,"studio_gpu",**(kwargs|{"seconds":10801}))
            flags.update(offline=True,empty=True,failed=True)
        elif n==1:
            flags.update(partial=True,empty=True)
            kwargs["options"]={"num_envs":1024}
        elif n==2:
            kwargs.update(parent_job_id=jobs[1]["id"],mode="resume",iterations=550)
            refused(g,"studio_gpu",**(kwargs|{"options":{"lr":.001}}))
        elif n in (3,5):
            kwargs.pop("iterations")
            kwargs.update(job="probe" if n==3 else "recheck",parent_job_id=jobs[n-1]["id"])
        else:
            kwargs.update(parent_job_id=jobs[2]["id"],mode="fork",job="train-base")
        job=call(g,"studio_gpu",**kwargs)
        assert call(g,"studio_gpu",**kwargs)["id"]==job["id"]
        if n==2:
            assert job["spec"]["target"]==1050 and job["spec"]["options"]["num_envs"]==1024
        return 0
    monkeypatch.setattr(C,"run",model)
    monkeypatch.setattr(C.time,"sleep",lambda n:None)
    assert C.research("codex",[],recipes.mission(setup),None,{},setup)==0
    p=call(connect(setup["id"]),"studio_status")["project"]
    assert len(turns)==7 and len(calls)==6
    assert p["status"]=="done" and p["gpu"]["selected"]["training"]==calls[4]
    other=start()
    g=connect(other["id"])
    p=call(g,"studio_open",goal="项目隔离")
    refused(g,"studio_gpu",action="submit",job="train-base",parent_job_id=calls[4],
            reason="不允许默认跨项目接续",iterations=700,delegation_id=assign(g,p,"cyber-mimic"))
    other=start(calls[4])
    g=connect(other["id"])
    p=call(g,"studio_open",goal="指定历史策略")
    job=call(g,"studio_gpu",action="submit",job="train-base",parent_job_id=calls[4],
             reason="从已批准的检查点继续",iterations=700,checkpoint=500,delegation_id=assign(g,p,"cyber-mimic"))
    assert job["spec"]["target"]==1200 and job["spec"]["source_sha256"]==G._digest("early")


def test_native_flags_and_checkpoint_selection(tmp_path):
    spec=dict(mode="resume",start=500,target=1705)
    args=R.command(tmp_path,tmp_path,spec,(tmp_path/"prior.pt",{}))
    assert "--checkpoint" in args and "--init-from" not in args
    assert args[args.index("--max-iterations")+1]==1705
    assert args[args.index("--num-envs")+1]==2048
    assert args[args.index("--pi-updates")+1]==4
    with pytest.raises(ValueError):
        R.options(dict(spec,options={"script":1}))



def test_real_shell_shape_and_portable_entry(tmp_path,monkeypatch):
    import subprocess
    import sys
    from pathlib import Path
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path))
    cfg=G.validate("fixture-only","/fixture/training","/fixture/jobs","/fixture/python","7")
    E.write(G._profile_path(),cfg)
    code=Path(J.__file__).read_text().partition("# END_PORTABLE_RUNNER")[0].encode()
    monkeypatch.setattr(G,"_package",lambda:(code,b"{}"))
    scripts=[]
    def parse(cfg,program):
        subprocess.run(["bash","-n"],input=program,text=True,check=True)
        scripts.append(program)
        return "111" if "nohup" in program else "PROGRESS"
    monkeypatch.setattr(G,"_ssh",parse)
    record=G.submit("train-contact",execute=True,max_seconds=8080,
                    round_spec=dict(mode="initial",start=0,target=2701,edits=[],options=R.DEFAULTS))
    assert G.collect(record["id"])["status"]=="running"
    assert len(scripts)==2
    assert "--recover" in scripts[0] and "exit.code" in scripts[1]
    (tmp_path/"run_t2a.py").write_bytes(code)
    (tmp_path/"rl_round.py").write_bytes(Path(R.__file__).read_bytes())
    out=subprocess.run([sys.executable,"-I","-B","rl_round.py","--help"],cwd=tmp_path,
                       capture_output=True,text=True,check=True)
    assert "--training-run" in out.stdout and "--recover" in out.stdout


def test_replay_has_measured_slider_and_stops_before_termination(monkeypatch,tmp_path):
    import numpy as np
    from studio_session import training_reference as T
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path))
    key,rid="1220-123456-abcdef","1220-123457-abcdee"
    d=E.home()/"exports"/key
    d.mkdir(parents=True)
    frames=np.arange(423)
    monkeypatch.setattr(T,"reference",lambda _:dict(frames=frames.tolist(),phases=["hold"]*200+["trigger"]*223))
    q=np.zeros((32,422,89))
    q[0,1,88]=.002
    q[0,2:]=np.nan
    x=np.zeros((32,422,12))
    x[0,2:,6]=1
    np.savez(d/"eval.npz",qpos=q,initial_qpos=np.zeros((32,89)),frames=frames[1:],
             contacts=x,h=np.zeros((32,422)))
    E.write(d/"eval.json",dict(first_termination=[2]+[-1]*31))
    receipt=G._file(key).with_suffix(".receipt.json")
    E.write(receipt,dict(metrics={"trained":dict(eval_npz_sha256=E.sha(d/"eval.npz"),
                   eval_json_sha256=E.sha(d/"eval.json"),combined_ids=[])}))
    j=dict(id=key,status="completed",action="probe",receipt_sha256=E.sha(receipt))
    E.write(E.run_path(rid)/"run.json",dict(gpu=dict(jobs=[j])))
    data=T.job_track(rid,key,0)
    assert data["frames"]==[0,1,2] and data["qpos"][-1][88]==.002 and data["terminated"]
    assert data["development"] and not data["combined"]
    assert len(T.job_track(rid,key,2)["qpos"])==423
    trace=A.trace(j)
    assert trace["valid_samples"][0]==2 and trace["segments"][0]["index_trigger"]==0
    assert trace["segments"][1]["entered"]==31
    (d/"eval.npz").write_bytes(b"invalid")
    with pytest.raises(ValueError):
        T.job_track(rid,key)



def test_portable_arguments_keep_native_modes_and_eval():
    from types import SimpleNamespace
    from pathlib import Path
    root=Path("material")
    assert R.prior_model(SimpleNamespace(training_run=None,action="eval"),{"mode":"eval"}) is None
    assert R.prior_model(SimpleNamespace(training_run=None,action="train-contact"),{"mode":"initial"}) is None
    with pytest.raises(ValueError):
        R.prior_model(SimpleNamespace(training_run=None,action="recheck"),{"mode":"recheck"})
    cfg=dict(mode="fork",start=0,target=810,options={"save_interval":240})
    args=R.command(root,Path("trial"),cfg,(Path("parent.pt"),{}))
    assert args[:2]==["--init-from",Path("parent.pt")]
    assert args[args.index("--save-interval")+1]==240
    assert args[args.index("--max-iterations")+1]==810


def test_probe_cannot_be_promoted_to_final_and_invalid_results_do_not_unlock(lab,monkeypatch):
    flags,launched=lab
    g=connect(start()["id"])
    p=call(g,"studio_open",goal="复验必须绑定实际检查点")
    fit=call(g,"studio_gpu",action="submit",job="train-base",iterations=1480,
             delegation_id=assign(g,p,"cyber-mimic"),reason="创建测试检查点")
    transport=G._ssh
    def corrupt(cfg,script):
        text=transport(cfg,script)
        if "RECEIPT" in text:
            before,data=text.split("\nRECEIPT\n",1)
            payload=json.loads(data)
            payload["spec"]["target"]=515
            return before+"\nRECEIPT\n"+json.dumps(payload)
        return text
    monkeypatch.setattr(G,"_ssh",corrupt)
    pending=call(g,"studio_gpu",action="poll",job_id=fit["id"])
    assert pending["status"]=="interrupted" and not pending["retryable"] and "memory_id" not in pending
    refused(g,"studio_gpu",action="submit",job="train-base",iterations=1480,
            delegation_id=fit["delegation"],reason="冲突的启动请求")
    assert len(launched)==1
    monkeypatch.setattr(G,"_ssh",transport)
    valid=call(g,"studio_gpu",action="poll",job_id=fit["id"])
    call(g,"team_report",delegation_id=fit["delegation"],report=report(valid["memory_id"]))
    probe=call(g,"studio_gpu",action="submit",job="probe",parent_job_id=fit["id"],
               delegation_id=assign(g,p,"physics-eval"),reason="仅供开发测试")
    result=call(g,"studio_gpu",action="poll",job_id=probe["id"])
    refused(g,"team_report",delegation_id=assign(g,p,"audit"),
            report=report(valid["memory_id"],result["memory_id"]),review_verdict="accept_dynamics")

