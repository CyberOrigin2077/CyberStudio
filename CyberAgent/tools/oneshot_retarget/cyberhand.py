"""Extract both articulated hands from the pinned Apollo + CyberHand MJCF.

Only the forearm mounting transforms are replaced by the F501 trajectory.
The right forearm uses a different reference basis. All child frames keep
their native coordinates, including axes, principal inertia and mesh scales.
"""

import shutil
import xml.etree.ElementTree as ET
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from itertools import combinations

import numpy as np

from .paths import INPUTS

MODEL = "cyberhand"


ROOT = INPUTS / "assets/Apollo_CyberHand"

XML_SHA = "2cbd5e548c2076400850363b56140f8c231fbcbb1f876076b965c196022c80d1"

# The second pinned export differs only in the MJCF root's display name.
# Keep the vendor digest as the identity of the optical reference protocol.
LABELED_XML_SHA = "41a2e60a6afb132c015a5a916ba952ec42af08066cf86105560df54787365899"
ROBOT_EXPORTS = (XML_SHA, LABELED_XML_SHA)

MESH_SHA = "82037900ac7057be310eeb3eb69e7f12ffa35ec3360a2b25fbdb79e3cb2c8edc"

SIDES = ("left", "right")

PARTS = ("palm", "wrist_link", "palm_link") + tuple(
    f"finger{f}_link{k}" for f in range(1, 6) for k in range(1, 6 if f == 1 else 5)
)

CONTACT = dict(
    group="2",
    contype="4",
    conaffinity="7",
    friction="1.2 .01 .001",
    condim="4",
    solref=".004 1",
    solimp=".9 .95 .001 .5 2",
    margin=".0001",
)


def review_model(scenes_sha256, robot_sha256):
    """Identify the robot and the sealed scenes used to export a replay."""
    if robot_sha256 not in ROBOT_EXPORTS:
        raise ValueError("Expected the pinned Apollo CyberHand model")
    return dict(
        name="Apollo CyberHand",
        robotSha256=robot_sha256,
        handMeshesSha256=MESH_SHA,
        motorsPerHand=23,
        fingerContacts=True,
        scenesSha256=scenes_sha256,
    )


def files():
    robot = ROOT / "robot.xml"
    stl = sorted((ROOT / "hand_meshes").glob("P*.STL"))
    hashes = {p: sha256(p.read_bytes()).digest() for p in (robot, *stl)}
    if (
        len(stl) != 24
        or hashes[robot].hex() not in ROBOT_EXPORTS
        or sha256(b"".join(hashes[p] for p in stl)).hexdigest() != MESH_SHA
    ):
        raise ValueError("Changed Apollo CyberHand source")
    return {
        str(p.relative_to(ROOT.parents[1])): digest.hex()
        for p, digest in hashes.items()
    }


@lru_cache(maxsize=1)
def _source():
    files()
    root = ET.parse(ROOT / "robot.xml")
    return (
        {s: root.find(f".//geom[@mesh='{s}_P0']/..") for s in "LR"},
        {
            a.get("name"): a
            for a in root.findall("./asset/mesh")
            if a.get("file", "").startswith("hand_meshes/")
        },
        {a.get("joint"): a for a in root.findall("./actuator/position")},
    )


def names(side):
    return tuple(f"{side}_{side[0].upper()}_J{i}" for i in range(23))


def validate_layout(m):
    """The final four motors drive both native wrists, after the 42 fingers."""
    if m.nu != 46:
        raise ValueError("Expected 46 Apollo CyberHand actuators")
    expected = [
        name
        for part in (slice(2, None), slice(2))
        for side in SIDES
        for name in names(side)[part]
    ]
    actual = [m.joint(int(i)).name for i in m.actuator_trnid[:, 0]]
    if actual != expected:
        raise ValueError("Unexpected hand actuator order")


def _mount_right(tree):
    # A change of basis at P0 only. Rx(pi) * (w,x,y,z) = (-x,w,-z,y).
    for child in tree:
        x, y, z = map(float, child.get("pos", "0 0 0").split())
        w, i, j, k = map(float, child.get("quat", "1 0 0 0").split())
        child.set("pos", f"{x} {-y} {-z}")
        child.set("quat", f"{-i} {w} {-k} {j}")


