"""Apollo return-to-table experiment. No state writes after initialization.

The source trajectory is a control prior. Dynamics, contact loads and the
unassisted tail are recomputed under a fixed protocol in local MuJoCo.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np

from .dynamic_cpu import ASSET_HASH, SCENE, _assets, _sha, _write

FIRST, STEPS, DT = 18634, 600, .002
TAIL = 100
BIAS = .04
MODES = ("fingers", "arm", "both")
PROTOCOL = "F501.round.release.v1"
LIMIT = ("仅复核已持枪到达圆桌后的 1.2 秒放置和松手。初速度由相邻归档姿态估计，"
         "桌面与邻物固定。通过仅代表本机开发判据下的局部仿真，不含上游行走、拉椅和实机。")
FORCE_NAMES = ["table_up", "hand_tool", "hand_table", "neighbour", "body_tool", "body_table", "table_normal"]
SOURCE = Path("F501/current/runs/wbrl/return_chair/verified.npz")
STUDIO = Path("Studio_F501/assets/scene.xml")
TARGET = Path("Studio_F501/tasks/01_ignite/task.json")
INPUTS = {
    SOURCE: "11e699167fde444d75ec2661fe56097bd73095c4e71a6b53d7965fff281dfb61",
    STUDIO: "c6fe482435555325408fe55f89e7c9a280b851a0ddde77c18764126cc9707ebe",
    TARGET: "12b8524acb4c40d53d368221b4b53086cb5dbb63abc15bf51ea6dfcd32731dfd",
}
# Canonical worldbody, independently checked against Research's return_chair/round.xml.
WORLD_HASH = "0fb7e1c035ce1be182b073d1f7bb194c50e7d4a36c5accce2481553801105fdf"
ROOM_HASH = "189c1e38577e8cf98a8588368c96bf5f3ba327accd241beae44c47b82123b9e8"
WINDOW_HASH = "33c701f90a7f1e76e83e5a3868c77f05e986a5c01734ceacb9b1f948d6292cb4"
PARAMS = ("thumb_phase", "index_phase", "other_fingers_phase", "elbow", "wrist_roll", "wrist_pitch")
KEYS = ("prev", "initial", "commands", "archive", "goal")
GATES = dict(position_mm=20., angle_deg=10., tail_steps=TAIL, drift_mm=1., rotation_deg=1.,
             min_weight_fraction=.8, contact_N=.01, max_trigger_mm=4.)


def _manifest():
    key = hashlib.sha256((PROTOCOL + ASSET_HASH + WORLD_HASH + WINDOW_HASH).encode()).hexdigest()
    return dict(schema_version="F501ReturnSnapshot.v1", scene_id="F501", robot="Apollo + CyberHand",
                tasks=[{"id": "return_release"}], protocol=PROTOCOL, snapshot_sha256=key,
                source="return_chair/verified.npz", archive_sha256=INPUTS[SOURCE], assets_sha256=ASSET_HASH,
                world_sha256=WORLD_HASH, window_sha256=WINDOW_HASH, room_sha256=ROOM_HASH,
                start_s=FIRST*DT, end_s=(FIRST+STEPS)*DT, dt_s=DT, steps=STEPS, controls=STEPS//2,
                limits=LIMIT)


def _scene(folder):
    """Add the historical round table and static collision proxies without external paths."""
    if _sha(folder/"room.xml") != ROOM_HASH:
        raise ValueError("圆桌与邻物摘要不符")
    xml = ET.parse(folder/"assets"/SCENE).getroot()
    world = xml.find("worldbody")
    world.extend(ET.parse(folder/"room.xml").getroot())
    # guard.xml / round.xml enable self-collision between thumb and index on the left.
    for i in (3, 4, 5, 6, 7, 9, 10, 11, 12):
        body = world.find(f".//body[@name='L_P{i}']")
        k = "contype" if i < 8 else "conaffinity"
        for g in body.findall("geom"):
            if g.get(k) == ("8720" if i < 8 else "5280"):
                g.set(k, str(int(g.get(k)) | (1 << 20)))
    elements = [(n.tag, n.attrib) for n in world.iter()]
    if hashlib.sha256(json.dumps(elements, sort_keys=True).encode()).hexdigest() != WORLD_HASH:
        raise ValueError("放枪场景与已核对的 round.xml 不一致")
    for node in xml.iter():
        if path := node.get("file"):
            asset = (folder/"assets"/SCENE.parent/path).resolve()
            if not asset.is_relative_to((folder/"assets").resolve()):
                raise ValueError("场景依赖越界")
            node.set("file", str(asset))
    return ET.tostring(xml, encoding="unicode")


def _verify(folder):
    _assets(folder/"assets")
    doc = json.loads((folder/"manifest.json").read_text())
    if doc != _manifest():
        raise ValueError("放枪快照协议或摘要不匹配")
    with np.load(folder/"window.npz", allow_pickle=False) as z:
        arrays = {k: z[k] for k in KEYS}
    digest = hashlib.sha256()
    for k, shape in zip(KEYS, [(89,), (89,), (STEPS//2, 74), (STEPS, 89), (4, 4)]):
        v = arrays[k]
        if v.shape != shape or not np.isfinite(v).all():
            raise ValueError(f"快照 {k} 数据无效")
        digest.update(np.ascontiguousarray(v, dtype="<f8").tobytes())
    if digest.hexdigest() != WINDOW_HASH:
        raise ValueError("放枪快照数据摘要不匹配")
    return doc, arrays, _scene(folder)


def prepare(training_root, dest):
    root, dest = Path(training_root).resolve(), Path(dest).resolve()
    if dest.is_relative_to(root):
        raise ValueError("快照目录必须位于原素材目录之外")
    if dest.exists() and any(dest.iterdir()):
        if (dest/"manifest.json").is_file():
            return _verify(dest)[0]
        raise ValueError("目标目录必须为空")
    for path, sha in INPUTS.items():
        if _sha(root/path) != sha:
            raise ValueError(f"放枪输入摘要不符 {path}")
    assets = _assets(root)
    with np.load(root/SOURCE, allow_pickle=False) as z:
        q, u = z["q"], z["u"]
    goal = np.array(json.loads((root/TARGET).read_text())["T_world_target"], dtype=float)
    room = ET.Element("room")
    for body in ET.parse(root/STUDIO).find("worldbody").findall("body"):
        if body.get("name", "").startswith("room_"):
            part = ET.SubElement(room, "body", body.attrib)
            for g in body.findall("geom"):
                if g.get("type") != "mesh" and g.get("contype") != "0":
                    ET.SubElement(part, "geom", g.attrib)
    dest.mkdir(parents=True, exist_ok=True)
    for source in assets:
        path = dest/"assets"/source
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root/source, path)
    (dest/"room.xml").write_bytes(ET.tostring(room))
    np.savez_compressed(dest/"window.npz", prev=q[FIRST-2], initial=q[FIRST-1], goal=goal,
                        commands=u[FIRST//2:(FIRST+STEPS)//2], archive=q[FIRST:FIRST+STEPS])
    _write(dest/"manifest.json", _manifest())
    return _verify(dest)[0]


def _angle(q, ref):
    dot = np.abs((q/np.linalg.norm(q, axis=-1, keepdims=True)) @ ref)
    return np.rad2deg(2*np.arccos(np.clip(dot, 0, 1)))


def score(tr, goal, weight):
    """Local engineering gates, distinct from the historical search loss."""
    q, f = tr["qpos"], tr["forces"]
    if q.shape != (STEPS, 89) or f.shape != (STEPS, len(FORCE_NAMES)) or not np.isfinite(q).all() or not np.isfinite(f).all():
        raise ValueError("放枪评测记录不完整")
    p, rot = q[:, 81:84], q[:, 84:88]
    ref = np.empty(4)
    mj.mju_mat2Quat(ref, np.ascontiguousarray(goal[:3,:3]).reshape(-1))
    pos_err = float(1000*np.linalg.norm(p[-1]-goal[:3,3]))
    angle = float(_angle(rot[-1], ref))
    drift = float(1000*np.linalg.norm(p[-TAIL:]-p[-1], axis=1).max())
    spin = float(_angle(rot[-TAIL:], rot[-1]).max())
    eps = GATES["contact_N"]
    held = f[:,1] > eps
    support = f[:,0] >= weight * GATES["min_weight_fraction"]
    first_support = int(np.argmax(support)) if support.any() else None
    last_hand = int(np.flatnonzero(held)[-1]) if held.any() else None
    # A fall onto the table may settle too. Insist on hand support at entry and
    # loaded overlap before separation, plus no other body propping up the tool.
    transferred = bool(held[0] and np.any(held & support))
    released = bool(held.any() and not held[-TAIL:].any())
    stable = bool(drift <= GATES["drift_mm"] and spin <= GATES["rotation_deg"])
    checks = dict(transfer=transferred, release=released, table_support=bool(support[-TAIL:].all()),
                  stable=stable, target_position=pos_err <= GATES["position_mm"],
                  target_orientation=angle <= GATES["angle_deg"], no_other_body=bool(f[:,4:6].max() <= eps),
                  no_neighbour=bool(f[:,3].max() <= eps), no_retrigger=bool(q[:,88].max()*1000 <= GATES["max_trigger_mm"]))
    success = all(checks.values())
    # Smooth search cost is secondary to physical events. No reward for delayed release.
    reward = (8*success + sum(checks.values()) - pos_err/20 - angle/10 - min(4., drift + spin)
              - float(f[:,2].max())/100)
    return dict(success=success, checks=checks, failures=[k for k, v in checks.items() if not v],
                reward=reward, position_error_mm=pos_err, angle_error_deg=angle,
                first_support_step=first_support, last_hand_step=last_hand,
                tail_support_rate=float(support[-TAIL:].mean()), tail_drift_mm=drift,
                tail_rotation_deg=spin, tail_hand_peak_N=float(f[-TAIL:,1].max()),
                peak_hand_table_N=float(f[:,2].max()), peak_neighbour_N=float(f[:,3].max()),
                peak_other_body_N=float(f[:,4:6].max()), min_tail_support_N=float(f[-TAIL:,0].min()),
                max_stroke_mm=float(q[:,88].max()*1000))


class Plant:
    def __init__(self, snapshot):
        self.doc, self.window, xml = _verify(Path(snapshot))
        self.m = m = mj.MjModel.from_xml_string(xml)
        if ((m.nq, m.nv, m.nu) != (89, 87, 74) or abs(m.opt.timestep-DT) > 1e-12
                or m.joint("igniter_free").qposadr[0] != 81 or m.joint("trigger_slide").qposadr[0] != 88):
            raise ValueError("放枪模型与快照不兼容")
        self.v0 = np.empty(m.nv)
        mj.mj_differentiatePos(m, self.v0, DT, self.window["prev"], self.window["initial"])
        self.weight = float(m.body("igniter").subtreemass[0]*abs(m.opt.gravity[2]))
        self.categories = []
        for i, bid in enumerate(m.geom_bodyid):
            name = m.body(bid).name
            if i == m.geom("table_2").id:
                category = "top"
            elif name in ("igniter", "ig_trigger"):
                category = "tool"
            elif name.startswith(("L_P", "R_P")) or name == "P0":
                category = "hand"
            elif name.startswith("room_"):
                category = "near"
            elif m.body_rootid[bid] == m.body("base_link").id:
                category = "body"
            else:
                category = "other"
            self.categories.append(category)

    def _loads(self, d, out, buf):
        for i, c in enumerate(d.contact):
            a, b = self.categories[c.geom1], self.categories[c.geom2]
            if a == b or "other" in (a,b):
                continue
            if {a,b} == {"tool","top"}:
                mj.mj_contactForce(self.m, d, i, buf)
                out[0] += (1 if b == "tool" else -1) * (c.frame.reshape(3,3)[:,2] @ buf[:3])
                out[6] += max(0., buf[0])
                continue
            if "near" in (a,b):
                column = 3
            elif "hand" in (a,b):
                if "body" in (a,b):
                    continue
                column = 1 if "tool" in (a,b) else 2
            else:
                column = 4 if "tool" in (a,b) else 5
            mj.mj_contactForce(self.m, d, i, buf)
            out[column] += max(0., buf[0])

    def simulate(self, parameters, seed):
        m, d = self.m, mj.MjData(self.m)
        d.qpos[:] = self.window["initial"]
        d.qvel[:] = self.v0
        mj.mj_forward(m, d)
        commands = self.window["commands"]
        bias = np.zeros(21) if seed is None else np.random.default_rng(seed).uniform(-BIAS, BIAS, 21)
        q, v, u = np.empty((STEPS,89)), np.empty((STEPS,87)), np.empty((STEPS,74))
        f, buf = np.zeros((STEPS,len(FORCE_NAMES))), np.empty(6)
        corrections = np.zeros((STEPS,28))
        loaded = False
        for i, ref in enumerate(commands):
            k = i*2
            d.ctrl[:] = ref
            d.ctrl[13:34] += bias
            biased = d.ctrl[6:34].copy()
            # Apply smooth, limited timing shifts to the recorded finger commands
            # only after the prior control step sensed a loaded tabletop.
            envelope = np.sin(np.pi * min(1., i/180))**2 if i < 180 else 0.
            if k and f[k-2:k,0].min() >= self.weight*GATES["min_weight_fraction"]:
                loaded = True
            if loaded and envelope:
                for par, sl in zip(parameters[:3], (slice(13,18), slice(18,22), slice(22,34))):
                    if par:
                        x = float(np.clip(i + par*8*envelope, 0, len(commands)-1))
                        j = int(x)
                        shift = commands[j,sl] + (x-j)*(commands[min(j+1,len(commands)-1),sl] - commands[j,sl])
                        d.ctrl[sl] += shift - ref[sl]
            d.ctrl[[9,10,12]] += parameters[3:]*.018*envelope
            corrections[k:k+2] = d.ctrl[6:34] - biased
            for j in (k,k+1):
                u[j] = d.ctrl
                mj.mj_step(m,d)
                q[j], v[j] = d.qpos, d.qvel
                self._loads(d, f[j], buf)
        if (abs(d.time-STEPS*DT) > 1e-9 or np.any(d.warning.number) or not np.isfinite(v).all()):
            raise ArithmeticError("放枪仿真中断或出现非有限状态")
        trace = dict(qpos=q, qvel=v, ctrl=u, forces=f, residual=corrections, actuator_bias=bias,
                     initial_qpos=self.window["initial"].copy(), initial_qvel=self.v0.copy())
        return score(trace, self.window["goal"], self.weight), trace


def _stats(rows):
    def mean(key):
        return float(np.mean([r[key] for r in rows]))
    def rate(key):
        return float(np.mean([r["checks"][key] for r in rows]))
    return dict(n=len(rows), successes=sum(r["success"] for r in rows), success_rate=mean("success"),
                support_rate=rate("table_support"), release_rate=rate("release"), stable_rate=rate("stable"),
                transfer_rate=rate("transfer"), position_error_mm=mean("position_error_mm"),
                angle_error_deg=mean("angle_error_deg"), tail_drift_mm=mean("tail_drift_mm"),
                max_stroke_mm=max(r["max_stroke_mm"] for r in rows), mean_return=mean("reward"))


def _summary(plant, action):
    return dict(protocol=PROTOCOL, action=action, snapshot_sha256=plant.doc["snapshot_sha256"],
                evidence_kind="sim", task_success=None, limits=LIMIT, mujoco=mj.__version__, dt_s=DT,
                steps=STEPS, start_s=FIRST*DT, end_s=(FIRST+STEPS)*DT, force_names=FORCE_NAMES,
                control_dt_s=DT*2, gate_parameters=GATES, weight_N=plant.weight,
                gate="本机开发判据。持枪起步，手与桌面支撑交叠。末 200 ms 桌面竖直支撑至少为工具重力的 80%，"
                     "手部接触力不超过 0.01 N，位置和转动相对终点最大变化不超过 1 mm、1°。"
                     "终点误差不超过 20 mm、10°。不得再扣过 4 mm、由非手部触桌或触枪、碰邻物。手触桌另报。",
                disturbance="每回合左手 21 个命令各自叠加独立均匀分布于 ±0.04 rad 的恒定偏置。标称基线无扰动。",
                parameter_names=PARAMS)


def _save(directory, report, clips):
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    rows = report["episodes"]
    payload = {k: np.stack([clip[k] for clip in clips]) for k in clips[0]}
    np.savez_compressed(folder/"replay.npz", **payload, time_s=(FIRST+1+np.arange(STEPS))*DT,
                        variant=[r["variant"] for r in rows], seed=[-1 if r["seed"] is None else r["seed"] for r in rows])
    report["replay_sha256"] = _sha(folder/"replay.npz")
    _write(folder/"report.json", report)
    return report


def baseline(snapshot, out_dir):
    plant = Plant(snapshot)
    row, clip = plant.simulate(np.zeros(6), None)
    row.update(variant="baseline", seed=None)
    diff = np.linalg.norm(clip["qpos"][:,81:84] - plant.window["archive"][:,81:84], axis=1) * 1000
    report = _summary(plant, "baseline")
    report.update(baseline=_stats([row]), episodes=[row], archive_end_error_mm=float(diff[-1]),
                  archive_peak_error_mm=float(diff.max()))
    return _save(out_dir, report, [clip])


def _active(mode):
    if mode not in MODES:
        raise ValueError("放枪通道为 fingers、arm 或 both")
    return np.array([mode != "arm"]*3 + [mode != "fingers"]*3)


def train(snapshot, out_dir, *, iterations=3, seed=17, mode="both", on_progress=None):
    """CEM over three release-timing offsets and three arm command residuals."""
    if type(seed) is not int or not 0 <= seed <= 895 or type(iterations) is not int or not 1 <= iterations <= 40:
        raise ValueError("训练种子应为 0–895，迭代次数应为 1–40")
    active = _active(mode)
    plant = Plant(snapshot)
    seeds = list(range(seed, seed+5))
    rng = np.random.default_rng(seed)
    def sample(p):
        return _stats([plant.simulate(p, k)[0] for k in seeds])
    best = center = np.zeros(6)
    initial = metrics = sample(best)
    best_iteration = 0
    sigma = .4 * active
    history = []
    for n in range(iterations+1):
        batch = []
        if n:
            for _ in range(5):
                params = np.clip(center + rng.standard_normal(6)*sigma, -1., 1.)
                result = sample(params)
                batch.append((params, result))
                if result["mean_return"] > metrics["mean_return"]:
                    best, metrics, best_iteration = params.copy(), result, n
            batch.sort(key=lambda pair: pair[1]["mean_return"], reverse=True)
            elite = np.stack([p for p, _ in batch[:2]])
            center = .75*elite.mean(axis=0) + .25*center
            sigma = active*np.maximum(.05, .6*elite.std(axis=0)+.4*sigma)
        history.append(dict(iteration=n, iterations=iterations, best_iteration=best_iteration,
                            candidate_returns=[r["mean_return"] for _,r in batch],
                            parameters=best.tolist(), samples=len(seeds)*(1+5*n), **metrics))
        if on_progress is not None:
            on_progress(dict(history[-1]))
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/"policy.npz"
    np.savez_compressed(path, protocol=PROTOCOL, snapshot_sha256=plant.doc["snapshot_sha256"],
                        gains=best, seed=seed, train_seeds=seeds, iterations=iterations, mode=mode,
                        best_iteration=best_iteration)
    report = _summary(plant, "train")
    report.update(mode=mode, seed=seed, iterations=iterations, train_seeds=seeds, best_iteration=best_iteration,
                  algorithm="CEM load-gated release timing and arm residuals", policy_sha256=_sha(path),
                  parameters=best.tolist(), active_parameters=int(active.sum()), baseline=initial,
                  trained=metrics, history=history, episodes_sampled=history[-1]["samples"],
                  physics_steps=history[-1]["samples"]*STEPS)
    _write(folder/"history.json", {"history":history})
    _write(folder/"report.json", report)
    return report


def evaluate(snapshot, policy_path, out_dir, *, seed=911):
    if type(seed) is not int or not 900 <= seed <= 2**31-6:
        raise ValueError("留出种子须与训练种子分离")
    plant = Plant(snapshot)
    path = Path(policy_path)
    with np.load(path, allow_pickle=False) as p:
        if p["protocol"].item() != PROTOCOL or p["snapshot_sha256"].item() != plant.doc["snapshot_sha256"]:
            raise ValueError("放枪策略与快照协议不匹配")
        mode = p["mode"].item()
        gains, train_seeds, train_seed = p["gains"], p["train_seeds"].tolist(), p["seed"].item()
        if (gains.shape != (6,) or not np.isfinite(gains).all() or np.any(np.abs(gains)>1)
                or np.any(gains[~_active(mode)]) or type(train_seed) is not int or not 0 <= train_seed <= 895
                or train_seeds != list(range(train_seed, train_seed+5))):
            raise ValueError("放枪策略参数或训练种子无效")
    seeds = list(range(seed, seed+5))
    rows, clips = [], []
    for k in seeds:
        for label, params in (("baseline", np.zeros(6)), ("trained", gains)):
            result, clip = plant.simulate(params, k)
            rows.append(dict(result, seed=k, variant=label))
            clips.append(clip)
    report = _summary(plant, "evaluate")
    report.update(mode=mode, seed=seed, holdout_seeds=seeds, train_seeds=train_seeds, episodes=rows,
                  baseline=_stats(rows[::2]), trained=_stats(rows[1::2]), policy_sha256=_sha(path),
                  gains_on_holdout=[k for k,a,b in zip(seeds,rows[::2],rows[1::2]) if b["success"] and not a["success"]],
                  losses_on_holdout=[k for k,a,b in zip(seeds,rows[::2],rows[1::2]) if a["success"] and not b["success"]],
                  physics_steps=STEPS*len(rows))
    return _save(out_dir, report, clips)
