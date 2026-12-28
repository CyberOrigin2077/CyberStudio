"""Paired motion must work without a second pose source or a previous trial."""

import numpy as np
import pytest

from oneshot_retarget import body_observations as body
from oneshot_retarget import calibration, fused, paths, prepare, source
from oneshot_retarget.__main__ import execute, options
from oneshot_retarget.common import sha


@pytest.fixture
def paired(tmp_path, monkeypatch):
    n = 5
    monkeypatch.setattr(body, "COUNT", n)
    monkeypatch.setattr(body, "SOURCE", tmp_path / "no-legacy-body")
    monkeypatch.setattr(fused, "SOURCE", tmp_path / "body_hand_smplx.npz")
    monkeypatch.setattr(fused, "SENSORS", tmp_path / "sensors.npz")
    monkeypatch.setattr(fused, "lens", lambda: np.zeros(8))
    joints = np.arange(n * 55 * 3).reshape(n, 55, 3) / 100.0
    stamps = np.arange(n) * body.STEP_NS
    hands = np.repeat(joints[:, 20:22, None, :], 21, axis=2)
    hands[:, :, 1:, 0] += 0.04
    exact = np.array([1, 1, 0, 1, 1], bool)
    valid = np.repeat(exact[:, None], 2, axis=1)
    valid[3, 0] = False
    cam = np.broadcast_to(np.eye(4), (n, 4, 4))
    fit = dict(
        joints55_world_m=joints,
        hand21_world_m=hands,
        timestamps_ns=stamps,
        arm_4cam_reproj_err_px=np.ones((n, 4, 6)),
    )
    sensor = dict(
        source_frame=np.arange(n),
        capture_frame_index=np.arange(n) + 129,
        T_world_cam0=cam,
        original_hand_exposure=exact,
        source_hand_exact_valid=valid,
        exposure_ns=stamps,
        glove=np.ones((n, 2, 11)),
        relative_load=np.ones((n, 2)),
        ageMs=np.zeros((n, 2, 11)),
        adc=np.ones((n, 2, 11), int),
    )
    np.savez(fused.SOURCE, **fit)
    np.savez(fused.SENSORS, **sensor)
    monkeypatch.setitem(body.LINEAGE, "fusion", sha(fused.SOURCE))
    monkeypatch.setitem(body.PAIRED_LINEAGE, "fusion", sha(fused.SOURCE))
    for p in (fused.SOURCE, fused.SENSORS):
        monkeypatch.setitem(body.PAIRED_PINS, p.name, sha(p))
    return tmp_path / "raw", fit, sensor


def test_paired_motion_uses_the_original_wrists_elbows_clock_and_validity(paired):
    raw, fit, sensor = paired
    fused.pin(raw)
    window = dict(
        first=0,
        n=5,
        source_frame=np.arange(5),
        cam=sensor["T_world_cam0"],
        timestamps_ns=fit["timestamps_ns"],
        exact=sensor["original_hand_exposure"],
    )
    obs = body.load(raw, window)
    upper = fused.upper_body(obs)
    assert not obs["metadata"]["wrist_diagnostic_only"]
    np.testing.assert_array_equal(upper["elbow"], fit["joints55_world_m"][:, 18:20])
    np.testing.assert_array_equal(upper["shoulder"], fit["joints55_world_m"][:, 16:18])
    assert not upper["valid"][2].any()
    with np.load(raw / "footing/paired.npz", allow_pickle=False) as export:
        np.testing.assert_array_equal(export["hand21_world_m"], fit["hand21_world_m"])
        np.testing.assert_array_equal(export["hand21_world_m"][:, :, 0], upper["wrist"])
        np.testing.assert_array_equal(
            export["valid"], sensor["source_hand_exact_valid"]
        )
        assert not export["valid"][3, 0] and export["valid"][3, 1]
    with pytest.raises(ValueError, match="another motion source"):
        body.pin(raw)


@pytest.mark.parametrize("change", ["swap", "time", "mask", "bytes"])
def test_reject_mismatched_fusion_before_ik(paired, monkeypatch, change):
    raw, fit, sensor = paired
    if change == "swap":
        fit["hand21_world_m"] = fit["hand21_world_m"][:, ::-1]
        np.savez(fused.SOURCE, **fit)
        monkeypatch.setitem(body.LINEAGE, "fusion", sha(fused.SOURCE))
    elif change == "bytes":
        fused.SOURCE.write_bytes(fused.SOURCE.read_bytes() + b"changed")
    else:
        if change == "time":
            sensor["exposure_ns"] = sensor["exposure_ns"] + 1
        else:
            sensor["source_hand_exact_valid"][2, 1] = True
        np.savez(fused.SENSORS, **sensor)
        monkeypatch.setitem(body.PAIRED_PINS, "sensors.npz", sha(fused.SENSORS))
    with pytest.raises(ValueError, match="wrists|clocks|exposure mask|Changed F501"):
        fused.pin(raw)
    assert not (raw / "footing/paired.npz").exists()


def test_measurement_preparation_projects_only_camera_flags_and_glove(
    paired, monkeypatch, tmp_path
):
    _, fit, original = paired
    capture = tmp_path / "capture.npz"
    np.savez(
        capture,
        **{k: original[k] for k in fused.CAMERA_FIELDS},
        timestamps_ns=fit["timestamps_ns"],
        joints55_world_m=np.full_like(fit["joints55_world_m"], 999.0),
        footing_J_out=np.ones(1),
    )
    monkeypatch.setattr(fused, "checked", lambda name: capture)
    monkeypatch.setitem(body.PINS, "capture.npz", sha(capture))
    monkeypatch.setattr(
        fused.sensors, "exposure_clock", lambda ts: (ts, np.arange(len(ts)))
    )
    monkeypatch.setattr(
        fused.sensors, "glove", lambda ts, rows: (original | {"unused": 1}, {})
    )
    monkeypatch.setattr(paths, "INPUTS", tmp_path)
    prepare.prepare(["glove"], motion_reference="fused")
    projected = tmp_path / fused.SENSOR_FILE
    assert projected.read_bytes() == fused.SENSORS.read_bytes()
    with np.load(projected, allow_pickle=False) as data:
        assert set(data.files) == set(original)
    with pytest.raises(FileExistsError):
        prepare.prepare(["glove"], motion_reference="fused")


