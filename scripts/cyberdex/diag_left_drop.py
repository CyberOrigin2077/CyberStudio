"""Why does the left palm drop near the end? Policy vs policy with left-wrist actions zeroed from step K0. 256 envs, play cfg.
Logs per step (mean over alive envs): left palm z, carton z, left wrist joint target vs actual, left wrist actions, left contacts, reward terms."""
import os
from dataclasses import asdict
import numpy as np, torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm

TASK = os.environ.get("TASK", "Dex-Track-Cut2"); N = int(os.environ.get("N", 256)); K0 = int(os.environ.get("K0", 640))
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N
env = ManagerBasedRlEnv(cfg, device="cuda:0"); A = env.action_manager.total_action_dim
rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = runner.get_inference_policy(device="cuda:0")
am = env.action_manager; names = am.active_terms; print("action terms", names, [am.get_term(n).action_dim for n in names])
lt = am.get_term(names[0]); L = env.scene["left"]
jn = [L.joint_names[i] for i in lt._target_ids][:6]; print("first term joints[:6]", jn, "scale", lt._scale[:6] if hasattr(lt, "_scale") and torch.is_tensor(lt._scale) else getattr(lt, "_scale", None))
pid = L.find_bodies(["left_palm_link"])[0][0]; jid = lt._target_ids[:6]
rn = env.reward_manager.active_terms
for mode in ("policy", "zero_left_wrist"):
    venv.reset(); obs = venv.get_observations(); alive = torch.ones(N, dtype=torch.bool, device="cuda:0"); log = {}; ret = torch.zeros(N, device="cuda:0"); causes = {}
    for step in range(int(env.max_episode_length)):
        with torch.no_grad(): a = pol(obs).clamp(-1, 1)
        if mode != "policy" and step >= K0: a[:, :6] = 0.0
        obs, r, done, _ = venv.step(a); done = done.bool()
        ret += r * alive
        if step >= 560 and step % 10 == 0:
            m = alive & ~done
            if m.any():
                pz = (L.data.body_link_pos_w[m, pid, 2] - env.scene.env_origins[m, 2]).mean() * 1000
                oz = tm.obj_pose(env)[0][m, 2].mean() * 1000 if isinstance(tm.obj_pose(env), tuple) else float("nan")
                tgt = lt._processed_actions[m][:, :6].mean(0) if hasattr(lt, "_processed_actions") else None
                act = L.data.joint_pos[m][:, jid].mean(0)
                sr = env.reward_manager._step_reward[m].mean(0)
                log[step] = (int(m.sum()), float(pz), float(oz), (tgt - act).cpu().numpy() * 1000 if tgt is not None else None, a[m, :6].mean(0).cpu().numpy(),
                             float(tm.contact(env, "left")[m].float().sum(1).mean()), ((tm._of(env, L.data.body_link_pos_w[:, pid:pid + 1])[:, 0] - env._tr["wpos_left"][env._tr_k])[m].mean(0) * 1000).cpu().numpy(), float(env._tr_k[m].float().mean()),
                             {n: float(sr[i]) for i, n in enumerate(rn)})
        for i in torch.nonzero(done & alive).flatten().tolist():
            c = [n for n in env.termination_manager.active_terms if bool(env.termination_manager.get_term(n)[i])]; causes[str(c)] = causes.get(str(c), 0) + 1
        alive &= ~done
        if not alive.any(): break
    print(f"===== {mode} (K0={K0}) causes {causes} | return mean {float(ret.mean()):.1f}")
    for s, (n, pz, oz, d, aw, nc, we, k, sr) in sorted(log.items()):
        print(f"step {s} n {n} k {k:.0f} | palm z {pz:.1f} | obj z {oz:.1f} | wrist tgt-act {np.round(d,1) if d is not None else '-'} | left wrist a {np.round(aw,2)} | contacts {nc:.1f} | palm-ref (obj frame) {np.round(we,1)} mm")
        print("    rew " + " ".join(f"{n[:10]} {v:.2f}" for n, v in sr.items()))
