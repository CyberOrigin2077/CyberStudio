"""F501 domain adapter, independent of the optimizer. Never feed archived controls to MuJoCo.

参考动作
  reference(root,task,edits,source=None) 返回本任务的运动学参考，证据类型 kinematic，不是物理结果。
  默认 robot_seed：同事素材包的运动学种子，与示范同帧，两个任务首帧与 scene.xml 的同名关键帧逐项相同
  （素材构建时核对，容差 1e-9 rad/m）。source="raw_ik" 换回首轮 IK，它的首帧和关键帧不一致
  （拉椅根部约 4 cm、点火约 14 cm）。v1 素材包没有种子，自动用 raw_ik，spec["reference_source"] 如实标注。

回合时钟：探索自由，正式验收从任务起始状态开始
  config 里可选：
  - retime：整窗重新定时。一个数表示相对示范的播放速度（0.5 为放慢一倍）；或 [{"last":帧号,"speed":倍速},...]
    分段，用步态时只作用于 until_frame 之后。倍速 0.05–4。示范时长不是同事的验收标准（Studio_F501/README.md 第 12 行）。
  - episode_seconds：本回合时长（秒）。
  - start_state：从保存的中段状态起步，用 Episode.save_state() 保存；也可以 reset(state=...) 逐回合指定。
  - stop_on_success：默认 True，全部必要事件通过且末 1 s 条件成立就结束回合。
  formal=True（正式验收）时忽略 episode_seconds 与 start_state，从任务关键帧起步，成功即停，回合上限
  max(FORMAL_SECONDS[任务], 参考时长 + 0.5 s)：拉椅至少 40 s、点火（含放枪撤手）至少 60 s，不短于同事实际用时
  （拉椅段 14.72 s；点火从起步到放枪后交接 57.972 s）。不给 episode_seconds 时探索回合也用这个上限。

验收判据（PROTOCOL，冻结；标准只能收紧）。全部按 1 ms 物理子步判定，每个必要事件给 pass / fail / not_reached：
没走到的阶段记 not_reached，不记 0 或 False；first_failure 是最早失败的事件（同一时刻按下列顺序）。
  02_chair（依据：同事核心 5.12 s 双手每步均超 1 N、移动 35.93 cm、非手触椅峰值 0 N、末秒已松手椅静止，
  F501_PLAYBOOK.md 第 450 行、return_chair/soft2400_audit.json；task.json “直立拉出约 35 cm”）
    chair_moved           椅子水平位移首次超过 1 cm
    both_armrests_loaded  从 chair_moved 那个子步到位移首次达到 0.35 m 的子步（含两端），每个子步左手对左扶手、右手对右扶手的
                          法向力都 > 1 N（取子步值，不取 20 ms 窗口最大值）
    chair_pulled_upright  位移达到 0.35 m，其间椅子直立度（世界 z 与椅子 z 轴夹角余弦）每步 > 0.95
    hands_released        拉出后撤手：回合最后 1 s 每个子步手对椅子的接触力为 0
    chair_stable          最后 1 s 每个子步椅子线速度 ≤ 0.01 m/s、角速度 ≤ 0.1 rad/s、直立度 > 0.95；结束时水平位移 ≥ 0.35 m，沿目标方向 ≥ 0.30 m
    no_fall               机器人不跌倒：骨盆高度 ≥ 0.48 m 且躯干直立度 ≥ 0.20（每个控制步）
    no_nonhand_contact    全程非手部位（含腿、躯干、手臂）对椅子的接触力为 0
    no_backrest_contact   全程手对靠背的接触力为 0
    no_neighbour_contact  机器人和椅子不碰邻物：烛台与蜡烛、桌上杯瓶盘蛋糕盒子、沙发、电话、点火枪等，接触力为 0
    no_external_force     没有外力、焊接约束或在物理步之外改写状态
  01_ignite（依据：Studio_F501/DATA.md 点亮条件、task.json 的 pass_events 与 forbidden、F501_PLAYBOOK.md 第 447–448 行）
    left_lift             左手握持（拇指在接触，且中、无名、小指里至少一根在接触）时点火枪比初始高出 ≥ 2 cm
    index_on_slider       提起后食指接触扳机滑块
    wick3 / wick2 / wick1 对每根灯芯，每个子步判“扳机滑块行程 > 4 mm、食指正压在滑块上、枪尖距该灯芯 ≤ 50 mm”，
                          连续成立满 100 ms（IGNITE["dwell_s"]，按 DT 换算子步数）就锁存该灯芯点亮，时间取满足的那个子步；
                          中间有一个子步不成立计数清零。每根只锁存一次，不要求松开复位，可以扣住不放依次点。
                          必须按 3、2、1 顺序，先点了别的灯芯记为当前应点灯芯失败
    carried               提起到圆桌承重之间每个子步都保持握持（拇指在接触，且中、无名、小指里至少一根在接触），即握持不中断
    table_support         第三根点亮后点火枪由圆桌承重
    release               松手撤离：最后 1 s 每个子步左右手对枪的接触力为 0
    stable                最后 1 s 每个子步枪由圆桌支撑、线速度 ≤ 0.01 m/s、角速度 ≤ 0.1 rad/s
    no_fall               同上
    left_hand_only        全程右手不碰枪（task.json hands=["L"]）
    no_neighbour_contact  机器人和点火枪不碰烛台、蜡烛、桌上邻物、沙发、电话、椅子等，接触力为 0（含“撞倒烛台”）；
                          话筒不计入判定，只在报告里记 receiver_contact_N（用户 12-21 决定）
    no_external_force     不许外力或焊接移动点火枪，也不许在物理步之外改写状态
  回合因跌倒结束时，后续阶段记 not_reached；从任务起始状态跑满正式上限仍未发生的阶段记 fail；探索回合提前截止记 not_reached。
  只有全部 pass 才是 acceptance=pass；formal=True 的通过才把兼容字段 task_success 记为 True（sim 证据，不代表真机）。
  相对 v2 收紧的地方：v2 拉椅只要 5 个 20 ms 窗口按子步最大值双手 ≥ 1 N、外拉 ≥ 0.30 m、最后 0.5 s 手力 < 0.01 N 且每 20 ms 漂移 < 1 mm、
  只看结束时直立；点火的提起与握力峰值可以不同时出现、不查握持中断和右手、松手只看最后 0.5 s、邻物只查机器人对 93–104 号物体。
  v4 相对 v3 只改点亮（负责人 12-22 确认的判据更正）：v3 只在行程从未压下（≤ 1.5 mm）越过 4 mm 的那个子步看一次距离，
  要点下一根须先松开复位，与素材包 DATA.md“自行锁存首次事件”和同事扣住不放依次点三根的做法不符；v4 改为条件连续成立
  100 ms 锁存。其余判定与阈值不变。
"""
from __future__ import annotations
import json
import math
import hashlib
from pathlib import Path

