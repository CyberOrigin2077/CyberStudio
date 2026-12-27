"""Pure geometric checks, independent of the 22 recorded tasks."""

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from oneshot_retarget.full_body import solve

DT = 1 / 30


def rig():
    """Asymmetric legs, unequal spine links and an independently moving upper IK."""
    p = np.zeros((22, 3))
    p[0] = [0, 0, 0.9]
    p[3] = p[0] + [0, 0, 0.11]
    p[6] = p[3] + [0, 0, 0.15]
    p[9] = p[6] + [0, 0, 0.065]
    p[12] = p[9] + [0, 0, 0.165]
    p[15] = p[12] + [0, 0.02, 0.16]
    for h, side in enumerate((-1, 1)):
        p[1 + h] = p[0] + [side * 0.065, 0, -0.09]
        p[4 + h] = p[1 + h] + [0, 0.14, -0.35 - h * 0.01]
        p[7 + h] = p[4 + h] + [0, -0.12, -0.39]
        p[10 + h] = p[7 + h] + [0, 0.14, -0.05]
        p[13 + h] = p[9] + [side * 0.05, 0, 0.07]
        p[16 + h] = p[12] + [side * 0.19, 0, -0.04]
        p[18 + h] = p[16 + h] + [0, 0, -0.3]
        p[20 + h] = p[18 + h] + [0, 0.27, 0]
    source = np.repeat(p[None], 21, axis=0)
    delta = np.sin(np.linspace(0, np.pi, len(source)))[:, None] * [0.03, 0.06, 0.012]
    upper = dict(
        neck=source[:, 12] + delta,
        torso=source[:, 12] + delta - [0, 0, 0.26],
        shoulder=source[:, 16:18] + delta[:, None],
        elbow=source[:, 18:20] + delta[:, None],
        wrist=source[:, 20:22] + delta[:, None],
    )
    return source, upper


def length(x):
    return np.linalg.norm(x, axis=-1)


def check_rig(out, original, upper):
    assert np.isfinite(out).all()
    for key, j in (
        ("neck", 12),
        ("shoulder", slice(16, 18)),
        ("elbow", slice(18, 20)),
        ("wrist", slice(20, 22)),
    ):
        np.testing.assert_array_equal(out[:, j], upper[key][..., :3])
    # Independent chains also check the rigid pelvis diagonals and hip spacing.
    for chain in (
        [0, 3, 6, 9, 12, 15],
        [3, 1, 0, 2, 3],
        [1, 2],
        [1, 4, 7, 10],
        [2, 5, 8, 11],
        [9, 13, 16, 18, 20],
        [9, 14, 17, 19, 21],
    ):
        actual = length(np.diff(out[:, chain], axis=1))
        expected = length(np.diff(original[:, chain], axis=1))
        np.testing.assert_allclose(actual, expected, atol=1e-9, rtol=0)
    thigh, shin = out[:, 4:6] - out[:, 1:3], out[:, 7:9] - out[:, 4:6]
    angle = np.rad2deg(np.arccos((thigh * shin).sum(-1) / length(thigh) / length(shin)))
    assert angle.min() >= 5 - 1e-8 and angle.max() <= 145 + 1e-8


def test_gap_is_only_a_solver_seed_and_ankles_resist_upper_motion():
    source, upper = rig()
    upper["wrist"] = np.pad(upper["wrist"], ((0, 0), (0, 0), (0, 4)))
    upper["wrist"][..., 3] = 1
    original = source.copy()
    source[10] = np.nan
    source.flags.writeable = False
    for a in upper.values():
        a.flags.writeable = False
    out = solve(source, upper, DT)
    check_rig(out, original, upper)
    assert np.isnan(source[10]).all()
    # Moving the whole actor with the upper reference would shift both feet 68 mm.
    assert length(out[:, 7:9] - original[:, 7:9]).max() < 0.01
    assert length(out[10, 0] - original[10, 0]) > 0.001
    np.testing.assert_allclose(out, solve(original, upper, DT), atol=1e-12)


