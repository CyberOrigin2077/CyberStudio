"""One CyberDex right hand on a scripted wrist, for the physics probes.

The hand is `cyberdex/right.xml` with the link surfaces of `cyberdex/meshes.npz`: the corrected export of the hand
CAD, mirrored into a right hand by `hand_model.py`. Its thumb is mounted the way the real hand's is.

The wrist is an ideal rig: a mocap target welded to a floating base, with the weight of the hand compensated.
The finger joints are the position servos of the hand model; their gains and force limits are placeholders,
scaled by `kp_scale`. Hand links collide with the objects of a probe but not with each other.

Needs mujoco and numpy. Nothing in the `cyberstudio` package imports this.
"""
from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np

HAND = Path(__file__).resolve().parent / "cyberdex"
SIDE = "right"
TIPS = [f"{SIDE}_finger{k}_tip" for k in range(1, 6)]


def quat_mul(a, b):
    r = np.zeros(4)
    mj.mju_mulQuat(r, np.asarray(a, float), np.asarray(b, float))
    return r


def quat_axis(axis, angle):
    q = np.zeros(4)
    mj.mju_axisAngle2Quat(q, np.asarray(axis, float), angle)
    return q


# Hand model frame: fingers +x, palm -y, right thumb -z. Palm down: fingers +x, palm -z, thumb +y.
PALM_DOWN = quat_axis([1, 0, 0], np.pi / 2)


def _vec(v):
    return " ".join(f"{x:.9g}" for x in v)


