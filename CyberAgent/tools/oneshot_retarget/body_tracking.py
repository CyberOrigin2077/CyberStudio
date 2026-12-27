"""Robust soft torso and arm tracking in the capture world.

The calibrated source skeleton and the bounded model differ in proportions.
Retarget the trunk frame and arm directions before constructing point errors.
Never use the fused hand as a target or change the native robot dimensions.
"""

import numpy as np

from . import arm_limits as arm
from .arm_jacobian import body_points
from .common import require


def unit(v):
    length = np.linalg.norm(v, axis=-1, keepdims=True)
    require(
        np.isfinite(length).all() and np.all(length > 1e-5), "Degenerate body direction"
    )
    return v / length


class Tracking:
    """Point targets at source exposures; no velocity extrapolation past a gap."""

    def __init__(self, obs):
        j = np.asarray(obs["joints"], float)
        self.joints = j
        shoulders = j[:, 16:18]
        elbows = j[:, 18:20]
        center = shoulders.mean(axis=1)
        side = unit(shoulders[:, 1] - shoulders[:, 0])
        spine = unit(j[:, 12] - j[:, 0])
        up = unit(spine - np.sum(spine * side, axis=-1, keepdims=True) * side)
        # FK locates the trunk and neck at fixed offsets from shoulder center.
        target_s = (
            center[:, None]
            + side[:, None] * np.array([-1.0, 1.0])[None, :, None] * arm.SHOULDER_HALF_M
        )
        target_e = target_s + arm.UPPER_ARM_M * unit(elbows - shoulders)
        self.targets = np.concatenate(
            (
                (center - 0.22 * up)[:, None],
                (center + 0.04 * up)[:, None],
                target_s,
                0.60 * elbows + 0.40 * target_e,
            ),
            axis=1,
        )
        valid = np.asarray(obs["exact"], bool)
        confidence = np.asarray(obs["confidence"], float)
        require(
            valid.shape == confidence.shape == (len(j), 2)
            and np.isfinite(confidence).all()
            and np.all((confidence >= 0) & (confidence <= 1)),
            "Invalid arm observation confidence",
        )
        self.confidence = np.where(valid, confidence, 0)
        center_quality = self.confidence.mean(axis=1, keepdims=True)
        shoulder_quality = np.where(
            valid, obs.get("shoulder_confidence", confidence), 0
        )
        elbow_quality = np.where(valid, obs.get("elbow_confidence", confidence), 0)
        self.quality = np.sqrt(
            np.column_stack(
                [center_quality, center_quality, shoulder_quality, elbow_quality]
            )
        )
        require(
            np.isfinite(self.quality).all() and np.all(self.quality <= 1),
            "Bad point confidence",
        )
        self.first = int(obs["source_frame"][0])
        self.stride = None

    def frames(self, load, stride):
        self.stride = int(stride)
        # A loaded wrist has first priority. A small nonzero body objective
        # continues to choose among redundant arm configurations during lift.
        protection = 1.0 - 0.66 * np.clip(load, 0, 1)
        torso = protection.min(axis=1, keepdims=True)
        weights = self.quality * np.column_stack((torso, torso, protection, protection))
        weights *= np.array([0.068, 0.059, 0.092, 0.092, 0.078, 0.078])
        return Objective(self.targets, weights)

    def evidence(self, dense, pin, selected):
        measurements = {}
        for name, i in (("shoulder", 16), ("elbow", 18)):
            models = np.asarray(dense[name][:: self.stride], float)
            diff = models - self.joints[:, i : i + 2]
            measurements[name] = float(np.median(np.linalg.norm(diff, axis=-1)) * 1000)
        return dict(
            schema="f501_body_tracking_fit_v1",
            hashes=pin["hashes"],
            frames=len(self.joints),
            steps=len(dense["q"]),
            sourceFirst=self.first,
            usesPriorTrajectory=False,
            replacesOriginalHands=False,
            frameObjective=True,
            denseObjective=True,
            selected=selected,
            medianMm=measurements,
            observedArmFrames=(self.confidence > 0).sum(0).tolist(),
            scope="Plan FK at each exposure versus capture-world SMPL-X shoulder and elbow estimates. Shared observations. No executed-motion score or hand replacement.",
        )


class Objective:
    def __init__(self, target, weight):
        self.target, self.weight = target, weight

    def dense(self, i, j, alpha):
        # Interpolate only inside observed pairs. Missing exposures have zero
        # influence, including the interval to their next valid neighbour.
        v = self.target[i] + alpha[:, None, None] * (self.target[j] - self.target[i])
        weight = self.weight[i] + alpha[:, None] * (self.weight[j] - self.weight[i])
        mask = (self.weight[i] > 0) & ((alpha[:, None] == 0) | (self.weight[j] > 0))
        return Objective(v, np.where(mask, weight, 0))

    def terms(self, origin, yaw, x):
        point, jac = body_points(origin, yaw, x)
        diff = self.target - point
        # Smooth robust penalty limits the influence of a bad fusion frame.
        confidence = self.weight / np.sqrt(
            1.0 + np.sum(diff * diff, axis=-1) / (0.115**2)
        )
        return diff * confidence[..., None], jac * confidence[..., None, None]

    def normal(self, origin, yaw, x, scale):
        e, J = self.terms(origin, yaw, x)
        A = J.reshape(len(x), -1, len(scale)) * scale
        At = A.swapaxes(1, 2)
        return At @ A, (At @ e.reshape(len(x), -1, 1)).squeeze(-1)

    def preference(self, origin, yaw, x, scale):
        # Start the bounded wrist solve with a small body descent step.
        # The wrist residual solve removes its component along the task axes.
        e, J = self.terms(origin, yaw, x)
        grad = np.einsum("ntij,nti->nj", J, e)
        norm = np.sum((J * scale) ** 2, axis=(1, 2, 3))
        normalized = grad * scale / (norm[:, None] + 1.0e-5)
        gain = np.minimum(
            0.22,
            0.018 / np.maximum(1.0e-10, np.abs(normalized).max(axis=1, keepdims=True)),
        )
        return normalized * gain * scale
