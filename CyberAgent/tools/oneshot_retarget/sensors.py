"""Align raw glove scans to camera exposures and fit a diagnostic fisheye lens.

Read existing camera and hand estimates without re-estimating either. The
capture archive retains these fields for parity with the original benchmark.
Only the glove channels, sample ages and clock enter planning from this file.
"""

import hashlib
import io
import json
import tempfile
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from scipy.optimize import least_squares

from .common import read, require, sha
from .paths import INPUTS

RAW = INPUTS / "sensors"
SOURCE = RAW / "estimates.zip"
CAMERA_LOG = INPUTS / "capture/exposures.jsonl"
LANDMARKS = RAW / "landmarks.json"
OUT = INPUTS / "derived/glove"

COUNT = 7357

STEP_NS = 33_216_000


def project(points, lens):
    radial = np.linalg.norm(points[..., :2], axis=-1, keepdims=True)
    theta = np.arctan2(radial, points[..., 2:])
    angle = theta * (1 + lens[4] * theta**2 + lens[5] * theta**4)
    return lens[2:4] + lens[:2] * angle * points[..., :2] / np.maximum(radial, 1e-10)


def world_to_camera(points, camera):
    return np.einsum(
        "nabi,nij->nabj", points - camera[:, None, None, :3, 3], camera[:, :3, :3]
    )


def source_arrays():
    result = {}
    members = {}
    with ZipFile(SOURCE) as archive:
        prefix = "F501_body_hands_trajectories_full/"
        manifest = json.loads(archive.read(prefix + "manifest.json"))
        for name in ["body_hand_smplx.npz", "camera_body_world.npz"]:
            raw = archive.read(prefix + name)
            digest = hashlib.sha256(raw).hexdigest()
            require(
                digest == manifest["files"][name]["sha256"], "Changed source member"
            )
            members[name] = digest
            with np.load(io.BytesIO(raw), allow_pickle=False) as data:
                keys = ["timestamps_ns", "source_frame_index"]
                keys += (
                    [
                        "hand21_world_m",
                        "source_time_s",
                        "standing_shift_m",
                        "is_presentation_adjusted",
                    ]
                    if name.startswith("body")
                    else ["T_world_cam0"]
                )
                result[name] = {key: data[key].copy() for key in keys}
    body, camera = result.values()
    index = np.arange(COUNT)
    stamps = body["timestamps_ns"]
    require(body["hand21_world_m"].shape == (COUNT, 2, 21, 3), "Incomplete hands")
    require(camera["T_world_cam0"].shape == (COUNT, 4, 4), "Incomplete camera")
    require(
        np.array_equal(stamps, camera["timestamps_ns"])
        and np.all(np.diff(stamps) == STEP_NS),
        "Clock mismatch",
    )
    require(
        np.array_equal(index, body["source_frame_index"])
        and np.array_equal(index, camera["source_frame_index"]),
        "Index mismatch",
    )
    require(
        np.allclose(body["source_time_s"], index * STEP_NS / 1e9, rtol=0, atol=1e-5),
        "Time mismatch",
    )
    rotation = camera["T_world_cam0"][:, :3, :3]
    require(
        np.max(abs(np.einsum("nki,nkj->nij", rotation, rotation) - np.eye(3))) < 2e-5,
        "Nonrigid camera",
    )
    return body, camera, manifest["version"], members


