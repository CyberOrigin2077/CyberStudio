"""Freeze the SMPL-X body and its shoulder/elbow observation quality."""

import hashlib
import io
import json
from pathlib import Path

import numpy as np

from .common import require as _require
from .common import sha as _sha
from .paths import INPUTS

SOURCE = INPUTS / "body/estimates"

SCHEMA = "f501_body_observations_v1"

COUNT = 7357

STEP_NS = 33_216_000

PINS = {
    "capture.npz": "24756b74d4ba952768ecbfa7c3cde9584736c192bd2808b1e25b420e0b17b402",
    "ready.json": "ef5e10afe9c2fe9819eaf5a417f5b7e5ccda5337b3c0b98e6682e9f7a9487d92",
}

LINEAGE = {
    "fusion": "fd7c47ee113e2572c0e49a15ab05199d43964d7ca7482d77a26fe23e5099e31c",
    "footing": "97c10cc595e30a8eac4b0b55f52f0703370f073991dc7c5ab6c9fccf816ccbaa",
    "captureCamera": "9aaa1127bde1056ab70bd41b5a34a99463cb098873d72fbf10c652d9a684aa6a",
}

PAIRED_PINS = {
    "body_hand_smplx.npz": LINEAGE["fusion"],
    "sensors.npz": "465a0d479c2bd8452b7b331b8cbb7f20e7dcb9e2b0e7a391e9b70db3f87984a2",
}
PAIRED_LINEAGE = {k: LINEAGE[k] for k in ("fusion", "captureCamera")}

JOINTS = (
    "pelvis left_hip right_hip spine1 left_knee right_knee spine2 left_ankle "
    "right_ankle spine3 left_foot right_foot neck left_collar right_collar "
    "head left_shoulder right_shoulder left_elbow right_elbow left_wrist right_wrist"
).split()


def _folder(root):
    root = Path(root)
    return root if root.name == "footing" else root / "footing"


def _quality(errors, joints, original):
    """Independent shoulder/elbow view evidence; wrist trust is not used."""
    errors = np.asarray(errors, float)
    # Original six columns: L/R shoulder, L/R elbow, L/R wrist.
    arm = errors[:, :, [[0, 2], [1, 3]]]
    observed = np.isfinite(arm) & (arm >= 0)
    count = observed.sum(1)
    median = np.full(count.shape, np.nan)
    for h in range(2):
        for joint in range(2):
            for i in np.flatnonzero(count[:, h, joint] > 0):
                median[i, h, joint] = np.median(
                    arm[i, :, h, joint][observed[i, :, h, joint]]
                )
    quality = np.exp(-np.nan_to_num(median, nan=np.inf) / 40.0) * np.minimum(
        1.0, count / 2.0
    )
    shoulder, elbow = quality[:, :, 0], quality[:, :, 1]
    # A missing shoulder does not discard a visible elbow or alter its position.
    confidence = 0.35 * shoulder + 0.65 * elbow
    finite = np.isfinite(joints[:, [16, 17]]).all(-1) & np.isfinite(
        joints[:, [18, 19]]
    ).all(-1)
    length = np.linalg.norm(joints[:, [16, 17]] - joints[:, [18, 19]], axis=-1)
    plausible = np.minimum(
        1.0, np.minimum(length / 0.15, 0.6 / np.maximum(length, 1e-12))
    )
    confidence = np.where(finite, confidence * np.nan_to_num(plausible), 0.0)
    exact = original[:, None] & finite & (count.sum(-1) > 0)
    return dict(
        confidence=np.clip(confidence, 0, 1),
        exact=exact,
        shoulder_confidence=shoulder,
        elbow_confidence=elbow,
        observed_views=count.astype(np.uint8),
        median_reprojection_px=median,
    )


