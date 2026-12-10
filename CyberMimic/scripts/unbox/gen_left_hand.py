"""Generate a LEFT Wuji Hand 2 by mirroring the upstream right hand across the hand-frame x = 0 plane
(x is the across-palm axis: index at x = +0.025, pinky at x = -0.036).

Reflection M = diag(-1, 1, 1). For every element:
  pos            p -> M p
  quat (w,x,y,z) R -> M R M  = rotation about -M v  -> (w, x, -y, -z)
  joint axis     a -> -M a   (so the same joint angle gives the mirrored motion; ranges unchanged)
  meshes         vertices v -> M v, triangle winding flipped (keeps outward normals)
Names r_ -> l_, model wujihand2_2-right -> wujihand2_2-left. Inertias (diag + quat) follow the same rules.
Output: src/dex_supermimic/assets/resources/wuji_hand2_left/{mjcf/left.xml, meshes/left/*.STL}
"""
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import trimesh
from wuji_description import ROOT

SRC = ROOT / "hand2" / "hand2_2" / "body"
OUT = Path(__file__).resolve().parents[2] / "src" / "dex_supermimic" / "assets" / "resources" / "wuji_hand2_left"
M = np.diag([-1.0, 1.0, 1.0])


def f(v):
    return " ".join(repr(float(x)) for x in v)


def mirror_xml():
    tree = ET.parse(SRC / "mjcf" / "right.xml")
    root = tree.getroot()
    root.set("model", "wujihand2_2-left")
    root.find("compiler").set("meshdir", "../meshes/left/")
    for el in root.iter():
        for k, v in list(el.attrib.items()):
            if k in ("name", "joint", "mesh", "body1", "body2", "site") and v.startswith("r_"):
                el.set(k, "l_" + v[2:])
        if el.tag == "mesh":
            el.set("file", "l_" + el.get("file")[2:])
        if "pos" in el.attrib:
            el.set("pos", f(M @ np.array(el.get("pos").split(), float)))
        if "quat" in el.attrib:
            w, x, y, z = np.array(el.get("quat").split(), float)
            el.set("quat", f([w, x, -y, -z]))
        if "axis" in el.attrib:
            el.set("axis", f(-M @ np.array(el.get("axis").split(), float)))
        for bad in ("euler", "axisangle", "xyaxes", "zaxis", "fromto", "fullinertia"):
            assert bad not in el.attrib, f"{el.tag} has {bad}: not handled"
    (OUT / "mjcf").mkdir(parents=True, exist_ok=True)
    tree.write(OUT / "mjcf" / "left.xml")


def mirror_meshes():
    (OUT / "meshes" / "left").mkdir(parents=True, exist_ok=True)
    for p in sorted((SRC / "meshes" / "right").glob("*.STL")):
        m = trimesh.load(p, force="mesh", process=False)
        out = trimesh.Trimesh(vertices=m.vertices @ M.T, faces=m.faces[:, ::-1], process=False)
        out.export(OUT / "meshes" / "left" / ("l_" + p.name[2:]))


if __name__ == "__main__":
    mirror_xml()
    mirror_meshes()
    print("wrote", OUT)
