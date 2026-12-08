"""Wuji Hand 2 lunchbox task, M1 stage: grasp the lunchbox and lift/hold it.

Scene: floating 6-DoF wrist (stand-in for the arm) + palm-down Wuji Hand 2,
a static table (top at z = 0) and a 10 x 7 x 4.5 cm lunchbox.
Template: mjlab's Mjlab-Lift-Cube-Yam (Apache-2.0) physics/PPO settings.
"""

from __future__ import annotations

import math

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

from dex_supermimic.assets.lunchbox_scene import (
    LUNCHBOX_HALF_SIZE,
    get_floating_hand2_spec,
    get_lunchbox_spec,
    get_table_spec,
)

from . import mdp
from .actions import GraspSynergyActionCfg

# Synergy endpoint: the M0 scripted-grasp "closed" targets (past the contact pose,
# so closure ~= 1 keeps squeezing).
SQUEEZE_POSE = {
    **{f"right_finger{f}_joint1": 1.1 for f in range(2, 6)}, **{f"right_finger{f}_joint2": 0.0 for f in range(2, 6)},
    **{f"right_finger{f}_joint3": 1.3 for f in range(2, 6)}, **{f"right_finger{f}_joint4": 0.9 for f in range(2, 6)},
    "right_finger1_joint1": 1.0, "right_finger1_joint2": -0.4, "right_finger1_joint3": 0.9, "right_finger1_joint4": 0.8,
}

HAND_START_POS = (-0.05, 0.0, 0.20)
BOX_START_POS = (0.0, 0.0, LUNCHBOX_HALF_SIZE[2] * 1.2)  # small drop so size DR never starts in penetration

OPEN_HAND_POSE = {
    ".*_finger[2-5]_joint.*": 0.0,
    ".*_finger1_joint1": -0.3,
    ".*_finger1_joint2": -1.2,
    ".*_finger1_joint3": 0.0,
    ".*_finger1_joint4": 0.0,
    "wrist_.*": 0.0,
}

FINGER_JOINTS = (".*_finger.*",)
WRIST_JOINTS = ("wrist_.*",)


def _robot_cfg() -> EntityCfg:
    return EntityCfg(
        init_state=EntityCfg.InitialStateCfg(
            pos=HAND_START_POS, rot=(1.0, 0.0, 0.0, 0.0), joint_pos=OPEN_HAND_POSE, joint_vel={".*": 0.0}
        ),
        spec_fn=get_floating_hand2_spec,
        articulation=EntityArticulationInfoCfg(
            actuators=(XmlActuatorCfg(target_names_expr=(".*_finger.*_joint.*", "wrist_.*")),),
            soft_joint_pos_limit_factor=0.95,
        ),
    )


def _finger_sensor(k: int) -> ContactSensorCfg:
    return ContactSensorCfg(
        name=f"finger{k}_box",
        primary=ContactMatch(mode="subtree", pattern=f"right_finger{k}_link1", entity="robot"),
        secondary=ContactMatch(mode="body", pattern="lunchbox", entity="lunchbox"),
        fields=("found",),
        reduce="netforce",
        num_slots=1,
    )


