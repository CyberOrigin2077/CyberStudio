"""ego 触觉示范线（2026-12-11 起，独立于 tasks/track 等另一个 agent 的代码）：手套触觉 + 标注 -> 参考 -> 残差 RL。
训练用 scripts/ego/train.py（包装 scripts/lunchbox/train.py，先注册本包任务）。"""
from mjlab.tasks.registry import register_mjlab_task

from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from .spray import track_spray_cfg

register_mjlab_task(
    task_id="Dex-Ego-Spray",
    env_cfg=track_spray_cfg(),
    play_env_cfg=track_spray_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=3000, experiment_name="ego_spray"),
)
