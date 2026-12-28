"""Regression checks for the native articulated hand and its forearm frames."""

import os
import xml.etree.ElementTree as ET
from copy import deepcopy

import mujoco as mj
import numpy as np
import pytest

from oneshot_retarget import cyberhand


def test_modified_robot_fails_before_model_extraction(tmp_path, monkeypatch):
    monkeypatch.setattr(cyberhand, "ROOT", tmp_path)
    (tmp_path / "robot.xml").write_text('<mujoco model="apollo_cyberhand"/>')
    meshes = tmp_path / "hand_meshes"
    meshes.mkdir()
    for i in range(24):
        (meshes / f"P{i}.STL").write_bytes(b"placeholder")
    with pytest.raises(ValueError, match="Changed Apollo CyberHand"):
        cyberhand.files()


def _reference(source, letter):
    """Compile the vendor's kinematic chain without its other robot assets."""
    base = deepcopy(source.find(f".//geom[@mesh='{letter}_P0']/.."))
    base.attrib.clear()
    for body in base.iter("body"):
        for geom in body.findall("geom"):
            body.remove(geom)
    doc = ET.fromstring('<mujoco><compiler angle="radian"/><worldbody/></mujoco>')
    doc.find("worldbody").append(base)
    return mj.MjModel.from_xml_string(ET.tostring(doc, encoding="unicode"))


@pytest.mark.skipif(
    not os.environ.get("ONESHOT_INPUTS"), reason="External Apollo CyberHand required"
)
def test_native_axes_motors_and_fingertip_motion(tmp_path):
    """Compare a neutral pose and isolated joint movements with the original."""
    cyberhand.files()
    source = ET.parse(cyberhand.ROOT / "robot.xml")
    doc = ET.fromstring(
        '<mujoco><compiler angle="radian"/><asset/><worldbody/></mujoco>'
    )
    cyberhand.assemble(doc, tmp_path)
    scene = tmp_path / "scene.xml"
    ET.ElementTree(doc).write(scene)
    model = mj.MjModel.from_xml_path(str(scene))
    cyberhand.validate_layout(model)

    for side, letter in (("left", "L"), ("right", "R")):
        ref = _reference(source, letter)
        expected, actual = mj.MjData(ref), mj.MjData(model)
        # Only the right forearm mount has a half turn about its X axis.
        basis = np.eye(3) if side == "left" else np.diag([1, -1, -1])
        assert ref.njnt == 23
        for i in range(23):
            name = f"{letter}_J{i}"
            original = ref.joint(name)
            joint = model.joint(f"{side}_{name}")
            np.testing.assert_array_equal(joint.axis, original.axis)
            np.testing.assert_array_equal(joint.range, original.range)
            motor = model.actuator(name)
            params = source.find(f"./actuator/position[@joint='{name}']")
            assert motor.trnid[0] == joint.id
            assert motor.gainprm[0] == float(params.get("kp"))
            assert motor.biasprm[2] == -float(params.get("kv"))
            np.testing.assert_array_equal(motor.ctrlrange, joint.range)
            np.testing.assert_allclose(
                motor.forcerange, np.fromstring(params.get("forcerange"), sep=" ")
            )
            geoms = model.geom_bodyid == joint.bodyid[0]
            assert np.any(
                (model.geom_contype[geoms] & model.geom_conaffinity[geoms]) != 0
            )

        for idx in range(-1, ref.njnt):
            mj.mj_resetData(ref, expected)
            mj.mj_resetData(model, actual)
            if idx >= 0:
                joint = ref.joint(idx)
                angle = joint.range[np.argmax(np.abs(joint.range))] * 0.3
                expected.joint(joint.name).qpos[0] = angle
                actual.joint(f"{side}_{joint.name}").qpos[0] = angle
            mj.mj_forward(ref, expected)
            mj.mj_forward(model, actual)
            origin = actual.body(f"{side}_palm").xpos
            for finger in range(1, 6):
                tip = expected.site(f"{letter}_kp{4 * finger}").xpos
                observed = actual.site(f"{side}_finger{finger}_tip").xpos - origin
                np.testing.assert_allclose(observed, basis @ tip, atol=1e-11, rtol=0)
