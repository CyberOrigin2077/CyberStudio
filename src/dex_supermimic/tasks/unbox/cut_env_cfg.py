"""Tape cut (phaseK_cut_plan.md): left hand holds the carton, right hand (knife fixed in the palm) cuts the tape
along the top seam from +x to -x. Floating wrists; carton closed (flaps taped shut at 0)."""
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

from dex_supermimic.assets.knife_scene import RIGHT_GRIP_POSE, get_right_knife_hand_spec, get_taped_carton_spec
from dex_supermimic.assets.lunchbox_scene import get_table_spec
from dex_supermimic.assets.unbox_scene import get_left_hand_spec
from dex_supermimic.assets import cyberdex as cdx

from . import cut_mdp as cm
from . import demo_mdp as dm
from . import mdp as um
from .env_cfg import HAND_START, _contact_pen, _open_pose


# Right hand starts 6 cm higher: with the 45 deg knife the tip began 1.4 cm above the tape at x=-7 cm and an idle
# knife sagged into the slot and "cut" a cell (2026-12-08).
_START = {"left": HAND_START["left"], "right": (HAND_START["right"][0], HAND_START["right"][1], HAND_START["right"][2] + 0.06)}


def _hand(side: str, hand: str = "wuji") -> EntityCfg:
    """hand="wuji": Wuji Hand 2 (mirrored left); hand="cyberdex": company tendon hand cyberDexV1 (phaseK2 D0: joint
    position servos, no tendon transmission; right = URDF, left = mirror; vertical knife in a hammer grip)."""
    if hand == "cyberdex_connect":  # phaseC (2026-12-10): shared bases for cut -> flap, knife is its own entity
        if side == "right":
            pose, fn = {**cdx.RIGHT_PULL_GRIP_POSE, "wrist_.*": 0.0}, (lambda: cdx.get_connect_cyberdex_spec("right"))
        else:
            pose, fn = {"left_finger.*": 0.0, "wrist_.*": 0.0}, (lambda: cdx.get_connect_cyberdex_spec("left", strong=True))
    elif hand in ("cyberdex_pull", "cyberdex_clamp"):  # phaseK2 D2: demo pull-cut grip, knife 35 deg (user 2026-12-09)
        if side == "right":
            pose, fn = {**cdx.RIGHT_PULL_GRIP_POSE, "wrist_.*": 0.0}, cdx.get_right_pullknife_cyberdex_spec
        else:  # wrist hinges 0 = the demo hold orientation (D2); clamp = open-hand clamp from outside the end (2026-12-09)
            pose = {"left_finger.*": 0.0, "wrist_.*": 0.0}
            fn = cdx.get_left_clamp_cyberdex_spec if hand == "cyberdex_clamp" else cdx.get_left_demo_cyberdex_spec
    elif hand == "cyberdex":
        if side == "right":
            pose, fn = {**cdx.RIGHT_GRIP_POSE, "wrist_.*": 0.0}, cdx.get_right_knife_cyberdex_spec
        else:
            pose, fn = {"left_finger.*": 0.0, "wrist_.*": 0.0}, (lambda: cdx.get_floating_cyberdex_spec("left"))
    else:
        pose = _open_pose(side) if side == "left" else {**RIGHT_GRIP_POSE, "wrist_.*": 0.0}
        fn = get_right_knife_hand_spec if side == "right" else get_left_hand_spec
    return EntityCfg(
        init_state=EntityCfg.InitialStateCfg(pos=_START[side], rot=(1.0, 0.0, 0.0, 0.0), joint_pos=pose, joint_vel={".*": 0.0}),
        spec_fn=fn,
        articulation=EntityArticulationInfoCfg(actuators=(XmlActuatorCfg(target_names_expr=(".*_finger.*_joint.*", "wrist_.*")),),
                                               soft_joint_pos_limit_factor=0.95),
    )


def _connect_spec_fn(spec):
    """phaseC: weld the knife to the right forearm (identity relative pose: the knife body frame is the forearm frame);
    the table also collides with the knife bit so a released knife lands on it."""
    import mujoco
    names = [b.name for b in spec.bodies]
    fa = next(n for n in names if n.endswith("right_forearm")); kn = next(n for n in names if n.endswith("knife"))
    spec.add_equality(type=mujoco.mjtEq.mjEQ_WELD, objtype=mujoco.mjtObj.mjOBJ_BODY, name1=fa, name2=kn, name="knife_weld",
                      data=[0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1])
    for g in spec.geoms:
        if g.name.endswith("table") or "table" in (g.parent.name if g.parent else ""):
            g.contype |= cdx.KNIFE_BIT; g.conaffinity |= cdx.KNIFE_BIT


