"""No model, shared cluster or persistent workspace in this suite."""
import hashlib
import json
from pathlib import Path
import os
import subprocess
import tempfile
import numpy as np
import pytest
from studio_session import fresh,lab_tools as L,lab_program as P,lab_physics as D
from studio_session import env as E,selection as S,gpu_remote as G,recipes,fresh_assets as A
from tests.unit.test_research_gpu import call,refused


def test_user_tool_composes_and_attributes_output():
    f=P.Program("support = min(left_load,right_load)\nscore=clip(support/20,0,1) if phase>0.5 else 0")
    assert f({"left_load":5,"right_load":12,"phase":.6})=={"support":5,"score":.25}
    assert f({"left_load":5,"right_load":12,"phase":.4})["score"]==0
    with pytest.raises(ValueError):
        P.Program("score=unknown+1")
    with pytest.raises(ValueError):
        P.Program("score = time.real")
    with pytest.raises(ValueError):
        P.Program("left_load=1")


def test_no_reuse_or_retraining_against_holdout():
    with pytest.raises(ValueError):
        L.get_job({"gpu":{"jobs":[]}},"1220-010203-abcdef")
    with pytest.raises(ValueError):
        L.config_for({},L.Lab(action="verify",config=L.Config()),{})
    with pytest.raises(ValueError):
        L.config_for({},L.Lab(action="train",config=L.Config(reward={"historical":1})),None)
    with pytest.raises(ValueError):
        L.Lab(action="train",config={"init_from":"model_5500.pt"})
    with pytest.raises(ValueError):
        L.Lab(action="train",config={"edits":[],"checkpoint":"outside"})


def test_unchanged_actor_wrong_project_or_short_run_rejected():
    req={"raw_sha":"raw","task":E.B,"kit":"scene","config":{"edits":[]},"plan":{"lineage":"new","steps":128}}
    j=dict(id="job",request=req,parent=None,action="train")
    r=dict(id="job",session="trial",request=G._digest(req),kit="scene",task=E.B,action="train",evidence="sim",
           parent=None,protocol=D.PROTOCOL,initial=E.B,native_dt=.001,actions=74,reference="raw",updates=1,
           steps=128,start=0,actor_sha="new",initial_actor="old",policy_device="cuda:0",origin="new",status="completed")
    L.check({"host_session":"trial"},j,r)
    for change in ({"actor_sha":"old"},{"session":"prior"},{"steps":64},{"initial":"handoff"},
                   {"policy_device":"cpu"},{"reference":"other"},{"origin":"resume"}):
        with pytest.raises(ValueError):
            L.check({"host_session":"trial"},j,r|change)


def test_fresh_has_only_two_complete_goals():
    assert set(t.task for t in recipes.RESEARCH_TASKS)=={E.A,E.B}
    for task in recipes.RESEARCH_TASKS:
        assert task.remote and task.iterations is None
        assert "train-base" not in fresh.guide(dict(recipe=task.key,server="host",gpu="0",gpu_seconds=100))
    assert not {"studio_archive","studio_gpu","studio_dynamics","studio_step","asset_register"} & fresh.TOOLS


def test_source_allowlist_excludes_policies_and_final_trajectories(tmp_path):
    scene=tmp_path/"scene.xml"
    scene.write_text('<mujoco><mesh file="apollo/body/foo.stl"/></mujoco>')
    assert list(A.dependencies(scene))==[Path("apollo/body/foo.stl")]
    for value in ("foo.pt","verified.npz","../raw.npy","apollo/hand/something.npz"):
        scene.write_text('<mujoco><mesh file="'+value+'"/></mujoco>')
        with pytest.raises(ValueError):list(A.dependencies(scene))
    # v2 carries them as labelled working references, never mixed into the human annotation fields.
    assert "T_task_object" not in A.FIELDS and "press_hint" not in A.FIELDS
    assert set(A.WORKING)=={"T_task_object","press_hint"}


