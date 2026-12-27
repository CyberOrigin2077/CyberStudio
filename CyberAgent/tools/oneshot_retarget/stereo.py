"""Measure source-image stereo correspondences for the 22 capture-only clips.

No calibration, metric triangulation, pose targets or simulated trajectory is
read. A fitted homography checks local match consistency on the same object
mask. Its residual is an image measurement and does not establish 6DoF truth.
"""

import hashlib
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import av
import cv2
import numpy as np

from .common import read, require, rows, sha
from .paths import INPUTS

CATALOG = INPUTS / "clips.csv"
SOURCE = INPUTS / "media"
MASKS = INPUTS / "masks"


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


class Eye:
    def __init__(self, path):
        self.container = av.open(str(path))
        self.stream = self.container.streams.video[0]
        self.stream.thread_count = 1
        require(
            self.stream.time_base.numerator == 1
            and self.stream.time_base.denominator == 15625,
            "Unexpected source clock",
        )
        require(self.stream.frames == 7357, "Incomplete source eye")

    def frame(self, index):
        wanted = int(index) * 519
        self.container.seek(wanted, stream=self.stream, backward=True, any_frame=False)
        for frame in self.container.decode(self.stream):
            require(frame.pts is not None, "Missing source image timestamp")
            if frame.pts < wanted:
                continue
            require(frame.pts == wanted, "Could not decode exact exposure")
            raster = frame.to_ndarray(format="gray")
            require(raster.shape == (600, 960), "Wrong source eye dimensions")
            return raster
        raise ValueError("Truncated source")

    def close(self):
        self.container.close()


def keypoints(sift, image, mask=None):
    key, descriptor = sift.detectAndCompute(image, mask)
    xy = np.asarray([p.pt for p in key], dtype=np.float32).reshape(-1, 2)
    return xy, descriptor


def matches(left, descriptor, right, other):
    if descriptor is None or other is None or min(len(descriptor), len(other)) < 2:
        return (
            np.empty((0, 2), np.float32),
            np.empty((0, 2), np.float32),
            np.empty(0, np.float32),
        )
    bf = cv2.BFMatcher(cv2.NORM_L2)
    forward = bf.knnMatch(descriptor, other, k=2)
    reverse = bf.knnMatch(other, descriptor, k=2)
    backward = {
        a.queryIdx: a.trainIdx
        for pair in reverse
        if len(pair) == 2
        for a, b in [pair]
        if a.distance < 0.80 * b.distance
    }
    selected = [
        a
        for pair in forward
        if len(pair) == 2
        for a, b in [pair]
        if a.distance < 0.76 * b.distance and backward.get(a.trainIdx) == a.queryIdx
    ]
    selected.sort(key=lambda item: item.distance)
    return (
        np.array([left[m.queryIdx] for m in selected], np.float32).reshape(-1, 2),
        np.array([right[m.trainIdx] for m in selected], np.float32).reshape(-1, 2),
        np.array([m.distance for m in selected], np.float32),
    )


def homography(p, q):
    if len(p) < 6:
        return (
            np.full((3, 3), np.nan),
            np.zeros(len(p), bool),
            np.full(len(p), np.nan),
            np.empty(0),
        )
    h, _ = cv2.findHomography(p, q, cv2.RANSAC, 3, maxIters=2500, confidence=0.999)
    if h is None or not np.isfinite(h).all():
        return (
            np.full((3, 3), np.nan),
            np.zeros(len(p), bool),
            np.full(len(p), np.nan),
            np.empty(0),
        )
    pred = cv2.perspectiveTransform(p[None], h)[0]
    residual = np.linalg.norm(pred - q, axis=1)
    inlier = residual <= 3
    heldout = np.empty(0)
    if len(p) >= 12:
        # Fixed split, independent of descriptor score and image position.
        order = np.random.default_rng(812).permutation(len(p))
        test = order[::4]
        train = np.setdiff1d(np.arange(len(p)), test)
        ht, _ = cv2.findHomography(
            p[train], q[train], cv2.RANSAC, 3, maxIters=2500, confidence=0.999
        )
        if ht is not None and np.isfinite(ht).all():
            heldout = np.linalg.norm(
                cv2.perspectiveTransform(p[test][None], ht)[0] - q[test], axis=1
            )
    return h, inlier, residual, heldout