import numpy as np
import mujoco as mj

if __package__:
    from .lab_program import Program, FIELDS, EXTRA
    from .lab_gait import Support, FootObservations
else:
    from lab_program import Program, FIELDS, EXTRA
    from lab_gait import Support, FootObservations

HZ=15625/519
DT=.001
SUB=20
BLOCKS=("pose","velocity","target","delta","root","object","signals","previous","future")
PROTOCOL="F501.whole-window.sim.v4"
SOURCES=("robot_seed","raw_ik")
FORMAL_SECONDS={"01_ignite":60.,"02_chair":40.}
FALL=dict(height_m=.48,torso_zz=.20)
CHAIR=dict(moved_m=.01,pull_m=.35,armrest_N=1.,directed_m=.30,upright=.95,still_mps=.01,still_radps=.1,hold_s=1.)
IGNITE=dict(lift_m=.02,stroke_m=.004,wick_m=.05,dwell_s=.1,order=(3,2,1),still_mps=.01,still_radps=.1,hold_s=1.)
HOLD=round(1./DT)
DWELL=round(IGNITE["dwell_s"]/DT)
# Candles and holders, table-top objects, sofa and telephone. The task object is added per task.
# The receiver (107) is recorded but not judged: user decision 12-21, the colleague's task lists do not
# forbid it and the kinematic seed itself starts beside it (Studio_F501/README.md: F206 overlaps it by about 13 mm).
NEIGHBOURS=tuple(range(84,90))+tuple(range(93,106))
OBSERVED=(107,)
STAGES={"02_chair":("chair_moved","both_armrests_loaded","chair_pulled_upright","hands_released","chair_stable"),
        "01_ignite":("left_lift","index_on_slider","wick3","wick2","wick1","carried","table_support","release","stable")}
RULES={"02_chair":("no_fall","no_nonhand_contact","no_backrest_contact","no_neighbour_contact","no_external_force"),
       "01_ignite":("no_fall","left_hand_only","no_neighbour_contact","no_external_force")}
EVENTS={t:STAGES[t]+RULES[t] for t in STAGES}
# Stages that are reached at one sub-step; the others are judged over a window.
REACHED={"02_chair":("chair_moved","chair_pulled_upright"),
         "01_ignite":("left_lift","index_on_slider","wick3","wick2","wick1","table_support")}


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def interval(spec):
    a,b=spec["frame_inclusive"]
    return a,b,(b-a)/HZ


def reference(root,task,edits,source=None):
    root=Path(root)
    spec=json.loads((root/"tasks.json").read_bytes())[task]
    a,b,duration=interval(spec)
    with np.load(root/"source.npz",allow_pickle=False) as data:
        if source is None:source="robot_seed" if "robot_seed" in data.files else "raw_ik"
        if source not in SOURCES:raise ValueError("参考来源只能是 "+"/".join(SOURCES))
        if source not in data.files:raise ValueError("这个素材包没有 "+source+"，请用 F501.Demonstration.v2 素材包")
        sl=slice(a-206,b-205)
        q=data[source][sl].astype(np.float64)
        if not np.array_equal(data["frame"][sl],np.arange(a,b+1)):
            raise ValueError("示范时间轴不一致")
    spec.update(reference_source=source,reference_evidence="kinematic")
    m=mj.MjModel.from_xml_path(str(root/"scene.xml"))
    if (m.nu,m.nq,m.nv)!=(74,96,93) or abs(m.opt.timestep-DT)>1e-10:
        raise ValueError("场景布局或步长改变")
    if not np.array_equal(m.jnt_qposadr[m.actuator_trnid[:,0]],np.arange(7,81)):
        raise ValueError("需要匹配执行器顺序")
    for edit in edits:
        l,h=edit["first"]-a,edit["last"]-a
        if not 0<=l<h<len(q):raise ValueError("改动超出当前任务")
        ids=np.arange(l,h+1)
        weights=np.sin(np.pi*(ids-l)/(h-l))**2
        if edit.get("body"):
            # Damped least squares position IK. Root, objects and other joints stay fixed.
            body=m.body(edit["body"]).id
            if not 1<=body<=82:raise ValueError("只可修改机器人参考")
            cols=np.array([m.joint(n).id for n in edit["chain"]])
            if len(cols)==0 or min(cols)<1 or max(cols)>74:raise ValueError("需要机器人关节链")
            d=mj.MjData(m)
            for k,t in zip(ids,weights):
                if t<1e-12:continue
                d.qpos[:81]=q[k]
                mj.mj_kinematics(m,d)
                goal=d.xpos[body]+t*np.array(edit["xyz_m"])
                jac=np.zeros((3,m.nv))
                for _ in range(18):
                    mj.mj_kinematics(m,d)
                    mj.mj_comPos(m,d)
                    error=goal-d.xpos[body]
                    if np.linalg.norm(error)<.0003:break
                    mj.mj_jacBody(m,d,jac,None,body)
                    J=jac[:,m.jnt_dofadr[cols]]
                    dq=J.T@np.linalg.solve(J@J.T+1e-4*np.eye(3),error)
                    where=m.jnt_qposadr[cols]
                    d.qpos[where]=np.clip(d.qpos[where]+np.clip(dq,-.12,.12),*m.jnt_range[cols].T)
                q[k]=d.qpos[:81]
        else:
            joint=m.joint(edit["joint"])
            col=int(joint.qposadr[0])
            if not 7<=col<81:raise ValueError("只可调整机器人的关节")
            values=q[ids,col]+weights*edit["delta_rad"]
            if ((values<joint.range[0])|(values>joint.range[1])).any():
                raise ValueError(f"{joint.name} 超出关节范围 {joint.range.tolist()}")
            q[ids,col]=values
    if not np.isfinite(q).all():raise ValueError("轨迹存在非有限值")
    return m,spec,q


