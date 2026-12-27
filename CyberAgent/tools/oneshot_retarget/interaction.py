"""Infer support and movable contact features before any hand optimization.

The raw interaction graph is authoritative for the participating hands.
Movable features are recognized in the native asset. A press and a transfer
impose different physical constraints even when they involve the same tool.
"""

import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np
from scipy.spatial.transform import Rotation

from .common import require
from .cyberdex import fmt
from .support import material


def ramp(x):
    u = np.clip(x, 0.0, 1.0)
    return u * u * (3 - 2 * u)


def transport_phase(verbs):
    """Moving the load can start later than the first squeeze."""
    return np.isin(
        verbs,
        [
            "move",
            "raise",
            "lift",
            "pick_up",
            "pull",
            "carry",
            "transfer",
            "return",
            "place",
            "replace",
            "cover",
        ],
    )


def vertices(m, i):
    mesh = m.geom_dataid[i]
    require(mesh >= 0, "Missing material mesh")
    start = m.mesh_vertadr[mesh]
    v = m.mesh_vert[start : start + m.mesh_vertnum[mesh]]
    return Rotation.from_quat(np.roll(m.geom_quat[i], -1)).apply(v) + m.geom_pos[i]


def press_feature(root, m, c, target, fits):
    """Use the part's footprint, thickness axis and housing's collision shell."""
    verbs = set(c["verbs"])
    if len(fits) != 1 or not verbs.intersection({"touch", "press"}):
        return False
    if verbs.intersection({"raise", "pick_up", "carry", "move", "lift", "apply"}):
        return False
    body = root.find("worldbody/body")
    parts = [g for g in body.findall("geom") if "button" in g.get("mesh", "").lower()]
    if len(parts) != 1:
        return False
    part = parts[0]
    i = m.geom(part.attrib["name"]).id
    mesh = vertices(m, i)
    size = np.ptp(mesh, axis=0)
    origin = (mesh.max(0) + mesh.min(0)) / 2
    # The geometry has a broad, thin, approximately axis-aligned cap.
    j = int(size.argmin())
    axial = np.eye(3)[j] * np.sign(origin[j] - c["center"][0, j])
    orientation = Rotation.from_quat(np.roll(target[0, 0, 3:], -1))
    if orientation.apply(axial)[2] < 0.9 or size[j] * 2 > np.sort(size)[1]:
        return False
    shell = np.vstack(
        [
            vertices(m, g)
            for g in np.flatnonzero(
                (m.geom_bodyid == m.geom_bodyid[i]) & (m.geom_contype == 1)
            )
            if m.geom_dataid[g] >= 0
        ]
    )
    travel = float(np.clip(0.17 * np.sort(size)[1], 0.0008, 0.002))
    half = size / 2
    half[j] = travel * 0.52
    # A buried render mesh cannot be pressed through a convex housing.
    # Expose the cap by one stroke and two collision tolerances.
    surface = max((shell @ axial).max() + travel + 0.001, (mesh @ axial).max())
    point = origin + axial * (surface - origin @ axial)
    center = point - axial * half[j]
    slider = ET.SubElement(body, "body", name="measured_button", pos=fmt(center))
    ET.SubElement(
        slider,
        "joint",
        type="slide",
        name="v115_power_press",
        axis=fmt(-axial),
        range=fmt([0, travel]),
        stiffness="130",
        damping=".6",
        solreflimit=".004 1",
    )
    ET.SubElement(
        slider,
        "geom",
        name="v115_power_button_contact",
        type="box",
        size=fmt(half),
        mass=".001",
        contype="1",
        conaffinity="7",
        solref=".004 1",
        friction=".85 .003 .0001",
        rgba="0 0 0 0",
        group="3",
    )
    body.remove(part)
    part.set("pos", fmt(point - origin - center - axial * size[j] / 2))
    slider.append(part)
    row = fits[0]
    a, b = row["first"], row["last"]
    h = int(c["edges"].sum((0, 1)).argmax())
    use = (c["edges"][:, 0, h] > 0) & c["ik_valid"][:, h]
    use &= (np.arange(len(target)) >= a) & (np.arange(len(target)) <= b)
    fingertip = c["hand21_world_m"][use, h][:, [4, 8, 12, 16, 20]]
    medians = np.median(fingertip, axis=0)
    predicted = np.median(target[use, 0, :3], axis=0) + orientation.apply(point)
    nearest = np.argmin(np.linalg.norm(medians - predicted, axis=1))
    residual = medians[nearest] - predicted
    shift = residual * min(0.85, 0.048 / max(1e-9, np.linalg.norm(residual)))
    target[:, 0, :3] = np.median(target[use, 0, :3], axis=0) + shift
    target[:, 0, 3:] = target[0, 0, 3:]
    row.update(
        feature="passive_button",
        travelM=travel,
        capM=point.tolist(),
        observedFinger=int(nearest),
        shift=shift.tolist(),
        measuredStroke=False,
    )
    return True