def cut_env_cfg(play: bool = False, episode_s: float = 16.0, grip_prob: float = 0.0, knife_prob: float = 0.0,
                hand: str = "wuji", k2: str | None = None) -> ManagerBasedRlEnvCfg:
    """k2 = "a" / "b" (phaseK2 D4, cyberdex_pull only): demo hold reward, 5 cm safety penalty, demo starts;
    "a" also the annealed demo route reference, "b" without it."""
    def noisy(func, n, **params):
        return ObservationTermCfg(func=func, params=params, noise=Unoise(n_min=-n, n_max=n))

    sensors = (
        ContactSensorCfg(name="left_carton", primary=ContactMatch(mode="subtree", pattern="wrist_base", entity="left"),
                         secondary=ContactMatch(mode="subtree", pattern="carton", entity="carton"),
                         fields=("found",), reduce="netforce", num_slots=1),
        *(ContactSensorCfg(name=f"{s}_table", primary=ContactMatch(mode="subtree", pattern="wrist_base", entity=s),
                           secondary=ContactMatch(mode="body", pattern="table", entity="table"),
                           fields=("found",), reduce="netforce", num_slots=1) for s in ("right", "left")),
    )
    lf = SceneEntityCfg("left", joint_names=(".*_finger.*",))
    lw = SceneEntityCfg("left", joint_names=("wrist_.*",))
    rw = SceneEntityCfg("right", joint_names=("wrist_.*",))
    actor = {
        "left_finger_pos": noisy(vel_mdp.joint_pos_rel, 0.01, asset_cfg=lf),
        "left_finger_vel": noisy(vel_mdp.joint_vel_rel, 0.2, asset_cfg=lf),
        "left_wrist_pos": noisy(vel_mdp.joint_pos_rel, 0.005, asset_cfg=lw),
        "left_wrist_vel": noisy(vel_mdp.joint_vel_rel, 0.05, asset_cfg=lw),
        "left_tips": noisy(um.tips_rel_carton, 0.005, side="left"),
        "right_wrist_pos": noisy(vel_mdp.joint_pos_rel, 0.005, asset_cfg=rw),
        "right_wrist_vel": noisy(vel_mdp.joint_vel_rel, 0.05, asset_cfg=rw),
        "knife_tip": noisy(cm.knife_tip_carton, 0.003),
        "knife_axes": noisy(cm.knife_axes_carton, 0.02),
        "next_cell": ObservationTermCfg(func=cm.next_cell_pos),
        "tape": ObservationTermCfg(func=cm.tape_obs),
        "carton_pos": noisy(um.carton_pos, 0.005),
        "carton_rot": noisy(um.carton_rot6d, 0.02),
        "actions": ObservationTermCfg(func=vel_mdp.last_action),
    }
    critic = {k: ObservationTermCfg(func=v.func, params=v.params) for k, v in actor.items()}
    critic["left_knife_dist"] = ObservationTermCfg(func=lambda env: cm.left_knife_dist(env).unsqueeze(-1))
    observations = {"actor": ObservationGroupCfg(actor, enable_corruption=not play),
                    "critic": ObservationGroupCfg(critic, enable_corruption=False)}
    actions = {
        "left_wrist": RelativeJointPositionActionCfg(entity_name="left", actuator_names=("wrist_.*",),
                                                     scale={"wrist_t.*": 0.006, "wrist_r.*": 0.03}),
        "left_fingers": JointPositionActionCfg(entity_name="left", actuator_names=(".*_finger.*",), scale=1.5, use_default_offset=True),
        "right_wrist": RelativeJointPositionActionCfg(entity_name="right", actuator_names=("wrist_.*",),
                                                      scale={"wrist_t.*": 0.006, "wrist_r.*": 0.03}),
    }
    events = {
        **{f"reset_{s}": EventTermCfg(func=envs_mdp.reset_joints_by_offset, mode="reset",
                                      params={"position_range": (0.0, 0.0), "velocity_range": (0.0, 0.0),
                                              "asset_cfg": SceneEntityCfg(s, joint_names=(".*",))}) for s in ("right", "left")},
        "reset_carton": EventTermCfg(func=um.reset_carton, mode="reset", params={"major_rest": 0.0, "major_rest_jitter": 0.0}),
        "reset_tape": EventTermCfg(func=cm.reset_tape, mode="reset",
                                   params={"force_range": (2.0, 2.0) if play else (1.0, 3.0)}),
        "tape_step": EventTermCfg(func=cm.tape_step, mode="step"),
    }
    if not play and grip_prob > 0:  # staged starts (K3); evaluation always starts from scratch
        events["reset_cut_start"] = EventTermCfg(func=cm.reset_cut_start, mode="reset",
            params={"grip_prob": grip_prob, "knife_prob": knife_prob})
    if not play:
        events["carton_friction"] = EventTermCfg(func=dr.geom_friction, mode="startup",
            params={"asset_cfg": SceneEntityCfg("carton", geom_names=(".*",)), "operation": "abs", "axes": [0], "ranges": (0.4, 0.9)})
    rewards = {
        "left_grip": RewardTermCfg(func=cm.left_grip, weight=1.0),
        "knife_reach": RewardTermCfg(func=cm.knife_reach, weight=1.0, params={"std": 0.10}),
        # fine guidance into the 3 mm slot (2026-12-08): with only the 10 cm-scale term, a tip in the slot and one
        # 1 cm beside it on the flap differed by 0.4 per episode, and policies parked beside the seam
        "knife_reach_fine": RewardTermCfg(func=cm.knife_reach, weight=2.0, params={"std": 0.01}),
        "cut_progress": RewardTermCfg(func=cm.cut_progress, weight=6.0),
        "all_cut": RewardTermCfg(func=cm.all_cut, weight=6.0),
        "carton_disp": RewardTermCfg(func=um.carton_disp_cost, weight=-20.0),
        "carton_tilt": RewardTermCfg(func=um.carton_tilt, weight=-2.0),
        "carton_tip_event": RewardTermCfg(func=um.carton_tipped_event, weight=-500.0),
        "knife_near_left": RewardTermCfg(func=cm.knife_near_left, weight=-10.0),
        "knife_hit_left_event": RewardTermCfg(func=lambda env: cm.knife_hit_left(env).float(), weight=-500.0),
        "knife_too_deep": RewardTermCfg(func=cm.knife_too_deep, weight=-2.0),
        "knife_below_table": RewardTermCfg(func=cm.knife_below_table, weight=-1.0),
        "right_table": RewardTermCfg(func=_contact_pen, weight=-1.0, params={"sensor_name": "right_table"}),
        "left_table": RewardTermCfg(func=_contact_pen, weight=-1.0, params={"sensor_name": "left_table"}),
        "action_rate": RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.02),
    }
    if k2 is not None:
        rewards["left_demo_hold"] = RewardTermCfg(func=dm.left_demo_hold, weight=1.0, params={"std": 0.03})
        rewards["knife_near_left"] = RewardTermCfg(func=dm.knife_near_left_k2, weight=-10.0)
        if k2 == "a":
            rewards["route_ref"] = RewardTermCfg(func=dm.route_ref, weight=1.0, params={"std": 0.02})
        if not play:
            events["reset_demo_start"] = EventTermCfg(func=dm.reset_demo_start, mode="reset", params={"probs": (0.4, 0.2, 0.2, 0.2)})
    if k2 == "c":  # K2c (2026-12-09): see demo_mdp K2c notes; one-off weights are divided by the step dt (0.02 s)
        dt = 0.005 * 4
        for k in ("left_grip", "cut_progress", "all_cut", "route_ref"):
            rewards.pop(k, None)
        rewards["sides_grip"] = RewardTermCfg(func=dm.sides_grip, weight=1.0)
        rewards["cut_delta"] = RewardTermCfg(func=dm.cut_delta, weight=50.0 / dt)       # whole tape = 50
        rewards["success_bonus"] = RewardTermCfg(func=dm.success_bonus, weight=100.0 / dt)  # up to 100, once
        rewards["carton_disp"] = RewardTermCfg(func=dm.carton_disp_k2c, weight=-200.0)  # 5 mm free, 1 cm = -1/s, 2 cm = -10/s
        rewards["action_rate"] = RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.5)
        rewards["action_excess"] = RewardTermCfg(func=dm.action_excess, weight=-0.5)
        rewards["wrist_speed"] = RewardTermCfg(func=dm.wrist_speed, weight=-50.0)
        events["reset_k2c"] = EventTermCfg(func=dm.reset_k2c, mode="reset")  # after reset_tape / reset_demo_start
    terminations = {
        "time_out": TerminationTermCfg(func=vel_mdp.time_out, time_out=True),
        "carton_tipped": TerminationTermCfg(func=um.carton_tipped),
        "carton_out": TerminationTermCfg(func=um.carton_out),
        "knife_hit_left": TerminationTermCfg(func=cm.knife_hit_left),
        # physics NaN guard (2026-12-08: cut3-ka-s7 crashed at it 970 and cut-kb-s42 at it 2310 with NaN in actor obs)
        "nan_guard": TerminationTermCfg(func=envs_mdp.nan_detection),
        **({"success": TerminationTermCfg(func=dm.all_cut_done)} if k2 == "c" else {}),
    }
    return ManagerBasedRlEnvCfg(
        scene=SceneCfg(terrain=None, num_envs=1, env_spacing=1.2,
                       entities={"right": _hand("right", hand), "left": _hand("left", hand),
                                 "carton": EntityCfg(spec_fn=get_taped_carton_spec), "table": EntityCfg(spec_fn=get_table_spec),
                                 **({"knife": EntityCfg(spec_fn=cdx.get_knife_entity_spec,
                                                        init_state=EntityCfg.InitialStateCfg(pos=_START["right"]))}
                                    if hand == "cyberdex_connect" else {})},
                       sensors=sensors, spec_fn=_connect_spec_fn if hand == "cyberdex_connect" else None),
        observations=observations, actions=actions, events=events, rewards=rewards, terminations=terminations,
        viewer=ViewerConfig(origin_type=ViewerConfig.OriginType.ASSET_BODY, entity_name="carton", body_name="carton",
                            distance=0.9, elevation=-30.0, azimuth=135.0),
        sim=SimulationCfg(nconmax=200, njmax=1500,
                          mujoco=MujocoCfg(timestep=0.005, iterations=10, ls_iterations=20, impratio=10, cone="elliptic")),
        decimation=4,
        episode_length_s=episode_s,
    )