def _tree(side):
    letter = side[0].upper()
    tree = deepcopy(_source()[0][letter])
    tree.set("pos", "0 0 0")
    tree.set("quat", "1 0 0 0")
    if side == "right":
        _mount_right(tree)
    for part, body in zip(PARTS, tree.iter("body"), strict=True):
        body.set("name", f"{side}_{part}")
    for f in range(1, 6):
        tree.find(f".//site[@name='{letter}_kp{4 * f}']").set(
            "name", f"{side}_finger{f}_tip"
        )
    for name, joint in zip(names(side), tree.iter("joint"), strict=True):
        if name != f"{side}_{joint.get('name')}":
            raise ValueError("Unexpected Apollo joint order")
        joint.set("name", name)
    return tree


def ik_model(side):
    """Fit the finger angles relative to a neutral wrist, without contact."""
    import mujoco as mj

    tree = _tree(side)
    for body in tree.iter("body"):
        for geom in body.findall("geom"):
            body.remove(geom)
        joint = body.find("joint")
        if joint is not None and joint.get("name") in names(side)[:2]:
            body.remove(joint)
    root = ET.Element("mujoco")
    ET.SubElement(root, "compiler", angle="radian")
    ET.SubElement(root, "worldbody").append(tree)
    return mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


def _contacts(parent, tree, side):
    # Keep all inter-digit, table, object and other-hand contacts. The convex
    # MCP socket intersects the palm internally even in the rest posture.
    groups = [PARTS[:3]] + [
        tuple(p for p in PARTS if p.startswith(f"finger{f}_")) for f in range(1, 6)
    ]
    pairs = [pair for group in groups for pair in combinations(group, 2)]
    pairs += [("palm_link", g[1]) for g in groups[1:]]
    for a, b in pairs:
        ET.SubElement(parent, "exclude", body1=f"{side}_{a}", body2=f"{side}_{b}")
    for body in tree.iter("body"):
        skin = body.find("geom")
        contact = deepcopy(skin)
        contact.attrib.update(CONTACT)
        body.append(contact)


def assemble(root, folder):
    """Install the two native subtrees and motors, with contact enabled."""
    _, meshes, actuators = _source()
    contact = ET.SubElement(root, "contact")
    motors = ET.SubElement(root, "actuator")
    wrist = []
    (folder / "meshes").mkdir(exist_ok=True)
    for h, side in enumerate(SIDES):
        tree = _tree(side)
        tree.set("pos", f"{0.6 * h} 0 1")
        for skin in tree.iter("geom"):
            asset = deepcopy(meshes[skin.get("mesh")])
            path = ROOT / asset.get("file")
            dest = folder / "meshes" / f"cyberhand_{path.name}"
            if not dest.exists():
                shutil.copyfile(path, dest)
            if path.read_bytes() != dest.read_bytes():
                raise ValueError("Conflicting hand mesh")
            asset.set("file", dest.relative_to(folder).as_posix())
            root.find("asset").append(asset)
        for j, joint in enumerate(tree.iter("joint")):
            name = joint.get("name")
            motor = deepcopy(actuators[name.removeprefix(side + "_")])
            motor.set("joint", name)
            # The source position actuators have ctrllimited=false. Preserve
            # that setting and use the native hinge limits as command bounds.
            motor.set("ctrlrange", joint.get("range"))
            (wrist if j < 2 else motors).append(motor)
        tree.insert(
            0,
            ET.Element(
                "joint",
                name=side + "_base_free",
                type="free",
                limited="false",
                armature="100",
                damping="0",
            ),
        )
        _contacts(contact, tree, side)
        root.find("worldbody").append(tree)
    motors.extend(wrist)


def complete(m, cmd):
    """Materialize the actual 46 targets for both prediction and sealed replay."""
    validate_layout(m)
    full = dict(cmd)
    u = full.pop("wrist_ctrl", None)
    if u is None:
        u = np.zeros((len(cmd["ctrl"]), 4))
    full["ctrl"] = np.column_stack((cmd["ctrl"], u))
    full["initial"] = np.pad(cmd["initial"], (0, 4))
    return full