def lens_fit(local):
    marks = read(LANDMARKS)
    index = np.array([[r["frame"], r["hand"], r["joint"]] for r in marks], int)
    observed = np.array([r["uv"] for r in marks], float) / 2
    points = local[tuple(index.T)]
    # The chronological holdout is kept out of the selected fit.
    train = index[:, 0] < 2040
    initial = np.array([310, 310, 480, 300, 0, 0], float)
    lower = np.array([150, 150, 400, 220, -0.8, -0.8])
    upper = np.array([550, 550, 560, 380, 0.8, 0.8])
    candidates = []
    for free in (4, 5, 6):

        def expand(x):
            return np.r_[x, np.zeros(6 - free)]

        fit = least_squares(
            lambda x: (project(points[train], expand(x)) - observed[train]).ravel(),
            initial[:free],
            bounds=(lower[:free], upper[:free]),
            loss="soft_l1",
            f_scale=5,
        )
        lens = expand(fit.x)
        errors = np.linalg.norm(project(points, lens) - observed, axis=-1)
        candidates.append(
            dict(
                parameters=lens.tolist(),
                free_parameters=free,
                training_count=int(train.sum()),
                holdout_count=int((~train).sum()),
                training_median_px=float(np.median(errors[train])),
                training_p90_px=float(np.percentile(errors[train], 90)),
                holdout_median_px=float(np.median(errors[~train])),
                holdout_p90_px=float(np.percentile(errors[~train], 90)),
                success=bool(fit.success),
            )
        )
    selected = min(range(3), key=lambda k: candidates[k]["holdout_p90_px"])
    lens = np.asarray(candidates[selected]["parameters"])
    predicted = project(points, lens)
    report = dict(
        kind="manual_hand_landmarks_equidistant_fisheye",
        image_size=[960, 600],
        parameter_order=["fx", "fy", "cx", "cy", "k1", "k2"],
        training_frame_range=[int(index[train, 0].min()), int(index[train, 0].max())],
        holdout_frame_range=[int(index[~train, 0].min()), int(index[~train, 0].max())],
        selected=selected,
        candidates=candidates,
        landmarks=[
            dict(
                frame=int(i[0]),
                hand=int(i[1]),
                joint=int(i[2]),
                observed_xy=o.tolist(),
                predicted_xy=p.tolist(),
                holdout=bool(not t),
                error_px=float(np.linalg.norm(o - p)),
            )
            for i, o, p, t in zip(index, observed, predicted, train, strict=True)
        ],
        limitations=[
            "The chronological holdout selects the lens family, so this is development validation rather than a final untouched test.",
            "All manual points lie in the gift-transfer interval. Lens accuracy elsewhere in the recording has not been independently established.",
            "The source hand and camera poses are presentation-stabilized estimates. Residuals combine camera, hand-pose and manual marking error.",
        ],
    )
    return lens, report


def sample_channel(scans, channel, exposure):
    """Select the last valid ADC read at or before each exposure midpoint."""
    bit = 1 << channel
    rows = [row for row in scans if row["valid_mask"] & bit]
    require(rows, "Missing glove channel")
    clock = np.array(
        [row["epoch_offset_ns"] + row["contact_read_raw_ns"][channel] for row in rows],
        dtype=np.int64,
    )
    require(np.all(np.diff(clock) > 0), "Non-monotone glove clock")
    index = np.searchsorted(clock, exposure, side="right") - 1
    safe = np.maximum(index, 0)
    stamp = clock[safe]
    valid = (index >= 0) & (exposure - stamp <= 50_000_000)
    valid &= np.array([not (rows[i]["saturated_mask"] & bit) for i in safe])
    raw = np.array([rows[i]["raw"][channel] for i in safe], np.int64)
    sequence = np.array([rows[i]["sequence"] for i in safe], np.int64)
    return raw, stamp, sequence, valid


