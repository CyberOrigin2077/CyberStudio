"""Infer a stacked payload from a change of observed bilateral grasp width.

A grasp followed by a second, narrower grasp can disambiguate an occluded
load. Only passive boxes with measured matching dimensions from the native
static asset catalog are candidates. Component count is a scene hypothesis.
"""

from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

from .common import require
from .interaction import ramp
from .paths import INPUTS as WORK
from .support import envelope, material


def boxes():
    """Candidate free boxes. Ignore scene transforms and unrelated shape types."""
    scene = WORK / "assets/F501_MuJoCo/scene.xml"
    world = ET.parse(scene).find("worldbody")
    for b in world.findall("body"):
        if b.find("freejoint") is None or len(b.findall("body")):
            continue
        geoms = [g for g in b.findall("geom") if g.get("contype") != "0"]
        if len(geoms) != 1 or geoms[0].get("type") != "box":
            continue
        size = np.fromstring(geoms[0].get("size", ""), sep=" ")
        if len(size) == 3:
            yield b.attrib["name"], 2 * size


def blocks(verbs, word):
    v = verbs == word
    indices = np.flatnonzero(np.diff(np.r_[0, v, 0]))
    return [(int(a), int(b - 1)) for a, b in indices.reshape(-1, 2)]


def signal(c):
    """Recognize two separated, supported carries with a change in span."""
    v = c["verbs"]
    grips = blocks(v, "grasp")
    if len(grips) != 2:
        return None
    (x, y), (u, w) = grips
    if y >= u - 3 or w >= len(v) - 10:
        return None
    pause = np.flatnonzero(
        np.isin(v, ["pause", "release"])
        & (np.arange(len(v)) > y)
        & (np.arange(len(v)) < u)
    )
    if not len(pause):
        return None
    mid = int(pause[0])
    if not (
        np.isin(v[y:mid], ["lift", "carry", "move"]).any()
        and np.isin(v[y:mid], ["place", "lower"]).any()
        and np.isin(v[w:], ["place", "lower"]).any()
    ):
        return None
    tip = c["hand21_world_m"]
    pad = (tip[:, :, 4] + tip[:, :, [8, 12, 16]].mean(2)) / 2
    valid = c["ik_valid"].all(1) & (c["edges"].max(1) > 0).all(1)
    line = pad[:, 1] - pad[:, 0]
    sep = np.linalg.norm(line[:, :2], axis=1)
    active = [
        np.flatnonzero(valid & (np.arange(len(v)) > a) & (np.arange(len(v)) < b))
        for a, b in [(y, mid), (w, len(v))]
    ]
    if min(map(len, active)) < 8:
        return None
    widths = [float(np.median(sep[t])) for t in active]
    if min(widths) <= 0.04 or widths[0] < 1.15 * widths[1]:
        return None
    return widths, grips, mid, pad, line, valid


