"""Retarget smoothed source keypoints while preserving missing observations.

Each call creates independent hand IK solvers. Only source-valid,
exact observations enter the solve. Missing and repeated samples keep NaN
outputs and a false per-hand validity mask.
"""

import numpy as np

from .hand_ik import HandIK
from .paths import INPUTS

SOURCE = INPUTS / "derived/optical/hands.npz"

SOURCE_FRAMES = 7357


def load_ik(first, end, *, model_factory=None):
    """Return ik[N,44,7], joints[N,2,21], tips[N,2,5,3], ik_valid[N,2].

    Link poses use metres, world XYZ and WXYZ quaternions in the source world
    frame. Prior valid joint solutions initialize later solves within this
    call. No estimate is produced for a missing or repeated observation.
    """
    if (
        type(first) is not int
        or type(end) is not int
        or not 0 <= first < end <= SOURCE_FRAMES
    ):
        raise ValueError("Expected a positive in-range source interval")
    with np.load(SOURCE, allow_pickle=False) as source:
        points = source["hand21_world_m"]
        valid = source["valid"]
        exact = source["exact"]
        if (
            points.shape != (SOURCE_FRAMES, 2, 21, 3)
            or valid.shape != (SOURCE_FRAMES, 2)
            or exact.shape != (SOURCE_FRAMES,)
        ):
            raise ValueError("Unexpected smoothed hand source dimensions")
        if valid.dtype.kind != "b" or exact.dtype.kind != "b":
            raise ValueError(
                "Expected boolean source validity and exact-observation masks"
            )
        points = points[first:end].astype(np.float64, copy=True)
        mask = (valid[first:end] & exact[first:end, None]).copy()
    mask &= np.isfinite(points).all(axis=(2, 3))
    n = end - first
    output = dict(
        ik=np.full((n, 44, 7), np.nan),
        joints=np.full((n, 2, 21), np.nan),
        tips=np.full((n, 2, 5, 3), np.nan),
        ik_valid=mask,
    )
    for side, name in enumerate(("left", "right")):
        solver = (
            HandIK(name) if model_factory is None else HandIK(name, model_factory(name))
        )
        accepted = 0
        for index in np.flatnonzero(mask[:, side]):
            pose, _, tips = solver.fit(
                points[index, side], iterations=36 if accepted == 0 else 7
            )
            if (
                pose.shape != (22, 7)
                or not np.isfinite(pose).all()
                or not np.isfinite(tips).all()
            ):
                raise ValueError("Nonfinite smoothed-keypoint IK result")
            if np.any(solver.q < solver.lo - 1e-9) or np.any(
                solver.q > solver.hi + 1e-9
            ):
                raise ValueError("Direct-keypoint IK exceeded a native joint limit")
            np.testing.assert_allclose(
                np.linalg.norm(pose[:, 3:], axis=-1), 1, rtol=0, atol=1e-9
            )
            output["ik"][index, side * 22 : (side + 1) * 22] = pose
            output["joints"][index, side] = solver.q.copy()
            output["tips"][index, side] = tips
            accepted += 1
    return output
