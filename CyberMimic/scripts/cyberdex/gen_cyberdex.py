"""Generate the cyberDexV1 tendon hand (company hand) as MuJoCo MJCF for the RL tasks (phaseK2 D0, 2026-12-08).

Source: resources/cyberdex_v1/src/{cyberDexV1.urdf, meshes/*.STL, limits.yaml} (copied from ~/桌面/cyberDexV1 and
~/research/tendon_hand/alignment/hand_v1/limits.yaml; the user confirmed the V1 URDF, limits are PLACEHOLDERS).

HANDEDNESS (corrected 2026-12-09, user via the alignment work, ~/research/tendon_hand/alignment/LOG.md): the URDF is
a LEFT hand, palm (volar) = P2-frame +z, thumb at +y; finger flexion is -q (J9 / J17: +q). So: left = URDF,
right = mirror across the hand-frame z = 0 plane. limits.yaml is the alignment hand_v1 file (finger ranges mirrored
w.r.t. the 2026-12-08 copy) and zero_offsets.yaml the user's thumb zero (URDF J2 -0.157, J3 -1.51, J4 -2.8 rad),
baked into the body frames like alignment/hand_v1/build.py rezero() (q_new = q_urdf - offset).
MY MISTAKE (D0, 2026-12-08): I had called the URDF a right hand from "fingers bend toward +y, thumb at +z" with the
old ranges, whose +q finger flexion bends toward the real hand's BACK; the memory already said the hand is a left hand.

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


def rezero(spec):
    """alignment/hand_v1/build.py rezero(): rotate each offset joint's body about the joint axis (through the joint
    position) by the offset, so q_new = q_urdf - offset."""
    Z = yaml.safe_load((SRC / "zero_offsets.yaml").read_text()) or {}
    for b in spec.bodies:
        for j in b.joints:
            th = float(Z.get(j.name, 0.0))
            if th == 0.0:
                continue
            a = np.asarray(j.axis, float); a /= np.linalg.norm(a); p = np.asarray(j.pos, float)
            qr = np.zeros(4); mujoco.mju_axisAngle2Quat(qr, a, th)
            Rr = np.zeros(9); mujoco.mju_quat2Mat(Rr, qr); Rr = Rr.reshape(3, 3)
            q0 = np.asarray(b.quat, float); R0 = np.zeros(9); mujoco.mju_quat2Mat(R0, q0); R0 = R0.reshape(3, 3)
            qn = np.zeros(4); mujoco.mju_mulQuat(qn, q0, qr)
            b.pos = np.asarray(b.pos, float) + R0 @ (p - Rr @ p)
            b.quat = qn


def build_urdf_side(side: str = "left") -> str:
    s = (SRC / "cyberDexV1.urdf").read_text()
    s = re.sub(r'package://[^/"]+/meshes/', "", s)
    s = re.sub(r"(<robot[^>]*>)", r'\1<mujoco><compiler meshdir="%s/" balanceinertia="true" discardvisual="false" fusestatic="false"/></mujoco>'
               % (SRC / "meshes"), s, count=1)
    spec = mujoco.MjSpec.from_string(s)
    spec.modelname = f"cyberdex_v1-{side}"
    rezero(spec)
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
    bmap = {"P0": f"{side}_forearm", "P1": f"{side}_wrist_link", "P2": f"{side}_palm_link"}
    for b in spec.bodies:
        if b.name in bmap or b.name == "world":
            continue
        jn = [j.name for j in b.joints]
        assert len(jn) == 1 and jn[0] in jmap, (b.name, jn)
        f, k = jmap[jn[0]]
        bmap[b.name] = f"{side}_finger{f}_link{k}"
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
        j.name = f"{side}_finger{f}_joint{k}"
    for f, p in TIPS.items():
        n = len(FINGERS[f])
        spec.body(f"{side}_finger{f}_link{n}").add_site(name=f"{side}_finger{f}_tip", pos=p, size=[0.004] * 3,
                                                       rgba=(1, 0, 0, 0.6), group=4)
    for f, js in FINGERS.items():
        for k in range(1, len(js) + 1):
            kp, kv, fr = SERVO[servo_class(f, k)]
            jn = f"{side}_finger{f}_joint{k}"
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
    return xml.replace(str(SRC / "meshes") + "/", f"../meshes/{side}/")


def f(v):
    return " ".join(repr(float(x)) for x in v)


M = np.diag([1.0, 1.0, -1.0])  # mirror across the hand-frame z = 0 plane (z = across the palm)


def mirror(xml: str, src: str = "left", dst: str = "right") -> str:
    root = ET.fromstring(xml)
    root.set("model", f"cyberdex_v1-{dst}")
    for el in root.iter():
        for k, v in list(el.attrib.items()):
            if k in ("name", "joint", "body1", "body2", "site", "target", "bodyname1", "bodyname2") and f"{src}_" in v:
                el.set(k, v.replace(f"{src}_", f"{dst}_"))
        if el.tag == "compiler" and "meshdir" in el.attrib:
            el.set("meshdir", f"../meshes/{dst}/")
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
        shutil.copy(p, ROOT / "meshes" / "left" / p.name)  # the URDF is a LEFT hand (2026-12-09)
        m = trimesh.load(p, force="mesh", process=False)
        trimesh.Trimesh(vertices=m.vertices @ M.T, faces=m.faces[:, ::-1], process=False).export(ROOT / "meshes" / "right" / p.name)
    xl = build_urdf_side("left")
    (ROOT / "mjcf" / "left.xml").write_text(xl)
    (ROOT / "mjcf" / "right.xml").write_text(mirror(xl, "left", "right"))
    for side in ("right", "left"):
        m = mujoco.MjModel.from_xml_path(str(ROOT / "mjcf" / f"{side}.xml"))
        print(side, "nbody", m.nbody, "njnt", m.njnt, "nu", m.nu, "ngeom", m.ngeom, "mass %.3f kg" % m.body_subtreemass[1])


if __name__ == "__main__":
    main()
