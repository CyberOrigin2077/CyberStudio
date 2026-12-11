"""ego 触觉流程第一个训练任务（2026-12-11）：3204-2 喷瓶段，右手单手拿起-举着-放回。
场景只有：浮动手腕 cyberDex 右手（手指伺服 x10，同拆箱抓握）+ 自由刚体瓶子（估计尺寸，未量）+ 桌面（z=0）。
参考 data/ref_spray.npz 由 scripts/ego/make_spray_ref.py 从 spray_ref_fix.npz（触觉切段 + 触觉门控物体位姿 +
重定向 + 触觉约束重解）生成；参考接触 = 手套触觉（每指）。奖励/终止全部来自 track_mdp（通用）。"""
from __future__ import annotations

import json
import numpy as np
import mujoco
import torch
from mjlab.actuator import XmlActuatorCfg
from mjlab.entity import EntityArticulationInfoCfg, EntityCfg
from mjlab.envs import ManagerBasedRlEnvCfg
from mjlab.envs import mdp as envs_mdp
from mjlab.managers.event_manager import EventTermCfg
from mjlab.managers.observation_manager import ObservationGroupCfg, ObservationTermCfg
from mjlab.managers.scene_entity_config import SceneEntityCfg
from mjlab.managers.termination_manager import TerminationTermCfg
from mjlab.scene import SceneCfg
from mjlab.sensor import ContactMatch, ContactSensorCfg
from mjlab.sim import MujocoCfg, SimulationCfg
from mjlab.tasks.velocity import mdp as vel_mdp
from mjlab.utils.noise import UniformNoiseCfg as Unoise
from mjlab.viewer import ViewerConfig

from dex_supermimic.assets import cyberdex as cdx
from dex_supermimic.assets.lunchbox_scene import get_table_spec
from . import objects, track_mdp as tm

REF = "ref_spray.npz"


def _meta():
    return json.loads(str(np.load(tm.DATA / REF)["meta"]))


def _hand_spec():
    spec = cdx.get_floating_cyberdex_spec("right", hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})
    cdx._scale_finger_servos(spec, cdx.LEFT_CLAMP_KP_SCALE, cdx.LEFT_CLAMP_FORCE_SCALE)
    # 手腕伺服 kp x WRIST_KP(30)、kv x WRIST_KV(5)：x10/x3 剩 13 mm，x30/x5 剩 10 mm，x100/x10 剩 8 mm（其余是动作 EMA 延迟）；原因： 零残差时手腕铰链滞后 11°、平移 2 cm（kv/kp = 0.1 s，参考手腕转得快），
    # 真机手腕在机械臂上，按参考走的能力远强于这里的浮动手腕（2026-12-11）
    import os
    g = float(os.environ.get("WRIST_KP", 30)); dv = float(os.environ.get("WRIST_KV", 5))
    for a in spec.actuators:
        if a.name.startswith("wrist_"):
            a.gainprm[0] *= g; a.biasprm[1] *= g; a.biasprm[2] *= dv; a.forcerange = [a.forcerange[0] * g, a.forcerange[1] * g]
    return spec


def _bottle_spec():
    m = _meta(); RB, HB, hx, hy, hz = m["bottle"]; M, mu = m["mass"], m["mu"]
    spec = mujoco.MjSpec(); b = spec.worldbody.add_body(name="bottle"); b.add_freejoint()
    b.add_geom(name="bottle_body", type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[RB, HB / 2, 0], pos=[0, 0, HB / 2], mass=M * 0.85,
               friction=[mu, 0.005, 0.0001], rgba=[0.7, 0.85, 1.0, 0.7], condim=4)
    b.add_geom(name="bottle_head", type=mujoco.mjtGeom.mjGEOM_BOX, size=[hx, hy, hz], pos=[0, 0, HB + hz], mass=M * 0.15,
               friction=[mu, 0.005, 0.0001], rgba=[1, 1, 1, 1], condim=4)
    return spec


class RigidObject:
    """Rigid object without internal state (track: state = 0, internal = 0); start = env frame origin unless set."""
    entity = "bottle"

    @staticmethod
    def state(env):
        return torch.zeros(env.num_envs, 1, device=env.device)

    @staticmethod
    def obs(env):
        return torch.zeros(env.num_envs, 0, device=env.device)

    @staticmethod
    def start_pos(env):
        if not hasattr(env, "_obj_start"):
            p = torch.tensor(np.load(tm.DATA / REF)["obj_pose"][0, :3], dtype=torch.float32, device=env.device)
            env._obj_start = p.repeat(env.num_envs, 1)
        return env._obj_start

    @staticmethod
    def set_pose(env, env_ids, root_w, pos_env):
        env.scene["bottle"].write_root_state_to_sim(root_w, env_ids=env_ids)

    @staticmethod
    def restore(env, env_ids, internal):
        pass