def lunchbox_lift_env_cfg(
    play: bool = False,
    finger_action: str = "joint",
    finger_reward: str = "contact",
    pregrasp_prob: float = 0.4,
    inair_prob: float = 0.0,
    inair_height_range: tuple[float, float] | None = None,
    inair_over_target: bool = False,
    transport: bool = False,
    upright_weight: float = 0.0,
    arrive_max_tilt_deg: float | None = None,
    place: bool = False,
    place_level_std_deg: float | None = None,
    gentle: bool = False,
    gentle_ramp_iters: int | None = None,
    m3d: bool = False,
    m3e: bool = False,
) -> ManagerBasedRlEnvCfg:
    """Defaults reproduce lb-m1-v4. finger_action: "joint" (absolute joint targets)
    or "synergy" (closure + residuals); finger_reward: "contact" (per-finger binary
    contact) or "tipdist" (continuous fingertip-to-box distance)."""
    sensors = tuple(_finger_sensor(k) for k in range(1, 6)) + (
        ContactSensorCfg(
            name="hand_table",
            primary=ContactMatch(mode="subtree", pattern="wrist_base", entity="robot"),
            secondary=ContactMatch(mode="body", pattern="table", entity="table"),
            fields=("found",),
            reduce="netforce",
            num_slots=1,
        ),
    )

    def noisy(func, n, **params):
        return ObservationTermCfg(func=func, params=params, noise=Unoise(n_min=-n, n_max=n))

    finger = SceneEntityCfg("robot", joint_names=FINGER_JOINTS)
    wrist = SceneEntityCfg("robot", joint_names=WRIST_JOINTS)
    actor_terms = {
        "finger_pos": noisy(vel_mdp.joint_pos_rel, 0.01, asset_cfg=finger),
        "finger_vel": noisy(vel_mdp.joint_vel_rel, 0.2, asset_cfg=finger),
        "wrist_pos": noisy(vel_mdp.joint_pos_rel, 0.005, asset_cfg=wrist),
        "wrist_vel": noisy(vel_mdp.joint_vel_rel, 0.05, asset_cfg=wrist),
        "box_pos": noisy(mdp.box_pos_in_grasp_frame, 0.01),
        "box_rot": noisy(mdp.box_rot6d_in_grasp_frame, 0.05),
        "box_height": noisy(mdp.box_height_obs, 0.005),
        "actions": ObservationTermCfg(func=vel_mdp.last_action),
    }
    critic_terms = {
        **{k: ObservationTermCfg(func=v.func, params=v.params) for k, v in actor_terms.items()},
        "box_lin_vel": ObservationTermCfg(func=mdp.box_lin_vel),
        "finger_contacts": ObservationTermCfg(func=mdp.finger_contact_obs),
    }
    observations = {
        "actor": ObservationGroupCfg(actor_terms, enable_corruption=not play),
        "critic": ObservationGroupCfg(critic_terms, enable_corruption=False),
    }

    actions = {
        "wrist": RelativeJointPositionActionCfg(
            entity_name="robot",
            actuator_names=WRIST_JOINTS,
            # Actions are clipped to [-1, 1] (rl_cfg.clip_actions), so per 20 ms step the
            # wrist moves at most 6 mm / 0.03 rad: 0.3 m/s and 1.5 rad/s, arm-like speeds.
            scale={"wrist_t.*": 0.006, "wrist_r.*": 0.03},
        ),
        "fingers": JointPositionActionCfg(
            # +-2.0 rad around the open pose: targets can go past the contact angle so the
            # position servos keep squeezing (v2's +-1.4 gave a weak grip, ~16% drops).
            entity_name="robot", actuator_names=FINGER_JOINTS, scale=2.0, use_default_offset=True
        ),
    }
    if finger_action == "synergy":
        actions["fingers"] = GraspSynergyActionCfg(
            entity_name="robot", actuator_names=FINGER_JOINTS, grasp_pose=SQUEEZE_POSE, residual_scale=0.3
        )
    elif finger_action != "joint":
        raise ValueError(finger_action)

    events = {
        "reset_robot": EventTermCfg(
            func=envs_mdp.reset_joints_by_offset,
            mode="reset",
            params={"position_range": (0.0, 0.0), "velocity_range": (0.0, 0.0),
                    "asset_cfg": SceneEntityCfg("robot", joint_names=(".*",))},
        ),
        "reset_box": EventTermCfg(
            func=envs_mdp.reset_root_state_uniform,
            mode="reset",
            params={"pose_range": {"x": (-0.06, 0.08), "y": (-0.08, 0.08), "yaw": (-math.pi, math.pi)},
                    "velocity_range": {}, "asset_cfg": SceneEntityCfg("lunchbox")},
        ),
    }
    if not play:
        # v4: 40% of training episodes start with the hand already around the box
        # (ISSUE-018: v3 never discovered lifting). Evaluation pops this event.
        if pregrasp_prob > 0 or inair_prob > 0:
            events["reset_pregrasp"] = EventTermCfg(func=mdp.reset_pregrasp, mode="reset",
                params={"prob": pregrasp_prob, "open_blend": 0.5, "inair_prob": inair_prob,
                        "inair_height_range": inair_height_range, "inair_over_target": inair_over_target})
        box_geom = SceneEntityCfg("lunchbox", geom_names=("lunchbox_geom",))
        box_body = SceneEntityCfg("lunchbox", body_names=("lunchbox",))
        events |= {
            "box_friction": EventTermCfg(func=dr.geom_friction, mode="startup",
                params={"asset_cfg": box_geom, "operation": "abs", "axes": [0], "ranges": (0.5, 1.1)}),
            # Mass and inertia scale together by exp(2*alpha): 0.4x-1.67x of 150 g = 60-250 g.
            "box_mass": EventTermCfg(func=dr.pseudo_inertia, mode="startup",
                params={"asset_cfg": box_body, "alpha_range": (math.log(0.4) / 2, math.log(250 / 150) / 2)}),
            "box_size": EventTermCfg(func=dr.geom_size, mode="startup",
                params={"asset_cfg": box_geom, "operation": "scale", "axes": [0, 1, 2], "ranges": (0.85, 1.15)}),
            "box_com": EventTermCfg(func=dr.body_com_offset, mode="startup",
                params={"asset_cfg": box_body, "operation": "add", "ranges": (-0.01, 0.01)}),
            # TODO(M4): finger PD-gain DR (dr.pd_gains indexes actuator groups; needs a split XmlActuatorCfg).
        }

    rewards = {
        "reach": RewardTermCfg(func=mdp.reach_box, weight=1.0, params={"std": 0.1}),
        "finger_contact": RewardTermCfg(func=mdp.finger_contact_reward, weight=1.0)
        if finger_reward == "contact"
        else RewardTermCfg(func=mdp.fingertip_proximity_reward, weight=1.0, params={"std": 0.02}),
        "lift": RewardTermCfg(func=mdp.lift_reward, weight=5.0, params={"target_height": 0.10}),
        # v3: bonus for actually clearing the table while grasped (v2 sat in a
        # "lift one edge and drag" local optimum for ~1500 iterations).
        "lift_off": RewardTermCfg(func=mdp.lift_off_reward, weight=3.0, params={"min_height": 0.03}),
        "hold": RewardTermCfg(func=mdp.hold_reward, weight=5.0, params={"min_height": 0.08, "max_height": 0.20}),
        "hand_table": RewardTermCfg(func=mdp.contact_found_penalty, weight=-1.0, params={"sensor_name": "hand_table"}),
        "action_rate": RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.03),
        "wrist_vel": RewardTermCfg(func=vel_mdp.joint_vel_l2, weight=-0.02, params={"asset_cfg": SceneEntityCfg("robot", joint_names=WRIST_JOINTS)}),
    }

    terminations = {
        "time_out": TerminationTermCfg(func=vel_mdp.time_out, time_out=True),
        "box_out": TerminationTermCfg(func=mdp.box_out_of_bounds),
    }

    if transport:
        # M2: carry the lifted box to a place target 10-25 cm away and hold it above.
        events["reset_place_target"] = EventTermCfg(func=mdp.mark_place_target_stale, mode="reset")
        for group in (actor_terms, critic_terms):
            noise = group is actor_terms
            group["target_pos"] = noisy(mdp.target_pos_in_grasp_frame, 0.01) if noise else ObservationTermCfg(func=mdp.target_pos_in_grasp_frame)
            group["box_to_target"] = noisy(mdp.box_to_target_obs, 0.01) if noise else ObservationTermCfg(func=mdp.box_to_target_obs)
        rewards["hold"].weight = 2.0  # lifting in place must not beat carrying
        rewards["transport"] = RewardTermCfg(func=mdp.transport_reward, weight=5.0, params={"std": 0.10})
        rewards["arrive"] = RewardTermCfg(func=mdp.arrive_reward, weight=5.0, params={"tol": 0.02, "max_speed": 0.05})
        rewards["box_ang_vel"] = RewardTermCfg(func=mdp.box_ang_vel_penalty, weight=-0.05)
        if upright_weight > 0:  # M2b: keep the box level while carrying
            rewards["box_upright"] = RewardTermCfg(func=mdp.box_upright_reward, weight=upright_weight, params={"std_deg": 10.0})
        if arrive_max_tilt_deg is not None:
            rewards["arrive"].params["max_tilt_deg"] = arrive_max_tilt_deg

    if place:
        # M3 (phaseG_M3_plan.md): one policy grasps, carries, places, releases and backs off.
        # Staged progress replaces lift / hold / transport / arrive (which reward holding the box up);
        # grasp-shaping terms switch off once the box has been placed.
        assert transport, "place builds on the transport observations and target"
        rewards = {
            "reach": RewardTermCfg(func=mdp.gated_reach_box, weight=1.0, params={"std": 0.1}),
            "finger_proximity": RewardTermCfg(func=mdp.gated_fingertip_proximity, weight=1.0, params={"std": 0.02}),
            "lift_off": RewardTermCfg(func=mdp.gated_lift_off, weight=3.0, params={"min_height": 0.03}),
            "place_progress": RewardTermCfg(func=mdp.place_progress_reward, weight=5.0,
                                            params={"level_std_deg": place_level_std_deg}),
            "box_upright": RewardTermCfg(func=mdp.place_upright_reward, weight=4.0, params={"std_deg": 10.0}),
            "drop_impact": RewardTermCfg(func=mdp.drop_impact_penalty, weight=-20.0, params={"max_vz": 0.3}),
            "post_place_disturb": RewardTermCfg(func=mdp.post_place_disturb_penalty, weight=-5.0),
            "hand_table": RewardTermCfg(func=mdp.contact_found_penalty, weight=-1.0, params={"sensor_name": "hand_table"}),
            "action_rate": RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.03),
            "wrist_vel": RewardTermCfg(func=vel_mdp.joint_vel_l2, weight=-0.02, params={"asset_cfg": SceneEntityCfg("robot", joint_names=WRIST_JOINTS)}),
            "box_ang_vel": RewardTermCfg(func=mdp.box_ang_vel_penalty, weight=-0.05),
        }
        if gentle:  # M3c (phaseG_M3c_gentle_plan.md): steady grasp, lift 30 cm, soft placement, slow tempo
            rewards["place_progress"].params.update(carry_height=0.30, lower_from=0.30, require_height=0.25)
            rewards["finger_proximity"] = RewardTermCfg(func=mdp.gentle_fingertip_proximity, weight=1.0, params={"std": 0.02})
            rewards["grasp_push"] = RewardTermCfg(func=mdp.grasp_push_penalty, weight=-10.0)
            rewards["soft_touchdown"] = RewardTermCfg(func=mdp.soft_touchdown_penalty, weight=-10.0)
            rewards["drop_impact"].params["max_vz"] = 0.15  # ~1 mm free fall (audit: a 1 cm drop must lose to a slow place)
            rewards["air_release"] = RewardTermCfg(func=mdp.air_release_penalty, weight=-5.0)
            rewards["box_speed"] = RewardTermCfg(func=mdp.box_speed_penalty, weight=-2.0)
            if m3d:  # M3d (phaseG_M3d_plan.md): every later stage pays more; lift height gates stages 2-4
                rewards["place_progress"].params.update(require_height=None, gate_height=0.25, over_base=2.2)
                rewards["lift_off"] = RewardTermCfg(func=mdp.held_lift_off, weight=3.0, params={"min_height": 0.03})
            if m3e:  # M3e (phaseG_M3e_plan.md): cap the lift, lowering pays from any height and more, level box over target
                rewards["place_progress"].params.update(over_top=3.8, lower_rel=True, over_max_tilt=15.0)
                rewards["height_cap"] = RewardTermCfg(func=mdp.height_cap_penalty, weight=-4.0, params={"cap": 0.35, "per": 0.05})
            if gentle_ramp_iters:  # M3c-b: phase the new penalties in (24 env steps per PPO iteration)
                for k in ("grasp_push", "soft_touchdown", "air_release", "box_speed", "drop_impact"):
                    t = rewards[k]
                    rewards[k] = RewardTermCfg(func=mdp.ramped, weight=t.weight,
                                               params={"func": t.func, "ramp_steps": gentle_ramp_iters * 24, **(t.params or {})})

    return ManagerBasedRlEnvCfg(
        scene=SceneCfg(
            terrain=None,
            num_envs=1,
            env_spacing=1.2,
            entities={
                "robot": _robot_cfg(),
                "lunchbox": EntityCfg(init_state=EntityCfg.InitialStateCfg(pos=BOX_START_POS), spec_fn=get_lunchbox_spec),
                "table": EntityCfg(spec_fn=get_table_spec),
            },
            sensors=sensors,
        ),
        observations=observations,
        actions=actions,
        events=events,
        rewards=rewards,
        terminations=terminations,
        viewer=ViewerConfig(
            origin_type=ViewerConfig.OriginType.ASSET_BODY,
            entity_name="robot",
            body_name="wrist_base",
            distance=0.8,
            elevation=-25.0,
            azimuth=150.0,
        ),
        sim=SimulationCfg(
            nconmax=80,
            njmax=800,
            mujoco=MujocoCfg(timestep=0.005, iterations=10, ls_iterations=20, impratio=10, cone="elliptic"),
        ),
        decimation=4,  # 50 Hz control
        episode_length_s=(30.0 if m3e else 25.0 if gentle else 18.0) if place else (15.0 if transport else 12.0),  # v2 succeeded at a median 7-7.6 s of an 8 s episode; M2 adds carrying
    )
