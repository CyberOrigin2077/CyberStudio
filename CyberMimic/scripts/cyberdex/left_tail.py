"""Left palm trajectory over the last part of an episode: reference (ref file wrist_l + zero-residual replay) vs a policy."""
import os
from dataclasses import asdict
import numpy as np, torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner

TASK = os.environ.get("TASK", "Dex-Track-Cut2")
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = 1
env = ManagerBasedRlEnv(cfg, device="cuda:0"); A = env.action_manager.total_action_dim
rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
R = env._tr; K = R["q_left"].shape[0]
print("ref keys", sorted(R.keys()))
cs = R["contact_left"].float().sum(1).cpu().numpy(); st = R["state"][:, 0].cpu().numpy()
for k in range(500, K, 20): print(f"ref k {k} t {k*env.step_dt:.2f} s | left contacts {cs[k]:.0f} | state {st[k]:.3f}" + (f" | wrist_l {np.round(R['wrist_l'][k].cpu().numpy()[:3]*1000,1)}" if "wrist_l" in R else ""))
L = env.scene["left"]; pid = L.find_bodies(["left_palm_link"])[0][0]
for name in ["zero", os.environ["CKPT"]]:
    if name != "zero":
        runner.load(name, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = runner.get_inference_policy(device="cuda:0")
    venv.reset(); obs = venv.get_observations(); rows = []
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): a = torch.zeros(1, A, device="cuda:0") if name == "zero" else pol(obs)
        k = int(env._tr_k[0])
        obs, _, done, _ = venv.step(a)
        p = (L.data.body_link_pos_w[0, pid] - env.scene.env_origins[0]).cpu().numpy() * 1000
        rows.append((step, k, p))
        if bool(done[0]):
            cause = [n for n in env.termination_manager.active_terms if bool(env.termination_manager.get_term(n)[0])]; break
    print(f"== {'reference replay' if name=='zero' else 'policy'}: ended step {step} ({step*env.step_dt:.2f} s) {cause}")
    for s, k, p in rows[-160::10] + [rows[-1]]: print(f"step {s} t {s*env.step_dt:.2f} ref k {k} | palm {np.round(p,1)} mm")
