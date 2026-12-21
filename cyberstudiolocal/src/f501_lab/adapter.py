"""AdapterInput.v1 entry point. One explicit operation per invocation.

ScenePackage and TaskDefinition are imported by physdiag. Outputs keep that
asset identity even if a caller reuses them across independent runs. The
kinematic observations are derived from a human demonstration. No dynamics,
remote jobs, automatic retraining or task-success certification here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
from physdiag import trace

from . import learner

ORDER = ["01_ignite", "02_chair"]
NOTE = "物体沿示范轨迹运动。只复核运动学，未验证闭环控制、触发、承重或任务成功。"


def _digest(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _pose_digest(qpos):
    return hashlib.sha256(qpos.astype("<f8", copy=False).tobytes()).hexdigest()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def _write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
                               default=lambda v: v.item()), encoding="utf8")


def _scope(root, inputs):
    """Accept one known task or exactly the package's declared continuous order."""
    manifest = _read(root / "manifest.json")
    package = {"scene_id": manifest["scene_id"], "robot": manifest["robot"],
               "manifest_sha256": _digest(root / "manifest.json")}
    if (package["scene_id"] != "F501" or manifest["continuous_order"] != ORDER
            or manifest["scene"] != "assets/scene.xml"
            or manifest["reference"]["optional_ik"] != "reference/robot_seed.npz"
            or manifest["reference"]["aligned"] != "reference/sequence.npz"
            or [(t["id"], t["manifest"]) for t in manifest["tasks"]] !=
               [(k, f"tasks/{k}/task.json") for k in ORDER]):
        raise ValueError("需要 F501 双任务 ScenePackage 与对应的任务定义")
    tasks = []
    for slot in ("task", "next_task"):
        if slot not in inputs:
            continue
        doc = _read(inputs[slot]["path"])
        task = doc.get("task", {})
        key = task.get("id")
        if (doc.get("schema_version") != "TaskDefinition.v1" or doc.get("package") != package
                or key not in ORDER or task.get("scene_id") != "F501"
                or task != _read(root / "tasks" / key / "task.json")):
            raise ValueError(f"{slot} 与样例包的清单、场景或任务内容不一致")
        tasks.append(task)
    if not tasks or (len(tasks) == 2 and [t["id"] for t in tasks] != ORDER):
        raise ValueError("组合使用时，task 为点火，next_task 为拉椅")
    return ("all" if len(tasks) == 2 else tasks[0]["id"]), tasks


def _binary(name, kind, summary):
    return {"path": name + ".npz", "kind": kind, "media_type": "application/x-npz", "summary": summary}


def _json(out, name, kind, doc, summary=None):
    _write(out / (name + ".json"), {"schema_version": kind + ".v1", **doc})
    return {"path": name + ".json", "kind": kind, "summary": summary or {}}


def _common(inputs, scope):
    return {"scope": scope, "package_sha256": inputs["package"]["sha256"],
            "task_success": None, "evidence": "human", "note": NOTE}


def _verify(blob, scope, package_sha):
    if blob["task"].item() != scope or blob["package_sha256"].item() != package_sha:
        raise ValueError("输入产物的任务范围或样例包摘要不一致，请改用本次任务的产物")


def _repair(root, inputs, scope, tasks, config, out):
    from .repair import optimize
    common = _common(inputs, scope)
    with np.load(root / "reference/robot_seed.npz", allow_pickle=False) as seed:
        full = seed["apollo_qpos"].astype(float)
        clock = seed["frame"]
    reports = {}
    for task in tasks:
        key = task["id"]
        proposed, report = optimize(root, key, qpos=full)
        lo, hi = report["window"]
        outside = (clock < lo) | (clock > hi)
        if not np.array_equal(proposed[outside], full[outside]):
            raise ValueError("窗口外参考发生变化，拒绝输出候选")
        if report["accepted"]:
            full = proposed
        reports[key] = report
    frames, raw = learner.reference(root, scope)
    selected = full[np.searchsorted(clock, frames)]
    changed = int(np.count_nonzero(np.any(selected != raw, axis=1)))
    sha = _pose_digest(selected)
    accepted = all(r["accepted"] for r in reports.values())
    np.savez_compressed(out / "reference.npz", task=scope, package_sha256=common["package_sha256"],
                        frames=frames, apollo_qpos=selected, reference_sha256=sha)
    summary = dict(scope=scope, accepted=accepted, changed_frames=changed)
    report = common | summary | {"reference_sha256": sha, "seed_sha256": _pose_digest(raw)}
    condensed = {k: {field: value for field, value in r.items()
                     if field not in ("changed_channels", "search", "limits")} for k, r in reports.items()}
    outputs = {
        "reference": _binary("reference", "F501Reference", summary),
        "report": _json(out, "report", "F501Repair", report | {"repairs": condensed}, summary),
        "details": _json(out, "details", "F501RepairDetails", report | {"repairs": reports}),
    }
    return outputs, {"f501.changed_frames": changed, "f501.accepted_segments": sum(
        int(r["accepted"]) for r in reports.values())}, []


