"""Why is the left hand not holding: per 50 steps, clock k, tool/obj/state err, left palm offset from reference (object frame),
left tip err, left finger contacts, knife-left distance, mean |residual action| per action term (nominal 2 N, mean action)."""
import os
from dataclasses import asdict
import torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm
TASK = "Dex-Track-Cut2"; N = 256
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = load_rl_cfg(TASK)
venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
pol = None
if os.environ.get("CKPT"):
    runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0")
    pol = runner.get_inference_policy(device="cuda:0")
venv.reset(); obs = venv.get_observations(); am = env.action_manager; K = env._tr["K"]
names = list(am.active_terms); dims = am.action_term_dim
for step in range(int(env.max_episode_length) + 1):
    with torch.no_grad():
        a = pol(obs) if pol is not None else torch.zeros(N, am.total_action_dim, device=env.device)
        obs, r, dones, _ = venv.step(a)
    if step % 25 == 0 and 400 <= step <= 725:
        from dex_supermimic.tasks.unbox import cut_mdp as cm
        p = cm.knife_tip_carton(env); ins = cm._in_slot(p)
        rp = tm.tool_pts(env)[:, 0] - env._tr["tool"][env._tr_k][:, 0]
        print(f"KN step {step} k {env._tr_k.float().median():.0f} | tip carton-frame x {p[:,0].median()*1000:.0f} y {p[:,1].median()*1000:.1f} (|y|>3: {(p[:,1].abs()>0.003).float().mean():.2f}) z {p[:,2].median()*1000:.1f} mm (z>1: {(p[:,2]>0.001).float().mean():.2f}, z<-6: {(p[:,2]<-0.006).float().mean():.2f}) | in slot {ins.float().mean():.2f} | tip-site minus ref (obj frame) {(rp.median(0).values*1000).cpu().numpy().round(1)} mm | cut {cm.cut_fraction(env).median():.2f} ref {env._tr['state'][env._tr_k][:,0].median():.2f}", flush=True)
    if False:
        ac = a.clamp(-1, 1); parts = torch.split(ac, dims, dim=1)
        wp, wr = tm.wrist_err(env, "left"); ep, _ = tm.obj_err(env)
        print(f"step {step} k {env._tr_k.float().median():.0f}/{K-1} | tool {tm.tool_err(env).median()*1000:.1f} obj {ep.median()*1000:.1f} mm state {tm.state_err(env).median():.2f} | "
              f"L palm off {wp.median()*1000:.1f} mm {wr.median():.3f} rad, L tip {tm.tip_err(env,'left').median()*1000:.1f} mm, L contacts {tm.contact(env,'left').float().mean(0).cpu().numpy().round(2)} "
              f"ref {env._tr['contact_left'][env._tr_k].float().mean(0).cpu().numpy().round(2)} | knife-L {tm.tool_other_dist(env).median()*100:.1f} cm | "
              + " ".join(f"{n} {p.abs().mean():.2f}" for n, p in zip(names, parts)) + f" | dones {int(dones.sum())}", flush=True)
    if dones.any(): break
