"""F501 chair: synthetic gate tests and opt-in 3.17 CPU replay verification."""
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from f501_lab import chair_session as c


def test_chair_fixed_support_requires_correct_side():
    q = np.zeros((736, 88)); q[:, 81] = .35; q[:, 84] = 1.
    load = np.zeros((14720, 5))
    load[6000:11120, [0, 1, 3, 4]] = 3.
    def score():
        return c._score(q, load, np.zeros(3), np.array([.35, 0., 0.]), local=False)
    assert score()["success"] and score()["core_supported_steps"] == 5120
    load[6100, 4] = 1.
    assert score()["core_any_hand_rate"] == 1.
    assert "armrest_support_gap" in score()["violations"] and score()["support_gap_steps"] == 1
    load[6100, 4] = 3.
    load[6101, 2] = .4
    assert "nonhand_contact" in score()["violations"]
    load[6101, 2] = 0.
    load[-1000, 0] = .02
    assert "hands_not_released" in score()["violations"]
    load[-1000, 0] = 0.
    q[-1, 81] = .348
    assert "drift" in score()["violations"]
    q[:, 81] = -.35
    assert "short_pull" in score()["violations"]


def test_feedback_uses_load_and_respects_phase():
    w = np.zeros(12); w[0] = .016; w[10] = .011
    prev = np.zeros(6)
    unloaded, loaded = np.zeros(2), np.ones(2)*25
    assert c.feedback(w, c.FORK, unloaded, prev)[0] > 0
    np.testing.assert_array_equal(c.feedback(w, c.FORK, loaded, prev), prev)
    assert c.feedback(w, c.END, loaded, prev)[4] > 0
    np.testing.assert_array_equal(c.feedback(w, c.END, unloaded, prev), prev)


def test_invalid_inputs_refused_before_running(tmp_path):
    with pytest.raises(ValueError):
        c.train(tmp_path, tmp_path, seed=911)
    with pytest.raises(ValueError):
        c.evaluate(tmp_path, tmp_path, tmp_path, seed=17)
    with pytest.raises(ValueError):
        c.train(tmp_path, tmp_path, mode="change_mass")
    with pytest.raises(ValueError):
        c.prepare(tmp_path, tmp_path / "new")
    (tmp_path / "manifest.json").write_text('{"protocol":"untrusted"}')
    with pytest.raises(ValueError):
        c._verify(tmp_path)


def test_replay_data_contract():
    if not os.environ.get("F501_CHAIR_RECORDS"):
        pytest.skip("可用 F501_CHAIR_RECORDS 指向 baseline、fit、eval 的本机实验目录")
    root = Path(os.environ["F501_CHAIR_RECORDS"])
    for name in ("baseline", "eval"):
        folder = root / name
        report = json.loads((folder / "report.json").read_text())
        assert report["evidence_kind"] == "sim" and report["task_success"] is None
        assert report["replay_sha256"] == c._sha(folder / "replay.npz")
        with np.load(folder / "replay.npz", allow_pickle=False) as z:
            q, forces = z["qpos"], z["forces_1khz"]
            assert q.shape[1:] == (736, 88) and forces.shape[1:] == (14720, 5)
            np.testing.assert_array_equal(forces[:, 19::20], z["forces"])
            for i, row in enumerate(report["episodes"]):
                assert row["core_supported_steps"] == int((forces[i,6000:11120,3:] > 1.).all(axis=1).sum())
                assert row["last_second_peak_n"] == forces[i,-1000:,:2].max()
                assert row["nonhand_peak_n"] == forces[i,:,2].max()
                assert row["shift_mm"] == pytest.approx(np.linalg.norm(q[i,-1,81:83]-z["initial_qpos"][i,81:83])*1000)
            if name == "eval":
                assert z["variant"].tolist() == ["baseline","trained"]*5
                assert len(set(report["train_seeds"]) & set(report["holdout_seeds"])) == 0
                for key in ("seed","initial_qpos","initial_qvel","actuator_bias"):
                    np.testing.assert_array_equal(z[key][::2], z[key][1::2])
                np.testing.assert_allclose(q[::2,:510], q[1::2,:510], atol=1e-12, rtol=0.)
                assert np.any(z["ctrl"][::2] != z["ctrl"][1::2])
                assert report["policy_sha256"] == c._sha(root/"fit"/"policy.npz")


@pytest.mark.physics
def test_independent_reintegration(tmp_path):
    if not (os.environ.get("F501_CHAIR_RECORDS") and os.environ.get("F501_CHAIR_PYTHON")):
        pytest.skip("需要本机实验材料及独立 MuJoCo 3.17.0 环境")
    # A fresh MjData integrates the saved feedback controls without branching
    # or accessing the historical trajectory. No policy inference is used.
    code = """
import sys
from pathlib import Path
import numpy as np
import mujoco as mj
from f501_lab import chair_session as c
root = Path(sys.argv[1])
plant = c.Plant(root/'snapshot')
m, data = plant.m, mj.MjData(plant.m)
with np.load(root/'eval'/'replay.npz', allow_pickle=False) as z:
    data.mocap_pos[:] = plant.data['table_pos']
    data.mocap_quat[:] = plant.data['table_quat']
    data.qpos[:] = z['initial_qpos'][1]
    data.qvel[:] = z['initial_qvel'][1]
    poses = []
    for i, u in enumerate(z['ctrl'][1]):
        m.geom_solref[[115,124],0] = .005 + .015*max(0.,1-i/500)**2
        data.ctrl[:] = u
        mj.mj_step(m, data)
        if i%20 == 19:
            poses.append(data.qpos.copy())
    np.testing.assert_allclose(poses,z['qpos'][1],atol=1e-9,rtol=1e-9)
"""
    src = Path(__file__).resolve().parents[2] / "src"
    subprocess.run([os.environ["F501_CHAIR_PYTHON"], "-B", "-c", code, os.environ["F501_CHAIR_RECORDS"]],
                   cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(src)}, check=True, timeout=180)
