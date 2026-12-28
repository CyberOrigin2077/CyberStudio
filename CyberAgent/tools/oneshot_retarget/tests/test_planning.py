"""Synthetic measurements for the unregistered, raw-observation branch."""

import numpy as np
import pytest

from oneshot_retarget.freeze import arrays, hashes, write_arrays
from oneshot_retarget.scene import edges, estimate, evidence


def window():
    n = 21
    hand = np.zeros((n, 2, 21, 3))
    hand[..., 2] = 0.9
    hand[:, :, :, 0] = np.linspace(0, 0.30, n)[:, None, None]
    hand[:, :, 4, 1] = 0.02
    hand[:, :, [8, 12, 16], 1] = -0.02
    return dict(
        n=n,
        hand21_world_m=hand,
        ik_valid=np.ones((n, 2), bool),
        edges=np.tile([[[1.0, 0.0]]], (n, 1, 1)),
        ageMs=np.zeros((n, 2, 3)),
        relative_load=np.ones((n, 2)),
        extent=np.array([[0.08, 0.04, 0.05]]),
        center=np.zeros((1, 3)),
        verbs=np.full(n, "lift"),
        center_960x600=np.full((n, 1, 2), np.nan),
        observed=np.zeros((n, 1), bool),
        stereo=(np.array([], int), np.array([], int), np.empty((0, 3))),
        cam=np.tile(np.eye(4), (n, 1, 1)),
        lens=np.array([400, 400, 480, 300, 0, 0, 0, 0]),
    )


def test_semantics_are_invariant_to_aliases_and_respect_anatomical_edges():
    def run(names, labels):
        row = dict(
            left_action_id="X",
            right_action_id="Y",
            objects={
                key: dict(semantic_candidates=ids)
                for key, ids in zip(names, labels, strict=True)
            },
            edges=[
                dict(u="L", hand="X", v=7, state="proxy"),
                dict(u="R", hand="Y", v=4, state="observed"),
                dict(u="R", hand="X", v=7, state="observed"),
            ],
        )
        return edges([row], names)

    a = run(["alpha", "beta"], [[7], [4]])
    b = run(["c", "d"], [[4], [7]])
    np.testing.assert_equal(a, [[[0.5, 0], [0, 1]]])
    np.testing.assert_equal(a, b[:, ::-1])
    ambiguous = run(["c", "d"], [[4, 7], [7]])
    assert not ambiguous[:, :, 0].any()


def test_missing_evidence_never_authorizes_contact():
    c = window()
    c["ageMs"][4, 0, 0] = 51
    c["relative_load"][6, 0] = np.nan
    c["ik_valid"][9, 0] = False
    c["edges"][15] = 0
    measured = evidence(c)
    assert set(np.flatnonzero(~measured["on"][:, 0])) == {4, 6, 9, 15}
    assert not measured["on"][:, 1].any()
    assert not measured["mask"][6, 0]
    assert np.isnan(c["relative_load"][6, 0])


def test_estimate_uses_measured_displacement_without_recording_identity():
    c = window()
    original = c["hand21_world_m"].copy()
    pose, _, fit = estimate(c)
    assert pose[-1, 0, 0] - pose[0, 0, 0] > 0.25
    assert not fit[0]["twoHand"]
    assert not fit[0]["placementEvidence"]
    np.testing.assert_equal(original, c["hand21_world_m"])
    c.update(track="arbitrary", index=42, first=99, objects=["renamed"])
    np.testing.assert_equal(estimate(c)[0], pose)
    c["edges"][:] = 0
    with pytest.raises(ValueError, match="No semantic"):
        estimate(c)


def test_planning_scope_blocks_prior_runs_and_the_evaluation_protocol(
    monkeypatch, tmp_path
):
    from oneshot_retarget import freeze as freeze

    hooks = []
    monkeypatch.setattr(freeze.sys, "addaudithook", hooks.append)
    monkeypatch.setattr(freeze, "WORK", tmp_path / "inputs")
    folder = freeze.WORK / "current"
    # Even an accidentally broad list of inputs must exclude scoring files.
    freeze.guard([folder, freeze.WORK / "evaluation"])
    watch = hooks[0]
    watch("open", (str(folder / "raw.npz"),))
    for path in (
        freeze.WORK / "previous" / "result.npz",
        freeze.WORK / "evaluation/f501_observed_evaluation.json",
        freeze.WORK / "evaluation/f501_fused_reference.json",
        freeze.WORK / "evaluation/f501_cyberhand_reference.json",
    ):
        with pytest.raises(PermissionError):
            watch("open", (bytes(path),))


def test_original_scoring_intervals_reject_stale_samples_and_changed_evidence():
    from oneshot_retarget.calibration import (
        HAND_FIELDS,
        fingerprint,
        measured,
    )

    load = np.ones((10, 2))
    age = np.zeros((10, 2, 3))
    spans = [[[2, 8]], []]
    joint = measured(load, age, spans)
    np.testing.assert_array_equal(np.flatnonzero(joint["used"][:, 0]), np.arange(2, 8))
    assert not joint["used"][:, 1].any()
    ref = {k: np.zeros((10, 2)) for k in HAND_FIELDS}
    changes = np.zeros((10, 2), dtype=np.int8)
    signature = fingerprint(ref, joint, changes)
    ref["wrist"][3, 1] = 1e-8
    assert fingerprint(ref, joint, changes) != signature
    ref["wrist"][3, 1] = 0
    changes[2, 0] = 1
    assert fingerprint(ref, joint, changes) != signature
    age[2, 0, 0] = 51
    with pytest.raises(ValueError, match="Stale"):
        measured(load, age, spans)


def test_archive_receipts_are_write_once_and_detect_change(tmp_path):
    name = tmp_path / "ref.npz"
    write_arrays(name, dict(mask=np.array([True, False])))
    assert arrays(name)["mask"].tolist() == [True, False]
    first = hashes(tmp_path)
    with pytest.raises(FileExistsError):
        write_arrays(name, dict(mask=np.array([False, True])))
    name.write_bytes(b"changed")
    assert first != hashes(tmp_path)
    with pytest.raises(ValueError):
        write_arrays(tmp_path / "pickle.npz", dict(data=np.array([None], object)))


