"""Free grasp of the library ladle. Only bounded actuator targets cross the policy boundary."""
from __future__ import annotations

import math
import numpy as np
import mujoco as mj

from .attributes import grasp, library, spec, shapes
from .attributes.scene import Scene, quat_mat, mat_quat

BASE = [0., .085, .315, 1., 0., 0., 0.]
N = sum(n for _, n in spec.PHASES)
DT = spec.STEP_S
CHECKS = int(round(1 / DT))
SPEED_LIMITS = [1.1, 8.5, 13.]  # wrist translation (m/s), wrist and finger targets (rad/s)
BOUNDS = dict(x_mm=(-80,80), y_mm=(-140,215), z_mm=(1,90), yaw_deg=(-180,180),
              tilt_deg=(-90,90), span_mm=(3,135), closure=(.1,3), sign=(-1,1), lift_mm=(100,200), dx_mm=(-90,90), dy_mm=(-90,90))


class Invalid(ValueError):
    def __init__(self, zh, en):
        self.zh, self.en = zh, en
        super().__init__(en)


def angles(R):
    """Intrinsic XYZ, the order of the three hinge joints on wrist_base."""
    y = math.asin(float(np.clip(R[0,2], -1., 1.)))
    if abs(math.cos(y)) < 1e-8:
        return [math.atan2(R[2,1], R[1,1]), y, 0.]
    return [math.atan2(-R[1,2], R[2,2]), y, math.atan2(-R[0,1], R[0,0])]


def parameters(raw):
    if not isinstance(raw,dict) or set(raw) != set(BOUNDS) | {"fingers"}:
        raise Invalid("请提供完整的手指和位姿参数。","Provide the complete finger and pose parameters.")
    fingers = raw['fingers']
    if (not isinstance(fingers,list) or not 2<=len(fingers)<=5 or
            any(type(i) is not int or not 0<=i<=4 for i in fingers) or
            fingers[0]!=0 or len(set(fingers))!=len(fingers)):
        raise Invalid("对捏需要拇指和至少一根其他手指。","Opposition needs the thumb and one or more distinct fingers.")
    for k,(lo,hi) in BOUNDS.items():
        x=raw[k]
        if type(x) not in (int,float) or not lo<=x<=hi or (k=='sign' and x not in (-1,1)):
            raise Invalid("目标超出手的工作范围。","Pose outside the workspace: "+k)
    return dict(raw,fingers=[0]+sorted(fingers[1:]))


