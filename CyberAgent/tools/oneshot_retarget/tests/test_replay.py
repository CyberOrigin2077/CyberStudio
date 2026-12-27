"""Synthetic force readback, exposure-clock and display alignment tests."""

import hashlib

import mujoco as mj
import numpy as np
import pytest

from oneshot_retarget import body_observations
from oneshot_retarget.review_contacts import STRIDE, ContactForces, glove_samples
from oneshot_retarget.view import (
    body_skeleton,
    fusion_hands,
    landmarks,
    low_load,
    pressure,
    project_landmarks,
    transitions,
)


def test_transition_buttons_keep_unknown_matching_and_original_event_order():
    events = [
        dict(frame=t, handIndex=h, transition=k)
        for t, h, k in [(0, 1, "fall"), (2, 0, "rise"), (4, 1, "rise")]
    ]
    lags = dict(rise=[[None, -1], 1], fall=[[2], 1])
    values = transitions(events, lags)
    assert [s["lag"] for s in values] == [2, None, -1]
    assert [s["hand"] for s in values] == [1, 0, 1]
    with pytest.raises(ValueError):
        transitions(events[:-1], lags)
    with pytest.raises(ValueError):
        transitions(events, dict(lags, fall=[[], 0]))


def test_display_never_fills_pressure_gaps_or_changes_hit_count():
    mask = np.array([[True, False], [True, False]])
    joint = dict(
        targetRelative=mask.astype(float), used=mask, tactile=dict(loadP95=[1, 0])
    )
    result = dict(normal=np.ones((2, 2)), digit_mean=np.ones((2, 2, 6)))
    reference = dict(glove_on=mask)
    t = dict(positive=2, hits=2, covered=2, error=0)
    values = pressure(joint, result, reference, t)
    assert np.isnan(values[:, 1, :2]).all()
    np.testing.assert_equal(values[:, 0, :2], 1)
    with pytest.raises(ValueError):
        pressure(joint, result, reference, dict(t, hits=1))


def test_low_load_is_limited_to_comparable_frames_and_excludes_positives():
    signal = np.zeros((3, 2, 4))
    signal[..., 2] = 0.05
    signal[0, 0, 0] = np.nan  # No pressure sample
    signal[1, 0, 3] = 1  # Already counted as loaded
    signal[1, 1, 2] = 0.049
    valid = np.ones((3, 2), dtype=bool)
    valid[0, 1] = False
    assert low_load(signal, valid) == dict(frames=3, contacts=2)


def test_glove_bars_use_exposure_clock_and_hide_only_stale_samples():
    shape = (4, 2, 11)
    capture = dict(
        adc=np.arange(88).reshape(shape),
        glove=np.arange(88).reshape(shape) / 100,
        exposure_ns=np.arange(4) * 10,
        ageMs=np.full(shape, 50.0),
        relative_load=np.ones((4, 2)),
    )
    capture["ageMs"][2, 0, 5] = 50.1
    obs = dict(
        source_frame=np.array([1, 2]),
        timestamps_ns=np.array([10, 20]),
        glove=capture["glove"][1:3].copy(),
    )
    cells, total = glove_samples(obs, capture)
    np.testing.assert_array_equal(cells[0, 1, 10], [0.43, 43, 50])
    assert np.isnan(cells[1, 0, 5]).all() and np.isnan(total[1, 0])
    assert np.isfinite(cells[1]).all(-1).sum() == 21 and total[1, 1] == 1
    with pytest.raises(ValueError, match="Mismatched glove"):
        glove_samples(dict(obs, timestamps_ns=np.array([11, 20])), capture)
    with pytest.raises(ValueError, match="Mismatched glove"):
        glove_samples(dict(obs, glove=obs["glove"][::-1]), capture)