def test_surface_uses_rotated_collision_shape_not_its_center():
    import mujoco as mj

    from oneshot_retarget.support import material

    model = mj.MjModel.from_xml_string("""
        <mujoco><worldbody><body pos="0 0 1"><freejoint/>
        <geom type="box" size=".1 .2 .05" euler="90 0 0"/>
        <geom type="sphere" size=".4" pos="0 0 -.1" contype="0" conaffinity="0"/>
        </body></worldbody></mujoco>""")
    _, _, _, z = material(model)
    np.testing.assert_allclose(z, [-0.2], atol=1e-10)


def test_tilted_table_conflict_cannot_lower_the_support_envelope():
    from oneshot_retarget.support import envelope

    delta = np.zeros(30)
    delta[12:16] = [0.012, 0.023, 0.01, 0.005]
    corrected = envelope(delta, 2)
    assert (corrected >= delta).all()
    assert corrected[11] > 0
    assert corrected[-1] < 1e-5


def test_only_an_unambiguous_interaction_selects_a_loaded_object():
    from oneshot_retarget.grip import association

    c = window()
    c["edges"] = np.tile([[1.0, 0.0], [0.0, 1.0]], (c["n"], 1, 1))
    c["timeline"] = np.array([[0, 20], [0, 20]])
    ref = dict(valid=c["ik_valid"])
    sensors = evidence(c)
    np.testing.assert_equal(association(c, ref, sensors), [0, 1])
    c["edges"][:, 1, 0] = 0.5
    np.testing.assert_equal(association(c, ref, sensors), [-1, 1])
    c["timeline"][1] = -1
    np.testing.assert_equal(association(c, ref, sensors), [0, -1])


def test_opposed_pads_balance_weight_and_detect_unopposed_slip():
    from oneshot_retarget.force import distribute

    points = np.array([[-0.02, 0, 0], [0.02, 0, 0]])
    loads = np.zeros((3, 6))
    loads[:, 2] = [1.0, 1.5, 2.0]
    squeeze = np.full(3, 2.0)
    normals = points / 0.02
    result, defect = distribute(points, normals, loads, squeeze)
    np.testing.assert_allclose(result.sum(1), loads[:, :3], atol=1e-8)
    np.testing.assert_allclose(np.cross(points, result).sum(1), 0, atol=1e-8)
    assert defect < 0.001
    normals[1] = normals[0]
    _, unbalanced = distribute(points, normals, loads, squeeze)
    assert unbalanced > 0.2


def test_next_forecast_uses_its_own_failure_and_does_not_repeat():
    from oneshot_retarget.rounds import choose

    single = [(0, [object()])]
    history = []
    first = choose(single, history, None)
    assert first == (0, 1, 0.03)
    for why in ("approach", "slip", "load"):
        row = dict(
            geometry=0, gain=1.0, lift=0.03, reason=why, forecastPhysics=why == "load"
        )
        history = [row]
        for step in range(5):
            j, gain, lift = choose(single, history, row)
            if not step:
                if why == "approach":
                    assert lift > row["lift"]
                elif why == "slip":
                    assert gain > row["gain"]
                else:
                    assert gain < row["gain"]
            history.append(dict(geometry=j, gain=gain, lift=lift))
        assert len({(v["geometry"], v["gain"], v["lift"]) for v in history}) == 6


def test_airborne_squeeze_protects_a_measured_fall_only_until_handoff():
    from types import SimpleNamespace

    from oneshot_retarget.force import maintain_load, squeeze_ratio

    n = 60
    grip = SimpleNamespace(k=0, h=1, info={"windows": [(4, 42)]})
    c = dict(dt=1 / 30, timeline=np.array([[4, 52]]), rest=np.ones((1, 2), bool))
    pressure = np.ones((n, 2))
    pressure[25:, 1] = 0.1
    original = pressure.copy()
    sensors = dict(
        target=pressure, on=pressure > 0.2, mask=np.ones_like(pressure, bool)
    )
    result = dict(support=np.zeros(n), object_region_n=np.zeros((n, 1, 2, 6)))
    result["object_region_n"][4:29, 0, 1, 0] = 1.0

    def propose(frame=30):
        return maintain_load(c, [grip], sensors, result, frame)

    factor = propose()["squeeze"]
    assert "squeeze" not in sensors
    np.testing.assert_array_equal(pressure, original)
    assert (factor[:, 0] == 1).all()
    assert (factor[:15, 1] == 1).all() and (factor[43:, 1] == 1).all()
    before = squeeze_ratio(pressure[:, 1])
    np.testing.assert_allclose((factor[:, 1] * before)[15:43], before[15])
    assert propose(10) is None and propose(45) is None
    sensors["mask"][30, 1] = False
    assert propose() is None
    sensors["mask"][30, 1] = True
    result["support"][26] = 1
    assert propose() is None
    result["support"][26] = 0
    result["object_region_n"][:] = 0
    assert propose() is None
    result["object_region_n"][:] = 1
    pressure[:] = 0.5
    assert propose() is None


def test_load_transfer_comes_from_sustained_same_hand_evidence():
    from oneshot_retarget.roles import contact_windows, distance

    c = window()
    n = 100
    c.update(
        n=n,
        dt=1 / 30,
        hand21_world_m=np.zeros((n, 2, 21, 3)),
        edges=np.ones((n, 1, 2)),
        timeline=np.array([[6, 94]]),
        rest=np.ones((1, 2), bool),
        target=np.zeros((n, 1, 7)),
        verbs=np.full(n, "hold", dtype="<U12"),
    )
    c["edges"][40:42, 0, 0] = 0
    sensors = dict(on=np.ones((n, 2), bool))
    all_hands = {0: [(6, 94)], 1: [(6, 94)]}
    assert contact_windows(c, sensors, 0) == (all_hands, set())
    c["edges"][:25, 0, 0] = 0
    c["edges"][35:65, 0, 1] = 0
    c["edges"][75:, 0, 0] = 0
    assert contact_windows(c, sensors, 0) == (all_hands, set())
    c["verbs"][25:35] = "transfer"
    c["verbs"][65:75] = "transfer"
    spans, solo = contact_windows(c, sensors, 0)
    assert solo == {0, 1}
    assert spans == {0: [(25, 74)], 1: [(6, 34), (65, 94)]}
    assert distance(np.array([34, 48, 65]), spans[1]).tolist() == [0, 14, 0]
    sensors["on"][35:65, 0] = False
    spans, solo = contact_windows(c, sensors, 0)
    assert 0 not in solo
    assert spans[1] == [(6, 94)]