def profile(raw):
    """Estimate an acquisition baseline, noise floor and robust per-hand scale."""
    baseline, noise = [], []
    for channel in raw.T:
        values = channel[np.isfinite(channel)]
        require(values.size, "No usable channel readings")
        baseline.append(np.quantile(values, 0.05))
        quiet = values[values <= np.quantile(values, 0.20)]
        sigma = 1.4826 * np.median(np.abs(quiet - np.median(quiet)))
        noise.append(max(6 * sigma, 1.0))
    valid = np.all(np.isfinite(raw), axis=1)
    proxy = np.maximum(raw - baseline - np.array(noise), 0).sum(axis=1)
    filtered = []
    for t in np.flatnonzero(valid):
        # The median never crosses a missing exposure.
        lo = t - 1 if t and valid[t - 1] else t
        hi = t + 2 if t + 1 < len(raw) and valid[t + 1] else t + 1
        filtered.append(np.median(proxy[lo:hi]))
    require(filtered, "No complete glove exposure")
    scale = float(np.quantile(filtered, 0.95))
    if scale == 0:
        positive = [v for v in filtered if v > 0]
        scale = float(np.quantile(positive, 0.95)) if positive else 1.0
    return dict(
        baseline_adc=[round(float(v), 6) for v in baseline],
        noise_floor_adc=[round(float(v), 6) for v in noise],
        normalization_divisor=round(scale, 6),
    )


def glove(exposure, capture):
    """Calibrate across the whole recording, then slice the common hand clock."""
    shape = (len(capture), 2, 11)
    adc = np.empty(shape, np.int64)
    sample = np.empty(shape, np.int64)
    sequence = np.empty(shape, np.int64)
    signals = np.empty(shape, float)
    normalization = {}
    for h, side in enumerate(("left", "right")):
        path = RAW / f"{side}.jsonl"
        with path.open() as stream:
            scans = [json.loads(line) for line in stream]
        require(
            np.all(np.diff([row["sequence"] for row in scans]) == 1),
            "Dropped glove scans",
        )
        raw = np.full((len(exposure), 11), np.nan)
        for c in range(11):
            values, stamps, ids, valid = sample_channel(scans, c, exposure)
            require(valid[capture].all(), "Missing, saturated or stale ADC in capture")
            raw[valid, c] = values[valid]
            adc[:, h, c] = values[capture]
            sample[:, h, c] = stamps[capture]
            sequence[:, h, c] = ids[capture]
        fit = profile(raw)
        normalization[side] = dict(device=path.name, **fit)
        require(fit["normalization_divisor"] > 0, "Invalid glove scale")
        signals[:, h] = (
            np.maximum(
                0, adc[:, h] - fit["baseline_adc"] - np.array(fit["noise_floor_adc"])
            )
            / fit["normalization_divisor"]
        )
    age = exposure[capture, None, None] - sample
    require(age.min() >= 0 and age.max() <= 50_000_000, "Stale ADC")
    total = signals.sum(2)
    scale = np.maximum(np.percentile(total, 95, axis=0), 1e-8)
    load = np.clip(total / scale, 0, 1)
    return dict(
        adc=adc,
        glove=signals,
        ageMs=age / 1e6,
        adc_age_ns=age,
        adc_sample_ns=sample,
        adc_sequence=sequence,
        relative_load=load.astype(np.float32),
    ), normalization


