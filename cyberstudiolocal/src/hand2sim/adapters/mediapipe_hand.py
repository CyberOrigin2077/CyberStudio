"""手部姿态估计：MediaPipe HandLandmarker。人手视频 → 每帧 21 个关键点（HumanEpisode.v1）。"""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import cv2
import mediapipe
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from ..human import CHANNELS, NAMES, TRACKS
from ..job import Job, fail


def intervals(t: np.ndarray, valid: np.ndarray) -> list[list[float]]:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], valid.astype(int), [0]])))
    return [[round(float(t[a]), 4), round(float(t[b - 1]), 4)] for a, b in zip(edges[::2], edges[1::2])]


def main() -> None:
    job = Job()
    weights = Path(os.environ["HAND2SIM_ASSETS"]) / "mediapipe" / "hand_landmarker.task"
    cap = cv2.VideoCapture(str(job.path("video")))
    fps, total = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if not cap.isOpened() or not fps:
        fail("这个文件打不开，或者不是视频")
    conf, side = float(job.config["min_confidence"]), job.config["hand"]
    track, name, others = TRACKS[side], NAMES[side], 0                    # others：这一帧只看到另一只手
    options = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(weights)), running_mode=vision.RunningMode.VIDEO, num_hands=2,
        min_hand_detection_confidence=conf, min_hand_presence_confidence=conf, min_tracking_confidence=conf)
    world, image, scores = [], [], []
    started = time.time()
    with vision.HandLandmarker.create_from_options(options) as detector:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            rgb = mediapipe.Image(image_format=mediapipe.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            found = detector.detect_for_video(rgb, round(len(world) * 1000 / fps))
            mine = [i for i, h in enumerate(found.handedness) if h[0].category_name.lower() == side]
            best = max(mine, key=lambda i: found.handedness[i][0].score, default=None)
            others += bool(found.handedness) and best is None
            world.append(None if best is None else [round(v, 6) for p in found.hand_world_landmarks[best] for v in (p.x, p.y, p.z)])
            image.append(None if best is None else [round(v, 5) for p in found.hand_landmarks[best] for v in (p.x, p.y)])
            if best is not None:
                scores.append(found.handedness[best][0].score)
            if len(world) % 60 == 0:
                job.progress(len(world) / max(total, 1), f"{len(world)}/{total} 帧")
    n, seen = len(world), len(scores)
    if seen < 2:
        fail(f"{n} 帧里只有 {seen} 帧检测到{name}，没法往下做；有 {others} 帧只看到另一只手。参数 hand 要写画面里的那只手（right 或 left）")
    t = np.arange(n) / fps
    times = [round(float(x), 5) for x in t]
    sha, which = job.inputs["video"]["sha256"], "" if side == "right" else f"-{side}"       # 同一段录像的两只手是两段数据
    episode = {
        "schema_version": "HumanEpisode.v1", "dataset_version": f"video:{sha[:12]}", "episode_id": f"video-{sha[:12]}{which}",
        "coordinate_frame": "MediaPipe 的手部世界坐标：原点在手的几何中心，单位米，尺度是模型估计的", "source": "human",
        "tracks": [
            {"name": track, "modality": "hand_pose", "rate_hz": fps, "units": "m", "frame": "mediapipe_world", "channels": CHANNELS},
            {"name": f"{track}_image", "modality": "hand_pose", "rate_hz": fps, "units": "画面宽高的比例", "frame": "image",
             "channels": [f"{i}.{a}" for i in range(21) for a in "xy"]}],
        "valid_intervals": intervals(t, np.array([w is not None for w in world])),
        "quality_labels": {
            "hand": side, "frames": n, "detected": seen, "score_mean": round(float(np.mean(scores)), 4),
            "estimator": f"MediaPipe {mediapipe.__version__} HandLandmarker",
            "weights_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(), "measured": False,
            "note": "真人录像里由模型估计的关键点，没有真值可以核对；单目视频的深度方向最不准"},
        "data": {track: {"t": times, "values": world}, f"{track}_image": {"t": times, "values": image}}}
    job.put("episode", "HumanEpisode", "episode.json", episode,
            summary={"frames": n, "detected": seen, "fps": round(fps, 3), "seconds": round(n / fps, 2)})
    job.metric("pose.frames", n)
    job.metric("pose.detected_rate", seen / n)
    job.metric("pose.score_mean", float(np.mean(scores)))
    job.metric("cost.pose_ms_per_frame", (time.time() - started) / n * 1e3, "ms")
    job.log(f"{n} 帧，{seen} 帧检测到{name}" + (f"，另有 {others} 帧只看到另一只手" if others else ""))
    job.finish()


if __name__ == "__main__":
    main()
