"""Generate the cyberDexV1 tendon hand (company hand) as MuJoCo MJCF for the RL tasks (phaseK2 D0, 2026-12-08).

Source: resources/cyberdex_v1/src/{cyberDexV1.urdf, meshes/*.STL, limits.yaml} (copied from ~/桌面/cyberDexV1 and
~/research/tendon_hand/alignment/hand_v1/limits.yaml; the user confirmed the V1 URDF, limits are PLACEHOLDERS).

Hand frame (root body = forearm P0): fingers +x, fingers flex toward +y (palm normal +y), thumb / index side +z.
fingers x palm-normal = +z = thumb side -> by the right-hand rule this URDF is a RIGHT hand (checked numerically and
in renders, 2026-12-08), so: right = URDF, left = mirror across the hand-frame z = 0 plane.

What the RL model changes w.r.t. the URDF (kinematics, masses, inertias unchanged):
- the hand's own wrist joints J0/J1 are removed (locked at 0): the floating 6-DoF wrist replaces them for now;
- names follow the Wuji task convention so the task code can be shared: <side>_palm_link (P2),
  <side>_finger1_link1..5 / joint1..5 (thumb J2..J6), <side>_finger2..5_link1..4 / joint1..4 (index..little:
  mcp flex, mcp abd, pip, dip), tip sites <side>_finger<k>_tip;
- joint position servos (no tendon transmission yet, user decision): kp/kv/force are placeholders;
- collision: one mesh geom per body (contype/conaffinity 1), all body pairs inside one hand excluded (the convex
  hulls of palm and folded thumb overlap 20-30 mm at zero), visual geoms do not collide.
Run on g5090: .venv/bin/python scripts/cyberdex/gen_cyberdex.py
"""
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco
import numpy as np
import trimesh
import yaml

ROOT = Path(__file__).resolve().parents[2] / "src" / "dex_supermimic" / "assets" / "resources" / "cyberdex_v1"
SRC = ROOT / "src"

FINGERS = {1: ["J2", "J3", "J4", "J5", "J6"], 2: ["J7", "J8", "J9", "J10"], 3: ["J11", "J12", "J13", "J14"],
           4: ["J15", "J16", "J17", "J18"], 5: ["J19", "J20", "J21", "J22"]}
# fingertip pad points in the distal body frame (farthest mesh vertex from the joint, see D0 notes)
TIPS = {1: (0.0055, 0.0279, -0.0025), 2: (0.0246, -0.0032, -0.0024), 3: (0.0246, -0.0032, -0.0023),
        4: (0.0248, -0.0017, -0.0024), 5: (0.0219, -0.0031, 0.0014)}
# servo placeholders (Wuji kp is 0.2-0.7, force 0.2-2 N m; deck: 1 kg fingertip payload ~ 1 N m at the MCP)
SERVO = {"mcp_flex": (1.5, 0.06, 1.5), "abd": (1.0, 0.04, 0.5), "distal": (0.8, 0.03, 0.6),
         "thumb_base": (1.0, 0.04, 1.0), "thumb": (0.8, 0.03, 0.6)}
ARMATURE, DAMPING = 2e-4, 0.01  # same order as Wuji (armature 2e-4); stable with kp ~1 at dt 5 ms


def servo_class(f, k):
    if f == 1:
        return "thumb_base" if k <= 2 else "thumb"
    return {1: "mcp_flex", 2: "abd"}.get(k, "distal")


def limits():
    Y = yaml.safe_load((SRC / "limits.yaml").read_text())
    out = dict(Y["wrist"]); out.update(Y["thumb"])
    for f in Y["fingers"].values():
        out.update(f)
    return out


