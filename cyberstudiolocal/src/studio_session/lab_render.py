"""Local FK of input / saved qpos. No simulation and no historical fallbacks."""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess

import mujoco as mj
import numpy as np

from . import env as E,lab_physics as physics


def render(kit,task,path,trace=None,edits=None):
    kit=Path(kit)
    model,desc,raw=physics.reference(kit,task,edits or [])
    d=mj.MjData(model)
    if trace:
        with np.load(trace,allow_pickle=False) as z:
            poses=z["qpos"]
            fps=int(z["hz"])
        if poses.ndim!=2 or poses.shape[1]!=model.nq or fps!=50:
            raise ValueError("轨迹与场景不符")
    else:
        fps="15625/519"
        poses=np.tile(model.key_qpos[model.key(task).id],(len(raw),1))
        poses[:,:81]=raw
        with np.load(kit/"source.npz",allow_pickle=False) as z:
            idx=slice(*desc["sequence_slice"])
            objects=z["T_world_object"][idx]
            for name,offset in (("chair0",89),("igniter",81)):
                track=objects[:,list(z["object_names"]).index(name)]
                poses[:,offset:offset+3]=track[:,:3,3]
                for i,matrix in enumerate(track):
                    mj.mju_mat2Quat(poses[i,offset+3:offset+7],matrix[:3,:3].copy().reshape(9))
    if not np.isfinite(poses).all():raise ValueError("无效姿态")
    model.vis.headlight.active=1
    model.vis.headlight.ambient[:]=[.4,.43,.46]
    model.vis.headlight.diffuse[:]=[.46,.45,.43]
    model.vis.headlight.specular[:]=[.1,.1,.1]
    model.vis.global_.offwidth=800
    model.vis.global_.offheight=500
    model.vis.quality.offsamples=2
    model.vis.quality.shadowsize=1024
    opt=mj.MjvOption()
    opt.geomgroup[:]=[0,1,1,0,0,0]
    opt.sitegroup[:]=0
    camera=mj.MjvCamera()
    camera.elevation=-19
    camera.distance=3.3
    camera.azimuth=204 if task==E.B else 180
    tmp=path.with_suffix("."+str(os.getpid())+".tmp.mp4")
    try:
        with mj.Renderer(model,500,800,max_geom=3600) as renderer:
            with subprocess.Popen(["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pixel_format","rgb24",
                    "-video_size","800x500","-framerate",str(fps),"-i","pipe:0","-c:v","libx264","-pix_fmt","yuv420p",
                    "-crf","18","-preset","veryfast","-threads","3","-movflags","+faststart",str(tmp)],stdin=subprocess.PIPE) as proc:
                for q in poses:
                    d.qpos[:]=q
                    mj.mj_forward(model,d)
                    center=q[:3]*.72+q[89:92]*.28 if task==E.B else q[:3]*.65+q[81:84]*.35
                    camera.lookat[:]=[center[0],center[1],.90]
                    renderer.update_scene(d,camera=camera,scene_option=opt)
                    proc.stdin.write(renderer.render().tobytes())
                proc.stdin.close()
                if proc.wait()!=0:raise ValueError("视频编码失败")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def materialize(setup,state):
    kit=E.package()
    folder=E.run_path(state["id"])
    ref=folder/"reference.mp4"
    if not ref.exists() and not (kit/(setup["task"]+".mp4")).is_file():
        render(kit,setup["task"],ref)
    for j in state["gpu"]["jobs"]:
        if not j.get("receipt_sha"):continue
        loc=folder/j["id"]
        if E.sha(loc/"receipt.json")!=j["receipt_sha"]:raise ValueError("回执发生变化")
        rec=E.read(loc/"receipt.json")
        for key in ("initial","replay"):
            path=loc/(key+".npz")
            out=loc/(("baseline" if j["action"]=="baseline" else key)+".mp4")
            if out.is_file() or not rec.get(key+"_sha"):continue
            if E.sha(path)!=rec[key+"_sha"]:raise ValueError("回放摘要不符")
            render(kit,setup["task"],out,path)
        edits=j["request"]["config"]["edits"]
        if edits and not (loc/"candidate.mp4").is_file():
            render(kit,setup["task"],loc/"candidate.mp4",edits=edits)
    compare(folder)


def compare(folder):
    """Synchronized before/after. End as soon as either valid rollout ends."""
    state=E.read(folder/"run.json")
    fits=[folder/j["id"] for j in state["gpu"]["jobs"]
          if j["action"]=="train" and j["status"]=="completed" and (folder/j["id"]/"replay.mp4").exists()]
    if len(fits)>1:
        pair=folder/("first-vs-"+fits[-1].name+".mp4")
        if not pair.exists():
            side_by_side(fits[0]/"replay.mp4",fits[-1]/"replay.mp4",pair)
    for record in folder.glob("*/receipt.json"):
        loc=record.parent
        pair=loc/"training-comparison.mp4"
        if pair.is_file() or not all((loc/f).exists() for f in ("initial.mp4","replay.mp4")):continue
        side_by_side(loc/"initial.mp4",loc/"replay.mp4",pair)


def side_by_side(left,right,pair):
    temp=pair.with_suffix("."+str(os.getpid())+".tmp.mp4")
    try:
        subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(left),"-i",str(right),
                "-filter_complex","[0:v][1:v]hstack=inputs=2:shortest=1[v]","-map","[v]","-c:v","libx264",
                "-pix_fmt","yuv420p","-threads","3","-crf","18","-movflags","+faststart",str(temp)],check=True)
        temp.replace(pair)
    finally:temp.unlink(missing_ok=True)



if __name__=="__main__":
    from . import selection,fresh_view
    E.bind()
    sid=E.settings()["session"]
    s=selection.read(sid)
    if s and s.get("fresh") and s.get("active_run"):
        folder=E.run_path(s["active_run"])
        state=E.read(folder/"run.json")
        materialize(s,state)
        fresh_view.write(s,E.read(folder/"run.json"))
