"""D5 diagnosis (user: hands jitter after the cut): k2b-s7 policy, 512 envs, nominal, mean actions, from scratch.
Per term: mean step reward (weighted, per second) before / after all-cut; action magnitude and rate, wrist and
finger speeds, carton speed, left contact toggling, before / after."""
import os
from dataclasses import asdict
import torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from dex_supermimic.tasks.unbox.cut_env_cfg import cut_env_cfg
from dex_supermimic.tasks.unbox import cut_mdp as cm

cfg = cut_env_cfg(play=True, hand="cyberdex_pull", k2=os.environ.get("K2", "b"), episode_s=20.0)
cfg.events.pop("reset_demo_start", None); cfg.scene.num_envs = 512; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0")
rl = lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="diag")
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0")
policy = runner.get_inference_policy(device="cuda:0")
rm = env.reward_manager; names = rm.active_terms; W = torch.tensor([rm.get_term_cfg(n).weight for n in names], device=env.device)
L, R, C = env.scene["left"], env.scene["right"], env.scene["carton"]
obs = venv.get_observations(); alive = torch.ones(512, dtype=torch.bool, device=env.device); prev_a = None; prev_g = None
acc = {k: {"n": 0} for k in ("before", "after")}
def add(k, key, v, m):
    if m.any(): acc[k][key] = acc[k].get(key, 0.0) + float(v[m].sum())
for step in range(int(env.max_episode_length)):
    with torch.no_grad(): a = policy(obs)
    done_cut = cm.cut_fraction(env) >= 1.0
    obs, _, dones, _ = venv.step(a)
    g = cm.left_grip(env)
    for k, m in (("before", alive & ~done_cut), ("after", alive & done_cut)):
        acc[k]["n"] += int(m.sum())
        r = rm._step_reward  # already weighted (value * weight / dt); first version multiplied by W again (2026-12-09)
        for i, n in enumerate(names): add(k, n, r[:, i], m)
        add(k, "|a| left wrist", a[:, 0:6].abs().mean(1), m); add(k, "|a| left fingers", a[:, 6:27].abs().mean(1), m); add(k, "|a| right wrist", a[:, 27:33].abs().mean(1), m)
        if prev_a is not None:
            add(k, "|da| left wrist", (a - prev_a)[:, 0:6].abs().mean(1), m); add(k, "|da| left fingers", (a - prev_a)[:, 6:27].abs().mean(1), m); add(k, "|da| right wrist", (a - prev_a)[:, 27:33].abs().mean(1), m)
            add(k, "left grip toggles/step", (g != prev_g).float(), m)
            ac, pc = a.clamp(-1, 1), prev_a.clamp(-1, 1)
            for nm, sl in (("left wrist", slice(0, 6)), ("left fingers", slice(6, 27)), ("right wrist", slice(27, 33))):
                add(k, f"sat |a|>=1 {nm}", (a[:, sl].abs() >= 1).float().mean(1), m)
                add(k, f"sign flips/s {nm}", ((ac[:, sl] * pc[:, sl]) < 0).float().mean(1) / env.step_dt, m)
        add(k, "left finger |qd| rad/s", L.data.joint_vel[:, 6:].abs().mean(1), m); add(k, "left wrist lin speed m/s", L.data.joint_vel[:, 0:3].norm(dim=1), m)
        add(k, "right wrist lin speed m/s", R.data.joint_vel[:, 0:3].norm(dim=1), m); add(k, "carton speed mm/s", C.data.root_link_lin_vel_w[:, :2].norm(dim=1) * 1000, m)
        add(k, "knife tip z mm", cm.knife_tip_carton(env)[:, 2] * 1000, m); add(k, "knife-left cm", cm.left_knife_dist(env) * 100, m)
    prev_a, prev_g = a.clone(), g.clone()
    alive &= ~dones.bool()
    if not alive.any(): break
for k in ("before", "after"):
    n = max(acc[k]["n"], 1); print(f"== {k} all-cut: {acc[k]['n']} env-steps")
    for key, v in acc[k].items():
        if key != "n": print(f"   {key:28s} {v / n:9.4f}")
