"""Spin one library chopstick above a stationary palm. No help forces or constraints."""
import math
from pathlib import Path
import numpy as np
import mujoco as mj


class Task:
    base = [0.,0.,.18,2**-.5,-2**-.5,0.,0.]
    objects = [dict(category="kitchen",asset_id="chopstick16")]

    def __init__(self,folder=None):
        self.m = m = mj.MjModel.from_xml_path(str((Path(folder) if folder else Path(__file__).parent/'scenes'/'spin')/'world.xml'))
        self.d = mj.MjData(m)
        self.start = np.array([0.]*10+[.10,.04,.30,.18]*4)
        self.lo,self.hi = (np.r_[np.zeros(6),v] for v in m.actuator_ctrlrange.T)
        self.ob = m.body("object").id
        self.obj = m.body_geomadr[self.ob]
        self.inertia = m.body_inertia[self.ob].copy()
        self.weight = m.body_mass[self.ob]
        self.mu = float(m.geom_friction[self.obj,0])

    def observe(self,seed,settings=None):
        opts = settings or {}
        x,y,yaw = np.random.default_rng(int(seed)).uniform([-3,-3,-6],[3,3,6])
        return dict(x=float(x+opts.get('x',0)),y=float(y+opts.get('y',0)),angle=float(yaw+opts.get('angle',0)),
                    q0=self.start.tolist(),minimum=self.lo.tolist(),maximum=self.hi.tolist())

    def reset(self,seed,settings=None):
        o = self.observe(seed,settings)
        m,d = self.m,self.d
        settings=settings or {}
        mass=float(settings.get("mass",1.))
        if m.body_mass[self.ob]!=self.weight*mass:
            m.body_mass[self.ob]=self.weight*mass
            m.body_inertia[self.ob]=self.inertia*mass
            mj.mj_setConst(m,d)
        m.geom_friction[self.obj,0]=settings.get("friction",self.mu)
        mj.mj_resetData(m,d)
        d.qpos[:20]=d.ctrl[:]=self.start[6:]
        a=math.radians(o["angle"])*.5
        d.qpos[20:]=[o['x']/1000,-.124+o['y']/1000,.218,math.cos(a),0,0,math.sin(a)]
        mj.mj_forward(m,d)

    def feedback(self, k):
        """Read copies of causal observations. The policy has no simulator handle."""
        m,d=self.m,self.d
        w,x,y,z=d.qpos[23:]
        axis=np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-y*w)])
        omega=np.empty(3)
        mj.mju_rotVecQuat(omega,d.qvel[23:],d.qpos[23:])
        force=np.zeros(6)
        wrench=np.zeros(6)
        for index,c in enumerate(d.contact):
            if self.obj not in c.geom or c.efc_address<0: continue
            body=m.geom_bodyid[int(c.geom[0] if c.geom[1]==self.obj else c.geom[1])]
            if body==0: continue
            mj.mj_contactForce(m,d,index,wrench)
            force[(body-4)//5 if body>=4 else 5]+=max(0.,wrench[0])
        return dict(i=k,t=.02*k,p=d.qpos[20:23].copy(),v=d.qvel[20:23].copy(),axis=axis,
                    w=omega,quat=d.qpos[23:].copy(),q=d.qpos[:20].copy(),dq=d.qvel[:20].copy(),
                    force=force,last=d.ctrl.copy(),lo=self.lo[6:].copy(),hi=self.hi[6:].copy())

    def run(self,q,seed,settings=None):
        """q is a callable step(obs) or an open-loop array of 200 targets."""
        closed=callable(q)
        if not closed:q=np.asarray(q,float)
        if not closed and (q.shape!=(200,26) or not np.isfinite(q).all() or (q < self.lo-1e-8).any() or (q > self.hi+1e-8).any()):
            raise ValueError("Use finite targets within the hand limits and zero wrist channels")
        self.reset(seed,settings)
        m,d=self.m,self.d
        path=np.empty((201,27))
        path[0]=d.qpos
        contact=np.zeros(201,bool)
        g=self.obj
        dropped=unstable=False
        self.commands=[]
        for i in range(1,201):
            if closed:
                target=np.asarray(q(self.feedback(i-1)),dtype=float)
                if target.shape!=(20,) or not np.isfinite(target).all() or (target<self.lo[6:]-1.e-8).any() or (target>self.hi[6:]+1.e-8).any():
                    raise ValueError("step(obs) must return 20 finite joint targets within limits")
            else:
                target=q[i-1,6:]
            d.ctrl[:]=target
            self.commands.append(target.copy())
            if settings and settings.get("push_frame") == i:
                d.qvel[20] += settings.get("push_v",.24)
            mj.mj_step(m,d,nstep=8)
            path[i]=d.qpos
            pos=path[i,20:23]
            if abs(d.time-i*.02)>1.e-5 or not np.isfinite(path[i]).all():
                path[i:]=path[i-1]
                unstable=True
                break
            for c in d.contact:
                if g in c.geom:
                    if c.dist<-.005:
                        unstable=True
                    if 0 in c.geom:
                        dropped=True
                    else: contact[i]=True
            if pos[2]<.133 or pos[2]>.42 or abs(pos[0])>.135 or not -.29<pos[1]<.055:
                dropped=True
            if dropped or unstable:
                path[i:]=path[i]
                break
        # The long axis is local +X. Sum signed area swept in the horizontal plane.
        w,x,y,z=path[:i+1,23:].T
        u=1-2*(y*y+z*z)
        v=2*(x*y+w*z)
        arc=np.cumsum(u[:-1]*v[1:]-v[:-1]*u[1:])*180/math.pi
        angle=float(arc[-1])
        self.arc=np.r_[0.,arc]
        self.contacts=contact[:i+1]
        self.path=path
        retained=not dropped and not unstable and int(contact[-16:].sum())>=8 and bool(contact[-3:].any())
        ok=retained and abs(angle)>=360
        stage='unstable' if unstable else 'dropped' if dropped else 'released' if not retained else 'held' if ok else 'short'
        info=dict(value=round(abs(angle),3),signed_deg=round(angle,3),held=bool(ok),stage=stage,
                  retained=bool(retained),contact_s=round(contact.sum().item()*.02,2),
                  peak_deg=round(float(np.max(np.abs(arc))),3),turns=round(abs(angle)/360,4),
                  elapsed_s=round(i*.02,2))
        return info,np.pad(path[::2],((0,0),(6,0))).astype('<f4')
