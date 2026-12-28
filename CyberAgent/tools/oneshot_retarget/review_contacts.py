"""Read-only contact diagnostics for a verified F501 replay."""

import re

import mujoco as mj
import numpy as np

from . import palm_channels as palm
from .common import STRIDE, require
from .paths import INPUTS as WORK
from .verify import instrument

# CH05–10 centers in the left and right glove diagrams, in pixels.
# These display positions are a hypothesis about the hardware layout.
PALM_LAYOUT = {
    "channels": [
        dict(channel=f"tactile_{i:02d}", left_render_xy=left, right_render_xy=right)
        for i, (left, right) in enumerate(
            [
                ((167, 159), (150, 165)),
                ((137, 155), (195, 164)),
                ((100, 172), (230, 177)),
                ((90, 208), (239, 213)),
                ((115, 246), (216, 254)),
                ((180, 240), (150, 242)),
            ],
            start=5,
        )
    ]
}


def glove_samples(obs, capture):
    """Use the raw channels on the exposure clock, outside the scoring mask."""
    frames = obs["source_frame"]
    age = capture["ageMs"][frames]
    adc = capture["adc"][frames]
    signal = obs["glove"]
    require(
        np.array_equal(obs["timestamps_ns"], capture["exposure_ns"][frames])
        and np.array_equal(signal, capture["glove"][frames], equal_nan=True)
        and signal.shape == age.shape == adc.shape == (len(frames), 2, 11)
        and np.array_equal(adc, adc.astype("<f4")),
        "Mismatched glove samples",
    )
    valid = (age >= 0) & (age <= 50) & np.isfinite(signal)
    samples = np.stack([signal, adc, age], axis=-1)
    load = np.where(valid.all(-1), capture["relative_load"][frames], np.nan)
    return np.where(valid[..., None], samples, np.nan), load


class ContactForces:
    """Measure object contacts only. Exclude the wrist, forearm and supports."""

    def __init__(self, model, expected, names):
        self.expected = expected
        self.count = 0
        self.normal = np.zeros((len(expected), 2, 11))
        self.vector = np.zeros((*self.normal.shape, 3))
        self.wrench = np.empty(6)
        self.objects = model.geom_contype == 1
        self.owner = palm._owners(model, names)[model.geom_bodyid]
        self.object_normal = np.zeros((len(expected), len(names), 2, 6))
        self.object_vector = np.zeros((*self.object_normal.shape, 3))
        self.digits = {}
        for g in np.flatnonzero(model.geom_contype == 4):
            name = model.body(int(model.geom_bodyid[g])).name
            match = re.fullmatch(r"(left|right)_finger([1-5])_link\d+", name)
            if match:
                self.digits[g] = (int(match[1] == "right"), int(match[2]) - 1)
        # Zero pure-palm normal load implies zero in every zone. Never
        # distribute a positive load equally or infer it from the glove.
        self.palms = palm._palm_geoms(model)
        if np.any(expected[..., 5]):
            self.parts, _ = palm._partition(model, self.palms, PALM_LAYOUT)

    def step(self, model, data):
        frame = self.count // STRIDE
        self.count += 1
        for j, contact in enumerate(data.contact):
            a, b = contact.geom
            if self.objects[a] == self.objects[b]:
                continue
            hand = b if self.objects[a] else a
            if hand not in self.digits and hand not in self.palms:
                continue
            mj.mj_contactForce(model, data, j, self.wrench)
            if self.wrench[0] <= 0:
                continue
            if hand in self.digits:
                side, digit = self.digits[hand]
            else:
                side, body = self.palms[hand]
                require(self.expected[frame, side, 5] > 0, "Unexpected palm contact")
                local = (contact.pos - data.xpos[body]) @ data.xmat[body].reshape(3, 3)
                digit = 5 + palm._region(self.parts[side], local)
            # MuJoCo's contact frame gives the force on geom[1].
            world = self.wrench[:3] @ contact.frame.reshape(3, 3)
            on_hand = world if hand == b else -world
            self.vector[frame, side, digit] += on_hand
            self.normal[frame, side, digit] += self.wrench[0]
            # Equal and opposite reaction, at the same resolution as the
            # stored load centers. A palm may touch several objects at once.
            k = self.owner[a if hand == b else b]
            require(k >= 0, "Unidentified object at hand contact")
            slot = frame, k, side, min(digit, 5)
            self.object_normal[slot] += self.wrench[0]
            self.object_vector[slot] -= on_hand

    def forces_on_objects(self, expected):
        """Mean resultant in world N per exposure, object, hand and contact region."""
        np.testing.assert_allclose(
            self.object_normal / STRIDE, expected, rtol=1e-10, atol=1e-8
        )
        vectors = self.object_vector / STRIDE
        require(np.isfinite(vectors).all(), "Nonfinite object force")
        np.testing.assert_allclose(
            vectors.sum((1, 3)), -self.vector.sum(2) / STRIDE, rtol=1e-10, atol=1e-8
        )
        return vectors

    def summary(self):
        normal = self.normal / STRIDE
        vector = self.vector / STRIDE
        grouped = np.concatenate(
            [normal[..., :5], normal[..., 5:].sum(-1, keepdims=True)], -1
        )
        require(np.isfinite(vector).all(), "Nonfinite contact vector")
        np.testing.assert_allclose(grouped, self.expected, rtol=1e-10, atol=1e-8)
        # Sum signed vectors before taking magnitudes, both over time and
        # across the hand. Opposing contacts can cancel in the resultant.
        return (
            normal,
            np.linalg.norm(vector, axis=-1),
            np.linalg.norm(vector.sum(2), axis=-1),
        )


def contact_data(model, cmd, obs, result, names, *, sensors=None):
    """Pack frame/hand totals and 11 channels, plus each object's contact centers."""
    with np.load(
        sensors or WORK / "derived/glove/data.npz", allow_pickle=False
    ) as capture:
        samples, load = glove_samples(obs, capture)
    expected = result["digit_mean"]
    force = result["object_region_n"]
    xyz = result["object_local_mm"]
    require(
        int(cmd["stride"]) == STRIDE
        and expected.shape == (len(load), 2, 6)
        and force.shape == (len(load), result["object_pose"].shape[1], 2, 6)
        and xyz.shape == (*force.shape, 3)
        and np.isfinite(force).all()
        and (force >= 0).all()
        and np.isfinite(xyz).all(),
        "Invalid contact evidence",
    )
    np.testing.assert_allclose(force.sum(1), expected, rtol=1e-10, atol=1e-8)
    observer = ContactForces(model, expected, names)
    normal, net, total_net = instrument(model, cmd, result["qpos"], observer)
    vectors = observer.forces_on_objects(force)
    totals = np.stack([load, normal.sum(-1), total_net], axis=-1)
    cells = np.concatenate([samples, normal[..., None], net[..., None]], axis=-1)
    points = np.concatenate([force[..., None], xyz], axis=-1)
    return (
        np.concatenate([totals, cells.reshape(*load.shape, -1)], axis=-1),
        points,
        vectors,
    )
