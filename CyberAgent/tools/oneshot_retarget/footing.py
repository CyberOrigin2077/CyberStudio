"""Freeze original F501 body detections and optional upper-body estimates.

J_base is the archived vision body estimate before FOOTING filtering and final
arm refinement. It is a soft prior, never motion-capture truth or a controller.
"""

import json
from pathlib import Path

import numpy as np

from .common import require as _require
from .common import sha as _sha
from .paths import INPUTS

SOURCE = INPUTS
REFERENCE = INPUTS / "derived/optical/hands.npz"

COUNT = 7357

STEP_NS = 33_216_000

SCHEMA = "f501_footing_prior_v1"

PINS = {
    "body/footing.npz": "97c10cc595e30a8eac4b0b55f52f0703370f073991dc7c5ab6c9fccf816ccbaa",
    "body/footing.json": "96f6575b3bc3e9cec115380d4b0a65fa65ec0b8c8419b587dc58fb5dadd66b8c",
    "capture/camera_body_world.npz": "9aaa1127bde1056ab70bd41b5a34a99463cb098873d72fbf10c652d9a684aa6a",
    "capture/camera_params.json": "d8cfb053580898f0634dbcc88b61db311d701a34f06320a1b2b5bdf9fd2ad355",
}

VIEWS = ("front_left", "front_right", "down_left", "down_right")

JOINTS = (15, 12, 9, 16, 17, 18, 19, 20, 21)

JOINT_NAMES = (
    "head",
    "neck",
    "torso",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
)

OBS_TO_JOINT = (12, 16, 17, 18, 19, 20, 21)


def _folder(root):
    root = Path(root)
    return root if root.name == "footing" else root / "footing"


def _calibration(raw):
    cameras = json.loads(raw)["cameras"]
    _require(
        [x["camera_id"] for x in cameras] == ["cam0", "cam1", "cam2", "cam3"],
        "Unexpected original camera order",
    )
    lens, transforms, resolution = [], [], []
    for camera in cameras:
        intr = camera["intrinsic"]
        _require(intr["distortion_model"] == "equidistant", "Changed lens model")
        lens.append(intr["intrinsics"] + intr["distortion_coeffs"])
        ext = camera["extrinsic"]
        _require(ext["reference"]["camera_id"] == "cam0", "Changed camera reference")
        transforms.append(np.asarray(ext["T_self_ref_flat"]).reshape(4, 4))
        resolution.append(intr["resolution"])
    return np.asarray(lens), np.asarray(transforms), np.asarray(resolution)


def _project(points, camera, lens):
    local = np.einsum(
        "nij,nkj->nki",
        camera[:, :3, :3].transpose(0, 2, 1),
        points - camera[:, None, :3, 3],
    )
    radius = np.linalg.norm(local[..., :2], axis=-1)
    theta = np.arctan2(radius, local[..., 2])
    angle = theta * (1 + sum(k * theta ** (2 * i) for i, k in enumerate(lens[4:], 1)))
    return (
        lens[2:4]
        + lens[:2] * local[..., :2] * (angle / np.maximum(radius, 1e-12))[..., None]
    )


