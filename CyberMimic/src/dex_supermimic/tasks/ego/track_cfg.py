"""ego 线的通用跟踪项（_track 从 tasks/track/track_cfg.py @fdb3d57 复制，用本包的 track_mdp）。"""
from mjlab.managers.event_manager import EventTermCfg
from mjlab.managers.observation_manager import ObservationGroupCfg, ObservationTermCfg
from mjlab.managers.reward_manager import RewardTermCfg
from mjlab.managers.termination_manager import TerminationTermCfg
from mjlab.envs import mdp as envs_mdp
from mjlab.tasks.velocity import mdp as vel_mdp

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