def hand_meshes():
    """The link surfaces as binary STL files in memory, keyed by the file names `right.xml` asks for."""
    packed, out = np.load(HAND / "meshes.npz"), {}
    for key in packed.files:
        if not key.endswith("_v"):
            continue
        name = key[:-2]
        lo, scale = packed[name + "_t"][:3], packed[name + "_t"][3]
        face = packed[name + "_f"].astype(np.int64)
        rec = np.zeros(len(face), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
        rec["v"] = (packed[key] * scale + lo)[face]
        out[name + ".stl"] = b"\0" * 80 + np.uint32(len(face)).tobytes() + rec.tobytes()
    return out


def build(world="", top="", hand_pos=(0, 0, 0.25), hand_quat=PALM_DOWN, kp_scale=1.0, timestep=0.002, integrator="implicitfast"):
    src = ET.parse(HAND / f"{SIDE}.xml").getroot()
    root = ET.Element("mujoco", model="probe")
    ET.SubElement(root, "compiler", angle="radian", autolimits="true")
    ET.SubElement(root, "option", timestep=str(timestep), cone="elliptic", impratio="10", integrator=integrator)
    root.append(src.find("asset"))
    wb = ET.SubElement(root, "worldbody")
    ET.SubElement(wb, "light", pos="0 0 2", dir="0 0 -1")
    ET.SubElement(wb, "body", name="wrist_target", mocap="true", pos=_vec(hand_pos), quat=_vec(hand_quat))
    base = ET.SubElement(wb, "body", name="wrist_base", pos=_vec(hand_pos), quat=_vec(hand_quat), gravcomp="1")
    ET.SubElement(base, "freejoint", name="wrist_free")
    ET.SubElement(base, "inertial", pos="0 0 0", mass="0.05", diaginertia="1e-4 1e-4 1e-4")
    forearm = copy.deepcopy(src.find("worldbody").find("body"))
    for b in forearm.iter("body"):
        b.set("gravcomp", "1")
    for g in forearm.iter("geom"):
        if g.get("contype") != "0":
            # The raw collision meshes of neighbouring links overlap, so the hand does not collide with itself.
            g.set("contype", "2")
            g.set("conaffinity", "0")
            g.set("condim", "4")
    base.append(forearm)
    eq = ET.SubElement(root, "equality")
    ET.SubElement(eq, "weld", body1="wrist_target", body2="wrist_base", solref="0.004 1", solimp="0.95 0.99 0.001")
    act = copy.deepcopy(src.find("actuator"))
    for a in act:
        g = float(a.get("gainprm", "1").split()[0]) * kp_scale
        bias = a.get("biasprm").split()
        a.set("gainprm", str(g))
        a.set("biasprm", f"0 {-g} {float(bias[2]) * kp_scale ** 0.5}")
    root.append(act)
    xml = ET.tostring(root, encoding="unicode")
    xml = xml.replace("</worldbody>", world + "</worldbody>").replace("</mujoco>", top + "</mujoco>")
    return mj.MjModel.from_xml_string(xml, hand_meshes())


class Rig:
    def __init__(self, world="", top="", **kw):
        self.m = m = build(world, top, **kw)
        self.d = d = mj.MjData(m)
        self.dt = m.opt.timestep
        self.hand_bodies = {i for i in range(m.nbody) if m.body(i).name.startswith(SIDE + "_")}
        self.hinges = [j for j in range(m.njnt) if m.joint(j).name.startswith(SIDE + "_finger")]
        self.qadr = {m.joint(j).name: int(m.jnt_qposadr[j]) for j in self.hinges}
        self.act = {m.joint(m.actuator_trnid[a, 0]).name: a for a in range(m.nu)}
        self.wrist_adr = int(m.jnt_qposadr[m.joint("wrist_free").id])
        self.mocap = int(m.body("wrist_target").mocapid[0])
        self.tip = {k + 1: m.site(n).id for k, n in enumerate(TIPS)}
        # Full flexion of each joint is the end of its range with the larger magnitude; joint 2 of a finger is abduction.
        self.flexed = {}
        for j in self.hinges:
            lo, hi = m.jnt_range[j]
            self.flexed[m.joint(j).name] = lo if abs(lo) > abs(hi) else hi
        mj.mj_forward(m, d)
        self._f6 = np.zeros(6)

    @staticmethod
    def finger(name):
        """(finger 1..5, joint 1..5) of a joint name."""
        return int(name.split("finger")[1][0]), int(name[-1])

    def curl(self, fraction_by_finger, thumb=None, only=None):
        """Position targets: each finger flexed by a fraction of its range, abduction held at zero.
        `only` limits the flexion of the listed fingers to these joint numbers."""
        for n, a in self.act.items():
            f, k = self.finger(n)
            if f == 1:
                if thumb is not None:
                    self.d.ctrl[a] = thumb[k - 1]
            elif k == 2 or (only and f in only and k not in only[f]):
                self.d.ctrl[a] = 0.0
            else:
                self.d.ctrl[a] = fraction_by_finger.get(f, 0.0) * self.flexed[n]

    def settle(self):
        """Start with every joint already at its target, so the run does not begin with a transient."""
        for n, a in self.act.items():
            self.d.qpos[self.qadr[n]] = self.d.ctrl[a]
        mj.mj_forward(self.m, self.d)

    def shift(self, delta):
        """Move the whole rig rigidly, before the run starts."""
        delta = np.asarray(delta, float)
        self.d.mocap_pos[self.mocap] += delta
        self.d.qpos[self.wrist_adr:self.wrist_adr + 3] += delta
        mj.mj_forward(self.m, self.d)

    def tip_pos(self, finger):
        return self.d.site_xpos[self.tip[finger]].copy()

    def wrist(self):
        return self.d.mocap_pos[self.mocap]

    def step(self):
        mj.mj_step(self.m, self.d)

    def hand_contacts(self):
        """Contacts between the hand and anything else. Forces are those acting on the hand, in the world frame."""
        m, d, out = self.m, self.d, []
        for i in range(d.ncon):
            c = d.contact[i]
            g0, g1 = int(c.geom[0]), int(c.geom[1])
            h0 = g0 >= 0 and int(m.geom_bodyid[g0]) in self.hand_bodies
            h1 = g1 >= 0 and int(m.geom_bodyid[g1]) in self.hand_bodies
            if h0 == h1:
                continue
            mj.mj_contactForce(m, d, i, self._f6)
            f = self._f6[:3]
            if f[0] <= 0:
                continue
            frame = c.frame.reshape(3, 3)
            sign = 1.0 if h1 else -1.0           # the contact normal points from side 0 to side 1
            other_geom = g0 if h1 else g1
            other_flex = int(c.flex[0] if h1 else c.flex[1])
            if other_geom >= 0:
                other = m.geom(other_geom).name
            else:
                other = mj.mj_id2name(m, mj.mjtObj.mjOBJ_FLEX, other_flex) if other_flex >= 0 else ""
            out.append({
                "pos": c.pos.copy(), "normal": sign * frame[0], "force": sign * (frame.T @ f),
                "fn": float(f[0]), "ft": float(np.hypot(f[1], f[2])), "mu": float(c.friction[0]),
                "link": m.body(int(m.geom_bodyid[g1 if h1 else g0])).name, "other": other, "dist": float(c.dist),
            })
        return out

    def snapshot(self, path, lookat=(0.1, 0, 0.05), distance=0.5, azimuth=120, elevation=-25, size=(640, 480)):
        """Debug picture of the collision scene (PPM)."""
        r = mj.Renderer(self.m, size[1], size[0])
        cam = mj.MjvCamera()
        cam.lookat[:] = lookat
        cam.distance, cam.azimuth, cam.elevation = distance, azimuth, elevation
        r.update_scene(self.d, cam)
        Path(path).write_bytes(b"P6 %d %d 255\n" % size + r.render().tobytes())
        r.close()
