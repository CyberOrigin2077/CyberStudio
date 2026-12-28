"""Freeze only the original measurements and a new two-hand IK for each window."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import body_observations as body
from . import cyberhand as native
from . import footing, fused, optical
from .common import require, rows, save, sha
from .paths import INPUTS as WORK
from .paths import checked, module_hashes
from .retarget import load_ik

SOURCE_NAMES = (
    "clips.csv",
    "capture/camera_params.json",
    "derived/geometry/geometry.json",
    "assets/F501_MuJoCo/scene.xml",
    "assets/F501_MuJoCo/meshes",
    "assets/objects",
)
OPTICAL_NAMES = (
    "capture/exposures.jsonl",
    "capture/hand.npz",
    "capture/receipt.json",
    "capture/alignment.npz",
    "capture/camera_body_world.npz",
    "body/footing.npz",
    "body/footing.json",
    "derived/optical/hands.npz",
    "derived/optical/camera_params.json",
    "derived/glove/data.npz",
    "body/estimates/capture.npz",
    "body/estimates/ready.json",
)


def inputs(motion_reference="optical"):
    """Pin only the measurements, static objects and native CyberHand model."""
    require(motion_reference in ("optical", "fused"), "Unknown motion reference")
    out = native.files()
    for name in out:
        checked(name)
    names = list(SOURCE_NAMES)
    names.extend(
        (fused.FILE, fused.SENSOR_FILE)
        if motion_reference == "fused"
        else OPTICAL_NAMES
    )
    for row in rows():
        key = row["track"]
        require(
            key not in ("", ".", "..") and Path(key).name == key, "Invalid recording"
        )
        names.extend(
            (
                f"masks/{key}/observations.npz",
                f"masks/{key}/semantic.json",
                f"derived/stereo/{key}/observations.npz",
            )
        )
    for name in names:
        path = checked(name)
        require(path.exists() and not path.is_symlink(), name)
        for p in sorted(path.rglob("*")) if path.is_dir() else [path]:
            require(not p.is_symlink(), str(p))
            if p.is_file():
                require(
                    not name.startswith("assets/")
                    or p.suffix.lower() in {".stl", ".glb", ".xml", ".png", ".obj"},
                    "Non-geometry asset",
                )
                out[str(p.relative_to(WORK))] = sha(p)
    return out


def fit(job):
    dest, row, source = job
    start, stop = int(row["source_first"]), int(row["source_end_exclusive"])
    arrays = load_ik(start, stop, source_path=source)
    path = dest / (row["track"] + ".npz")
    with path.open("xb") as stream:
        np.savez_compressed(stream, **arrays)
    info = dict(
        track=row["track"],
        frames=stop - start,
        valid=arrays["ik_valid"].sum(0).tolist(),
        sha256=sha(path),
    )
    print("IK", row["track"], info["frames"], flush=True)
    return info


def pin_optical(dest):
    raw, _, camera = optical.prepare()
    require(
        camera == (optical.OUT / "camera_params.json").read_bytes(), "Camera mismatch"
    )
    with np.load(optical.OUT / "hands.npz", allow_pickle=False) as source:
        require(raw.keys() == set(source.files), "Different optical fields")
        for k, x in raw.items():
            x = np.asarray(x)
            y = source[k]
            require(
                x.dtype == y.dtype
                and x.shape == y.shape
                and x.tobytes() == y.tobytes(),
                "Different camera observation: " + k,
            )
    footing.pin(dest)
    body.pin(dest)


def freeze(dest, jobs, motion_reference="optical"):
    dest.mkdir(exist_ok=False)
    clips = rows()
    require(len(clips) == len({r["track"] for r in clips}) == 22, "Invalid cohort")
    ledger = inputs(motion_reference)
    code = module_hashes()
    if motion_reference == "fused":
        fused.pin(dest)
        source = dest / "footing/paired.npz"
        origin = {fused.FILE: ledger[fused.FILE]}
    else:
        pin_optical(dest)
        source = optical.OUT / "hands.npz"
        origin = optical.PINS
    save(
        dest / "inputs.json",
        dict(
            clips=clips,
            handModel=native.MODEL,
            inputs=ledger,
            code=code,
            motionReference=motion_reference,
            observedHandSource=origin,
            rawCaptureVerified=True,
        ),
    )
    (dest / "hands").mkdir()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        hands = list(pool.map(fit, ((dest / "hands", row, source) for row in clips)))
    require(ledger == inputs(motion_reference), "Input files changed during fitting")
    require(
        code == module_hashes(),
        "IK exporter changed during fitting",
    )
    save(
        dest / "ready.json",
        dict(
            inputs=sha(dest / "inputs.json"),
            hands=hands,
            body={f.name: sha(f) for f in sorted((dest / "footing").iterdir())},
        ),
    )
    print("FROZEN", len(hands), sum(h["frames"] for h in hands), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument(
        "--motion-reference", choices=("optical", "fused"), default="optical"
    )
    args = parser.parse_args()
    freeze(args.dest.resolve(), args.jobs, args.motion_reference)
