"""Build a minimal source-only kit. Training runtimes never receive an archive directory.

F501.Demonstration.v2 adds, next to the human demonstration and the first-pass IK of v1:
- ``robot_seed``: the colleague kit's kinematic seed (reference/robot_seed.npz ``apollo_qpos``,
  1175x81, same frames as the demonstration). Its first rows equal the two scene keyframes, so it is
  the default reference of lab_physics. Kinematic evidence, not a physics result.
- ``T_task_object`` / ``press_hint`` from reference/sequence.npz when present: working references
  adjusted for support and interaction, and phase hints. Not ground truth, never written into physics.
- ``DATA.md`` (the colleague's data dictionary, verbatim) and ``KIT.md`` (what this kit contains).
Never included: preview or result videos, control sequences, tuned parameters, weights.
A v1 kit keeps verifying unchanged; a new version is always built into a new directory.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
import shutil
import subprocess
from xml.etree import ElementTree as ET

import numpy as np
from . import env as E

FIELDS = ("frame", "timestamp_ns", "body55", "hand21", "T_world_head", "T_world_wrist",
          "T_world_pelvis", "T_world_cam0", "object_names", "T_world_object",
          "tactile_signal", "tactile_valid", "tactile_adc", "tactile_offset_ns",
          "foot_contact", "footing52", "apollo_pad_local")
# Working references, kept apart from the human annotation fields above.
WORKING = {"T_task_object": (1175, 23, 4, 4), "press_hint": (1175, 2)}
TASKS = {E.A: (210, 1099), E.B: (1100, 1380)}
V1 = "F501.Demonstration.v1"
KIT = "F501.Demonstration.v2"
NOTES = ("DATA.md", "KIT.md")
SEED_TOLERANCE = 1e-9  # robot_seed rows at the task first frames vs scene keyframes, rad / m
GUIDE = """# F501 示范素材包（F501.Demonstration.v2）

本目录是一次新研究可用的全部输入。数据字典见 DATA.md（同事素材包原文）；DATA.md 提到、本目录没有的文件（smplx.npz、raw_L/R.npz、layout.png、gsplat.npz、load.py、物体库、预览视频）都没有带来。

## source.npz（allow_pickle=False 读取，帧号 F206–1380，共 1175 帧）

| 字段 | 内容 | 证据类型 |
|---|---|---|
| frame、timestamp_ns、body55、hand21、T_world_head/wrist/pelvis/cam0、footing52、foot_contact、tactile_*、apollo_pad_local | 人体示范与原始标注 | human（H） |
| object_names、T_world_object | 物体的重建位姿估计 | human 派生 |
| T_task_object | 同事经支撑和交互调整的物体工作参考 | 工作参考，不是真值，不要在物理步里写回物体 |
| press_hint | 点火枪、热熔枪的阶段提示 | 工作参考，不是真值，也不是验收条件 |
| robot_seed | 同事素材包的 81 维 Apollo 运动学种子（reference/robot_seed.npz 的 apollo_qpos），与示范同帧；两个任务首帧与 scene.xml 同名关键帧逐项相同 | kinematic，不是物理结果 |
| raw_ik | 首轮 IK（F181 起算的旧映射），首帧和任务初态不一致：拉椅根部约 4 cm、点火约 14 cm | kinematic |

平台的参考动作默认用 robot_seed；reference(..., source="raw_ik") 可换回首轮 IK。DATA.md 写明种子“仅供对照或初始化”，评估“从人类参考独立重定向”的能力时不提供它；这里研究的是动力学执行，不评估重定向，所以提供。种子不是控制序列，物理执行仍由你的控制器或策略产生。

## 其他文件

scene.xml 与 apollo/、objects/ 下的模型资产；tasks.json 是两个任务的定义；ego.mp4 是原片左目在 F210–1380 的截段（不进训练机）。

验收判据写在 lab_physics.py 的文件头（协议 F501.whole-window.sim.v4，冻结）。
"""


def dependencies(xml):
    tree = ET.parse(xml)
    if any(tag.tag in ("include","plugin","extension") for tag in tree.iter()):
        raise ValueError("场景只能使用随包的显式模型资产")
    for node in tree.iter():
        if file := node.get("file"):
            rel = Path(file)
            if (rel.parts[:2] not in (("apollo","body"),("apollo","hand"),("objects","meshes")) or ".." in rel.parts
                    or rel.suffix.lower() not in (".stl",".png",".obj",".jpg",".msh")):
                raise ValueError(f"未允许的场景依赖 {file}")
            yield rel


def digest(part):
    import hashlib
    return hashlib.sha256(json.dumps(part,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def verify(root, media=False):
    root=Path(root).resolve()
    meta=E.read(root/"kit.json")
    if meta["schema"] not in (V1,KIT) or digest(meta["files"])!=meta["digest"]:
        raise ValueError("素材清单摘要不符")
    v2=meta["schema"]==KIT
    allow={"scene.xml","source.npz","tasks.json"}|{str(p) for p in dependencies(root/"scene.xml")}|(set(NOTES) if v2 else set())
    if allow!=set(meta["files"]):
        raise ValueError("目录白名单和清单不一致")
    for rel,sha in (meta["files"] | (meta["media"] if media else {})).items():
        f=root/rel
        if f.resolve()!=f or not f.is_relative_to(root) or E.sha(f)!=sha:
            raise ValueError("素材缺失或变化 "+rel)
    with np.load(root/"source.npz",allow_pickle=False) as d:
        if not v2:
            if set(d.files)!=set(FIELDS)|{"raw_ik"} or d["raw_ik"].shape!=(1175,81):
                raise ValueError("演示包必须仅包含首轮 IK 与原始标注")
            return meta
        working=meta.get("working",[])
        if not set(working)<=set(WORKING) or set(d.files)!=set(FIELDS)|{"raw_ik","robot_seed"}|set(working):
            raise ValueError("v2 演示包只能包含原始标注、首轮 IK、运动学种子和登记的工作参考")
        if d["raw_ik"].shape!=(1175,81) or d["robot_seed"].shape!=(1175,81) or not np.isfinite(d["robot_seed"]).all():
            raise ValueError("首轮 IK 或运动学种子形状不对")
        if any(d[k].shape!=WORKING[k] for k in working):
            raise ValueError("工作参考形状不对")
    return meta


def keyframe_gap(scene, seed, frame):
    """Largest |robot_seed - keyframe| over the 81 robot qpos at each task's first frame."""
    import mujoco as mj
    m=mj.MjModel.from_xml_path(str(scene))
    out={}
    for t,(a,_) in TASKS.items():
        i=int(np.flatnonzero(frame==a)[0])
        out[t]=float(np.max(np.abs(seed[i]-m.key_qpos[m.key(t).id][:81])))
    return out


