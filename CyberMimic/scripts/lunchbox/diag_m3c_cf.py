"""Counterfactual: policy as is vs policy + scripted wrist xy toward target after T0. Compares reward return per term."""
import argparse
from dataclasses import asdict
import torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
p = argparse.ArgumentParser(); p.add_argument("--checkpoint"); p.add_argument("--variant"); p.add_argument("--t0", type=float, default=10.0); p.add_argument("--sign", type=float, default=1.0); p.add_argument("--reward-variant", default=None); p.add_argument("--mode", default="steer")
a = p.parse_args()
v = task.PLACE_VARIANTS[a.variant]
def run(steer):
    torch.manual_seed(0)
    cfg = task.lunchbox_lift_env_cfg(play=True, **task.PLACE_VARIANTS[a.reward_variant or a.variant]["env"]); cfg.scene.num_envs = 128; cfg.auto_reset = False; cfg.events.pop("reset_pregrasp", None)
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = task.lunchbox_ppo_runner_cfg(**v["rl"]); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
    r = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); r.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = r.get_inference_policy(device="cuda:0")
    obs, _ = venv.reset(); env.common_step_counter = 10**8; dt = float(env.step_dt)
    ret = torch.zeros(128, len(env.reward_manager.active_terms), device="cuda:0")
    with torch.no_grad():
        for t in range(int(env.max_episode_length)):
            act = pol(obs).clamp(-1, 1)
            if steer and t * dt >= a.t0:
                if a.mode == "steer":
                    b2t = mdp.box_to_target_xy(env)  # target - box? sign checked via --sign
                    act[:, 0:2] = (a.sign * b2t / 0.02).clamp(-1, 1)
                else:  # lower: wrist z down (slower near the table) until the box touches, keep the policy otherwise
                    gap = mdp.box_lowest_corner_z(env)
                    act[:, 2] = torch.where(gap > 0.003, -(gap / 0.05).clamp(0.2, 1.0), torch.zeros_like(gap))
            obs, _, _, _ = venv.step(act); env._manual_reset_pending.zero_()
            ret += env.reward_manager._step_reward * dt
    s = mdp.place_state(env)
    print("steer" if steer else "policy", "d_end", round(float(s["d"].median()), 3), "stage_end", [round(float((s["stage"]==k).float().mean()),2) for k in range(5)], "total", round(float(ret.sum(1).mean()), 1))
    print("   ", {n: round(float(ret[:, i].mean()), 1) for i, n in enumerate(env.reward_manager.active_terms) if abs(float(ret[:, i].mean())) > 0.3})
    env.close()
run(False); run(True)
