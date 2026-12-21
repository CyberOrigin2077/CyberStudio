"""Synthetic acceptance tests plus an optional local material-backed MuJoCo test."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from f501_lab import return_session as release


def _transfer():
    q = np.zeros((release.STEPS, 89))
    q[:, 84] = 1
    forces = np.zeros((len(q), len(release.FORCE_NAMES)))
    forces[:220, 1] = 1.
    forces[120:, 0] = 1.
    return dict(qpos=q, forces=forces)


@pytest.mark.parametrize("criterion", [
    "transfer", "table_support", "release", "stable", "target_position",
    "target_orientation", "no_neighbour", "no_other_body", "no_retrigger",
])
def test_placement_gates_reject_distinct_failures(criterion):
    # Fixtures exercise decision logic only; they are never emitted as simulated runs.
    sample = _transfer()
    q, load = sample["qpos"], sample["forces"]
    assert release.score(sample, np.eye(4), 1.)["success"]
    if criterion == "transfer":
        load[100:220, 1] = 0  # drop before touching the table
    elif criterion == "table_support":
        load[-1, 0] = .4
    elif criterion == "release":
        load[-1, 1] = .05  # recontact
    elif criterion == "stable":
        q[-50, 81] = .01  # instantaneous final pose still matches
    elif criterion == "target_position":
        q[:, 81] = .06
    elif criterion == "target_orientation":
        q[:, 84:88] = [0., 1., 0., 0.]
    elif criterion == "no_neighbour":
        load[250, 3] = 1.
    elif criterion == "no_other_body":
        load[250, 4] = 1.
    elif criterion == "no_retrigger":
        q[135, 88] = .0041
    result = release.score(sample, np.eye(4), 1.)
    assert not result["success"] and result["failures"] == [criterion]


def test_invalid_inputs_and_seed_separation(tmp_path):
    sample = _transfer()
    sample["forces"][-1, 0] = np.nan
    with pytest.raises(ValueError):
        release.score(sample, np.eye(4), 1.)
    with pytest.raises(ValueError, match="训练种子"):
        release.train(tmp_path, tmp_path, seed=900)
    with pytest.raises(ValueError, match="留出种子"):
        release.evaluate(tmp_path, tmp_path, tmp_path, seed=17)
    with pytest.raises(ValueError, match="放枪通道"):
        release.train(tmp_path, tmp_path, mode="index")
    with pytest.raises(ValueError, match="目录之外"):
        release.prepare(tmp_path, tmp_path/"work")


@pytest.mark.skipif(not os.getenv("F501_TRAINING_ROOT"), reason="set F501_TRAINING_ROOT for the local release")
def test_release_with_real_scene_and_paired_perturbations(tmp_path):
    src = Path(os.environ["F501_TRAINING_ROOT"])
    snapshot = tmp_path/"snapshot"
    doc = release.prepare(src, snapshot)
    assert release.prepare(src, snapshot) == doc
    nominal = release.baseline(snapshot, tmp_path/"nominal")
    assert nominal["task_success"] is None and nominal["evidence_kind"] == "sim"
    assert nominal["snapshot_sha256"] == doc["snapshot_sha256"]
    row = nominal["episodes"][0]
    assert row["first_support_step"] < row["last_hand_step"] < release.STEPS-release.TAIL
    assert row["min_tail_support_N"] > .8*nominal["weight_N"]
    assert row["tail_hand_peak_N"] <= .01
    with np.load(tmp_path/"nominal/replay.npz", allow_pickle=False) as replay:
        with np.load(src/release.SOURCE, allow_pickle=False) as archive:
            np.testing.assert_array_equal(replay["ctrl"][0], archive["u"][9317:9617].repeat(2, axis=0))
        assert replay["qpos"].shape == (1, 600, 89)
        assert replay["time_s"][0] == pytest.approx(37.270)
        assert replay["time_s"][-1] == pytest.approx(38.468)
    logs = []
    fit = release.train(snapshot, tmp_path/"fit", iterations=1, mode="fingers", on_progress=logs.append)
    assert logs == fit["history"] == json.loads((tmp_path/"fit/history.json").read_text())["history"]
    assert fit["episodes_sampled"] == 30 and fit["physics_steps"] == 18000
    assert fit["parameters"][3:] == [0., 0., 0.]
    policy = tmp_path/"fit/policy.npz"
    # Keep the product's default holdout untouched during regression checks.
    result = release.evaluate(snapshot, policy, tmp_path/"eval", seed=963)
    assert result["task_success"] is None and result["policy_sha256"] == fit["policy_sha256"]
    assert set(result["holdout_seeds"]).isdisjoint(fit["train_seeds"])
    assert result["baseline"]["n"] == result["trained"]["n"] == 5
    with np.load(tmp_path/"eval/replay.npz", allow_pickle=False) as replay:
        assert replay["qpos"].shape == (10, 600, 89)
        assert replay["forces"].shape == (10, 600, 7)
        assert replay["variant"].tolist() == ["baseline", "trained"]*5
        np.testing.assert_array_equal(replay["seed"], np.repeat(np.arange(963,968),2))
        for key in ("actuator_bias", "initial_qpos", "initial_qvel"):
            np.testing.assert_array_equal(replay[key][::2], replay[key][1::2])
        np.testing.assert_array_equal(replay["residual"][::2], 0)
        np.testing.assert_allclose(replay["ctrl"][1::2,:,6:34]-replay["ctrl"][::2,:,6:34],
                                   replay["residual"][1::2], atol=1e-12)
        assert np.ptp(replay["qpos"][::2,:,81:84], axis=0).max() > 1e-6
    (snapshot/"room.xml").write_text("<room/>")
    with pytest.raises(ValueError, match="圆桌"):
        release.baseline(snapshot, tmp_path/"invalid")
