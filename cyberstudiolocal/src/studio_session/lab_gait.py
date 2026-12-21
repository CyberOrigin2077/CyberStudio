"""Footstep schedule and floating-base whole-body support for a two-legged robot in MuJoCo.

来源（如实标注）：主体移植自第二位同事 return_chair 目录（放回点火枪、绕桌走到椅旁）的代码，不是平台原创。
  同事补包 111/F501_Flow15_Rebuild.zip，sha256 10e09c704d252deed2c8e96cc18bbea7d8026ddc02f1ed0a96420c98e056073f
  - F501_Flow15_Rebuild/wbrl/return_chair/steps.py（sha256 3a444f79c571b5f28df4c9f1197d9cf09ac7ce82f6eef418c44ecd15fcb6452e）
    第 17-42 行 plan()：五次平滑换重、sin² 抬脚、延迟 .65 s 与收尾 1.25 s、exp(-|t|·3.1) 质心预览核 → schedule()；
    第 43-73 行 command()：浮基 KKT 支撑，含全部增益、权重、正则、载荷先验与换重修正 1.45/.44 → Support.command()。
  - F501_Flow15_Rebuild/wbrl/return_chair/returnstand.py（sha256 e3ad279f93688810ef9cc1cc5b918940c9e37ed138c6d7b846274d5700bfeb76）：
    浮基加速度与双足六维力在同一个 KKT 里求解的结构（Stand.command）。
  - 默认值在 lab_tools.Gait：shift .30、swing .465 取自
    F501_Flow15_Rebuild/wbrl/return_chair/learn_around.py（sha256 16a72c6a4c1029013eece9cc48575b47d3ade9a4892ef1c6474fdb9ce72dcd9e）
    第 2 行的搜索初值；height 1.03 取自 steps.py 第 89 行的网格值；com 12/7、foot 1200/68、knee .72 取自 steps.py。
  与同事原文的差别：躯干姿态目标只保留偏航加 turn_bias，腰角默认保持初值、可由 waist 指定（同事另有倾角衰减、
  偏航 +.19 渐变和固定腰角 [-.17,0,.22]）；没有移植 gait.py 的 jacDot 项；from_demo、FootObservations 是平台新写的，
  variations 与 learn_around/follow 同构但常数不同。
  本文件不含同事的存档落脚点（around.py 第 6 行、steps.py 第 74 行、bestcarry.npz）、存档控制序列和调好的参数。
自由度与执行器索引由 layout() 从模型的关节树、关节名和执行器传动读出，不写死某个机器人；
换机器人时若足底 geom 或膝关节命名不同，改 SOLES、KNEE 两个常数即可。
"""
from __future__ import annotations
import math
from types import SimpleNamespace
import numpy as np
import mujoco as mj
from scipy.ndimage import convolve1d, gaussian_filter1d
from scipy.spatial.transform import Rotation as R

SOLES=("collision_l_sole","collision_r_sole")
KNEE="knee"
FREE=int(mj.mjtJoint.mjJNT_FREE)
SENSORS=("com_x","com_y","com_z","com_vx","com_vy","left_fz","right_fz","left_shear","right_shear",
         "left_sole_z","right_sole_z","left_slip","right_slip","left_vz","right_vz",
         "com_ex","com_ey","com_evx","com_evy","desired_left","actual_left","swing_side",
         "step_number","support_error","com_error","left_clearance","right_clearance","root_ex","root_ey",
         "foot_error","cop_x","cop_y","com_to_cop","left_impulse","right_impulse")
DT=.001
RATE=15625/519


def ease(x):
    x=np.clip(x,0,1)
    return x*x*x*(10+x*(-15+6*x))


def feet(m,names=None):
    try:return np.array([m.geom(n).id for n in names or SOLES])
    except KeyError:
        raise ValueError(f"模型里没有足底几何体 {tuple(names or SOLES)}，把 lab_gait.SOLES 改成本机器人左右足底的 geom 名") from None


