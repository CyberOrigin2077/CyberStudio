"""M3d controlled experiment: run the policy; 0.5 s after an env first reaches 'over target', a script takes over:
level the wrist (rx, ry -> 0), keep the policy's finger command frozen (hold the grip), lower slowly (closed-loop on
box bottom gap, <= 3 cm/s, slowing near the table), open the fingers once the box touches, then back off upward.
Compares the reward return with the policy left alone (same seed, penalties at full weight)."""
import argparse
from dataclasses import asdict
import torch
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
import dex_supermimic.tasks.lunchbox as task
from dex_supermimic.tasks.lunchbox import mdp
p = argparse.ArgumentParser(); p.add_argument("--checkpoint"); p.add_argument("--variant"); p.add_argument("--num-envs", type=int, default=256)
p.add_argument("--level", type=int, default=1); p.add_argument("--min-h", type=float, default=0.25); p.add_argument("--policy-variant", default=None); a = p.parse_args()
v = task.PLACE_VARIANTS[a.variant]

def run(script):
    torch.manual_seed(0)
    cfg = task.lunchbox_lift_env_cfg(play=True, **v["env"]); cfg.scene.num_envs = a.num_envs; cfg.auto_reset = False; cfg.events.pop("reset_pregrasp", None)
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = task.lunchbox_ppo_runner_cfg(**v["rl"]); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
    r = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); r.load(a.checkpoint, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = r.get_inference_policy(device="cuda:0")
    robot = env.scene["robot"]; wterm = env.action_manager._terms["wrist"]
    wids, _ = robot.find_joints(tuple(wterm._target_names), preserve_order=True)
    n, dev, dt = env.num_envs, env.device, float(env.step_dt)
    wscale = torch.tensor([0.006] * 3 + [0.03] * 3, device=dev)
    obs, _ = venv.reset(); env.common_step_counter = 10**8
    over_t = torch.full((n,), -1, device=dev); take = torch.zeros(n, dtype=torch.bool, device=dev)
    hold = None; fz = torch.full((n,), float("nan"), device=dev); t_touch = torch.full((n,), -1.0, device=dev)
    ret = torch.zeros(n, len(env.reward_manager.active_terms), device=dev)
    h_take = torch.full((n,), float("nan"), device=dev); done_any = torch.zeros(n, dtype=torch.bool, device=dev)
    with torch.no_grad():
        for t in range(int(env.max_episode_length)):
            act = pol(obs).clamp(-1, 1)
            s = mdp.place_state(env); q = robot.data.joint_pos[:, wids]
            if script:
                over_t = torch.where((s["stage"] == 2) & (env._max_lift >= a.min_h) & (over_t < 0), torch.full_like(over_t, t), over_t)
                new = (over_t >= 0) & (t - over_t >= 25) & ~take
                if hold is None: hold = torch.zeros(n, 6, device=dev); fhold = torch.zeros_like(act[:, 6:])
                hold = torch.where(new[:, None], q, hold); fhold = torch.where(new[:, None], act[:, 6:], fhold)
                h_take = torch.where(new, s["h"], h_take); take |= new
                T = hold.clone()
                if a.level: T[:, 3] = 0.0; T[:, 4] = 0.0
                gap = s["gap"]; time = t * dt
                touched = take & (gap < 0.003) & (t_touch < 0)
                t_touch = torch.where(touched, torch.full_like(t_touch, time), t_touch)
                fz = torch.where(touched & torch.isnan(fz), q[:, 2], fz)
                vdown = (gap / 0.05).clamp(0.1, 1.0) * 0.03 * dt * 3  # command step; servo tracks ~1/3 per step
                T[:, 2] = torch.where(t_touch < 0, q[:, 2] - vdown, fz)
                since = (time - t_touch).clamp(min=0.0)
                back = (t_touch >= 0) & (since > 1.5)
                T[:, 2] = torch.where(back, fz + 0.10 * ((since - 1.5) / 1.5).clamp(max=1.0), T[:, 2])
                aw = ((T - q) / wscale).clamp(-1, 1)
                af = fhold.clone()
                opening = (t_touch >= 0) & (since > 0.3)
                af = torch.where(opening[:, None], torch.full_like(af, -1.0), af)
                act = torch.where(take[:, None], torch.cat([aw, af], dim=-1), act)
            obs, _, _, _ = venv.step(act); env._manual_reset_pending.zero_()
            ret += env.reward_manager._step_reward * dt
            done_any |= mdp.place_state(env)["stage"] == 4
    s = mdp.place_state(env); names = env.reward_manager.active_terms; tot = ret.sum(1)
    sel = take if script else torch.ones(n, dtype=torch.bool, device=dev)
    lab = "SCRIPT" if script else "POLICY"
    print(f"{lab} took_over {float(take.float().mean()):.2f} h_at_takeover_cm {float(h_take.nanmedian())*100:.1f} reached_done {float(done_any.float().mean()):.2f} "
          f"done_at_end {float((s['stage']==4).float().mean()):.2f} placed_or_done_end {float((s['stage']>=3).float().mean()):.2f} total {float(tot.mean()):.1f}")
    print("   ", {nm: round(float(ret[:, i].mean()), 1) for i, nm in enumerate(names) if abs(float(ret[:, i].mean())) > 0.2})
    env.close(); return tot, take
tp, _ = run(False); ts, take = run(True)
print(f"PAIRED (same seed, envs taken over): policy {float(tp[take].mean()):.1f}  script {float(ts[take].mean()):.1f}  script better in {float((ts[take] > tp[take]).float().mean()):.0%}")