class Simulator:
    def __init__(self):
        self.s=s=Scene(library.package("ladle")[0])
        s.settle()
        if not s.rest_still or s.oq!=26 or s.m.nq!=33 or not np.array_equal(s.qadr,np.arange(26)):
            raise RuntimeError("Incompatible object or hand")
        self.geo=g=grasp.measure(s)
        self.x=g['narrow'].copy()
        self.y=-g['wide'].copy()
        self.origin=g['com'].copy()
        self.origin[2]=0.
        self.hand=shapes.Hand()
        self.start=np.r_[np.zeros(6),self.hand.rest]
        self.families={}
        if abs(s.m.opt.timestep*spec.SUBSTEPS-DT)>1e-9 or N!=200:
            raise RuntimeError("Unexpected simulation clock")
        self.reset(spec.PAD_FRICTION[0],(0,0))
        if self.penetration() > 0:
            raise RuntimeError("Initial pose intersects the scene")

    def info(self):
        points=self.geo['points']-self.origin
        x,y,z=1000*np.stack([points@self.x,points@self.y,points[:,2]])
        slices=[]
        for center in range(-110,191,10):
            mask=np.abs(y-center)<=5
            if np.any(mask):
                slices.append([center]+[round(float(v),1) for v in
                    (x[mask].min(),x[mask].max(),z[mask].min(),z[mask].max())])
        return dict(object='ladle',mass_g=round(self.s.obj['mass']*1000,2),
                    com_mm=[0,0,round(float(self.geo['com'][2])*1000,2)],
                    coordinates="mm from nominal COM projection on table. +Y toward handle; X across the handle; Z up.",
                    geometry_columns=['y','min_x','max_x','min_z','max_z'],surface=slices,
                    wrist_base_world=BASE,origin_world=self.origin.tolist(),x_axis=self.x.tolist(),y_axis=self.y.tolist(),
                    q0=self.start.tolist(),joints=self.s.joints,minimum=self.s.lo.tolist(),maximum=self.s.hi.tolist(),
                    bounds=BOUNDS)

    def reset(self,mu,offset):
        s=self.s
        s.set_hand(BASE[:3],BASE[3:])
        s.m.geom_friction[s.hand_geoms,0]=mu
        s.place_object(tuple(v/1000 for v in offset))
        s.d.qpos[s.qadr]=self.start
        s.d.ctrl[s.ctrl]=self.start
        mj.mj_forward(s.m,s.d)

    def penetration(self):
        s=self.s
        return max([0.]+[-c.dist for c in s.d.contact
                          if s.geom_finger[c.geom1]>=0 or s.geom_finger[c.geom2]>=0])

    def validate(self,targets):
        if (not isinstance(targets,list) or len(targets)!=N or
                any(not isinstance(row,list) or len(row)!=26 or
                    any(type(v) not in (int,float) or not -10<=v<=10 for v in row) for row in targets)):
            raise Invalid("策略需要 200 帧，每帧 26 个有限数值。","Expected 200 frames with 26 finite targets per frame.")
        q=np.asarray(targets,dtype=float)
        if np.any(q<self.s.lo-1e-8) or np.any(q>self.s.hi+1e-8):
            raise Invalid("关节或手腕超出行程。","Joint or wrist outside its travel limits.")
        vel=np.diff(np.vstack((self.start,q)),axis=0)/DT
        if any(float(np.max(np.linalg.norm(vel[:,k:k+3],axis=1)))>limit+1e-7
               for k,limit in [(0,SPEED_LIMITS[0]),(3,SPEED_LIMITS[1])]) or np.abs(vel[:,6:]).max()>SPEED_LIMITS[2]+1e-7:
            raise Invalid("动作变化太快，请放慢接近速度或减少关节跳变。","Slow the approach or reduce abrupt target changes.")
        return q

    def pose(self,raw):
        p=parameters(raw)
        opposing=p["fingers"][1:]
        h=self.hand
        w=p["span_mm"]/1000
        seed_name=next((k for k,v in spec.SHAPES.items() if v["fingers"]==opposing),None)
        if seed_name:
            if seed_name not in self.families:
                self.families[seed_name]=shapes.family(h,seed_name)
            seed=self.families[seed_name][int(np.argmin(abs(shapes.WIDTHS-w)))]['q']
        else:
            seed=h.rest.copy()
            for i in p['fingers']:
                seed[h.idx[i]]=h.nominal[h.idx[i]]
        contact,err=shapes.solve(h,opposing,w,seed,iters=40)
        center,R=h.frame(contact,opposing)
        op,err2=shapes.solve(h,opposing,w+2*spec.CLEAR,contact,keep=(center,R[:,0]),iters=40)
        closed,_=shapes.solve(h,opposing,.003,contact,keep=(center,R[:,0]),iters=40)
        if not np.isfinite([err,err2]).all() or max(err,err2)>.004:
            raise Invalid("指尖无法达到这个夹距，换手指或调整间距。","The pads cannot reach that span. Change fingers or spacing.")
        cl=np.clip(contact+p["closure"]*(closed-contact),h.lo,h.hi)
        a,b=map(math.radians,(p["yaw_deg"],p["tilt_deg"]))
        x=p['sign']*(math.cos(a)*self.x+math.sin(a)*self.y)
        down=np.array([0.,0.,-1.])
        z=math.cos(b)*down+math.sin(b)*np.cross(down,x)
        rb=np.stack([x,np.cross(z,x),z],axis=1)@R.T
        target=self.origin+(self.x*p['x_mm']+self.y*p['y_mm']-down*p['z_mm'])/1000
        pos=target-rb@center
        # Reject unreachable approaches. The wrist is reset to the same base for every rollout.
        self.s.place_object()
        for distance in (spec.BACK,.04,0.):
            table,obj=grasp._penetration(self.s,op,pos-z*distance,mat_quat(rb))
            if table>.002:
                raise Invalid("接近时会碰桌，抬高手指或调整进手方向。","The hand intersects the table. Raise the grip or change the approach.")
            if obj>.004:
                raise Invalid("张开的手指会穿入水勺，调整夹距或落点。","The open hand overlaps the ladle. Change the span or position.")
        wrist=np.array(angles(rb))
        anchor=pos-np.array(BASE[:3])
        hover=anchor-z*spec.BACK
        above=hover.copy()
        above[2]=max(above[2],-.012)
        raised=anchor+(p['dx_mm']*self.x+p['dy_mm']*self.y-p['lift_mm']*down)/1000
        keys=[(0,self.start),(39,np.r_[above,wrist,op]),(51,np.r_[hover,wrist,op]),
              (70,np.r_[anchor,wrist,op]),(74,np.r_[anchor,wrist,op]),
              (95,np.r_[anchor,wrist,cl]),(100,np.r_[anchor,wrist,cl]),
              (144,np.r_[raised,wrist,cl]),(N,np.r_[raised,wrist,cl])]
        q=[]
        for (i,start),(j,end) in zip(keys,keys[1:]):
            u=np.arange(1,j-i+1,dtype=float)[:,None]/(j-i)
            q.extend((start+(end-start)*u*u*(3-2*u)).tolist())
        return self.validate(q),x.tolist()

    def trial(self,targets,mu,offset):
        self.reset(mu,offset)
        s=self.s; m,d=s.m,s.d
        z0=float(d.qpos[s.oq+2]); q0=d.qpos[s.oq+3:s.oq+7].copy()
        path=[d.qpos.copy()]
        rel=[]; contact_end=None; contact_first=None
        peak=0.; peak_grip=0.; support=0; held_contact=0; min_height=math.inf; unstable=False
        first_touch_offset=None
        for k,action in enumerate(targets,1):
            d.ctrl[s.ctrl]=action
            mj.mj_step(m,d,nstep=spec.SUBSTEPS)
            # Recompute contacts at the sampled state, rather than the start of the last internal step.
            mj.mj_forward(m,d)
            if (not np.isfinite(d.qpos).all() or abs(d.time-k*DT)>1e-5 or
                    np.linalg.norm(d.qpos[s.oq:s.oq+3]-s.rest[:3])>1. or self.penetration()>.008):
                unstable=True
                break
            if k%2==0:path.append(d.qpos.copy())
            touching,on_table,grip=grasp._contacts(s)
            peak_grip=max(peak_grip,grip)
            rise=float(d.qpos[s.oq+2])-z0
            peak=max(peak,rise)
            if touching.any():
                contact_end=round(k*DT,2)
                if contact_first is None:
                    contact_first=contact_end
                    pts=[]
                    for c in d.contact:
                        if (m.geom_bodyid[c.geom1]==s.ob and s.geom_finger[c.geom2]>=0 or
                            m.geom_bodyid[c.geom2]==s.ob and s.geom_finger[c.geom1]>=0):
                            pts.append(float((c.pos-d.xipos[s.ob])@self.y))
                    if pts:first_touch_offset=round(float(np.mean(pts))*1000,1)
            if k>=N-CHECKS:
                rel.append(quat_mat(d.xquat[s.base]).T@(d.qpos[s.oq:s.oq+3]-d.xpos[s.base]))
                support+=int(on_table)
                held_contact+=int(touching.any())
                min_height=min(min_height,rise)
        if unstable:
            path.extend([path[-1]]*(N//2+1-len(path)))
        if not rel:
            if unstable:rise=float(path[-1][s.oq+2]-z0)
            on_table=True; min_height=0.
        rel=np.asarray(rel)
        drift=float(np.linalg.norm(rel-rel[0],axis=1).max()) if len(rel)>1 else 0.
        speed=float(np.linalg.norm(rel[-1]-rel[-6])/(5*DT)) if len(rel)>=6 else 0.
        qe=path[-1][s.oq+3:s.oq+7]
        turn=float(np.degrees(2*np.arccos(np.clip(abs(qe@q0)/(np.linalg.norm(qe)*np.linalg.norm(q0)),0,1))))
        enough=min_height>=spec.RISE_SHARE*spec.LIFT
        held=bool(not unstable and enough and support==0 and held_contact==CHECKS+1 and drift<spec.DRIFT and speed<spec.SPEED)
        stage=('unstable' if unstable else 'held' if held else 'no grip after closing' if contact_end is None
               else 'lost while lifting' if held_contact<CHECKS+1 else 'table contact' if support else
               'low lift' if not enough else 'moves in the hand')
        row=dict(pad_friction=mu,start_mm=list(offset),stage=stage,held=held,clean=bool(held and turn<=spec.TURN),
                 rise_mm=round(rise*1000,2),peak_mm=round(peak*1000,2),drift_mm=round(drift*1000,2),
                 speed_mm_s=round(speed*1000,2),turn_deg=round(turn,2),on_table=bool(on_table),
                 contact_end_s=contact_end,contact_first_s=contact_first,first_touch_y_mm=first_touch_offset,
                 min_hold_mm=round(min_height*1000,2),grip_n=round(peak_grip,2),
                 hold_table_samples=support,hold_contact_samples=held_contact,hold_samples=CHECKS+1,
                 stopped_s=round(k*DT,2) if unstable else None)
        return row,np.asarray(path,dtype='<f4')