def _joint_actuator(m,k):
    hit=[a for a in range(m.nu) if m.actuator_trntype[a]==int(mj.mjtTrn.mjTRN_JOINT) and m.actuator_trnid[a,0]==k]
    if len(hit)!=1:raise ValueError(f"关节 {m.joint(k).name} 需要恰好一个关节传动的执行器，现在 {len(hit)} 个")
    return hit[0]


def layout(m,soles=None):
    """Robot bookkeeping read from the model.

    root: floating-base body that carries both soles. legs: joints on the chain from the root to each sole.
    waist: trunk joints above the branch point, i.e. in line with every other non-leg joint.
    knees: leg joints whose name contains KNEE.
    Index arrays are absolute qpos/qvel/actuator addresses; ``qpos`` is the robot's own qpos block."""
    g=feet(m,soles)
    sole=[int(b) for b in m.geom_bodyid[g]]
    root=int(m.body_rootid[sole[0]])
    if m.body_rootid[sole[1]]!=root:raise ValueError("两只脚不在同一个机器人上")
    free=int(m.body_jntadr[root])
    if m.body_jntnum[root]<1 or m.jnt_type[free]!=FREE:raise ValueError("机器人根部需要浮动基（自由关节）")
    joints=[k for k in range(m.njnt) if m.body_rootid[m.jnt_bodyid[k]]==root]
    size={FREE:7,int(mj.mjtJoint.mjJNT_BALL):4}
    base=int(m.jnt_qposadr[free])
    cover=sorted(a for k in joints for a in range(m.jnt_qposadr[k],m.jnt_qposadr[k]+size.get(int(m.jnt_type[k]),1)))
    width=len(cover)
    if cover!=list(range(base,base+width)):raise ValueError("机器人的 qpos 不连续")
    def chain(b):
        out=[]
        while b!=root:
            out+=range(m.body_jntadr[b],m.body_jntadr[b]+m.body_jntnum[b])
            b=int(m.body_parentid[b])
        return sorted(out)
    def above(a,b):
        while b>a:b=int(m.body_parentid[b])
        return a==b
    legs=[chain(b) for b in sole]
    leg=[*legs[0],*legs[1]]
    rest=[k for k in joints if k!=free and k not in leg]
    line=lambda a,b:above(a,b) or above(b,a)
    waist=[k for k in rest if all(line(m.jnt_bodyid[k],m.jnt_bodyid[o]) for o in rest)]
    used=[*waist,*leg]
    if any(int(m.jnt_type[k]) not in (int(mj.mjtJoint.mjJNT_HINGE),int(mj.mjtJoint.mjJNT_SLIDE)) for k in used):
        raise ValueError("躯干和腿上只支持单自由度关节")
    knees=[]
    for side in legs:
        hit=[k for k in side if KNEE in m.joint(k).name.lower()]
        if len(hit)!=1:raise ValueError(f"每条腿要有一个名字含 {KNEE!r} 的关节，改 lab_gait.KNEE")
        knees.append(hit[0])
    q=lambda ks:np.array([int(m.jnt_qposadr[k]) for k in ks],dtype=int)
    v=lambda ks:np.array([int(m.jnt_dofadr[k]) for k in ks],dtype=int)
    dof=int(m.jnt_dofadr[free])
    return SimpleNamespace(root=root,free=free,base=base,dof=dof,qpos=slice(base,base+width),
        idx=np.r_[np.arange(dof,dof+6),v(waist),v(leg)],act=np.array([_joint_actuator(m,k) for k in used],dtype=int),
        qj=q(used),vj=v(used),waist_q=q(waist),waist_v=v(waist),leg_q=q(leg),leg_v=v(leg),
        knee_q=q(knees),knee_v=v(knees),knee=np.array([6+len(waist)+leg.index(k) for k in knees],dtype=int),
        sizes=[2,1,3,len(waist),len(leg)],names=[m.joint(k).name for k in used])


