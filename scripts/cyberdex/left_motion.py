"""How much does the left hand move during the hold+cut (from the first reference contact to the end)?
Zero residual (= reference) vs a policy (CKPT). Palm position (env frame) and finger joint angles, env 0, play cfg."""
import os
from dataclasses import asdict
import numpy as np, torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm

TASK = os.environ.get("TASK", "Dex-Track-Cut")
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = 1
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; A = env.action_manager.total_action_dim
rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
R = env._tr; k_hold = int(R["contact_left"].any(1).float().argmax()); k_cut = int((R["state"][:, 0] > 0).float().argmax())
print(f"reference: first left contact k {k_hold} ({k_hold*env.step_dt:.1f} s), cut starts k {k_cut} ({k_cut*env.step_dt:.1f} s)")
q = R["q_left"]; fin = slice(6, 27)
print(f"reference joint TARGETS from first contact to end: wrist range {(q[k_hold:, :6].amax(0)-q[k_hold:, :6].amin(0)).cpu().numpy().round(4)}, finger max range {(q[k_hold:, fin].amax(0)-q[k_hold:, fin].amin(0)).max():.3f} rad")
L = env.scene["left"]; pid = L.find_bodies(["left_palm_link"])[0][0]
for name in ["zero"] + os.environ.get("CKPTS", "").split(","):
    if not name: continue
    if name != "zero":
        runner.load(name, load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = runner.get_inference_policy(device="cuda:0")
    venv.reset(); obs = venv.get_observations(); P = []; Q = []; ks = []; AW = []
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): a = torch.zeros(1, A, device=dev) if name == "zero" else pol(obs)
        obs, _, done, _ = venv.step(a)
        if bool(done[0]): break
        P.append((L.data.body_link_pos_w[0, pid] - env.scene.env_origins[0]).cpu().numpy()); Q.append(L.data.joint_pos[0, fin].cpu().numpy())
        ks.append(int(env._tr_k[0])); AW.append(a[0, :6].clamp(-1, 1).cpu().numpy())
    P, Q, ks, AW = map(np.array, (P, Q, ks, AW))
    for lab, m in (("hold (contact..cut start)", (ks >= k_hold) & (ks < k_cut)), ("cut (cut start..end)", ks >= k_cut)):
        p = P[m]; qq = Q[m]; aw = AW[m]
        print(f"{name.split('/')[-2][-8:] if name != 'zero' else 'reference (zero residual)'} {lab}: palm range xyz {((p.max(0)-p.min(0))*1000).round(1)} mm, "
              f"palm path {np.linalg.norm(np.diff(p, axis=0), axis=1).sum()*1000:.0f} mm, finger joint max range {(qq.max(0)-qq.min(0)).max():.3f} rad, "
              f"left wrist action std {aw.std(0).round(2)}", flush=True)
