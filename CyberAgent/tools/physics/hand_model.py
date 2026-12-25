"""Builds the CyberDex v1 right hand that the physics probes run on.

    python tools/physics/hand_model.py <folder of the corrected left-hand URDF package>

The hand CAD exists as a left hand. Its first URDF export carried the thumb base turned by half a turn; the
corrected export (the sixth) mounts the thumb the way the real hand does, with the thumb resting beside the index
finger at zero. This script takes that corrected export, mirrors it across the palm plane into a right hand and
writes two files next to itself, both committed:

    cyberdex/right.xml     kinematics, joint ranges, position servos and fingertip sites (MuJoCo MJCF)
    cyberdex/meshes.npz    the link surfaces, simplified to 0.6 mm cells

Kinematics, masses and inertias are those of the export. The two wrist joints of the hand are locked, because the
probes move the wrist as a whole. Joint ranges are the placeholder ranges of the export, checked against its
geometry and not measured on a real hand. Servo gains and force limits are placeholders too.

Body and joint names follow the hand model of the CyberMimic tasks, so the same code can read both:
<side>_palm_link, <side>_finger1_link1..5 (thumb), <side>_finger2..5_link1..4 (index to little: knuckle flexion,
knuckle spread, middle joint, end joint), fingertip sites <side>_finger<k>_tip.

Needs mujoco (4.x) and numpy.
"""
from __future__ import annotations

import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np

OUT = Path(__file__).resolve().parent / "cyberdex"
SIDE = "right"
FINGERS = {1: ["J2", "J3", "J4", "J5", "J6"], 2: ["J7", "J8", "J9", "J10"], 3: ["J11", "J12", "J13", "J14"],
           4: ["J15", "J16", "J17", "J18"], 5: ["J19", "J20", "J21", "J22"]}
# kp, kv, force limit per kind of joint: placeholders of the same size as in the CyberMimic hand model
SERVO = {"mcp_flex": (1.5, 0.06, 1.5), "abd": (1.0, 0.04, 0.5), "distal": (0.8, 0.03, 0.6),
         "thumb_base": (1.0, 0.04, 1.0), "thumb": (0.8, 0.03, 0.6)}
ARMATURE, DAMPING = 2e-4, 0.01
CELL = 0.0006
MIRROR = np.diag([1.0, 1.0, -1.0])      # across the palm plane of the export (its z axis runs through the palm)


def servo_class(f, k):
    if f == 1:
        return "thumb_base" if k <= 2 else "thumb"
    return {1: "mcp_flex", 2: "abd"}.get(k, "distal")


def read_stl(path):
    raw = Path(path).read_bytes()
    n = int(np.frombuffer(raw, "<u4", 1, 80)[0])
    assert len(raw) == 84 + 50 * n, f"{path} is not a binary STL"
    rec = np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)
    return rec["v"].reshape(-1, 3).astype(float)