def _bind(path, **extra):
    """Bind the numerical files to this run's material and each other."""
    with np.load(path, allow_pickle=False) as arrays:
        payload = {k: arrays[k] for k in arrays.files}
    np.savez_compressed(path, **payload, **extra)


def _train(root, inputs, scope, tasks, config, out):
    common = _common(inputs, scope)
    frames, original = learner.reference(root, scope)
    qpos = None
    if "reference" in inputs:
        with np.load(inputs["reference"]["path"], allow_pickle=False) as candidate:
            _verify(candidate, scope, common["package_sha256"])
            qpos = candidate["apollo_qpos"]
            if (not np.array_equal(candidate["frames"], frames) or qpos.shape != original.shape
                    or _pose_digest(qpos) != candidate["reference_sha256"].item()):
                raise ValueError("候选参考的原帧、姿态或摘要不匹配")
    if type(config.get("refine", False)) is not bool:
        raise ValueError("refine 必须是布尔值")
    result = learner.train(root, scope, method=config.get("method", "event"), qpos=qpos, out_dir=out,
                           epochs=config.get("epochs", 80), refine=config.get("refine", False))
    summary, history = result["summary"], result["history"]
    policy_file, poses_file = out / "policy.npz", out / "poses.npz"
    _bind(policy_file, package_sha256=common["package_sha256"],
          reference_sha256=summary["reference_sha256"], epochs=summary["epochs"])
    policy_sha = _digest(policy_file)
    _bind(poses_file, policy_sha256=policy_sha)
    report = common | {"summary": summary, "policy_sha256": policy_sha, "poses_sha256": _digest(poses_file),
                       "reference_sha256": summary["reference_sha256"]}
    brief = {"scope": scope, "model": summary["model"], "epochs": summary["epochs"],
             "holdout_deg": summary["final"]["holdout_deg"]}
    outputs = {
        "policy": _binary("policy", "F501Policy", brief),
        "poses": _binary("poses", "F501Poses", brief | {"checkpoints": summary["checkpoints"]}),
        "report": _json(out, "report", "F501Training", report, brief),
        "history": _json(out, "history", "F501History", {"history": history}, brief),
    }
    metrics = {"f501." + k: v for k, v in summary["final"].items() if k.endswith(("_mm", "_deg"))}
    events = [{"seq": i, "type": "f501.checkpoint", "payload": history[i]} for i in summary["checkpoints"]]
    return outputs, metrics, events


