"""独立小场景。实际计算几何接触，测试结果只说明检查器行为。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from physdiag import events
from physdiag import f501_acceptance as audit
from physdiag.adapter import preset

WORLD, TASK = audit.TRACKS
CHAIR, IGNITE = "02_chair", "01_ignite"


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """按 Apollo 的 qpos 排列构造最小可运动场景，保持左右接触区域和帧号不变。"""
    dummy = '<body><joint/><geom size=".01" contype="0" conaffinity="0"/></body>'
    xml = f"""<mujoco><worldbody>
      <geom name="long_table_top" type="box" size=".5 .5 .02" pos="5 0 0"/>
      <body name="room_table" pos="1 0 0"><geom type="box" size=".5 .5 .02"/></body>
      <body name="c1" pos="1.1 0 .032"><geom size=".01"/>
        <site name="wick3"/><site name="wick2"/><site name="wick1"/>
      </body>
      <body name="base_link"><freejoint/><geom size=".01"/>
        <body name="L_P2" pos="0 .2 -.8"><geom size=".023"/></body>
        <body name="R_P2" pos="0 -.2 -.8"><joint type="slide" axis="0 -1 0"/><geom size=".023"/></body>
        <body name="l_knee_fe_link" pos="0 .2 -.5"><geom size=".02"/></body>
        <body name="L_P3" pos="0 0 .2"><geom size=".02"/></body>
        <body name="L_P9" pos="1.025 0 -.968"><geom size=".01"/></body>
        <body name="L_P13" pos="0 0 .3"><geom size=".02"/></body>
        {dummy * 73}
      </body>
      <body name="igniter"><freejoint/><geom size=".01"/><site name="ignition_tip" pos=".1 0 0"/>
        <geom name="guard_arch" size=".005" pos="-.06 0 0"/>
        <body name="slider" pos=".02 0 0"><joint name="trigger_slide" type="slide"/>
          <geom name="trigger_contact_0" size=".005"/>
        </body>
      </body>
      <body name="chair0"><freejoint/>
        <geom type="box" size=".1 .03 .01" pos="0 .2 .17"/>
        <geom type="box" size=".1 .03 .01" pos="0 -.2 .17"/>
      </body>
    </worldbody></mujoco>"""
    (tmp_path / "scene.xml").write_text(xml)
    manifest = dict(scene="scene.xml", scene_id="F501", objects={"chair0": "chair0", "igniter": "igniter"},
                    reference=dict(aligned="sequence.npz", optional_ik="seed.npz"))
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    frames = np.arange(1240, 1381)
    n = len(frames)
    q = np.zeros((n, 81))
    q[:, 0] = np.minimum(1, np.arange(n) / 121) * .35
    q[:, 2:4] = 1
    q[:3, 7] = .3  # 三帧单手
    q[122:, 2] += .4  # 从 F1362 起松手
    np.savez(tmp_path / "seed.npz", apollo_qpos=q)
    world = np.tile(np.eye(4), (n, 2, 1, 1))
    world[:, 0, 0, 3] = q[:, 0]
    world[:, 1, :3, 3] = [1, 0, .032]  # 离圆桌 2 mm
    adjusted = world.copy()
    adjusted[:, 0, 0, 3] *= -1  # 同等长度的反向运动
    adjusted[:, 1, 1, 3] += .2
    np.savez(tmp_path / "sequence.npz", frame=frames, seconds=np.arange(n) / 30,
             object_names=["chair0", "igniter"], T_world_object=world, T_task_object=adjusted,
             tactile_signal=np.zeros((n, 2, 11)), tactile_valid=np.ones((n, 2, 11), bool),
             press_hint=np.zeros(n), foot_contact=np.zeros((n, 2)))
    target = np.eye(4)
    target[0, 3] = .35
    for key in [CHAIR, IGNITE]:
        windows = [dict(first=1240, last=1361, action="握两侧扶手拉出椅子"),
                   dict(first=1362, last=1380, action="放置、松手、退出")]
        task = dict(id=key, scene_id="F501", sequence_slice=[0, n],
                    T_world_target=target.tolist(), reference_windows=windows)
        path = tmp_path / "tasks" / key
        path.mkdir(parents=True)
        (path / "task.json").write_text(json.dumps(task))
    return tmp_path


def test_five_bilateral_then_114_empty_is_not_acceptance(package):
    variants = [dict(type="shift_base", world_mm=[-320, 250, 0], source_frames=[1248, 1380])]
    tr = audit.load_trace(package, CHAIR, object_track=WORLD, variants=variants)
    original = preset("f501-apollo/02_chair")
    old = events.run(tr, original)
    assert original["version"] == "0.2.0" and old["order"]["ok"] and old["earliest_failure"] is None
    out = audit.assess_trace(tr, object_track=WORLD)
    assert out["evidence"] == "fixture" and out["status"] == "unknown"
    assert "both_armrests_loaded" in out["unknown"] and "chair_stable" in out["unknown"]
    assert "pull_window_without_armrest_contact" in out["issues"]
    obs = out["observations"]
    assert obs["armrest_contact_frames"] == dict(both=5, one=3, zero=114)
    assert obs["longest_both_frames"] == 5 and obs["longest_zero_frames"] == obs["no_hand_chair_frames"] == 114
    assert obs["leg_contact_frames"] == 0


def test_two_tracks_and_opposite_pull(package):
    result = audit.evaluate_both(package, CHAIR)
    json.dumps(result, allow_nan=False)
    a, b = result[WORLD], result[TASK]
    assert a["status"] == "unknown" and b["status"] == "failed"
    assert "no_outward_progress" in b["failures"]
    assert a["observations"]["horizontal_mm"] == pytest.approx(b["observations"]["horizontal_mm"])
    assert a["observations"]["target_progress_mm"] == pytest.approx(350)
    assert b["observations"]["target_progress_mm"] == pytest.approx(-350)
    assert a["observations"]["post_release_max_drift_mm"] == 0
    assert "chair_stable" in a["unknown"] and a["object_track"] != b["object_track"]


def test_upright_release_tail_and_recontact(package):
    v = dict(type="shift_object", body="chair0", local_mm=[0, 0, 120], source_frames=[1379, 1380])
    out = audit.evaluate(package, CHAIR, object_track=WORLD, variants=[v])
    obs = out["observations"]
    assert obs["final_separation_frame"] == 1362
    assert obs["post_release_max_drift_mm"] == pytest.approx(120)
    assert "chair_stable" in out["unknown"]
    tr = audit.load_trace(package, CHAIR, object_track=WORLD)
    tr.qpos[-1, 2] -= .4
    again = audit.assess_trace(tr, object_track=WORLD)
    assert again["observations"]["post_release_max_drift_mm"] is None
    assert "hand_chair_contact_at_end" in again["issues"]
    tr.qpos[-1, -4:] = [0, 1, 0, 0]
    inverted = audit.assess_trace(tr, object_track=WORLD)
    assert inverted["status"] == "failed" and inverted["observations"]["max_tilt_deg"] == pytest.approx(180)
    assert "chair_up_axis_horizontal_or_inverted" in inverted["failures"]


def test_leg_contact_does_not_establish_force_or_compensation(package):
    v = dict(type="shift_base", world_mm=[0, 0, -305], source_frames=[1240, 1242])
    out = audit.evaluate(package, CHAIR, object_track=WORLD, variants=[v])
    assert out["observations"]["leg_contact_frames"] == 3
    assert "leg_chair_contact" in out["issues"] and "leg_compensation" in out["unknown"]
    assert out["status"] == "unknown"


def test_slider_contact_proximity_and_table_gap_remain_distinct(package):
    pred = np.zeros((141, 81))
    pred[:, 2:4] = 1
    world, task = audit.evaluate_both(package, IGNITE, prediction=pred).values()
    obs = world["observations"]
    assert obs["slider_contact_first_frame"] == 1240
    assert task["observations"]["slider_contact_first_frame"] is None
    assert obs["guard_contact_first_frame"] is None
    assert obs["wick_proximity_first_frame"]["wick3"] == 1240
    assert obs["table_contact_frames"] == 0 and obs["table_proximity_proxy_first_frame"] == 1362
    assert {"slider_force", "trigger_stroke", "index_in_aperture", "wick3", "table_support", "stable"} <= set(world["unknown"])
    assert world["status"] == "unknown" and world["robot_track"] == "prediction"
    assert np.all(pred[:, 2:4] == 1)


def test_cannot_relabel_or_silently_switch_tracks(package):
    tr = audit.load_trace(package, CHAIR, object_track=WORLD)
    with pytest.raises(ValueError, match="object_track"):
        audit.assess_trace(tr, object_track=TASK)
    with pytest.raises(ValueError, match="prediction"):
        audit.evaluate(package, CHAIR, object_track=TASK, prediction=tr.qpos)
    path = package / "sequence.npz"
    with np.load(path, allow_pickle=False) as z:
        items = {k: z[k] for k in z.files if k != TASK}
    np.savez(path, **items)
    with pytest.raises(ValueError, match=TASK):
        audit.evaluate_both(package, CHAIR)


def test_horizontal_motion_is_not_counted_as_rising(package):
    tr = audit.load_trace(package, IGNITE, object_track=TASK)
    tr.windows.append(dict(name="左手取枪并调整抓姿", first=0, last=15))
    tr.qpos[1:, 83] += .010
    tr.qpos[:, 81] += np.arange(len(tr.qpos)) * .002
    result = audit.assess_trace(tr, object_track=TASK)
    assert result["observations"]["no_hand_motion_proxy_frames"] == 15
    assert result["observations"]["no_hand_rising_proxy_frames"] == 1
    assert "motion_without_left_hand_contact" in result["issues"]