def _validate(data):
    n = len(data["source_frame"])
    _require(
        n == COUNT and data["joints"].shape == (n, 22, 3),
        "Unexpected body joint clock/layout",
    )
    _require(
        np.array_equal(data["source_frame"], np.arange(n)),
        "Changed body source-frame mapping",
    )
    _require(
        data["timestamps_ns"].shape == (n,)
        and data["timestamps_ns"].dtype.kind in "iu"
        and np.all(np.diff(data["timestamps_ns"]) == STEP_NS),
        "Changed body exposure clock",
    )
    cam = data["cam"]
    _require(
        cam.shape == (n, 4, 4)
        and np.isfinite(cam).all()
        and np.allclose(cam[:, 3], [0, 0, 0, 1], atol=1e-8, rtol=0)
        and np.allclose(
            cam[:, :3, :3].transpose(0, 2, 1) @ cam[:, :3, :3],
            np.eye(3),
            atol=2e-6,
            rtol=0,
        )
        and np.all(np.linalg.det(cam[:, :3, :3]) > 0),
        "Invalid capture-world body camera",
    )
    _require(
        data["confidence"].shape == data["exact"].shape == (n, 2)
        and data["exact"].dtype.kind == "b"
        and np.isfinite(data["confidence"]).all()
        and np.all((data["confidence"] >= 0) & (data["confidence"] <= 1)),
        "Invalid independent arm quality",
    )


def _source():
    raw = {name: (SOURCE / name).read_bytes() for name in PINS}
    for name, expected in PINS.items():
        _require(
            hashlib.sha256(raw[name]).hexdigest() == expected,
            "Changed fixed body source " + name,
        )
    ready = json.loads(raw["ready.json"])
    _require(
        ready["schema"] == "f501_body_capture_v1"
        and ready["frames"] == COUNT
        and ready["stepNs"] == STEP_NS
        and ready["captureOffset"] == 129
        and ready["jointNamesFirst22"] == JOINTS
        and ready["hashes"]["capture.npz"] == PINS["capture.npz"]
        and all(ready["sources"][key] == value for key, value in LINEAGE.items()),
        "Unexpected capture body provenance",
    )
    with np.load(io.BytesIO(raw["capture.npz"]), allow_pickle=False) as z:
        return _observations(z, z)


def _observations(fit, z):
    """Extract only the first 22 joints, using camera metadata on the same clock."""
    joints = fit["joints55_world_m"][:, :22].copy()
    original = z["original_hand_exposure"]
    errors = fit["arm_4cam_reproj_err_px"]
    _require(
        original.shape == (COUNT,)
        and original.dtype.kind == "b"
        and errors.shape == (COUNT, 4, 6),
        "Unexpected arm observation masks",
    )
    data = dict(
        joints=joints,
        source_frame=z["source_frame"].copy(),
        timestamps_ns=fit["timestamps_ns"].copy(),
        cam=z["T_world_cam0"].copy(),
        original_exposure=original.copy(),
        joint_valid=np.isfinite(joints).all(-1),
        **_quality(errors, joints, original),
    )
    _require(
        np.array_equal(z["capture_frame_index"], data["source_frame"] + 129),
        "Changed original capture offset",
    )
    _validate(data)
    coverage = data["observed_views"]
    metadata = dict(
        schema=SCHEMA,
        frames=COUNT,
        input_hashes=dict(PINS),
        lineage=dict(LINEAGE),
        joint_names=JOINTS,
        coordinates="Capture world metres, Z up; T_world_cam0 maps optical cam0 to world",
        quality=dict(
            method="independent_shoulder_elbow_reprojection_v1",
            error_scale_px=40.0,
            shoulder_weight=0.35,
            elbow_weight=0.65,
            full_coverage_views=2,
            scope="Heuristic arm quality, not calibrated probability. Wrist trust is never used.",
            missing_policy="Negative/nonfinite reprojection is missing; each joint can use different views",
        ),
        counts=dict(
            exact=data["exact"].sum(0).tolist(),
            shoulder_any=(coverage[:, :, 0] > 0).sum(0).tolist(),
            elbow_any=(coverage[:, :, 1] > 0).sum(0).tolist(),
            elbow_without_shoulder=((coverage[:, :, 1] > 0) & (coverage[:, :, 0] == 0))
            .sum(0)
            .tolist(),
            shoulder_without_elbow=((coverage[:, :, 0] > 0) & (coverage[:, :, 1] == 0))
            .sum(0)
            .tolist(),
            shoulder_view_histogram=[
                np.bincount(coverage[:, h, 0], minlength=5).tolist() for h in range(2)
            ],
            elbow_view_histogram=[
                np.bincount(coverage[:, h, 1], minlength=5).tolist() for h in range(2)
            ],
        ),
        exact_scope="Original non-repeated exposure, finite shoulder/elbow and at least one shoulder OR elbow observation; not hand validity",
        wrist_use="Joints20/21 are diagnostic only. Never replace original hand observations or controls.",
        source_scope="Offline capture-coordinate SMPL-X fusion estimate; shared hand/body data, not ground truth",
        exclusions=[
            "presentation/viewer frame",
            "finger joints",
            "controllers",
            "physical rollouts",
            "hand replacement",
        ],
        exporter_sha256=_sha(__file__),
    )
    return data, metadata


