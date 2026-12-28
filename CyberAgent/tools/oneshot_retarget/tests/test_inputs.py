"""Check the external-input boundary without a recording or a robot model."""

import json

import numpy as np
import pytest

from oneshot_retarget import common, prepare, retarget, scene, sensors, stereo
from oneshot_retarget.__main__ import options
from oneshot_retarget.paths import checked


def scan(stamp, raw, mask=1, saturated=False):
    return dict(
        epoch_offset_ns=1000,
        contact_read_raw_ns=[stamp],
        valid_mask=mask,
        saturated_mask=int(saturated),
        raw=[raw],
        sequence=raw,
    )


def test_last_valid_channel_at_or_before_exposure():
    scans = [scan(10, 1), scan(20, 2, mask=0), scan(30, 3), scan(40, 4, saturated=True)]
    stamps = np.array([1000, 1010, 1025, 1030, 1039, 1041, 100001040])
    values, times, ids, valid = sensors.sample_channel(scans, 0, stamps)
    assert valid.tolist() == [False, True, True, True, True, False, False]
    assert values[valid].tolist() == ids[valid].tolist() == [1, 1, 3, 3]
    assert np.all(times[valid] <= stamps[valid])
    with pytest.raises(ValueError, match="clock"):
        sensors.sample_channel(scans[::-1], 0, stamps)
    with pytest.raises(ValueError, match="Missing"):
        sensors.sample_channel(scans, 1, stamps)


def test_age_limit_is_inclusive():
    stamp = 1010
    exposure = stamp + np.array([50_000_000, 50_000_001])
    valid = sensors.sample_channel([scan(10, 2)], 0, exposure)[-1]
    assert valid.tolist() == [True, False]


def test_profile_ignores_unsampled_prefix_and_uses_relative_levels():
    signal = np.full((100, 11), 45.0)
    signal[50:] = 56
    profile = sensors.profile(signal)
    assert profile["baseline_adc"] == [45.0] * 11
    assert profile["noise_floor_adc"] == [1.0] * 11
    assert profile["normalization_divisor"] == 110.0
    assert sensors.profile(np.vstack([np.full((3, 11), np.nan), signal])) == profile
    signal[:, 4] = np.nan
    with pytest.raises(ValueError):
        sensors.profile(signal)


def test_camera_projection_and_inverse_rays():
    camera = np.repeat(np.eye(4)[None], 3, axis=0)
    camera[:, :3, 3] = [[0, 0, 0], [1, -1, 0], [0, 0, 0]]
    points = np.array([[0.0, 0.0, 1.0], [1.3, -0.7, 2.0], [-0.3, 0.6, 1.0]])
    lens = np.array([305.0, 311.0, 480.0, 300.0, 0.02, -0.004, 0.0001, 0.0])
    uv = common.project(points, camera, lens)
    np.testing.assert_allclose(uv[0], [480, 300])
    directions = points - camera[:, :3, 3]
    directions /= np.linalg.norm(directions, axis=1)[:, None]
    np.testing.assert_allclose(
        common.rays(uv, camera, lens), directions, rtol=0, atol=1e-11
    )


def test_triangulation_uses_camera_extrinsics_and_accepted_matches(
    tmp_path, monkeypatch
):
    lens = np.array([290.0, 300.0, 480.0, 300.0, 0.0, 0.0, 0.0, 0.0])
    intr = dict(intrinsics=(2 * lens[:4]).tolist(), distortion_coeffs=lens[4:].tolist())
    calibrations = []
    eyes = []
    for x in (0.0, 0.08):
        extrinsic = np.eye(4)
        extrinsic[0, 3] = -x
        eyes.append(np.linalg.inv(extrinsic))
        calibrations.append(
            dict(
                intrinsic=intr,
                extrinsic=dict(T_self_ref_flat=extrinsic.ravel().tolist()),
            )
        )
    dest = tmp_path / "derived/optical"
    dest.mkdir(parents=True)
    (dest / "camera_params.json").write_text(json.dumps(dict(cameras=calibrations)))
    monkeypatch.setattr(scene, "WORK", tmp_path)
    point = np.array([0.05, 0.08, 0.67])
    xy = common.project(np.tile(point, (2, 1)), np.array(eyes), lens)
    stereo_data = dict(
        homography_inlier=np.array([True, False]),
        xy_pair=np.stack([xy, xy[::-1]]),
        source_frame=np.array([13]),
        sample_index=np.zeros(2, int),
        object_index=np.ones(2, int),
    )
    t, k, xyz = scene.triangulate(np.eye(4)[None], 13, stereo_data)
    assert t.tolist() == [0] and k.tolist() == [1]
    np.testing.assert_allclose(xyz[0], point, rtol=0, atol=1e-10)
    with pytest.raises(ValueError, match="outside"):
        scene.triangulate(np.eye(4)[None], 14, stereo_data)


