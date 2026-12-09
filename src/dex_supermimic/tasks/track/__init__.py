"""Route A: generic reference tracking tasks (~/dexhand/phaseR_routeA_plan.md)."""
from mjlab.tasks.registry import register_mjlab_task

from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from .track_cfg import track_cut_cfg

register_mjlab_task(
    task_id="Dex-Track-Cut",
    env_cfg=track_cut_cfg(),
    play_env_cfg=track_cut_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=3000, experiment_name="track_cut"),
)