def test_dynamic_contact_windows_with_withdrawal_keep_anatomical_identity():
    from oneshot_retarget.roles import contact_windows

    c = window()
    c.update(
        dt=1 / 15,
        timeline=np.array([[0, 20]]),
        rest=np.array([[False, True]]),
        target=np.zeros((21, 1, 7)),
    )
    c["target"][:, :, 2] = 0.9
    c["edges"][:12, 0, 1] = 1
    c["hand21_world_m"][12:, 1, :, 0] = 0.6
    w, lone = contact_windows(c, evidence(c), 0)
    assert lone == {0}
    assert w == {0: [(0, 20)], 1: [(0, 11)]}


def test_resting_attitude_is_determined_by_material_and_keeps_mass_supported():
    import mujoco as mj

    from oneshot_retarget.carry import resting_attitude
    from oneshot_retarget.support import material

    m = mj.MjModel.from_xml_string("""
        <mujoco><worldbody><body><freejoint/>
        <geom type="box" size=".15 .15 .025" euler="4 0 0"/>
        </body></worldbody></mujoco>""")
    roots, q, ids, _ = material(m)
    tilt = resting_attitude(m, roots[0], q[0], ids)
    np.testing.assert_allclose(np.rad2deg(tilt.as_rotvec()), [-4, 0, 0], atol=0.002)


def test_level_rotation_and_smoothing_are_sign_independent():
    from scipy.spatial.transform import Rotation

    from oneshot_retarget.carry import level, unroll

    q = np.eye(4)[0]
    trajectory = np.stack([q, -q, -q, q])
    np.testing.assert_equal(unroll(trajectory), np.tile(q, (4, 1)))
    p = Rotation.from_euler("ZYX", [0.6, 0.4, 0])
    assert level(p).as_euler("ZYX")[0] == pytest.approx(0.6)


def test_regrasp_requires_observed_width_change_and_placement():
    from oneshot_retarget.stack import signal

    n = 100
    hand = np.zeros((n, 2, 21, 3))
    v = np.repeat(
        ["grasp", "lift", "lower", "pause", "grasp", "move", "place"],
        [6, 24, 10, 10, 8, 22, 20],
    )
    c = dict(
        verbs=v,
        hand21_world_m=hand,
        edges=np.ones((n, 1, 2)),
        ik_valid=np.ones((n, 2), bool),
    )
    hand[:, 1, :, 0] = 0.20
    assert signal(c) is None
    hand[50:, 1, :, 0] = 0.15
    measured, _, middle, *_ = signal(c)
    assert middle == 40
    np.testing.assert_allclose(measured, [0.20, 0.15])
    v[80:] = "move"
    assert signal(c) is None


def test_sequential_payloads_are_anchored_to_their_own_pickup():
    from oneshot_retarget.sequence import segments

    trajectory = np.arange(20 * 2 * 7, dtype=float).reshape(20, 2, 7)
    c = dict(
        n=20,
        target=trajectory,
        payloads=np.eye(2, dtype=bool),
        timeline=np.array([[2, 6], [10, 15]]),
    )
    one, two = segments(c)
    np.testing.assert_equal(one["target"][18], trajectory[6])
    np.testing.assert_equal(two["target"][0], trajectory[10])
    np.testing.assert_equal(two["timeline"], [[-1, -1], [10, 15]])
    c["timeline"][1, 0] = 5
    with pytest.raises(ValueError, match="Overlapping"):
        segments(c)


def test_vertical_opposition_falls_back_to_signed_wrist_side():
    from scipy.spatial.transform import Rotation

    from oneshot_retarget.carry import handle_frame, swing

    start = Rotation.identity()
    wrist = np.array([0.0, -0.10, 0.035])
    estimate = handle_frame(start, -0.08, 0, wrist, [0.001, 0, 0.02])
    np.testing.assert_allclose(estimate.apply([-1, 0, 0]), [0, -1, 0], atol=1e-10)
    upright = Rotation.from_euler("z", [[0.3], [-1.4], [2.3]])
    tilted = Rotation.from_rotvec([0.30, 0.45, 0]) * upright
    np.testing.assert_allclose(swing(upright), 0, atol=1e-10)
    np.testing.assert_allclose(swing(tilted), [[0.30, 0.45, 0]] * 3, atol=1e-10)


def test_smooth_wrist_ticks_keep_all_observations_and_ignore_quaternion_signs():
    from oneshot_retarget.kinematics import STRIDE, smooth_ticks

    y = np.zeros((11, 2, 7))
    y[:, :, 0] = np.linspace(-0.4, 0.4, 11)[:, None]
    y[:, :, 3] = 1.0
    y[1::2, 1, 3] = -1
    x = smooth_ticks(y)
    assert x.shape == (len(y) * STRIDE, 2, 7)
    np.testing.assert_allclose(x[::STRIDE, :, :3], y[:, :, :3], atol=1e-12)
    np.testing.assert_allclose(x[..., 3], 1.0)
    np.testing.assert_allclose(x[-STRIDE:, 0, 0], 0.4)
    assert y[1, 1, 3] == -1


def test_loaded_transport_keeps_original_targets_and_settles_before_release():
    from oneshot_retarget.sequence import flight

    p = np.zeros((101, 7))
    p[:, 3] = 1
    p[:, 0] = np.clip(np.linspace(-0.1, 0.9, len(p)), 0.0, 0.8)
    before = p.copy()
    y = flight(p, 10, 90, 1 / 30)
    np.testing.assert_array_equal(p, before)
    np.testing.assert_allclose(y[:11], p[:11])
    assert y[50, 2] > p[50, 2]
    np.testing.assert_allclose(y[88:], np.tile(p[90], (13, 1)))


