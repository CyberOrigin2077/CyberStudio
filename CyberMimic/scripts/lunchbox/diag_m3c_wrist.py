import argparse
from dataclasses import asdict
import torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
p = argparse.ArgumentParser(); p.add_argument("--checkpoint"); p.add_argument("--variant"); a = p.parse_args()
v = task.PLACE_VARIANTS[a.variant]
cfg = task.lunchbox_lift_env_cfg(play=True, **v["env"]); cfg.scene.num_envs = 256; cfg.auto_reset = False; cfg.events.pop("reset_pregrasp", None)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = task.lunchbox_ppo_runner_cfg(**v["rl"]); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
r = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); r.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = r.get_inference_policy(device="cuda:0")
rob = env.scene["robot"]; names = rob.joint_names; lim = rob.data.soft_joint_pos_limits[0]
wi = [i for i, n in enumerate(names)][:6]
obs, _ = venv.reset(); env.common_step_counter = 10**8
with torch.no_grad():
    for t in range(int(env.max_episode_length)):
        act = pol(obs).clamp(-1, 1); obs, _, _, _ = venv.step(act); env._manual_reset_pending.zero_()
        if t in (100, 400, 1000):
            q = rob.data.joint_pos[:, wi]
            print("t", t*0.02, "wrist joints", [names[i] for i in wi])
            print("  q median ", [round(x, 3) for x in q.median(0).values.tolist()])
            print("  lo/hi    ", [(round(float(lim[i,0]),3), round(float(lim[i,1]),3)) for i in wi])
            print("  at limit frac", [round(float(((q[:,k]-lim[i,0]).abs()<0.005).float().mean()+((q[:,k]-lim[i,1]).abs()<0.005).float().mean()),2) for k,i in enumerate(wi)])
            print("  wrist action median", [round(x,2) for x in act[:, :6].median(0).values.tolist()])
            s = mdp.place_state(env); print("  d median", float(s["d"].median()), "box_to_target obs median", mdp.box_to_target_xy(env).median(0).values.tolist())