def test_sliding_scapula_keeps_rigid_collar_and_verified_arm_pins():
    source, upper = rig()
    fixed = solve(source, upper, DT)
    travel = np.zeros_like(upper["shoulder"])
    travel[:, 0, 0] = np.linspace(0, -0.040, len(travel))
    moved = dict(
        upper, **{key: upper[key] + travel for key in ("shoulder", "elbow", "wrist")}
    )
    with pytest.raises(ValueError, match="shoulder span"):
        solve(source, moved, DT)
    result = solve(source, dict(moved, scapula_m=travel), DT)
    np.testing.assert_allclose(result[:, :16], fixed[:, :16], atol=1.0e-11)
    for i, k in enumerate(("shoulder", "elbow", "wrist")):
        np.testing.assert_array_equal(result[:, 16 + 2 * i : 18 + 2 * i], moved[k])
    for invalid in (
        travel * 2,
        travel[:-1],
        travel * np.nan,
        np.roll(travel, 1, axis=0),
    ):
        with pytest.raises(ValueError, match="scapular"):
            solve(source, dict(moved, scapula_m=invalid), DT)


def test_unreachable_foot_yields_without_stretching_or_rewriting_arms():
    source, upper = rig()
    for a in upper.values():
        a[..., 2] += 0.25
    out = solve(source, upper, DT)
    check_rig(out, source, upper)
    assert (out[:, 7:9, 2] - source[:, 7:9, 2]).min() > 0.1


def test_rigid_change_of_capture_frame_and_different_observed_hands():
    source, upper = rig()
    out = solve(source, upper, DT)
    r = Rotation.from_rotvec([0.4, -0.2, 1.1]).as_matrix()

    def move(x):
        return x @ r + [0.6, -2.3, 1.5]

    source[:, 18:] += 1
    transformed = solve(move(source), {k: move(v) for k, v in upper.items()}, DT)
    np.testing.assert_allclose(transformed, move(out), atol=1e-9, rtol=0)


def test_straight_legs_have_a_finite_bending_plane():
    source, upper = rig()
    source[:, 4:6] = source[:, 1:3] + [[0, 0, -0.37], [0, 0.37, 0]]
    source[:, 7:9] = source[:, 4:6] + [[0, 0, -0.4], [0, 0.4, 0]]
    source[:, 10:12] = source[:, 7:9] + [0, 0.14, -0.05]
    check_rig(solve(source, upper, DT), source, upper)


def test_stabilizing_one_foot_preserves_a_step_by_the_other():
    source, upper = rig()
    for arr in upper.values():
        arr[:] = arr[0]
    n = len(source)
    stride = np.linspace(0, 0.34, n)
    jitter = 0.001 * (-1.0) ** np.arange(n)
    for h, angle in enumerate((stride, jitter)):
        r = Rotation.from_rotvec(angle[:, None] * [1, 0, 0]).as_matrix()
        leg = np.array([4, 7, 10]) + h
        hip = source[:, 1 + h : 2 + h]
        source[:, leg] = hip + (source[:, leg] - hip) @ r.transpose(0, 2, 1)
    out = solve(source, upper, DT)
    check_rig(out, source, upper)
    assert length(out[:, 7] - source[:, 7]).max() < 0.01
    assert np.std(out[:, 8, 1]) < 0.1 * np.std(source[:, 8, 1])


def test_refuses_unsupported_gaps_bad_clocks_or_incompatible_rigs():
    source, upper = rig()
    for rows in ([0], [-1], [3, 4]):
        damaged = source.copy()
        damaged[rows] = np.nan
        with pytest.raises(ValueError, match="reference span"):
            solve(damaged, upper, DT)
    with pytest.raises(ValueError, match="clock"):
        solve(source, upper, 0)
    with pytest.raises(ValueError, match="wrist"):
        solve(source, dict(upper, wrist=upper["wrist"][:1]), DT)
    with pytest.raises(ValueError, match="torso"):
        solve(source, dict(upper, torso=np.full_like(upper["torso"], np.nan)), DT)
    upper["shoulder"][:, 1, 0] += 1
    with pytest.raises(ValueError, match="shoulder span"):
        solve(source, upper, DT)
