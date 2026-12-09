"""K3 task config: Dex-Cut-Cyberdex2-K2c modified per k3_mdp (residual around the D3 reference)."""
from mjlab.envs.mdp.actions import JointPositionActionCfg  # noqa: F401
from mjlab.managers.event_manager import EventTermCfg
from mjlab.managers.observation_manager import ObservationTermCfg
from mjlab.managers.reward_manager import RewardTermCfg
from mjlab.managers.termination_manager import TerminationTermCfg
from mjlab.envs import mdp as envs_mdp
from mjlab.tasks.velocity import mdp as vel_mdp

from . import cut_mdp as cm
from . import demo_mdp as dm
from . import k3_mdp as k3
from .cut_env_cfg import cut_env_cfg


def k3_env_cfg(play: bool = False, episode_s: float = 20.0, variant: str = ""):
    """variant 'b' (K3b): time clock before the tape, phase progress reward (whole reference = 20)."""
    cfg = cut_env_cfg(play=play, hand="cyberdex_pull", k2="c", episode_s=episode_s)
    dt = 0.005 * 4
    cfg.actions = {
        "left_wrist": k3.ResidualJointPositionActionCfg(entity_name="left", actuator_names=("wrist_.*",), use_default_offset=False,
                                                         scale={"wrist_t.*": 0.015, "wrist_r.*": 0.1}),
        "left_fingers": k3.ResidualJointPositionActionCfg(entity_name="left", actuator_names=(".*_finger.*",), use_default_offset=False, scale=0.3),
        # right wrist residual +-3 mm / +-0.02 rad (was 1.5 cm / 0.1 rad: +0.1 of it = 1.5 mm + 0.01 rad already gave
        # 0 % cut, the slot is +-3 mm wide; diag_k3.py 2026-12-09)
        "right_wrist": k3.ResidualJointPositionActionCfg(entity_name="right", actuator_names=("wrist_.*",), use_default_offset=False,
                                                          scale={"wrist_t.*": 0.003, "wrist_r.*": 0.02}),
    }
    ev = cfg.events
    ev.pop("reset_demo_start", None); k2c = ev.pop("reset_k2c")
    ev["reset_carton"].params["yaw_range"] = 0.0  # the reference is only shifted in xy
    # tape resistance (user 2026-12-09): nominal 1 N, training 0.5-1.5 N; 2 N only as an extra eval (rebuilt hand: the
    # scripted hold slips at 3 N, passes 2 N with 6 mm)
    ev["reset_tape"].params["force_range"] = (1.0, 1.0) if play else (0.5, 1.5)
    ev["reset_k3"] = EventTermCfg(func=k3.reset_k3, mode="reset", params={"p_start": 1.0 if play else 0.3})
    ev["reset_k2c"] = k2c  # after reset_k3: trackers start from the restored tape
    ev["k3_step"] = EventTermCfg(func=k3.k3_step, mode="step")
    for g in ("actor", "critic"):
        cfg.observations[g].terms["ref"] = ObservationTermCfg(func=k3.ref_obs)
    cfg.rewards = {
        "carton_track": RewardTermCfg(func=k3.carton_track, weight=5.0),
        "ltip_track": RewardTermCfg(func=k3.ltip_track, weight=2.0),
        "knife_track": RewardTermCfg(func=k3.knife_track, weight=2.0),
        "ref_grip": RewardTermCfg(func=k3.ref_grip, weight=1.0),             # was sides_grip (see k3_mdp.ref_grip)
        "cut_delta": RewardTermCfg(func=k3.cut_delta_ref, weight=50.0 / dt),
        "success_bonus": RewardTermCfg(func=dm.success_bonus, weight=100.0 / dt),
        "knife_near_left": RewardTermCfg(func=dm.knife_near_left_k2, weight=-10.0),
        "knife_hit_left_event": RewardTermCfg(func=lambda env: cm.knife_hit_left(env).float(), weight=-500.0),
        "action_rate": RewardTermCfg(func=vel_mdp.action_rate_l2, weight=-0.1),
        "wrist_speed": RewardTermCfg(func=dm.wrist_speed, weight=-20.0),
    }
    if variant == "b":
        ev["k3_free_clock"] = EventTermCfg(func=lambda env, env_ids=None: setattr(env, "_k3_free_clock", True), mode="startup")
        cfg.rewards["phase_progress"] = RewardTermCfg(func=k3.phase_progress, weight=20.0 / (k3.K * dt))
    t = cfg.terminations
    t["k3_carton"] = TerminationTermCfg(func=k3.term_carton)
    t["k3_left"] = TerminationTermCfg(func=k3.term_left)
    t["k3_knife"] = TerminationTermCfg(func=k3.term_knife)
    t["k3_stall"] = TerminationTermCfg(func=k3.term_stall)
    return cfg