def test_landing_uses_airborne_offset_when_the_object_rocks_after_release():
    from scipy.spatial.transform import Rotation

    from oneshot_retarget.kinematics import quat, rotation
    from oneshot_retarget.transport import landing

    n = 50
    goal = np.zeros((n, 1, 7))
    goal[:, 0, 3:] = quat(Rotation.from_euler("z", np.linspace(0, 0.9, n)[:, None]))
    c = dict(
        dt=1 / 30,
        target=goal,
        timeline=np.array([[5, 40]]),
        rest=np.array([[True, True]]),
    )
    trajectory = goal.copy()
    r = rotation(goal[:, 0, 3:]) * Rotation.from_rotvec([0.05, 0, 0])
    trajectory[:, 0, 3:] = quat(r)
    trajectory[:, 0, :3] = r.apply([0, 0, -0.003])
    result = dict(object_pose=trajectory, support=np.arange(n) >= 36)
    before = goal.copy()
    assert not landing(c, result)[1]
    # Later deflection on the table must not change the fitted airborne slip.
    trajectory[36:, 0, :3] = [0.028, 0, 0]
    trajectory[-1, 0, :3] = 0
    peak, adjust = landing(c, result)
    assert peak == pytest.approx(0.028)
    shift, turn = adjust[0]
    np.testing.assert_allclose(turn[-1], [-0.05, 0, 0], atol=1e-12)
    np.testing.assert_allclose(shift[-1], [0, 0, 0.003], atol=1e-12)
    assert not shift[:20].any() and not turn[:20].any()
    np.testing.assert_array_equal(goal, before)
    result["support"][:] = True
    assert not landing(c, result)[1]
    result["support"][:] = False
    c["rest"][0, 1] = False
    assert not landing(c, result)[1]


def test_pickup_resists_only_an_observed_downward_dip_after_load_loss():
    from oneshot_retarget.sequence import flight

    p = np.zeros((101, 7))
    p[:, 3] = 1
    p[:, 0] = np.clip(np.arange(len(p)) - 10, 0, 80) * 0.001
    p[11:15, 2] = -0.001
    before = p.copy()
    direct = flight(p, 10, 90, 1 / 30)
    adjusted = flight(p, 10, 90, 1 / 30, sag=0.002)
    assert direct[11, 2] < 0 < adjusted[11, 2]
    assert 0 < adjusted[11, 0] < direct[11, 0]
    np.testing.assert_allclose(adjusted[25:45], direct[25:45])
    np.testing.assert_array_equal(p, before)


def test_early_pressure_cannot_erase_a_later_measured_reach():
    from oneshot_retarget.rounds import lost_reach

    n = 50
    c = dict(verbs=["grasp"] * 32 + ["move"] * 18, dt=1 / 30)
    wrist = np.zeros((n, 2, 7))
    wrist[:, :, 0] = np.arange(n)[:, None] * 0.004
    valid = np.ones((n, 2), bool)
    on = valid.copy()
    on[:4] = False
    ref = dict(wrist=wrist, valid=valid)
    assert not lost_reach(c, ref, on, wrist)
    stopped = wrist.copy()
    stopped[5:, 1] = wrist[5, 1]
    assert lost_reach(c, ref, on, stopped) == [1]
    stopped[:, 0, 0] *= -1
    assert lost_reach(c, ref, on, stopped) == [0, 1]
    on[:, 0] = False
    assert lost_reach(c, ref, on, stopped) == [1]
    valid[:, 1] = False
    assert not lost_reach(c, ref, on, stopped)


def test_squeeze_increases_only_after_productive_low_impact_attempts():
    from oneshot_retarget.rounds import choose

    rows = [
        dict(
            geometry=0,
            lift=0.04,
            gain=gain,
            reason="slip",
            maxOverlapMm=0.8,
            peakN=5,
            sourceFrames=120,
            firstDeviation=t,
        )
        for gain, t in [(1.0, 42), (1.65, 80)]
    ]
    pool = [(0.0, [object()]), (0.1, [object()])]
    j, force, height = choose(pool, rows, rows[-1])
    assert j == 0 and force > 1.65 and height == 0.04
    rows[-1]["peakN"] = 60.0
    assert choose(pool, rows, rows[-1]) == (1, 1.0, 0.04)
    # An impact after the loss of contact says nothing about pinch force.
    rows[-1].update(loadedPeakN=4, loadedOverlapMm=0.2, maxOverlapMm=5)
    assert choose(pool, rows, rows[-1]) == (0, 2.25, 0.04)


def test_handoff_height_uses_only_jointly_observed_samples():
    from types import SimpleNamespace

    from oneshot_retarget.roles import exchange_cost

    c = window()
    c["edges"][:] = 1
    c["extent"][0] = [0.07, 0.07, 0.27]
    c["target"] = np.tile([[[0, 0, 1, 1, 0, 0, 0]]], (c["n"], 1, 1))
    c["hand21_world_m"][:11, 0, :, 2] = 1.1
    c["ik_valid"][:11, 1] = False
    ref = dict(valid=c["ik_valid"])
    point = SimpleNamespace(point=[0.01, 0, -0.1])
    grip = SimpleNamespace(k=0, h=0, patches=[point])
    assert exchange_cost(c, ref, grip) < 1.0e-8
    point.point[2] = 0.1
    assert exchange_cost(c, ref, grip) > 1
    c["edges"][:, 0, 1] = 0
    assert exchange_cost(c, ref, grip) == 0


def test_rim_requires_a_real_plate_and_four_downward_walls():
    import mujoco as mj

    from oneshot_retarget.rim import profile

    parts = ['<geom type="box" size=".10 .12 .002"/>']
    for sign in (-1, 1):
        parts.extend(
            [
                f'<geom type="box" size=".001 .12 .01" pos="{sign * 0.1} 0 -.01"/>',
                f'<geom type="box" size=".10 .001 .01" pos="0 {sign * 0.12} -.01"/>',
            ]
        )

    def make(text):
        xml = f"<mujoco><worldbody><body><freejoint/>{text}</body></worldbody></mujoco>"
        return mj.MjModel.from_xml_string(xml)

    assert len(profile(make("".join(parts)), 1)[1]) == 4
    assert profile(make("".join(parts[:-1])), 1) is None
    assert profile(make("".join(parts).replace("-.01", ".01")), 1) is None


def test_vertical_contacts_follow_the_measured_digit_order_and_available_height():
    from oneshot_retarget.grip import vertical_contacts

    tip = np.zeros((5, 3))
    tip[1:, 2] = [0.035, 0.015, -0.015, -0.047]
    tip[1:, 0] = [-0.036, -0.050, -0.046, -0.027]
    along = np.array([1.0, 0.0, 0.0])

    def contacts(t):
        return vertical_contacts(t, (0, 1, 2, 3, 4), along, 0.08)

    pts = contacts(tip)
    assert pts[0] == (0.0, 0.0)
    assert np.all(np.diff([pts[i][1] for i in range(1, 5)]) < 0)
    assert max(abs(dz) for dx, dz in pts.values()) <= 0.032
    assert max(abs(dx) for dx, dz in pts.values()) <= 0.010
    mirrored = contacts(tip * [1, 1, -1] + [1, 0, 0.08])
    for i, (dx, dz) in pts.items():
        np.testing.assert_allclose(mirrored[i], [dx, -dz], atol=1e-12)