def test_stereo_matches_require_distinguishable_bidirectional_descriptors():
    xy = np.array([[0.0, 4.0], [4.0, 7.0], [2.0, 3.0]], np.float32)
    desc = np.eye(3, dtype=np.float32)
    left, right, distance = stereo.matches(xy, desc, xy + 1, desc)
    np.testing.assert_array_equal(left + 1, right)
    assert len(left) == 3 and not distance.any()
    ambiguous = np.ones_like(desc)
    assert not len(stereo.matches(xy, ambiguous, xy, ambiguous)[0])
    assert not len(stereo.matches(xy, None, xy, desc)[0])


def test_no_fill_or_cross_hand_reuse_during_ik(tmp_path, monkeypatch):
    class Hand:
        def __init__(self, side):
            self.q = np.zeros(21)
            self.lo = self.q - 1
            self.hi = self.q + 1

        def fit(self, points, iterations):
            pose = np.zeros((22, 7))
            pose[:, 3] = 1.0
            return pose, None, points[[4, 8, 12, 16, 20]]

    path = tmp_path / "hands.npz"
    pts = np.ones((4, 2, 21, 3))
    pts[3, 0, 0] = np.nan
    np.savez(
        path,
        hand21_world_m=pts,
        valid=np.array([[True, True], [True, False], [True, True], [True, True]]),
        exact=np.array([True, True, False, True]),
    )
    monkeypatch.setattr(retarget, "SOURCE", path)
    monkeypatch.setattr(retarget, "SOURCE_FRAMES", 4)
    monkeypatch.setattr(retarget, "HandIK", Hand)
    arrays = retarget.load_ik(0, 4)
    assert arrays["ik_valid"].tolist() == [
        [True, True],
        [True, False],
        [False, False],
        [False, True],
    ]
    assert np.isnan(arrays["joints"][~arrays["ik_valid"]]).all()
    with pytest.raises(ValueError):
        retarget.load_ik(-1, 3)


def test_validated_clip_records(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "INPUTS", tmp_path)
    header = "index,track,action,objects,source_first,source_end_exclusive\n"
    row = "1,01_object,lift,object,0,7\n"
    csv = tmp_path / "clips.csv"
    csv.write_text(header + row)
    assert common.rows()[0]["track"] == "01_object"
    for bad in (
        row * 2,
        row.replace("01_object", "../other"),
        row.replace(",0,7", ",7,7"),
        row.replace(",object,", ",../object,"),
    ):
        csv.write_text(header + bad)
        with pytest.raises(ValueError):
            common.rows()


def test_input_tree_rejects_links_and_absolute_children(tmp_path):
    folder = tmp_path / "root"
    folder.mkdir()
    (folder / "a").write_text("v")
    (folder / "link").symlink_to(folder / "a")
    assert checked("a", folder) == folder / "a"
    for bad in ("link", "../file", folder / "a"):
        with pytest.raises(ValueError):
            checked(bad, folder)
    with pytest.raises(FileNotFoundError):
        checked("missing", folder)


def test_existing_measurements_are_not_overwritten(tmp_path, monkeypatch):
    from oneshot_retarget import paths

    monkeypatch.setattr(paths, "INPUTS", tmp_path)
    existing = tmp_path / "derived/glove"
    existing.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        prepare.prepare(["optical", "glove"])
    assert not (tmp_path / "derived/optical").exists()
    with pytest.raises(ValueError):
        prepare.prepare(["glove", "glove"])


def test_parser_prevents_mixing_outputs_and_inputs(tmp_path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    args = ["run", "--inputs", str(inputs), "--output"]
    for out in (inputs, inputs / "run"):
        with pytest.raises(SystemExit):
            options(args + [str(out)])
    valid = args + [str(tmp_path / "run")]
    assert "hand_model" not in vars(options(valid))
    with pytest.raises(SystemExit):
        options(valid + ["--hand-model", "other"])
    with pytest.raises(SystemExit):
        options(valid + ["--jobs", "0"])