@pytest.fixture
def lab(tmp_path,monkeypatch):
    kit=Path(os.getenv("CYBERSTUDIO_TEST_FRESH_KIT",str(tmp_path/"absent")))
    if not (kit/"kit.json").exists():pytest.skip("provide a prepared private F501 kit")
    for k in ("CYBER_ROOT","CYBER_HOME","CYBER_VAULT","CYBER_TOKEN","CYBER_ROLE","CYBER_SESSION","CYBER_TEAM",
              "CYBERSTUDIO_ROOM","CYBER_ROLES_PATH","CYBER_SKILLS_PATH","CYBER_STRICT_TOKENS","OPENBLAS_NUM_THREADS",
              *E.temporary_environment().keys()):
        monkeypatch.delenv(k,raising=False)
    monkeypatch.setattr(tempfile,"tempdir",str(tmp_path))
    from studio_session import gateway
    tools=dict(gateway.T.TOOLS)
    monkeypatch.setattr(gateway.T,"TOOLS",tools)
    monkeypatch.setattr(gateway.M,"TOOLS",tools)
    monkeypatch.setattr(G,"_ssh",lambda *a,**kw:pytest.fail("no remote calls in unit tests"))
    from studio_session import lab_transport
    monkeypatch.setattr(lab_transport,"_ssh",lambda *a,**kw:pytest.fail("no remote calls in unit tests"))
    return dict(kit=str(kit),digest=A.verify(kit)["digest"],runs=str(tmp_path/"trials"),
                server=G.validate("fixture","/training","/jobs","/python","7"))


@pytest.mark.parametrize("host,key", [("Codex","full-chair"),("Claude Code","full-ignite")])
def test_fresh_real_kit_and_team(lab,host,key):
    s=fresh.create(lab,host,key,120)
    c=fresh.client_for(s)
    audit=fresh.cohort_audit(c,s)
    assert audit["roles"]==9 and not audit["history_imported"]
    assert set(fresh.CORE[s["task"]])<=set(audit["researcher_visible"])
    assert "studio_gpu" not in [t["name"] for t in c.tool_specs()]
    refused(c,"studio_archive",section="chair")
    refused(c,"studio_gpu",action="plan")
    refused(c,"studio_lab",action="train",steps=128)
    S.approve(s["id"])
    S.update(s["id"],state="active")
    p=call(c,"studio_open",goal=s["mission"]["goal"])
    assert p["gpu"]["jobs"]==[] and p["gpu"]["imported"] is None
    frame=call(c,"studio_lab",action="sample")["frame"]
    assert frame==(1100 if s["task"]==E.B else 210)
    rule=call(c,"studio_lab",action="program",name="both",code="grasp=min(left_load,right_load)",reason="test")
    check=call(c,"studio_lab",action="test",tool_id=rule["tool_id"],signals={"left_load":12,"right_load":5})
    assert check["outputs"]=={"grasp":5}
    assert check["evidence"]=="fixture"
    refused(c,"studio_lab",action="sample",frame=0)
    assert len(call(c,"studio_lab",action="geometry")["joints"])==74
    assert not (E.home()/"t2a.zip").exists()


def test_mujoco_and_ik_are_separate(lab):
    m,t,q=D.reference(lab["kit"],E.B,[])
    x=E.sha(Path(lab["kit"])/"source.npz")
    edit=dict(first=1120,last=1130,body="L_P2",chain=["l_shoulder_fe","l_elbow_fe"],xyz_m=[.003,0,0])
    edit["chain"]=[m.actuator(i).name for i in (6,7,8,9)]
    _,_,v=D.reference(lab["kit"],E.B,[edit])
    assert np.array_equal(q[:21],v[:21]) and np.array_equal(q[30:],v[30:])
    assert not np.array_equal(q,v)
    assert E.sha(Path(lab["kit"])/"source.npz")==x
    env=D.Episode(m,t,q,L.Config(program="extra=abs(root_error)",features=["extra"]).model_dump())
    env.reset()
    assert np.array_equal(env.initial,m.key_qpos[m.key(E.B).id])
    obs,r,done,fallen=env.step(np.zeros(74))
    assert np.isfinite(obs).all() and abs(env.d.time-.02)<1e-7
    assert env.report()["task_success"] is False