def test_support_edge_for_vertical_opposition_keeps_mass_over_surface():
    from oneshot_retarget.carry import support_center

    origin = np.array([0.5, 0.1, 1.0])
    grip = origin + np.array([-0.035, 0.025, 0.0])
    radius = 0.12
    for vector in ([0.0, 1.0, 0.2], [1.0, 0.0, -0.1]):
        np.testing.assert_allclose(
            support_center(origin, grip, vector, radius), origin[:2]
        )
    edge = support_center(origin, grip, [0.003, 0.004, 0.03], radius)
    assert np.linalg.norm(origin[:2] - edge) <= radius - 0.012
    assert np.linalg.norm(grip[:2] - edge) > radius


def test_spring_stroke_requires_a_contact_with_positive_lever_arm():
    from types import SimpleNamespace

    from oneshot_retarget.grip import Patch
    from oneshot_retarget.kinematics import rotation
    from oneshot_retarget.lever import contact_motion, drive

    m = SimpleNamespace(
        jnt_bodyid=np.array([0]),
        geom_bodyid=np.array([0]),
        body_quat=np.array([[1.0, 0.0, 0.0, 0.0]]),
        body_pos=np.zeros((1, 3)),
        jnt_pos=np.zeros((1, 3)),
        jnt_axis=np.array([[0.0, 1.0, 0.0]]),
        jnt_range=np.array([[0.0, 0.4]]),
    )
    jac = np.zeros((1, 3, 21))
    jac[0, 0, 7] = 0.1
    patch = Patch(1, 0, np.array([0.0, 0.0, -0.02]), np.array([1.0, 0.0, 0.0]))
    grip = SimpleNamespace(
        h=0, patches=[patch], jac=jac, info={"variant": {"leverJoint": 0}}
    )
    contact = contact_motion(m, grip)
    assert contact is not None
    assert contact[-1] == pytest.approx(0.02)
    c = dict(verbs=np.array(["hold"] * 30 + ["squeeze"] * 31 + ["hold"] * 30))
    cmd = drive(
        SimpleNamespace(m=m), c, grip, dict(target=np.full((91, 2), 0.5)), contact
    )
    assert cmd[0, 7] > 0 and cmd[45, 7] < 0 and cmd[-1, 7] > 0
    assert not np.any(np.delete(cmd, 7, axis=1))
    patch.normal *= -1
    assert contact_motion(m, grip) is None
    # A rigid change of the tool's world pose does not change its moment arm.
    R = rotation(np.array([0.5, 0.5, 0.5, 0.5]))
    m.body_quat[0] = [0.5, 0.5, 0.5, 0.5]
    patch.point = R.apply(patch.point)
    patch.normal = R.apply(-patch.normal)
    assert contact_motion(m, grip)[-1] == pytest.approx(0.02)


def test_press_is_relative_to_tilted_face_with_stationary_endpoints():
    from oneshot_retarget.lever import press_path

    c = dict(target=np.zeros((35, 2, 7)))
    c["target"][:, 1, 3:] = [2**-0.5, 0, 2**-0.5, 0]
    before = c["target"].copy()
    delta = press_path(c, dict(recipient=1, window=(5, 29)), 0.0035)
    np.testing.assert_allclose(delta[:6], 0.0)
    np.testing.assert_allclose(delta[29:], 0.0)
    np.testing.assert_allclose(delta[15], [-0.0035, 0.0, 0.0], atol=1e-12)
    np.testing.assert_array_equal(c["target"], before)


def test_steadying_needs_contiguous_same_hand_evidence_on_a_resting_part():
    from oneshot_retarget.roles import support_until

    c = dict(
        n=60,
        dt=1 / 30,
        timeline=np.array([[0, 10], [4, 40]]),
        rest=np.array([[False, True], [True, True]]),
        edges=np.zeros((60, 2, 2)),
    )
    c["edges"][:, 0, 1] = 1
    c["edges"][:, 1, 0] = 1
    on = np.ones((60, 2), bool)
    on[12, 1] = False
    on[32:40, 1] = False
    before = c["timeline"].copy()
    assert support_until(c, dict(on=on)) == {(0, 1): 31}
    np.testing.assert_array_equal(c["timeline"], before)
    c["edges"][17:, 0, 1] = 0
    assert support_until(c, dict(on=on)) == {(0, 1): 16}
    assert not support_until(c, dict(on=on & [True, False]))
    c["rest"][0, 1] = False
    assert not support_until(c, dict(on=on))


def test_material_flow_requires_feed_work_wetting_and_terminal_retention():
    from oneshot_retarget.material import Barrel, flow

    bore = Barrel(0.003, 0.04, 0.004, 0.00065, 0.0016, 0.002)
    trace = np.tile([0.0001, 1e-6, 1, 9.81, 9.81], (300, 1))
    dt = 0.002
    hot = flow(bore, trace, dt, molten=True)
    assert hot["coversBore"] and hot["retainedUl"] > 0
    assert hot["supplyMm"] == pytest.approx(
        1000 * bore.roller_radius * trace[:, 0].sum()
    )
    assert hot["totalFeedUl"] == pytest.approx(
        hot["tipUl"] + hot["retainedUl"] + hot["lostUl"]
    )
    assert 0 < hot["hydraulicWorkUJ"] <= hot["availableWorkUJ"]
    for controls in [
        dict(molten=False),
        dict(molten=True, meeting=False),
        dict(molten=True, coupled=False),
    ]:
        assert flow(bore, trace, dt, **controls)["retainedUl"] == 0
    for j in range(3):
        inactive = trace.copy()
        inactive[:, j] = 0
        assert flow(bore, inactive, dt, molten=True)["retainedUl"] == 0
    trace[-1, -1] = 1e5
    shaken = flow(bore, trace, dt, molten=True)
    assert not shaken["coversBore"] and shaken["lostUl"] == pytest.approx(
        hot["retainedUl"]
    )


