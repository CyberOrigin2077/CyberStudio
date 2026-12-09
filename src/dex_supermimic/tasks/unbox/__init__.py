"""Bimanual carton unbox (phaseU_unbox_plan.md). Dex-Unbox-Wuji2: draft env, rewards NOT yet audited (U2)."""
from mjlab.tasks.registry import register_mjlab_task

from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg

from .env_cfg import unbox_env_cfg

register_mjlab_task(
    task_id="Dex-Unbox-Wuji2",
    env_cfg=unbox_env_cfg(),
    play_env_cfg=unbox_env_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_unbox"),
)

from .cut_env_cfg import cut_env_cfg  # noqa: E402

# phaseK_cut_plan.md: left hand holds the carton, right hand (knife in palm) cuts the top tape. Rewards: audit first.
register_mjlab_task(
    task_id="Dex-Cut-Wuji2",
    env_cfg=cut_env_cfg(),
    play_env_cfg=cut_env_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="wuji2_cut"),
)

# K3 (phaseK_cut_plan.md): K-a 40% of training episodes start with the left hand gripping; K-b additionally half
# of those (20% overall) start with the knife in the slot at the tape start.
# 2026-12-08 (cut3): K-b raised to 60% gripped, 40% overall with the knife in the slot.
for _sfx, _kw in {"-ka": dict(grip_prob=0.4), "-kb": dict(grip_prob=0.6, knife_prob=2 / 3)}.items():
    register_mjlab_task(
        task_id=f"Dex-Cut-Wuji2{_sfx}",
        env_cfg=cut_env_cfg(**_kw),
        play_env_cfg=cut_env_cfg(play=True),
        rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name=f"wuji2_cut{_sfx}"),
    )

# phaseK2 D0 (2026-12-08): same task on the company tendon hand cyberDexV1 (no staged starts yet).
register_mjlab_task(
    task_id="Dex-Cut-Cyberdex",
    env_cfg=cut_env_cfg(hand="cyberdex"),
    play_env_cfg=cut_env_cfg(play=True, hand="cyberdex"),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="cyberdex_cut"),
)

# phaseK2 D2 (2026-12-09): cyberdex, demo pull-cut knife grip (35 deg), measured carton 18.7 x 11.0 x 13.0 cm.
register_mjlab_task(
    task_id="Dex-Cut-Cyberdex2",
    env_cfg=cut_env_cfg(hand="cyberdex_pull"),
    play_env_cfg=cut_env_cfg(play=True, hand="cyberdex_pull"),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="cyberdex_cut2"),
)

# phaseK2 D4 (2026-12-09): demo-guided rewards + demo starts on Dex-Cut-Cyberdex2. a = with the annealed route
# reference, b = without (plan D5: K2-a / K2-b, 2 seeds each). Episode 20 s: the slow scripted reproduction (waits for the servos) finished the cut at ~14.5 s.
for _k in ("a", "b", "c"):  # c = K2c (2026-12-09, after the D5 diagnosis)
    register_mjlab_task(
        task_id=f"Dex-Cut-Cyberdex2-K2{_k}",
        env_cfg=cut_env_cfg(hand="cyberdex_pull", k2=_k, episode_s=20.0),
        play_env_cfg=cut_env_cfg(play=True, hand="cyberdex_pull", k2=_k, episode_s=20.0),
        rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name=f"cyberdex_k2{_k}"),
    )

# phaseK2 K3 (2026-12-09): residual policy around the D3 scripted reference (DexMimic-style), see k3_mdp.py
from .k3_cfg import k3_env_cfg  # noqa: E402
register_mjlab_task(
    task_id="Dex-Cut-Cyberdex2-K3",
    env_cfg=k3_env_cfg(),
    play_env_cfg=k3_env_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=3000, experiment_name="cyberdex_k3"),
)
# K3b (2026-12-09): time clock before the tape + phase progress reward; smaller exploration noise (init std 0.2,
# launch with DEX_STD_MAX=0.3): K3 policies only worked with the action noise
register_mjlab_task(
    task_id="Dex-Cut-Cyberdex2-K3b",
    env_cfg=k3_env_cfg(variant="b"),
    play_env_cfg=k3_env_cfg(play=True, variant="b"),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=3000, experiment_name="cyberdex_k3b"),
)

# 2026-12-09: K2c scene with the demo-like open-hand clamp (left_grip_ik2.py), for the D3 scripted replay / reference
register_mjlab_task(
    task_id="Dex-Cut-Cyberdex2-K2c-Clamp",
    env_cfg=cut_env_cfg(hand="cyberdex_clamp", k2="c", episode_s=20.0),
    play_env_cfg=cut_env_cfg(play=True, hand="cyberdex_clamp", k2="c", episode_s=20.0),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="cyberdex_k2c_clamp"),
)

# phaseF (2026-12-10): flap opening scene (route A), two empty cyberDexV1 hands + measured carton, tape already cut.
# Scene only (no rewards): scripting / reference generation; the trained task is built on it in tasks.track.
from .flap_env_cfg import flap_env_cfg  # noqa: E402
register_mjlab_task(
    task_id="Dex-Flap-Cyberdex",
    env_cfg=flap_env_cfg(),
    play_env_cfg=flap_env_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=1500, experiment_name="cyberdex_flap"),
)