def expand(names, c, target, contact, fits):
    if len(fits) != 2 or fits[1].get("passiveCompanion") != 0:
        return target, fits
    observed = signal(c)
    if observed is None:
        return target, fits
    widths, grips, mid, pad, line, valid = observed
    size = c["extent"][0]
    larger = [
        (name, e)
        for name, e in boxes()
        if name not in names
        and np.linalg.norm(e[:2]) > np.linalg.norm(size[:2])
        and min(e[:2]) > min(size[:2])
        and max(e[:2]) < 2.0 * max(size[:2])
    ]
    larger.sort(key=lambda pair: np.prod(pair[1][:2]), reverse=True)
    if not larger:
        return target, fits
    ratio = widths[0] / widths[1]
    error = [abs(np.log((min(e[:2]) / min(size[:2])) / ratio)) for _, e in larger]
    j = int(np.argmin(error))
    if error[j] > 0.18:
        return target, fits
    extra = larger[j:]
    k = len(extra)
    n = len(target)
    t = np.arange(n)
    (x, y), (u, w) = grips
    load = contact["on"].any(1)
    first = np.flatnonzero(load & (t >= x) & (t < mid))
    second = np.flatnonzero(load & (t >= u))
    if not len(first) or not len(second):
        return target, fits
    a0 = max(y, min(int(first[0]), y + 8))
    b0 = min(int(first[-1]), mid - 10)
    a1 = max(u + 3, min(w - 4, int(second[0]) + 4))
    b1 = min(int(second[-1]), n - 12)
    if min(b0 - a0, b1 - a1) < 15:
        return target, fits
    phases = dict(
        firstGrasp=[x, a0],
        firstTransport=[a0 + 1, b0 - 5],
        firstSettle=[b0 - 4, b0 + 2],
        firstRelease=[b0 + 3, mid - 1],
        transferHands=[mid, u - 1],
        secondGrasp=[u, w],
        secondLift=[w + 1, w + 6],
        secondTransport=[w + 7, b1 - 6],
        secondPlace=[b1 - 5, b1 + 2],
        secondRelease=[b1 + 3, n - 1],
    )
    c["phases"] = phases
    c["payloads"] = np.zeros((k + 2, k + 2), bool)
    c["payloads"][0, :] = True
    c["payloads"][k, k:] = True
    c["extent"] = np.vstack([e for _, e in extra] + [c["extent"]])
    c["center"] = np.vstack([np.zeros((k, 3)), c["center"]])
    names[:0] = [n for n, _ in extra]
    # Preserve the measured unexpanded edges separately. The following
    # association is an explicit hypothesis about the load-bearing root.
    c["source_edges"] = c["edges"]
    edges = np.zeros((n, k + 2, 2))
    edges[:mid, 0] = c["source_edges"][:mid, 0]
    edges[mid:, k] = c["source_edges"][mid:, 0]
    c["edges"] = edges
    result = np.empty((n, k + 2, 7))
    rows = [dict(passiveCompanion=0) for _ in range(k)] + fits
    rows[-1]["passiveCompanion"] = k
    for i, a, b in ((0, a0, b0), (k, a1, b1)):
        rows[i] = dict(
            feature="stack_stage",
            first=a,
            last=b,
            twoHand=True,
            restingAtStart=True,
            placementEvidence=True,
            measuredWidthsM=widths,
            shapeRatioResidual=float(error[j]),
            heightInferred=True,
        )
    center = pad.mean(1)
    # Smooth within the original source clock, without treating missing
    # observations as contact or borrowing frames from another recording.
    center = np.stack([np.interp(t, t[valid], p) for p in center[valid].T], axis=1)
    angle = np.unwrap(np.arctan2(line[valid, 1], line[valid, 0]))
    angle = np.interp(t, t[valid], angle)

    def fit(a, b, sigma):
        j = t.clip(a, b)
        p = gaussian_filter1d(center[j], sigma, axis=0, mode="nearest")[j]
        turn = gaussian_filter1d(angle[j], sigma + 2, mode="nearest")[j]
        return p, turn

    p0, yaw0 = fit(a0, b0, 5.0)
    p1, yaw1 = fit(a1, b1, 4.5)
    horizontal = (p0[-1, :2] + p1[0, :2]) / 2
    p0[:, :2] += horizontal - p0[-1, :2]
    p1[:, :2] += horizontal - p1[0, :2]
    heights = c["extent"][:, 2]
    bottom = heights[0] / 2
    # Grasping the sides of a deep load is usually above its mass center.
    h0 = max(0.0, bottom - 0.035)
    p0[:, 2] -= h0
    foot = heights[:k].sum() + heights[k] / 2
    table = float(
        np.median([p0[-1, 2] - bottom, p1[0, 2] - foot, p1[-1, 2] - heights[k] / 2])
    )
    p0[:, 2] += ramp((t - a0) / (b0 - a0)) * (table + bottom - p0[-1, 2])
    p1[:, 2] += table + foot - p1[0, 2]
    p1[:, 2] += ramp((t - a1) / (b1 - a1)) * (table + heights[k] / 2 - p1[-1, 2])
    initial = p0[0, 2] - bottom
    r0 = np.linalg.norm(c["extent"][0, :2]) / 2 + 0.015
    r1 = r0 + np.linalg.norm(horizontal - p1[-1, :2]) / 2
    desk = (horizontal + p1[-1, :2]) / 2
    c["planes"] = [(np.r_[p0[0, :2], initial], r0), (np.r_[desk, table], r1)]
    near = np.linalg.norm(p0[:, :2] - desk, axis=1) < r0 + r1
    floor = np.where(near, table, initial)
    p0[:, 2] += envelope(np.maximum(0.0, floor + bottom - p0[:, 2]), 4)
    p0[:, 2] = np.maximum(p0[:, 2], floor + bottom)
    p1[:, 2] = np.maximum(p1[:, 2], table + heights[k] / 2)
    p1[t <= a1] = p0[t <= a1] + np.array([0.0, 0.0, foot - bottom])
    yaw1[t <= a1] = yaw0[t <= a1] + (yaw1[a1] - yaw0[a1])
    for i in range(k + 2):
        origin, yaw = (p0, yaw0) if i < k else (p1, yaw1)
        result[:, i, :3] = origin
        if i < k:
            result[:, i, 2] += heights[:i].sum() + heights[i] / 2 - bottom
        elif i > k:
            result[:, i, 2] += (
                (heights[i] + heights[k]) / 2 + c["center"][k, 2] - c["center"][i, 2]
            )
        result[:, i, 3:] = np.roll(
            Rotation.from_euler("z", yaw[:, None]).as_quat(), 1, axis=1
        )
    return result, rows


def support(m, c, target, fits):
    if "phases" not in c:
        return None
    _, q, ids, _ = material(m)
    # Seat the cover by lowering it to actual mesh contact.
    lower, upper = len(fits) - 2, len(fits) - 1
    d = mj.MjData(m)
    d.qpos[q] = target[0]
    lo, hi = 0.0, float(c["extent"][lower, 2] + c["extent"][upper, 2])
    for _ in range(24):
        z = (lo + hi) / 2
        d.qpos[q[upper, 2]] = target[0, lower, 2] + z
        mj.mj_fwdPosition(m, d)
        colliding = any(
            upper in ids[row.geom] and lower in ids[row.geom] and row.dist <= 0.0
            for row in d.contact
        )
        if colliding:
            lo = z
        else:
            hi = z
    require(0.0 < lo < hi, "No compatible cap")
    target[:, upper, 2] = target[:, lower, 2] + hi + 0.000005
    fits[upper]["spacing"] = hi + 0.000005
    return c["planes"]