def test_contact_bars_keep_opposing_fingers_and_cancel_hand_resultant():
    model = mj.MjModel.from_xml_string("""
        <mujoco>
          <option gravity="0 0 0"/>
          <default><geom size=".02" contype="4" conaffinity="1"/></default>
          <worldbody>
            <body name="left_finger1_link1" pos="-.039 0 0"><geom/></body>
            <body name="left_finger2_link1" pos=".039 0 0"><geom/></body>
            <body name="left_palm_link" pos="0 1 0"><geom/></body>
            <body name="right_palm_link" pos="0 2 0"><geom/></body>
            <body name="part"><freejoint/><geom contype="1" conaffinity="4"/></body>
          </worldbody>
        </mujoco>""")
    data = mj.MjData(model)
    expected = np.zeros((1, 2, 6))
    forces = ContactForces(model, expected, ["part"])
    for _ in range(STRIDE):
        mj.mj_step(model, data)
        assert data.ncon == 2
        for i, contact in enumerate(data.contact):
            wrench = np.zeros(6)
            mj.mj_contactForce(model, data, i, wrench)
            expected[0, 0, int(contact.pos[0] > 0)] += wrench[0] / STRIDE
        forces.step(model, data)
    normal, net, combined = forces.summary()
    assert (normal[0, 0, :2] > 0).all()
    assert not normal[..., 2:].any() and not normal[:, 1].any()
    np.testing.assert_allclose(net, normal, atol=1e-10)
    np.testing.assert_allclose(combined, 0, atol=1e-10)
    arrows = forces.forces_on_objects(expected[:, None])
    np.testing.assert_allclose(
        arrows[0, 0, 0, :2, 0], normal[0, 0, :2] * [1, -1], atol=1e-10
    )
    np.testing.assert_allclose(arrows[..., 1:], 0, atol=1e-10)
    with pytest.raises(AssertionError):
        forces.forces_on_objects(expected[:, None] * 2)
    expected[0, 0, 0] += 1
    with pytest.raises(AssertionError):
        forces.summary()


def test_contact_arrows_include_friction_on_each_object_in_world_axes():
    # Place one digit between two independent parts moving in opposite directions.
    # Reverse the display order to exercise object identity separately from geom order.
    model = mj.MjModel.from_xml_string("""
      <mujoco>
        <option gravity="0 0 0"/>
        <default><geom size=".02" contype="1" conaffinity="4"/></default>
        <worldbody>
          <body name="left_finger2_link1"><geom contype="4" conaffinity="1"/></body>
          <body name="left_palm_link" pos="0 1 0"><geom contype="4" conaffinity="1"/></body>
          <body name="right_palm_link" pos="0 2 0"><geom contype="4" conaffinity="1"/></body>
          <body name="a" pos="-.039 0 0"><freejoint/><geom/></body>
          <body name="b" pos=".039 0 0"><freejoint/><geom/></body>
        </worldbody>
      </mujoco>""")
    data = mj.MjData(model)
    data.qvel[[2, 8]] = [0.02, -0.02]
    mj.mj_forward(model, data)
    assert data.ncon == 2
    # Each part has only one external constraint. Its free-joint translation
    # gives a separate way of checking both the tangent and the sign.
    reaction = data.qfrc_constraint.reshape(2, 6)[::-1, :3].copy()
    assert reaction[0, 0] > 0 > reaction[1, 0] and reaction[0, 2] > 0 > reaction[1, 2]
    regions = np.zeros((1, 2, 2, 6))
    regions[0, :, 0, 1] = abs(reaction[:, 0])
    probe = ContactForces(model, regions.sum(1), ["b", "a"])
    for _ in range(STRIDE):
        probe.step(model, data)
    probe.summary()
    result = probe.forces_on_objects(regions)
    np.testing.assert_allclose(result[0, :, 0, 1], reaction, atol=1e-10)
    assert not result[regions == 0].any()


