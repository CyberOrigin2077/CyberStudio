"""Route A: record a trained Dex-Track-Cut policy (mean actions clipped as in training, play cfg, reference start).
Usage: CKPT=... EPS=2 OUT=... python scripts/cyberdex/play_track.py"""
import os
from dataclasses import asdict
import imageio, torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm

TASK = os.environ.get("TASK", "Dex-Track-Cut")
torch.manual_seed(int(os.environ.get("SEED", 0)))
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = 1
cfg.viewer.elevation, cfg.viewer.distance = -40.0, 1.1
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array")
rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0")
policy = runner.get_inference_policy(device="cuda:0")
dt = env.step_dt; frames = []
for ep in range(int(os.environ.get("EPS", 2))):
    venv.reset(); obs = venv.get_observations(); oe = 0.0; dmin = 9.0; te = []; st = 0.0
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): obs, _, done, _ = venv.step(policy(obs))
        if bool(done[0]):
            cause = [n for n in env.termination_manager.active_terms if bool(env.termination_manager.get_term(n)[0])]
            break
        oe = max(oe, float(tm.obj_err(env)[0][0])); dmin = min(dmin, float(tm.tool_other_dist(env)[0]))
        te.append(float(tm.tip_err(env, "left")[0])); st = float(env._tr_obj.state(env)[0, 0])
        if step % 2 == 0: frames.append(env.render())
    else:
        cause = ["episode end"]
    print(f"EP {ep}: end {cause} at {step*dt:.1f} s | object state {st:.3f} | obj err max {oe*1000:.1f} mm | tool-other min {dmin*100:.1f} cm | "
          f"left tips vs ref median {sorted(te)[len(te)//2]*1000:.1f} mm", flush=True)
    frames += [frames[-1]] * 10
imageio.mimsave(os.environ["OUT"], frames, fps=int(round(1 / dt / 2)))
