"""In-memory motion-consistency screening, separate from physical acceptance.

All thresholds are deliberately broad modeling assumptions, not measured human
accuracy or force calibration. Missing observations stay unknown. No artifact,
recording, historical trajectory or external model is loaded by this module.
"""

import mujoco as mj
import numpy as np

from .cyberhand import validate_layout

SCHEMA = "f501_motion_screen_v1"

THRESHOLDS = dict(
    minimumObservedFrames=5,
    firstRootDeg=105.0,
    medianRootDeg=55.0,
    p90RootDeg=90.0,
    opposedRootDeg=95.0,
    opposedFraction=0.10,
    firstWristMm=150.0,
    medianWristMm=85.0,
    p90WristMm=150.0,
    medianJointDeg=35.0,
    p90JointDeg=60.0,
    medianLocalTipMm=45.0,
    p90LocalTipMm=75.0,
    medianBendDeg=40.0,
    minimumApproachMm=25.0,
    approachOpposedDeg=110.0,
    minimumApproachWindows=3,
    minimumApproachTravelRatio=0.15,
    contactThresholdN=0.05,
    minimumGloveCoverage=0.80,
    minimumGloveOnFrames=5,
    minimumGloveOffFrames=5,
    minimumContactF1=0.20,
    minimumContactRecall=0.25,
    maximumEdgeLagSeconds=0.40,
    shapeSampleLimit=240,
)


def _matrix(q):
    q = np.asarray(q, float)
    norm = np.linalg.norm(q, axis=-1, keepdims=True)
    if np.any(norm < 1e-10) or not np.isfinite(q).all():
        raise ValueError("Invalid native WXYZ quaternion")
    w, x, y, z = np.moveaxis(q / norm, -1, 0)
    return np.stack(
        (
            1 - 2 * (y * y + z * z),
            2 * (x * y - w * z),
            2 * (x * z + w * y),
            2 * (x * y + w * z),
            1 - 2 * (x * x + z * z),
            2 * (y * z - w * x),
            2 * (x * z - w * y),
            2 * (y * z + w * x),
            1 - 2 * (x * x + y * y),
        ),
        axis=-1,
    ).reshape(q.shape[:-1] + (3, 3))


def _stats(a):
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    return (
        (float(np.median(a)), float(np.percentile(a, 90))) if len(a) else (None, None)
    )


def _angles(a, b):
    scale = np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1)
    return np.degrees(
        np.arccos(np.clip(np.sum(a * b, axis=-1) / np.maximum(scale, 1e-12), -1, 1))
    )


def _approach(source, actual, valid, glove, dt):
    out = dict(
        status="unknown",
        reason="No observed pre-contact reach",
        windows=0,
        medianDirectionDeg=None,
        sourceTravelMm=None,
        travelRatio=None,
    )
    on = np.flatnonzero(valid & glove)
    if not len(on) or on[0] < 5:
        return out
    end = int(on[0])
    begin = max(0, end - max(6, int(round(0.8 / dt))))
    span = np.arange(begin, end + 1)
    span = span[valid[span]]
    if len(span) < 6:
        return out
    # Never join source gaps; each finite-window direction needs every sample.
    lag = max(2, int(round(0.16 / dt)))
    starts = np.arange(begin, max(begin, end - lag + 1))
    starts = np.array([i for i in starts if valid[i : i + lag + 1].all()], int)
    if not len(starts):
        return out
    ds = source[starts + lag] - source[starts]
    da = actual[starts + lag] - actual[starts]
    moving = np.linalg.norm(ds, axis=-1) >= 0.008
    ds, da = ds[moving], da[moving]
    out["windows"] = int(len(ds))
    excursion = float(np.linalg.norm(source[span[-1]] - source[span[0]]) * 1000)
    out["sourceTravelMm"] = excursion
    if (
        len(ds) < THRESHOLDS["minimumApproachWindows"]
        or excursion < THRESHOLDS["minimumApproachMm"]
    ):
        out["reason"] = "Insufficient reliable source reach excursion"
        return out
    ratio = float(
        np.linalg.norm(da, axis=-1).sum()
        / max(1e-12, np.linalg.norm(ds, axis=-1).sum())
    )
    good = np.linalg.norm(da, axis=-1) >= 0.002
    angle = float(np.median(_angles(ds[good], da[good]))) if good.any() else None
    out.update(
        status="measured", reason="", medianDirectionDeg=angle, travelRatio=ratio
    )
    return out


