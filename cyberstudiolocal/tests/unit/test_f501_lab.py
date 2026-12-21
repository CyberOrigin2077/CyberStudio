"""Tests for the independently registered CPU nodes.

The default fixtures are synthetic and used only in memory. Set F501_SAMPLE_ROOT
to an actual Studio_F501 directory to exercise the full runner and CAS lineage.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

import numpy as np
import pytest

from cyberstudio.agent.tools import call_tool
from cyberstudio.security import PermissionDenied
from f501_lab import adapter, learner, provider, repair


def test_provider_contract(env):
    owner = env.svc("platform")
    with pytest.raises(PermissionDenied):
        env.svc().provider_setup("f501_lab")
    with pytest.raises(ValueError, match="不接受安装选项"):
        provider.setup(owner, unexpected=True)
    assert not provider.status(owner)["ready"]
    for _ in range(2):
        result = owner.provider_setup("f501_lab")
        assert result["status"]["ready"], result
        assert [row["algorithm_id"] for row in result["result"]["capabilities"]] == [
            "ext.f501.repair", "ext.f501.train", "ext.f501.inspect",
            "ext.f501.dynamic-baseline", "ext.f501.dynamic-train", "ext.f501.dynamic-evaluate",
            "ext.f501.release-baseline", "ext.f501.release-train", "ext.f501.release-evaluate",
            "ext.f501.chair-baseline", "ext.f501.chair-train", "ext.f501.chair-evaluate"]
    for manifest in provider.manifests():
        if manifest["algorithm_id"].startswith(("ext.f501.chair-","ext.f501.release-")):
            assert manifest["evidence_kind"] == "sim"
            assert manifest["inputs"]["snapshot"] == ("F501Chair" if "chair" in manifest["algorithm_id"] else "F501Release")
        elif manifest["algorithm_id"].startswith("ext.f501.dynamic-"):
            assert manifest["evidence_kind"] == "sim"
            assert manifest["inputs"]["snapshot"] == "F501Dynamics"
        else:
            assert manifest["evidence_kind"] == "human"
            assert set(manifest["inputs"]) >= {"package", "task", "next_task"}
        for path in manifest["code_paths"]:
            assert not Path(path).is_absolute()
            assert (provider.CAPABILITIES / path).is_file()


@pytest.fixture
def scene(tmp_path):
    """Numerical fixture. The dummy XML is never loaded by MuJoCo or published."""
    root = tmp_path / "fixture"
    root.mkdir()
    man = {"scene_id": "F501", "robot": "Apollo + CyberHand", "scene": "assets/scene.xml",
           "reference": {"optional_ik": "reference/robot_seed.npz", "aligned": "reference/sequence.npz"},
           "tasks": [{"id": k, "manifest": f"tasks/{k}/task.json"} for k in adapter.ORDER],
           "continuous_order": adapter.ORDER}
    (root / "manifest.json").write_text(json.dumps(man))
    (root / "reference").mkdir()
    (root / "assets").mkdir()
    xml = ('<mujoco><compiler angle="radian"/><worldbody><joint type="free"/>'
           + '<joint range="-2 2"/>' * 74 + '</worldbody></mujoco>')
    (root / man["scene"]).write_text(xml)
    f = np.arange(206, 1381)
    q = np.zeros((len(f), 81))
    q[:, 3] = 1
    q[:, 7:] = np.sin(f / 25.)[:, None]
    np.savez(root / man["reference"]["optional_ik"], frame=f, apollo_qpos=q)
    inputs = {"package": {"path": str(root), "sha256": "fixture"}}
    for slot, item, (lo, hi) in zip(("task", "next_task"), man["tasks"], [(210, 1099), (1100, 1380)]):
        task = {"id": item["id"], "frame_inclusive": [lo, hi], "scene_id": man["scene_id"]}
        path = root / item["manifest"]
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(task))
        payload = {"schema_version": "TaskDefinition.v1", "task": task, "package": {
            "scene_id": man["scene_id"], "robot": man["robot"],
            "manifest_sha256": adapter._digest(root / "manifest.json")}}
        doc = root / (slot + ".json")
        doc.write_text(json.dumps(payload))
        inputs[slot] = {"path": str(doc)}
    return root, inputs


def test_scope_rejects_swap_and_changed_definition(scene):
    root, inputs = scene
    assert adapter._scope(root, inputs)[0] == "all"
    with pytest.raises(ValueError, match="组合使用"):
        adapter._scope(root, {**inputs, "task": inputs["next_task"], "next_task": inputs["task"]})
    path = Path(inputs["task"]["path"])
    doc = json.loads(path.read_text())
    doc["task"]["frame_inclusive"][0] += 2
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="不一致"):
        adapter._scope(root, inputs)


@pytest.mark.parametrize("refine", [False, True])
def test_predict_without_seeing_holdout_labels(scene, tmp_path, refine):
    root, _ = scene
    frames, raw = learner.reference(root, "all")
    hidden = np.isin(frames % 10, [5, 6])
    altered = raw.copy()
    altered[hidden, 7:] += .4
    config = dict(task="all", method="event", refine=refine, epochs=40)
    a = learner.train(root, **config, out_dir=tmp_path)
    b = learner.train(root, **config, qpos=altered)
    assert a["summary"]["holdout_frames"] == hidden.sum()
    assert a["summary"]["final"]["holdout_deg"] != b["summary"]["final"]["holdout_deg"]
    for k in a["predictions"]:
        np.testing.assert_array_equal(a["predictions"][k], b["predictions"][k])
    policy = tmp_path / "policy.npz"
    np.testing.assert_allclose(learner.predict(policy, frames), a["predictions"][40])
    with pytest.raises(ValueError, match="outside"):
        learner.predict(policy, [frames[0] - 1])


def test_rejected_segment_is_rolled_back(scene, monkeypatch, tmp_path):
    """A rejected proposal can never replace the usable reference."""
    root, inputs = scene
    scope, tasks = adapter._scope(root, inputs)

    def fake(root, key, *, qpos):
        accepted = key == adapter.ORDER[0]
        lo, hi = (282, 436) if accepted else (1226, 1361)
        copy = qpos.copy()
        copy[lo - 206, 8] += .1
        return copy, {"accepted": accepted, "window": [lo, hi]}

    monkeypatch.setattr(repair, "optimize", fake)
    adapter._repair(root, inputs, scope, tasks, {}, tmp_path)
    frames, expected = learner.reference(root)
    expected[frames == 282, 8] += .1
    with np.load(tmp_path / "reference.npz") as z:
        np.testing.assert_array_equal(z["apollo_qpos"], expected)
    result = json.loads((tmp_path / "report.json").read_text())
    assert result["accepted"] is False and result["changed_frames"] == 1


def test_reject_mismatched_weights_and_clip(scene, tmp_path):
    root, inputs = scene
    scope, tasks = adapter._scope(root, inputs)
    for epoch in (2, 3):
        folder = tmp_path / str(epoch)
        folder.mkdir()
        adapter._train(root, inputs, scope, tasks, {"epochs": epoch}, folder)
    mismatch = dict(inputs, policy={"path": str(tmp_path / "2/policy.npz")},
                    poses={"path": str(tmp_path / "3/poses.npz")})
    with pytest.raises(ValueError, match="poses"):
        adapter._inspect(root, mismatch, scope, tasks, {}, tmp_path)
    with pytest.raises(ValueError, match="任务范围"):
        adapter._inspect(root, mismatch, "02_chair", tasks, {}, tmp_path)


@pytest.mark.skipif(not os.environ.get("F501_SAMPLE_ROOT"), reason="真实 F501 素材不随包发行")
def test_runner_repair_train_recheck(env):
    root = Path(os.environ["F501_SAMPLE_ROOT"]).resolve()
    plat, svc = env.svc("platform"), env.svc()
    assert plat.provider_setup("f501_lab")["status"]["ready"]
    scene = plat.register_asset("ScenePackage", root, "f501")
    first, second = [plat.register_asset("TaskDefinition", root / "tasks" / k, n)
                     for k, n in zip(adapter.ORDER, ("ignite", "chair"))]
    materials = {"package": scene["ref"], "task": first["ref"], "next_task": second["ref"]}
    spec = {"schema_version": "RunSpec.v1", "title": "F501 local CPU", "nodes": [
        {"id": "repair", "op": "ext.f501.repair", "inputs": materials},
        {"id": "fit", "op": "ext.f501.train", "inputs": dict(materials, reference="repair.reference"),
         "config": {"method": "event", "epochs": 80, "refine": True}},
        {"id": "inspect", "op": "ext.f501.inspect", "inputs": dict(materials, policy="fit.policy", poses="fit.poses")},
    ]}
    record = svc.run(spec)["result"]
    assert record["status"] == "succeeded", record
    outputs = record["outputs"]
    assert len(outputs) == 9
    for aid in outputs.values():
        assert env.store.artifact(aid)["evidence_kind"] == "human"
        assert env.store.verify_artifact(aid)[0]
    assert outputs["repair.reference"] in svc.artifact(outputs["fit.policy"])["parent_ids"]
    assert outputs["fit.policy"] in svc.artifact(outputs["inspect.report"])["parent_ids"]
    report = env.store.read_json(outputs["inspect.report"])
    assert report["status"] in ("unknown", "failed") and report["task_success"] is None
    assert report["roundtrip"] < 1e-4
    for task in adapter.ORDER:
        assert set(report["acceptance"][task]) == {"T_world_object", "T_task_object"}
    metric = call_tool(svc, "artifact_describe", {"artifact_id": outputs["fit.history"], "field": "history.80"})
    assert metric["ok"] and metric["result"]["content"]["epoch"] == 80
    with np.load(io.BytesIO(env.store.read_bytes(outputs["fit.poses"])), allow_pickle=False) as poses:
        assert poses["qpos"].shape[1:] == (1171, 81)
    assert not list(env.home.rglob("f501-unpacked-*"))
