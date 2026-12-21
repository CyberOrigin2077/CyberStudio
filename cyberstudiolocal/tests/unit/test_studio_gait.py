"""Native host handoff, locomotion primitives and source-only replay tests."""
from pathlib import Path
import json
import os
import subprocess
import sys
import numpy as np
import pytest
from studio_session import conversation,launcher,lab_gait as gait,lab_physics as P,lab_program as expr
from studio_session import lab_tools as L,lab_workspace as ws,env as E,fresh as F
from research_team.provider import lessons


def test_native_clients_keep_native_tools_and_settings():
    for host in ("codex","claude-code"):
        cmd=conversation._command(host,["app"],{"scope":"gpu","fresh":True})
        assert not {"--strict-mcp-config","--tools","--sandbox","--no-session-persistence",
                    "--ephemeral","features.shell_tool=false","features.memories=false","--dangerously-skip-permissions",
                    "--dangerously-bypass-approvals-and-sandbox"}&set(cmd)
    guide=F.guide(dict(recipe="full-chair",server="fixture",gpu="7",gpu_seconds=10800))
    assert "10800" in guide and "原生" in guide and "RESEARCH.md" in guide
    assert "禁止使用 shell" not in guide and "只用 cyberstudio MCP" not in guide


def test_gait_method_coverage_and_no_route_answers():
    docs={r["lesson_id"]:r for r in lessons() if r["source"]["experiment"]=="f501-apollo-locomotion"}
    assert set(docs)=={"locomotion-"+n for n in ("stance","transfer","search","handoff")}
    for k,doc in docs.items():
        assert k in F.CORE[E.B] and "locomotion" in doc["tags"] and "02_chair" in doc["applies_to"]["tasks"]
        assert doc["source"]["evidence"] and doc["checks"] and doc["counterexamples"]
        assert "param" not in doc and "weights" not in doc


def test_step_schedule_transfers_before_swing_and_does_not_teleport():
    start=np.array([[0.,.1,.01,3.12],[0.,-.1,.01,0.]])
    steps=[dict(foot="L",x=.17,y=.1,yaw=-3.11),dict(foot="R",x=.18,y=-.1,yaw=.2)]
    s=gait.schedule(start,steps)
    f=s["feet"]
    assert np.allclose(f[0],start)
    assert np.allclose(f[-1,:,:2],[[.17,.1],[.18,-.1]])
    assert abs(f[-1,0,3]-f[0,0,3])<.1
    for i,load in ((0,0),(1,1)):
        mask=s["move"]==i
        assert np.allclose(s["left"][mask],load)
        assert np.max(f[mask,i,2])>.057
        assert np.max(abs(f[mask,1-i,2]-.01))<1e-9
    assert s["left"][-1]==.5 and np.max(np.abs(np.diff(f,axis=0)))<.008
    seq=list(gait.variations(steps,0,4,keep_end=1))
    assert len(seq)==4 and all(k[-1]==steps[-1] and k[0]!=steps[0] for k in seq)


def test_full_python_controller_and_checkpoint_snapshot(tmp_path,monkeypatch):
    from studio_session.lab_pyctrl import Local
    from types import SimpleNamespace
    sid="studio-1221-000000-abcdef"
    monkeypatch.setenv("CYBERSTUDIO_ROOM",str(tmp_path))
    p=ws.area(sid)/"experiments"
    p.mkdir(parents=True)
    f=p/"servo.py"
    f.write_text("import numpy as np\nstate=[]\ndef control(ctx):\n state.append(ctx['target'][0])\n return {'a': np.mean(state)}\n")
    engine=Local(f,["a","b"])
    d=SimpleNamespace(qpos=np.ones(1),qvel=np.zeros(1),time=0.)
    assert engine.offset(d,{},np.ones(1),np.zeros(1)).tolist()==[1.,0.]
    assert engine.offset(d,{},np.zeros(1),np.zeros(1)).tolist()==[.5,0.]
    parent="1221-000000-111111"
    dig=ws.snapshot(sid,parent,"servo.py")
    f.write_text("def control(ctx): return {}")
    assert ws.snapshot(sid,"1221-000000-222222","servo.py",parent)==dig
    assert ws.snapshot(sid,"1221-000000-333333","servo.py")!=dig
    with pytest.raises(ValueError):ws.snapshot(sid,"1221-000000-444444","../servo.py")