def footprints(m,d):
    g=feet(m)
    a=d.geom_xmat[g].reshape(2,3,3)
    return np.c_[d.geom_xpos[g],np.arctan2(a[:,1,0],a[:,0,0])]


def reference_feet(m,rows):
    d=mj.MjData(m)
    g=feet(m)
    robot=layout(m).qpos
    out=[]
    for q in rows:
        d.qpos[robot]=q
        mj.mj_kinematics(m,d)
        B=d.xmat[m.geom_bodyid[g]].reshape(2,3,3)
        p=d.xpos[m.geom_bodyid[g]]+np.einsum("kij,kj->ki",B,m.geom_pos[g])
        out.append(np.c_[p,np.arctan2(B[:,1,0],B[:,0,0])])
    return np.array(out)


def from_demo(m,rows,count,lead="L",smooth=3.,width=0.):
    """Choose support locations by travel and rotation, alternating swing feet."""
    if count<2:raise ValueError("步点生成至少需要左右各一步")
    p=reference_feet(m,rows)
    p[:,:,3]=np.unwrap(p[:,:,3],axis=0)
    if smooth>0:p=gaussian_filter1d(p,smooth,axis=0,mode="nearest")
    center=p[:,:,:2].mean(1)
    a=np.unwrap(np.angle(np.exp(1j*p[:,:,3]).mean(axis=1)))
    dist=np.r_[0,np.cumsum(np.linalg.norm(np.diff(center,axis=0),axis=1)+.13*abs(np.diff(a)))]
    indices=np.searchsorted(dist,np.linspace(0,dist[-1],count)[1:])
    result=[]
    for i,k in enumerate([*indices,len(p)-1]):
        leg=(i+(lead=="R"))%2
        x,y,_,yaw=p[k,leg]
        if width:
            x,y=center[k]+(.5-leg)*width*np.array([-np.sin(a[k]),np.cos(a[k])])
        result.append(dict(foot="LR"[leg],x=float(x),y=float(y),yaw=float(yaw)))
    return result


def variations(steps,center,number,seed=0,span=2,sigma=(.03,.03,.09),keep_end=0):
    """Change only the neighborhood of the earliest failing step."""
    rng=np.random.default_rng(seed)
    for _ in range(number):
        proposal=[dict(s) for s in steps]
        for i,row in enumerate(proposal):
            if abs(i-center)>span or i>=len(steps)-keep_end:continue
            scale=math.exp(-.5*((i-center)/max(span,1))**2)
            for k,e in zip(("x","y","yaw"),rng.normal(size=3)*sigma*scale):row[k]+=float(e)
        yield proposal


def schedule(initial,steps,*,shift=.30,swing=.465,lift=.048,delay=.65,settle=1.25,
             sole_height=None,dt=.004,preview=3.1):
    """Double support, single support and CoM preview from the desired centre of pressure."""
    if sole_height is None:sole_height=initial[:,2]
    total=delay+settle+sum((r.get("shift") or shift)+(r.get("swing") or swing) for r in steps)
    t=np.arange(math.ceil(total/dt)+1)*dt
    foot=np.tile(np.asarray(initial,dtype=float),(len(t),1,1))
    left=np.full(len(t),.5)
    move=np.full(len(t),-1,dtype=int)
    number=np.zeros(len(t),dtype=int)
    clock=delay
    previous=.5
    for i,row in enumerate(steps,1):
        side="LR".index(row["foot"])
        number[t>=clock]=i
        du=row.get("shift") or shift
        ds=row.get("swing") or swing
        left+=(side-previous)*ease((t-clock)/du)
        previous=side
        clock+=du
        phase=np.clip((t-clock)/ds,0,1)
        move[(t>=clock)&(t<clock+ds)]=side
        goal=np.array([row["x"],row["y"],row.get("z") if row.get("z") is not None else sole_height[side],row["yaw"]])
        delta=goal-foot[-1,side]
        delta[3]=(delta[3]+np.pi)%(2*np.pi)-np.pi
        foot[:,side]+=ease(phase)[:,None]*delta
        height=row["lift"] if row.get("lift") is not None else lift
        foot[:,side,2]+=height*np.sin(np.pi*phase)**2
        clock+=ds
    left+=(.5-previous)*ease((t-clock)/shift)
    cop=left[:,None]*foot[:,0,:2]+(1-left[:,None])*foot[:,1,:2]
    kernel=np.exp(-np.abs(np.arange(-math.ceil(2.6/dt),math.ceil(2.6/dt)+1))*dt*preview)
    com=convolve1d(cop,kernel/kernel.sum(),axis=0,mode="nearest")
    def grad(x):return np.gradient(x,dt,axis=0)
    vel=np.zeros((len(t),2,6));vel[:,:,[0,1,2,5]]=grad(foot)
    return dict(t=t,feet=foot,velocity=vel,acceleration=grad(vel),left=left,move=move,
                number=number,cop=cop,com=com,com_v=grad(com),com_a=grad(grad(com)),duration=total)


