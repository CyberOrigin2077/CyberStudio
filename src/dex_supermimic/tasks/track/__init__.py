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

# v2 (2026-12-09, user): left hand clamps the carton end and presses down (hand=cyberdex_clamp, left servos x10),
# tape 2 N nominal / 1.5-2 N training, reference ref_cut2.npz; hand velocity tracking (left hand still where the
# reference is still)
_kw2 = dict(ref_file="ref_cut2.npz", hand="cyberdex_clamp", force_play=2.0, force_train=(1.5, 2.0), still=2.0,
            left_wrist_scale=(("wrist_t.*", 0.005), ("wrist_r.*", 0.03)))  # 2026-12-09: was 1.5 cm / 0.1, policy saturated -x
register_mjlab_task(
    task_id="Dex-Track-Cut2",
    env_cfg=track_cut_cfg(**_kw2),
    play_env_cfg=track_cut_cfg(play=True, **_kw2),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=3000, experiment_name="track_cut2"),
)

# phaseF (2026-12-10): flap opening, both hands residual around the scripted reference (scripted_flap.py ->
# ref_flap.npz, 26.6 s), object state = openness of the four flaps (angle / 90 deg, clipped)
from .track_cfg import track_flap_cfg  # noqa: E402
register_mjlab_task(
    task_id="Dex-Track-Flap",
    env_cfg=track_flap_cfg(),
    play_env_cfg=track_flap_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=1500, experiment_name="track_flap"),
)

# phaseC C0 (2026-12-10): the connect scene replaying each sub-task reference (scene checks before stitching)
from .track_cfg import track_connect_cfg  # noqa: E402
for _tid, _ref, _ch, _ep in (("Dex-Track-ConnCut", "ref_conn_cut.npz", ("left",), 20.0), ("Dex-Track-ConnFlap", "ref_conn_flap.npz", ("left", "right"), 30.0),
                         ("Dex-Track-Conn", "ref_conn.npz", ("left", "right"), 50.0)):
    register_mjlab_task(
        task_id=_tid,
        env_cfg=track_connect_cfg(ref_file=_ref, contact_hands=_ch, episode_s=_ep),
        play_env_cfg=track_connect_cfg(play=True, ref_file=_ref, contact_hands=_ch, episode_s=_ep),
        rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=1500, experiment_name="track_" + _tid[10:].lower()),
    )

# ego 触觉流程（2026-12-11，另一会话）：3204-2 喷瓶段，单右手 + 自由刚体瓶子，参考接触 = 手套触觉
from .spray import track_spray_cfg  # noqa: E402
register_mjlab_task(
    task_id="Dex-Track-Spray",
    env_cfg=track_spray_cfg(),
    play_env_cfg=track_spray_cfg(play=True),
    rl_cfg=lunchbox_ppo_runner_cfg(init_std=0.2, entropy_coef=0.001, max_iterations=3000, experiment_name="track_spray"),
)
