"""One camera-clock SMPL-X source for both the hand IK and the upper-body fit."""

import hashlib
import io

import numpy as np

from . import body_observations as body
from . import sensors
from .common import read, require, sha
from .paths import INPUTS, checked

FILE = "body/body_hand_smplx.npz"
SENSOR_FILE = "derived/fused/sensors.npz"
SOURCE = INPUTS / FILE
SENSORS = INPUTS / SENSOR_FILE
GLOVE_SHA = "4b7098d7c4d23d6911b7d417c61f26c23d697094413b2aa77bb9a2982d6b6ed5"
CAMERA_FIELDS = (
    "source_frame",
    "capture_frame_index",
    "T_world_cam0",
    "original_hand_exposure",
    "source_hand_exact_valid",
)
CAMERA = INPUTS / "capture/camera_params.json"
CALIBRATION = "d8cfb053580898f0634dbcc88b61db311d701a34f06320a1b2b5bdf9fd2ad355"


def prepare_sensors(folder):
    """Retain camera metadata and validity flags, then align the raw glove ADC."""
    path = checked("body/estimates/capture.npz")
    require(sha(path) == body.PINS["capture.npz"], "Changed exposure archive")
    with np.load(path, allow_pickle=False) as clock:
        data = {k: clock[k] for k in CAMERA_FIELDS}
        times = clock["timestamps_ns"]
    exposure, capture = sensors.exposure_clock(times)
    tactile, _ = sensors.glove(exposure, capture)
    data["exposure_ns"] = times
    data.update({k: tactile[k] for k in ("glove", "relative_load", "ageMs", "adc")})
    stream = io.BytesIO()
    np.savez(stream, **data)
    require(
        hashlib.sha256(stream.getbuffer()).hexdigest()
        == body.PAIRED_PINS["sensors.npz"],
        "Different fused sensor projection",
    )
    folder.mkdir()
    with (folder / "sensors.npz").open("xb") as handle:
        handle.write(stream.getbuffer())


def lens():
    if sha(CAMERA) != CALIBRATION:
        raise ValueError("Changed camera calibration")
    intr = read(CAMERA)["cameras"][0]["intrinsic"]
    return np.r_[np.asarray(intr["intrinsics"]) / 2, intr["distortion_coeffs"]]


def paired(fit, frozen):
    j = frozen["joints"]
    if not (
        np.array_equal(fit["timestamps_ns"], frozen["timestamps_ns"])
        and np.array_equal(fit["joints55_world_m"][:, :22], j)
    ):
        raise ValueError("Fusion does not match the frozen body or clock")
    hands = fit["hand21_world_m"]
    if not (
        hands.shape == (len(j), 2, 21, 3)
        and np.isfinite(hands).all()
        and np.array_equal(hands[:, :, 0], j[:, 20:22])
    ):
        raise ValueError("Invalid fusion hands or disconnected wrists")
    return hands


def pin(raw):
    """Read the paired estimate, with the capture's original exposure flags."""
    if sha(SOURCE) != body.LINEAGE["fusion"]:
        raise ValueError("Changed F501 body-hand fusion")
    if sha(SENSORS) != body.PAIRED_PINS["sensors.npz"]:
        raise ValueError("Changed frozen sensors")
    folder = raw / "footing"
    with (
        np.load(SOURCE, allow_pickle=False) as fit,
        np.load(SENSORS, allow_pickle=False) as clock,
    ):
        if not np.array_equal(fit["timestamps_ns"], clock["exposure_ns"]):
            raise ValueError("Different SMPL-X and camera clocks")
        body.pin(raw, paired=(fit, clock))
        with np.load(folder / "body.npz", allow_pickle=False) as frozen:
            hands = paired(fit, frozen)
            cam = frozen["cam"]
            exact = frozen["original_exposure"]
        valid = clock["source_hand_exact_valid"]
        if not (
            valid.shape == (len(hands), 2)
            and valid.dtype.kind == "b"
            and not np.any(valid & ~exact[:, None])
        ):
            raise ValueError("Changed fusion exposure mask")
        with (folder / "paired.npz").open("xb") as f:
            np.savez_compressed(
                f,
                hand21_world_m=hands,
                valid=valid,
                exact=exact,
                timestamps_ns=fit["timestamps_ns"],
                cam=cam,
                lens=lens(),
            )


def upper_body(obs):
    """Use the same shoulders for the moving base and for the torso objective."""
    joints = obs["joints"]
    return dict(
        shoulder=joints[:, 16:18],
        elbow=joints[:, 18:20],
        wrist=joints[:, 20:22],
        valid=obs["exact"] & obs["joint_valid"][:, 20:22],
    )