def _read_source():
    inputs = {}
    for name, expected in PINS.items():
        path = SOURCE / name
        actual = _sha(path)
        _require(actual == expected, "Changed original F501 source: " + name)
        inputs[name] = dict(path=name, sha256=actual, bytes=path.stat().st_size)
    official = json.loads((SOURCE / "body/footing.json").read_bytes())
    _require(
        official["output_sha256"] == PINS["body/footing.npz"],
        "Body receipt does not bind the original archive",
    )
    raw_calibration = (SOURCE / "capture/camera_params.json").read_bytes()
    lens, extrinsic, resolution = _calibration(raw_calibration)
    with (
        np.load(SOURCE / "body/footing.npz", allow_pickle=False) as body,
        np.load(SOURCE / "capture/camera_body_world.npz", allow_pickle=False) as camera,
        np.load(REFERENCE, allow_pickle=False) as reference,
    ):
        frames = np.arange(COUNT, dtype=np.int64)
        cam = camera["T_world_cam0"].copy()
        stamps = camera["timestamps_ns"].copy()
        _require(
            cam.shape == (COUNT, 4, 4) and np.isfinite(cam).all(),
            "Invalid source camera",
        )
        _require(
            stamps.shape == (COUNT,) and np.all(np.diff(stamps) == STEP_NS),
            "Changed original exposure clock",
        )
        _require(
            int(body["frame0"]) == 0 and np.array_equal(body["fi"], frames),
            "Body frame mapping does not match original video",
        )
        _require(
            np.array_equal(body["cam_R"], cam[:, :3, :3])
            and np.array_equal(body["cam_t"], cam[:, :3, 3]),
            "Body/camera coordinate mismatch",
        )
        _require(
            np.array_equal(reference["cam"], cam)
            and np.array_equal(reference["timestamps_ns"], stamps)
            and np.array_equal(reference["source_frame"], frames),
            "Body camera/clock differs from the original smoothed-hand source",
        )
        joints = body["J_base"]
        _require(joints.shape == (COUNT, 52, 3), "Changed body joint layout")
        uv, score, projected = [], [], []
        for cid, name in enumerate(VIEWS):
            _require(
                str(body[f"view_cid{cid}"]) == name, "Changed source view identity"
            )
            uv.append(body[f"uv2d_cid{cid}"][:, :7].copy())
            score.append(body[f"sc2d_cid{cid}"][:, :7].copy())
            projected.append(body[f"rjbase_proj_cid{cid}"][:, :7].copy())
        uv, score, projected = [np.stack(x, axis=1) for x in (uv, score, projected)]
        _require(
            uv.shape == projected.shape == (COUNT, 4, 7, 2)
            and score.shape == (COUNT, 4, 7),
            "Changed original detection layout",
        )
        computed = _project(joints[:, OBS_TO_JOINT], cam, lens[0])
        eligible = np.isfinite(computed).all(-1) & np.isfinite(projected[:, 0]).all(-1)
        error = np.linalg.norm(computed - projected[:, 0], axis=-1)[eligible]
        _require(
            len(error) > 0 and error.max() < 0.005,
            "Body joint/camera projection mapping changed",
        )
        observed = (
            np.isfinite(uv).all(-1)
            & np.isfinite(score)
            & (score > 0)
            & (uv >= 0).all(-1)
            & (uv < resolution[None, :, None]).all(-1)
            & np.any(uv != 0, axis=-1)
        )
        arrays = dict(
            source_frame=frames,
            timestamps_ns=stamps,
            cam=cam,
            joints_base_world_m=joints[:, JOINTS].copy(),
            uv=uv,
            score=score,
            observed=observed,
            base_projected_uv=projected,
        )
    receipt = dict(
        schema=SCHEMA,
        frames=COUNT,
        source_files=inputs,
        reference_hand_source=dict(
            path=str(REFERENCE.relative_to(INPUTS)), sha256=_sha(REFERENCE)
        ),
        joint_names=list(JOINT_NAMES),
        original_joint_indices=list(JOINTS),
        observation_names=[
            "neck",
            "left_shoulder",
            "right_shoulder",
            "left_elbow",
            "right_elbow",
            "left_wrist",
            "right_wrist",
        ],
        observation_to_original_joint=list(OBS_TO_JOINT),
        view_order=list(VIEWS),
        resolution=resolution.tolist(),
        camera_mapping_max_error_px=float(error.max()),
        observed_counts=observed.sum(0).tolist(),
        finite_3d_counts=np.isfinite(arrays["joints_base_world_m"])
        .all(-1)
        .sum(0)
        .tolist(),
        clock=dict(
            frame_time_ns=STEP_NS,
            source_frame_first=0,
            raw_capture_offset=129,
            camera="T_world_cam0; p_world=R@p_optical+t",
            coordinates="metres, world Z up",
        ),
        source_estimate="Archived J_base before FOOTING filtering/final arm refinement; vision estimate, no motion capture",
        missing_policy="Keep source NaNs/zero-score/out-of-view observations; never interpolate or replace",
        use="Soft shoulder/elbow geometry preferences only; fixed robot limb lengths and physical gates remain caller-owned",
        exclusions=[
            "J_out",
            "J_filt",
            "body-hand fusion",
            "CyberStudio motions",
            "controllers",
            "physical rollouts",
        ],
        exporter_sha256=_sha(__file__),
    )
    return arrays, raw_calibration, receipt


def _verified(folder):
    marker = folder / "ready.json"
    _require(
        marker.is_file(), "Incomplete frozen FOOTING export; refusing to overwrite"
    )
    receipt = json.loads(marker.read_bytes())
    _require(receipt.get("schema") == SCHEMA, "Unknown frozen FOOTING schema")
    _require(
        set(receipt.get("hashes", {})) == {"data.npz", "calibration.json"},
        "Incomplete frozen FOOTING file contract",
    )
    for name, expected in receipt["hashes"].items():
        _require(
            (folder / name).is_file() and _sha(folder / name) == expected,
            "Changed frozen FOOTING export: " + name,
        )
    _require(
        {k: v["sha256"] for k, v in receipt["source_files"].items()} == PINS,
        "Frozen FOOTING export has different original inputs",
    )
    return receipt


