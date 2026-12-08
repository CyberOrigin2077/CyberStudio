"""Bimanual carton unbox (open the 4 top flaps), floating wrists. phaseU_unbox_plan.md.

Right hand at x = -0.22, left hand (exact mirror) at x = +0.22, both 30 cm above the table, palms down,
fingers pointing at the carton (20 x 11 x 15 cm, long side along x, at the origin).
Each hand: 6 relative wrist actions + 20 absolute finger targets (around the open pose). 52 actions total.
Rewards are a DRAFT (see mdp.py) and must pass the U2 audit before training.
"""
from __future__ import annotations

from mjlab.actuator import XmlActuatorCfg
from mjlab.entity import EntityArticulationInfoCfg, EntityCfg
from mjlab.envs import ManagerBasedRlEnvCfg
from mjlab.envs import mdp as envs_mdp
from mjlab.envs.mdp import dr
from mjlab.envs.mdp.actions import JointPositionActionCfg, RelativeJointPositionActionCfg
from mjlab.managers.event_manager import EventTermCfg
from mjlab.managers.observation_manager import ObservationGroupCfg, ObservationTermCfg
from mjlab.managers.reward_manager import RewardTermCfg
from mjlab.managers.scene_entity_config import SceneEntityCfg
from mjlab.managers.termination_manager import TerminationTermCfg
from mjlab.scene import SceneCfg
from mjlab.sensor import ContactMatch, ContactSensorCfg
from mjlab.sim import MujocoCfg, SimulationCfg
from mjlab.tasks.velocity import mdp as vel_mdp
from mjlab.utils.noise import UniformNoiseCfg as Unoise
from mjlab.viewer import ViewerConfig

from dex_supermimic.assets.lunchbox_scene import get_table_spec
from dex_supermimic.assets.unbox_scene import get_carton_spec, get_left_hand_spec, get_right_hand_spec

from . import mdp

HAND_START = {"right": (-0.22, 0.0, 0.30), "left": (0.22, 0.0, 0.30)}
SIDES = ("right", "left")


def _open_pose(side: str) -> dict[str, float]:
    return {f"{side}_finger[2-5]_joint.*": 0.0, f"{side}_finger1_joint1": -0.3, f"{side}_finger1_joint2": -1.2,
            f"{side}_finger1_joint3": 0.0, f"{side}_finger1_joint4": 0.0, "wrist_.*": 0.0}


def _hand_cfg(side: str) -> EntityCfg:
    return EntityCfg(
        init_state=EntityCfg.InitialStateCfg(pos=HAND_START[side], rot=(1.0, 0.0, 0.0, 0.0),
                                             joint_pos=_open_pose(side), joint_vel={".*": 0.0}),
        spec_fn=get_right_hand_spec if side == "right" else get_left_hand_spec,
        articulation=EntityArticulationInfoCfg(
            actuators=(XmlActuatorCfg(target_names_expr=(".*_finger.*_joint.*", "wrist_.*")),),
            soft_joint_pos_limit_factor=0.95,
        ),
    )


