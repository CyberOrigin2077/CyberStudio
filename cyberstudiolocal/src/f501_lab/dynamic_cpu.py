"""Local MuJoCo residual policy search for a short, already-in-hand trigger press.

The archived state initializes a rollout exactly once. Scene and actuators remain
unmodified. The simulator owns every subsequent robot, slider and object state.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
from xml.etree import ElementTree

import mujoco as mj
import numpy as np

SCENE = Path("F501/current/runs/wbrl/scene/t2a_scene_v2.xml")
XML_HASH = "c155a713e4f873324bfff0e3dbad47ca843d9e7527360edeca993737da8370cd"
ASSET_HASH = "6d9da91cbb14459924c21924e399a22487cd6a0a8d5f9008260ec25884febeb0"
ARCHIVE_HASH = "b721d22327082b4e45004fa64b5de8565c484807368320eb9c3dff5ada45cd18"
CONTROL_HASH = "fb549202a6396772ea2c856948fa963e43bf5f4a99773a9e2917cb82876121fe"
WINDOW_HASH = "307170a09fe4d15ca69efc3a5efea996ce10f7d1b529e85e6159fe29ae270eea"
FIRST, STEPS, DT = 5960, 300, .002
BIAS = .04
FORCE_NAMES = ["thumb", "index", "middle", "ring", "little", "index_trigger", "table"]
MODES = ("support", "index", "both")
PROTOCOL = "Flow15.T2a.press.v1"
LIMIT = "已在手的 0.6 秒按压实验。初速度按相邻归档帧估计。未验证取枪、点亮蜡烛、长程任务或真机。"


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")


def _assets(root):
    xml = root / SCENE
    if _sha(xml) != XML_HASH:
        raise ValueError("不是已核验的 T2a v2 场景")
    paths = {SCENE}
    for item in ElementTree.parse(xml).iter():
        if path := item.get("file"):
            p = Path(os.path.normpath(SCENE.parent / path))
            if p.is_absolute() or ".." in p.parts:
                raise ValueError("场景依赖越界")
            paths.add(p)
    digests = {p.as_posix(): _sha(root / p) for p in paths}
    if hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest() != ASSET_HASH:
        raise ValueError("T2a 场景依赖摘要不一致")
    return paths


def _window_id(arrays):
    digest = hashlib.sha256(ASSET_HASH.encode())
    for key in ("prev", "initial", "commands", "archive"):
        digest.update(np.ascontiguousarray(arrays[key], dtype="<f8").tobytes())
    return digest.hexdigest()


def prepare(training_root, dest):
    """Produce a minimal snapshot, no imported colleague code or model weights."""
    src, folder = Path(training_root).resolve(), Path(dest).resolve()
    if folder.is_relative_to(src):
        raise ValueError("请将快照写在原素材目录外")
    if folder.exists() and any(folder.iterdir()):
        if (folder / "manifest.json").is_file():
            return _verify(folder)[0]
        raise ValueError("目标目录必须为空")
    archive, control = src / "Flow15/flow15_check.npz", src / "Flow15/flow15.npz"
    if _sha(archive) != ARCHIVE_HASH or _sha(control) != CONTROL_HASH:
        raise ValueError("Flow15 原控制或验证记录的摘要不符")
    paths = _assets(src)
    with np.load(archive, allow_pickle=False) as check, np.load(control, allow_pickle=False) as plan:
        if not np.array_equal(check["u"], plan["u"]):
            raise ValueError("控制命令与归档回放不匹配")
        q = check["q"]
        window = dict(prev=q[FIRST-2], initial=q[FIRST-1], commands=plan["u"][FIRST//2:(FIRST+STEPS)//2],
                      archive=q[FIRST:FIRST+STEPS])
    folder.mkdir(parents=True, exist_ok=True)
    for relative in paths:
        to = folder / "assets" / relative
        to.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src / relative, to)
    np.savez_compressed(folder / "window.npz", **window)
    doc = dict(schema_version="F501PressSnapshot.v1", scene_id="F501", robot="Apollo + CyberHand",
               tasks=[{"id": "flow15_press"}], protocol=PROTOCOL, source="Flow15", scene=str(SCENE),
               snapshot_sha256=_window_id(window), assets_sha256=ASSET_HASH, archive_sha256=ARCHIVE_HASH,
               control_sha256=CONTROL_HASH, start_s=FIRST*DT, end_s=(FIRST+STEPS)*DT,
               dt_s=DT, controls=STEPS//2, steps=STEPS, limits=LIMIT)
    _write(folder / "manifest.json", doc)
    return doc


def _verify(folder):
    doc = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    _assets(folder / "assets")
    with np.load(folder / "window.npz", allow_pickle=False) as raw:
        window = {k: raw[k] for k in ("prev", "initial", "commands", "archive")}
    expected = ((89,), (89,), (150, 74), (300, 89))
    if (doc.get("protocol") != PROTOCOL or doc.get("snapshot_sha256") != WINDOW_HASH
            or _window_id(window) != WINDOW_HASH or doc.get("assets_sha256") != ASSET_HASH
            or doc.get("archive_sha256") != ARCHIVE_HASH or doc.get("control_sha256") != CONTROL_HASH
            or any(a.shape != shape or not np.isfinite(a).all() for a, shape in zip(window.values(), expected))):
        raise ValueError("快照摘要、长度或控制维度无效")
    return doc, window


class Plant:
    def __init__(self, snapshot):
        root = Path(snapshot)
        self.doc, self.window = _verify(root)
        self.m = m = mj.MjModel.from_xml_path(str(root / "assets" / SCENE))
        if ((m.nq, m.nv, m.nu) != (89, 87, 74) or abs(m.opt.timestep - DT) > 1e-12
                or m.joint("trigger_slide").qposadr[0] != 88 or m.joint("igniter_free").qposadr[0] != 81):
            raise ValueError("模型与归档维度或物理步长不相容")
        self.v0 = np.empty(m.nv)
        mj.mj_differentiatePos(m, self.v0, DT, self.window["prev"], self.window["initial"])
        # Geometry categories shared by the T2a contact model.
        body = np.full(m.nbody, -1)
        for digit, ids in enumerate(((3,4,5,6,7), (9,10,11,12), (13,14,15,16), (17,18,19,20), (21,22,23,24))):
            for name in ids:
                body[m.body(f"L_P{name}").id] = digit
        body[m.body("igniter").id] = 5
        body[m.body("ig_trigger").id] = 6
        self.cat = body[m.geom_bodyid]
        for name in ("long_table_top", "cabinet"):
            self.cat[m.geom(name).id] = 7

    def measure(self, d, forces, buf):
        for j, c in enumerate(d.contact):
            a, b = self.cat[c.geom1], self.cat[c.geom2]
            if a > b:
                a, b = b, a
            if 0 <= a <= 4 and b in (5, 6):
                mj.mj_contactForce(self.m, d, j, buf)
                forces[a] += max(0., buf[0])
                if a == 1 and b == 6:
                    forces[5] += max(0., buf[0])
            elif a in (5, 6) and b == 7:
                mj.mj_contactForce(self.m, d, j, buf)
                forces[6] += max(0., buf[0])

    def simulate(self, gains, seed):
        """The only injections of position and velocity are the two initial conditions."""
        m, d = self.m, mj.MjData(self.m)
        d.qpos[:] = self.window["initial"]
        d.qvel[:] = self.v0
        mj.mj_forward(m, d)
        offset = np.zeros(21) if seed is None else np.random.default_rng(seed).uniform(-BIAS, BIAS, 21)
        q, v, u = np.empty((STEPS, 89)), np.empty((STEPS, 87)), np.empty((STEPS, 74))
        forces, residual, buf = np.zeros((STEPS, 7)), np.zeros((STEPS, 21)), np.empty(6)
        action = np.zeros(21)
        for i, command in enumerate(self.window["commands"]):
            k = i * 2
            if k:
                observed = np.minimum(forces[k-1], forces[k-2])
                action = feedback(gains, k * DT, d.qpos[88], observed, action)
            d.ctrl[:] = command
            d.ctrl[13:34] += offset + action
            for j in (k, k+1):
                u[j], residual[j] = d.ctrl, action
                mj.mj_step(m, d)
                q[j], v[j] = d.qpos, d.qvel
                self.measure(d, forces[j], buf)
        if (abs(d.time - STEPS * DT) > 1e-9 or not np.isfinite(q).all() or not np.isfinite(v).all()
                or not np.isfinite(forces).all() or np.any(d.warning.number)):
            raise ArithmeticError("仿真出现非有限数、警告或时间中断，整次采样无效")
        details = dict(qpos=q, qvel=v, ctrl=u, forces=forces, residual=residual, actuator_bias=offset,
                       initial_qpos=self.window["initial"], initial_qvel=self.v0)
        row = score(details)
        row["seed"] = seed
        return row, details


def feedback(gains, elapsed, stroke, forces, previous):
    """Limited finger policy. All measured inputs come from the last integration steps."""
    desired = min(4.35, elapsed * 13.0)
    err = np.clip(desired - 1000 * stroke, -1., 1.)
    load = np.clip((2.5 - forces[5]) / 2., -1., 1.)
    delta = np.zeros(21)
    delta[5:9] = gains[:4] * err + gains[4:8] * load
    grip_error = np.clip((np.array([5., 2., 3., 1.]) - forces[[0, 2, 3, 4]]) / 2., -1., 1.)
    delta[[1, 9, 13, 17]] = gains[8:] * grip_error
    return previous * .8 + .2 * np.clip(delta, -.09, .09)


def score(tr):
    q, f = tr["qpos"], tr["forces"]
    stroke = q[:, 88] * 1000.
    support = ((f[:, 0] > .01) & ((f[:, 2:5] > .01).sum(1) >= 2) & (f[:, 6] < .01) & (q[:, 83] > 1.2815))
    # Flow15's trigger criterion plus the 1 µm upper tolerance in the supplied T2a audit.
    press = support & (f[:, 5] > .01) & (stroke > 4.) & (stroke <= 5.001)
    over = stroke > 5.001
    passed = bool(support.all() and press.any() and not over.any())
    shape = 1. - np.minimum(np.abs(stroke - np.minimum(4.35, np.arange(STEPS) * DT * 13.)) / 4., 1.)
    # This reward guides search only. The fixed physical event gates above do not change.
    reward = (3 * support.mean() + 2 * passed + 2 * press.mean() + .5 * shape.mean()
              - 3 * over.mean() - 20 * np.square(tr["residual"]).mean())
    tr.update(supported=support, pressed=press, stroke_mm=stroke)
    return dict(success=passed, support_rate=float(support.mean()), supported_steps=int(support.sum()),
                press_steps=int(press.sum()), overtravel_steps=int(over.sum()),
                first_press_s=float((FIRST+np.argmax(press)+1)*DT) if press.any() else None,
                max_stroke_mm=float(stroke.max()), reward=float(reward),
                peak_index_force_n=float(f[:, 5].max()), peak_table_force_n=float(f[:, 6].max()))


def _stats(rows):
    n = len(rows)
    successes = sum(r["success"] for r in rows)
    return dict(n=n, successes=successes, success_rate=successes/n,
                support_rate=float(np.mean([r["support_rate"] for r in rows])),
                max_stroke_mm=float(max(r["max_stroke_mm"] for r in rows)),
                mean_press_steps=float(np.mean([r["press_steps"] for r in rows])),
                mean_return=float(np.mean([r["reward"] for r in rows])))


def _summary(plant, action):
    return dict(protocol=PROTOCOL, action=action, snapshot_sha256=plant.doc["snapshot_sha256"],
                evidence_kind="sim", task_success=None, limits=LIMIT, mujoco=mj.__version__, dt_s=DT,
                steps=STEPS, start_s=FIRST*DT, end_s=(FIRST+STEPS)*DT, force_names=FORCE_NAMES,
                scene="T2a v2", control_dt_s=2*DT, state_source="Flow15 归档第 5960 步",
                units={"forces":"N", "stroke_mm":"mm", "time_s":"s", "actuator_bias":"rad", "residual":"rad"},
                signals="法向接触力来自每次动力学步的约束求解，记录步末关节及物体姿态。反馈取前两次力的较小值。",
                gate="拇指及中、无名、小指中至少两指各 >0.01 N，台面 <0.01 N，工具 z>1.2815 m。持续承托全窗，"
                     "食指作用于滑块 >0.01 N 且行程 >4 mm 至少一次，全窗不超过 5.001 mm。",
                disturbance="左手 21 维控制命令各自叠加均匀 [-0.04,0.04] rad 的回合恒定偏置，标称单测无扰动。")


def _save(folder, report, clips):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rows = report["episodes"]
    payload = {name: np.stack([c[name] for c in clips]) for name in clips[0]}
    np.savez_compressed(folder / "replay.npz", **payload, time_s=(FIRST+1+np.arange(STEPS))*DT,
                        variant=[r["variant"] for r in rows], seed=[-1 if r["seed"] is None else r["seed"] for r in rows])
    report["replay_sha256"] = _sha(folder / "replay.npz")
    _write(folder / "report.json", report)
    return report


def baseline(snapshot, out_dir):
    plant = Plant(snapshot)
    row, clip = plant.simulate(np.zeros(12), None)
    row["variant"] = "baseline"
    diff = clip["qpos"][:, 81:84] - plant.window["archive"][:, 81:84]
    report = _summary(plant, "baseline")
    report.update(baseline=_stats([row]), episodes=[row],
                  archive_end_error_mm=float(np.linalg.norm(diff[-1])*1000),
                  archive_peak_error_mm=float(np.max(np.linalg.norm(diff, axis=1))*1000))
    return _save(out_dir, report, [clip])


def train(snapshot, out_dir, *, iterations=6, seed=17, mode="both", on_progress=None):
    """Cross-entropy policy search using only training-environment rewards."""
    if mode not in MODES or type(iterations) is not int or not 1 <= iterations <= 40:
        raise ValueError("需指定 support、index 或 both 及 1 至 40 轮")
    if type(seed) is not int or not 0 <= seed <= 899:
        raise ValueError("训练种子必须在 0–899 之间")
    plant = Plant(snapshot)
    rng = np.random.default_rng(seed)
    seeds = [(seed+i) % 900 for i in range(5)]
    active = np.array([mode != "support"] * 8 + [mode != "index"] * 4)
    center = np.zeros(12)
    sigma = .032 * active
    def sample(gains):
        return _stats([plant.simulate(gains, case)[0] for case in seeds])
    initial = sample(center)
    best, performance = center.copy(), initial
    best_iteration = 0
    history = []
    for n in range(iterations + 1):
        batch = []
        if n:
            # Common random numbers: every candidate sees exactly the same
            # actuator biases. Evaluation seeds are never sampled here.
            for _ in range(5):
                candidate = np.clip(center + rng.standard_normal(12)*sigma, -.09, .09)
                metrics = sample(candidate)
                batch.append((candidate, metrics))
                if metrics["mean_return"] > performance["mean_return"]:
                    best, performance, best_iteration = candidate.copy(), metrics, n
            batch.sort(key=lambda item: item[1]["mean_return"], reverse=True)
            elite = np.stack([item[0] for item in batch[:2]])
            center = .8 * elite.mean(0) + .2 * center
            sigma = active * np.maximum(.004, .55 * elite.std(0) + .45 * sigma)
        row = dict(iteration=n, iterations=iterations, mean_return=performance["mean_return"],
                   best_iteration=best_iteration, success_rate=performance["success_rate"],
                   support_rate=performance["support_rate"], successes=performance["successes"],
                   samples=len(seeds)*(1+5*n), candidate_returns=[r["mean_return"] for _, r in batch],
                   parameters=best.tolist())
        history.append(row)
        if on_progress is not None:
            on_progress(dict(row))
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "policy.npz"
    np.savez_compressed(path, protocol=PROTOCOL, snapshot_sha256=plant.doc["snapshot_sha256"], gains=best,
                        seed=seed, train_seeds=seeds, iterations=iterations, mode=mode,
                        best_iteration=best_iteration)
    report = _summary(plant, "train")
    report.update(mode=mode, seed=seed, iterations=iterations, train_seeds=seeds, best_iteration=best_iteration,
                  algorithm="CEM residual feedback", policy_sha256=_sha(path), parameters=best.tolist(),
                  population=5, elites=2, max_feedback_rad=.09,
                  reward_spec="3×承托占比 + 2×局部通过 + 2×有效按压占比 + 0.5×行程跟踪 − 3×超行程占比 − 20×残差均方",
                  active_parameters=int(active.sum()), baseline=initial, trained=performance, history=history,
                  episodes_sampled=history[-1]["samples"], physics_steps=history[-1]["samples"]*STEPS)
    _write(folder / "history.json", {"history": history})
    _write(folder / "report.json", report)
    return report


def evaluate(snapshot, policy_path, out_dir, *, seed=911):
    """Frozen 5-pair holdout comparison. No fitting and no policy selection."""
    if type(seed) is not int or not 900 <= seed <= 2**31-6:
        raise ValueError("留出种子必须在 900 至 2147483642 之间")
    plant = Plant(snapshot)
    with np.load(policy_path, allow_pickle=False) as p:
        if p["protocol"].item() != PROTOCOL or p["snapshot_sha256"].item() != plant.doc["snapshot_sha256"]:
            raise ValueError("策略与快照协议不匹配")
        gains = p["gains"]
        mode = p["mode"].item()
        train_seeds = p["train_seeds"].tolist()
        expected_seeds = [(int(p["seed"]) + i) % 900 for i in range(5)]
        if (mode not in MODES or gains.shape != (12,) or not np.isfinite(gains).all()
                or train_seeds != expected_seeds
                or np.abs(gains).max() > .09 or any(not 0 <= i <= 899 for i in train_seeds)
                or (mode == "index" and np.any(gains[8:])) or (mode == "support" and np.any(gains[:8]))):
            raise ValueError("策略参数或训练种子无效")
    seeds = list(range(seed, seed+5))
    rows, clips = [], []
    for case in seeds:
        for variant, weights in (("baseline", np.zeros(12)), ("trained", gains)):
            result, data = plant.simulate(weights, case)
            result["variant"] = variant
            rows.append(result)
            clips.append(data)
    report = _summary(plant, "evaluate")
    report.update(mode=mode, seed=seed, holdout_seeds=seeds, train_seeds=train_seeds, episodes=rows,
                  pairs=[dict(seed=base["seed"], reward_delta=new["reward"]-base["reward"],
                              support_rate_delta=new["support_rate"]-base["support_rate"],
                              press_steps_delta=new["press_steps"]-base["press_steps"],
                              passed_before=base["success"], passed_after=new["success"])
                         for base, new in zip(rows[::2], rows[1::2])],
                  baseline=_stats(rows[::2]), trained=_stats(rows[1::2]), policy_sha256=_sha(policy_path),
                  physics_steps=STEPS*len(rows))
    return _save(out_dir, report, clips)