def pin(root):
    """Export once under root/footing and return a JSON version binding.

    Existing exports are verified locally and never re-created or updated.
    """
    folder = _folder(root)
    if not folder.exists():
        arrays, calibration, receipt = _read_source()
        folder.mkdir(parents=True, exist_ok=False)
        with (folder / "data.npz").open("xb") as stream:
            np.savez_compressed(stream, **arrays)
        with (folder / "calibration.json").open("xb") as stream:
            stream.write(calibration)
        receipt["hashes"] = {
            name: _sha(folder / name) for name in ("data.npz", "calibration.json")
        }
        with (folder / "ready.json").open("x") as stream:
            json.dump(receipt, stream, indent=2, allow_nan=False)
            stream.write("\n")
    receipt = _verified(folder)
    return dict(
        schema=SCHEMA,
        path=str(folder.resolve()),
        frames=receipt["frames"],
        ready_sha256=_sha(folder / "ready.json"),
        hashes=dict(receipt["hashes"]),
        source_sha256={k: v["sha256"] for k, v in receipt["source_files"].items()},
        estimate="J_base soft upper-body prior; original image detections",
    )


def load(root, c):
    """Return an isolated, source-clock-matched optional upper_body_prior."""
    binding = pin(root)
    folder = _folder(root)
    first, n = int(c["first"]), int(c["n"])
    _require(
        n > 0 and first >= 0 and first + n <= binding["frames"],
        "Invalid FOOTING clip range",
    )
    take = slice(first, first + n)
    with np.load(folder / "data.npz", allow_pickle=False) as source:
        data = {key: source[key][take].copy() for key in source.files}
    _require(
        "source_frame" in c and np.array_equal(c["source_frame"], data["source_frame"]),
        "FOOTING/source frame mismatch",
    )
    _require(
        "timestamps_ns" in c
        and np.array_equal(c["timestamps_ns"], data["timestamps_ns"]),
        "FOOTING/original exposure mismatch",
    )
    _require(
        np.asarray(c["cam"]).shape == data["cam"].shape
        and np.allclose(c["cam"], data["cam"], atol=1e-8, rtol=0),
        "FOOTING/original camera mismatch",
    )
    lens, extrinsic, resolution = _calibration(
        (folder / "calibration.json").read_bytes()
    )
    uv = data["uv"][:, :, [[3, 5], [4, 6]]]
    scores = data["score"][:, :, [[3, 5], [4, 6]]]
    observed = data["observed"][:, :, [[3, 5], [4, 6]]]
    length = np.linalg.norm(uv[..., 1, :] - uv[..., 0, :], axis=-1)
    direction_valid = observed.all(-1) & (scores >= 0.5).all(-1) & (length >= 25)
    confidence = np.where(direction_valid, scores.min(-1), 0)
    joints = data["joints_base_world_m"]
    shoulders, elbows, wrists = joints[:, 3:5], joints[:, 5:7], joints[:, 7:9]
    finite = np.isfinite(np.stack([shoulders, elbows, wrists], axis=2)).all((2, 3))
    body_finite = np.isfinite(joints[:, :3]).all((1, 2))
    valid = finite & body_finite[:, None] & direction_valid.any(1)
    return dict(
        head=joints[:, 0],
        neck=joints[:, 1],
        torso=joints[:, 2],
        shoulder=shoulders,
        elbow=elbows,
        wrist=wrists,
        valid=valid,
        confidence=np.where(valid, confidence.max(1), 0),
        source_frame=data["source_frame"],
        forearm_2d=dict(
            uv=uv,
            valid=direction_valid,
            confidence=confidence,
            view_order=list(VIEWS),
            endpoint_order=["elbow", "wrist"],
            hand_order=["left", "right"],
            resolution=resolution,
            lens=lens,
            T_camera_cam0=extrinsic,
            projected_base_uv=data["base_projected_uv"][:, :, [[3, 5], [4, 6]]],
        ),
        metadata=dict(
            schema=SCHEMA,
            binding=binding,
            source="F501 FOOTING J_base",
            coordinates="metres, world Z up",
            ground_truth=False,
            confidence_scope="Original detector scores, not calibrated probabilities",
            direction_gate="Both endpoint scores>=0.5, original FOV, >=25 original pixels; soft heuristic",
            missing_policy="No interpolation or substitution",
            head_neck_torso="SMPL-H joints 15/12/9; torso is spine3, not a measured body centre",
        ),
    )