def _contact(on, valid, observed, known, force, dt):
    sim = force >= THRESHOLDS["contactThresholdN"]
    positive = observed & valid & on
    recall = float(sim[positive].mean()) if positive.any() else None
    out = dict(
        status="unknown",
        reason="No explicit glove-validity mask",
        observedOnFrames=int(positive.sum()),
        observedOffFrames=None,
        knownCoverage=None,
        contactRecall=recall,
        contactF1=None,
        sourceRiseCount=None,
        sourceFallCount=None,
        medianEdgeLagSeconds=None,
        unmatchedEdges=None,
        aligned=None,
    )
    if known is None:
        return out
    use = valid & known
    coverage = float(use.sum() / max(1, valid.sum()))
    off = use & ~on
    positive = use & on
    out.update(
        knownCoverage=coverage,
        observedOnFrames=int(positive.sum()),
        observedOffFrames=int(off.sum()),
    )
    if positive.any():
        out["contactRecall"] = float(sim[positive].mean())
    if not use.any():
        out["reason"] = "No reliable glove/source overlap"
        return out
    tp, fp, fn = (
        int((use & on & sim).sum()),
        int((off & sim).sum()),
        int((positive & ~sim).sum()),
    )
    out["contactF1"] = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    pair = use[1:] & use[:-1]
    rise = np.flatnonzero(pair & ~on[:-1] & on[1:]) + 1
    fall = np.flatnonzero(pair & on[:-1] & ~on[1:]) + 1
    out.update(sourceRiseCount=int(len(rise)), sourceFallCount=int(len(fall)))
    if (
        coverage < THRESHOLDS["minimumGloveCoverage"]
        or positive.sum() < THRESHOLDS["minimumGloveOnFrames"]
        or off.sum() < THRESHOLDS["minimumGloveOffFrames"]
        or not len(rise)
        or not len(fall)
    ):
        out["reason"] = "Insufficient reliable on/off coverage or both transition types"
        return out
    sr = np.flatnonzero(pair & ~sim[:-1] & sim[1:]) + 1
    sf = np.flatnonzero(pair & sim[:-1] & ~sim[1:]) + 1
    lags, unmatched = [], 0
    # One-to-one same-polarity edges; one simulated edge cannot explain
    # multiple source contacts. This is a broad timing cue, not force truth.
    for target, prediction in ((rise, sr), (fall, sf)):
        candidates = list(map(int, prediction))
        for event in target:
            if not candidates:
                unmatched += 1
                continue
            j = int(np.argmin(abs(np.asarray(candidates) - event)))
            lags.append(abs(candidates.pop(j) - int(event)) * dt)
    lag = float(np.median(lags)) if lags else None
    aligned = bool(
        not unmatched and lag is not None and lag <= THRESHOLDS["maximumEdgeLagSeconds"]
    )
    out.update(
        status="measured",
        reason="",
        medianEdgeLagSeconds=lag,
        unmatchedEdges=unmatched,
        aligned=aligned,
    )
    return out


