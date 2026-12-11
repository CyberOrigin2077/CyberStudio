"""零残差、1 个环境，看前 N 步：指尖误差、手腕/手指 关节实际 vs 目标。"""
import torch, numpy as np
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.track import track_mdp as tm
cfg = load_env_cfg("Dex-Track-Spray", play=True); cfg.scene.num_envs = 1
for k in list(cfg.terminations):
    if k not in ("time_out",): cfg.terminations.pop(k)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset(); E = env.scene["right"]; R = env._tr
A = torch.zeros(1, env.action_manager.total_action_dim, device=env.device)
print("joint names", E.joint_names[:8])
for s in range(160):
    env.step(A)
    if s % 10 == 0:
        k = int(env._tr_k[0]); q = E.data.joint_pos[0].cpu().numpy(); qt = R["q_right"][k].cpu().numpy(); qr = R["qs_right"][k].cpu().numpy()
        print(f"s {s:3d} k {k:4d} tip {tm.tip_err(env,'right')[0]*1000:5.1f} mm | wrist q-ref {np.round((q[:6]-qr[:6])*[100,100,100,57.3,57.3,57.3],1)} (cm,deg) | finger |q-ref| max {np.abs(q[6:]-qr[6:]).max():.2f} rad")