def test_body_skeleton_preserves_source_joints_and_leaves_gaps(monkeypatch, tmp_path):
    obs = dict(first=13, n=5)
    joints = np.arange(5 * 22 * 3, dtype=np.float32).reshape(5, 22, 3)
    joints[3, 20, 0] = np.nan
    original = joints.copy()
    valid = np.ones((5, 22), dtype=bool)
    valid[2, 4] = False

    def load(raw, window):
        assert raw == tmp_path and window is obs
        return dict(
            original_exposure=np.array([True, False, True, True, True]),
            joint_valid=valid,
            joints=joints,
        )

    monkeypatch.setattr(body_observations, "load", load)
    shown = body_skeleton(tmp_path, obs)
    np.testing.assert_array_equal(shown[[0, 4]], original[[0, 4]])
    assert np.isnan(shown[1:4]).all()
    np.testing.assert_array_equal(joints, original)


def test_fused_hands_need_the_original_fit_and_exact_body_clock(tmp_path, monkeypatch):
    path = tmp_path / "fusion.npz"
    stamps = np.arange(4, dtype=np.int64) * 33_216_000
    body = np.arange(4 * 55 * 3, dtype=np.float32).reshape(4, 55, 3)
    hands = np.arange(4 * 2 * 21 * 3, dtype=np.float32).reshape(4, 2, 21, 3)
    hands[:, :, 0] = body[:, 20:22]
    (tmp_path / "footing").mkdir()
    np.savez(tmp_path / "footing/body.npz", joints=body[:, :22], timestamps_ns=stamps)

    def pin(joints=body, clock=stamps, fingers=hands):
        np.savez(
            path, joints55_world_m=joints, hand21_world_m=fingers, timestamps_ns=clock
        )
        monkeypatch.setitem(
            body_observations.LINEAGE,
            "fusion",
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )

    pin()
    np.testing.assert_array_equal(fusion_hands(path, tmp_path), hands)
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="Changed body-hand"):
        fusion_hands(path, tmp_path)
    pin(clock=stamps + 1)
    with pytest.raises(ValueError, match="body or clock"):
        fusion_hands(path, tmp_path)
    other = body.copy()
    other[1, 18, 2] += 0.1
    pin(joints=other)
    with pytest.raises(ValueError, match="body or clock"):
        fusion_hands(path, tmp_path)
    pin(fingers=hands[:, ::-1])
    with pytest.raises(ValueError, match="disconnected wrists"):
        fusion_hands(path, tmp_path)
    missing = hands.copy()
    missing[0, 0, 3] = np.nan
    pin(fingers=missing)
    with pytest.raises(ValueError, match="Invalid fusion hands"):
        fusion_hands(path, tmp_path)


def test_landmarks_project_the_same_exposure_and_keep_missing_hands_absent():
    cam = np.stack([np.eye(4), np.eye(4)])
    cam[1, 0, 3] = 1
    lens = np.array([100, 100, 480, 300, 0, 0])
    optical = np.zeros((2, 2, 21, 3))
    optical[..., 2] = 1
    wrists = optical[:, :, 0].copy()
    tips = optical[:, :, 1:6].copy()
    optical[0, 1] = np.nan
    optical[0, 0, 4, 0] = 1
    tips[0, 0, 4, 1] = 1
    uv = landmarks(cam, lens, optical, wrists, tips)
    paired = project_landmarks(cam, lens, optical[:, :, [0, 4, 8, 12, 16, 20]])
    np.testing.assert_array_equal(paired, uv[:, 0])
    assert uv.shape == (2, 2, 2, 6, 2)
    np.testing.assert_equal(uv[0, 0, 0, 0], [480, 300])
    np.testing.assert_allclose(uv[0, 0, 0, 1], [480 + 25 * np.pi, 300])
    assert np.isnan(uv[0, 0, 1]).all()
    assert np.isfinite(uv[0, 1, 1]).all()
    np.testing.assert_allclose(uv[0, 1, 0, 5], [480, 300 + 25 * np.pi])
    np.testing.assert_allclose(uv[1, ..., 0], 480 - 25 * np.pi)
    offscreen = landmarks(cam, lens * 5, optical, wrists, tips)
    assert np.isnan(offscreen).all()
    with pytest.raises(ValueError):
        landmarks(cam, lens, optical[1:], wrists, tips)
