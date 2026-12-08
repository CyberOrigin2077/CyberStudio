"""Wuji Hand 2 lunchbox pick-and-place tasks (registered with mjlab).

Task ids map to the experiment log (~/dexhand/EXPERIMENTS.md):
  Dex-Lunchbox-Lift-Wuji2       lb-m1-v4 settings (default arguments)
  Dex-Lunchbox-Lift-Wuji2-v5a   synergy finger action, v3 noise (0.5 / 0.001), no pre-grasp
  Dex-Lunchbox-Lift-Wuji2-v5b   v5a + continuous fingertip-distance reward instead of binary contact
  Dex-Lunchbox-Lift-Wuji2-v5c   v5a with v2 noise (1.0 / 0.005)
  Dex-Lunchbox-Lift-Wuji2-v6a   v5b + 40% on-table pre-grasp starts, 4000 iterations
  Dex-Lunchbox-Lift-Wuji2-v6b   v6a with 70% pre-grasp starts (the in-air-start design was dropped:
                                check_inair.py showed the box falls before the fingers can grip)
  Dex-Lunchbox-Transport-Wuji2  M2: v6a recipe + place target 10-25 cm away, carry and hold above it
"""

from mjlab.tasks.registry import register_mjlab_task

from .env_cfg import lunchbox_lift_env_cfg
from .rl_cfg import lunchbox_ppo_runner_cfg

VARIANTS = {
    "": dict(env={}, rl={}),
    "-v5a": dict(env=dict(finger_action="synergy", pregrasp_prob=0.0), rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=1500)),
    "-v5b": dict(env=dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.0), rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=1500)),
    "-v5c": dict(env=dict(finger_action="synergy", pregrasp_prob=0.0), rl=dict(init_std=1.0, entropy_coef=0.005, max_iterations=1500)),
    "-v6a": dict(env=dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.4), rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=4000)),
    "-v6b": dict(env=dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.7), rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=4000)),
}
TRANSPORT_VARIANTS = {
    "": dict(env=dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.4, transport=True),
             rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_transport")),
    # M2b (phaseG_M2b_level_plan.md): keep the box level while carrying
    "-v3a": dict(env=dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.4, transport=True, upright_weight=4.0),
                 rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_transport_v3a")),
    "-v3b": dict(env=dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.4, transport=True, upright_weight=4.0,
                          arrive_max_tilt_deg=8.0),
                 rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_transport_v3b")),
}

# M3 (phaseG_M3_plan.md): RL does the whole pick-and-place. "-a" trains from scratch;
# "-b" is the same task, warm-started from the lb-m2-v3a actor (DEX_INIT_ACTOR, see scripts/lunchbox/train.py).
_PLACE_ENV = dict(finger_action="synergy", finger_reward="tipdist", pregrasp_prob=0.4, transport=True, place=True)
PLACE_VARIANTS = {
    "-a": dict(env=_PLACE_ENV, rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_place_a")),
    "-b": dict(env=_PLACE_ENV, rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_place_b")),
    # -c: stage-2 "lowered" reward multiplied by levelness (lb-m3 1000-iter check: boxes lowered at 24-46 deg)
    "-c": dict(env={**_PLACE_ENV, "place_level_std_deg": 10.0},
               rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_place_c")),
    # M3c gentle (phaseG_M3c_gentle_plan.md): "-gentle-a" warm-starts from lb-m3-a, "-gentle-b" from scratch
    "-gentle-a": dict(env={**_PLACE_ENV, "gentle": True, "gentle_ramp_iters": 1500},
                      rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_gentle_a")),
    "-gentle-b": dict(env={**_PLACE_ENV, "gentle": True, "gentle_ramp_iters": 1500},
                      rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_gentle_b")),
    # M3d (phaseG_M3d_plan.md): monotone place reward; "-m3d-a" warm-starts from m3c2-b, "-m3d-b" from scratch
    "-m3d-a": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3d_a")),
    "-m3d-b": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "gentle_ramp_iters": 1500},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3d_b")),
    # M3e (phaseG_M3e_plan.md): "-m3e-a" warm-starts from m3d-a, "-m3e-b" from scratch
    "-m3e-a": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "m3e": True},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3e_a")),
    "-m3e-b": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "m3e": True, "gentle_ramp_iters": 1500},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3e_b")),
    # M3f (phaseG_M3f_plan.md): M3e reward + some episodes start held over the target (10-30 cm); both warm-start from m3e-a
    "-m3f-a": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "m3e": True, "pregrasp_prob": 0.3, "inair_prob": 0.3,
                        "inair_height_range": (0.25, 0.32), "inair_over_target": True},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3f_a")),
    "-m3f-b": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "m3e": True, "pregrasp_prob": 0.2, "inair_prob": 0.6,
                        "inair_height_range": (0.25, 0.32), "inair_over_target": True},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3f_b")),
    # M3g (phaseG_M3g_plan.md): std reset to 0.5 and capped at 0.8 (train.py env vars); a = M3f starts, b = M3e starts (no held start)
    "-m3g-a": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "m3e": True, "pregrasp_prob": 0.3, "inair_prob": 0.3,
                        "inair_height_range": (0.25, 0.32), "inair_over_target": True},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3g_a")),
    "-m3g-b": dict(env={**_PLACE_ENV, "gentle": True, "m3d": True, "m3e": True},
                   rl=dict(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_lunchbox_m3g_b")),
}

for suffix, v in PLACE_VARIANTS.items():
    register_mjlab_task(
        task_id=f"Dex-Lunchbox-Place-Wuji2{suffix}",
        env_cfg=lunchbox_lift_env_cfg(**v["env"]),
        play_env_cfg=lunchbox_lift_env_cfg(play=True, **v["env"]),
        rl_cfg=lunchbox_ppo_runner_cfg(**v["rl"]),
    )

for suffix, v in TRANSPORT_VARIANTS.items():
    register_mjlab_task(
        task_id=f"Dex-Lunchbox-Transport-Wuji2{suffix}",
        env_cfg=lunchbox_lift_env_cfg(**v["env"]),
        play_env_cfg=lunchbox_lift_env_cfg(play=True, **v["env"]),
        rl_cfg=lunchbox_ppo_runner_cfg(**v["rl"]),
    )

for suffix, v in VARIANTS.items():
    register_mjlab_task(
        task_id=f"Dex-Lunchbox-Lift-Wuji2{suffix}",
        env_cfg=lunchbox_lift_env_cfg(**v["env"]),
        play_env_cfg=lunchbox_lift_env_cfg(play=True, **v["env"]),
        rl_cfg=lunchbox_ppo_runner_cfg(**v["rl"]),
    )
