"""Assemble capture-derived scenes with two torque-limited articulated CyberDex hands.

The two free roots are the native forearm frames, named left_palm/right_palm.
There is no fixed frame rotation between a root pose and native source geometry.
Only these wrist roots may be prescribed externally. Every finger is integrated
with its original joint range and a finite-effort position servo. Servo gains
are engineering assumptions, independent of uncalibrated tactile ADC values.
"""

import itertools
import re
import shutil
from copy import deepcopy
from xml.etree import ElementTree as ET

import numpy as np

from .common import sha
from .paths import INPUTS

SOURCE = INPUTS / "assets/cyberdex_v1"


def fmt(values):
    return " ".join(format(float(v), ".14g") for v in np.asarray(values).ravel())


def _hands(root, folder, kp, kv):
    assets = root.find("asset")
    world = root.find("worldbody")
    contact = ET.SubElement(root, "contact")
    actuator = ET.SubElement(root, "actuator")
    for side, index in [("left", 0), ("right", 1)]:
        original = ET.parse(SOURCE / "mjcf" / f"{side}.xml").getroot()
        for mesh in original.find("asset"):
            item = deepcopy(mesh)
            src = SOURCE / "meshes" / side / item.get("file")
            name = f"v8_{side}_{item.get('name')}"
            dest = folder / "meshes" / f"{name}{src.suffix}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and sha(dest) != sha(src):
                raise ValueError(f"Conflicting static hand mesh {dest}")
            if not dest.exists():
                shutil.copyfile(src, dest)
            item.set("name", name)
            item.set("file", dest.relative_to(folder).as_posix())
            assets.append(item)
        tree = deepcopy(original.find("worldbody/body"))
        tree.set("name", side + "_palm")
        # Unobserved wrist initialization is separated from the native subtree.
        tree.set("pos", f"{index * 0.6} 0 1")
        tree.set("quat", "1 0 0 0")
        tree.insert(
            0,
            ET.Element(
                "joint",
                name=side + "_base_free",
                type="free",
                armature="100",
                damping="0",
                limited="false",
            ),
        )
        for geom in tree.iter("geom"):
            collision = geom.get("contype", "1") != "0"
            geom.set("mesh", f"v8_{side}_{geom.get('mesh')}")
            geom.set("group", "2" if collision else "1")
            geom.set("contype", "4" if collision else "0")
            geom.set("conaffinity", "7" if collision else "0")
            if collision:
                geom.set("friction", "1.2 .01 .001")
                geom.set("condim", "4")
                geom.set("solref", ".004 1")
                geom.set("solimp", ".9 .95 .001 .5 2")
                geom.set("margin", ".0001")
        # Source blanket exclusions disable cross-digit collision. Replace them
        # with intra-digit exclusions and the three rigid base assembly pairs.
        groups = [[side + "_palm", side + "_wrist_link", side + "_palm_link"]]
        for digit in range(1, 6):
            groups.append(
                [
                    b.get("name")
                    for b in tree.iter("body")
                    if re.fullmatch(
                        rf"{side}_finger{digit}_link[1-5]", b.get("name", "")
                    )
                ]
            )
        for group in groups:
            for a, b in itertools.combinations(group, 2):
                ET.SubElement(contact, "exclude", body1=a, body2=b)
        # The second link of each digit occupies the MCP socket inside
        # the convex palm hull even at neutral (5-12 mm). Exclude only
        # these mounting pairs in addition to the rigid internal groups.
        for digit in range(1, 6):
            ET.SubElement(
                contact,
                "exclude",
                body1=side + "_palm_link",
                body2=f"{side}_finger{digit}_link2",
            )
        source_actuators = {a.get("joint"): a for a in original.find("actuator")}
        for joint in tree.iter("joint"):
            name = joint.get("name")
            if name.endswith("_base_free"):
                continue
            item = source_actuators[name]
            limit = item.get("forcerange")
            if item.get("forcelimited") != "true" or limit is None:
                raise ValueError(f"Missing native effort bound {name}")
            ET.SubElement(
                actuator,
                "position",
                name=name + "_actuator",
                joint=name,
                kp=str(kp),
                kv=str(kv),
                ctrllimited="true",
                ctrlrange=joint.get("range"),
                forcelimited="true",
                forcerange=limit,
            )
        world.append(tree)
