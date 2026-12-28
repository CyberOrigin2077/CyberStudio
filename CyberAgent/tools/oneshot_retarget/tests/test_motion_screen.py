"""Synthetic in-memory native hands; no recording or archived controller used."""

import copy
import json

import mujoco as mj
import numpy as np
import pytest

from oneshot_retarget import cyberhand
from oneshot_retarget.motion_screen import measure


@pytest.fixture
def case():
    bodies = []
    act = []
    wrists = []
    for h, side in enumerate(("left", "right")):
        fingers = []
        names = cyberhand.names(side)
        act.extend(f'<motor joint="{j}"/>' for j in names[2:])
        wrists.extend(f'<motor joint="{j}"/>' for j in names[:2])
        offset = 2
        for f in range(1, 6):
            count = 5 if f == 1 else 4
            chain = ""
            for k in range(count, 0, -1):
                name = names[offset + k - 1]
                tip = (
                    f'<site name="{side}_finger{f}_tip" pos=".018 0 0"/>'
                    if k == count
                    else ""
                )
                pos = f".03 {(f - 3) * 0.017} 0" if k == 1 else ".018 0 0"
                chain = f'<body name="{side}_finger{f}_link{k}" pos="{pos}"><joint name="{name}" axis="0 1 0" range="-170 170"/><geom type="sphere" size=".004" mass=".01"/>{tip}{chain}</body>'
            fingers.append(chain)
            offset += count
        bodies.append(
            f'<body pos="{-0.2 + 0.4 * h} 0 1"><freejoint name="{side}_base_free"/><geom type="sphere" size=".02" mass=".1"/><body><joint name="{names[0]}" axis="1 0 0"/><joint name="{names[1]}" axis="0 1 0"/><geom type="sphere" size=".01" mass=".02"/>{"".join(fingers)}</body></body>'
        )
    m = mj.MjModel.from_xml_string(
        f'<mujoco><option timestep=".0020833333333333333"/><worldbody>{"".join(bodies)}</worldbody><actuator>{"".join(act + wrists)}</actuator></mujoco>'
    )
    n = 90
    s = 16
    pos = np.tile(m.qpos0, (n, 1))
    d = mj.MjData(m)
    d.qpos[:] = m.qpos0
    mj.mj_forward(m, d)
    roots = [int(m.joint(side + "_base_free").qposadr[0]) for side in ("left", "right")]
    wrist = np.stack([pos[:, a : a + 7] for a in roots], axis=1)
    qa = m.jnt_qposadr[m.actuator_trnid[:42, 0]].reshape(2, 21)
    tips = np.array(
        [
            [d.site(f"{side}_finger{f}_tip").xpos for f in range(1, 6)]
            for side in ("left", "right")
        ]
    )
    assert np.abs(tips).max() > 0.5
    local = tips - wrist[0, :, :3][:, None]
    bones = []
    for side in ("left", "right"):
        vec = []
        for f in range(1, 6):
            chain = [
                d.body(f"{side}_finger{f}_link{k}").xpos.copy()
                for k in range(1, 6 if f == 1 else 5)
            ]
            chain.append(d.site(f"{side}_finger{f}_tip").xpos.copy())
            v = np.diff(chain, axis=0)
            vec.extend(v / np.linalg.norm(v, axis=1)[:, None])
        bones.append(vec)
    ref = dict(
        valid=np.ones((n, 2), bool),
        wrist=wrist.copy(),
        q=pos[:, qa].copy(),
        local_tips=np.tile(local, (n, 1, 1, 1)),
        bone_directions=np.tile(bones, (n, 1, 1, 1)),
        bone_valid=np.ones((n, 2, 21), bool),
        glove_on=np.zeros((n, 2), bool),
    )
    cmd = dict(stride=s, wrist=np.repeat(wrist, s, axis=0))
    result = dict(qpos=pos, digit_mean=np.zeros((n, 2, 6)))
    return m, dict(dt=1 / 30), ref, cmd, result, roots