def test_material_hydraulic_limit_finite_stock_and_invalid_input():
    from dataclasses import replace

    from oneshot_retarget.material import Barrel, Material, flow

    bore = Barrel(0.003, 0.04, 0.004, 0.00065, 0.0016, 0.002)
    trace = np.tile([0.001, 1e-12, 0.0, 0.0, 0.0], (200, 1))
    x = flow(bore, trace, 0.002, molten=True)
    y = flow(bore, trace, 0.002, Material(10.0), molten=True)
    assert 0 < y["totalFeedUl"] < x["totalFeedUl"]
    assert x["hydraulicWorkUJ"] == pytest.approx(x["availableWorkUJ"])
    trace[:, 1] = 1
    small = replace(bore, stock_length=1e-4)
    assert flow(small, trace, 0.002, molten=True)["supplyMm"] == pytest.approx(0.1)
    for invalid in [
        trace[:0],
        trace[:, :4],
        trace * np.nan,
        -trace,
        trace + [0, 0, 2, 0, 0],
    ]:
        with pytest.raises(ValueError):
            flow(bore, invalid, 0.002, molten=True)
    for bad in [None, "cold", 1]:
        with pytest.raises(ValueError):
            flow(bore, trace, 0.002, molten=bad)
    with pytest.raises(ValueError):
        flow(bore, trace, 0.002, Material(0), molten=True)


def test_conditional_material_cannot_override_any_other_mechanism_or_native_verdict():
    from oneshot_retarget.verify import verdict

    missing = ["adhesive_or_assembly_modelled"]
    evidence = dict(dispensing=dict(hotModelPassed=True))
    assert verdict(True, {}, missing, evidence) == (False, True)
    assert verdict(True, {}, missing, {}) == (False, False)
    assert verdict(False, {}, missing, evidence) == (False, False)
    assert verdict(True, {"other": False}, missing, evidence) == (False, False)
    assert verdict(True, {}, missing + ["other"], evidence) == (False, False)
    assert verdict(True, {"seated": True}, [], {}) == (True, True)


def test_pressure_modulation_is_masked_relative_smooth_and_bounded():
    from oneshot_retarget.force import modulate

    n = 48
    target = np.tile([0.5, 0.5], (n, 1))
    target[:24, 0] = 0.0
    target[24:, 0] = 1.0
    mask = np.ones_like(target, bool)
    mask[0] = False
    measured = np.full_like(target, 0.5)
    measured[-1] = 0
    sensors = dict(target=target, mask=mask)
    factor = modulate(sensors, measured, 1 / 30)
    assert factor[8, 0] < factor[32, 0]
    np.testing.assert_array_equal(factor[:, 1], 1)
    np.testing.assert_equal(factor[[0, -1]], 1)
    assert factor.min() >= 0.65 and factor.max() <= 2.7
    assert modulate(sensors, measured, 1 / 30, conservative=True).min() >= 1.0
    other = target.copy()
    other[~mask] = np.nan
    np.testing.assert_array_equal(
        factor, modulate(dict(sensors, target=other), measured, 1 / 30)
    )


def test_full_clock_schmitt_edges_are_anatomical_and_reset_at_missing_data():
    from oneshot_retarget.rounds import timing, timing_cost
    from oneshot_retarget.scene import activity

    load = np.zeros((60, 2))
    age = np.zeros((60, 2, 11))
    load[12:42, 1] = 0.13
    load[20:30, 1] = 0.045
    changes, sustained = activity(load, age)
    assert sustained[14:41, 1].all()
    assert list(changes[changes != 0]) == [1, -1]
    assert not changes[:, 0].any()
    contact = np.where(np.cumsum(changes, 0) > 0, 0.5, 0.0)
    assert timing_cost(timing(changes, contact)) == 0
    events = timing(changes, np.roll(contact, 4, axis=0))
    assert timing_cost(events) == 8
    assert all(e["handIndex"] == 1 for e in events)
    age[10:17, 1, 3] = 60
    changes, sustained = activity(load, age)
    assert not sustained[10:17, 1].any()
    assert not (changes == 1).any()


def test_retiming_changes_only_near_a_confirmed_grasp_boundary():
    from types import SimpleNamespace

    from oneshot_retarget.roles import retime

    c = dict(timeline=np.array([[20, 75]]), n=100)
    grip = SimpleNamespace(k=0, h=1, info=dict(windows=[(20, 75)]))
    events = [
        dict(handIndex=0, frame=4, sim=20, transition="rise"),
        dict(handIndex=1, frame=32, sim=46, transition="fall"),
        dict(handIndex=1, frame=80, sim=None, transition="fall"),
    ]
    assert not retime(c, [grip], events, 1)
    events.append(dict(handIndex=1, frame=8, sim=18, transition="rise"))
    assert retime(c, [grip], events, 0.5) == {(0, 1): [(15, 75)]}
    assert grip.info["windows"] == [(20, 75)]
    np.testing.assert_equal(c["timeline"], [[20, 75]])
    # A slow rise can cross the event threshold after first bearing load.
    events[-1]["frame"] = 30
    on = np.zeros((100, 2), bool)
    on[20:, 0] = True
    on[24:, 1] = True
    assert retime(c, [grip], events, 1, on=on) == {(0, 1): [(24, 75)]}
    on[20:24, 1] = True
    assert not retime(c, [grip], events, 1, on=on)
    assert not retime(c, [grip], events, 1, release_only=True)


def test_pad_closure_uses_only_the_same_hands_measured_gap_at_placement(monkeypatch):
    from types import SimpleNamespace

    from oneshot_retarget import force as solver

    layout = SimpleNamespace(
        m=None,
        d=SimpleNamespace(qpos=np.zeros(1)),
        pad=np.array([[11], [12]]),
    )
    grip = SimpleNamespace(
        k=0, h=1, patches=[SimpleNamespace(geom=7, digit=0)], opening=np.ones(21)
    )
    c = dict(timeline=np.array([[3, 12]]), rest=np.array([[True, True]]))
    event = dict(handIndex=1, transition="fall", frame=14, sim=10)
    on = np.ones((18, 2), bool)
    qpos = np.zeros((len(on), 1))
    qpos[10:13, 0] = np.array([0.05, 0.10, 0.15]) * solver.PAD_OPENING_M
    before = qpos.copy()
    monkeypatch.setattr(solver.mj, "mj_fwdPosition", lambda m, d: None)

    def distance(scene, surface, pad):
        assert surface == 7 and pad == 12
        return (scene.d.qpos.item(),)

    monkeypatch.setattr(solver, "closest", distance)

    def close(**changes):
        return solver.hold_until_supported(
            layout, c, [grip], on, [dict(event, **changes)], 16, qpos
        )

    delta = close()
    np.testing.assert_allclose(delta[10 * 16 : 13 * 16 : 16, 21], [-0.05, -0.10, -0.15])
    np.testing.assert_array_equal(qpos, before)
    assert not delta[: 9 * 16].any() and not delta[15 * 16 :].any()
    assert not delta[:, :21].any()
    assert not close(handIndex=0).any() and not close(transition="rise").any()
    assert not close(sim=None).any() and not close(sim=5).any()
    assert not close(frame=12).any()
    on[11, 1] = False
    assert not close().any()
    on[11, 1] = True
    c["rest"][0, 1] = False
    assert not close().any()
    c["rest"][0, 1] = True
    qpos[11] = solver.PAD_OPENING_M
    assert not close().any()


