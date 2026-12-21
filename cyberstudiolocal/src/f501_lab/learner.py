"""Local CPU training for the Apollo F501 demo.

This is supervised imitation of kinematic pose targets. Inference takes only
original frame numbers (the task clock), with no access to the demonstration.
It is open loop. These are *not* actuator commands or a physics evaluation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np


def _data(package, task):
    root = Path(package)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf8"))
    tasks = {item["id"]: json.loads((root / item["manifest"]).read_text(encoding="utf8"))
             for item in manifest["tasks"]}
    if task == "all":
        sequence = manifest["continuous_order"]
        lo = tasks[sequence[0]]["frame_inclusive"][0]
        hi = tasks[sequence[-1]]["frame_inclusive"][1]
    elif task == "pickup":
        pickup = tasks["01_ignite"]["reference_windows"][1]
        lo, hi = pickup["first"], pickup["last"]
    elif task in tasks:
        lo, hi = tasks[task]["frame_inclusive"]
    else:
        raise ValueError("Unknown F501 task")
    with np.load(root / manifest["reference"]["optional_ik"], allow_pickle=False) as z:
        frames = z["frame"]
        poses = z["apollo_qpos"]
    mask = (frames >= lo) & (frames <= hi)
    if not np.array_equal(frames[mask], np.arange(lo, hi + 1)) or poses.shape != (len(frames), 81):
        raise ValueError("Incompatible reference shape or frame clock")
    return frames[mask], poses[mask].astype(float), mask, root / manifest["scene"]


def reference(package, task="all"):
    """Return source frame numbers and the matching [T, 81] robot seed."""
    frames, q, _, _ = _data(package, task)
    return frames, q


def _ranges(xml):
    # No MuJoCo dependency: the package defines explicit limits in radians.
    model = ET.parse(xml)
    joints = list(model.find("worldbody").iter("joint"))
    if joints[0].get("type") != "free" or model.find("compiler").get("angle") != "radian":
        raise ValueError("Expected Apollo free base and joint angles in radians")
    limits = np.array([list(map(float, node.attrib["range"].split())) for node in joints[1:75]])
    if limits.shape != (74, 2) or not np.all(limits[:, 0] <= limits[:, 1]):
        raise ValueError("Expected 74 Apollo joint ranges")
    return limits


# Fixed before fitting. Windows cover picking up, tool release, reaching for
# both armrests and releasing the chair. They never depend on fitted errors.
EVENT_WINDOWS = [(282, 358), (1046, 1099), (1226, 1270), (1362, 1380)]


def _features(frames, centers, sigma):
    d = (np.asarray(frames, dtype=float).reshape(-1, 1) - centers) / sigma
    phi = np.exp(-0.5 * d ** 2)
    return phi / phi.sum(axis=1, keepdims=True)


def _local_basis(frames, centers):
    """Six-point local cardinal basis, using only the fitting frame schedule."""
    f = np.asarray(frames, dtype=float).reshape(-1)
    # Always take three fitting knots per side where possible. Each training
    # knot evaluates to its own basis vector, so X_fit is the identity.
    left = np.clip(np.searchsorted(centers, f, side="right") - 3, 0, len(centers) - 6)
    idx = left[:, None] + np.arange(6)
    nodes = centers[idx]
    denominator = nodes[:, :, None] - nodes[:, None, :]
    numerator = f[:, None, None] - nodes[:, None, :]
    factors = np.divide(numerator, denominator, out=np.ones_like(denominator),
                        where=denominator != 0)
    return idx, factors.prod(axis=-1)


def _blend(basis, weights):
    idx, coeff = basis
    return np.einsum("nf,nfd->nd", coeff, weights[idx])


def _project(q, limits):
    q = q.copy()
    # Free-base orientation is wxyz; normalize after every forward pass.
    q[:, 3:7] /= np.maximum(np.linalg.norm(q[:, 3:7], axis=1, keepdims=True), 1e-12)
    q[:, 7:] = np.clip(q[:, 7:], limits[:, 0], limits[:, 1])
    return q


def predict(policy_path, frames):
    """Return [N,81] pose predictions for N frame numbers, including fractional ones."""
    f = np.asarray(frames, dtype=float).reshape(-1)
    with np.load(policy_path, allow_pickle=False) as model:
        centers = model["centers"]
        if not np.all(np.isfinite(f) & (f >= centers[0]) & (f <= centers[-1])):
            raise ValueError("Requested frame outside the fitted time range")
        if model["format"].item() == "PhaseLocal6.v1":
            residual = _blend(_local_basis(f, centers), model["weights"])
        else:
            residual = _features(f, centers, float(model["sigma"])) @ model["weights"]
        return _project(model["initial"] + residual, model["limits"])


def _metrics(p, y, hold, focus, epoch, epochs):
    degrees = np.rad2deg(np.abs(p[:, 7:] - y[:, 7:])).mean(axis=1)
    root = np.linalg.norm(p[:, :3] - y[:, :3], axis=1) * 1000.0
    dots = np.abs(np.sum(p[:, 3:7] * y[:, 3:7], axis=1))
    rotation = np.rad2deg(2 * np.arccos(np.clip(dots, 0, 1)))
    return dict(epoch=epoch, epochs=epochs, train_deg=float(degrees[~hold].mean()),
                holdout_deg=float(degrees[hold].mean()), event_deg=float(degrees[hold & focus].mean()),
                root_mm=float(root[hold].mean()), rotation_deg=float(rotation[hold].mean()))


def train(package, task="all", method="bc", *, qpos=None, out_dir=None,
          on_progress=None, epochs=120, refine=False):
    """Fit a phase-based pose predictor, optionally replacing robot_seed with a candidate.

    method='bc' weights each fit frame equally. 'event' triples fit-frame weights
    in EVENT_WINDOWS. Diagnostics always use the same unweighted metric.
    qpos can have 81 columns and either task length or full sequence length.
    No validation sample is used for gradient updates or checkpoint selection.
    refine=True uses six neighboring training knots, increasing parameter count.
    Evaluation is developmental: the basis was chosen after timing diagnostics.
    """
    if method not in ("bc", "event"):
        raise ValueError("method must be bc or event")
    if not isinstance(epochs, int) or isinstance(epochs, bool) or not 1 <= epochs <= 2000:
        raise ValueError("epochs must be an integer between 1 and 2000")
    frames, teacher, mask, xml = _data(package, task)
    if qpos is not None:
        alternative = np.array(qpos, dtype=float, copy=True)
        if alternative.shape == (len(mask), 81):
            alternative = alternative[mask]
        if alternative.shape != teacher.shape:
            raise ValueError("Candidate must have 81 columns and match the task or whole sequence")
        teacher = alternative
    if not np.isfinite(teacher).all() or not np.allclose(
            np.linalg.norm(teacher[:, 3:7], axis=1), 1, atol=1e-4):
        raise ValueError("Invalid pose target or free-base quaternion")
    # A canonical sign avoids blending q with -q. All package frames have w > 0.
    teacher[teacher[:, 3] < 0, 3:7] *= -1
    if (teacher[:, 3] < 0.1).any():
        raise ValueError("Candidate crosses the supported root orientation hemisphere")
    limits = _ranges(xml)
    # A shared absolute split means the same frames remain unseen when the scope changes.
    hold = np.isin(frames % 10, [5, 6])
    hold[0] = False
    focus = np.logical_or.reduce([(frames >= a) & (frames <= b) for a, b in EVENT_WINDOWS])
    if not np.any(hold & focus):
        raise ValueError("The task lacks holdout frames in the interaction windows")
    initial = _project(teacher[:1], limits)[0]
    y = teacher[~hold] - initial
    observation_weights = np.where(focus[~hold] & (method == "event"), 3.0, 1.0)
    if refine:
        model_type = "PhaseLocal6.v1"
        centers = frames[~hold].astype(float)
        if centers[0] != frames[0] or centers[-1] != frames[-1]:
            raise ValueError("F501 scopes must have fitting knots at both endpoints")
        basis = _local_basis(frames, centers)
        # Weighted MSE on the training split with X_fit = I. No held-out
        # coordinate or derivative enters the fit. Unit-scaled phase knots.
        step = 0.95 / 3.0
        sigma = 0.0
    else:
        model_type = "PhaseRBF.v1"
        centers = np.linspace(frames[0], frames[-1], int(np.ceil((frames[-1] - frames[0]) / 4)) + 1)
        sigma = 3.75
        phi = _features(frames, centers, sigma)
        x = phi[~hold]
        weighted = x.T * observation_weights
        gram, target = weighted @ x, weighted @ y
        # Row sums bound the spectral radius since phi is normalized.
        step = 0.95 / (3.0 * x.sum(axis=0).max())
    weights = np.zeros((len(centers), 81))
    snapshots = sorted({0, 1, min(6, epochs), epochs // 4, epochs // 2, epochs})
    history, predictions = [], {}
    for epoch in range(epochs + 1):
        if epoch:
            warmup = min(1.0, epoch / 8)
            direction = (observation_weights[:, None] * (y - weights) if refine
                         else target - gram @ weights)
            weights += step * warmup * direction
        residual = _blend(basis, weights) if refine else phi @ weights
        prediction = _project(initial + residual, limits)
        if epoch in snapshots:
            predictions[epoch] = prediction
        row = _metrics(prediction, teacher, hold, focus, epoch, epochs)
        history.append(row)
        if on_progress is not None:
            on_progress(dict(row))
    summary = dict(
        task=task, method=method, epochs=epochs, checkpoints=snapshots,
        first=history[0], final=history[-1], start=int(frames[0]), end=int(frames[-1]),
        train_frames=int((~hold).sum()), holdout_frames=int(hold.sum()),
        event_frames=int((hold & focus).sum()), reference="robot_seed" if qpos is None else "candidate",
        reference_sha256=hashlib.sha256(teacher.astype("<f8").tobytes()).hexdigest(),
        model=model_type, refine=bool(refine), input="source_frame", outputs="xyz_m + wxyz + 74 joint targets_rad",
        evidence="kinematic_imitation", rollout=False, task_success=None,
        scope="单条轨迹内插值。未运行物理控制、接触或任务成功验收。",
        metric="holdout_deg 为留出帧 74 关节绝对误差均值，event_deg 为其中交互窗口的均值，root_mm 为根位置欧氏误差均值，rotation_deg 为根姿态角误差均值。",
        split="原帧号末位 5、6 留出，任务首帧用于初始化，末轮固定。",
        event_windows=[[max(int(frames[0]), a), min(int(frames[-1]), b)] for a, b in EVENT_WINDOWS
                       if frames[0] <= b and frames[-1] >= a],
        event_weight=3 if method == "event" else 1, parameter_count=int(weights.size))
    if out_dir is not None:
        folder = Path(out_dir)
        folder.mkdir(exist_ok=True, parents=True)
        np.savez_compressed(folder / "policy.npz", format=model_type, method=method, task=task,
                            centers=centers, sigma=sigma, weights=weights, initial=initial, limits=limits)
        np.savez_compressed(folder / "poses.npz", frames=frames, reference=teacher, epochs=snapshots,
                            qpos=np.stack(list(predictions.values())), holdout=hold, event=focus)
        (folder / "metrics.json").write_text(json.dumps(dict(summary=summary, history=history),
            ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    return dict(frames=frames, reference=teacher, predictions=predictions, history=history, summary=summary)