def test_real_plant_no_forced_root_and_world_support():
    kit=Path(os.getenv("CYBERSTUDIO_TEST_FRESH_KIT","not-installed"))
    if not (kit/"kit.json").is_file():pytest.skip("private demonstration kit required")
    m,s,q=P.reference(kit,"02_chair",[])
    plan=L.Config(gait=dict(mode="stand",until_frame=1225,handoff="hold",settle=3))
    e=P.Episode(m,s,q,plan.model_dump(mode="json"))
    initial=e.initial.copy()
    for i in range(35):
        obs,reward,done,fall=e.step(np.zeros(74))
        assert np.isfinite(obs).all() and np.isfinite(reward) and not fall
        assert not np.any(e.d.xfrc_applied) and not np.any(e.d.qfrc_applied)
    assert e.s["right_fz"]>0 and e.s["left_fz"]>0 and .95<e.s["height"]<1.13
    assert e.s["left_impulse"]>0 and e.s["right_impulse"]>0
    assert np.array_equal(initial,m.key_qpos[m.key(s["id"]).id])
    plan=L.Config(gait=dict(until_frame=1225,count=14))
    e=P.Episode(m,s,q,plan.model_dump(mode="json"))
    assert e.duration>(1380-1100)/P.HZ
    assert abs(e.frame(e.support.duration)+1100-1225)<.01
    assert e.frame(e.duration)+1100==1380
    assert e.support.steps[0]["foot"]!=e.support.steps[1]["foot"]
    assert set(gait.SENSORS)<=set(expr.FIELDS)



# lab_gait reads degrees of freedom from the model. A small biped with an object ahead of it in qpos,
# a waist, a head, two arms and actuators in scrambled order checks that nothing assumes Apollo's layout.
TOY_BIPED="""<mujoco><option timestep="0.001"/><worldbody>
<geom name="floor" type="plane" size="5 5 .1"/>
<body name="box" pos="1 0 .1"><freejoint/><geom type="box" size=".05 .05 .05" mass=".2"/></body>
<body name="pelvis" pos="0 0 .88"><freejoint/><geom type="box" size=".1 .15 .05" mass="5"/>
 <body name="trunk" pos="0 0 .1"><joint name="waist_yaw" axis="0 0 1"/><geom type="capsule" size=".05" fromto="0 0 0 0 0 .1" mass="1"/>
  <body name="chest" pos="0 0 .1"><joint name="waist_pitch" axis="0 1 0"/><geom type="box" size=".08 .12 .1" pos="0 0 .1" mass="4"/>
   <body name="head" pos="0 0 .25"><joint name="neck" axis="0 0 1"/><geom type="sphere" size=".06" mass="1"/></body>
   <body name="larm" pos="0 .15 .15"><joint name="l_shoulder" axis="0 1 0"/><geom type="capsule" size=".03" fromto="0 0 0 0 0 -.3" mass="1"/></body>
   <body name="rarm" pos="0 -.15 .15"><joint name="r_shoulder" axis="0 1 0"/><geom type="capsule" size=".03" fromto="0 0 0 0 0 -.3" mass="1"/></body>
 </body></body>
 <body name="lthigh" pos="0 .1 -.05"><joint name="l_hip" axis="0 1 0"/><geom type="capsule" size=".04" fromto="0 0 0 0 0 -.4" mass="2"/>
  <body name="lshin" pos="0 0 -.4"><joint name="l_knee" axis="0 1 0"/><geom type="capsule" size=".035" fromto="0 0 0 0 0 -.4" mass="1.5"/>
   <body name="lfoot" pos="0 0 -.4"><joint name="l_ankle" axis="0 1 0"/><geom name="collision_l_sole" type="box" size=".1 .05 .01" pos=".03 0 -.02" mass=".5"/></body></body></body>
 <body name="rthigh" pos="0 -.1 -.05"><joint name="r_hip" axis="0 1 0"/><geom type="capsule" size=".04" fromto="0 0 0 0 0 -.4" mass="2"/>
  <body name="rshin" pos="0 0 -.4"><joint name="r_knee" axis="0 1 0"/><geom type="capsule" size=".035" fromto="0 0 0 0 0 -.4" mass="1.5"/>
   <body name="rfoot" pos="0 0 -.4"><joint name="r_ankle" axis="0 1 0"/><geom name="collision_r_sole" type="box" size=".1 .05 .01" pos=".03 0 -.02" mass=".5"/></body></body></body>
</body></worldbody><actuator>"""+"".join(f'<position name="{j}" joint="{j}" kp="150" kv="4"/>' for j in (
    "r_ankle","waist_pitch","l_hip","neck","l_knee","r_hip","waist_yaw","l_ankle","r_knee","l_shoulder","r_shoulder"))+"</actuator></mujoco>"