@pytest.mark.parametrize(
    "hand, digit, joints", [(0, 0, slice(0, 5)), (1, 3, slice(13, 17))]
)
def test_withdrawal_clears_only_the_unloaded_striking_digit(
    monkeypatch, hand, digit, joints
):
    from types import SimpleNamespace

    from oneshot_retarget import force as solver

    n, stride = 14, 4
    layout = SimpleNamespace(
        q=np.arange(42).reshape(2, 21), lo=-np.ones((2, 21)), hi=np.ones((2, 21))
    )
    c = dict(timeline=np.array([[1, 5]]), rest=np.array([[True, True]]))
    sensors = dict(on=np.zeros((n, 2), bool), mask=np.ones((n, 2), bool))
    sensors["on"][:6, hand] = True
    cmd = dict(
        stride=stride,
        ctrl=np.zeros((n * stride, 42)),
        wrist=np.zeros((n * stride, 2, 7)),
    )
    loads = np.zeros((n, 1, 2, 6))
    loads[[5, 6, 11], 0, hand, digit] = 0.7
    result = dict(
        object_region_n=loads,
        qpos=np.full((n, 42), 0.25),
        object_pose=np.zeros((n, 1, 7)),
        support=np.ones(n),
    )
    result["object_pose"][12:, 0, 0] = 0.08

    def project(scene, poses, wrist, fingers, active, *, passes, mobile):
        assert not mobile and (active == -1).all()
        assert not poses.any() and (fingers == 0.25).all()
        return wrist, fingers + 0.2, []

    monkeypatch.setattr(solver, "clear", project)

    def propose():
        return solver.clear_withdrawal(layout, c, sensors, cmd, result)

    corrected, strike = propose()
    assert strike == dict(hand=hand, digit=digit, object=0, first=9, hit=11)
    assert not cmd["ctrl"].any() and corrected["wrist"] is cmd["wrist"]
    expected = np.zeros_like(cmd["ctrl"]).reshape(-1, 2, 21)
    expected[9 * stride :, hand, joints] = 0.12
    np.testing.assert_allclose(corrected["ctrl"], expected.reshape(-1, 42))
    sensors["on"][10, hand] = True
    assert propose() is None
    sensors["on"][10, hand] = False
    sensors["mask"][11, hand] = False
    assert propose() is None
    sensors["mask"][11, hand] = True
    result["support"][10] = 0
    assert propose() is None
    result["support"][10] = 1
    c["rest"][0, 1] = False
    assert propose() is None
    c["rest"][0, 1] = True
    loads[7:11, 0, hand, digit] = 0.7
    assert propose() is None


def test_clearance_cost_penalizes_the_other_workpiece_during_assembly():
    from types import SimpleNamespace

    from oneshot_retarget.roles import clearance_cost

    target = np.zeros((3, 2, 7))
    target[:, :, 3] = 1.0
    target[2, :, 0] = 0.1
    q = np.zeros(21)
    grips = [SimpleNamespace(k=h, wrist=target[0, h], q=q) for h in range(2)]
    data = SimpleNamespace(contact=[])

    def set_state(pose, wrist, fingers):
        np.testing.assert_equal(wrist, pose)
        g = 3 if pose[0, 0] > 0 else 2
        data.contact = [SimpleNamespace(geom=np.array([0, g]), dist=-0.002)]

    layout = SimpleNamespace(
        d=data,
        hand=np.array([0, 1, -1, -1]),
        object=np.array([-1, -1, 0, 1]),
        set=set_state,
    )
    assert clearance_cost(layout, dict(target=target), grips) == 0
    assert clearance_cost(layout, dict(target=target), grips, range(3)) > 0


def test_switch_clock_does_not_infer_temperature_or_credit_future_or_failed_presses():
    from oneshot_retarget.material import powered_interval

    def press(t, on, passed=True):
        event = dict(
            kind="loaded_mechanical_contact_closed", time_s=0.25, relay_latched=on
        )
        switch = dict(powerStateModelled=True, enabled=dict(events=[event]))
        return dict(
            sourceStartS=t,
            handAndDynamics=passed,
            mechanismEvidence=dict(switch=switch),
        )

    def use(t):
        return dict(
            sourceStartS=t,
            track=str(t),
            mechanismEvidence=dict(dispensing=dict(firstFeedS=0.75)),
        )

    result = powered_interval(
        [
            use(51),
            press(30, False),
            use(25),
            press(10, True),
            use(6),
            press(2, True, False),
        ]
    )
    assert [a["possibleWarmupS"] for a in result["applications"]] == [None, 15.5, None]
    assert result["measuredTemperature"] is None
    assert not result["continuousPowerObserved"]


@pytest.mark.parametrize("leading", [0, 1])
def test_joint_lift_distinguishes_prior_contact_from_a_second_hand_reaching(leading):
    from oneshot_retarget.roles import first_touch

    c = window()
    c["motion_reference"] = "fused"
    c["dt"] = 1.0 / 30
    c["edges"][:] = 1
    c["verbs"] = np.array(["grasp"] * 9 + ["lift"] * 12)
    c["relative_load"][:6, 1 - leading] = 0
    c["relative_load"][:2, leading] = 0
    c["hand21_world_m"][:, 1, :, 1] += 0.15
    baseline = c["hand21_world_m"].copy()
    c["hand21_world_m"][:6, 1 - leading, :, 1] += np.linspace(0.15, 0.0, 7)[:-1, None]
    trajectory, sensors, fits = estimate(c)
    assert fits[0]["first"] == 6
    assert np.allclose(trajectory[:6], trajectory[6])
    assert first_touch(c, sensors, 0, leading, 6) == 2
    assert first_touch(c, sensors, 0, 1 - leading, 6) == 6
    # Without a shared body fit, wrist separation cannot override first load.
    assert estimate(dict(c, motion_reference="optical"))[2][0]["first"] == 2
    # For a rigid two-hand reach the first hand can already be moving the part.
    c["hand21_world_m"] = baseline
    assert estimate(c)[2][0]["first"] == 2


