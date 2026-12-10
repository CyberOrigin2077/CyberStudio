"""Route A task configs. The scene, hands, object and its mechanics come from the task's scene config (unbox.cut_env_cfg:
carton + tape; unbox.flap_env_cfg: carton + flaps); every manager term added by _track is generic (track_mdp). Only the
reference file, the actions and the scene-specific events are chosen per task."""
from mjlab.managers.event_manager import EventTermCfg
from mjlab.managers.observation_manager import ObservationGroupCfg, ObservationTermCfg
from mjlab.managers.reward_manager import RewardTermCfg
from mjlab.managers.termination_manager import TerminationTermCfg
from mjlab.envs import mdp as envs_mdp
from mjlab.sensor import ContactMatch, ContactSensorCfg
from mjlab.tasks.velocity import mdp as vel_mdp
from mjlab.managers.scene_entity_config import SceneEntityCfg

from dex_supermimic.tasks.unbox.cut_env_cfg import cut_env_cfg
from dex_supermimic.tasks.unbox.flap_env_cfg import flap_env_cfg
from . import track_mdp as tm

DT = 0.005 * 4
PROPRIO = ("left_finger_pos", "left_finger_vel", "left_wrist_pos", "left_wrist_vel", "right_wrist_pos", "right_wrist_vel", "actions")
PROPRIO_BOTH = tuple(f"{h}_{p}_{d}" for h in ("left", "right") for p in ("finger", "wrist") for d in ("pos", "vel")) + ("actions",)


def _track(cfg, play: bool, ref_file: str, still: float, proprio):
    """Generic part: reference events, observations, rewards, terminations (cfg.actions and the scene's own events are
    set by the caller)."""
    ev = cfg.events
    ev["track_load"] = EventTermCfg(func=tm.load_ref, mode="startup", params={"file": ref_file})
    ev["reset_track"] = EventTermCfg(func=tm.reset_track, mode="reset", params={"p_start": 1.0 if play else 0.3})
    ev["track_step"] = EventTermCfg(func=tm.track_step, mode="step")
    for g, corrupt in (("actor", not play), ("critic", False)):
        terms = {k: v for k, v in cfg.observations[g].terms.items() if k in proprio}
        terms["cur"] = ObservationTermCfg(func=tm.cur_obs)
        terms["ref"] = ObservationTermCfg(func=tm.ref_obs)
        if g == "critic":
            terms["safety"] = ObservationTermCfg(func=tm.safety_obs)
        cfg.observations[g] = ObservationGroupCfg(terms, enable_corruption=corrupt)
    cfg.rewards = {
        "wrist_track": RewardTermCfg(func=tm.wrist_track, weight=1.0),
        "finger_track": RewardTermCfg(func=tm.finger_track, weight=2.0),
        "obj_pose_track": RewardTermCfg(func=tm.obj_pose_track, weight=5.0),
        "tool_track": RewardTermCfg(func=tm.tool_track, weight=2.0),
        "obj_state_track": RewardTermCfg(func=tm.obj_state_track, weight=5.0),
        "contact_track": RewardTermCfg(func=tm.contact_track, weight=1.0),
        "phase_progress": RewardTermCfg(func=tm.phase_progress, weight=20.0 / (int(__import__("numpy").load(tm.DATA / ref_file)["t"].shape[0]) * DT)),
        "ref_done": RewardTermCfg(func=tm.ref_done_reward, weight=100.0 / DT),
        "collision_safety": RewardTermCfg(func=tm.collision_safety, weight=-10.0),
        "collision_hit": RewardTermCfg(func=lambda env: tm.collision_hit(env).float(), weight=-500.0),
        **({"hand_vel_track": RewardTermCfg(func=tm.hand_vel_track, weight=still)} if still > 0 else {}),
        "action_rate": RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.1),
        "wrist_speed": RewardTermCfg(func=tm.wrist_speed, weight=-20.0),
    }
    cfg.terminations = {
        "time_out": TerminationTermCfg(func=vel_mdp.time_out, time_out=True),
        "nan_guard": TerminationTermCfg(func=envs_mdp.nan_detection),
        "success": TerminationTermCfg(func=tm.ref_done),
        "collision": TerminationTermCfg(func=tm.collision_hit),
        "obj_dev": TerminationTermCfg(func=tm.term_obj),
        "hand_dev": TerminationTermCfg(func=tm.term_hand),
        "tool_dev": TerminationTermCfg(func=tm.term_tool),
        "state_dev": TerminationTermCfg(func=tm.term_state),
        "stall": TerminationTermCfg(func=tm.term_stall),
    }
    return cfg


def track_cut_cfg(play: bool = False, episode_s: float = 20.0, ref_file: str = "ref_cut.npz", contact_hands=("left",),
                  hand: str = "cyberdex_pull", force_play: float = 1.0, force_train=(0.5, 1.5), still: float = 0.0,
                  left_wrist_scale=(("wrist_t.*", 0.015), ("wrist_r.*", 0.1))):
    """still > 0 adds hand_vel_track with that weight (v2, 2026-12-09)."""
    cfg = cut_env_cfg(play=play, hand=hand, k2="c", episode_s=episode_s)
    # per-finger contact with the object (contact_track, term_hand)
    cfg.scene.sensors = tuple(cfg.scene.sensors) + tuple(
        ContactSensorCfg(name=f"{h}_f{i}_obj", primary=ContactMatch(mode="subtree", pattern=f"{h}_finger{i}_link1", entity=h),
                         secondary=ContactMatch(mode="subtree", pattern="carton", entity="carton"),
                         fields=("found",), reduce="netforce", num_slots=1)
        for h in contact_hands for i in range(1, 6))
    cfg.actions = {
        "left_wrist": tm.ResidualJointPositionActionCfg(entity_name="left", actuator_names=("wrist_.*",), use_default_offset=False,
                                                         scale=dict(left_wrist_scale)),
        "left_fingers": tm.ResidualJointPositionActionCfg(entity_name="left", actuator_names=(".*_finger.*",), use_default_offset=False, scale=0.3),
        "right_wrist": tm.ResidualJointPositionActionCfg(entity_name="right", actuator_names=("wrist_.*",), use_default_offset=False,
                                                          scale={"wrist_t.*": 0.003, "wrist_r.*": 0.02}),
    }
    ev = cfg.events
    for k in ("reset_demo_start", "reset_k2c", "reset_cut_start"):
        ev.pop(k, None)
    ev["reset_carton"].params["yaw_range"] = 0.0
    ev["reset_tape"].params["force_range"] = (force_play, force_play) if play else tuple(force_train)  # user 2026-12-09
    return _track(cfg, play, ref_file, still, PROPRIO)


