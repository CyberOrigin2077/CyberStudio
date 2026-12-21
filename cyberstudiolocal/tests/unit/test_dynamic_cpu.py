"""Local CPU evidence. Set F501_TRAINING_ROOT to run the material-backed checks."""
import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
import pytest

from f501_lab import dynamic_cpu as d


def test_pressure_and_support_are_separate_gates():
    # Synthetic array test only. These rows are never published as sim evidence.
    n = d.STEPS
    tr = dict(qpos=np.zeros((n, 89)), forces=np.zeros((n, 7)), residual=np.zeros((n, 21)))
    tr["qpos"][:, 83] = 1.3
    tr["forces"][:, [0, 2, 3, 5]] = .02
    tr["qpos"][:, 88] = .004
    assert not d.score(tr)["success"]
    tr["qpos"][-1, 88] = .0043
    assert d.score(tr)["success"]
    tr["forces"][-1, 5] = .01
    assert not d.score(tr)["success"]
    tr["forces"][-1, 5] = .02
    tr["forces"][0, 0] = 0
    assert not d.score(tr)["success"]
    tr["forces"][0, 0] = .02
    tr["forces"][0, 6] = .02
    assert not d.score(tr)["success"]
    tr["forces"][0, 6] = 0
    tr["qpos"][1, 88] = .0051
    assert not d.score(tr)["success"] and d.score(tr)["overtravel_steps"] == 1


def test_feedback_is_state_dependent_and_bounded():
    force = np.ones(7)
    zero = np.zeros(21)
    gains = np.full(12, .06)
    first = d.feedback(gains, .5, 0., force, zero)
    second = d.feedback(gains, .5, .005, force, zero)
    assert not np.array_equal(first[5:9], second[5:9])
    assert not np.array_equal(first, d.feedback(gains, .5, 0., 5 * force, zero))
    assert np.abs(first).max() <= .09
    np.testing.assert_array_equal(d.feedback(np.zeros(12), .5, 0., force, zero), zero)


def test_seed_separation_and_action_validation(tmp_path):
    with pytest.raises(ValueError, match="训练种子"):
        d.train(tmp_path, tmp_path, seed=911)
    with pytest.raises(ValueError, match="留出种子"):
        d.evaluate(tmp_path, tmp_path / "does-not-exist", tmp_path, seed=17)
    with pytest.raises(ValueError, match="support"):
        d.train(tmp_path, tmp_path, mode="change_body")
    with pytest.raises(ValueError, match="素材目录外"):
        d.prepare(tmp_path, tmp_path / "unsafe")


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    if not (raw := os.environ.get("F501_TRAINING_ROOT")):
        pytest.skip("Flow15 Training 数据包需独立提供")
    folder = tmp_path_factory.mktemp("flow15") / "snapshot"
    meta = d.prepare(Path(raw), folder)
    assert meta["snapshot_sha256"] == d.WINDOW_HASH
    assert not list(folder.rglob("*.py")) and not list(folder.rglob("*.pt"))
    return folder


@pytest.mark.physics
def test_baseline_only_integrates_from_initial_state(snapshot, tmp_path):
    record = d.baseline(snapshot, tmp_path)
    assert record["evidence_kind"] == "sim" and record["task_success"] is None
    assert record["episodes"][0]["seed"] is None
    assert record["baseline"]["n"] == 1 and record["archive_end_error_mm"] >= 0
    plant = d.Plant(snapshot)
    # Reintegrate outside the simulator wrapper using only the saved controls
    # and starting qpos/qvel. No teacher trajectory is required for reproduction.
    with np.load(tmp_path / "replay.npz", allow_pickle=False) as z:
        m, data = plant.m, mj.MjData(plant.m)
        data.qpos[:] = z["initial_qpos"][0]
        data.qvel[:] = z["initial_qvel"][0]
        mj.mj_forward(m, data)
        poses = []
        for action in z["ctrl"][0]:
            data.ctrl[:] = action
            mj.mj_step(m, data)
            poses.append(data.qpos.copy())
        np.testing.assert_allclose(poses, z["qpos"][0], atol=1e-10, rtol=1e-10)
        np.testing.assert_allclose(z["time_s"][[0, -1]], [11.922, 12.520])
        np.testing.assert_array_equal(z["ctrl"][0], np.repeat(plant.window["commands"], 2, axis=0))
        assert not np.array_equal(z["qpos"][0], plant.window["archive"])
        plant.window["archive"][:] = np.nan
        _, without_archive = plant.simulate(np.zeros(12), None)
        np.testing.assert_allclose(without_archive["qpos"], poses, atol=1e-10, rtol=1e-10)


@pytest.mark.physics
def test_search_freeze_and_paired_replay(snapshot, tmp_path):
    folder = tmp_path / "fit"
    logs = []
    trained = d.train(snapshot, folder, iterations=6, seed=17, on_progress=logs.append)
    assert logs == trained["history"] == json.loads((folder / "history.json").read_text())["history"]
    assert [r["iteration"] for r in logs] == list(range(7))
    assert trained["episodes_sampled"] == 155 and trained["physics_steps"] == 46500
    assert all(a["mean_return"] <= b["mean_return"] for a, b in zip(logs, logs[1:]))
    policy = folder / "policy.npz"
    metrics = d.evaluate(snapshot, policy, tmp_path / "eval")
    assert metrics["policy_sha256"] == trained["policy_sha256"] == d._sha(policy)
    assert not set(metrics["holdout_seeds"]).intersection(trained["train_seeds"])
    assert metrics["baseline"]["n"] == metrics["trained"]["n"] == 5
    assert metrics["task_success"] is None
    with np.load(tmp_path / "eval/replay.npz", allow_pickle=False) as z:
        assert z["qpos"].shape == (10, 300, 89) and z["forces"].shape == (10, 300, 7)
        assert z["variant"].tolist() == ["baseline", "trained"] * 5
        np.testing.assert_array_equal(z["seed"], np.repeat(np.arange(911, 916), 2))
        for field in ("actuator_bias", "initial_qpos", "initial_qvel"):
            np.testing.assert_array_equal(z[field][::2], z[field][1::2])
        np.testing.assert_array_equal(z["residual"][::2], 0)
        np.testing.assert_allclose(z["ctrl"][1::2, :, 13:34] - z["ctrl"][::2, :, 13:34],
                                   z["residual"][1::2], atol=1e-12)
        np.testing.assert_allclose(z["stroke_mm"], 1000*z["qpos"][:, :, 88])
        assert np.max(np.abs(z["residual"])) <= .09
        assert all(z["pressed"][i].sum() == row["press_steps"] for i, row in enumerate(metrics["episodes"]))


@pytest.mark.physics
@pytest.mark.parametrize("mode, disabled", [("support", slice(0, 8)), ("index", slice(8, None))])
def test_policy_mask(snapshot, tmp_path, mode, disabled):
    d.train(snapshot, tmp_path, mode=mode, iterations=1)
    with np.load(tmp_path / "policy.npz", allow_pickle=False) as policy:
        np.testing.assert_array_equal(policy["gains"][disabled], 0)
