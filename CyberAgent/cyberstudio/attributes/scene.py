"""
One MuJoCo model per object: the CyberDex hand of the physics level, with the same links, actuators and solver
settings, over a table, and one rigid object of the scenes that ship in the package. Needs numpy and mujoco.
"""

import json
import itertools
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict

import mujoco as mj
import numpy as np

from ..play.level import load_level
from .catalog import DATA, known_object
from .spec import OBJECT_IDS, OBJECTS

# The scenes are recorded with y up. The table here has z up.
_Y_UP_TO_Z_UP = np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]])


def quat_mat(q) -> np.ndarray:
    out = np.zeros(9)
    mj.mju_quat2Mat(out, np.asarray(q, float))
    return out.reshape(3, 3)


def mat_quat(R) -> np.ndarray:
    q = np.zeros(4)
    mj.mju_mat2Quat(q, np.asarray(R, float).reshape(9))
    return q


def load_object(object_id: str) -> Dict[str, Any]:
    """Shape, mass and friction of one object, as its scene file has them."""
    # The id can come from a request. The files are named by the entry of the list it matched.
    known = OBJECT_IDS.index(known_object(object_id))
    scene, body = OBJECTS[known]
    doc = json.loads((DATA / f"{scene}.mj.json").read_text(encoding="utf-8"))
    b = doc["bodies"][body]
    used = set(re.findall(r'mesh="([^"]+)"', b["geom"]))
    meshes = [m for m in re.findall(r"<mesh [^>]*/>", doc["assets"]) if re.search(r'name="([^"]+)"', m).group(1) in used]
    poses = json.loads((DATA / f"{scene}.poses.json").read_text(encoding="utf-8"))
    turned = np.array(poses["rotation"][0][poses["object_names"].index(body)], float).reshape(3, 3)
    return {"id": OBJECT_IDS[known], "scene": scene, "body": body, "mass": float(b["mass"]), "com": b["com"], "quat": b["quat"],
            "inertia": b["inertia"], "friction": b["friction"], "geom": b["geom"], "meshes": meshes, "floor": doc["floor"],
            "scene_quat": mat_quat(_Y_UP_TO_Z_UP @ turned)}   # how the object is turned at the start of its scene


def build_xml(obj: Dict[str, Any]) -> str:
    level = load_level()
    root = ET.fromstring(level.model_xml())
    world = root.find("worldbody")
    for child in list(world):   # the level's own piece, its holder and its floor
        if child.tag == "geom" or child.get("name") in ("object", "holder"):
            world.remove(child)
    root.remove(root.find("equality"))
    asset = root.find("asset")
    # Only the remaining hand links contribute meshes to a library trial.
    keep = {geom.get("mesh") for geom in world.iter("geom")}
    for mesh in asset.findall("mesh"):
        if mesh.get("name") not in keep:
            asset.remove(mesh)
    for m in obj["meshes"]:
        asset.append(ET.fromstring(m))
    ET.SubElement(asset, "texture", {"name": "grid", "type": "2d", "builtin": "checker", "rgb1": ".16 .2 .18", "rgb2": ".13 .17 .15", "width": "256", "height": "256"})
    ET.SubElement(asset, "material", {"name": "grid", "texture": "grid", "texrepeat": "8 8", "reflectance": "0.05"})
    ET.SubElement(world, "light", {"pos": "0.3 -0.4 1.2", "dir": "-0.2 0.3 -1", "diffuse": ".9 .9 .9"})
    ET.SubElement(world, "light", {"pos": "-0.5 0.5 1.0", "dir": "0.4 -0.4 -1", "diffuse": ".4 .4 .4"})
    ET.SubElement(world, "geom", {"name": "table", "type": "box", "size": "1 1 0.02", "pos": "0 0 -0.02", "friction": obj["floor"], "material": "grid"})
    hand = next(b for b in world.findall("body") if b.get("name") == "wrist_base")
    hand.set("pos", "0 0 0.5")
    hand.set("quat", "1 0 0 0")
    hand.find("inertial").set("pos", "0 0 0")
    body = ET.SubElement(world, "body", {"name": "object", "pos": "0 0 0.1"})
    ET.SubElement(body, "freejoint", {"name": "object_free"})
    ET.SubElement(body, "inertial", {"pos": " ".join(map(str, obj["com"])), "quat": " ".join(map(str, obj["quat"])), "mass": str(obj["mass"]),
                                     "diaginertia": " ".join(map(str, obj["inertia"]))})
    for g in ET.fromstring(f"<x>{obj['geom']}</x>"):
        for key in ("contype", "conaffinity"):
            g.attrib.pop(key, None)
        if not obj.get("library") or "friction" not in g.attrib:
            g.set("friction", obj["friction"])
        g.set("condim", "4")
        g.set("rgba", "0.95 0.62 0.72 1")
        body.append(g)
    visual = ET.SubElement(root, "visual")
    ET.SubElement(visual, "global", {"offwidth": "1280", "offheight": "960"})
    ET.SubElement(visual, "headlight", {"ambient": ".35 .35 .35", "diffuse": ".5 .5 .5"})
    return ET.tostring(root, encoding="unicode")