def run(row, left, right, sift, pins, samples, output):
    key = row["track"]
    destination = output / key
    require(not destination.exists(), "Stereo output already exists")

    source = MASKS / key
    marker = read(source / "ready.json")
    observations = source / "observations.npz"
    require(
        sha(observations) == marker["hashes"]["observations.npz"],
        "Changed observed masks",
    )
    with np.load(observations, allow_pickle=False) as z:
        masks = z["masks"]
        frames = z["source_frame"]
        names = z["object_names"].tolist()
    require(names == row["objects"].split(), "Object mask order differs")
    first, end = int(row["source_first"]), int(row["source_end_exclusive"])
    require(np.array_equal(frames, np.arange(first, end)), "Mask frames differ")
    chosen = np.unique(
        np.rint(np.linspace(0, len(frames) - 1, min(samples, len(frames)))).astype(int)
    )
    count, k = len(chosen), len(names)
    mask_pixels = np.zeros((count, k), np.int32)
    feature_count = np.zeros_like(mask_pixels)
    pair_count = np.zeros_like(mask_pixels)
    inlier_count = np.zeros_like(mask_pixels)
    hs = np.full((count, k, 3, 3), np.nan)
    heldout_median = np.full((count, k), np.nan)
    heldout_count = np.zeros_like(mask_pixels)
    raster_hashes = []
    all_pairs, sample_id, object_id, all_error, all_inlier, all_distance = (
        [],
        [],
        [],
        [],
        [],
        [],
    )
    for s, local in enumerate(chosen):
        source_frame = int(frames[local])
        image_left, image_right = left.frame(source_frame), right.frame(source_frame)
        raster_hashes.append(
            dict(
                source_frame=source_frame,
                left_gray_sha256=hashlib.sha256(image_left.tobytes()).hexdigest(),
                right_gray_sha256=hashlib.sha256(image_right.tobytes()).hexdigest(),
            )
        )
        qr, dr = keypoints(sift, image_right)
        for j in range(k):
            target = masks[local, j]
            mask_pixels[s, j] = np.count_nonzero(target)
            if not mask_pixels[s, j]:
                continue
            mask = (
                cv2.resize(target, (960, 600), interpolation=cv2.INTER_NEAREST).astype(
                    np.uint8
                )
                * 255
            )
            eroded = cv2.erode(mask, np.ones((3, 3), np.uint8))
            if np.count_nonzero(eroded) >= 20:
                mask = eroded
            pl, dl = keypoints(sift, image_left, mask)
            feature_count[s, j] = len(pl)
            p, q, distance = matches(pl, dl, qr, dr)
            h, ok, errors, heldout = homography(p, q)
            hs[s, j] = h
            pair_count[s, j] = len(p)
            inlier_count[s, j] = ok.sum()
            if len(heldout):
                heldout_count[s, j] = len(heldout)
                heldout_median[s, j] = np.median(heldout)
            all_pairs.extend(np.stack((p, q), axis=1))
            sample_id.extend([s] * len(p))
            object_id.extend([j] * len(p))
            all_error.extend(errors)
            all_inlier.extend(ok)
            all_distance.extend(distance)
    records = []
    for j, name in enumerate(names):
        valid = inlier_count[:, j] >= 6
        held = heldout_median[:, j]
        records.append(
            dict(
                name=name,
                samples=count,
                observed_samples=int(np.count_nonzero(mask_pixels[:, j])),
                stereo_consistent_samples=int(valid.sum()),
                matched_features=int(pair_count[:, j].sum()),
                local_homography_inliers=int(inlier_count[:, j].sum()),
                heldout_median_px=float(np.nanmedian(held))
                if np.isfinite(held).any()
                else None,
            )
        )
    summary = dict(
        track=key,
        source_frame=frames[chosen].tolist(),
        objects=records,
        pixel_pairs=len(all_pairs),
    )
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix="." + key) as tmp:
        folder = Path(tmp)
        np.savez_compressed(
            folder / "observations.npz",
            source_frame=frames[chosen],
            object_names=np.asarray(names),
            mask_pixels=mask_pixels,
            feature_count=feature_count,
            pair_count=pair_count,
            inlier_count=inlier_count,
            homography=hs,
            heldout_median_px=heldout_median,
            heldout_count=heldout_count,
            xy_pair=np.asarray(all_pairs, np.float32).reshape(-1, 2, 2),
            sample_index=np.asarray(sample_id, np.int32),
            object_index=np.asarray(object_id, np.int32),
            homography_error_px=np.asarray(all_error, np.float32),
            homography_inlier=np.asarray(all_inlier, bool),
            descriptor_distance=np.asarray(all_distance, np.float32),
        )
        write(
            folder / "audit.json",
            dict(
                schema="christmas_v6_stereo_v1",
                summary=summary,
                frame_hashes=raster_hashes,
                method="SIFT inside named left components, full right-image SIFT, mutual Lowe ratios .76/.80, local RANSAC homography 3 px. Fixed 1-in-4 held-out feature split when >=12 matches.",
                limitations=[
                    "Pixel matches verify local correspondence only. No metric depth, object pose, camera calibration or physical success is inferred.",
                    "The raw stereo pair is unrectified and fisheye. A local homography approximates small surface regions. Nonplanar or occluded objects may fail this check.",
                    "Missing semantic masks remain missing. Low texture and small masks provide few features.",
                    "Mask identity is inherited from the published segmentation, and match consistency alone does not establish semantic identity.",
                ],
            ),
        )
        write(
            folder / "ready.json",
            dict(
                schema="christmas_v6_stereo_v1",
                track=key,
                completed_at=datetime.now(timezone.utc).isoformat(),
                source_sha256=pins,
                masks_ready_sha256=sha(source / "ready.json"),
                masks_npz_sha256=sha(observations),
                script_sha256=sha(__file__),
                summary=summary,
                hashes={p.name: sha(p) for p in folder.iterdir()},
            ),
        )
        folder.rename(destination)
    print(key, records, flush=True)
    return summary