def test_fused_preparation_has_no_implicit_optical_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "INPUTS", tmp_path)
    with pytest.raises(ValueError, match="Optical"):
        prepare.prepare(["optical", "glove"], motion_reference="fused")
    assert not (tmp_path / "derived").exists()


def test_missing_fused_protocol_never_falls_back_to_optical(tmp_path, monkeypatch):
    evaluation = tmp_path / "evaluation"
    evaluation.mkdir()
    for file in ("f501_observed_evaluation.json", "f501_cyberhand_reference.json"):
        (evaluation / file).touch()
    original = paths.checked
    monkeypatch.setattr(paths, "checked", lambda name: original(name, tmp_path))
    out = tmp_path.parent / "new-run"
    args = ["run", "--inputs", str(tmp_path), "--output", str(out)]
    assert options(args).motion_reference == "optical"
    with pytest.raises(FileNotFoundError, match="f501_fused_reference"):
        execute(options(args + ["--motion-reference", "fused"]))
    assert not out.exists()


def test_fused_solver_only_needs_the_paired_pose_and_sensor_projection(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(source, "WORK", tmp_path)
    monkeypatch.setattr(source, "checked", lambda name: paths.checked(name, tmp_path))
    monkeypatch.setattr(source.native, "files", lambda: {})
    monkeypatch.setattr(source, "rows", lambda: [])
    for name in (*source.SOURCE_NAMES, fused.FILE, fused.SENSOR_FILE):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        if path.suffix:
            path.write_bytes(b"synthetic")
        else:
            path.mkdir()
    ledger = source.inputs("fused")
    assert ledger.keys() >= {fused.FILE, fused.SENSOR_FILE}
    assert ledger.keys().isdisjoint(source.OPTICAL_NAMES)
    with pytest.raises(FileNotFoundError):
        source.inputs("optical")
    with pytest.raises(ValueError, match="Unknown motion reference"):
        source.inputs("unknown")
    (tmp_path / fused.FILE).unlink()
    with pytest.raises(FileNotFoundError, match="body_hand_smplx"):
        source.inputs("fused")


def test_reference_mode_must_be_known_before_calibration():
    with pytest.raises(ValueError, match="Unknown motion reference"):
        calibration.calibration("sample", {}, {"motionReference": "unknown"})


def test_optical_and_fused_sources_cannot_share_a_reference_pin(tmp_path, monkeypatch):
    """Equal hand scores alone cannot establish which human pose was fitted."""
    pin = tmp_path / "f501_fused_reference.json"
    pin.write_bytes(b"{}")
    monkeypatch.setattr(calibration, "FUSED_REFERENCE", pin)
    monkeypatch.setattr(calibration, "NATIVE_DIGEST", sha(pin))
    modes = []

    def capture(paired):
        modes.append(paired)
        load = np.full((4, 2), 0.5)
        return (
            {"sample": dict(exposures=[0, 4], intervals=[[[0, 4]], []])},
            load,
            np.zeros((4, 2, 11)),
            np.zeros_like(load),
        )

    monkeypatch.setattr(calibration, "capture", capture)
    with pytest.raises(ValueError, match="Different native reference"):
        calibration.calibration(
            "sample",
            dict(valid=np.ones((4, 2), dtype=bool)),
            dict(motionReference="fused", frames=4, handModel=source.native.MODEL),
        )
    assert modes == [True]


def test_fused_ik_never_opens_the_default_optical_file(tmp_path, monkeypatch):
    from oneshot_retarget import retarget

    monkeypatch.setattr(retarget, "SOURCE_FRAMES", 3)
    monkeypatch.setattr(retarget, "SOURCE", tmp_path / "no-optical-hands.npz")
    monkeypatch.setattr(retarget, "HandIK", lambda _: None)
    path = tmp_path / "paired.npz"
    np.savez(
        path,
        hand21_world_m=np.ones((3, 2, 21, 3)),
        valid=np.zeros((3, 2), bool),
        exact=np.ones(3, bool),
    )
    result = retarget.load_ik(0, 3, source_path=path)
    assert not result["ik_valid"].any()
    assert np.isnan(result["joints"]).all()


def test_mixed_scene_references_fail_before_any_replay(tmp_path):
    from oneshot_retarget import common, verify

    scenes = tmp_path / "scenes"
    runs = tmp_path / "run"
    runs.mkdir()
    windows = {}
    for i in range(1, 23):
        key = f"{i:02d}_item"
        windows[key] = {}
        path = scenes / key
        path.mkdir(parents=True)
        mode = "optical" if i == 2 else "fused"
        common.save(path / "scene.json", dict(motionReference=mode))
    common.save(scenes / "ready.json", dict(windows=windows))
    common.save(
        runs / "start.json",
        dict(scenes=sha(scenes / "ready.json"), version=verify.mj.__version__),
    )
    common.save(
        runs / "ready.json", dict(start=sha(runs / "start.json"), windows=windows)
    )
    with pytest.raises(ValueError, match="motion references"):
        verify.main(scenes, runs, tmp_path / "report.json", jobs=1)
    assert not (tmp_path / "report.json").exists()
