"""Build a scene from capture measurements, with no task or clip dispatch.

The estimator receives anonymous geometry, image cues, hand observations and
interaction edges. The loader and the MJCF exporter own the mapping to assets.
All target poses and static support hypotheses are fixed before any rollout.
"""

import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation

from . import cyberhand as native
from . import fused
from .aim import aim
from .carry import carry, transfer_tilt
from .common import DT, STRIDE, quat, rays, read, require, sha
from .events import detect_events
from .interaction import assembly, press_feature, transport_phase
from .objects import append_object, fmt
from .paths import INPUTS as WORK
from .rails import supported_motion
from .rim import register as rim_support
from .stack import support
from .support import fit_support

SIDES = ("left", "right")


def activity(load, age):
    """Detect glove edges on the full exposure clock, including window seams."""
    valid = np.isfinite(load) & ((age >= 0) & (age <= 50)).all(axis=2)
    transitions = np.zeros(load.shape, np.int8)
    for h in range(2):
        found, _, _ = detect_events(load[:, h], valid[:, h])
        for e in found:
            transitions[e["frame"], h] = 1 if e["transition"] == "rise" else -1
    return transitions, valid & (load >= 0.03)


def read_window(raw, row):
    # Only the I/O layer sees the recording identifier.
    key = row["track"]
    first, end = int(row["source_first"]), int(row["source_end_exclusive"])
    names = row["objects"].split()
    ready = read(raw / "ready.json")
    require(ready["inputs"] == sha(raw / "inputs.json"), "Changed source ledger")
    archive = raw / "hands" / (key + ".npz")
    require(
        sha(archive) == next(x["sha256"] for x in ready["hands"] if x["track"] == key),
        "Different IK export",
    )
    with np.load(archive, allow_pickle=False) as z:
        c = dict(z)
    c["motion_reference"] = read(raw / "inputs.json").get("motionReference", "optical")
    paired = c["motion_reference"] == "fused"
    source = (
        raw / "footing/paired.npz" if paired else WORK / "derived/optical/hands.npz"
    )
    if paired:
        require(sha(source) == ready["body"]["paired.npz"], "Changed paired estimate")
    with np.load(source, allow_pickle=False) as z:
        for k in ("hand21_world_m", "cam", "valid", "exact", "timestamps_ns"):
            c[k] = z[k][first:end].copy()
        c["lens"] = z["lens"]
    with np.load(
        fused.SENSORS if paired else WORK / "derived/glove/data.npz", allow_pickle=False
    ) as z:
        for k in ("glove", "relative_load", "ageMs", "exposure_ns"):
            c[k] = z[k][first:end].copy()
        transitions, sustained = activity(z["relative_load"], z["ageMs"])
        c["changes"] = transitions[first:end].copy()
        c["sustained"] = sustained[first:end].copy()
    mask = WORK / "masks" / key
    frames = read(mask / "semantic.json")["frames"]
    with np.load(mask / "observations.npz", allow_pickle=False) as z:
        for k in ("source_frame", "observed", "confidence", "center_960x600", "active"):
            c[k] = z[k]
        require(names == z["object_names"].tolist(), "Different mask instances")
    with np.load(
        WORK / "derived/stereo" / key / "observations.npz", allow_pickle=False
    ) as stereo:
        require(names == stereo["object_names"].tolist(), "Different stereo instances")
        c["stereo"] = triangulate(c["cam"], first, stereo)
    require(
        np.array_equal(c["source_frame"], np.arange(first, end))
        and np.array_equal(c["timestamps_ns"], c["exposure_ns"])
        and np.array_equal(c["ik_valid"], c["valid"] & c["exact"][:, None])
        and [f["source_frame"] for f in frames] == list(range(first, end)),
        "Clock mismatch",
    )
    facts = read(WORK / "derived/geometry/geometry.json")["objects"]
    c.update(
        n=end - first,
        first=first,
        dt=DT,
        digit_fit=True,
        event_objects=True,
        extent=np.array([facts[name]["extent"] for name in names]),
        center=np.array([facts[name]["center"] for name in names]),
        edges=edges(frames, names),
        verbs=np.array([f["verb"] for f in frames]),
    )
    return names, c


