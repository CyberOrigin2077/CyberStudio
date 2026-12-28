"""Locked evaluation intervals and reference digests, for post-seal use only.

Recompute all signal values from capture data. No control, object trajectory,
grip or previous run directory is required for verification or display.
"""

import hashlib
from functools import lru_cache

import numpy as np

from . import body_observations as body
from . import cyberhand as native
from . import fused
from .common import read, require, sha
from .paths import INPUTS as WORK
from .scene import activity
from .tactile import measurements

BENCHMARK = WORK / "evaluation/f501_observed_evaluation.json"

DIGEST = "3abbcf3b258ba53e4b8c21fdf3eea87e64771189915e756608f7157c51916746"

NATIVE_REFERENCE = WORK / "evaluation/f501_cyberhand_reference.json"

NATIVE_DIGEST = "1ab9cfdf041c31cdb926d79869947c4f8825558138109bfdc8c4417a99ea9a7a"

FUSED_REFERENCE = WORK / "evaluation/f501_fused_reference.json"
FUSED_DIGEST = "631b1cf185478a2a03e98d7248c09053adf1a98089808d513fc0d7b9968507d3"

HAND_FIELDS = (
    "valid",
    "q",
    "wrist",
    "tips",
    "local_tips",
    "bone_directions",
    "bone_valid",
    "glove_on",
)


def fingerprint(ref, joint, changes):
    """Bind the raw 3D hands, original scoring mask, pressure and all edges."""
    out = hashlib.sha256()

    def add(a):
        v = np.asarray(a)
        require(not v.dtype.hasobject, "Non-numeric measurement")
        out.update(repr((v.dtype.str, v.shape)).encode("ascii"))
        out.update(v.tobytes())

    for k in HAND_FIELDS:
        add(ref[k])
    add(np.asarray(joint["targetRelative"], float))
    add(np.asarray(joint["used"], bool))
    add(np.asarray(joint["tactile"]["loadP95"], float))
    add(changes)
    return out.hexdigest()


@lru_cache(maxsize=2)
def capture(paired=False):
    path = fused.SENSORS if paired else WORK / "derived/glove/data.npz"
    require(sha(BENCHMARK) == DIGEST, "Changed evaluation protocol")
    benchmark = read(BENCHMARK)
    require(
        benchmark["schema"] == "f501_observed_evaluation_v1"
        and len(benchmark["windows"]) == 22
        and benchmark["gloveSha256"] == fused.GLOVE_SHA
        and sha(path)
        == (body.PAIRED_PINS["sensors.npz"] if paired else benchmark["gloveSha256"]),
        "Different glove evidence",
    )
    with np.load(path, allow_pickle=False) as data:
        load, age = data["relative_load"], data["ageMs"]
    changes, _ = activity(load, age)
    return benchmark["windows"], load, age, changes


def measured(load, age, spans):
    use = np.zeros_like(load, dtype=bool)
    for h, intervals in enumerate(spans):
        for a, b in intervals:
            require(0 <= a < b <= len(load), "Invalid scoring interval")
            use[a:b, h] = True
    # Only the original scored hand-times enter pressure normalization.
    sample = measurements(
        dict(
            n=len(load),
            windows=(0, len(load) - 1),
            relative_load=load,
            ageMs=age,
            weights=use[:, None, :],
        )
    )
    require(np.array_equal(sample["mask"], use), "Stale or missing glove observation")
    return dict(
        targetRelative=sample["target"], used=use, tactile=dict(loadP95=sample["denom"])
    )


def calibration(key, ref, info):
    mode = info.get("motionReference", "optical")
    require(mode in ("optical", "fused"), "Unknown motion reference")
    paired = mode == "fused"
    windows, load, age, changes = capture(paired)
    lock = windows[key]
    a, b = lock["exposures"]
    require(b - a == info["frames"], "Different physical clock")
    joint = measured(load[a:b], age[a:b], lock["intervals"])
    on = joint["used"] & ref["valid"] & (joint["targetRelative"] >= 0.20)
    ref = dict(ref, glove_on=on)
    change = changes[a:b]
    require(info.get("handModel") == native.MODEL, "Expected an Apollo CyberHand scene")
    # Only the hand targets differ. Exposure windows, masks and thresholds stay fixed.
    path = FUSED_REFERENCE if paired else NATIVE_REFERENCE
    require(
        sha(path) == (FUSED_DIGEST if paired else NATIVE_DIGEST),
        "Different native reference",
    )
    pin = read(path)
    if paired:
        require(
            pin["fusionSha256"] == body.LINEAGE["fusion"]
            and pin["captureSha256"] == body.PINS["capture.npz"],
            "Changed fused body or clock",
        )
    require(
        pin["schema"]
        == ("f501_fused_reference_v1" if paired else "f501_cyberhand_reference_v1")
        and pin["benchmarkSha256"] == DIGEST
        and pin["robotSha256"] == native.XML_SHA
        and pin["handMeshesSha256"] == native.MESH_SHA
        and pin["referenceSha256"].keys() == windows.keys(),
        "Different CyberHand protocol",
    )
    expected = pin["referenceSha256"][key]
    require(
        fingerprint(ref, joint, change) == expected,
        "Original hand or glove observations differ",
    )
    events = [
        dict(
            frame=int(i),
            handIndex=int(h),
            transition="rise" if change[i, h] > 0 else "fall",
        )
        for i, h in np.argwhere(change)
    ]
    return ref, joint, events, set(lock["mechanisms"])