def keyframe_gap(m,spec,q):
    """Largest |reference first frame - task keyframe| over the 81 robot qpos (rad / m)."""
    return float(np.max(np.abs(q[0]-m.key_qpos[m.key(spec["id"]).id][:81])))


def fk_report(m,spec,q,sample=None):
    a,b,_=interval(spec)
    n=(sample if sample is not None else a)-a
    if not 0<=n<len(q):raise ValueError(f"frame 需在 F{a}–{b}")
    d=mj.MjData(m)
    mj.mj_resetDataKeyframe(m,d,m.key(spec["id"]).id)
    d.qpos[:81]=q[n]
    mj.mj_forward(m,d)
    outliers=(q[:,7:81]<m.jnt_range[1:75,0]-1e-6)|(q[:,7:81]>m.jnt_range[1:75,1]+1e-6)
    worst=int(np.argmax(np.max(abs(np.diff(q[:,7:81],axis=0)),axis=1)))
    contacts=sorted((round(float(c.dist)*1000,2),m.body(m.geom_bodyid[c.geom1]).name,
                     m.body(m.geom_bodyid[c.geom2]).name) for c in d.contact if c.dist<0)
    return dict(frame=n+a,evidence="kinematics",limits="几何预检，物体在任务初态，不能据此判断承重或验收。",
        reference_source=spec.get("reference_source","raw_ik"),keyframe_gap=round(keyframe_gap(m,spec,q),6),
        root=q[n,:3].round(5).tolist(),body_m={k:d.body(k).xpos.round(4).tolist() for k in
        ("L_P2","L_P12","R_P2","R_P12","l_foot_link","r_foot_link","chair0","igniter")},
        contacts_mm=contacts[:6],peak_joint_step_frame=worst+a+1,
        peak_joint_step_rad=round(float(np.max(abs(q[worst+1,7:]-q[worst,7:]))),5),
        out_of_range_frames=int(outliers.any(1).sum()),
        outlier_joints=[m.joint(i+1).name for i in np.flatnonzero(outliers.any(0))],
        joints={m.joint(i).name:round(float(q[n,i+6]),5) for i in range(1,75)},
        reference_sha256=hashlib.sha256(q.tobytes()).hexdigest())


