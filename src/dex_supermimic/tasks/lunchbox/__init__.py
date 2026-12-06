"""Wuji Hand 2 lunchbox pick-and-place tasks (registered with mjlab)."""

from mjlab.tasks.registry import register_mjlab_task

from .env_cfg import lunchbox_lift_env_cfg
from .rl_cfg import lunchbox_ppo_runner_cfg

register_mjlab_task(
    task_id="Dex-Lunchbox-Lift-Wuji2",
    env_cfg=lunchbox_lift_env_cfg(),
    play_env_cfg=lunchbox_lift_env_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(),
)
