#!/usr/bin/env python3
"""Render one saved object condition in a fresh process with the exact local judge."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cyberstudio import object_trial as objects
from cyberstudio.attributes import matrix, spec, library, picking, scene as geometry
import numpy as np
import mujoco as mj
import xml.etree.ElementTree as ET
from cyberstudio.attributes.grasp import FRAME, plan, rollout
from cyberstudio.play.clip import _write_ffmpeg


def render(slug, run, index, out):
    result = objects._read(slug, run)
    if not 0 <= index < len(result["trials"]):
        raise ValueError("Unknown trial")
    original = result["trials"][index]
    definition = next(a for a in spec.ATTRIBUTES if a["id"] == result["attribute"])
    scene, grip = picking.plan_for(slug, definition, (result["depth_mm"], result["squeeze_mm"]))
    poses = []
    replay = rollout(scene, grip, original["pad_friction"],
                     tuple(mm/1000 for mm in original["start_mm"]), every=2, poses=poses)
    if any(replay[k] != original.get(k) for k in replay):
        raise ValueError("Replay diverged from the measured trial")
    # Visual triangles cannot affect the collision queries, the plan or the result.
    root, files = library.render_xml(slug, geometry.build_xml(scene.obj))
    table = root.find("worldbody/geom[@name='table']")
    tex = library.LIVE / "table.png"
    if tex.is_file():
        assets = root.find("asset")
        ET.SubElement(assets,"texture",dict(type="2d",name="oak",file="wood.png"))
        ET.SubElement(assets,"material",dict(name="studio",texture="oak",texrepeat="3 3",
                                              specular=".1",shininess=".25",emission=".35"))
        files["wood.png"] = tex.read_bytes()
        table.set("material","studio")
    root.find("visual/global").set("fovy","35")
    ET.SubElement(root.find("visual"),"quality",dict(shadowsize="2048",offsamples="4"))
    model=mj.MjModel.from_xml_string(ET.tostring(root,encoding="unicode"),assets=files)
    data=mj.MjData(model)
    model.body_pos[scene.base]=scene.m.body_pos[scene.base]
    model.body_quat[scene.base]=scene.m.body_quat[scene.base]
    camera=mj.MjvCamera()
    pts=picking.scene_for(slug)[1]["points"]
    low,high=pts.min(0),pts.max(0)
    camera.lookat[:]=(low+high)*.5+[0,0,.083]
    camera.distance=max(.40,(high[2]-low[2]+.245)*1.65, 1.52*np.linalg.norm(high[:2]-low[:2]))
    across=grip["axis"]
    camera.azimuth=float(np.degrees(np.arctan2(across[1],across[0])))+20
    camera.elevation=-34
    with mj.Renderer(model,height=540,width=864) as renderer:
        def frames():
            for q in poses:
                data.qpos[:]=q
                mj.mj_forward(model,data)
                renderer.update_scene(data,camera)
                yield renderer.render().copy()
        _write_ffmpeg(out,frames(),(864,540),round(1/(2*spec.STEP_S)),"mp4")


if __name__ == "__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--object", required=True, choices=list(objects.OBJECTS))
    ap.add_argument("--run", required=True)
    ap.add_argument("--index", required=True,type=int)
    ap.add_argument("--output", required=True,type=Path)
    args=ap.parse_args()
    render(args.object, args.run, args.index, args.output)
