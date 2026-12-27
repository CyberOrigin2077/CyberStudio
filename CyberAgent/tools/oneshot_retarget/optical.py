"""Import the existing stereo hand estimates before body fusion and display transforms."""

import hashlib
import io
import json
import tempfile
from pathlib import Path

import numpy as np

from .paths import INPUTS

SOURCE = INPUTS / "capture"
CAMLOG = SOURCE / "exposures.jsonl"
OUT = INPUTS / "derived/optical"

PINS = {
    "hand.npz": "7e30cc26de3daf4ed2c208243154dcfcbe94aee03700a69d40e6e4c4c9c21d7f",
    "alignment.npz": "b24f37e0edd50928e8bdd83e4b300fc439022c431c0908b94d0d30b26cecb561",
    "camera_params.json": "d8cfb053580898f0634dbcc88b61db311d701a34f06320a1b2b5bdf9fd2ad355",
    "camera_body_world.npz": "9aaa1127bde1056ab70bd41b5a34a99463cb098873d72fbf10c652d9a684aa6a",
    "receipt.json": "a19106c618e82acabae03aa76520ae925c2da39198ffc055968f81e0f924b433",
}

N = 7357


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read(name):
    data = (SOURCE / name).read_bytes()
    check(sha(data) == PINS[name], "Source mismatch " + name)
    return data


def load(name):
    return np.load(io.BytesIO(read(name)), allow_pickle=False)