class Support:
    """Weighted least squares subject to six floating base equations. Never set world forces."""
    def __init__(self,m,d,options,ref,first):
        self.m=m
        self.d=d
        self.cfg=options
        self.g=feet(m)
        self.L=L=layout(m)
        self.idx=L.idx
        self.j=L.act
        self.n=n=len(L.idx)
        self.weights=np.repeat([.2,3.,1.2,1.,.12],L.sizes)
        self.mass=m.body_subtreemass[L.root]
        self.kp=m.actuator_gainprm[self.j,0]
        self.kd=-m.actuator_biasprm[self.j,2]
        self.jc=np.zeros((3,m.nv))
        self.jac=np.zeros((2,6,m.nv))
        self.M=np.zeros((m.nv,m.nv))
        self.normal=np.zeros((n+18,n+18))
        self.wrenches=np.zeros((2,6))
        self.start=first
        self.end=options["until_frame"]
        if not first<self.end<=first+len(ref)-1:raise ValueError("步态交接帧须在本任务内")
        self.every=options["control_ms"]
        self.dt=self.every*DT
        self.steps=options["steps"]
        if not self.steps and options["mode"]=="walk":
            self.steps=from_demo(m,ref[:self.end-first+1],options["count"],options["lead"],
                                 options["smooth"],options["width"])
        self.plan=None

    def reset(self):
        m,d,u=self.m,self.d,self.cfg
        self.q0=d.qpos[self.L.qpos].copy()
        self.f0=footprints(m,d)
        self.initial_yaw=R.from_matrix(d.xmat[self.L.root].reshape(3,3)).as_euler('xyz')[2]
        self.support_heights=(np.array([u["sole_height"]]*2) if u.get("sole_height") is not None
                              else np.maximum(m.geom_size[self.g,2],self.f0[:,2]))
        opts={k:u[k] for k in ("shift","swing","lift","delay","settle","preview")}
        self.plan=schedule(self.f0,self.steps,dt=self.dt,sole_height=self.support_heights,**opts)
        self.duration=self.plan["duration"]
        self.cached=None
        self.update_measurements()
        self.wrenches.fill(0)

    def update_measurements(self):
        m,d=self.m,self.d
        mj.mj_fwdPosition(m,d)
        mj.mj_fwdVelocity(m,d)
        mj.mj_jacSubtreeCom(m,d,self.jc,self.L.root)
        for k,g in enumerate(self.g):mj.mj_jacGeom(m,d,self.jac[k,:3],self.jac[k,3:],g)
        self.com=d.subtree_com[self.L.root,:2]
        self.velocity=self.jc[:2]@d.qvel
        self.fp=d.geom_xpos[self.g]
        self.rot=d.geom_xmat[self.g].reshape(2,3,3)
        self.i=min(round(d.time/self.dt),len(self.plan["t"])-1)
        return self.i

    def reference_frame(self,tm):
        if tm>=self.duration:return self.end-self.start+(tm-self.duration)*RATE
        return tm/self.duration*(self.end-self.start)

    def command(self):
        m,d,u,plan,L,n=self.m,self.d,self.cfg,self.plan,self.L,self.n
        i=self.update_measurements()
        mj.mj_fullM(m,d,self.M)
        idx=self.idx;v=d.qvel;q=d.qpos;b=L.base;w=L.dof
        comerr=plan["com"][i]-self.com
        derr=plan["com_v"][i]-self.velocity
        dc=plan["com_a"][i]+u["com_kp"]*comerr+u["com_kd"]*derr
        t=float(ease(d.time/u["blend"]))
        desired=plan["feet"][i]
        yaw=self.initial_yaw+np.mean(desired[:,3]-self.f0[:,3])+t*u["turn_bias"]
        rotation=R.from_quat(q[b+np.array([4,5,6,3])])
        orientation=R.from_euler("xyz",[0,0,yaw])
        torso=np.asarray(u["waist"] if u.get("waist") is not None else self.q0[L.waist_q-b])
        if torso.shape!=L.waist_q.shape:raise ValueError(f"waist 要给 {len(L.waist_q)} 个躯干关节角")
        leg=self.q0[L.leg_q-b]
        ht=(1-t)*self.q0[2]+t*u["height"]
        des=np.r_[dc,360*(ht-q[b+2])-39*v[w+2],160*(rotation.inv()*orientation).as_rotvec()-25*v[w+3:w+6],
                  165*(torso-q[L.waist_q])-25*v[L.waist_v],16*(leg-q[L.leg_q])-7*v[L.leg_v]]
        des[L.knee]=125*(u["knee"]-q[L.knee_q])-22*v[L.knee_v]
        K=self.jac[:,:,idx].reshape(12,-1)
        angle=(R.from_matrix(self.rot)*R.from_euler("z",desired[:,3:4]).inv()).as_rotvec()
        error=np.c_[self.fp-desired[:,:3],angle]
        req=plan["acceleration"][i]-u["foot_kp"]*error-u["foot_kd"]*(self.jac@v-plan["velocity"][i])
        W=np.tile([12,12,12,3,3,3],2)
        weights=self.weights
        H=np.vstack((np.diag(weights),K*W[:,None],self.jc[:2,idx]*7))
        rhs=np.r_[weights*des,req.ravel()*W,dc*7]
        B=self.M[np.ix_(idx,idx)]
        bias=d.qfrc_bias[idx]-d.qfrc_passive[idx]
        direction=self.fp[0,:2]-self.fp[1,:2]
        adj=-direction@(1.45*comerr+.44*derr)/(direction@direction+1e-6)
        l=plan["left"][i]
        l=np.clip(l+adj*4*l*(1-l),.0001,.9999)
        parts=np.array([l,1-l])
        reg=np.zeros((12,12))
        for k,w in enumerate(parts):
            a=6*k
            reg[a:a+3,a:a+3]=np.diag([.005,.005,.005])/w
            reg[a+3:a+6,a+3:a+6]=np.diag([.027,.011,.036])@self.rot[k].T/w
        prior=parts[:,None]*self.mass*np.r_[dc,9.81,0,0,0]
        normal=self.normal
        f=n+12
        normal[:n,:n]=H.T@H
        normal[n:f,n:f]=reg.T@reg
        normal[f:,:n]=B[:6]
        normal[f:,n:f]=-K[:,:6].T
        normal[:f,f:]=normal[f:,:f].T
        sol=np.linalg.solve(normal,np.r_[H.T@rhs,reg.T@(reg@prior.ravel()),-bias[:6]])
        self.wrenches[:]=sol[n:f].reshape(2,6)
        tau=(B@sol[:n]+bias-K.T@sol[n:f])[6:]
        self.cached=q[L.qj]+(tau+self.kd*v[L.vj])/self.kp
        return self.cached

    def apply(self,ctrl,residual):
        tick=round(self.d.time/DT)
        if self.cached is None or tick%self.every==0:self.command()
        tm=self.d.time
        if tm>self.duration and self.cfg["handoff"]=="blend":
            blend=ease((tm-self.duration)/self.cfg["transition"])
        else:blend=0.
        out=ctrl.copy()
        out[self.j]=(1-blend)*(self.cached+residual[self.j])+blend*out[self.j]
        return out