class Judge:
    """Per-substep bookkeeping of the frozen criteria. Records what happened; funnel() decides the states."""
    CHAIR=("t","disp","forward","left","right","nonhand","back","hand","neighbour","speed","spin","upright")
    IGNITE=("t","stroke","lift","thumb","fingers","index","left","right","table","neighbour","speed","spin","lights")

    def __init__(self,ep):
        self.ep=ep
        self.cols=self.CHAIR if ep.chair else self.IGNITE

    def reset(self,from_state):
        self.rows=[]
        self.t0=None
        self.from_state=from_state
        self.at={}
        self.fail={}
        self.unobserved=set()
        self.clean=0
        self.window_min=math.inf
        for w in self.ep.light:
            # Lights carried in a saved state happened before this episode was observed.
            self.at[f"wick{w}"]=self.ep.d.time
            self.unobserved.add(f"wick{w}")
        self.ep.saved=(self.ep.d.qpos.copy(),self.ep.d.qvel.copy(),self.ep.d.time)

    def reach(self,name,t):
        if name not in self.at:
            self.at[name]=t
            if self.from_state and t==self.t0:self.unobserved.add(name)

    def violate(self,name,t,value,note=""):
        if name not in self.fail:self.fail[name]=(float(t),round(float(value),6),note)

    def pair(self,key):
        m=self.ep.m
        ids=self.ep.touched.get(key)
        return " / ".join(m.body(i).name for i in ids) if ids else ""

    def untouched(self,d):
        m=self.ep.m
        q,v,t=self.ep.saved
        if (d.time!=t or not np.array_equal(d.qpos,q) or not np.array_equal(d.qvel,v)
                or np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or (m.neq and d.eq_active.any())):
            self.violate("no_external_force",d.time,1.,"物理步之外的状态改写、外力或焊接约束")

    def substep(self,d,z):
        if self.ep.chair:self._chair(d,z)
        else:self._ignite(d,z)

    def _chair(self,d,z):
        ep,C=self.ep,CHAIR
        t=d.time
        if self.t0 is None:self.t0=t
        x,y=d.qpos[89]-ep.start[0],d.qpos[90]-ep.start[1]
        disp=math.hypot(x,y)
        forward=x*ep.direction[0]+y*ep.direction[1]
        v=d.qvel[ep.chair_dof:ep.chair_dof+6]
        speed,spin=math.sqrt(v[0]**2+v[1]**2+v[2]**2),math.sqrt(v[3]**2+v[4]**2+v[5]**2)
        up=float(d.xmat[106,8])
        row=(t,disp,forward,z[0],z[1],z[2],z[3],z[4],z[12],speed,spin,up)
        self.rows.append(row)
        if z[2]>0:self.violate("no_nonhand_contact",t,z[2],self.pair("nonhand"))
        if z[3]>0:self.violate("no_backrest_contact",t,z[3])
        if z[12]>0:self.violate("no_neighbour_contact",t,z[12],self.pair("neighbour"))
        if "chair_moved" not in self.at and disp>C["moved_m"]:self.reach("chair_moved",t)
        if "chair_moved" in self.at and "chair_pulled_upright" not in self.at:
            low=min(z[0],z[1])
            self.window_min=min(self.window_min,low)
            if low<=C["armrest_N"]:self.violate("both_armrests_loaded",t,low)
            if up<=C["upright"]:self.violate("chair_pulled_upright",t,up)
            if disp>=C["pull_m"]:self.reach("chair_pulled_upright",t)
        elif "chair_pulled_upright" in self.at:
            ok=(z[4]<=0 and speed<=C["still_mps"] and spin<=C["still_radps"] and up>C["upright"]
                and disp>=C["pull_m"] and forward>=C["directed_m"])
            self.clean=self.clean+1 if ok else 0

    def _ignite(self,d,z):
        ep,I=self.ep,IGNITE
        t=d.time
        if self.t0 is None:self.t0=t
        lift=d.qpos[83]-ep.gun_z
        v=d.qvel[80:86]
        speed,spin=math.sqrt(v[0]**2+v[1]**2+v[2]**2),math.sqrt(v[3]**2+v[4]**2+v[5]**2)
        self.rows.append((t,d.qpos[88],lift,z[6],z[7],z[8],z[5],z[13],z[9],z[12],speed,spin,len(ep.light)))
        if z[13]>0:self.violate("left_hand_only",t,z[13])
        if z[12]>0:self.violate("no_neighbour_contact",t,z[12],self.pair("neighbour"))
        grip=z[6]>0 and z[7]>0
        if "left_lift" not in self.at and lift>=I["lift_m"] and grip:self.reach("left_lift",t)
        if "left_lift" not in self.at:return
        if "index_on_slider" not in self.at and z[8]>0:self.reach("index_on_slider",t)
        if "table_support" not in self.at:
            if not grip:self.violate("carried",t,min(z[6],z[7]))
            if "wick1" in self.at and z[9]>0:self.reach("table_support",t)
        else:
            ok=(z[5]<=0 and z[13]<=0 and z[9]>0 and speed<=I["still_mps"] and spin<=I["still_radps"])
            self.clean=self.clean+1 if ok else 0

    def lit(self,wick,t):
        order=IGNITE["order"]
        k=len(self.ep.light)-1
        if k>=len(order):return
        if order[k]!=wick:self.violate(f"wick{order[k]}",t,wick,f"先点亮了 {wick}")
        elif not self.fail.keys()&{f"wick{w}" for w in order[:k]}:self.reach(f"wick{wick}",t)

    def complete(self):
        return not self.fail and all(k in self.at for k in REACHED[self.ep.task]) and self.clean>=HOLD

    def funnel(self,end,full):
        """end: success / fall / limit / running. full: from the task start up to the formal cap."""
        task=self.ep.task
        rows=np.array(self.rows,dtype=float).reshape(-1,len(self.cols))
        col={k:rows[:,i] for i,k in enumerate(self.cols)}
        t_end=float(self.ep.d.time)
        pending="fail" if end=="limit" and full else "not_reached"
        out={}
        def item(name,state,at=None,value=None,note=""):
            out[name]=dict(event=name,name=name,state=state,at_s=None if at is None else round(float(at),4),
                           value=value,note=note)
        def stage(name,need=()):
            if name in self.fail:
                t,v,note=self.fail[name];return item(name,"fail",t,v,note)
            if name in self.at:
                if name in self.unobserved:
                    return item(name,"not_reached",self.at[name],note="回合从保存状态开始，事件在起点之前，未观测")
                return item(name,"pass",self.at[name])
            if any(out[k]["state"]!="pass" for k in need):return item(name,"not_reached",note="前一阶段没有通过")
            if end in ("fall","running"):return item(name,"not_reached",note="跌倒，回合提前结束" if end=="fall" else "回合尚未结束")
            item(name,pending,t_end if pending=="fail" else None,note="到正式时限仍未发生" if pending=="fail" else "回合在此前截止")
        def window(name,opened,closed):
            if name in self.fail:
                t,v,note=self.fail[name];return item(name,"fail",t,v,note)
            if out[opened]["state"]=="pass" and closed in self.at:
                return item(name,"pass",self.at[closed])
            item(name,"not_reached",note="判定窗口没有完整出现")
        def final(name,need,ok):
            if out[need]["state"]!="pass":return item(name,"not_reached",note="前一阶段没有通过")
            if end in ("fall","running"):return item(name,"not_reached",note="跌倒，回合提前结束" if end=="fall" else "回合尚未结束")
            tail=rows[col["t"]>self.at[need]][-HOLD:]
            if len(tail)<HOLD:
                return item(name,pending,t_end if pending=="fail" else None,note="承重或拉出后不足 1 s")
            good=ok(tail)
            if good.all():return item(name,"pass",t_end)
            first=float(tail[np.argmin(good),0])
            if pending=="fail" or end=="success":return item(name,"fail",first,note="最后 1 s 有子步不满足")
            item(name,"not_reached",note="回合截止时最后 1 s 尚未满足")
        k={c:i for i,c in enumerate(self.cols)}
        if self.ep.chair:
            C=CHAIR
            stage("chair_moved")
            stage("chair_pulled_upright",("chair_moved",))
            window("both_armrests_loaded","chair_moved","chair_pulled_upright")
            final("hands_released","chair_pulled_upright",lambda r:r[:,k["hand"]]<=0)
            final("chair_stable","chair_pulled_upright",lambda r:(r[:,k["speed"]]<=C["still_mps"])&(r[:,k["spin"]]<=C["still_radps"])
                  &(r[:,k["upright"]]>C["upright"])&(r[-1,k["disp"]]>=C["pull_m"])&(r[-1,k["forward"]]>=C["directed_m"]))
        else:
            I=IGNITE
            stage("left_lift")
            stage("index_on_slider",("left_lift",))
            stage("wick3",("left_lift",))
            stage("wick2",("wick3",))
            stage("wick1",("wick2",))
            stage("table_support",("wick1",))
            window("carried","left_lift","table_support")
            final("release","table_support",lambda r:(r[:,k["left"]]<=0)&(r[:,k["right"]]<=0))
            final("stable","table_support",lambda r:(r[:,k["table"]]>0)&(r[:,k["speed"]]<=I["still_mps"])&(r[:,k["spin"]]<=I["still_radps"]))
        for name in RULES[task]:
            if name in self.fail:
                t,v,note=self.fail[name];item(name,"fail",t,v,note)
            else:item(name,"pass")
        steps=[out[n] for n in EVENTS[task]]
        failed=sorted((s for s in steps if s["state"]=="fail"),key=lambda s:(s["at_s"],EVENTS[task].index(s["event"])))
        if failed:acceptance="fail"
        elif all(s["state"]=="pass" for s in steps) and end in ("success","limit"):acceptance="pass"
        else:acceptance="not_reached"
        return steps,(failed[0]["event"] if failed else None),acceptance,col