class Scene:
    def __init__(self, obj: Dict[str, Any]) -> None:
        self.obj = obj
        self.m = m = mj.MjModel.from_xml_string(build_xml(obj))
        self.d = mj.MjData(m)
        self.base = m.body("wrist_base").id
        self.ob = m.body("object").id
        self.oq = m.jnt_qposadr[m.joint("object_free").id]
        self.ov = m.jnt_dofadr[m.joint("object_free").id]
        self.joints = [m.joint(j).name for j in range(m.njnt) if m.joint(j).name != "object_free"]
        self.qadr = np.array([m.jnt_qposadr[m.joint(n).id] for n in self.joints])
        self.ctrl = np.array([next(i for i in range(m.nu) if m.joint(m.actuator_trnid[i, 0]).name == n) for n in self.joints])
        self.lo, self.hi = m.jnt_range[[m.joint(n).id for n in self.joints]].T
        self.tips = [m.site(f"left_finger{k}_tip").id for k in range(1, 6)]
        self.obj_geoms = np.flatnonzero(m.geom_bodyid == self.ob)
        self.table = m.geom("table").id
        self.hand_geoms = np.array([g for g in range(m.ngeom) if m.geom_bodyid[g] not in (0, self.ob)])
        # Which part of the hand a shape belongs to: 0 the thumb, 1 to 4 the fingers, 5 the palm and wrist, -1 none.
        root = {m.body(f"left_finger{k}_link1").id: k - 1 for k in range(1, 6)}
        self.geom_finger = np.full(m.ngeom, -1)
        for g in self.hand_geoms:
            b = m.geom_bodyid[g]
            while b > 0 and b not in root:
                b = m.body_parentid[b]
            self.geom_finger[g] = root.get(b, 5)
        self.rest = None
        self.rest_still = False

    def set_hand(self, pos, quat) -> None:
        self.m.body_pos[self.base] = pos
        self.m.body_quat[self.base] = quat

    def park_hand(self) -> None:
        self.set_hand((0, 0, 1.5), (1, 0, 0, 0))

    def place_object(self, dxy=(0.0, 0.0)) -> None:
        """A fresh state with the object at rest, moved by dxy on the table."""
        mj.mj_resetData(self.m, self.d)
        self.d.qpos[self.oq:self.oq + 7] = self.rest
        self.d.qpos[self.oq:self.oq + 2] += dxy

    def settle(self, seconds: float = 8.0):
        """Drop the object on the table, turned as at the start of its scene, and keep the pose it comes to rest in."""
        m, d = self.m, self.d
        self.park_hand()
        mj.mj_resetData(m, d)
        d.qpos[self.oq + 3:self.oq + 7] = self.obj["scene_quat"]
        mj.mj_forward(m, d)
        pts = self.object_points()
        d.qpos[self.oq:self.oq + 3] -= (pts[:, 0].mean(), pts[:, 1].mean(), pts[:, 2].min() - 0.002)
        d.qvel[self.ov + 3:self.ov + 5] = 0.4          # a nudge, so a pose that only balances does not count as rest
        still = 0
        for i in range(int(seconds / m.opt.timestep)):
            mj.mj_step(m, d)
            still = still + 1 if np.linalg.norm(d.qvel[self.ov:self.ov + 6]) < 2e-3 else 0
            if still > 60:
                break
            if i % 400 == 399:                         # a round piece rolls for a long time on an ideal table: slow it now and then
                d.qvel[self.ov:self.ov + 6] *= 0.2
        self.rest = d.qpos[self.oq:self.oq + 7].copy()
        self.rest_still = still > 60
        return self.rest

    def object_points(self) -> np.ndarray:
        """Vertices of the collision shapes of the object, in the world."""
        m, d = self.m, self.d
        mj.mj_kinematics(m, d)
        out = []
        for g in self.obj_geoms:
            if m.geom_type[g] == mj.mjtGeom.mjGEOM_MESH:
                mesh = m.geom_dataid[g]
                v = m.mesh_vert[m.mesh_vertadr[mesh]:m.mesh_vertadr[mesh] + m.mesh_vertnum[mesh]]
            elif m.geom_type[g] == mj.mjtGeom.mjGEOM_BOX:
                v = np.array(list(itertools.product((-1., 1.), repeat=3))) * m.geom_size[g]
            elif m.geom_type[g] == mj.mjtGeom.mjGEOM_SPHERE:
                v = np.concatenate([np.eye(3), -np.eye(3)]) * m.geom_size[g,0]
            else:   # a cylinder or a capsule: a ring of points at each end
                r, h = m.geom_size[g][0], m.geom_size[g][1]
                v = np.array([[r * np.cos(t), r * np.sin(t), z] for t in np.linspace(0, 2 * np.pi, 12, endpoint=False) for z in (-h, h)])
                if m.geom_type[g] == mj.mjtGeom.mjGEOM_CAPSULE:
                    v = np.vstack((v,[0,0,h+r],[0,0,-h-r]))
            out.append(v @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g])
        return np.concatenate(out)
