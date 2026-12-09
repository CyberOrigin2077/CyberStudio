"""D5: record a trained K2 policy (mean actions, nominal play cfg, from scratch) for N episodes of env 0.
Usage: K2=b CKPT=... EPS=4 OUT=... python scripts/cyberdex/play_k2.py"""
import os
from dataclasses import asdict
import imageio, numpy as np, torch
import dex_supermimic.tasks.unbox  # noqa
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.lunchbox.rl_cfg import lunchbox_ppo_runner_cfg
from dex_supermimic.tasks.unbox.cut_env_cfg import cut_env_cfg
from dex_supermimic.tasks.unbox import cut_mdp as cm, mdp as um, demo_mdp as dm

torch.manual_seed(int(os.environ.get("SEED", 0)))
from dex_supermimic.tasks.unbox.k3_cfg import k3_env_cfg
cfg = k3_env_cfg(play=True, variant=os.environ.get("K3V", "b" if "K3b" in os.environ.get("TASK", "") else "")) if os.environ.get("K3") else cut_env_cfg(play=True, hand="cyberdex_pull", k2=os.environ.get("K2", "b"), episode_s=20.0)
cfg.events.pop("reset_demo_start", None); cfg.scene.num_envs = 1
# camera higher and farther than D4 so the right hand holding the knife stays in view
cfg.viewer.elevation, cfg.viewer.distance = -40.0, 1.1
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array")
rl = lunchbox_ppo_runner_cfg(init_std=0.5, entropy_coef=0.001, max_iterations=5000, experiment_name="play")
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0")
policy = runner.get_inference_policy(device="cuda:0")
dt = env.step_dt; frames = []
for ep in range(int(os.environ.get("EPS", 4))):
    venv.reset(); obs = venv.get_observations(); disp = 0.0; kl = 9.0; t_all = None
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): obs, _, done, _ = venv.step(policy(obs))
        f = float(cm.cut_fraction(env)[0]); disp = max(disp, float(um.carton_disp_penalty(env)[0])); kl = min(kl, float(cm.left_knife_dist(env)[0]))
        if t_all is None and f >= 0.999: t_all = round((step + 1) * dt, 2)
        if step % 2 == 0: frames.append(env.render())
        if bool(done[0]): break
    tips = dm._to_carton(env, env.scene["left"].data.site_pos_w[:, env.scene["left"].find_sites([f"left_finger{k}_tip" for k in range(1, 6)], preserve_order=True)[0]])[0]
    print(f"EP {ep}: cut {f:.3f} all-cut at {t_all} s | carton max disp {disp*1000:.1f} mm | knife-left min {kl*100:.1f} cm | "
          f"left tips y (cm) thumb {tips[0,1]*100:.1f}, fingers {[round(float(v)*100,1) for v in tips[1:,1]]}, z {[round(float(v)*100,1) for v in tips[:,2]]}", flush=True)
    frames += [frames[-1]] * 10
imageio.mimsave(os.environ["OUT"], frames, fps=int(round(1 / dt / 2)))
