"""Build the only active grasp fixture from Wuji Hand 2.2 left, tagged 829c9aa.
The original STL surfaces double as collision hulls in MuJoCo. One geom per link.
Run this with the official hand2/hand2_2/body directory. No model downloads.
"""
import hashlib
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np

SOURCE="9276aa40127671318ffd8b381cfb21f98d0758c960734bfd3067ac8f486cb4d8"
ROOT=Path(__file__).resolve().parents[2]


def embed(mesh, directory):
    path=directory/mesh.get("file")
    raw=path.read_bytes()
    count=int.from_bytes(raw[80:84],"little")
    if len(raw) != 84 + count * 50:
        raise ValueError("Unexpected binary STL")
    tri=np.frombuffer(raw,dtype=[("normal","<f4",3),("xyz","<f4",(3,3)),("tag","<u2")],offset=84)
    v,idx=np.unique(tri["xyz"].reshape(-1,3),axis=0,return_inverse=True)
    mesh.attrib.pop("file");mesh.attrib.pop("content_type",None)
    mesh.set("vertex"," ".join(format(float(a),".9g") for a in v.flat))
    mesh.set("face"," ".join(map(str,idx.flatten().tolist())))


def generate(source):
    path=source/"mjcf/left.xml"
    if hashlib.sha256(path.read_bytes()).hexdigest()!=SOURCE:
        raise ValueError("Expected the pinned 2.2 left model")
    robot=ET.parse(path).getroot()
    root=ET.parse(Path(__file__).with_name("pinch-fixture.xml")).getroot()
    root.set("model","CyberStudio / Wuji Hand 2.2 left / pinch")
    wrist=root.find("worldbody/body[@name='wrist_base']")
    base=robot.find("worldbody/body[@name='l_mount']")
    palm=base.find("body[@name='l_wrist']")
    names={"l_mount":"left_forearm","l_wrist":"left_palm_link"}
    joints={}
    for k,b in enumerate(palm.findall("body"),1):
        for n,segment in enumerate(b.iter("body"),1):
            names[segment.get("name")]=f"left_finger{k}_"+(f"link{n}" if n<=4 else "pad")
            j=segment.find("joint")
            if j is not None:
                joints[j.get("name")]=f"left_finger{k}_joint{n}"
                j.set("name",joints[j.get("name")])
                j.set("armature",j.get("armature","0.0002"))
        tip=next(s for s in b.iter("site") if s.get("name","").endswith("_tip"))
        tip.set("name",f"left_finger{k}_tip")
    for b in base.iter("body"):
        b.set("name",names[b.get("name")]);b.set("gravcomp","1")
        visual,contact=b.findall("geom")
        if visual.get("mesh")!=contact.get("mesh") or visual.get("contype")!="0":
            raise ValueError("Review model geometry")
        b.remove(visual)
        color={"matte_black":"0.115 0.13 0.155 1","sensor_pad":"0.09 0.106 0.13 1",
               "metal_silver":"0.69 0.72 0.76 1"}[visual.get("material")]
        contact.attrib.update(name=b.get("name")+"_col",rgba=color,priority="1",friction="0.3 0.005 0.0001",condim="4",group="0")
    for mesh in robot.findall("asset/mesh"):
        embed(mesh,source/"meshes/left")
        root.find("asset").append(mesh)
    wrist.append(base)
    for ex in robot.find("contact"):
        ex.set("body1",names[ex.get("body1")]);ex.set("body2",names[ex.get("body2")])
        root.find("contact").append(ex)
    for motor in robot.find("actuator"):
        name=joints[motor.get("joint")]
        motor.set("joint",name);motor.set("name",name+"_actuator")
        root.find("actuator").append(motor)
    ET.indent(root,space=" ")
    xml=ET.tostring(root,encoding="unicode")+"\n"
    m=mj.MjModel.from_xml_string(xml)
    if m.nu!=26 or len(joints)!=20 or len(names)!=27:
        raise ValueError("Expected six wrist targets and twenty actuated finger joints")
    return xml

if __name__=="__main__":
    xml=generate(Path(sys.argv[1]))
    print(len(xml),hashlib.sha256(xml.encode()).hexdigest())
    Path(sys.argv[2]).write_text(xml)