def build(output, samples=9):

    cv2.setNumThreads(2)
    cv2.setRNGSeed(812)
    paths = [SOURCE / "left.mp4", SOURCE / "right.mp4", SOURCE / "media.json", CATALOG]
    pins = {str(p.relative_to(INPUTS)): sha(p) for p in paths}
    media = read(SOURCE / "media.json")
    require(
        all(
            sha(SOURCE / (side + ".mp4")) == media["hashes"][side + ".mp4"]
            for side in ("left", "right")
        ),
        "Changed source eyes",
    )
    clips = rows()
    require(len(clips) == 22, "Expected 22 observed clips")

    left, right = Eye(paths[0]), Eye(paths[1])
    sift = cv2.SIFT_create(nfeatures=2500, contrastThreshold=0.02)
    reports = []
    try:
        for row in clips:
            marker = MASKS / row["track"] / "ready.json"

            require(marker.exists(), "Missing observed masks " + row["track"])
            reports.append(run(row, left, right, sift, pins, samples, output))
    finally:
        left.close()
        right.close()
    require(
        pins == {str(p.relative_to(INPUTS)): sha(p) for p in paths},
        "Changed source during audit",
    )
    write(
        output / "audit.json",
        dict(
            schema="christmas_v6_stereo_v1",
            segments=len(reports),
            complete=len(reports) == 22,
            samples_per_segment=samples,
            summary=reports,
            inputs=pins,
        ),
    )
    write(
        output / "ready.json",
        dict(
            schema="christmas_v6_stereo_v1",
            segments=len(reports),
            complete=len(reports) == 22,
            hashes={"audit.json": sha(output / "audit.json")},
            segment_ready_sha256={
                row["track"]: sha(output / row["track"] / "ready.json") for row in clips
            },
        ),
    )