def test_preload_requires_one_sustained_leading_hand_on_the_same_part():
    from oneshot_retarget.roles import first_touch

    on = np.zeros((30, 2), bool)
    on[[0, 1, 5, 20, 21, 22, 24], 0] = True
    on[24, 1] = True
    c = dict(dt=1.0 / 30, edges=np.ones((30, 2, 2)))
    c["edges"][:24, 1] = 0
    assert first_touch(c, {"on": on}, 0, 0, 24) == 20
    assert first_touch(c, {"on": on}, 1, 0, 24) == 24
    on[21, 1] = True
    assert first_touch(c, {"on": on}, 0, 0, 24) == 24
    assert first_touch(c, {"on": on}, 0, 1, 0) == 0


def test_stack_sag_correction_keeps_clear_of_the_nearby_support():
    from oneshot_retarget.sequence import flight

    pose = np.zeros((100, 7))
    pose[:, 3] = 1.0
    pose[:, 0] = np.clip((np.arange(100) - 30) / 32.0, 0, 1) * 0.40
    pose[23:34, 2] = -0.016
    original = pose.copy()
    fixed = flight(pose, 4, 88, 1.0 / 30, sag=0.0, footprint=[0.21, 0.18, 0.08])
    assert fixed[23:32, 2].min() > 0.006
    assert fixed[4, 2] == fixed[88, 2] == 0
    level = flight(pose, 4, 88, 1.0 / 30, sag=0.0)
    np.testing.assert_equal(fixed[:, :2], level[:, :2])
    np.testing.assert_equal(pose, original)


def test_posture_feedback_retains_the_other_hands_feasible_grasp():
    from types import SimpleNamespace

    from oneshot_retarget.rounds import choose

    def make(h, mm):
        return SimpleNamespace(h=h, info=dict(motion=[mm, 0.0]))

    held, missed = make(0, 8), make(1, 90)
    ranked = [
        (1.0, [held, missed]),
        (1.1, [make(0, 8), make(1, 4)]),
        (1.3, [held, make(1, 44)]),
        (1.4, [held, make(1, 22)]),
    ]
    best = dict(
        geometry=0,
        gain=0.75,
        lift=0.025,
        reason="posture",
        forecastPhysics=True,
        motionReasons=[[], ["medianWristMm_exceeded"]],
    )
    assert choose(ranked, [best], best) == (3, 0.75, 0.025)


def test_contact_on_a_passive_payload_does_not_count_as_the_grip():
    from oneshot_retarget.sequence import passive_contacts

    timeline = np.array([[1, 4], [-1, -1], [10, 20]])
    c = dict(timeline=timeline, payloads=np.ones((3, 3), bool))
    normal = np.zeros((22, 3, 2, 6))
    normal[:6, 0] = 1
    normal[9:, 2] = 1
    result = dict(object_region_n=normal)
    assert passive_contacts(c, result) == []
    # Include the open reach between two grasps. Sum regions per hand.
    normal[7, 1, 0, 1:3] = 0.03
    normal[8, 1, :, 0] = 0.03
    assert passive_contacts(c, result) == [7]
    assert passive_contacts(dict(timeline=timeline), result) == []


def test_reach_recovery_preserves_load_balance_unless_the_object_drifts():
    from oneshot_retarget.rounds import reach_plan

    plan = dict(softPickup=True)
    contact = dict(failed=["peak_overlap_1_5mm"])
    assert reach_plan(plan, contact) == dict(softPickup=True, recoverReach=True)
    balanced = dict(plan, balanceWrists=True)
    assert reach_plan(balanced, contact) == dict(balanced, recoverReach=True)
    for drift in ("position_rmse_25mm", "path_50mm", "endpoint_20mm"):
        row = dict(failed=[*contact["failed"], drift])
        assert reach_plan(plan, row) == dict(balanced, recoverReach=True)
    assert plan == dict(softPickup=True)


def test_landing_feedback_distinguishes_post_release_drift_from_early_slip():
    from oneshot_retarget.rounds import late_placement

    c = dict(timeline=np.array([[1, 18], [23, 40]]))
    drift = dict(firstDeviation=42, failed=["endpoint_20mm", "path_50mm"])
    assert late_placement(c, drift)
    assert late_placement(c, dict(drift, failed=["endpoint_20mm"]))
    assert not late_placement(c, dict(drift, failed=[]))
    assert not late_placement(c, dict(drift, firstDeviation=39))
    assert not late_placement(c, dict(drift, failed=["endpoint_20mm", "forearm"]))


def test_exchange_returns_only_the_cleared_free_hand_to_its_observed_reach():
    from types import SimpleNamespace

    from oneshot_retarget.exchange import approach

    grips = [
        SimpleNamespace(
            h=h,
            wrist=np.array([0.1, 0, 0]),
            patches=[SimpleNamespace(point=[0, 0, h * 0.04])],
            q=np.zeros(21),
            opening=np.ones(21) * 0.1,
            info={"windows": [window]},
        )
        for h, window in enumerate([(0, 8), (6, 36)])
    ]
    hi = np.ones((2, 21))
    layout = SimpleNamespace(lo=-hi, hi=hi)
    pose = np.tile([0.0, 0, 0, 1, 0, 0, 0], (42, 1))

    def reach(x):
        w = np.zeros((len(pose), 2, 3))
        measured = w.copy()
        measured[:, 0, 0] = x
        q = np.zeros((len(w), 2, 21))
        load = np.zeros((len(w), 2))
        active = np.zeros_like(load, int)
        approach(layout, grips, pose, measured, w, q, load, active)
        return w

    close, far = reach(0.16), reach(-0.50)
    np.testing.assert_array_equal(far[:, 1], close[:, 1])
    np.testing.assert_array_equal(far[:17, 0], close[:17, 0])
    np.testing.assert_array_equal(far[37:, 0], close[37:, 0])
    assert np.linalg.norm(far[25, 0] - [-0.5, 0, 0]) == pytest.approx(0.18)