def _verified(root):
    folder = _folder(root)
    _require(
        (folder / "body.npz").is_file() and (folder / "body.json").is_file(),
        "Missing/incomplete frozen body observations; refusing implicit creation",
    )
    meta = json.loads((folder / "body.json").read_bytes())
    paired = meta.get("motionReference") == "fused"
    _require(
        meta.get("schema") == SCHEMA
        and meta.get("frames") == COUNT
        and meta.get("input_hashes") == (PAIRED_PINS if paired else PINS)
        and meta.get("lineage") == (PAIRED_LINEAGE if paired else LINEAGE)
        and meta.get("joint_names") == JOINTS,
        "Frozen body observations have different fixed provenance",
    )
    _require(
        meta.get("hashes") == {"body.npz": _sha(folder / "body.npz")},
        "Changed frozen body observations",
    )
    return folder


def pin(root, *, paired=None):
    """Freeze once; existing two-file snapshots need no external source."""
    folder = _folder(root)
    present = [(folder / name).exists() for name in ("body.npz", "body.json")]
    _require(
        not any(present) or all(present),
        "Incomplete frozen body observations; never overwrite",
    )
    if not any(present):
        if paired is None:
            data, meta = _source()
        else:
            fit, clock = paired
            data, meta = _observations(fit, clock)
            meta["motionReference"] = "fused"
            meta["input_hashes"] = PAIRED_PINS
            meta["lineage"] = PAIRED_LINEAGE
            meta["wrist_use"] = (
                "Paired SMPL-X wrists seed the arm IK and coincide with the hand roots."
            )
            meta["exclusions"].remove("hand replacement")
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "body.npz").open("xb") as stream:
            np.savez_compressed(stream, **data)
        meta["hashes"] = {"body.npz": _sha(folder / "body.npz")}
        with (folder / "body.json").open("x") as stream:
            json.dump(meta, stream, indent=2, allow_nan=False)
            stream.write("\n")
    folder = _verified(root)
    meta = json.loads((folder / "body.json").read_bytes())
    _require(
        meta.get("motionReference", "optical")
        == ("fused" if paired is not None else "optical"),
        "Frozen body belongs to another motion source",
    )
    return dict(
        schema=SCHEMA,
        hashes={name: _sha(folder / name) for name in ("body.npz", "body.json")},
    )


def load(root, c):
    """Read only; align to the caller's exact original exposure/camera clock."""
    folder = _verified(root)
    first, n = int(c["first"]), int(c["n"])
    _require(
        first >= 0 and n > 0 and first + n <= COUNT, "Invalid body observation window"
    )
    with np.load(folder / "body.npz", allow_pickle=False) as z:
        data = {key: z[key] for key in z.files}
    _validate(data)
    take = slice(first, first + n)
    _require(
        np.array_equal(c["source_frame"], data["source_frame"][take]),
        "Body source_frame mismatch",
    )
    _require(
        np.array_equal(c["timestamps_ns"], data["timestamps_ns"][take]),
        "Body timestamp mismatch",
    )
    if "exact" in c:
        _require(
            np.array_equal(c["exact"], data["original_exposure"][take]),
            "Body original exposure mask mismatch",
        )
    _require(
        np.asarray(c["cam"]).shape == (n, 4, 4)
        and np.allclose(c["cam"], data["cam"][take], atol=1e-8, rtol=0),
        "Body capture-world camera mismatch",
    )
    out = {key: value[take].copy() for key, value in data.items()}
    paired = (
        json.loads((folder / "body.json").read_bytes()).get("motionReference")
        == "fused"
    )
    out["metadata"] = dict(
        schema=SCHEMA,
        coordinates="Capture world metres, Z up",
        estimate=True,
        wrist_diagnostic_only=not paired,
        no_hand_replacement=not paired,
        quality_uses_shoulder_elbow_not_wrist=True,
        confidence_requires_exact_mask=True,
    )
    return out
