"""Batch FK for a whole demonstration interval. Diagnostic geometry only."""
from __future__ import annotations

import hashlib
import numpy as np
import mujoco as mj

if __package__:
    from .lab_physics import HZ
else:
    from lab_physics import HZ


def scan(m,spec,q,first=None,last=None,joints=None,points=10):
    a,b=spec["frame_inclusive"]
    first=a if first is None else first
    last=b if last is None else last
    if not a<=first<=last<=b:raise ValueError("扫描窗口超出示范")
    joints=list(dict.fromkeys(joints or []))
    cols=[int(m.joint(n).qposadr[0]) for n in joints]
    if any(k<7 or k>=81 for k in cols):raise ValueError("只接受机器人关节名")
    take=set(np.linspace(first,last,points).round().astype(int))
    d=mj.MjData(m)
    mj.mj_resetDataKeyframe(m,d,m.key(spec["id"]).id)
    rows=[]
    peak={}
    by_pair={}
    path=0.
    prev=None
    soles=[m.body(n).id for n in ("l_foot_link","r_foot_link")]
    times={}
    for f in range(first,last+1):
        d.qpos[:81]=q[f-a]
        mj.mj_forward(m,d)
        v=d.qpos[:81]
        if prev is not None:
            change=np.abs(v[7:]-prev[7:])
            k=int(np.argmax(change))
            speed=float(np.linalg.norm(v[:2]-prev[:2]))
            path+=speed
            for key,x,n in (("joint_speed_rad_s",change[k]*HZ,m.joint(k+1).name),("root_speed_m_s",speed*HZ,"root")):
                if key not in peak or peak[key]["value"]<x:
                    peak[key]={"value":round(float(x),5),"frame":f,"name":n}
        prev=v.copy()
        contacts=[]
        for c in d.contact:
            if c.dist>=0:continue
            i,j=sorted((int(m.geom_bodyid[c.geom1]),int(m.geom_bodyid[c.geom2])))
            if i==0 and j not in range(1,83) or i>82:continue
            name=m.body(i).name+"/"+m.body(j).name
            depth=round(float(-1000*c.dist),3)
            p=by_pair.setdefault(name,{"first":f,"last":f,"peak_mm":0.,"at":f})
            p["last"]=f
            times.setdefault(name,set()).add(f)
            if p["peak_mm"]<depth:p.update(peak_mm=depth,at=f)
            if i!=0:contacts.append((depth,name))
        if f in take or f in (first,last):
            rows.append([f,*v[:3].round(4).tolist(),*d.xpos[soles,2].round(4).tolist(),
                         max(contacts,default=(0.,None))[0],*v[cols].round(4).tolist()])
    for k,v in by_pair.items():v["frames"]=len(times[k])
    return dict(evidence="kinematics",source=spec.get("reference_source","raw_ik")+"_or_declared_edits",reference_sha256=hashlib.sha256(q.tobytes()).hexdigest(),
          limits="所有示范帧均检查，表格为等距抽样。物体固定在任务初态，足部原点高度不代表承重。几何穿入与仿真接触力必须分开。",
          first=int(first),last=int(last),checked=int(last-first+1),root_xy_path_m=round(path,4),peaks=peak,
          deepest_body_pairs=dict(sorted(by_pair.items(),key=lambda row:-row[1]["peak_mm"])[:12]),
          columns=["frame","root_x","root_y","root_z","left_foot_z","right_foot_z","nonfloor_depth_mm",*joints],samples=rows)

