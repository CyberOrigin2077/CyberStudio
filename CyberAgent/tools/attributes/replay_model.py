"""Export the current Wuji hand's local transforms for the matrix replay.

The mesh data already lives in the Pinch viewer. Rebuild this small rig after
running tools/play/wuji_twin.py if the underlying hand changes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[2] / "cyberstudio"
ASSETS = ROOT / "web/assets"


def build():
    twin = json.loads((ASSETS / "scribe/scribe-twin.json").read_text())["robot"]
    xml = (ROOT / "play/levels/pinch/model.xml").read_text()
    digest = hashlib.sha256(xml.encode()).hexdigest()
    if twin["model"] != "wuji22-left" or digest != twin["model_sha256"]:
        raise ValueError("Regenerate the matching Wuji Hand 2.2 meshes first")
    model = mj.MjModel.from_xml_string(xml)
    bodies, addresses = [], []
    for i, link in enumerate(twin["bodies"]):
        body = model.body(link["name"])
        parent = twin["bodies"][link["parent"]]["name"] if i else "world"
        if model.body(model.body_parentid[body.id]).name != parent:
            raise ValueError("Rigid body hierarchy differs from the viewer")
        joints = []
        for j in range(int(body.jntadr[0]), int(body.jntadr[0] + body.jntnum[0])):
            address = int(model.jnt_qposadr[j])
            kind = mj.mjtJoint.mjJNT_SLIDE if address < 3 else mj.mjtJoint.mjJNT_HINGE
            if model.jnt_type[j] != kind or np.any(model.jnt_pos[j]) or model.qpos0[address] != 0:
                raise ValueError("The replay expects zero-centred slides and hinges")
            addresses.append(address)
            joints.append([address, *model.jnt_axis[j].tolist()])
        # The wrist's world transform is set per grasp by the evaluator.
        bodies.append(dict(name=link["name"], pos=body.pos.tolist() if i else [0, 0, 0],
                           quat=body.quat.tolist() if i else [1, 0, 0, 0], joints=joints))
    if bodies[0]["name"] != "wrist_base" or addresses != list(range(26)) or model.nq != 33:
        raise ValueError("Unexpected Wuji coordinates")
    return dict(model=twin["model"], model_sha256=digest, bodies=bodies)


if __name__ == "__main__":
    dest = ASSETS / "attributes/matrix-view-hand.json"
    dest.write_text(json.dumps(build(), separators=(",", ":"), allow_nan=False) + "\n")