def run(case):
    return measure(*case[:5])


def test_exact_match_is_json_ready_and_immutable(case):
    before = copy.deepcopy(case[2:5])
    out = run(case)
    assert out["passed"] and out["schema"] == "f501_motion_screen_v1"
    for hand in out["hands"]:
        assert hand["medianRootDeg"] == 0 and hand["medianWristMm"] == 0
        assert hand["medianLocalTipMm"] < 1e-10 and hand["medianBendDeg"] < 1e-10
        assert hand["contact"]["status"] == "unknown"
    json.dumps(out, allow_nan=False)
    for old, new in zip(before, case[2:5]):
        for key in old:
            np.testing.assert_array_equal(old[key], new[key])


def test_initial_flip_is_rejected_even_when_only_one_frame(case):
    root = case[5][0]
    case[4]["qpos"][0, root + 3 : root + 7] = [0, 0, 0, 1]
    out = run(case)
    assert not out["passed"]
    assert "initial_root_flip" in out["hands"][0]["reasons"]
    assert out["hands"][1]["passed"]


def test_sustained_flip_and_quaternion_sign(case):
    root = case[5][1]
    case[4]["qpos"][:, root + 3 : root + 7] *= -1
    assert run(case)["passed"]
    case[4]["qpos"][20:60, root + 3 : root + 7] = [0, 1, 0, 0]
    assert "sustained_root_flip" in run(case)["hands"][1]["reasons"]


def test_broad_robot_difference_is_allowed(case):
    root = case[5][0]
    case[4]["qpos"][:, root : root + 3] += [0.03, 0.01, 0]
    case[4]["qpos"][:, root + 3 : root + 7] = [np.cos(0.15), 0, 0, np.sin(0.15)]
    assert run(case)["passed"]


def test_initial_and_sustained_translation(case):
    case[4]["qpos"][:, case[5][0]] += 0.18
    reasons = run(case)["hands"][0]["reasons"]
    assert "initial_wrist_displacement" in reasons
    assert "medianWristMm_exceeded" in reasons


def test_local_shape_and_joint_bend_are_separate(case):
    case[2]["local_tips"][:, 0, :, 0] += 0.09
    assert "medianLocalTipMm_exceeded" in run(case)["hands"][0]["reasons"]
    case[2]["local_tips"][:, 0, :, 0] -= 0.09
    qa = case[0].jnt_qposadr[case[0].actuator_trnid[:21, 0]]
    case[4]["qpos"][:, qa] = 1.0
    assert "medianJointDeg_exceeded" in run(case)["hands"][0]["reasons"]


def test_bend_uses_geometric_bones(case):
    case[2]["bone_directions"][:, 0, ::2] = [0, 1, 0]
    assert "medianBendDeg_exceeded" in run(case)["hands"][0]["reasons"]


def test_invalid_observations_are_not_interpolated(case):
    case[2]["valid"][:20, 0] = False
    case[2]["wrist"][:20, 0] = np.nan
    case[2]["q"][:20, 0] = np.nan
    case[4]["qpos"][:20, case[5][0]] += 1
    out = run(case)
    assert out["passed"] and out["hands"][0]["observedFrames"] == 70
    assert out["hands"][0]["unknownFrames"] == 20


def test_insufficient_data_is_unknown_not_limit_failure(case):
    case[2]["valid"][:, 0] = False
    out = run(case)
    assert not out["passed"] and out["hands"][0]["status"] == "unknown"
    assert out["hands"][0]["reasons"] == []
    json.dumps(out, allow_nan=False)


def test_approach_direction_only_with_measurable_source_motion(case):
    root = case[5][0]
    t = np.minimum(np.arange(90) / 24, 1) * 0.06
    case[2]["wrist"][:, 0, 0] += t
    case[2]["glove_on"][24:60, 0] = True
    case[4]["qpos"][:, root] -= t
    out = run(case)
    assert out["hands"][0]["approach"]["status"] == "measured"
    assert "opposed_approach_direction" in out["hands"][0]["reasons"]