def stl_bytes(vert, face):
    tri = vert[face].astype("<f4")
    rec = np.zeros(len(face), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["v"] = tri
    return b"\0" * 80 + np.uint32(len(face)).tobytes() + rec.tobytes()


def simplify(corners, cell=CELL):
    """Merge the vertices that fall in one cell; drop the triangles that collapse."""
    key = np.floor(corners / cell).astype(np.int64)
    _, inverse, count = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(-1)
    vert = np.zeros((len(count), 3))
    np.add.at(vert, inverse, corners)
    vert /= count[:, None]
    face = inverse.reshape(-1, 3)
    face = face[(face[:, 0] != face[:, 1]) & (face[:, 1] != face[:, 2]) & (face[:, 0] != face[:, 2])]
    _, first = np.unique(np.sort(face, axis=1), axis=0, return_index=True)
    return vert, face[np.sort(first)]


def _f(v):
    return " ".join(repr(round(float(x), 9)) for x in v)


def mirror(xml):
    root = ET.fromstring(xml)
    for el in root.iter():
        if "pos" in el.attrib:
            el.set("pos", _f(MIRROR @ np.array(el.get("pos").split(), float)))
        if "quat" in el.attrib:
            w, x, y, z = np.array(el.get("quat").split(), float)
            el.set("quat", _f([w, *(-MIRROR @ np.array([x, y, z]))]))
        if "axis" in el.attrib:
            el.set("axis", _f(-MIRROR @ np.array(el.get("axis").split(), float)))
        for other in ("euler", "axisangle", "xyaxes", "zaxis", "fromto", "fullinertia"):
            assert other not in el.attrib, f"{el.tag} has {other}"
    return root


def main(package):
    package = Path(package)
    urdf = ET.parse(package / "urdf" / "cyberdex_v1_left_rel.urdf").getroot()
    meshes = {}
    for link in urdf.findall("link"):
        for c in link.findall("collision"):
            link.remove(c)                               # one hull per link is added below, as in the CyberMimic model
        name = link.get("name")
        file = link.find("visual/geometry/mesh").get("filename")
        meshes[name] = simplify(read_stl(package / "urdf" / file))
        link.find("visual/geometry/mesh").set("filename", name + ".stl")
    with tempfile.TemporaryDirectory() as tmp:
        for name, (v, f) in meshes.items():
            (Path(tmp) / (name + ".stl")).write_bytes(stl_bytes(v, f))
        text = ET.tostring(urdf, encoding="unicode")
        text = re.sub(r"(<robot[^>]*>)", r'\1<mujoco><compiler meshdir="%s/" balanceinertia="true" discardvisual="false" fusestatic="false"/></mujoco>' % tmp, text, count=1)
        spec = mj.MjSpec.from_string(text)
        spec.modelname = f"cyberdex_v1-{SIDE}"
        for j in list(spec.joints):
            if j.name in ("J0", "J1"):
                spec.delete(j)
                continue
            assert j.range[0] < j.range[1], j.name
            j.limited = mj.mjtLimited.mjLIMITED_TRUE
            j.armature, j.damping, j.frictionloss = ARMATURE, [DAMPING, 0.0, 0.0], 0.0
        jmap = {jn: (f, k) for f, js in FINGERS.items() for k, jn in enumerate(js, 1)}
        bmap = {"P0": f"{SIDE}_forearm", "P1": f"{SIDE}_wrist_link", "P2": f"{SIDE}_palm_link"}
        for b in spec.bodies:
            if b.name in bmap or b.name == "world":
                continue
            jn = [j.name for j in b.joints]
            assert len(jn) == 1 and jn[0] in jmap, (b.name, jn)
            bmap[b.name] = "%s_finger%d_link%d" % (SIDE, *jmap[jn[0]])
        tips = {}
        for b in spec.bodies:
            if b.name == "world":
                continue
            part, b.name = b.name, bmap[b.name]
            assert len(b.geoms) == 1, part
            g = b.geoms[0]
            g.contype, g.conaffinity, g.group = 0, 0, 1
            hull = b.add_geom(type=mj.mjtGeom.mjGEOM_MESH, meshname=g.meshname, name=b.name + "_col", rgba=g.rgba)
            hull.contype, hull.conaffinity = 1, 1
            f = re.search(r"finger(\d)_link(\d)", b.name)
            if f and int(f.group(2)) == len(FINGERS[int(f.group(1))]):
                v = meshes[part][0]
                tips[int(f.group(1))] = v[np.argmax(np.linalg.norm(v, axis=1))]      # the point farthest from the last joint
        for j in spec.joints:
            j.name = "%s_finger%d_joint%d" % (SIDE, *jmap[j.name])
        for f, p in tips.items():
            spec.body(f"{SIDE}_finger{f}_link{len(FINGERS[f])}").add_site(name=f"{SIDE}_finger{f}_tip", pos=np.round(p, 4), size=[0.004] * 3, rgba=(1, 0, 0, 0.6), group=4)
        for f, js in FINGERS.items():
            for k in range(1, len(js) + 1):
                kp, kv, limit = SERVO[servo_class(f, k)]
                jn = f"{SIDE}_finger{f}_joint{k}"
                a = spec.add_actuator(name=jn + "_actuator", target=jn, trntype=mj.mjtTrn.mjTRN_JOINT)
                a.set_to_position(kp=kp, kv=kv)
                a.forcelimited = a.ctrllimited = mj.mjtLimited.mjLIMITED_TRUE
                a.forcerange = [-limit, limit]
                a.ctrlrange = spec.joint(jn).range
        spec.compile()
        xml = spec.to_xml().replace(tmp + "/", "")
    root = mirror(xml)
    root.find("compiler").attrib.pop("meshdir", None)
    # Turn the whole hand so that its frame reads: fingers +x, palm -y, thumb -z.
    root.find("worldbody").find("body").set("quat", "0 1 0 0")
    ET.indent(root, "  ")
    OUT.mkdir(exist_ok=True)
    (OUT / f"{SIDE}.xml").write_text(ET.tostring(root, encoding="unicode") + "\n")
    packed = {}
    for name, (v, f) in meshes.items():
        v = v @ MIRROR.T
        lo = v.min(axis=0)
        scale = float((v.max(axis=0) - lo).max()) / 65535
        packed[name + "_v"] = np.round((v - lo) / scale).astype("<u2")
        packed[name + "_f"] = f[:, ::-1].astype("<u2" if len(v) < 65536 else "<u4")
        packed[name + "_t"] = np.array([*lo, scale])
    np.savez_compressed(OUT / "meshes.npz", **packed)
    print("wrote", OUT / f"{SIDE}.xml", "and meshes.npz:", sum(len(f) for _, f in meshes.values()), "triangles,",
          round((OUT / "meshes.npz").stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main(sys.argv[1])
