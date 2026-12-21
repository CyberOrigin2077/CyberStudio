"""策略（CKPT）理想条件 N 个环境：记录每个环境时钟最后停住时的每指指尖误差、接触、瓶子误差（spray1 卡在 k~175）。"""
import os, torch
from dataclasses import asdict
import dex_supermimic.tasks.ego  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.ego import track_mdp as tm
TASK = "Dex-Ego-Spray"; N = int(os.environ.get("N", 64)); CK = os.environ["CKPT"]
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N; cfg.auto_reset = False
cfg.terminations = {k: v for k, v in cfg.terminations.items() if k in ("time_out", "nan_guard")}
env = ManagerBasedRlEnv(cfg, device="cuda:0"); rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0"); runner.load(CK, load_cfg={"actor": True}, strict=True, map_location="cuda:0")
pol = runner.get_inference_policy(device="cuda:0"); venv.reset(); obs = venv.get_observations()
for s in range(300):
    with torch.no_grad(): obs, _, _, _ = venv.step(pol(obs))
    if s in (150, 200, 299):
        R = env._tr; k = env._tr_k
        e = torch.linalg.norm(tm.tips(env, "right") - R["tips_right"][k], dim=-1) * 1000
        c = tm.contact(env, "right").float(); rc = R["contact_right"][k].float(); ep, er = tm.obj_err(env)
        print(f"step {s}: k 中位 {k.float().median():.0f}；每指误差中位 mm {e.median(0).values.cpu().numpy().round(1)} 最大 {e.max(0).values.cpu().numpy().round(0)}；"
              f"门槛 {R['gate_right'][k].median()*1000:.0f} mm；实际接触率 {c.mean(0).cpu().numpy().round(2)} 参考 {rc.mean(0).cpu().numpy().round(2)}；瓶子误差 {ep.median()*1000:.1f} mm {er.median()*57.3:.1f}°")