def test_tactile_coverage_is_not_a_force_certificate(case):
    case[2]["glove_on"][10:50, 0] = True
    case[4]["digit_mean"][10:50, 0, 0] = 1
    out = run(case)["hands"][0]["contact"]
    assert (
        out["contactRecall"] == 1
        and out["contactF1"] is None
        and out["status"] == "unknown"
    )
    case[2]["glove_valid"] = np.ones((90, 2), bool)
    out = run(case)["hands"][0]["contact"]
    assert out["contactF1"] == 1 and out["aligned"] and out["status"] == "measured"


def test_contact_timing_shift_is_rejected_with_reliable_edges(case):
    case[2]["glove_on"][10:50, 0] = True
    case[2]["glove_valid"] = np.ones((90, 2), bool)
    case[4]["digit_mean"][30:70, 0, 0] = 1
    hand = run(case)["hands"][0]
    assert hand["contact"]["medianEdgeLagSeconds"] > 0.6
    assert "contact_edges_unaligned" in hand["reasons"]


def test_left_censored_contact_does_not_create_a_rise(case):
    case[2]["glove_on"][:50, 0] = True
    case[2]["glove_valid"] = np.ones((90, 2), bool)
    out = run(case)["hands"][0]["contact"]
    assert out["status"] == "unknown" and out["sourceRiseCount"] == 0


@pytest.mark.parametrize("bad", ["qpos", "mask", "clock"])
def test_bad_structure_raises(case, bad):
    if bad == "qpos":
        case[4]["qpos"] = case[4]["qpos"][:-1]
    elif bad == "mask":
        case[2]["valid"] = case[2]["valid"].astype(int)
    else:
        case[3]["wrist"] = case[3]["wrist"][:-1]
    with pytest.raises(ValueError):
        run(case)


def test_short_reliable_grasp_cannot_hide_inside_long_free_motion(case):
    case[2]["glove_on"][30:35, 0] = True
    root = case[5][0]
    case[4]["qpos"][30:35, root + 3 : root + 7] = [0, 0, 0, 1]
    out = run(case)["hands"][0]
    assert out["opposedFraction"] < 0.1
    assert "engaged_sustained_root_flip" in out["reasons"]


def test_screen_does_not_trust_stale_site_xpos(case, monkeypatch):
    original = mj.mj_kinematics

    def stale(m, d):
        original(m, d)
        d.site_xpos[:] = 0

    monkeypatch.setattr(mj, "mj_kinematics", stale)
    out = run(case)
    assert out["passed"]
    assert max(h["medianLocalTipMm"] for h in out["hands"]) < 1e-9


def test_finger_targets_include_both_wrist_pairs(case):
    model = case[0]
    cmd = dict(ctrl=np.zeros((3, 42)), initial=np.zeros(42))
    targets = cyberhand.complete(model, cmd)
    assert targets["ctrl"].shape == (3, 46)
    assert targets["initial"].shape == (46,)
    np.testing.assert_array_equal(targets["ctrl"][:, 42:], 0)
    wrist = np.arange(12).reshape(3, 4) * 0.01
    targets = cyberhand.complete(model, dict(cmd, wrist_ctrl=wrist))
    np.testing.assert_array_equal(targets["ctrl"][:, 42:], wrist)
    assert "wrist_ctrl" not in targets


def test_missing_or_misordered_wrist_actuators_fail(case):
    from types import SimpleNamespace

    with pytest.raises(ValueError, match="46"):
        cyberhand.validate_layout(SimpleNamespace(nu=42))
    model = case[0]
    model.actuator_trnid[[-1, -2], 0] = model.actuator_trnid[[-2, -1], 0]
    with pytest.raises(ValueError, match="actuator order"):
        run(case)