def make(training,research,root):
    tr=Path(training).resolve()
    sf=tr/"Studio_F501"
    rr=Path(research).resolve()
    root=Path(root).resolve()
    if root.exists():
        raise ValueError("请指定新的素材目录，已有版本原样保留")
    tasks={t:E.read(sf/"tasks"/t/"task.json") for t in TASKS}
    for t,r in tasks.items():
        if r["id"]!=t or tuple(r["frame_inclusive"])!=TASKS[t]:
            raise ValueError("示范任务范围不匹配")
    with np.load(sf/"reference/sequence.npz",allow_pickle=False) as d:
        values={k:d[k] for k in FIELDS}
        working=sorted(k for k in WORKING if k in d.files)
        for k in working:
            if d[k].shape!=WORKING[k] or not np.isfinite(d[k]).all():
                raise ValueError("工作参考 "+k+" 形状或数值异常")
            values[k]=d[k]
    frame=values["frame"]
    with np.load(sf/"reference/robot_seed.npz",allow_pickle=False) as d:
        if not np.array_equal(d["frame"],frame) or d["apollo_qpos"].shape!=(1175,81) or not np.isfinite(d["apollo_qpos"]).all():
            raise ValueError("运动学种子与示范不同帧")
        values["robot_seed"]=d["apollo_qpos"]
    gap=keyframe_gap(sf/"assets/scene.xml",values["robot_seed"],frame)
    if max(gap.values())>SEED_TOLERANCE:
        raise ValueError(f"运动学种子首帧与任务初态不一致 {gap}")
    with (rr/"ego/timestamps.csv").open() as f:
        clock=list(csv.DictReader(f))
    if not np.array_equal(frame,np.arange(206,1381)) or not all(
        int(clock[n+129]["video_frame_0based"])==n+129 and int(clock[n+129]["nearest_F501_in_Studio"])==n
        and int(clock[n+129]["mid_exposure_ns"])==values["timestamp_ns"][i] for i,n in enumerate(frame)):
        raise ValueError("曝光时间与示范不一致")
    raw=tr/"F501/retarget/apollo_raw.npy"
    with np.load(tr/"F501/source/ref.npz",allow_pickle=False) as d:
        start=int(d["start"])
    if start!=181:raise ValueError("首轮 IK 起始帧变化")
    values["raw_ik"]=np.load(raw,allow_pickle=False)[frame-start]
    if not np.isfinite(values["raw_ik"]).all():raise ValueError("首轮 IK 不完整")
    root.mkdir(mode=0o700,parents=True)
    np.savez_compressed(root/"source.npz",**values)
    E.write(root/"tasks.json",tasks)
    shutil.copyfile(sf/"DATA.md",root/"DATA.md")
    (root/"KIT.md").write_text(GUIDE,encoding="utf-8")
    deps=set(dependencies(sf/"assets/scene.xml"))|{Path("scene.xml")}
    for rel in deps:
        target=root/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(sf/"assets"/rel,target)
    files={str(p):E.sha(root/p) for p in deps|{Path("source.npz"),Path("tasks.json")}|{Path(n) for n in NOTES}}
    origin={}
    for n,f in {"raw_ik":raw,"ego":rr/"ego/front.mp4","clock":rr/"ego/timestamps.csv",
                "annotation":sf/"reference/sequence.npz","robot_seed":sf/"reference/robot_seed.npz",
                "data_notes":sf/"DATA.md"}.items():
        origin[n]=E.sha(f)
    # Keep the raw footage on the operator's disk. Expose a local left-eye clip only.
    subprocess.run(["ffmpeg","-loglevel","error","-nostdin","-i",str(rr/"ego/front.mp4"),"-an","-vf",
                    "trim=start_frame=339:end_frame=1510,crop=1920:1200:0:0,scale=960:600,settb=519/15625,setpts=N",
                    "-frames:v","1171","-r","15625/519","-fps_mode","cfr","-c:v","libx264","-crf","17",
                    "-preset","veryfast","-threads","4","-pix_fmt","yuv420p","-movflags","+faststart",str(root/"ego.mp4")],check=True)
    n=subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=nb_frames","-of","csv=p=0",str(root/"ego.mp4")])
    if int(n)!=1171:raise ValueError("原片取段数量不符")
    E.write(root/"kit.json",dict(schema=KIT,files=files,digest=digest(files),media={"ego.mp4":E.sha(root/"ego.mp4")},
                                provenance=origin,ik_first=start,frame_offset=129,working=working,
                                reference_default="robot_seed",seed_keyframe_gap=gap))
    return verify(root,True)
