"""Rest-drift check: table top as a plane geom instead of a box geom (all DR on)."""
import sys, torch, mujoco
from mjlab.envs import ManagerBasedRlEnv
from mjlab.entity import EntityCfg
import dex_supermimic.assets.lunchbox_scene as scene
import dex_supermimic.tasks.lunchbox as task

def plane_table():
    spec = mujoco.MjSpec()
    body = spec.worldbody.add_body(name="table")
    body.add_geom(name="table_top", type=mujoco.mjtGeom.mjGEOM_PLANE, size=(scene.TABLE_HALF_SIZE[0], scene.TABLE_HALF_SIZE[1], 0.01),
                  friction=[scene.TABLE_FRICTION, 0.005, 0.0001], priority=scene.TABLE_PRIORITY, rgba=(0.62, 0.5, 0.38, 1.0))
    return spec

mode = sys.argv[1]
cfg = task.lunchbox_lift_env_cfg(**task.TRANSPORT_VARIANTS[""]["env"]); cfg.scene.num_envs = 512; cfg.auto_reset = False
cfg.events.pop("reset_pregrasp", None)
if mode == "plane":
    cfg.scene.entities["table"] = EntityCfg(spec_fn=plane_table)
env = ManagerBasedRlEnv(cfg, device="cuda:0"); env.reset()
box = env.scene["lunchbox"]
nw = env.action_manager._terms["wrist"].action_dim
A = torch.zeros(env.num_envs, env.action_manager.total_action_dim, device=env.device); A[:, nw] = -1.0
for _ in range(50): env.step(A); env._manual_reset_pending.zero_()
p0 = box.data.root_link_pos_w[:, :2].clone(); vmax = torch.zeros(env.num_envs, device=env.device)
ncon = []
for i in range(500):
    env.step(A); env._manual_reset_pending.zero_()
    vmax = torch.maximum(vmax, torch.linalg.norm(box.data.root_link_lin_vel_w, dim=-1))
drift = torch.linalg.norm(box.data.root_link_pos_w[:, :2] - p0, dim=-1)
print(f"table={mode:5s} (all DR incl. COM): drift>1cm {float((drift > 0.01).float().mean()):.1%}  median drift {float(drift.median())*100:.2f} cm  max speed median {float(vmax.median()):.3f} m/s")
env.close()
