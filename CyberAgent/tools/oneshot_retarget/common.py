"""F501 sample clock, input validation and camera geometry."""

import csv
import hashlib
import json
import re
from pathlib import Path

import numpy as np

from .paths import INPUTS, checked

DT = 519 / 15625

STRIDE = 16


def read(p):
    return json.loads(Path(p).read_bytes())


def sha(p):
    with Path(p).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def rows():
    # Only the window boundaries, display labels and object names cross this boundary.
    with checked("clips.csv", INPUTS).open(encoding="utf-8", newline="") as f:
        keys = [
            "index",
            "track",
            "action",
            "objects",
            "source_first",
            "source_end_exclusive",
        ]
        records = [{k: r[k] for k in keys} for r in csv.DictReader(f)]
    seen = set()
    for row in records:
        name = row["track"]
        if not re.fullmatch(r"[0-9]{2}_[a-zA-Z0-9_]+", name) or name in seen:
            raise ValueError(f"Invalid or duplicate track {name!r}")
        seen.add(name)
        a, b = int(row["source_first"]), int(row["source_end_exclusive"])
        if not 0 <= a < b <= 7357:
            raise ValueError(f"Invalid frame range for {name}")
        objects = row["objects"].split()
        if not objects or not all(
            re.fullmatch(r"[a-zA-Z0-9_]+", obj) for obj in objects
        ):
            raise ValueError(f"Invalid object name for {name}")
    return records


def quat(r):
    return np.roll(r.as_quat(), 1, axis=-1)


def project(points, cam, lens):
    local = np.einsum("nij,ni->nj", cam[:, :3, :3], points - cam[:, :3, 3])
    radial = np.linalg.norm(local[:, :2], axis=1)
    a = np.arctan2(radial, local[:, 2])
    if len(lens) == 6:
        angle = a * (1 + lens[4] * a**2 + lens[5] * a**4)
    elif len(lens) == 8:
        angle = a * (
            1 + lens[4] * a**2 + lens[5] * a**4 + lens[6] * a**6 + lens[7] * a**8
        )
    else:
        raise ValueError("Expected two or four fisheye distortion coefficients")
    return (
        lens[2:4]
        + lens[:2] * local[:, :2] * (angle / np.maximum(radial, 1e-9))[:, None]
    )


def rays(uv, cam, lens):
    xy = (uv - lens[2:4]) / lens[:2]
    r = np.linalg.norm(xy, axis=1)
    a = r.copy()
    if len(lens) == 6:
        for _ in range(5):
            a = r / (1 + lens[4] * a * a + lens[5] * a**4)
    elif len(lens) == 8:
        for _ in range(15):
            value = (
                a
                * (
                    1
                    + lens[4] * a**2
                    + lens[5] * a**4
                    + lens[6] * a**6
                    + lens[7] * a**8
                )
                - r
            )
            derivative = (
                1
                + 3 * lens[4] * a**2
                + 5 * lens[5] * a**4
                + 7 * lens[6] * a**6
                + 9 * lens[7] * a**8
            )
            if np.any(derivative <= 0):
                raise ValueError("Nonmonotone fisheye inverse")
            a = np.clip(a - value / derivative, 0, np.pi - 1e-6)
    else:
        raise ValueError("Expected two or four fisheye distortion coefficients")
    d = np.c_[xy * (np.sin(a) / np.maximum(r, 1e-10))[:, None], np.cos(a)]
    return np.einsum("nij,nj->ni", cam[:, :3, :3], d)


def require(value, message):
    if not value:
        raise ValueError(message)


def plain(value):
    if isinstance(value, np.ndarray):
        return plain(value.tolist())
    if isinstance(value, np.generic):
        return plain(value.item())
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str) and value.startswith(str(INPUTS) + "/"):
        return value[len(str(INPUTS)) + 1 :]
    return value


def save(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