class FootObservations:
    """Ground reaction in world axes, net shear, force-weighted contact centre and slip."""
    def __init__(self,m):
        self.g=feet(m)
        self.L=layout(m)
        self.bodies=list(m.geom_bodyid[self.g])
        self.floor=m.geom('floor').id
        self.J=np.zeros((3,m.nv))
        self.reset()

    def reset(self):
        self.force=np.zeros((2,3))
        self.pressure=np.zeros(2)
        self.count=0

    def add(self,contact,force,geom1,geom2,m):
        if self.floor not in (geom1,geom2):return
        other=geom2 if geom1==self.floor else geom1
        b=m.geom_bodyid[other]
        if b not in self.bodies:return
        w=contact.frame.reshape(3,3).T@force[:3]
        if geom2==self.floor:w=-w
        self.force[self.bodies.index(b)]+=w
        self.pressure+=w[2]*contact.pos[:2]

    def values(self,m,d,controller,target):
        # Refresh kinematics at integration endpoints. No advance, no applied force.
        mj.mj_fwdPosition(m,d)
        self.J.fill(0)
        root,base=self.L.root,self.L.base
        mj.mj_jacSubtreeCom(m,d,self.J,root)
        center=d.subtree_com[root]
        speed=self.J@d.qvel
        p=d.geom_xpos[self.g]
        force=self.force/max(1,self.count)
        load=force[:,2]
        total=float(load.sum())
        cop=self.pressure/max(self.force[:,2].sum(),1e-9) if total>.01 else np.zeros(2)
        out=dict(com_x=center[0],com_y=center[1],com_z=center[2],com_vx=speed[0],com_vy=speed[1],
                 cop_x=cop[0],cop_y=cop[1],com_to_cop=np.linalg.norm(center[:2]-cop) if total>.01 else 0.,
                 actual_left=load[0]/total if total>.01 else 0.,root_ex=target[0]-d.qpos[base],root_ey=target[1]-d.qpos[base+1])
        for i,name in enumerate(("left","right")):
            mj.mj_jacGeom(m,d,self.J,None,self.g[i])
            vel=self.J@d.qvel
            bottom=p[i,2]-np.abs(d.geom_xmat[self.g[i]].reshape(3,3)[2])@m.geom_size[self.g[i]]
            out.update({name+"_fz":load[i],name+"_shear":np.linalg.norm(force[i,:2]),name+"_sole_z":p[i,2],
                        name+"_slip":np.linalg.norm(vel[:2]) if load[i]>1. else 0.,name+"_vz":vel[2],
                        name+"_clearance":bottom,name+"_impulse":self.force[i,2]*m.opt.timestep})
        if controller:
            plan=controller.plan
            k=min(round(d.time/controller.dt),len(plan["t"])-1)
            ex,ey=plan["com"][k]-center[:2]
            evx,evy=plan["com_v"][k]-speed[:2]
            out.update(step_number=plan["number"][k],swing_side=plan["move"][k],desired_left=plan["left"][k],
                       foot_error=np.max(np.linalg.norm(plan["feet"][k,:,:3]-p,axis=1)))
        else:
            ex,ey=p[:,:2].mean(axis=0)-center[:2]
            evx,evy=-speed[:2]
            out.update(step_number=0,swing_side=-1,desired_left=.5,foot_error=0.)
        out.update(com_ex=ex,com_ey=ey,com_evx=evx,com_evy=evy,com_error=math.hypot(ex,ey),
                   support_error=abs(out["desired_left"]-out["actual_left"]) if total>.01 else 1.)
        return {k:float(out[k]) for k in SENSORS}