def test_gait_layout_comes_from_the_model_not_apollo_constants():
    import mujoco as mj
    m=mj.MjModel.from_xml_string(TOY_BIPED)
    d=mj.MjData(m)
    mj.mj_forward(m,d)
    lay=gait.layout(m)
    used=["waist_yaw","waist_pitch","l_hip","l_knee","l_ankle","r_hip","r_knee","r_ankle"]
    assert lay.names==used and lay.root==m.body("pelvis").id and lay.base==7 and lay.dof==6
    assert lay.qpos==slice(7,25) and lay.sizes==[2,1,3,2,6]
    assert lay.idx.tolist()==[*range(6,12),*(m.joint(n).dofadr[0] for n in used)]
    assert lay.act.tolist()==[m.actuator(n).id for n in used]
    assert lay.qj.tolist()==[m.joint(n).qposadr[0] for n in used] and lay.knee.tolist()==[9,12]
    assert lay.knee_q.tolist()==[m.joint("l_knee").qposadr[0],m.joint("r_knee").qposadr[0]]
    ref=np.tile(d.qpos[lay.qpos],(30,1))
    s=gait.Support(m,d,L.Gait(mode="stand",until_frame=20).model_dump(mode="json"),ref,0)
    s.reset()
    u=s.command()
    assert u.shape==(8,) and np.isfinite(u).all() and np.isfinite(s.wrenches).all() and s.normal.shape==(32,32)
    ctrl=np.full(m.nu,.123)
    out=s.apply(ctrl,np.zeros(m.nu))
    assert np.array_equal(out[[m.actuator(n).id for n in ("neck","l_shoulder","r_shoulder")]],[.123]*3)
    values=gait.FootObservations(m).values(m,d,s,ref[0])
    assert set(values)==set(gait.SENSORS) and all(np.isfinite(list(values.values())))
    with pytest.raises(ValueError,match="SOLES"):gait.layout(m,("left_foot","right_foot"))


def _apollo_scene():
    for p in (Path(os.getenv("CYBERSTUDIO_TEST_FRESH_KIT","not-installed"))/"scene.xml",
              Path(os.getenv("CYBERSTUDIO_TEST_F501_PACKAGE","not-installed"))/"assets"/"scene.xml"):
        if p.is_file():return p
    try:p=E.package()/"assets"/"scene.xml"
    except (OSError,KeyError,ValueError):return None
    return p if p.is_file() else None