def unbox_env_cfg(play: bool = False, episode_s: float = 15.0) -> ManagerBasedRlEnvCfg:
    def noisy(func, n, **params):
        return ObservationTermCfg(func=func, params=params, noise=Unoise(n_min=-n, n_max=n))

    sensors = tuple(
        ContactSensorCfg(name=f"{s}_table", primary=ContactMatch(mode="subtree", pattern="wrist_base", entity=s),
                         secondary=ContactMatch(mode="body", pattern="table", entity="table"),
                         fields=("found",), reduce="netforce", num_slots=1)
        for s in SIDES
    )
    actor = {}
    for s in SIDES:
        f = SceneEntityCfg(s, joint_names=(".*_finger.*",))
        w = SceneEntityCfg(s, joint_names=("wrist_.*",))
        actor |= {
            f"{s}_finger_pos": noisy(vel_mdp.joint_pos_rel, 0.01, asset_cfg=f),
            f"{s}_finger_vel": noisy(vel_mdp.joint_vel_rel, 0.2, asset_cfg=f),
            f"{s}_wrist_pos": noisy(vel_mdp.joint_pos_rel, 0.005, asset_cfg=w),
            f"{s}_wrist_vel": noisy(vel_mdp.joint_vel_rel, 0.05, asset_cfg=w),
            f"{s}_tips": noisy(mdp.tips_rel_carton, 0.005, side=s),
        }
    actor |= {
        "carton_pos": noisy(mdp.carton_pos, 0.005),
        "carton_rot": noisy(mdp.carton_rot6d, 0.02),
        "flap_angles": noisy(mdp.flap_angles, 0.05),
        "actions": ObservationTermCfg(func=vel_mdp.last_action),
    }
    critic = {k: ObservationTermCfg(func=v.func, params=v.params) for k, v in actor.items()}
    critic["flap_vel"] = ObservationTermCfg(func=mdp.flap_vel)
    observations = {"actor": ObservationGroupCfg(actor, enable_corruption=not play),
                    "critic": ObservationGroupCfg(critic, enable_corruption=False)}

    actions = {}
    for s in SIDES:
        actions[f"{s}_wrist"] = RelativeJointPositionActionCfg(
            entity_name=s, actuator_names=("wrist_.*",), scale={"wrist_t.*": 0.006, "wrist_r.*": 0.03})
        actions[f"{s}_fingers"] = JointPositionActionCfg(
            entity_name=s, actuator_names=(".*_finger.*",), scale=1.5, use_default_offset=True)

    events = {
        **{f"reset_{s}": EventTermCfg(func=envs_mdp.reset_joints_by_offset, mode="reset",
                                      params={"position_range": (0.0, 0.0), "velocity_range": (0.0, 0.0),
                                              "asset_cfg": SceneEntityCfg(s, joint_names=(".*",))}) for s in SIDES},
        "reset_carton": EventTermCfg(func=mdp.reset_carton, mode="reset"),
    }
    if not play:
        flaps = SceneEntityCfg("carton", geom_names=(".*",))
        events |= {
            "carton_friction": EventTermCfg(func=dr.geom_friction, mode="startup",
                params={"asset_cfg": flaps, "operation": "abs", "axes": [0], "ranges": (0.4, 0.9)}),
            # TODO(U0, after measurement): flap spring-back / damping DR, carton mass DR.
        }

    rewards = {
        "reach_r": RewardTermCfg(func=mdp.reach_flap_edge, weight=0.5, params={"side": "right", "flap": "flap_major_ny", "std": 0.15}),
        "reach_l": RewardTermCfg(func=mdp.reach_flap_edge, weight=0.5, params={"side": "left", "flap": "flap_major_py", "std": 0.15}),
        "majors": RewardTermCfg(func=mdp.majors_open_progress, weight=4.0),
        "minors": RewardTermCfg(func=mdp.minors_open_progress, weight=4.0),
        "all_open": RewardTermCfg(func=mdp.all_open, weight=6.0),
        "carton_disp": RewardTermCfg(func=mdp.carton_disp_cost, weight=-20.0),
        # audit fix 3: one-off -10 when the carton tips (rewards are scaled by step_dt = 0.02 s)
        "carton_tip_event": RewardTermCfg(func=mdp.carton_tipped_event, weight=-500.0),
        "carton_tilt": RewardTermCfg(func=mdp.carton_tilt, weight=-2.0),
        "right_table": RewardTermCfg(func=_contact_pen, weight=-1.0, params={"sensor_name": "right_table"}),
        "left_table": RewardTermCfg(func=_contact_pen, weight=-1.0, params={"sensor_name": "left_table"}),
        "action_rate": RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.02),
    }
    terminations = {
        "time_out": TerminationTermCfg(func=vel_mdp.time_out, time_out=True),
        "carton_tipped": TerminationTermCfg(func=mdp.carton_tipped),
        "carton_out": TerminationTermCfg(func=mdp.carton_out),
    }
    return ManagerBasedRlEnvCfg(
        scene=SceneCfg(terrain=None, num_envs=1, env_spacing=1.2,
                       entities={"right": _hand_cfg("right"), "left": _hand_cfg("left"),
                                 "carton": EntityCfg(spec_fn=get_carton_spec), "table": EntityCfg(spec_fn=get_table_spec)},
                       sensors=sensors),
        observations=observations, actions=actions, events=events, rewards=rewards, terminations=terminations,
        viewer=ViewerConfig(origin_type=ViewerConfig.OriginType.ASSET_BODY, entity_name="carton", body_name="carton",
                            distance=0.9, elevation=-30.0, azimuth=135.0),
        sim=SimulationCfg(nconmax=200, njmax=1500,
                          mujoco=MujocoCfg(timestep=0.005, iterations=10, ls_iterations=20, impratio=10, cone="elliptic")),
        decimation=4,
        episode_length_s=episode_s,
    )


def _contact_pen(env, sensor_name: str):
    from dex_supermimic.tasks.lunchbox.mdp import contact_found_penalty
    return contact_found_penalty(env, sensor_name=sensor_name)
