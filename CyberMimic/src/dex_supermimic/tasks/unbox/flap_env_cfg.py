"""Flap opening, route A (phaseF_flap_routeA_plan.md): two empty cyberDexV1 hands (floating wrists) above the measured
carton (18.7 x 11 x 13 cm, 4 hinged top flaps, tape already cut so the majors rest at ~30 deg). Hands come from the
two ends like the demo: right hand at -x with fingers +x, left hand at +x with fingers -x, palms down.

This is the scene only (observations / actions / events for scripting and as the base of the track task); every
reward and termination of the trained task comes from tasks.track."""
from __future__ import annotations

import numpy as np
from mjlab.actuator import XmlActuatorCfg
from mjlab.entity import EntityArticulationInfoCfg, EntityCfg
from mjlab.envs import ManagerBasedRlEnvCfg
from mjlab.envs import mdp as envs_mdp
from mjlab.envs.mdp import dr
from mjlab.envs.mdp.actions import JointPositionActionCfg, RelativeJointPositionActionCfg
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
from dex_supermimic.assets.unbox_scene import get_carton_spec

from . import mdp as um

SIDES = ("right", "left")
FLAP_START = {"right": (-0.22, 0.0, 0.30), "left": (0.22, 0.0, 0.30)}
_RZ180 = np.diag([-1.0, -1.0, 1.0])
ATTACH = {"right": cdx.PALM_DOWN_QUAT, "left": cdx._quat(_RZ180 @ cdx._PALM_DOWN)}  # left fingers -x


def _flap_hand_spec(side: str):
    spec = cdx.get_floating_cyberdex_spec(side, attach_quat=ATTACH[side])
    # phaseC (2026-12-10): FLAP_LEFT_STRONG=1 gives the left hand the clamp-strength finger servos of the connect scene,
    # to record a flap reference that replays there (the x10 servos pushed a major open early on the old reference)
    if side == "left" and __import__("os").environ.get("FLAP_LEFT_STRONG") == "1":
        cdx._scale_finger_servos(spec, cdx.LEFT_CLAMP_KP_SCALE, cdx.LEFT_CLAMP_FORCE_SCALE)
    return spec


def _hand(side: str) -> EntityCfg:
    return EntityCfg(
        init_state=EntityCfg.InitialStateCfg(pos=FLAP_START[side], rot=(1.0, 0.0, 0.0, 0.0),
                                             joint_pos={f"{side}_finger.*": 0.0, "wrist_.*": 0.0}, joint_vel={".*": 0.0}),
        spec_fn=lambda: _flap_hand_spec(side),
        articulation=EntityArticulationInfoCfg(actuators=(XmlActuatorCfg(target_names_expr=(".*_finger.*_joint.*", "wrist_.*")),),
                                               soft_joint_pos_limit_factor=0.95),
    )


def finger_contact_sensors(hands=SIDES, obj: str = "carton"):
    return tuple(ContactSensorCfg(name=f"{h}_f{i}_obj", primary=ContactMatch(mode="subtree", pattern=f"{h}_finger{i}_link1", entity=h),
                                  secondary=ContactMatch(mode="subtree", pattern=obj, entity=obj),
                                  fields=("found",), reduce="netforce", num_slots=1)
                 for h in hands for i in range(1, 6))


def flap_env_cfg(play: bool = False, episode_s: float = 20.0) -> ManagerBasedRlEnvCfg:
    def noisy(func, n, **params):
        return ObservationTermCfg(func=func, params=params, noise=Unoise(n_min=-n, n_max=n))

    sensors = finger_contact_sensors() + tuple(
        ContactSensorCfg(name=f"{s}_table", primary=ContactMatch(mode="subtree", pattern="wrist_base", entity=s),
                         secondary=ContactMatch(mode="body", pattern="table", entity="table"),
                         fields=("found",), reduce="netforce", num_slots=1) for s in SIDES)
    actor = {}
    for s in SIDES:
        f = SceneEntityCfg(s, joint_names=(".*_finger.*",)); w = SceneEntityCfg(s, joint_names=("wrist_.*",))
        actor |= {f"{s}_finger_pos": noisy(vel_mdp.joint_pos_rel, 0.01, asset_cfg=f),
                  f"{s}_finger_vel": noisy(vel_mdp.joint_vel_rel, 0.2, asset_cfg=f),
                  f"{s}_wrist_pos": noisy(vel_mdp.joint_pos_rel, 0.005, asset_cfg=w),
                  f"{s}_wrist_vel": noisy(vel_mdp.joint_vel_rel, 0.05, asset_cfg=w)}
    actor |= {"carton_pos": noisy(um.carton_pos, 0.005), "carton_rot": noisy(um.carton_rot6d, 0.02),
              "flap_angles": noisy(um.flap_angles, 0.05), "actions": ObservationTermCfg(func=vel_mdp.last_action)}
    critic = {k: ObservationTermCfg(func=v.func, params=v.params) for k, v in actor.items()}
    observations = {"actor": ObservationGroupCfg(actor, enable_corruption=not play),
                    "critic": ObservationGroupCfg(critic, enable_corruption=False)}
    actions = {}
    for s in SIDES:
        actions[f"{s}_wrist"] = RelativeJointPositionActionCfg(entity_name=s, actuator_names=("wrist_.*",),
                                                               scale={"wrist_t.*": 0.006, "wrist_r.*": 0.03})
        actions[f"{s}_fingers"] = JointPositionActionCfg(entity_name=s, actuator_names=(".*_finger.*",), scale=1.5, use_default_offset=True)
    events = {
        **{f"reset_{s}": EventTermCfg(func=envs_mdp.reset_joints_by_offset, mode="reset",
                                      params={"position_range": (0.0, 0.0), "velocity_range": (0.0, 0.0),
                                              "asset_cfg": SceneEntityCfg(s, joint_names=(".*",))}) for s in SIDES},
        "reset_carton": EventTermCfg(func=um.reset_carton, mode="reset",
                                     params={"major_rest_jitter": 0.0 if play else 0.1,
                                             **({"xy_range": 0.0, "yaw_range": 0.0} if play else {})}),
    }
    if not play:
        events["carton_friction"] = EventTermCfg(func=dr.geom_friction, mode="startup",
            params={"asset_cfg": SceneEntityCfg("carton", geom_names=(".*",)), "operation": "abs", "axes": [0], "ranges": (0.4, 0.9)})
    terminations = {"time_out": TerminationTermCfg(func=vel_mdp.time_out, time_out=True),
                    "nan_guard": TerminationTermCfg(func=envs_mdp.nan_detection)}
    return ManagerBasedRlEnvCfg(
        scene=SceneCfg(terrain=None, num_envs=1, env_spacing=1.2,
                       entities={"right": _hand("right"), "left": _hand("left"),
                                 "carton": EntityCfg(spec_fn=get_carton_spec), "table": EntityCfg(spec_fn=get_table_spec)},
                       sensors=sensors),
        observations=observations, actions=actions, events=events, rewards={}, terminations=terminations,
        viewer=ViewerConfig(origin_type=ViewerConfig.OriginType.ASSET_BODY, entity_name="carton", body_name="carton",
                            distance=0.9, elevation=-30.0, azimuth=135.0),
        sim=SimulationCfg(nconmax=300, njmax=2000,
                          mujoco=MujocoCfg(timestep=0.005, iterations=10, ls_iterations=20, impratio=10, cone="elliptic")),
        decimation=4,
        episode_length_s=episode_s,
    )