def _legacy_command(s,q0,yaw0):
    """Support.command before layout(): Apollo's indices written out (idx 0:9,68:80; qpos 7:10, 69:81; knees 72, 78)."""
    import mujoco as mj
    from scipy.spatial.transform import Rotation as R
    m,d,u,plan=s.m,s.d,s.cfg,s.plan
    mj.mj_fwdPosition(m,d)
    mj.mj_fwdVelocity(m,d)
    jc,jac,M=np.zeros((3,m.nv)),np.zeros((2,6,m.nv)),np.zeros((m.nv,m.nv))
    mj.mj_jacSubtreeCom(m,d,jc,1)
    for k,g in enumerate(s.g):mj.mj_jacGeom(m,d,jac[k,:3],jac[k,3:],g)
    com,velocity,fp,rot=d.subtree_com[1,:2],jc[:2]@d.qvel,d.geom_xpos[s.g],d.geom_xmat[s.g].reshape(2,3,3)
    i=min(round(d.time/s.dt),len(plan["t"])-1)
    mj.mj_fullM(m,d,M)
    idx=np.r_[0:9,68:80];j=idx[6:]-6;v=d.qvel;q=d.qpos
    comerr=plan["com"][i]-com
    derr=plan["com_v"][i]-velocity
    dc=plan["com_a"][i]+u["com_kp"]*comerr+u["com_kd"]*derr
    t=float(gait.ease(d.time/u["blend"]))
    desired=plan["feet"][i]
    yaw=yaw0+np.mean(desired[:,3]-s.f0[:,3])+t*u["turn_bias"]
    rotation=R.from_quat(q[[4,5,6,3]])
    orientation=R.from_euler("xyz",[0,0,yaw])
    torso=np.asarray(u["waist"] if u.get("waist") is not None else q0[7:10])
    leg=q0[69:81].copy()
    ht=(1-t)*q0[2]+t*u["height"]
    des=np.r_[dc,360*(ht-q[2])-39*v[2],160*(rotation.inv()*orientation).as_rotvec()-25*v[3:6],
              165*(torso-q[7:10])-25*v[6:9],16*(leg-q[69:81])-7*v[68:80]]
    des[[12,18]]=125*(u["knee"]-q[[72,78]])-22*v[[71,77]]
    K=jac[:,:,idx].reshape(12,-1)
    angle=(R.from_matrix(rot)*R.from_euler("z",desired[:,3:4]).inv()).as_rotvec()
    error=np.c_[fp-desired[:,:3],angle]
    req=plan["acceleration"][i]-u["foot_kp"]*error-u["foot_kd"]*(jac@v-plan["velocity"][i])
    W=np.tile([12,12,12,3,3,3],2)
    weights=np.repeat([.2,3.,1.2,1.,.12],[2,1,3,3,12])
    H=np.vstack((np.diag(weights),K*W[:,None],jc[:2,idx]*7))
    rhs=np.r_[weights*des,req.ravel()*W,dc*7]
    B=M[np.ix_(idx,idx)]
    bias=d.qfrc_bias[idx]-d.qfrc_passive[idx]
    direction=fp[0,:2]-fp[1,:2]
    adj=-direction@(1.45*comerr+.44*derr)/(direction@direction+1e-6)
    l=np.clip(plan["left"][i]+adj*4*plan["left"][i]*(1-plan["left"][i]),.0001,.9999)
    parts=np.array([l,1-l])
    reg=np.zeros((12,12))
    for k,w in enumerate(parts):
        a=6*k
        reg[a:a+3,a:a+3]=np.diag([.005,.005,.005])/w
        reg[a+3:a+6,a+3:a+6]=np.diag([.027,.011,.036])@rot[k].T/w
    prior=parts[:,None]*m.body_subtreemass[1]*np.r_[dc,9.81,0,0,0]
    normal=np.zeros((39,39))
    normal[:21,:21]=H.T@H
    normal[21:33,21:33]=reg.T@reg
    normal[33:,:21]=B[:6]
    normal[33:,21:33]=-K[:,:6].T
    normal[:33,33:]=normal[33:,:33].T
    sol=np.linalg.solve(normal,np.r_[H.T@rhs,reg.T@(reg@prior.ravel()),-bias[:6]])
    tau=(B@sol[:21]+bias-K.T@sol[21:33])[6:]
    kp,kd=m.actuator_gainprm[j,0],-m.actuator_biasprm[j,2]
    return q[7+j]+(tau+kd*v[6+j])/kp,sol[21:33].reshape(2,6)


@pytest.mark.parametrize("task,mode",[("02_chair","walk"),("01_ignite","stand")])
def test_gait_apollo_support_bitwise_equal_to_hardcoded_indices(task,mode):
    import mujoco as mj
    from scipy.spatial.transform import Rotation as R
    scene=_apollo_scene()
    if scene is None:pytest.skip("F501 scene (kit or package) required")
    m=mj.MjModel.from_xml_path(str(scene))
    lay=gait.layout(m)
    assert lay.idx.tolist()==np.r_[0:9,68:80].tolist() and lay.act.tolist()==(np.r_[0:9,68:80][6:]-6).tolist()
    assert lay.qpos==slice(0,81) and lay.root==1 and lay.knee_q.tolist()==[72,78] and lay.knee.tolist()==[12,18]
    assert lay.waist_q.tolist()==[7,8,9] and lay.leg_q.tolist()==list(range(69,81)) and lay.leg_v.tolist()==list(range(68,80))
    d=mj.MjData(m)
    mj.mj_resetDataKeyframe(m,d,m.key(task).id)
    mj.mj_forward(m,d)
    q0,yaw0=d.qpos[:81].copy(),R.from_matrix(d.xmat[1].reshape(3,3)).as_euler("xyz")[2]
    f=gait.footprints(m,d)
    steps=[dict(foot="L",x=float(f[0,0])+.03,y=float(f[0,1]),yaw=float(f[0,3])),
           dict(foot="R",x=float(f[1,0])+.03,y=float(f[1,1]),yaw=float(f[1,3]))]
    opts=L.Gait(mode=mode,until_frame=40,steps=steps if mode=="walk" else []).model_dump(mode="json")
    s=gait.Support(m,d,opts,np.tile(q0,(60,1)),0)
    s.reset()
    assert np.array_equal(s.q0,q0) and s.initial_yaw==yaw0
    base=d.ctrl.copy()
    for tick in range(400):
        if tick%s.every==0:
            new=s.command().copy()
            old,wrench=_legacy_command(s,q0,yaw0)
            assert np.array_equal(new,old) and np.array_equal(s.wrenches,wrench),tick
        d.ctrl[:]=s.apply(base,np.zeros(m.nu))
        mj.mj_step(m,d)
    assert np.isfinite(d.qpos).all()