def exposure_clock(times):
    camera_rows = [json.loads(line) for line in CAMERA_LOG.open()]
    exposure = np.array(
        [r["exposure_start_ns"] + r["exposure_duration_ns"] // 2 for r in camera_rows],
        np.int64,
    )
    require(
        len(exposure) == COUNT + 129
        and np.all(np.diff(exposure) > 0)
        and [r["video_sequence"] for r in camera_rows] == list(range(len(exposure))),
        "Invalid camera exposure order",
    )
    capture = np.searchsorted(exposure, times)
    require(
        np.array_equal(capture, np.arange(COUNT) + 129)
        and np.array_equal(exposure[capture], times),
        "Exposure mismatch",
    )
    return exposure, capture


def build(output=OUT):
    output = Path(output)
    require(not output.exists(), "Output already exists")
    paths = [SOURCE, CAMERA_LOG, LANDMARKS, RAW / "left.jsonl", RAW / "right.jsonl"]
    inputs = {
        p.name: dict(path=str(p.relative_to(INPUTS)), sha256=sha(p)) for p in paths
    }
    body, camera, version, members = source_arrays()
    hands = body["hand21_world_m"]
    cam = camera["T_world_cam0"]
    times = body["timestamps_ns"]
    exposure, capture = exposure_clock(times)
    local = world_to_camera(hands, cam)
    lens, calibration = lens_fit(local)
    uv = project(local, lens)
    visible = (
        np.isfinite(uv).all(-1)
        & (local[..., 2] > 0)
        & (uv[..., 0] >= 0)
        & (uv[..., 0] < 960)
        & (uv[..., 1] >= 0)
        & (uv[..., 1] < 600)
    )
    tactile, normalization = glove(exposure, capture)
    arrays = dict(
        hand21_world_m=hands,
        cam=cam,
        T_world_cam0=cam,
        lens=lens,
        uv=uv.astype(np.float32),
        visible=visible,
        frame_index=np.arange(COUNT),
        capture_frame_index=capture,
        exposure_ns=times,
        time_s=np.arange(COUNT) * STEP_NS / 1e9,
        standing_shift_m=body["standing_shift_m"],
        **tactile,
    )
    require(all(np.isfinite(a).all() for a in arrays.values()), "Nonfinite data")
    for record in inputs.values():
        require(sha(INPUTS / record["path"]) == record["sha256"], "Input changed")
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".glove-") as temp:
        folder = Path(temp) / "complete"
        folder.mkdir()
        np.savez_compressed(folder / "data.npz", **arrays)
        with np.load(folder / "data.npz", allow_pickle=False) as restored:
            for key, a in arrays.items():
                require(np.array_equal(restored[key], a), "Roundtrip mismatch")
        (folder / "calibration.json").write_text(
            json.dumps(calibration, indent=2, allow_nan=False) + "\n"
        )
        report = dict(
            schema="christmas_v6_capture_v1",
            frames=COUNT,
            dt=STEP_NS / 1e9,
            source_version=version,
            axes="F501 presentation-stabilized world, Z up, metres. T_world_cam0 / cam maps x-right, y-down, z-forward camera coordinates into world.",
            hand_order=["left", "right"],
            joint_order="wrist, then thumb/index/middle/ring/little with four joints each; tip indices 4,8,12,16,20",
            sensor_order="11 raw acquisition channels per hand; physical finger assignment is unverified.",
            image_size=[960, 600],
            lens=lens.tolist(),
            lens_formula="theta=atan2(hypot(x,y),z); theta_d=theta*(1+k1*theta^2+k2*theta^4); uv=[cx,cy]+[fx,fy]*theta_d*[x,y]/hypot(x,y)",
            normalization=normalization,
            inputs=inputs,
            source_member_sha256=members,
            arrays={
                k: dict(shape=list(v.shape), dtype=str(v.dtype))
                for k, v in arrays.items()
            },
            checks=dict(
                exact_source_exposures=COUNT,
                source_frame_offset=129,
                adc_min_age_ms=float(arrays["ageMs"].min()),
                adc_max_age_ms=float(arrays["ageMs"].max()),
                raw_archive_checksums=True,
                exact_npz_roundtrip=True,
            ),
            lineage=dict(
                reference_motion_used=False,
                prior_camera_fit_used=False,
                rendered_projection_bank_used=False,
                prior_simulation_used=False,
            ),
            limitations=[
                "F501 hands and camera are pre-existing presentation-stabilized estimates, not unprocessed sensor ground truth.",
                "Glove normalization uses the full exposure clock and relative ADC levels.",
                "Sensor latency and conversion to newtons are uncalibrated.",
                "Visibility tests image bounds and forward depth only, with no occlusion test.",
                *calibration["limitations"],
            ],
            script_sha256=sha(Path(__file__)),
            hashes={p.name: sha(p) for p in folder.iterdir()},
        )
        (folder / "ready.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n"
        )
        folder.rename(output)
    print(
        json.dumps(
            dict(
                output=str(output),
                lens=lens.tolist(),
                checks=report["checks"],
                calibration=calibration["candidates"][calibration["selected"]],
            ),
            indent=2,
        )
    )