def edges(frames, names):
    """Resolve a hand only when an annotated edge has one unambiguous object."""
    weights = np.zeros((len(frames), len(names), 2))
    for t, frame in enumerate(frames):
        for h, side in enumerate(SIDES):
            action = frame[side + "_action_id"]
            if not action:
                continue
            for edge in frame["edges"]:
                if edge["u"] != side[0].upper() or edge["hand"] != action:
                    continue
                matches = [
                    k
                    for k, name in enumerate(names)
                    if edge["v"] in frame["objects"][name]["semantic_candidates"]
                ]
                if len(matches) == 1:
                    k = matches[0]
                    weight = {"observed": 1.0, "proxy": 0.5}.get(edge["state"], 0.0)
                    weights[t, k, h] = max(weights[t, k, h], weight)
    return weights


def triangulate(cam, first, stereo):
    """Triangulate retained matches in the original fisheye camera frames."""
    mask = stereo["homography_inlier"].astype(bool)
    xy = stereo["xy_pair"][mask]
    t = stereo["source_frame"][stereo["sample_index"][mask]] - first
    require(np.all((t >= 0) & (t < len(cam))), "Stereo frame outside source interval")
    k = stereo["object_index"][mask]
    cameras = read(WORK / "capture/camera_params.json")["cameras"][:2]
    rays3 = []
    positions = []
    for i, cal in enumerate(cameras):
        intr = cal["intrinsic"]
        lens = np.r_[np.asarray(intr["intrinsics"]) / 2, intr["distortion_coeffs"]]
        extr = np.asarray(cal["extrinsic"]["T_self_ref_flat"]).reshape(4, 4)
        world = cam[t] @ np.linalg.inv(extr)
        rays3.append(rays(xy[:, i], world, lens))
        positions.append(world[:, :3, 3])
    u, v = rays3
    origin, other = positions
    cross = np.cross(u, v)
    denom = np.maximum(np.sum(cross**2, axis=1), 1e-15)
    offset = other - origin
    a = np.sum(np.cross(offset, v) * cross, axis=1) / denom
    b = np.sum(np.cross(offset, u) * cross, axis=1) / denom
    p, q = origin + a[:, None] * u, other + b[:, None] * v
    keep = (a > 0) & (b > 0) & (denom > 1e-5) & (np.linalg.norm(p - q, axis=1) < 0.01)
    return t[keep], k[keep], ((p + q) * 0.5)[keep]


def smooth(a, sigma=2):
    return gaussian_filter1d(np.asarray(a, float), sigma, axis=0, mode="nearest")


def evidence(c):
    available = (
        np.isfinite(c["relative_load"])
        & (c["ageMs"] >= 0).all(2)
        & (c["ageMs"] <= 50).all(2)
    )
    owner = c["edges"].max(1) > 0
    used = available & owner
    target = np.zeros_like(c["relative_load"], dtype=float)
    denom = np.zeros(2)
    for h in range(2):
        values = c["relative_load"][used[:, h], h]
        p95 = float(np.percentile(values, 95)) if len(values) >= 4 else 0.0
        denom[h] = p95
        if p95 < 1e-5:
            used[:, h] = False
            continue
        target[available[:, h], h] = np.clip(
            c["relative_load"][available[:, h], h] / p95, 0, 1
        )
    return dict(
        target=target,
        denom=denom,
        mask=used,
        valid=available,
        on=used & c["ik_valid"] & (target >= 0.20),
    )


def image_offset(c, k, center, rotation, valid):
    """Estimate one local offset robustly, so a mask jump cannot shift a single frame."""
    uv = c["center_960x600"][:, k]
    use = valid & c["observed"][:, k] & np.isfinite(uv).all(1)
    use &= np.arange(len(uv)) % 5 != 2
    length = np.linalg.norm(c["extent"][k]) / 2
    t = np.flatnonzero(use)
    directions = rays(uv[t], c["cam"][t], c["lens"])
    delta = center[t] - c["cam"][t, :3, 3]
    corrections = directions * (directions * delta).sum(1, keepdims=True) - delta
    good = np.linalg.norm(corrections, axis=1) < length
    shifts = []
    if good.any():
        shifts.append(
            np.median(rotation[t[good]].inv().apply(corrections[good]), axis=0)
        )
    frames, objects, points = c["stereo"]
    keep = (objects == k) & use[frames]
    residual = points[keep] - center[frames[keep]]
    near = np.linalg.norm(residual, axis=1) < length
    if near.sum() >= 3:
        offsets = rotation[frames[keep][near]].inv().apply(residual[near])
        shifts.append(np.median(offsets, axis=0))
    # The visible surface, hand and object centre differ. Anchor on the hand.
    return (
        np.sum(shifts, axis=0) / (len(shifts) + 1) if shifts else np.zeros(3),
        int(good.sum()),
        int(near.sum()),
    )


