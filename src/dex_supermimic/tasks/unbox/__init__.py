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
for _sfx, _kw in {"-ka": dict(grip_prob=0.4), "-kb": dict(grip_prob=0.4, knife_prob=0.5)}.items():
    register_mjlab_task(
        task_id=f"Dex-Cut-Wuji2{_sfx}",
        env_cfg=cut_env_cfg(**_kw),
        play_env_cfg=cut_env_cfg(play=True),
        rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name=f"wuji2_cut{_sfx}"),
    )