def assembly(m, c, target, fits):
    """Infer an upright seat on shared support from a fit and a final placement."""
    if len(fits) != 2 or "fit" not in c["verbs"] or "place" not in c["verbs"]:
        return None
    owners = c["edges"].sum(axis=0)
    if len(set(owners.argmax(1))) < 2 or not owners.max(1).all():
        return None
    roots, q, _, bottom = material(m)
    heights = c["extent"][:, 2]
    width = c["extent"][:, :2].max(1)
    lower = int(np.argmin(heights / width))
    upper = 1 - lower
    times = np.flatnonzero(c["verbs"] == "fit")
    n = len(target)
    start = np.array([r["first"] for r in fits])
    end = np.array([r["last"] for r in fits])
    # Place the lower part before the descending body can meet it.
    end[lower] = min(end[lower], times[0] + len(times) // 3)
    end[upper] = min(n - 10, max(end[upper], times[-1]))
    if end[lower] <= start[lower] + 6 or end[upper] <= end[lower] + 8:
        return None
    t = np.arange(n)
    original = target.copy()
    bench = float(target[0, upper, 2] + bottom[upper])
    initial = target[0, :, :2].copy()
    delta = initial[upper] - initial[lower]
    if np.linalg.norm(delta) < 1e-6:
        return None
    direction = delta / np.linalg.norm(delta)
    # Leave room for two free hands to approach from the observed sides.
    spacing = 0.5 * (width.sum()) + 0.095
    mid = initial.mean(0)
    sep = max(spacing, np.linalg.norm(delta))
    initial[upper], initial[lower] = (
        mid + direction * sep / 2,
        mid - direction * sep / 2,
    )
    center = np.median(target[times, :, :2].reshape(-1, 2), axis=0)
    gap = initial[upper] - center
    initial[upper] = center + gap * max(
        1.0, (width.sum() / 2 + 0.062) / max(1e-6, np.linalg.norm(gap))
    )
    # Retain the captured headings and compute the mating height with the
    # actual collision surfaces, including CAD pivots on the bottom face.
    for k in (lower, upper):
        target[:, k, 3:] = target[start[k], k, 3:]
    d = mj.MjData(m)
    d.qpos[q] = target[0]
    d.qpos[q[:, :2]] = center
    d.qpos[q[lower, 2]] = bench - bottom[lower]
    lo, hi = bench - bottom[upper], bench - bottom[upper] + 2 * heights[lower] + 0.02
    for _ in range(25):
        level = (lo + hi) / 2
        d.qpos[q[upper, 2]] = level
        mj.mj_fwdPosition(m, d)
        if d.ncon and d.contact.dist.min() < 0:
            lo = level
        else:
            hi = level
    lower_starts_free = bool(start[lower] <= 1)
    z0 = (
        max(bench - bottom[lower] + 0.013, original[0, lower, 2])
        if lower_starts_free
        else bench - bottom[lower]
    )
    s = ramp((t - start[lower]) / max(1, end[lower] - start[lower] - 5))
    target[:, lower, :2] = initial[lower] + s[:, None] * (center - initial[lower])
    target[:, lower, 2] = (
        z0 + s * (bench - bottom[lower] - z0) + 0.018 * np.sin(np.pi * s)
    )
    a, b = start[upper], end[upper]
    # The lower hand has withdrawn by the time the upper part descends.
    span = b - a
    traverse = max(a + 0.26 * span, end[lower] + 11)
    down = max(a + 0.76 * span, traverse + 0.5 * (b - traverse))
    f = ramp((t - traverse) / max(1, down - traverse))
    target[:, upper, :2] = initial[upper] + f[:, None] * (center - initial[upper])
    z0 = bench - bottom[upper]
    z1 = hi + 0.00009
    top = max(z1 + 0.048, original[:, upper, 2].max())
    target[:, upper, 2] = (
        z0
        + (top - z0) * ramp((t - a) / (0.42 * span))
        + (z1 - top) * ramp((t - down) / max(1, b - down))
    )
    for k, row in enumerate(fits):
        err = np.linalg.norm(target[:, k, :3] - original[:, k, :3], axis=1)
        row.update(
            feature="upright_seat",
            seatRole="lower" if k == lower else "upper",
            first=int(start[k]),
            last=int(end[k]),
            restingAtStart=k == upper or not lower_starts_free,
            placementEvidence=True,
            medianCorrectionMm=float(1000 * np.median(err)),
            maxCorrectionMm=float(1000 * np.max(err)),
            seatHeightM=float(hi - bench),
        )
    return [
        (
            np.r_[mid, bench],
            float(sep / 2 + np.linalg.norm(center - mid) + width.max() + 0.07),
        )
    ]