def build_right() -> str:
    s = (SRC / "cyberDexV1.urdf").read_text()
    s = re.sub(r'package://[^/"]+/meshes/', "", s)
    s = re.sub(r"(<robot[^>]*>)", r'\1<mujoco><compiler meshdir="%s/" balanceinertia="true" discardvisual="false" fusestatic="false"/></mujoco>'
               % (SRC / "meshes"), s, count=1)
    spec = mujoco.MjSpec.from_string(s)
    spec.modelname = "cyberdex_v1-right"
    L = limits()
    for j in list(spec.joints):
        if j.name in ("J0", "J1"):
            spec.delete(j)
            continue
        lo, hi = L[j.name]
        j.limited = mujoco.mjtLimited.mjLIMITED_TRUE
        j.range = [np.deg2rad(lo), np.deg2rad(hi)]
        j.armature, j.damping, j.frictionloss = ARMATURE, [DAMPING, 0.0, 0.0], 0.0
    jmap = {}
    for f, js in FINGERS.items():
        for k, jn in enumerate(js, 1):
            jmap[jn] = (f, k)
    bmap = {"P0": "right_forearm", "P1": "right_wrist_link", "P2": "right_palm_link"}
    for b in spec.bodies:
        if b.name in bmap or b.name == "world":
            continue
        jn = [j.name for j in b.joints]
        assert len(jn) == 1 and jn[0] in jmap, (b.name, jn)
        f, k = jmap[jn[0]]
        bmap[b.name] = f"right_finger{f}_link{k}"
    for b in spec.bodies:
        if b.name == "world":
            continue
        old = b.name
        b.name = bmap[old]
        cols = [g for g in b.geoms if g.group != 1]
        vis = [g for g in b.geoms if g.group == 1]
        assert len(cols) <= 1 and len(vis) <= 1, old
        for g in vis:
            g.contype, g.conaffinity = 0, 0
        for g in cols:
            g.contype, g.conaffinity = 1, 1
            g.name = b.name + "_col"
    for j in spec.joints:
        f, k = jmap[j.name]
        j.name = f"right_finger{f}_joint{k}"
    for f, p in TIPS.items():
        n = len(FINGERS[f])
        spec.body(f"right_finger{f}_link{n}").add_site(name=f"right_finger{f}_tip", pos=p, size=[0.004] * 3,
                                                       rgba=(1, 0, 0, 0.6), group=4)
    for f, js in FINGERS.items():
        for k in range(1, len(js) + 1):
            kp, kv, fr = SERVO[servo_class(f, k)]
            jn = f"right_finger{f}_joint{k}"
            a = spec.add_actuator(name=jn + "_actuator", target=jn, trntype=mujoco.mjtTrn.mjTRN_JOINT)
            a.set_to_position(kp=kp, kv=kv)
            a.forcelimited = mujoco.mjtLimited.mjLIMITED_TRUE
            a.forcerange = [-fr, fr]
            a.ctrllimited = mujoco.mjtLimited.mjLIMITED_TRUE
            a.ctrlrange = spec.joint(jn).range
    names = [b.name for b in spec.bodies if b.name != "world"]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            spec.add_exclude(bodyname1=names[i], bodyname2=names[j])
    spec.compile()
    xml = spec.to_xml()
    return xml.replace(str(SRC / "meshes") + "/", "../meshes/right/")


def f(v):
    return " ".join(repr(float(x)) for x in v)


M = np.diag([1.0, 1.0, -1.0])  # mirror across the hand-frame z = 0 plane (z = across the palm)


def mirror(xml: str) -> str:
    root = ET.fromstring(xml)
    root.set("model", "cyberdex_v1-left")
    for el in root.iter():
        for k, v in list(el.attrib.items()):
            if k in ("name", "joint", "body1", "body2", "site", "target", "bodyname1", "bodyname2") and "right_" in v:
                el.set(k, v.replace("right_", "left_"))
        if el.tag == "compiler" and "meshdir" in el.attrib:
            el.set("meshdir", "../meshes/left/")
        if "pos" in el.attrib:
            el.set("pos", f(M @ np.array(el.get("pos").split(), float)))
        if "quat" in el.attrib:
            w, x, y, z = np.array(el.get("quat").split(), float)
            v = -M @ np.array([x, y, z])
            el.set("quat", f([w, *v]))
        if "axis" in el.attrib:
            el.set("axis", f(-M @ np.array(el.get("axis").split(), float)))
        for bad in ("euler", "axisangle", "xyaxes", "zaxis", "fromto", "fullinertia"):
            assert bad not in el.attrib, f"{el.tag} has {bad}: not handled"
    return ET.tostring(root, encoding="unicode")


def main():
    for side in ("right", "left"):
        (ROOT / "meshes" / side).mkdir(parents=True, exist_ok=True)
    (ROOT / "mjcf").mkdir(parents=True, exist_ok=True)
    for p in sorted((SRC / "meshes").glob("*.STL")):
        shutil.copy(p, ROOT / "meshes" / "right" / p.name)
        m = trimesh.load(p, force="mesh", process=False)
        trimesh.Trimesh(vertices=m.vertices @ M.T, faces=m.faces[:, ::-1], process=False).export(ROOT / "meshes" / "left" / p.name)
    xr = build_right()
    (ROOT / "mjcf" / "right.xml").write_text(xr)
    (ROOT / "mjcf" / "left.xml").write_text(mirror(xr))
    for side in ("right", "left"):
        m = mujoco.MjModel.from_xml_path(str(ROOT / "mjcf" / f"{side}.xml"))
        print(side, "nbody", m.nbody, "njnt", m.njnt, "nu", m.nu, "ngeom", m.ngeom, "mass %.3f kg" % m.body_subtreemass[1])


if __name__ == "__main__":
    main()