objects._ADAPTERS["rigid_bottle"] = RigidObject


def spray_scene_cfg(play: bool = False, episode_s: float = 26.0) -> ManagerBasedRlEnvCfg:
    m = _meta()
    hand = EntityCfg(init_state=EntityCfg.InitialStateCfg(pos=tuple(m["hand_base"]), rot=(1.0, 0.0, 0.0, 0.0),
                                                          joint_pos={".*": 0.0}, joint_vel={".*": 0.0}),
                     spec_fn=_hand_spec,
                     articulation=EntityArticulationInfoCfg(actuators=(XmlActuatorCfg(target_names_expr=(".*_finger.*_joint.*", "wrist_.*")),),
                                                            soft_joint_pos_limit_factor=0.95))
    sensors = tuple(ContactSensorCfg(name=f"right_f{i}_obj", primary=ContactMatch(mode="subtree", pattern=f"right_finger{i}_link1", entity="right"),
                                     secondary=ContactMatch(mode="subtree", pattern="bottle", entity="bottle"),
                                     fields=("found",), reduce="netforce", num_slots=1) for i in range(1, 6))
    def noisy(func, n, **params):
        return ObservationTermCfg(func=func, params=params, noise=Unoise(n_min=-n, n_max=n))
    f = SceneEntityCfg("right", joint_names=(".*_finger.*",)); w = SceneEntityCfg("right", joint_names=("wrist_.*",))
    actor = {"right_finger_pos": noisy(vel_mdp.joint_pos_rel, 0.01, asset_cfg=f), "right_finger_vel": noisy(vel_mdp.joint_vel_rel, 0.2, asset_cfg=f),
             "right_wrist_pos": noisy(vel_mdp.joint_pos_rel, 0.005, asset_cfg=w), "right_wrist_vel": noisy(vel_mdp.joint_vel_rel, 0.05, asset_cfg=w),
             "actions": ObservationTermCfg(func=vel_mdp.last_action)}
    critic = {k: ObservationTermCfg(func=v.func, params=v.params) for k, v in actor.items()}
    return ManagerBasedRlEnvCfg(
        scene=SceneCfg(terrain=None, num_envs=1, env_spacing=1.2,
                       entities={"right": hand, "bottle": EntityCfg(spec_fn=_bottle_spec), "table": EntityCfg(spec_fn=get_table_spec)},
                       sensors=sensors),
        observations={"actor": ObservationGroupCfg(actor, enable_corruption=not play), "critic": ObservationGroupCfg(critic, enable_corruption=False)},
        actions={}, events={}, rewards={},
        terminations={"time_out": TerminationTermCfg(func=vel_mdp.time_out, time_out=True), "nan_guard": TerminationTermCfg(func=envs_mdp.nan_detection)},
        viewer=ViewerConfig(origin_type=ViewerConfig.OriginType.ASSET_BODY, entity_name="bottle", body_name="bottle", distance=0.8, elevation=-25.0, azimuth=200.0),
        sim=SimulationCfg(nconmax=200, njmax=1500, mujoco=MujocoCfg(timestep=0.005, iterations=10, ls_iterations=20, impratio=10, cone="elliptic")),
        decimation=4, episode_length_s=episode_s)


def track_spray_cfg(play: bool = False, episode_s: float = 26.0, still: float = 2.0,
                    wrist_scale=(("wrist_t.*", 0.005), ("wrist_r.*", 0.03)), finger_scale: float = 0.3, action_l2: float = 0.5):
    from mjlab.managers.reward_manager import RewardTermCfg
    from .track_cfg import _track
    cfg = spray_scene_cfg(play=play, episode_s=episode_s)
    cfg.actions = {"right_wrist": tm.ResidualJointPositionActionCfg(entity_name="right", actuator_names=("wrist_.*",), use_default_offset=False, scale=dict(wrist_scale)),
                   "right_fingers": tm.ResidualJointPositionActionCfg(entity_name="right", actuator_names=(".*_finger.*",), use_default_offset=False, scale=finger_scale)}
    cfg = _track(cfg, play, REF, still, ("right_finger_pos", "right_finger_vel", "right_wrist_pos", "right_wrist_vel", "actions"))
    if action_l2 > 0:
        cfg.rewards["action_l2"] = RewardTermCfg(func=tm.action_l2, weight=-action_l2)
    return cfg