def path(c, k, evidence, owners):
    """Integrate hand displacements instead of jumping between hand positions."""
    n = c["n"]
    hands = c["hand21_world_m"]
    center = (hands[:, :, 4] + hands[:, :, [8, 12, 16]].mean(2)) / 2
    valid = c["ik_valid"]
    trust = owners * (1 + evidence["target"]) * valid
    weight = smooth(trust) * valid
    known = (trust > 0).any(1)
    require(known.any(), "No observed hand associated with object")
    active = np.flatnonzero((owners * evidence["on"]).any(1))
    if len(active) < 3:
        active = np.flatnonzero(known)
    a, b = int(active[0]), int(active[-1])
    release = np.isin(
        c["verbs"],
        ["release", "place", "replace", "lower", "cover", "steady", "loosen"],
    )
    moving = transport_phase(c["verbs"])
    # Select a shared, well-observed attachment frame. No keyframe table.
    pair = known & (trust > 0).all(1)
    shared = pair.sum() >= max(3, 0.25 * known.sum())
    score = trust.sum(-1)
    anchor = int(np.argmax(np.where(pair if shared else known, smooth(score), -1)))
    a, b = min(a, anchor), max(b, anchor)
    ext = c["extent"][k]
    if shared and moving.any() and c.get("motion_reference") == "fused":
        # A shared body fit constrains both wrist roots. When one hand is
        # still reaching, that change in span is not object motion. Independent
        # optical hands keep the original first-load estimate.
        together = np.flatnonzero(((owners > 0) & evidence["on"]).all(1))
        if (
            len(together)
            and a < together[0] <= min(anchor, moving.argmax())
            and valid[a].all()
        ):
            joint = int(together[0])
            baseline = hands[[a, joint], 1, 0] - hands[[a, joint], 0, 0]
            if np.linalg.norm(baseline[1] - baseline[0]) > 0.5 * max(ext[:2]):
                a = joint
    w = np.minimum(weight[:-1], weight[1:])
    delta = np.diff(center, axis=0)
    step = (np.nan_to_num(delta) * w[..., None]).sum(1) / np.maximum(
        w.sum(1, keepdims=True), 1e-12
    )
    trace = np.vstack((np.zeros(3), step.cumsum(0)))
    if shared:
        origin = center[anchor].mean(0)
        line = center[:, 1] - center[:, 0]
        origin[2] -= min(ext[2] / 3, np.linalg.norm(line[anchor]) / 2)
        line_valid = pair
    else:
        h = int(np.argmax(trust[anchor]))
        origin = center[anchor, h].copy()
        line = hands[:, h, 4] - hands[:, h, [8, 12, 16]].mean(1)
        line_valid = valid[:, h]
    # Use the direction of hand opposition and the object's native dimensions.
    ix = np.flatnonzero(line_valid & (np.linalg.norm(line[:, :2], axis=1) > 1e-4))
    if len(ix):
        angle = np.unwrap(np.arctan2(line[ix, 1], line[ix, 0]), period=np.pi)
        angle = np.interp(np.arange(n), ix, angle)
        if ext[0] > ext[1]:
            angle -= np.pi / 2
    else:
        angle = np.zeros(n)
    if not shared:
        # Preserve rotations from the same physical palm across a change of owner.
        hand_axis = hands[:, :, 5] - hands[:, :, 17]
        heading = np.arctan2(hand_axis[..., 1], hand_axis[..., 0])
        diff = np.angle(np.exp(1j * np.diff(heading, axis=0)))
        step = (np.nan_to_num(diff) * w).sum(1) / np.maximum(w.sum(1), 1e-12)
        spin = np.r_[0, step.cumsum()]
        angle = angle[anchor] + spin - spin[anchor]
    if not moving.any():
        trace[:] = 0
        angle[:] = angle[anchor]
    ix = np.clip(np.arange(n), a, b)
    midpoint = origin + smooth(trace)[ix] - smooth(trace)[anchor]
    rotation = Rotation.from_euler("z", smooth(angle, 4)[ix, None])
    off, masks, pairs = image_offset(c, k, midpoint, rotation, known)
    midpoint += rotation.apply(off)
    pose = np.c_[
        midpoint - rotation.apply(c["center"][k]),
        quat(rotation),
    ]
    place = bool(release[int(n / 2) :].any())
    return pose, dict(
        first=a,
        last=b,
        anchor=anchor,
        twoHand=bool(shared),
        placementEvidence=place,
        maskFrames=masks,
        stereoPoints=pairs,
        offset=off.tolist(),
    )


