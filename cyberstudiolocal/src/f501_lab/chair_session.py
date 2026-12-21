"""Apollo chair segment: real 1 kHz MuJoCo integration with local, force-conditioned residuals.

The material is cold-loaded only by prepare(). All simulation entries run in a
dedicated 3.17 interpreter to match the binary model. No custom code is imported
from the release. Historical trajectories are never written into running state.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

import numpy as np


W = Path("F501/current/runs/wbrl/return_chair")
CHAIR = Path("F501/pipeline/chair/apollo")
META = Path("F501_contact/policy/assets/apollo/meta.json")
TASK = Path("Studio_F501/tasks/02_chair/task.json")
MODEL = CHAIR / "scene.mjb"
SOURCES = {
    MODEL: "08ed4bd38af4013bf53513c54fd321f025a9786190a8a028474fad54a0d52c79",
    META: "97b4e9d4d90719722db6fa5e470a2e46f82dd16c27d71b7d2c9fb892db6bde14",
    W / "soft2400.npz": "a67035e2e6da38fef2685f7a232c9e924bcea451faf88584886725f1d34f8fb8",
    W / "soft2400.json": "79bd7e61dd1eb316b5bade810613b601d0f66a4202afc20fefe0f0c2c7d697a3",
    W / "verified.npz": "11e699167fde444d75ec2661fe56097bd73095c4e71a6b53d7965fff281dfb61",
    TASK: "b8f1ab6bd479a7bdeeb64f3e206950767346b15cd696a4602c1aa27a03f333ce",
}
PROTOCOL = "F501.Chair.Soft2400.v1"
START, END = 6000, 11120
FORK, LOCAL_END, TOTAL, STRIDE = 10200, 11600, 14720, 20
MODES = ("support", "release", "both")
CHANNELS = [6, 8, 9, 34, 36, 37]
FORCES = ["left_hand", "right_hand", "nonhand", "left_armrest", "right_armrest"]
LIMITS = ("从已记录的前序交接状态开始，仅复核椅子段。扶手区域采用既定椅体局部坐标框，"
          "统计法向接触力，未测垂直分力。未复跑起步、点火或其他物体的完整动力学，未验证真机。")
SNAPSHOT = "225829a79a87e278770a281a809536e157b76dd5c4cd4ea9ad4d367e02b87374"


def _sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _read(path):
    return json.loads(path.read_text(encoding="utf8"))


def _write(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")


def _digest(data):
    digest = hashlib.sha256(SOURCES[MODEL].encode())
    for key in sorted(data):
        digest.update(key.encode())
        digest.update(np.asarray(data[key], dtype="<f8").tobytes())
    return digest.hexdigest()


def prepare(training_root, dest):
    """Create a pinned model + numerical snapshot. No MuJoCo version needed here."""
    source, root = Path(training_root).resolve(), Path(dest).resolve()
    if root.is_relative_to(source):
        raise ValueError("快照需要在原素材目录外")
    if root.exists() and any(root.iterdir()):
        if (root / "manifest.json").is_file():
            return _verify(root)[0]
        raise ValueError("请使用空目录")
    for name, expected in SOURCES.items():
        if _sha(source / name) != expected:
            raise ValueError(f"椅子实验原始摘要不匹配 · {name}")
    if _read(source / META)["feet_bodies"] != ["l_foot_link", "r_foot_link"]:
        raise ValueError("足底配置不同")
    with np.load(source / W / "soft2400.npz", allow_pickle=False) as z, \
            np.load(source / W / "verified.npz", allow_pickle=False) as previous:
        if (not np.array_equal(z["qpos"][0, :81], previous["q"][-1, :81])
                or not np.array_equal(z["vinit"][:80], previous["v"][:80])):
            raise ValueError("交接前后的机器人位置或速度不一致")
        data = dict(initial=z["qpos"][0], velocity=z["vinit"], commands=z["ctrl"],
                    table_pos=z["table_pos"], table_quat=z["table_quat"], archive=z["qpos"][1:],
                    ratio=np.asarray(_read(source / W / "soft2400.json")["params"][8]),
                    target=np.asarray(_read(source / TASK)["T_world_target"])[:3, 3])
    doc = dict(schema_version="F501ChairSnapshot.v1", scene_id="F501", robot="Apollo + CyberHand",
               protocol=PROTOCOL, snapshot_sha256=_digest(data), mujoco="3.17.0", step_s=.001,
               steps=TOTAL, handoff_s=57.972, scene="scene.mjb", tasks=[{"id": "02_chair"}],
               sources={str(k): v for k, v in SOURCES.items()}, limits=LIMITS)
    root.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(source / MODEL, root / "scene.mjb")
    np.savez_compressed(root / "window.npz", **data)
    _write(root / "manifest.json", doc)
    return doc


def _verify(root):
    doc = _read(root / "manifest.json")
    if (doc.get("protocol") != PROTOCOL or doc.get("snapshot_sha256") != SNAPSHOT
            or _sha(root / "scene.mjb") != SOURCES[MODEL]):
        raise ValueError("椅段场景或快照协议不匹配")
    with np.load(root / "window.npz", allow_pickle=False) as z:
        data = {k: z[k] for k in z.files}
    if _digest(data) != SNAPSHOT:
        raise ValueError("椅段输入已变化")
    return doc, data


def _measure(mj, model, d, categories, cb, forces, buf):
    """Sum normal forces, classifying contact points in the *moving* chair frame."""
    rot = d.xmat[cb].reshape(3, 3)
    pos = d.xpos[cb]
    for j, c in enumerate(d.contact):
        b1, b2 = model.geom_bodyid[c.geom1], model.geom_bodyid[c.geom2]
        if b1 == cb:
            b1, b2 = b2, b1
        if b2 != cb or b1 == 0 or b1 >= cb:
            continue
        side = categories[b1]
        mj.mj_contactForce(model, d, j, buf)
        force = max(0., buf[0])
        forces[side] += force
        if side < 2:
            x, y, z = (c.pos - pos) @ rot
            # Frozen armrest_L/R bounds from f501-apollo-02_chair v0.2.0.
            if (-.3 <= x <= .32 and .06 <= z <= .3
                    and ((side == 0 and .12 <= y <= .37) or (side == 1 and -.37 <= y <= -.1))):
                forces[3 + side] += force


def feedback(gains, step, loads, previous):
    """Two phase-specific sets of gains for six shoulder/elbow targets."""
    if step < END:
        signal = np.clip((25. - loads) / 25., -1., 1.)
        gains = gains[:6]
    else:
        signal = np.clip(loads / 25., 0., 1.)
        gains = gains[6:]
    return previous * .75 + .25 * np.clip(gains * np.repeat(signal, 3), -.018, .018)


class Plant:
    def __init__(self, snapshot):
        import mujoco as mj
        if mj.__version__ != "3.17.0":
            raise RuntimeError("scene.mjb 要求专用的 MuJoCo 3.17.0 解释器")
        self.mj = mj
        root = Path(snapshot)
        self.doc, self.data = _verify(root)
        self.m = m = mj.MjModel.from_binary_path(str(root/"scene.mjb"))
        if ((m.nq, m.nv, m.nu) != (88, 86, 74) or abs(m.opt.timestep-.001) > 1e-12
                or m.jnt_qposadr[-1] != 81):
            raise ValueError("场景的关节布局或时间步长不一致")
        self.cb = m.body("obj_chair0").id
        self.categories = np.full(m.nbody, 2)
        for j in range(m.nbody):
            name = m.body(j).name
            if name.startswith("L_P"):
                self.categories[j] = 0
            elif name.startswith("R_P"):
                self.categories[j] = 1
        # Match inspect_joint.py soft2400. Never change these in policy search.
        feet = [m.body(n).id for n in ("l_foot_link", "r_foot_link")]
        m.geom_condim[:] = 3
        m.geom_friction[np.isin(m.geom_bodyid, feet) & (m.geom_type == 7), 0] = .65
        m.opt.cone = 1
        m.opt.impratio = float(self.data["ratio"])
        m.geom_friction[self.categories[m.geom_bodyid] < 2, 0] = 1.5
        d = self.d = mj.MjData(m)
        d.mocap_pos[:] = self.data["table_pos"]
        d.mocap_quat[:] = self.data["table_quat"]
        d.qpos[:] = self.data["initial"]
        d.qvel[:] = self.data["velocity"]
        self.q = np.empty((TOTAL // STRIDE, 88))
        self.f = np.zeros((TOTAL, 5))
        self.ctrl = np.empty((TOTAL, 74))
        self._advance(0, FORK, np.zeros(12), np.zeros(6))
        # Use the actual fully integrated state, including solver warm-start,
        # for every branch. Identical controls before FORK are calculated once.
        self.state_type = mj.mjtState.mjSTATE_INTEGRATION
        self.fork = np.empty(mj.mj_stateSize(m, self.state_type))
        mj.mj_getState(m, d, self.fork, self.state_type)

    def _advance(self, start, stop, gains, bias):
        mj, m, d = self.mj, self.m, self.d
        buf = np.zeros(6)
        delta = np.zeros(6)
        ctrl = self.data["commands"]
        for i in range(start, stop):
            if i <= 500:
                m.geom_solref[[115, 124], 0] = .005 + .015 * max(0., 1-i/500)**2
            d.ctrl[:] = ctrl[i]
            if FORK <= i < LOCAL_END:
                if i % 10 == 0:
                    delta = feedback(gains, i, self.f[i-10:i, 3:5].mean(0), delta)
                d.ctrl[CHANNELS] += delta + bias
            self.ctrl[i] = d.ctrl
            mj.mj_step(m, d)
            _measure(mj, m, d, self.categories, self.cb, self.f[i], buf)
            if (i+1) % STRIDE == 0:
                self.q[i//STRIDE] = d.qpos
        if (abs(d.time-stop*.001) > 1e-7 or np.any(d.warning.number)
                or not np.all(np.isfinite(self.q[:stop//STRIDE])) or not np.all(np.isfinite(self.f[:stop]))):
            raise ArithmeticError("积分出现非有限值、时间中断或动力学警告")

    def simulate(self, gains, seed, *, local=False, save=False):
        stop = LOCAL_END if local else TOTAL
        mj = self.mj
        mj.mj_resetData(self.m, self.d)
        mj.mj_setState(self.m, self.d, self.fork, self.state_type)
        bias = np.zeros(6) if seed is None else np.random.default_rng(seed).uniform(-.012, .012, 6)
        self.f[FORK:] = 0
        self._advance(FORK, stop, gains, bias)
        q, forces = self.q[:stop//STRIDE], self.f[:stop]
        row = _score(q, forces, self.data["initial"][81:84], self.data["target"], local=local)
        row.update(seed=seed)
        clip = None
        if save:
            clip = dict(qpos=q.copy(), forces=forces[STRIDE-1::STRIDE].copy(), forces_1khz=forces.copy(),
                        ctrl=self.ctrl[:stop].copy(), actuator_bias=bias, initial_qpos=self.data["initial"],
                        initial_qvel=self.data["velocity"])
        return row, clip


def _score(q, forces, origin, goal, *, local):
    core = forces[START:END]
    both = (core[:, 3:5] > 1.).all(1)
    fraction = float(both.mean())
    delta = q[-1, 81:84] - origin
    target_dir = goal[:2] - origin[:2]
    distance = float(1000 * np.linalg.norm(delta[:2]))
    forward = float(1000 * (delta[:2] @ target_dir) / np.linalg.norm(target_dir))
    goal_error = float(1000 * np.linalg.norm(q[-1, 81:84]-goal))
    tilt = float(np.max(np.rad2deg(np.arccos(np.clip(1-2*(q[:,85]**2+q[:,86]**2), -1., 1.)))))
    other = float(forces[:, 2].max())
    # Only the complete evaluation can claim observation of the final second.
    tail = 100 if local else 1000
    release_peak = float(forces[-tail:, :2].max())
    pos = q[-(tail//STRIDE+1):, 81:84]
    drift = float(1000 * np.linalg.norm(pos - pos[0], axis=1).max())
    load = forces[FORK:END, 3:5]
    weak = float(np.maximum(0., 8.-load).mean())
    excess = float(np.maximum(0., load-65.).mean())
    effort = float(np.mean(np.abs(load[:, 0]-load[:, 1])))
    violations = []
    if not both.all():
        violations.append("armrest_support_gap")
    if other > 0:
        violations.append("nonhand_contact")
    if forward < 300.:
        violations.append("short_pull")
    if tilt > 5.:
        violations.append("tilted")
    if release_peak > .01:
        violations.append("hands_not_released")
    if drift > 1.:
        violations.append("drift")
    # The objective uses only simulated measurements. The reference target
    # and fixed gates are the same for every candidate.
    reward = (2.*both[FORK-START:].mean() + min(1., forward/300.) + (release_peak <= .01)
              - min(2., goal_error/50.) - min(1., drift/5.) - min(1., other)
              - .1*weak - .03*excess - .01*effort)
    return dict(success=not violations, violations=violations, reward=float(reward), support_rate=fraction,
                core_supported_steps=int(both.sum()), support_gap_steps=int((~both).sum()),
                core_left_min_n=float(core[:, 3].min()), core_right_min_n=float(core[:, 4].min()),
                core_any_hand_rate=float((core[:, :2] > 1.).all(1).mean()),
                shift_mm=distance, outward_mm=forward, goal_error_mm=goal_error, max_tilt_deg=tilt,
                nonhand_peak_n=other, last_second_peak_n=None if local else release_peak,
                last_second_drift_mm=None if local else drift, release_window_ms=tail,
                release_peak_n=release_peak, release_drift_mm=drift,
                armrest_mean_imbalance_n=effort)


def _stats(rows):
    successes = sum(r["success"] for r in rows)
    result = dict(n=len(rows), successes=successes, success_rate=successes/len(rows),
                  mean_return=float(np.mean([r["reward"] for r in rows])))
    for k in ("shift_mm", "outward_mm", "goal_error_mm", "support_rate", "armrest_mean_imbalance_n"):
        result[k] = float(np.mean([r[k] for r in rows]))
    for k in ("nonhand_peak_n", "last_second_peak_n", "last_second_drift_mm", "max_tilt_deg"):
        result[k] = None if rows[0][k] is None else max(r[k] for r in rows)
    return result


def _report(plant, action):
    return dict(schema_version="F501ChairDynamics.v1", protocol=PROTOCOL, action=action, evidence_kind="sim",
                task_success=None, limits=LIMITS, snapshot_sha256=SNAPSHOT, mujoco=plant.mj.__version__,
                dt_s=.001, replay_dt_s=.020, force_names=FORCES, core_window_ms=[START, END],
                core_steps=END-START, start_s=0., end_s=(LOCAL_END if action=="train" else TOTAL)/1000.,
                branch_s=FORK/1000., pose_sample="每 20 个物理步末记录世界姿态。力为对应子步的法向力，另存每毫秒记录。",
                gate="核心 5120 步每步左右手各在指定同侧扶手区 >1 N。无非手椅接触力，向目标拉出 ≥300 mm。"
                     "本地附加检查为采样倾角 ≤5°，末秒双手峰值 ≤0.01 N，采样位置漂移 ≤1 mm。",
                training_gate="训练只跑到 11.6 s，以最后 100 ms 代替末秒作局部筛选，不能替代全段复验。",
                disturbance="10.2–11.6 秒对两肩肘共六通道叠加每回合恒定的 ±0.012 rad 均匀偏置。标称基线无扰动。",
                algorithm="CEM residual feedback", feedback_dt_s=.010, actuator_ids=CHANNELS)


def _save(folder, report, clips):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    rows = report["episodes"]
    material = {k: np.stack([c[k] for c in clips]) for k in clips[0]}
    np.savez_compressed(folder / "replay.npz", **material, time_s=np.arange(STRIDE,TOTAL+1,STRIDE)*.001,
                        variant=[row["variant"] for row in rows],
                        seed=[-1 if row["seed"] is None else row["seed"] for row in rows])
    report["replay_sha256"] = _sha(folder / "replay.npz")
    _write(folder / "report.json", report)
    return report


def baseline(snapshot, out_dir):
    plant = Plant(snapshot)
    row, clip = plant.simulate(np.zeros(12), None, save=True)
    row["variant"] = "baseline"
    diff = clip["qpos"] - plant.data["archive"]
    report = _report(plant, "baseline")
    report.update(baseline=_stats([row]), episodes=[row], steps=TOTAL, physics_steps=TOTAL,
                  archive_end_error_mm=float(np.linalg.norm(diff[-1, 81:84])*1000),
                  archive_peak_error_mm=float(np.linalg.norm(diff[:, 81:84], axis=1).max()*1000),
                  archive_qpos_max_abs=float(np.abs(diff).max()))
    return _save(out_dir, report, [clip])


def train(snapshot, out_dir, *, iterations=3, seed=17, mode="both", on_progress=None):
    """Low-budget antithetic search over feedback gains, training seeds only."""
    if mode not in MODES or type(iterations) is not int or not 1 <= iterations <= 10:
        raise ValueError("请指定 support、release 或 both，1–10 轮")
    if type(seed) is not int or not 0 <= seed <= 899:
        raise ValueError("开发种子应为 0–899")
    plant = Plant(snapshot)
    seeds = [seed, (seed+1) % 900]
    rng = np.random.default_rng(seed)
    active = np.repeat([mode != "release", mode != "support"], 6)
    def sample(gains):
        return _stats([plant.simulate(gains, case, local=True)[0] for case in seeds])
    best = np.zeros(12)
    initial = sample(best)
    performance = initial
    # The baseline is reported separately. Keep the highest-reward *feedback*
    # candidate, including when it loses to the original controller.
    winner = 0
    history = []
    for n in range(iterations+1):
        batch = []
        if n:
            delta = rng.standard_normal(12)*(.008*.75**(n-1))*active
            for sign in (1, -1):
                candidate = np.clip(best+sign*delta, -.018, .018)
                batch.append((candidate, sample(candidate)))
            top, trial = max(batch, key=lambda item:item[1]["mean_return"])
            if not winner or trial["mean_return"] > performance["mean_return"]:
                best, performance, winner = top, trial, n
        row = dict(iteration=n, iterations=iterations, mean_return=performance["mean_return"],
                   successes=performance["successes"], success_rate=performance["success_rate"],
                   support_rate=performance["support_rate"], goal_error_mm=performance["goal_error_mm"],
                   samples=(1+2*n)*len(seeds), best_iteration=winner, parameters=best.tolist(),
                   candidate_returns=[stat["mean_return"] for _, stat in batch])
        history.append(row)
        if on_progress is not None:
            on_progress(dict(row))
    folder = Path(out_dir)
    folder.mkdir(exist_ok=True, parents=True)
    policy = folder / "policy.npz"
    np.savez_compressed(policy, protocol=PROTOCOL, snapshot_sha256=SNAPSHOT, mode=mode, gains=best,
                        seed=seed, train_seeds=seeds, iterations=iterations, best_iteration=winner)
    report = _report(plant, "train")
    report.update(iterations=iterations, seed=seed, mode=mode, train_seeds=seeds, history=history,
                  policy_sha256=_sha(policy), active_parameters=int(active.sum()), best_iteration=winner,
                  baseline=initial, trained=performance, parameters=best.tolist(),
                  episodes_sampled=history[-1]["samples"],
                  physics_steps=FORK+history[-1]["samples"]*(LOCAL_END-FORK),
                  selection="在反馈候选中按两份开发扰动的平均收益择优。原控制单列为对照，候选可能不如原控制。",
                  reward_spec="局部双侧承载比例、目标方向位移、撤手、终点误差、漂移、非手接触、低载荷与过载、左右载荷差。")
    _write(folder / "history.json", {"history": history})
    _write(folder / "report.json", report)
    return report


def evaluate(snapshot, policy_path, out_dir, *, seed=911):
    """Freeze the policy before running held-out pairs, each through 14.720 seconds."""
    if type(seed) is not int or not 900 <= seed <= 2**31-6:
        raise ValueError("留出种子应与训练隔离，取 900 至 2147483642")
    policy = Path(policy_path)
    sha = _sha(policy)
    with np.load(policy, allow_pickle=False) as p:
        if p["protocol"].item() != PROTOCOL or p["snapshot_sha256"].item() != SNAPSHOT:
            raise ValueError("权重与场景或协议不匹配")
        mode = p["mode"].item()
        gains, train_seeds = p["gains"], p["train_seeds"].tolist()
        if (mode not in MODES or gains.shape != (12,) or not np.isfinite(gains).all()
                or np.abs(gains).max() > .018 or not 0 <= int(p["seed"]) <= 899
                or train_seeds != [int(p["seed"]), (int(p["seed"])+1) % 900]
                or (mode == "support" and gains[6:].any()) or (mode == "release" and gains[:6].any())):
            raise ValueError("反馈策略参数不合要求")
    plant = Plant(snapshot)
    seeds = list(range(seed, seed+5))
    rows, clips = [], []
    for case in seeds:
        for variant, weights in (("baseline", np.zeros(12)), ("trained", gains)):
            row, clip = plant.simulate(weights, case, save=True)
            row["variant"] = variant
            rows.append(row)
            clips.append(clip)
    if _sha(policy) != sha:
        raise ValueError("复验期间策略已改变")
    report = _report(plant, "evaluate")
    report.update(mode=mode, seed=seed, holdout_seeds=seeds, train_seeds=train_seeds,
                  episodes=rows, policy_sha256=sha, baseline=_stats(rows[::2]), trained=_stats(rows[1::2]),
                  pairs=[dict(seed=a["seed"], passed_before=a["success"], passed_after=b["success"],
                              reward_delta=b["reward"]-a["reward"],
                              support_rate_delta=b["support_rate"]-a["support_rate"],
                              goal_error_mm_delta=b["goal_error_mm"]-a["goal_error_mm"])
                         for a, b in zip(rows[::2], rows[1::2])],
                  steps=TOTAL, physics_steps=FORK+len(rows)*(TOTAL-FORK))
    return _save(out_dir, report, clips)