def _layout(m):
    roots, qa, sites, chains = [], [], [], []
    validate_layout(m)
    for h, side in enumerate(("left", "right")):
        roots.append(int(m.joint(side + "_base_free").qposadr[0]))
        ids = np.asarray(m.actuator_trnid[21 * h : 21 * (h + 1), 0], int)
        if any(not m.joint(int(i)).name.startswith(side + "_") for i in ids):
            raise ValueError("Expected left/right actuator order")
        qa.append(m.jnt_qposadr[ids])
        sites.append([int(m.site(f"{side}_finger{f}_tip").id) for f in range(1, 6)])
        chains.append(
            [
                [
                    int(m.body(f"{side}_finger{f}_link{k}").id)
                    for k in range(1, 6 if f == 1 else 5)
                ]
                for f in range(1, 6)
            ]
        )
    return np.array(roots), np.array(qa), np.array(sites), chains


def measure(m, c, ref, cmd, result):
    """Screen same-clock predictions using original exact F501 IK observations.

    Invalid structure raises ValueError. ``passed=False,status=unknown`` differs
    from ``status=fail``. Optional ref.glove_valid[N,2] explicitly authorizes
    on/off/F1 timing checks; without it, only known glove-on recall is reported.
    Predictions must contain one qpos and digit_mean row per original frame.
    No held/recovered plan clock is silently remapped to capture time.
    """
    valid = np.asarray(ref["valid"])
    target = np.asarray(ref["wrist"], float)
    qtarget = np.asarray(ref["q"], float)
    n = len(valid)
    stride = int(cmd["stride"])
    qpos = np.asarray(result["qpos"], float)
    digit = np.asarray(result["digit_mean"], float)
    if (
        n < 1
        or valid.dtype.kind != "b"
        or valid.shape != (n, 2)
        or target.shape != (n, 2, 7)
        or qtarget.shape != (n, 2, 21)
        or qpos.shape != (n, m.nq)
        or stride < 1
        or np.shape(cmd["wrist"]) != (n * stride, 2, 7)
        or digit.shape != (n, 2, 6)
        or not np.isfinite(qpos).all()
        or not np.isfinite(digit).all()
        or (digit < -1e-10).any()
    ):
        raise ValueError("Mismatched or nonfinite prediction/source clock")
    if not np.isfinite(target[valid]).all() or not np.isfinite(qtarget[valid]).all():
        raise ValueError("Nonfinite valid original observation")
    dt = float(c.get("dt", m.opt.timestep * stride))
    if not np.isfinite(dt) or dt <= 0:
        raise ValueError("Invalid frame clock")
    roots, qa, sites, chains = _layout(m)
    actual = np.stack([qpos[:, a : a + 7] for a in roots], axis=1)
    R = _matrix(actual[..., 3:])
    root = np.full((n, 2), np.nan)
    wrist = np.full((n, 2), np.nan)
    joint = np.full((n, 2), np.nan)
    for h in (0, 1):
        use = valid[:, h]
        if use.any():
            a, b = actual[use, h, 3:], target[use, h, 3:]
            dot = abs(
                np.sum(a * b, axis=-1)
                / (np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1))
            )
            root[use, h] = np.degrees(2 * np.arccos(np.clip(dot, 0, 1)))
            wrist[use, h] = 1000 * np.linalg.norm(
                actual[use, h, :3] - target[use, h, :3], axis=-1
            )
            joint[use, h] = np.degrees(abs(qpos[use][:, qa[h]] - qtarget[use, h])).mean(
                -1
            )
    shape = np.full((n, 2), np.nan)
    bend = np.full((n, 2), np.nan)
    source_tips = ref.get("local_tips")
    source_bones = ref.get("bone_directions")
    bone_valid = ref.get("bone_valid")
    samples = np.zeros((n, 2), bool)
    for h in (0, 1):
        ix = np.flatnonzero(valid[:, h])
        if len(ix):
            samples[
                ix[
                    np.unique(
                        np.linspace(
                            0, len(ix) - 1, min(len(ix), THRESHOLDS["shapeSampleLimit"])
                        ).astype(int)
                    )
                ],
                h,
            ] = True
    if source_tips is not None:
        source_tips = np.asarray(source_tips, float)
        if source_tips.shape != (n, 2, 5, 3):
            raise ValueError("Invalid source local-tip shape")
        d = mj.MjData(m)
        for frame in np.flatnonzero(samples.any(1)):
            d.qpos[:] = qpos[frame]
            mj.mj_kinematics(m, d)
            for h in np.flatnonzero(samples[frame]):
                bodies = m.site_bodyid[sites[h]]
                tips = d.xpos[bodies] + np.einsum(
                    "fij,fj->fi", d.xmat[bodies].reshape(-1, 3, 3), m.site_pos[sites[h]]
                )
                local = (tips - actual[frame, h, :3]) @ R[frame, h]
                source = source_tips[frame, h]
                if np.isfinite(source).all():
                    shape[frame, h] = (
                        1000 * np.linalg.norm(local - source, axis=-1).mean()
                    )
                if source_bones is not None and bone_valid is not None:
                    offset = 0
                    errors = []
                    for f, chain in enumerate(chains[h]):
                        pts = np.vstack([d.xpos[chain], tips[f]])
                        vec = np.diff(pts, axis=0)
                        length = np.linalg.norm(vec, axis=1)
                        cur = (vec / np.maximum(1e-12, length[:, None])) @ R[frame, h]
                        count = len(cur)
                        src = np.asarray(source_bones)[
                            frame, h, offset : offset + count
                        ]
                        ok = np.asarray(bone_valid)[
                            frame, h, offset : offset + count
                        ] & (length > 1e-8)
                        pairs = (
                            ok[1:]
                            & ok[:-1]
                            & np.isfinite(src[1:]).all(1)
                            & np.isfinite(src[:-1]).all(1)
                        )
                        if pairs.any():
                            errors.extend(
                                abs(
                                    _angles(cur[1:], cur[:-1])
                                    - _angles(src[1:], src[:-1])
                                )[pairs]
                            )
                        offset += count
                    if errors:
                        bend[frame, h] = float(np.mean(errors))
    glove = np.asarray(ref.get("glove_on", np.zeros((n, 2), bool)))
    if glove.shape != (n, 2) or glove.dtype.kind != "b":
        raise ValueError("Invalid original glove-on mask")
    known = ref.get("glove_valid")
    if known is not None:
        known = np.asarray(known)
        if known.shape != (n, 2) or known.dtype.kind != "b":
            raise ValueError("Invalid explicit glove validity")
    hands = []
    for h, side in enumerate(("left", "right")):
        use = valid[:, h]
        count = int(use.sum())
        reasons = []
        unknown = []
        row = dict(
            hand=side,
            observedFrames=count,
            unknownFrames=n - count,
            shapeSampledFrames=int(samples[:, h].sum()),
            shapeFiniteFrames=int(np.isfinite(shape[:, h]).sum()),
        )
        costs = []
        for name, values, medkey, p90key in (
            ("RootDeg", root, "medianRootDeg", "p90RootDeg"),
            ("WristMm", wrist, "medianWristMm", "p90WristMm"),
            ("JointDeg", joint, "medianJointDeg", "p90JointDeg"),
            ("LocalTipMm", shape, "medianLocalTipMm", "p90LocalTipMm"),
            ("BendDeg", bend, "medianBendDeg", None),
        ):
            median, p90 = _stats(values[:, h])
            row[medkey] = median
            if p90key:
                row[p90key] = p90
            if median is None:
                unknown.append(name)
            elif count >= THRESHOLDS["minimumObservedFrames"]:
                costs.append(median / THRESHOLDS[medkey])
                if median > THRESHOLDS[medkey]:
                    reasons.append(medkey + "_exceeded")
                if p90key and p90 > THRESHOLDS[p90key]:
                    reasons.append(p90key + "_exceeded")
        row.update(
            firstRootDeg=float(root[use, h][0]) if count else None,
            firstWristMm=float(wrist[use, h][0]) if count else None,
            opposedFraction=float((root[use, h] > THRESHOLDS["opposedRootDeg"]).mean())
            if count
            else None,
        )
        if count:
            if row["firstRootDeg"] > THRESHOLDS["firstRootDeg"]:
                reasons.append("initial_root_flip")
            if row["firstWristMm"] > THRESHOLDS["firstWristMm"]:
                reasons.append("initial_wrist_displacement")
        if (
            count >= THRESHOLDS["minimumObservedFrames"]
            and row["opposedFraction"] > THRESHOLDS["opposedFraction"]
        ):
            reasons.append("sustained_root_flip")
        engaged_mask = use & glove[:, h]
        engaged = dict(observedFrames=int(engaged_mask.sum()))
        for values, medkey in (
            (root, "medianRootDeg"),
            (wrist, "medianWristMm"),
            (joint, "medianJointDeg"),
            (shape, "medianLocalTipMm"),
            (bend, "medianBendDeg"),
        ):
            v = values[engaged_mask, h]
            median, _ = _stats(v)
            engaged[medkey] = median
            if (
                np.isfinite(v).sum() >= THRESHOLDS["minimumObservedFrames"]
                and median > THRESHOLDS[medkey]
            ):
                reasons.append("engaged_" + medkey + "_exceeded")
        if engaged_mask.sum() >= THRESHOLDS["minimumObservedFrames"]:
            fraction = float(
                (root[engaged_mask, h] > THRESHOLDS["opposedRootDeg"]).mean()
            )
            engaged["opposedFraction"] = fraction
            if fraction > THRESHOLDS["opposedFraction"]:
                reasons.append("engaged_sustained_root_flip")
        else:
            engaged["opposedFraction"] = None
        row["engagedSource"] = engaged
        approach = _approach(target[:, h, :3], actual[:, h, :3], use, glove[:, h], dt)
        if approach["status"] == "measured":
            if (
                approach["medianDirectionDeg"] is not None
                and approach["medianDirectionDeg"] > THRESHOLDS["approachOpposedDeg"]
            ):
                reasons.append("opposed_approach_direction")
            if approach["travelRatio"] < THRESHOLDS["minimumApproachTravelRatio"]:
                reasons.append("missing_approach_motion")
        contact = _contact(
            glove[:, h],
            use,
            use,
            None if known is None else known[:, h],
            digit[:, h].sum(-1),
            dt,
        )
        if contact["status"] == "measured":
            if (
                contact["contactRecall"] < THRESHOLDS["minimumContactRecall"]
                and contact["contactF1"] < THRESHOLDS["minimumContactF1"]
            ):
                reasons.append("contact_timing_mismatch")
            if (
                contact["medianEdgeLagSeconds"] is not None
                and contact["medianEdgeLagSeconds"]
                > THRESHOLDS["maximumEdgeLagSeconds"]
            ):
                reasons.append("contact_edges_unaligned")
        enough = count >= THRESHOLDS["minimumObservedFrames"]
        if not enough:
            unknown.append("insufficient_source_frames")
        status = "fail" if reasons else ("pass" if enough else "unknown")
        row.update(
            passed=status == "pass",
            status=status,
            reasons=reasons,
            unknown=unknown,
            approach=approach,
            contact=contact,
            cost=float(np.mean(costs)) if costs else 0.0,
        )
        hands.append(row)
    return dict(
        schema=SCHEMA,
        passed=all(h["passed"] for h in hands),
        cost=float(np.mean([h["cost"] for h in hands]))
        + sum(len(h["reasons"]) for h in hands),
        hands=hands,
        thresholds=dict(THRESHOLDS),
        method=dict(
            clock="Original exact-valid frames only; no interpolation of observations",
            rotation="Native root SO(3), sign invariant; not anatomical palm-normal truth",
            shape="Actual FK tips in each own root frame; adjacent-bone bend; sampled at most 240 frames/hand",
            tactile="Optional explicit glove validity needed for negative evidence and edge timing; no force calibration",
            scope="Broad motion-consistency screen only; does not replace physical, semantic or capture-validation gates",
        ),
    )