def estimate(c):
    contact = evidence(c)
    owners = c["edges"]
    totals = owners.sum((0, 2))
    require(totals.max() > 0, "No semantic hand interaction")
    base = int(totals.argmax())
    target = np.empty((c["n"], len(totals), 7))
    fits = [None] * len(totals)
    for k in np.argsort(-totals):
        # A lid-like unhandled part can share a rigid pose hypothesis in the
        # observations. Both parts are separate free bodies in the simulation.
        footprint = c["extent"][k, :2] / c["extent"][base, :2]
        aligned = np.all(np.abs(np.log(footprint)) < 0.2)
        if k != base and aligned and totals[k] < 0.15 * totals[base]:
            target[:, k] = target[:, base]
            target[:, k, 2] += (
                c["center"][base, 2]
                - c["center"][k, 2]
                + (c["extent"][base, 2] + c["extent"][k, 2]) / 2
            )
            fits[k] = dict(passiveCompanion=base)
        else:
            target[:, k], fits[k] = path(c, k, contact, owners[:, k])
    require(np.isfinite(target).all(), "Nonfinite object estimate")
    return target, contact, fits


def scene(folder, names, c, target, fits):
    root = ET.Element("mujoco", model="observed")
    ET.SubElement(root, "compiler", angle="radian", autolimits="true")
    ET.SubElement(
        root,
        "option",
        timestep=str(DT / STRIDE),
        integrator="implicitfast",
        cone="elliptic",
        impratio="100",
        jacobian="sparse",
        iterations="35",
        tolerance="1e-9",
    )
    ET.SubElement(root, "asset")
    world = ET.SubElement(root, "worldbody")
    for k, name in enumerate(names):
        append_object(
            root,
            name,
            folder,
            dynamic=True,
            pose_xyzw=target[0, k, [0, 1, 2, 4, 5, 6, 3]].tolist(),
        )
    # Fit support from collision geometry before adding hands or running dynamics.
    file = folder / "scene.xml"
    file.write_text(ET.tostring(root, encoding="unicode"))
    geometry = mj.MjModel.from_xml_path(str(file))
    pressed = press_feature(root, geometry, c, target, fits)
    if pressed:
        file.write_text(ET.tostring(root, encoding="unicode"))
        geometry = mj.MjModel.from_xml_path(str(file))
    seating = assembly(geometry, c, target, fits)
    planes = (
        seating
        or support(geometry, c, target, fits)
        or supported_motion(geometry, c, target, fits)
        or carry(geometry, c, target, fits)
        or fit_support(geometry, c, target, fits)
    )
    transfer_tilt(geometry, c, target, fits, planes)
    rim_support(geometry, c, target, fits, planes)
    aim(geometry, c, target, fits, planes)
    for k, name in enumerate(names):
        item = world.find(f"./body[@name='{name}']")
        item.set("pos", fmt(target[0, k, :3]))
        item.set("quat", fmt(target[0, k, 3:]))
    for j, (p, radius) in enumerate(planes):
        ET.SubElement(
            world,
            "geom",
            name="v10_observed_worktable" if seating else f"support_{j}",
            type="cylinder",
            pos=fmt(p - [0, 0, 0.01505]),
            size=fmt([radius, 0.015]),
            contype="2",
            conaffinity="5",
            friction=".85 .003 .0001",
            solref=".004 1",
            rgba=".42 .46 .38 1",
        )
    ET.SubElement(
        world,
        "geom",
        name="floor",
        type="plane",
        pos=fmt([0, 0, min(0, float(target[..., 2].min()) - 0.5)]),
        size="4 4 .1",
        contype="2",
        conaffinity="5",
        friction=".85 .003 .0001",
        solref=".004 1",
    )
    native.assemble(root, folder)
    ET.indent(root)
    file = folder / "scene.xml"
    file.write_text(ET.tostring(root, encoding="unicode"))
    model = mj.MjModel.from_xml_path(str(file))
    require(
        model.neq == model.nmocap == model.ntendon == 0,
        "Non-passive model",
    )
    native.validate_layout(model)
    return model