def ignition(ep,stroke,pressed,dist,t):
    """One physics sub-step of the lighting rule. dist maps wick number to the tip distance (m).
    ep.dwell[i-1] counts consecutive sub-steps the condition held for wick i; a wick latches once."""
    I=IGNITE
    on=stroke>I["stroke_m"] and pressed
    for i in I["order"]:
        ep.dwell[i-1]=ep.dwell[i-1]+1 if on and dist[i]<=I["wick_m"] else 0
        if ep.dwell[i-1]>=DWELL and i not in ep.light:
            ep.light.append(i)
            ep.judge.lit(i,t)


class Episode:
    def __init__(self,m,spec,q,config,*,formal=False):
        self.m=m
        self.d=mj.MjData(m)
        self.a,self.b,self.window=interval(spec)
        self.duration=self.window
        self.task=spec["id"]
        self.chair=self.task=="02_chair"
        self.key=m.key(self.task).id
        self.q=q
        self.cfg=config
        self.formal=formal
        self.reference_source=spec.get("reference_source","raw_ik")
        for i,name in ((90,"igniter"),(91,"ig_trigger"),(92,"room_table"),(106,"chair0")):
            if m.body(i).name!=name:raise ValueError("场景物体编号改变，判据无法对应")
        self.chair_dof=int(m.jnt_dofadr[m.joint("chair_free").id])
        self.plugin=None
        self.sensors=FootObservations(m)
        self.support=Support(m,self.d,config["gait"],q,self.a) if config.get("gait") else None
        self.gains=np.ones(74)
        for joint,gain in config.get("action_gains",{}).items():
            self.gains[m.actuator(joint).id]=gain
        self.start=m.key_qpos[self.key,89:92].copy()
        self.gun_z=float(m.key_qpos[self.key,83])
        self.goal=np.asarray(spec["T_world_target"])[:3,3]
        self.direction=(self.goal-self.start)[:2]
        self.direction/=max(.0001,np.linalg.norm(self.direction))
        self.program=Program(config["program"])
        self.controller=Program(config["controller"],(*FIELDS,*self.program.outputs,*EXTRA))
        names=[m.actuator(i).name for i in range(74)]
        self.control_ids=[names.index(n) for n in config["control_joints"]] if self.controller.outputs else []
        if self.controller.outputs and "offset" not in self.controller.outputs:
            raise ValueError("控制程序需给出 offset，单位 rad")
        self.addr=89 if self.chair else 81
        mask=np.zeros(m.nbody,bool)
        mask[list(NEIGHBOURS)+([90,91] if self.chair else [106])]=True
        self.neighbour=mask
        self.observed=np.zeros(m.nbody,bool)
        self.observed[list(OBSERVED)]=True
        self.receiver_peak=0.
        self.mover=np.zeros(m.nbody,bool)
        self.mover[1:83]=True
        self.mover[[106] if self.chair else [90,91]]=True
        self.buf=np.zeros(6)
        self.touched={}
        self.flags=[]
        self.judge=Judge(self)
        self.reset()

    def _knots(self,first):
        r=self.cfg.get("retime")
        if r is None:segs=[]
        elif isinstance(r,(int,float)) and not isinstance(r,bool):segs=[dict(last=self.b,speed=r)]
        elif isinstance(r,list):segs=[s if isinstance(s,dict) else dict(last=s[0],speed=s[1]) for s in r]
        else:raise ValueError("retime 填一个倍速，或 [{last,speed},...] 分段")
        n=self.b-self.a
        frames,times=[float(first)],[0.]
        for s in segs:
            last,speed=float(s["last"])-self.a,float(s["speed"])
            if not .05<=speed<=4:raise ValueError("retime 倍速须在 0.05–4")
            if not frames[-1]<last<=n:raise ValueError("retime 的 last 须递增，在本任务内且在步态交接帧之后")
            times.append(times[-1]+(last-frames[-1])/(HZ*speed))
            frames.append(last)
        if frames[-1]<n:
            times.append(times[-1]+(n-frames[-1])/HZ)
            frames.append(float(n))
        return np.array(times),np.array(frames)

    def _timing(self):
        first,self.base=(self.support.end-self.a,self.support.duration) if self.support else (0,0.)
        self.knots=self._knots(first)
        self.duration=self.base+float(self.knots[0][-1])

    def frame(self,delta=0):
        tm=min(self.duration,max(0.,self.d.time+delta))
        if self.support and tm<self.base:return min(self.b-self.a,self.support.reference_frame(tm))
        return min(self.b-self.a,float(np.interp(tm-self.base,*self.knots)))

    def target(self,delta=0):
        n=self.frame(delta)
        k=min(int(n),len(self.q)-2)
        return (1-n+k)*self.q[k]+(n-k)*self.q[k+1]

    def save_state(self,path=None):
        """Mid-episode state for exploration starts. Formal verification ignores it."""
        d=self.d
        out=dict(task=self.task,protocol=PROTOCOL,time=d.time,qpos=d.qpos.copy(),qvel=d.qvel.copy(),
                 ctrl=d.ctrl.copy(),qacc_warmstart=d.qacc_warmstart.copy(),lights=np.array(self.light,int),
                 dwell=self.dwell.copy())
        if path is not None:np.savez_compressed(path,**out)
        return out

    def _restore(self,state):
        m,d=self.m,self.d
        if isinstance(state,(str,Path)):
            with np.load(state,allow_pickle=False) as z:state={k:z[k] for k in z.files}
        qpos,qvel=np.asarray(state["qpos"],float),np.asarray(state["qvel"],float)
        t=float(state["time"])
        if str(state.get("task",self.task))!=self.task:raise ValueError("保存状态属于另一个任务")
        if qpos.shape!=(m.nq,) or qvel.shape!=(m.nv,) or not (np.isfinite(qpos).all() and np.isfinite(qvel).all()):
            raise ValueError("保存状态的 qpos / qvel 形状或数值不对")
        if not 0<=t or abs(t/.02-round(t/.02))>1e-6:raise ValueError("保存状态的时间须是 20 ms 控制步的整数倍")
        d.qpos[:],d.qvel[:],d.time=qpos,qvel,t
        for k in ("ctrl","qacc_warmstart"):
            if k in state:getattr(d,k)[:]=np.asarray(state[k],float)
        mj.mj_forward(m,d)
        self.light=[int(i) for i in np.asarray(state.get("lights",[]),int).ravel()]
        if not set(self.light)<={1,2,3}:raise ValueError("lights 只能是 1、2、3")
        # States saved under v3 carry last_trigger (rising edge) and no dwell; the dwell then starts from 0.
        dwell=np.asarray(state.get("dwell",np.zeros(3,int)),int).ravel()
        if dwell.shape!=(3,) or (dwell<0).any():raise ValueError("dwell 须是三根灯芯的非负连续子步数")
        self.dwell=dwell.copy()

    def reset(self,seed=None,jitter=0.,state=None):
        m,d=self.m,self.d
        mj.mj_resetDataKeyframe(m,d,self.key)
        if jitter:
            d.qpos[7:81]+=np.random.default_rng(seed).uniform(-jitter,jitter,74)
        mj.mj_forward(m,d)
        self.sensors.reset()
        self.receiver_peak=0.
        self.light=[]
        self.dwell=np.zeros(3,int)
        if self.support:self.support.reset()
        self._timing()
        if self.formal and state is not None:raise ValueError("正式验收从任务起始状态开始，不接受保存状态")
        state=None if self.formal else (state if state is not None else self.cfg.get("start_state"))
        if state is not None:self._restore(state)
        self.count=round(d.time/.02)
        self.cap_s=max(FORMAL_SECONDS[self.task],self.duration+.5)
        seconds=None if self.formal else self.cfg.get("episode_seconds")
        if seconds is not None and not 0<float(seconds)<=3600:raise ValueError("episode_seconds 须在 0–3600 s")
        end=d.time+float(seconds) if seconds else self.cap_s
        self.limit=math.ceil(end*50-1e-6)
        self.full=state is None and end>=FORMAL_SECONDS[self.task]-1e-9
        if self.plugin is not None:self.plugin.reset()
        self.prev=np.zeros(74)
        self.flags=[]
        self.ended=None
        self.last_object=d.qpos[self.addr:self.addr+3].copy()
        self.initial=d.qpos.copy()
        self.initial_time=float(d.time)
        self.judge.reset(state is not None)
        self.s=self.signals(np.zeros(14),0.)
        return self.observation()

    def contacts(self):
        m,d=self.m,self.d
        z=np.zeros(14)
        self.touched={}
        for j,c in enumerate(d.contact):
            u,v=sorted((int(m.geom_bodyid[c.geom1]),int(m.geom_bodyid[c.geom2])))
            mj.mj_contactForce(m,d,j,self.buf)
            force=max(0.,float(self.buf[0]))
            if (self.mover[u] and self.observed[v]) or (self.mover[v] and self.observed[u]):
                self.receiver_peak=max(self.receiver_peak,force)
            if (self.mover[u] and self.neighbour[v]) or (self.mover[v] and self.neighbour[u]):
                z[12]+=force
                if force>0:self.touched.setdefault("neighbour",(u,v))
            if u==0 and v in (76,82):
                z[11]+=force
                self.sensors.add(c,self.buf,c.geom1,c.geom2,m)
            if u==90 and v==92:z[9]+=force
            if u==0 or u>82:continue
            if 93<=v<=104:z[10]+=force
            if v==106:
                x,y,h=(c.pos-d.xpos[106])@d.xmat[106].reshape(3,3)
                hand=0 if 16<=u<=39 else 1 if 46<=u<=69 else 2
                if hand==2:
                    z[2]+=force
                    if force>0:self.touched.setdefault("nonhand",(u,v))
                elif -.4<=x<=-.06 and abs(y)<=.37 and .3<=h<=.5:z[3]+=force
                elif -.3<=x<=.32 and .06<=h<=.3 and (
                        (hand==0 and .12<=y<=.37) or (hand==1 and -.37<=y<=-.1)):
                    z[hand]+=force
                if hand!=2:z[4]+=force
            if v in (90,91) and 16<=u<=39:
                z[5]+=force
                if 19<=u<=23:z[6]+=force
                if 28<=u<=39:z[7]+=force
                if v==91 and 24<=u<=27:z[8]+=force
            if v in (90,91) and 46<=u<=69:z[13]+=force
        return z

    def signals(self,z,effort):
        d=self.d
        target=self.target()
        obj=d.qpos[self.addr:self.addr+3]
        change=obj-self.last_object
        root=np.linalg.norm(d.qpos[:3]-target[:3])
        err=d.qpos[7:81]-target[7:]
        error=np.mean(err**2)
        upright=float(d.xmat[1,8])
        wick=d.site("wick"+str(max(1,3-len(self.light)))).xpos
        dist=np.linalg.norm(wick-d.site("ignition_tip").xpos)
        out=dict(phase=min(1.,d.time/self.duration),time=d.time,height=d.qpos[2],
                 upright=upright,balance=np.exp(-8*(1-upright)**2-4*(d.qpos[2]-target[2])**2),
                 tracking=np.exp(-5*error-3*root**2),pose_error=math.sqrt(error),root_error=root,
                 speed_error=np.linalg.norm(d.qvel[:3]-(self.target(.02)[:3]-target[:3])/.02),
                 left_error=np.linalg.norm(err[6:34]),right_error=np.linalg.norm(err[34:62]),
                 effort=effort,left_load=z[0],right_load=z[1],nonhand_load=z[2],back_load=z[3],
                 displacement=np.linalg.norm((obj-self.start)[:2]) if self.chair else 0.,
                 forward=np.dot((obj-self.start)[:2],self.direction) if self.chair else 0.,
                 tilt=1.-d.xmat[106,8],stable=float(np.linalg.norm(change)<.001),
                 grip=min(z[6],z[7]),trigger=d.qpos[88]*1000,index_load=z[8],wick_distance=dist,
                 lights=len(self.light),on_table=z[9],object_error=np.linalg.norm(obj-self.goal),
                 bent=1.-d.xmat[self.m.body("torso_link").id,8],drift=np.linalg.norm(change),foot_load=z[11])
        out={k:float(v) for k,v in out.items()}
        out.update(ref_frame=self.a+self.frame(),**self.sensors.values(self.m,d,self.support,target))
        out.update(self.program(out))
        return out

    def observation(self):
        q=self.d.qpos
        v=self.d.qvel
        t=self.target()
        chunks=dict(pose=q[7:81],velocity=v[6:80],target=t[7:],delta=t[7:]-q[7:81],
                    root=np.r_[q[:7],v[:6]],object=np.r_[q[81:],v[80:]],previous=self.prev,
                    future=self.target(self.cfg["lookahead"]) [7:],
                    signals=[self.s[k] for k in self.cfg["features"]])
        obs=np.concatenate([chunks[k] for k in self.cfg["observe"]]).astype(np.float32)
        if not np.isfinite(obs).all():raise ValueError("观测非有限")
        return obs

    def step(self,action):
        m,d=self.m,self.d
        target=self.target(.02)[7:]
        u=target.copy() if self.cfg["action_space"]=="residual" else (m.jnt_range[1:75].mean(1))
        u+=np.asarray(action)*self.cfg["action_scale"]*self.gains
        for i in self.control_ids:
            u[i]+=self.controller(dict(self.s,q=d.qpos[7+i],dq=d.qvel[6+i],target=target[i],
                                      index=i,previous=self.prev[i],frame=self.a+self.frame()))["offset"]
        if self.plugin is not None:
            u+=self.plugin.offset(d,self.s,target,np.asarray(action))
        self.judge.untouched(d)
        residual=u-target
        if not self.support:d.ctrl[:]=np.clip(u,*m.jnt_range[1:75].T)
        self.sensors.reset()
        self.prev=action.copy()
        z=np.zeros(14)
        for _ in range(SUB):
            if self.support:
                d.ctrl[:]=np.clip(self.support.apply(u,residual),*m.jnt_range[1:75].T)
            mj.mj_step(m,d)
            self.sensors.count+=1
            force=self.contacts()
            z=np.maximum(z,force)
            if not self.chair:
                tip=d.site("ignition_tip").xpos
                ignition(self,d.qpos[88],force[8]>0,
                         {i:np.linalg.norm(d.site(f"wick{i}").xpos-tip) for i in IGNITE["order"]},d.time)
            self.judge.substep(d,force)
        self.count+=1
        if not np.isfinite(d.qpos).all() or abs(d.time-self.count*.02)>.0001:
            raise ValueError("物理积分异常，停止并保留诊断")
        self.s=self.signals(z,float(np.mean(action**2)))
        self.last_object=d.qpos[self.addr:self.addr+3].copy()
        fall=bool(d.qpos[2]<FALL["height_m"] or d.xmat[1,8]<FALL["torso_zz"])
        if fall:self.judge.violate("no_fall",d.time,d.qpos[2])
        success=self.judge.complete() and (self.formal or self.cfg.get("stop_on_success",True))
        stop=fall or self.count>=self.limit or success
        if stop and self.ended is None:self.ended="fall" if fall else "success" if success else "limit"
        reward=sum(v*self.s[k] for k,v in self.cfg["reward"].items())
        if not math.isfinite(reward):raise ValueError("回报非有限")
        self.flags.append((self.s.copy(),z.tolist(),float(d.qpos[83]),fall))
        self.saved=(d.qpos.copy(),d.qvel.copy(),d.time)
        return self.observation(),float(reward),stop,fall

    def report(self):
        n=lambda x:round(float(x),5)
        end=self.ended or "running"
        steps,first,acceptance,col=self.judge.funnel(end,self.full)
        out=dict(protocol=PROTOCOL,formal=self.formal,reference_source=self.reference_source,
                 start_s=n(self.initial_time),
                 limit_s=n(self.limit*.02),formal_cap_s=n(self.cap_s),end_reason=end,from_state=self.judge.from_state,
                 funnel=steps,first_failure=first,acceptance=acceptance,
                 control_steps=self.count,seconds=n(self.d.time),last_frame=int(self.a+self.frame()),
                 complete_window=end in ("limit","success"),fallen=end=="fall",evidence="sim")
        out["window_seconds"]=n(self.duration)
        if not self.flags:
            out.update(task_success=False,review="回合还没有运行")
            return out
        states,forces,gun,fall=zip(*self.flags)
        a=np.array(forces)
        def column(k):return np.array([s[k] for s in states])
        out.update(final_height=n(column("height")[-1]),peak_root_error=n(max(column("root_error"))),
                   max_nonhand_load=n(max(a[:,2])),neighbour_contact_N=n(max(a[:,10])),
                   neighbour_contact_all_N=n(max(a[:,12])),receiver_contact_N=n(self.receiver_peak))
        out["max_left_fz"]=n(max(column("left_fz")))
        out["max_right_fz"]=n(max(column("right_fz")))
        out["peak_com_error"]=n(max(column("com_error")))
        out["max_support_slip"]=n(max(max(column("left_slip")),max(column("right_slip"))))
        out["last_step"]=int(states[-1]["step_number"])
        state={s["event"]:s["state"] for s in steps}
        J=self.judge
        last=lambda k,dur=1.:col[k][col["t"]>col["t"][-1]-dur+1e-9] if len(col["t"]) else np.zeros(0)
        peak=lambda x:n(np.max(x)) if len(x) else None
        if self.chair:
            both=(a[:,0]>=1)&(a[:,1]>=1)
            s0,s1=J.at.get("chair_moved"),J.at.get("chair_pulled_upright")
            window=(col["t"]>=s0)&(col["t"]<=(s1 if s1 is not None else math.inf)) if s0 is not None else np.zeros(len(col["t"]),bool)
            loaded=(np.minimum(col["left"],col["right"])>CHAIR["armrest_N"])&window
            out.update(left_peak_N=n(max(a[:,0])),right_peak_N=n(max(a[:,1])),
                       both_loaded_windows=int(both.sum()),peak_backrest_N=n(max(a[:,3])),
                       directed_pull_m=n(column("forward")[-1]),final_error_m=n(column("object_error")[-1]),
                       final_upright=n(1-column("tilt")[-1]),
                       stable_after_release=state["hands_released"]=="pass" and state["chair_stable"]=="pass",
                       pull_start_s=None if s0 is None else n(s0),pull_end_s=None if s1 is None else n(s1),
                       pull_window_s=n(s1-s0) if s0 is not None and s1 is not None else None,
                       pull_substeps=int(window.sum()),both_loaded_substeps=int(loaded.sum()),
                       min_armrest_N_in_pull=n(J.window_min) if math.isfinite(J.window_min) else None,
                       max_displacement_m=peak(col["disp"]),final_displacement_m=n(col["disp"][-1]) if len(col["t"]) else None,
                       last_second_hand_N=peak(last("hand")),last_second_speed_mps=peak(last("speed")),
                       last_second_spin_radps=peak(last("spin")),reference_lines=dict(colleague_pull_m=.3593,
                       colleague_core_both_loaded_s=5.12,colleague_nonhand_peak_N=0.))
        else:
            seen=lambda k:None if k not in J.at or k in J.unobserved else n(J.at[k])
            out.update(lights=list(self.light),light_times_s=[seen(f"wick{w}") for w in IGNITE["order"]],
                       max_trigger_mm=n(max(column("trigger"))),left_grip_peak_N=n(max(column("grip"))),
                       max_lift_m=n(max(gun)-self.gun_z),
                       released=state["release"]=="pass" and state["stable"]=="pass",
                       lift_s=seen("left_lift"),table_support_s=seen("table_support"),
                       final_object_error_m=n(column("object_error")[-1]),
                       last_second_hand_N=peak(np.maximum(last("left"),last("right"))) if len(col["t"]) else None,
                       last_second_speed_mps=peak(last("speed")),last_second_spin_radps=peak(last("spin")),
                       reference_lines=dict(colleague_light_times_s=[15.828,17.436,20.158],colleague_place_error_mm=6.71))
        if acceptance=="pass":
            out["task_success"]=True if self.formal else None
            out["review"]="正式判据全部通过（sim 证据，单次仿真，不代表真机）" if self.formal else "探索回合按正式判据全部通过，正式结论以 formal 复验为准"
        else:
            out["task_success"]=False
            out["review"]=(f"最早失败：{first}" if first else "有必要事件没有走到，见 funnel")
        return out
