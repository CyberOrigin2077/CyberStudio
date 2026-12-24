"""
Loaders for the F501 recording ("Assembling Christmas"): a real human demonstration with first-person video,
body and hand tracking, and an 11-site tactile glove on each hand.

Everything here reads the compact files the CyberScribe player ships with (`cyberstudio/web/assets/scribe/`),
so the chain runs from this repository alone. Times are F501 seconds: frame k is at k * STEP.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import numpy as np

HERE = Path(__file__).resolve().parent
BUNDLE = HERE.parents[1] / "cyberstudio" / "web" / "assets" / "scribe"
DATA = HERE / "data"

FRAMES = 7357
STEP = 0.033216                # seconds between frames (capture clock, about 30.1 Hz)
RECORD_OFFSET_S = 4.285        # recording clock = F501 seconds + this (the published replay tracks use the recording clock)
IMAGE_SIZE = (960, 600)        # pixel grid of the 2D landmarks
BODY_JOINTS = 22
HANDS = ("left", "right")
FINGERS = ("thumb", "index", "middle", "ring", "little")
# Glove sites in channel order: five finger pads, then six palm sites.
SITES = FINGERS + ("inner_palm", "center_palm", "outer_palm", "palm_edge", "palm_heel", "thumb_base")
LEVELS = ("steps", "actions", "vision", "left", "right")


@dataclass
class Surface:
    """The recorded SMPL-X body surface, stored as 100 spatial modes. Body frame: metres, Y up, root stabilised."""
    weights: np.ndarray     # (vertices, modes)
    motion: np.ndarray      # (frames, 3, modes)
    faces: np.ndarray       # (triangles, 3)

    @property
    def frames(self) -> int:
        return self.motion.shape[0]

    def vertices(self, frame: int) -> np.ndarray:
        return np.stack([self.weights @ self.motion[frame, a] for a in range(3)], 1)

    def centroid(self, ids) -> np.ndarray:
        """Mean position of a vertex set at every frame, (frames, 3)."""
        w = self.weights[np.asarray(ids)].mean(0)
        return np.stack([self.motion[:, a] @ w for a in range(3)], 1)


def load_surface(path: Path = BUNDLE / "f501-smplx.bin") -> Surface:
    raw = gzip.open(path, "rb").read()
    count, verts, tris, modes = (int(x) for x in np.frombuffer(raw, "<u4", 4))
    o = 16
    scales = np.frombuffer(raw, "<f4", modes, o); o += 4 * modes
    basis = np.frombuffer(raw, "<i2", verts * modes, o).reshape(modes, verts); o += 2 * verts * modes
    motion = np.frombuffer(raw, "<i2", count * 3 * modes, o).reshape(count, 3, modes).astype(np.int64); o += 2 * count * 3 * modes
    o += 2 * count * 5                                            # per-frame view box, only used for drawing
    faces = np.frombuffer(raw, "<u2", tris * 3, o).reshape(tris, 3).astype(np.int64)
    # The motion is delta coded in wrapping int16, exactly as the player decodes it.
    motion = ((np.cumsum(motion, axis=0) + 32768) % 65536 - 32768).astype(np.float32)
    return Surface((basis.astype(np.float32) * scales[:, None]).T.copy(), motion, faces)


def load_signals(path: Path = BUNDLE / "f501-body-signals.bin"):
    """2D body joints (frames, 22, 2) in pixels (NaN when missing) and glove readings.

    Returns (body, totals, touch): totals is (frames, 2) and touch is (frames, 2 hands, 11 sites). The readings are a
    display scale of the raw glove signal (zero when idle), not a force.
    """
    raw = Path(path).read_bytes()
    body = np.frombuffer(raw, "<i2", FRAMES * BODY_JOINTS * 2).reshape(FRAMES, BODY_JOINTS, 2).astype(np.float32)
    body[body <= -32768] = np.nan
    touch = np.frombuffer(raw, "<f4", FRAMES * 24, FRAMES * BODY_JOINTS * 4).reshape(FRAMES, 24)
    return body / 16.0, touch[:, :2].copy(), touch[:, 2:].reshape(FRAMES, 2, 11).copy()


def load_hand_landmarks(path: Path = BUNDLE / "ego_hands.bin") -> np.ndarray:
    """2D hand landmarks (frames, 2 hands, 21, 2) in pixels, NaN when the hand is not seen."""
    raw = np.fromfile(path, "<i2").reshape(FRAMES, 2, 21, 2).astype(np.float32)
    raw[raw <= -32768] = np.nan
    return raw / 16.0


def load_words(path: Path = BUNDLE / "scribe-words.json") -> Dict[str, List[dict]]:
    """The CyberScribe labels: subtasks, actions (with and without touch) and per-hand atomic actions."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return {k: doc[k] for k in LEVELS}


def load_scene(name: str = "f501_tbase") -> dict:
    """The digital-twin excerpt a segment is moved into: object mesh and start pose, supports, registration track."""
    return json.loads((DATA / f"{name}.scene.json").read_text(encoding="utf-8"))


def load_hand_sets() -> dict:
    return json.loads((DATA / "hand_vertex_sets.json").read_text(encoding="utf-8"))


@dataclass
class HandTrack:
    """3D keypoints of one hand in the body frame, (frames, ...) each."""
    wrist: np.ndarray       # (frames, 3) centre of a ring of vertices around the wrist
    tips: np.ndarray        # (frames, 5, 3) fingertips, thumb to little
    knuckles: np.ndarray    # (frames, 5, 3) centre of each finger 6 cm from its tip, along the surface


def hand_track(surface: Surface, side: str, sets: dict | None = None) -> HandTrack:
    s = (sets or load_hand_sets())[side]
    return HandTrack(
        wrist=surface.centroid(s["wrist"]),
        tips=np.stack([surface.centroid([t]) for t in s["tips"]], 1),
        knuckles=np.stack([surface.centroid(s["knuckles"][f]) for f in FINGERS], 1),
    )


def frame_of(seconds: float) -> int:
    return int(np.clip(round(seconds / STEP), 0, FRAMES - 1))


def inventory() -> dict:
    """What the bundle holds, for the report of the load step."""
    body, totals, touch = load_signals()
    hands = load_hand_landmarks()
    words = load_words()
    surf = load_surface()
    return {
        "recording": "F501 · Assembling Christmas",
        "evidence": "real recording (human demonstration, tactile gloves worn)",
        "frames": FRAMES, "step_s": STEP, "duration_s": round(FRAMES * STEP, 2),
        "streams": {
            "body_2d": {"joints": BODY_JOINTS, "valid_frames": int(np.isfinite(body[:, :, 0]).any(1).sum())},
            "hands_2d": {"landmarks_per_hand": 21,
                         "frames_seen": {h: int(np.isfinite(hands[:, i, :, 0]).any(1).sum()) for i, h in enumerate(HANDS)}},
            "body_surface_3d": {"vertices": int(surf.weights.shape[0]), "modes": int(surf.weights.shape[1]),
                                "frame": "body-centred, metres, Y up"},
            "tactile": {"sites_per_hand": len(SITES), "sites": list(SITES),
                        "frames_active": {h: int((touch[:, i].max(1) > 0).sum()) for i, h in enumerate(HANDS)},
                        "note": "display scale of the raw glove signal; not calibrated to force"},
            "labels": {k: len(v) for k, v in words.items()},
        },
    }
