"""Record a trained Dex-Track-Cut policy in HD from a configurable camera (default: seated person's eye, behind the hands).
Usage: CKPT=... OUT=... [W=1920 H=1080 AZ=-90 EL=-45 DIST=0.7 FOVY=45 LOOKAT=x,y,z EPS=1 EVERY=1 STILL=frame.png STILL_STEP=600] python scripts/cyberdex/play_hd.py"""
import os
from dataclasses import asdict
import imageio, torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from mjlab.viewer import ViewerConfig

g = os.environ.get
TASK = g("TASK", "Dex-Track-Cut2")
torch.manual_seed(int(g("SEED", 0)))
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = 1
v = cfg.viewer
v.width, v.height = int(g("W", 1920)), int(g("H", 1080))
v.azimuth, v.elevation, v.distance = float(g("AZ", -90)), float(g("EL", -45)), float(g("DIST", 0.7))
v.fovy = float(g("FOVY", 45)); v.max_extra_envs = 0
if g("LOOKAT"):
    v.origin_type = ViewerConfig.OriginType.WORLD; v.lookat = tuple(float(x) for x in g("LOOKAT").split(","))
env = ManagerBasedRlEnv(cfg, device="cuda:0", render_mode="rgb_array")
m = env.sim.mj_model; m.vis.global_.offwidth = max(m.vis.global_.offwidth, v.width); m.vis.global_.offheight = max(m.vis.global_.offheight, v.height)
rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
if g("ZERO"):  # zero residual: the reference itself
    policy = lambda obs: torch.zeros(1, env.action_manager.total_action_dim, device="cuda:0")
else:
    runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
    runner.load(g("CKPT"), load_cfg={"actor": True}, strict=True, map_location="cuda:0")
    policy = runner.get_inference_policy(device="cuda:0")
dt = env.step_dt; every = int(g("EVERY", 1)); frames = []
for ep in range(int(g("EPS", 1))):
    venv.reset(); obs = venv.get_observations()
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): obs, _, done, _ = venv.step(policy(obs))
        if bool(done[0]): break
        if g("STILL") and step == int(g("STILL_STEP", 600)):
            imageio.imwrite(g("STILL"), env.render()); print("still saved", flush=True)
            if not g("OUT"): raise SystemExit
        if g("OUT") and step % every == 0: frames.append(env.render())
    print(f"EP {ep}: {step} steps", flush=True)
    if frames: frames += [frames[-1]] * int(round(0.5 / (dt * every)))
if g("OUT"):
    imageio.mimsave(g("OUT"), frames, fps=int(round(1 / (dt * every))), quality=9, macro_block_size=8)