def test_full_window_scan_reg_and_dispatch(lab,monkeypatch):
    from studio_session import lab_transport as T
    s=fresh.create(lab,"Codex","full-chair",300)
    S.approve(s["id"])
    s=S.update(s["id"],state="active")
    c=fresh.client_for(s)
    p=call(c,"studio_open",goal=s["mission"]["goal"])
    out=call(c,"studio_lab",action="scan",first=1100,last=1196,points=8)
    assert out["checked"]==97 and len(out["samples"])==8
    assert out["evidence"]=="kinematics"
    did=call(c,"team_delegate",project_id=p["project_id"],from_instance=p["lead_instance_id"],
             delegation=dict(role="physics-diag",objective="验证独立研究回报",why="登记与执行边界"))["delegation_id"]
    posted=[]
    monkeypatch.setattr(T,"submit",lambda cfg,request,seconds:posted.append(request))
    args=dict(action="baseline",delegation_id=did,reason="测试注册计划，不提交真实实验",seconds=60)
    receipt=call(c,"studio_lab",**args)
    assert receipt["plan_record"]["op"]=="ext.f501.open-research@0.4.0"
    assert receipt["plan_record"]["artifact"] and receipt["plan_record"]["run_id"]
    assert call(c,"studio_lab",**args)["id"]==receipt["id"]
    assert len(posted)==1 and posted[0]["parent"] is None
    assert posted[0]["device"]=="cpu" and posted[0]["gpu"] is None
    assert not any(k in str(posted[0]) for k in ("model_5500","soft2400","Flow15"))
    # The same delegation may run more jobs while the first is still in flight; each opens an attempt.
    again=call(c,"studio_lab",**(args|{"reason":"同一委派的第二个作业"}))
    assert again["id"]!=receipt["id"] and receipt["status"]==again["status"]=="running" and len(posted)==2
    from studio_session import attempts
    rows={r["job_id"]:r for r in attempts.load()}
    assert rows[receipt["id"]]["where"]=="platform-job" and rows[receipt["id"]]["method"]=="kinematic"
    assert rows[again["id"]]["status"]=="running" and rows[again["id"]]["evidence"]=="sim-server"
    # A second delegation still has runs left in the team ledger; a small network trains on the server CPU.
    mimic=call(c,"team_delegate",project_id=p["project_id"],from_instance=p["lead_instance_id"],
               delegation=dict(role="cyber-mimic",objective="小网络训练",why="并行"))["delegation_id"]
    trained=call(c,"studio_lab",action="train",delegation_id=mimic,reason="并行训练",steps=256,seconds=60)
    assert trained["status"]=="running" and posted[-1]["device"]=="cpu" and trained["method"]=="rl-neural"


def test_only_unconfirmed_reservations_may_recover(monkeypatch):
    from studio_session import lab_transport as T
    cfg=G.validate("fixture","/training","/jobs","/python","7")
    sid="studio-1220-235657-dea450"
    key="1221-000843-36bc69"
    jobs=[]
    monkeypatch.setattr(T,"_ssh",lambda *a:"UNCLAIMED")
    monkeypatch.setattr(T,"submit",lambda cfg,d,t:jobs.append((d,t)))
    with pytest.raises(ValueError):T.poll(cfg,sid,key)
    doc=dict(id=key,session=sid)
    assert T.poll(cfg,sid,key,request=doc,seconds=22)["confirmed"] and jobs==[(doc,22)]
    monkeypatch.setattr(T,"_ssh",lambda *a:"WAIT\n")
    T.poll(cfg,sid,key,request=doc,seconds=22)
    assert len(jobs)==1
    # Staged but never launched (connection lost before ``mkdir launched``): the idempotent launch is re-sent.
    monkeypatch.setattr(T,"_ssh",lambda *a:"UNLAUNCHED")
    with pytest.raises(ValueError):T.poll(cfg,sid,key)
    T.poll(cfg,sid,key,request=doc,seconds=22)
    assert len(jobs)==2



def test_mismatched_length_comparison_only_uses_measured_rows(tmp_path,monkeypatch):
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path))
    s=dict(id="1220-235657-a74f72",gpu=dict(jobs=[]))
    for i,n in enumerate([160,169]):
        key=("1220-235804-6b0aa8","1221-000843-36bc69")[i]
        loc=E.run_path(s["id"])/key
        loc.mkdir(parents=True)
        vals=np.arange(1,n+1,dtype=float)
        np.savez(loc/"replay.npz",signals=np.stack([vals*.02,vals+i],1),hz=50,names=["time","height"])
        E.write(loc/"receipt.json",dict(replay_sha=E.sha(loc/"replay.npz")))
        s["gpu"]["jobs"].append(dict(id=key,receipt_sha=E.sha(loc/"receipt.json")))
    a,b=s["gpu"]["jobs"]
    spec=L.Lab(action="inspect",job_id=b["id"],compare_job_id=a["id"],sample_times=[1.92])
    result=L.inspect_clocks(s,b,spec,{})
    assert result["common_end"]==3.2
    assert result["trace"][0]==dict(time=1.92,height=97)
    assert result["comparison"][0]==dict(time=1.92,height=96)
    with pytest.raises(ValueError):
        L.inspect_clocks(s,b,spec.model_copy(update={"sample_times":[3.28]}),{})
    (E.run_path(s["id"])/b["id"]/"replay.npz").write_bytes(b"bad")
    with pytest.raises(ValueError):
        L.inspect_clocks(s,b,spec,{})