def track_flap_cfg(play: bool = False, episode_s: float = 30.0, ref_file: str = "ref_flap.npz", still: float = 2.0,
                   wrist_scale=(("wrist_t.*", 0.005), ("wrist_r.*", 0.03)), finger_scale: float = 0.3):
    """phaseF: both hands residual around the scripted reference (scripted_flap.py), same scales as the Cut2 left hand.
    The flap scene already has per-finger contact sensors for both hands."""
    cfg = flap_env_cfg(play=play, episode_s=episode_s)
    cfg.actions = {}
    for h in ("left", "right"):
        cfg.actions[f"{h}_wrist"] = tm.ResidualJointPositionActionCfg(entity_name=h, actuator_names=("wrist_.*",), use_default_offset=False,
                                                                       scale=dict(wrist_scale))
        cfg.actions[f"{h}_fingers"] = tm.ResidualJointPositionActionCfg(entity_name=h, actuator_names=(".*_finger.*",), use_default_offset=False,
                                                                         scale=finger_scale)
    cfg.events["reset_carton"].params["yaw_range"] = 0.0  # reset_track: object yaw must be 0 at reset
    return _track(cfg, play, ref_file, still, PROPRIO_BOTH)


def track_connect_cfg(play: bool = False, episode_s: float = 50.0, ref_file: str = "ref_conn.npz", contact_hands=("left", "right"),
                      force_play: float = 2.0, force_train=(1.5, 2.0), still: float = 2.0,
                      wrist_scale=(("wrist_t.*", 0.005), ("wrist_r.*", 0.03)), finger_scale: float = 0.3,
                      left_wrist_t: float = 0.002, action_l2: float = 0.05):
    """phaseC (2026-12-10): cut -> flap in one scene (hand=cyberdex_connect: shared hand bases, knife entity welded to
    the right forearm, released by the reference). Both hands residual on wrist and fingers."""
    cfg = cut_env_cfg(play=play, hand="cyberdex_connect", k2="c", episode_s=episode_s)
    cfg.sim.nconmax, cfg.sim.njmax = 300, 2000  # as the flap scene (cut scene: 200 / 1500)
    cfg.scene.sensors = tuple(cfg.scene.sensors) + tuple(
        ContactSensorCfg(name=f"{h}_f{i}_obj", primary=ContactMatch(mode="subtree", pattern=f"{h}_finger{i}_link1", entity=h),
                         secondary=ContactMatch(mode="subtree", pattern="carton", entity="carton"),
                         fields=("found",), reduce="netforce", num_slots=1)
        for h in contact_hands for i in range(1, 6))
    rf = SceneEntityCfg("right", joint_names=(".*_finger.*",))
    for g in ("actor", "critic"):
        t = cfg.observations[g].terms
        t["right_finger_pos"] = ObservationTermCfg(func=vel_mdp.joint_pos_rel, params={"asset_cfg": rf})
        t["right_finger_vel"] = ObservationTermCfg(func=vel_mdp.joint_vel_rel, params={"asset_cfg": rf})
    cfg.actions = {}
    for h in ("left", "right"):
        ws = dict(wrist_scale)
        if h == "left":  # trkc1/2 (2026-12-11): the left wrist sat at the -5 mm limit pressing into the carton, carried into the flaps
            ws["wrist_t.*"] = left_wrist_t
        cfg.actions[f"{h}_wrist"] = tm.ResidualJointPositionActionCfg(entity_name=h, actuator_names=("wrist_.*",), use_default_offset=False,
                                                                       scale=ws)
        cfg.actions[f"{h}_fingers"] = tm.ResidualJointPositionActionCfg(entity_name=h, actuator_names=(".*_finger.*",), use_default_offset=False,
                                                                         scale=finger_scale)
    ev = cfg.events
    for k in ("reset_demo_start", "reset_k2c", "reset_cut_start"):
        ev.pop(k, None)
    ev["reset_carton"].params["yaw_range"] = 0.0
    ev["reset_tape"].params["force_range"] = (force_play, force_play) if play else tuple(force_train)
    cfg = _track(cfg, play, ref_file, still, PROPRIO_BOTH)
    if action_l2 > 0:  # residual size: offsets learned in one phase are not carried into the next for free (trkc2)
        cfg.rewards["action_l2"] = RewardTermCfg(func=tm.action_l2, weight=-action_l2)
    from . import objects
    cfg.events["holding_stiffness"] = EventTermCfg(func=objects.holding_stiffness, mode="step", params={"scale": cdx_kp_scale()})
    return cfg


def cdx_kp_scale():
    from dex_supermimic.assets import cyberdex as cdx
    return cdx.LEFT_CLAMP_KP_SCALE