def prepare():
    raw_log = CAMLOG.read_bytes()
    rows = [json.loads(line) for line in raw_log.splitlines()]
    check(
        [r["video_sequence"] for r in rows] == list(range(N + 129)),
        "Invalid camera order",
    )
    stamps = np.array(
        [r["exposure_start_ns"] + r["exposure_duration_ns"] // 2 for r in rows[129:]],
        np.int64,
    )
    check(np.all(np.diff(stamps) == 33_216_000), "Exposure clock mismatch")
    with (
        load("hand.npz") as h,
        load("alignment.npz") as a,
        load("camera_body_world.npz") as camera,
    ):
        receipt = json.loads(read("receipt.json"))
        meta = json.loads(str(h["metadata_json"]))
        check(
            receipt["output_sha256"] == PINS["hand.npz"]
            and meta["local_smooth"]["enabled"]
            and meta["hand_order"] == ["left", "right"],
            "Unexpected hand source",
        )
        check(
            all(np.array_equal(v["timestamps_ns"], stamps) for v in (a, h, camera)),
            "Hand/camera time mismatch",
        )
        ix = np.arange(N)
        check(
            np.array_equal(h["frame_idx"], ix)
            and np.array_equal(a["body_source_frame"], ix),
            "Wrong frame mapping",
        )
        # The archive has already been mapped to the exposure clock. These
        # indices identify repeated measurements. Never re-index the hand data.
        network = a["body_to_network"]
        source = a["network_source_frame"][network]
        exact = source == ix
        check(
            np.all(np.abs(source - ix) <= 1) and np.all(source[source] == source),
            "Unexpected nearest-frame mapping",
        )
        cam = camera["T_world_cam0"]
        r = cam[:, :3, :3]
        check(
            cam.shape == (N, 4, 4)
            and np.isfinite(cam).all()
            and np.allclose(np.linalg.det(r), 1)
            and np.allclose(r.transpose(0, 2, 1) @ r, np.eye(3), atol=2e-6),
            "Invalid native camera poses",
        )
        k = h["kp3d"]
        valid = h["valid"] & h["source_valid"]
        check(
            k.shape == (N, 2, 21, 3)
            and valid.shape == (N, 2)
            and np.isfinite(k[valid]).all(),
            "Invalid stereo keypoints",
        )
        check(np.array_equal(k[source], k, equal_nan=True), "Unexpected source mapping")
        # Keep the original optical estimates intact. World points refer to
        # their actual exposure. A repeated source is not a second observation.
        world = (
            np.einsum("nij,nhkj->nhki", r[source], k) + cam[source, None, None, :3, 3]
        )
        world[~valid] = np.nan
        raw_calib = read("camera_params.json")
        check(
            sha(raw_calib) == meta["calibration_sha256"]
            and json.loads(raw_calib) == json.loads(str(h["calibration_json"])),
            "Changed lens calibration",
        )
        lens0 = json.loads(raw_calib)["cameras"][0]["intrinsic"]
        check(
            lens0["resolution"] == [1920, 1200]
            and lens0["distortion_model"] == "equidistant",
            "Unexpected camera model",
        )
        lens = np.r_[np.array(lens0["intrinsics"]) * 0.5, lens0["distortion_coeffs"]]
        xy = k[..., :2].astype(float)
        radius = np.linalg.norm(xy, axis=-1, keepdims=True)
        theta = np.arctan2(radius, k[..., 2:])
        angle = theta * (
            1 + sum(c * theta ** (2 * i) for i, c in enumerate(lens[4:], 1))
        )
        uv = lens[2:4] + lens[:2] * xy * angle / np.maximum(radius, 1e-12)
        visible = (
            valid[..., None]
            & exact[:, None, None]
            & (k[..., 2] > 0)
            & (uv >= 0).all(-1)
            & (uv < [960, 600]).all(-1)
        )
        # The original two-eye projection is a consistency check only.
        exported = h["uv"][:, 0]
        err = np.linalg.norm(uv * 2 - exported, axis=-1)[valid]
        check(
            np.isfinite(err).all() and err.max() < 0.01,
            f"Projection discrepancy {np.percentile(err, [50, 99, 100])}",
        )
        report = dict(
            schema="christmas_v8_source_v1",
            sequence="F501",
            frames=N,
            hand_order=meta["hand_order"],
            field="hand.npz:kp3d",
            method="Front stereo network, WiLoR 2D constraints, offline fit and local SO(3) smoothing before body fusion. Camera optical coordinates in metres.",
            source_sha256=PINS,
            clock_sha256=sha(raw_log),
            source_first=129,
            network_frames=len(a["network_time_s"]),
            repeated=int((~exact).sum()),
            valid=valid.sum(0).tolist(),
            constrained=h["optimized"].sum(0).tolist(),
            invalid_hand_frames=np.argwhere(~valid).tolist(),
            reprojection_consistency_max_px=float(err.max()),
            scope="Estimated human pose. No contact ground truth. Repeated frames are marked and excluded from hand IK. The camera transform is from the native F501 capture.",
        )
        out = dict(
            kp3d=k,
            hand21_world_m=world,
            cam=cam,
            lens=lens,
            uv=uv,
            visible=visible,
            pose16=h["pose16"],
            betas=h["betas"],
            wrist=h["wrist"],
            valid=valid,
            source_valid=h["source_valid"],
            optimized=h["optimized"],
            exact=exact,
            source_frame=ix,
            capture_frame_index=ix + 129,
            network_index=network,
            observed_capture_frame=source + 129,
            timestamps_ns=stamps,
        )
        return out, report, raw_calib


def build():
    out, report, calib = prepare()
    if OUT.exists():
        old = json.loads((OUT / "ready.json").read_bytes())
        check(
            {k: v for k, v in old.items() if k != "hashes"} == report,
            "Source metadata changed",
        )
        check(
            all(
                sha((OUT / f).read_bytes()) == old["hashes"][f]
                for f in ("hands.npz", "camera_params.json")
            ),
            "Changed local hand archive",
        )
        with np.load(OUT / "hands.npz", allow_pickle=False) as stored:
            check(
                set(stored.files) == set(out)
                and all(
                    np.array_equal(stored[k], v, equal_nan=True) for k, v in out.items()
                ),
                "Imported values changed",
            )
        return old
    with tempfile.TemporaryDirectory(dir=OUT.parent) as t:
        stage = Path(t) / "ready"
        stage.mkdir()
        np.savez_compressed(stage / "hands.npz", **out)
        (stage / "camera_params.json").write_bytes(calib)
        report["hashes"] = {f.name: sha(f.read_bytes()) for f in stage.iterdir()}
        (stage / "ready.json").write_text(json.dumps(report, indent=2) + "\n")
        stage.rename(OUT)
    return report
