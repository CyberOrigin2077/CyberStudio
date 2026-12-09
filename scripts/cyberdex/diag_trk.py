"""U4 diagnosis: where and how the left hand leaves the reference (mean action, play cfg, reference start, 64 envs).
env CKPTS=comma list, NOISE=1 to sample with the policy std."""
import os
from dataclasses import asdict
import numpy as np, torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm

TASK = "Dex-Track-Cut"; N = 64
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device
rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions); runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
am = env.action_manager; sl = {}; o = 0
for name in am.active_terms:
    d = am.get_term(name).action_dim; sl[name] = slice(o, o + d); o += d
R = env._tr; names = ["thumb", "index", "middle", "ring", "little"]
for ck in os.environ["CKPTS"].split(","):
    runner.load(ck, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
    pol = runner.get_inference_policy(device="cuda:0") if not os.environ.get("NOISE") else (lambda o: runner.alg.policy.act(o).detach())
    venv.reset(); obs = venv.get_observations(); rm = env.reward_manager
    alive = torch.ones(N, dtype=torch.bool, device=dev); log = []; endk = []
    for step in range(int(env.max_episode_length) + 1):
        with torch.no_grad(): a = pol(obs)
        k = env._tr_k.clone()
        obs, r, dones, _ = venv.step(a)
        e = (tm.tips(env, "left") - R["tips_left"][env._tr_k])  # (N,5,3) object frame
        wp, wr = tm.wrist_err(env, "left")
        log.append(dict(t=step * env.step_dt, k=float(env._tr_k[alive].float().mean()) if alive.any() else 0,
                        e=e[alive].mean(0).cpu().numpy() * 1000, en=torch.linalg.norm(e, dim=-1)[alive].mean(0).cpu().numpy() * 1000,
                        wp=float(wp[alive].mean()) * 1000, wr=float(wr[alive].mean()),
                        a_lw=a[alive][:, sl["left_wrist"]].mean(0).cpu().numpy(), a_lf=float(a[alive][:, sl["left_fingers"]].abs().mean()),
                        c=tm.contact(env, "left")[alive].float().mean(0).cpu().numpy(), rc=R["contact_left"][env._tr_k][alive].float().mean(0).cpu().numpy(),
                        terms={t: float(rm._step_reward[alive, i].mean()) for i, t in enumerate(rm.active_terms)}))
        d = dones.bool() & alive
        if d.any(): endk += env._tr_k[d].tolist()
        alive &= ~dones.bool()
        if not alive.any(): break
        if dones.any(): env.reset(env_ids=dones.nonzero().flatten())
    print(f"== {ck.split('/')[-2][-7:]}/{ck.split('/')[-1]}  noise={bool(os.environ.get('NOISE'))}  end ref step median {np.median(endk):.0f} (hold-contact starts at k {int(R['contact_left'].any(1).float().argmax())}), ended at t {log[-1]['t']:.1f}s")
    for L in log[::25] + [log[-1]]:
        print(f"t {L['t']:5.1f} k {L['k']:5.0f} | left tip err per finger (mm) {L['en'].round(0)} mean vec obj-frame (x,y,z) {L['e'].mean(0).round(0)} | "
              f"palm err {L['wp']:.0f} mm {L['wr']:.2f} rad | a left wrist {L['a_lw'].round(2)} |a| fingers {L['a_lf']:.2f} | contact {L['c'].round(1)} ref {L['rc'].round(0)}")
    tt = log[len(log) // 2]["terms"]
    print("  terms at mid-episode (per step, weighted): " + ", ".join(f"{k} {v:.2f}" for k, v in tt.items()))