def _inspect(root, inputs, scope, tasks, config, out):
    from physdiag import events, f501_acceptance
    from physdiag.adapter import preset
    from .repair import _check

    common = _common(inputs, scope)
    path = inputs["policy"]["path"]
    with np.load(path, allow_pickle=False) as policy:
        _verify(policy, scope, common["package_sha256"])
        if policy["format"].item() not in ("PhaseRBF.v1", "PhaseLocal6.v1"):
            raise ValueError("未知的 F501 策略格式")
        ref_sha, epochs = policy["reference_sha256"].item(), int(policy["epochs"])
    frames, _ = learner.reference(root, scope)
    prediction = learner.predict(path, frames)
    if prediction.shape != (len(frames), 81) or not np.isfinite(prediction).all():
        raise ValueError("模型产生了无效姿态")
    difference = None
    sha = _digest(path)
    if "poses" in inputs:
        with np.load(inputs["poses"]["path"], allow_pickle=False) as clip:
            if (clip["policy_sha256"].item() != sha or _pose_digest(clip["reference"]) != ref_sha
                    or not np.array_equal(clip["frames"], frames) or clip["epochs"][-1] != epochs):
                raise ValueError("poses 与本轮权重、参考或训练轮次不匹配")
            saved = clip["qpos"][-1]
            if saved.shape != prediction.shape:
                raise ValueError("快照的姿态维度不匹配")
            difference = float(np.max(np.abs(saved - prediction)))
            if not np.isfinite(difference) or difference > 1e-4:
                raise ValueError("回读结果与末轮预测不一致")
    checks, acceptance = {}, {}
    for task in tasks:
        key = task["id"]
        lo, hi = task["frame_inclusive"]
        mask = (frames >= lo) & (frames <= hi)
        qpos = prediction[mask]
        tr = trace.load_package(root, task)
        if not np.array_equal(tr.frames, frames[mask]):
            raise ValueError("预测的原帧与示范不一致")
        tr.qpos[:, :81] = qpos
        spec = preset("f501-apollo/" + key)
        checks[key] = _check(events.run(tr, spec, stride=1)) | {"spec": spec["id"], "version": spec["version"]}
        acceptance[key] = f501_acceptance.evaluate_both(root, task, prediction=qpos)
    report = common | {"policy_sha256": sha, "reference_sha256": ref_sha, "roundtrip": difference,
                       "checks": checks, "check_source": "T_world_object"}
    # Always show the first one-frame contact beside the duration-filtered
    # event. The latter can shift later while early touches still occur.
    fields = ("slider_contact_first_frame", "slider_contact_proxy_first_frame", "clearance_proxy_first_frame",
              "leg_contact_frames", "armrest_contact_frames", "table_contact_frames")
    compact = {}
    failures = issues = unknowns = 0
    for key, pair in acceptance.items():
        compact[key] = {}
        for track, item in pair.items():
            compact[key][track] = {k: item[k] for k in ("status", "issues", "failures", "unknown")}
            compact[key][track]["observations"] = {k: item["observations"][k] for k in fields
                                                    if k in item["observations"]}
            failures += len(item["failures"])
            issues += len(item["issues"])
            unknowns += len(item["unknown"])
    report["status"] = "failed" if failures else "unknown"
    summary = {"scope": scope, "roundtrip": difference, "task_success": None,
               "status": report["status"], "issues_across_tracks": issues, "unknown_across_tracks": unknowns}
    outputs = {
        "report": _json(out, "report", "F501Inspection", report | {"acceptance": compact}, summary),
        "details": _json(out, "details", "F501InspectionDetails", report | {"acceptance": acceptance}),
    }
    metrics = {"f501.kinematic_failures": failures, "f501.issues_across_tracks": issues,
               "f501.unknown_across_tracks": unknowns}
    if difference is not None:
        metrics["f501.roundtrip_max_abs"] = difference
    return outputs, metrics, []


OPS = {"repair": _repair, "train": _train, "inspect": _inspect}


def execute(op, spec):
    out = Path(spec["output_dir"])
    inputs = spec["inputs"]
    # Extract beside the job output, never into the installation or system tmp.
    with tempfile.TemporaryDirectory(prefix="f501-unpacked-", dir=out.parent) as temp:
        root = trace.unpack(inputs["package"]["path"], Path(temp))
        scope, tasks = _scope(root, inputs)
        outputs, metrics, events = OPS[op](root, inputs, scope, tasks, spec.get("config", {}), out)
    if spec["declared_outputs"] != {k: o["kind"] for k, o in outputs.items()}:
        raise ValueError("清单产物与适配器输出不一致")
    units = {k: ("deg" if k.endswith("_deg") else "mm" if k.endswith("_mm") else "") for k in metrics}
    _write(out / "outputs.json", dict(outputs=outputs, evidence_kind="human", metrics=metrics,
                                      metric_units=units, events=events))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="f501_lab.adapter")
    parser.add_argument("op", choices=OPS)
    parser.add_argument("--input", required=True)
    args = parser.parse_args(argv)
    try:
        execute(args.op, _read(args.input))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"F501 {args.op} 未完成 · {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
