"""Sim2Sim 测试夹具：一个不依赖上游资产的合成小模型（两根手指 + 自由方块 + 标签点）及其环境画像。"""
from __future__ import annotations

import copy

import pytest

MJCF = """
<mujoco model="s2s_toy">
  <option timestep="0.01" integrator="implicitfast"/>
  <default><joint armature="0.001" damping="0.01"/></default>
  <worldbody>
    <body name="robot/mocap_base" mocap="true" pos="0 0 0.5">
      <body name="robot/palm" pos="0 0 0">
        <geom name="robot/palm_col" type="box" size="0.05 0.05 0.01" friction="0.7 0.005 0.0001"/>
        <site name="robot/tag" pos="0 0 0.02"/>
        <body name="robot/f1" pos="0.03 0 0.01">
          <joint name="robot/j1" type="hinge" axis="0 1 0" range="-1 1"/>
          <geom name="robot/f1_col" type="capsule" fromto="0 0 0 0 0 0.04" size="0.005"/>
        </body>
        <body name="robot/f2" pos="-0.03 0 0.01">
          <joint name="robot/j2" type="hinge" axis="0 1 0" range="-1 1"/>
          <geom name="robot/f2_col" type="capsule" fromto="0 0 0 0 0 0.04" size="0.005"/>
        </body>
      </body>
    </body>
    <body name="object/cube" pos="0 0 0.532">
      <freejoint name="object/cube_freejoint"/>
      <geom name="object/cube" type="box" size="0.02 0.02 0.02" mass="0.05"/>
    </body>
  </worldbody>
  <actuator>
    <position name="robot/j1_act" joint="robot/j1" kp="2" kv="0.05"/>
    <position name="robot/j2_act" joint="robot/j2" kp="2" kv="0.05"/>
  </actuator>
</mujoco>
"""

PROFILE = {
    "schema_version": "Sim2SimEnvProfile.v1",
    "timing": {"physics_dt": 0.01, "decimation": 2, "control_dt": 0.02, "control_hz": 50, "max_episode_steps": 50},
    "robot": {"joint_names": ["robot/j1", "robot/j2"], "qpos_adr": [0, 1], "dof_adr": [0, 1], "ctrl_ids": [0, 1],
              "default_joint_pos": [0.1, -0.1], "soft_joint_pos_limits": [[-0.9, 0.9], [-0.9, 0.9]], "mocap_id": 0,
              "default_root_pos": [0.0, 0.0, 0.5], "default_root_quat": [1.0, 0.0, 0.0, 0.0]},
    "object": {"body": "object/cube", "joint": "object/cube_freejoint", "qpos_adr": 2, "dof_adr": 2,
               "default_pos": [0.0, 0.0, 0.532], "default_quat": [1.0, 0.0, 0.0, 0.0]},
    "controller": {"type": "joint_position_offset_ema", "action_scale": 0.5, "ema_alpha": 0.3, "warmup_steps": 3,
                   "encoder_bias": [0.0, 0.0]},
    "observation": {"terms": [
        {"name": "q", "func": "joint_pos_limit_normalized", "dim": 2, "history": 3},
        {"name": "qerr", "func": "joint_pos_target_error", "dim": 2, "history": 3},
        {"name": "p", "func": "cube_pos_in_tag", "dim": 3, "history": 3},
        {"name": "o", "func": "goal_rot_err_6d", "dim": 6, "history": 3},
        {"name": "a", "func": "previous_raw_action", "dim": 2, "history": 3}], "dim": 45},
    "task_logic": {"tag_site": "robot/tag", "palm_body": "robot/palm", "success_threshold": 0.2,
                   "success_hold_steps": 2, "goal_switch_delay": 3, "min_goal_steps": 0,
                   "cage": {"bodies": ["robot/palm", "robot/f1", "robot/f2"], "margin": 0.01, "up_margin": 0.03,
                            "up_axis": 2, "decay": 0.5, "max_count": 10.0, "max_outside_steps": 3}},
    "reset": {"events": [], "joint_offset_low": [0.0, 0.0], "joint_offset_high": [0.0, 0.0]},
    "contact_sensors": [],
}


@pytest.fixture()
def toy(tmp_path):
    p = tmp_path / "toy.xml"
    p.write_text(MJCF)
    return p, copy.deepcopy(PROFILE)
