"""Route A flap extra eval: carton xy displacement (from the reference start and from each episode's start) and the two hands' minimum
surface distance / contact, for a trained policy (mean actions clipped as in training), nominal (play cfg) and train DR.
env: TASK (Dex-Track-Flap), CKPT, MODES=nominal,train, N=32, SEED (default random), EVERY=1 (hand-distance stride, steps)."""
import os
from dataclasses import asdict
import numpy as np, torch, mujoco as mj
from scipy.spatial import cKDTree
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import RslRlVecEnvWrapper, MjlabOnPolicyRunner
from dex_supermimic.tasks.track import track_mdp as tm

TASK = os.environ.get("TASK", "Dex-Track-Flap"); N = int(os.environ.get("N", 32)); EV = int(os.environ.get("EVERY", 1))
for mode in os.environ.get("MODES", "nominal,train").split(","):
    cfg = load_env_cfg(TASK, play=(mode == "nominal")); cfg.scene.num_envs = N; cfg.auto_reset = False
    if "SEED" in os.environ: cfg.seed = int(os.environ["SEED"])
    env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device
    rl = load_rl_cfg(TASK); venv = RslRlVecEnvWrapper(env, clip_actions=rl.clip_actions)
    runner = MjlabOnPolicyRunner(venv, asdict(rl), device="cuda:0")
    runner.load(os.environ["CKPT"], load_cfg={"actor": True}, strict=True, map_location="cuda:0"); pol = runner.get_inference_policy(device="cuda:0")
    md = env.sim.mj_model; dd = mj.MjData(md)
    col = lambda g: md.geom_contype[g] | md.geom_conaffinity[g]
    side = lambda g: md.body(md.geom_bodyid[g]).name.split("/")[0]
    GL = [g for g in range(md.ngeom) if col(g) and side(g) == "left"]; GR = [g for g in range(md.ngeom) if col(g) and side(g) == "right"]
    assert all(md.geom_type[g] == mj.mjtGeom.mjGEOM_MESH for g in GL + GR)
    RL, RR = md.geom_rbound[GL], md.geom_rbound[GR]
    def surf(g, h=1e-3):  # mesh surface points <= h apart (raw vertices are up to 10 mm apart on flat faces)
        m = md.geom_dataid[g]; V = md.mesh_vert[md.mesh_vertadr[m]: md.mesh_vertadr[m] + md.mesh_vertnum[m]]
        T = V[md.mesh_face[md.mesh_faceadr[m]: md.mesh_faceadr[m] + md.mesh_facenum[m]]]; P = [V]
        for t in T:
            k = int(np.ceil(max(np.linalg.norm(t[1] - t[0]), np.linalg.norm(t[2] - t[1]), np.linalg.norm(t[0] - t[2])) / h))
            if k > 1:
                u, v = np.meshgrid(np.arange(k + 1), np.arange(k + 1)); s = u + v <= k
                P.append((t[0] * (k - u[s] - v[s])[:, None] + t[1] * u[s][:, None] + t[2] * v[s][:, None]) / k)
        return np.concatenate(P)
    SP = {g: surf(g) for g in GL + GR}
    TR = {g: cKDTree(SP[g]) for g in GR}  # right-hand trees in their own geom frames, built once

    def pair_dist(gl, gr):
        w = dd.geom_xpos[gl] + SP[gl] @ dd.geom_xmat[gl].reshape(3, 3).T
        d = TR[gr].query((w - dd.geom_xpos[gr]) @ dd.geom_xmat[gr].reshape(3, 3), distance_upper_bound=0.02)[0]
        return float(min(d.min(), 0.02))
    C = env.scene["carton"]; ref = os.path.join(os.path.dirname(tm.__file__), "data", os.environ.get("REF", "ref_flap.npz"))
    p0 = torch.tensor(np.load(ref)["obj_pose"][0, :2], device=dev, dtype=torch.float32)  # carton start (env frame)
    venv.reset(); obs = venv.get_observations()
    alive = torch.ones(N, dtype=torch.bool, device=dev); dmax = torch.zeros(N, device=dev); dself = torch.zeros(N, device=dev)
    # train DR resets the carton up to +-2 cm (xy_range), so the ref-start distance mixes in the reset offset
    s0 = env._carton_start[:, :2].clone()
    hmin = np.full(N, 9.0); hcon = np.zeros(N, bool); succ = np.zeros(N, bool)
    for step in range(int(env.max_episode_length) + 1):
        with torch.no_grad(): obs, _, dones, _ = venv.step(pol(obs))
        cxy = C.data.root_link_pos_w[:, :2] - env.scene.env_origins[:, :2]
        dmax = torch.where(alive, torch.maximum(dmax, torch.linalg.norm(cxy - p0, dim=1)), dmax)
        dself = torch.where(alive, torch.maximum(dself, torch.linalg.norm(cxy - s0, dim=1)), dself)
        if step % EV == 0:
            q = env.sim.data.qpos.cpu().numpy(); al = alive.cpu().numpy()
            for i in np.nonzero(al)[0]:
                dd.qpos[:] = q[i]; mj.mj_forward(md, dd)
                for ci in range(dd.ncon):
                    c = dd.contact[ci]
                    if {side(c.geom1), side(c.geom2)} == {"left", "right"}: hcon[i] = True
                # bounding-sphere gap is a lower bound (can be negative), so it only stands in for pairs >= 2 cm apart;
                # closer pairs use surface points. mj_geomDistance returned 0 for finger meshes ~2 cm apart.
                gap = np.linalg.norm(dd.geom_xpos[GL][:, None] - dd.geom_xpos[GR][None], axis=2) - RL[:, None] - RR[None]
                far = gap >= 0.02
                if far.any(): hmin[i] = min(hmin[i], float(gap[far].min()))
                for a, b in zip(*np.nonzero(~far)):
                    hmin[i] = min(hmin[i], pair_dist(GL[a], GR[b]))
        d = dones.bool() & alive
        if d.any():
            s = env.termination_manager.get_term("success").bool() & d; succ |= s.cpu().numpy()
            alive &= ~dones.bool()
        if not alive.any(): break
        if dones.any(): env.reset(env_ids=dones.nonzero().flatten())
    dm = dmax.cpu().numpy() * 1000; ds = dself.cpu().numpy() * 1000
    print(f"{mode}: n {N} | success {succ.mean():.3f} | carton xy disp max per ep, from ref start: median {np.median(dm):.1f} mm p95 {np.percentile(dm,95):.1f} max {dm.max():.1f}"
          f"; from episode start: median {np.median(ds):.1f} mm p95 {np.percentile(ds,95):.1f} max {ds.max():.1f} | "
          f"hands min surface dist: median {np.median(hmin)*100:.2f} cm min {hmin.min()*100:.2f} cm, eps < 1 cm {(hmin < 0.01).mean():.3f} | eps with hand-hand contact {hcon.mean():.3f}", flush=True)
    env.close()
