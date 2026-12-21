"""把两种输入读成同一种“轨迹”：每一帧的完整 qpos（机器人与物体），加上时间、阶段窗口、来源与证据类型。

- ManipulationReplay（策略回放）：states.npz（qpos/qvel/ctrl/obj_pose/ref_idx/t…）+ ref_*.npz（参考）+ scene/scene.xml，
  是在物理引擎里实际执行出来的状态（sim）。速度与控制量都有，接触力可以在记录的那一帧上重算（近似：没有记录求解器的子步与缓存）。
- TaskReference（运动学参考）：Studio 样例包（manifest.json + assets/scene.xml + reference/sequence.npz、robot_seed.npz）里一个任务。
  机器人用可选的逆运动学种子，物体用示范里拟合出的位姿；没有动力学，所以只有几何接触，没有受力，滑块的行程也不在参考里。

两种都只读；产物在实验库里是 zip，这里解到临时目录再读。
"""
from __future__ import annotations

import json
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import mujoco as mj
import numpy as np


@dataclass
class Trace:
    kind: str                         # policy_replay | kinematic_reference | counterexample
    model: mj.MjModel
    qpos: np.ndarray                  # (T, nq)
    t: np.ndarray                     # (T,) 秒，从 0 开始
    windows: list[dict]               # [{name, first, last}]，帧下标（含两端）
    meta: dict
    qvel: np.ndarray | None = None
    ctrl: np.ndarray | None = None
    ref: dict = field(default_factory=dict)
    frames: np.ndarray | None = None  # 原始帧号（参考包有）
    unknown: list[str] = field(default_factory=list)   # 输入里没有、所以算不了的东西

    @property
    def dynamic(self) -> bool:
        return self.qvel is not None and self.kind == "policy_replay"

    def window_of(self, i: int) -> str | None:
        for w in self.windows:
            if w["first"] <= i <= w["last"]:
                return w["name"]
        return None


def unpack(path: str | Path, into: Path) -> Path:
    """实验库里的 zip → 目录；已经是目录就原样用。"""
    p = Path(path)
    if p.is_dir():
        return p
    with zipfile.ZipFile(p) as z:
        z.extractall(into)
    kids = [x for x in into.iterdir() if x.is_dir()]
    return kids[0] if len(kids) == 1 and not (into / "states.npz").exists() and not (into / "manifest.json").exists() else into


def _mat2quat(R: np.ndarray) -> np.ndarray:
    q = np.zeros(4)
    mj.mju_mat2Quat(q, np.ascontiguousarray(R, dtype=float).reshape(9))
    return q


# ---------------------------------------------------------------------- 策略回放
def load_replay(root: Path) -> Trace:
    st = np.load(root / "states.npz")
    ref_path = next(root.glob("ref_*.npz"))
    ref = np.load(ref_path, allow_pickle=False)
    meta = json.loads((root / "meta.json").read_text()) if (root / "meta.json").exists() else {}
    model = mj.MjModel.from_xml_path(str(root / "scene" / "scene.xml"))
    rmeta = json.loads(str(ref["meta"])) if "meta" in ref.files else {}
    T = len(st["t"])
    windows = [{"name": "whole", "first": 0, "last": T - 1}]
    refd = {k: ref[k] for k in ref.files if k != "meta"}
    return Trace("policy_replay", model, st["qpos"].astype(float), st["t"].astype(float) - float(st["t"][0]), windows,
                 meta | {"reference_meta": {k: rmeta.get(k) for k in ("object", "contact_label", "bodies", "source", "repair", "grasp",
                                                                     "obj_state", "candidate_only", "kp")},
                         "reference_file": ref_path.name},
                 qvel=st["qvel"].astype(float), ctrl=st["ctrl"].astype(float),
                 ref=refd | {"ref_idx": st["ref_idx"], "obj_pose_sim": st["obj_pose"].astype(float),
                             **{k: st[k] for k in ("kp_mm", "left_mm", "right_mm") if k in st.files}})


# ---------------------------------------------------------------------- 运动学参考（Studio 样例包）
def load_package(root: Path, task: dict) -> Trace:
    man = json.loads((root / "manifest.json").read_text())
    model = mj.MjModel.from_xml_path(str(root / man["scene"]))
    seq = np.load(root / man["reference"]["aligned"], allow_pickle=False)
    lo, hi = task["sequence_slice"]
    frames = seq["frame"][lo:hi]
    unknown = ["受力：运动学参考没有动力学，接触只是几何上的，承重与否看不出来",
               "滑块行程：参考里没有扳机滑块的关节值，扣没扣动只能看食指有没有碰到扳机的接触面"]
    seed_path = man["reference"].get("optional_ik")
    if not seed_path or not (root / seed_path).exists():
        raise ValueError("样例包里没有机器人的种子姿态（reference.optional_ik），没法放进场景里检查")
    seed = np.load(root / seed_path)["apollo_qpos"][lo:hi]
    nq_robot = seed.shape[1]
    qpos = np.tile(model.qpos0, (hi - lo, 1))
    qpos[:, :nq_robot] = seed
    names = [str(x) for x in seq["object_names"]]
    T_obj = seq["T_world_object"][lo:hi]
    placed = []
    for j in range(model.njnt):
        if int(model.jnt_type[j]) != int(mj.mjtJoint.mjJNT_FREE) or j == 0:
            continue
        body = mj.mj_id2name(model, mj.mjtObj.mjOBJ_BODY, int(model.jnt_bodyid[j]))
        key = next((k for k, v in man["objects"].items() if v == body), None)
        if key is None or key not in names:
            continue
        k, adr = names.index(key), int(model.jnt_qposadr[j])
        qpos[:, adr:adr + 3] = T_obj[:, k, :3, 3]
        qpos[:, adr + 3:adr + 7] = np.array([_mat2quat(R) for R in T_obj[:, k, :3, :3]])
        placed.append(body)
    t = seq["seconds"][lo:hi] - seq["seconds"][lo]
    windows = []
    for w in task.get("reference_windows", []):
        a, b = int(np.searchsorted(frames, w["first"])), int(np.searchsorted(frames, w["last"], side="right")) - 1
        windows.append({"name": w["action"], "first": max(a, 0), "last": min(b, hi - lo - 1), "frames": [w["first"], w["last"]]})
    ref = {"tactile_signal": seq["tactile_signal"][lo:hi], "tactile_valid": seq["tactile_valid"][lo:hi],
           "press_hint": seq["press_hint"][lo:hi], "foot_contact": seq["foot_contact"][lo:hi]}
    return Trace("kinematic_reference", model, qpos, t.astype(float), windows,
                 {"task": task["id"], "title": task.get("title"), "robot": man.get("robot"), "scene_id": man.get("scene_id"),
                  "objects_placed": placed, "pass_events": task.get("pass_events"), "forbidden": task.get("forbidden"),
                  "confirmed_answer": task.get("confirmed_answer"), "question_example": task.get("question_example"),
                  "ignition": man.get("ignition")},
                 ref=ref, frames=frames, unknown=unknown)


def load(inputs: dict, workdir: Path, config: dict) -> Trace:
    """按输入的种类读：replay（ManipulationReplay），或 package + task（ScenePackage + TaskDefinition）。"""
    if "replay" in inputs:
        return load_replay(unpack(inputs["replay"]["path"], Path(tempfile.mkdtemp(dir=workdir))))
    if "package" in inputs and "task" in inputs:
        task = json.loads(Path(inputs["task"]["path"]).read_text())
        return load_package(unpack(inputs["package"]["path"], Path(tempfile.mkdtemp(dir=workdir))), task.get("task", task))
    raise ValueError("要给 replay（策略回放），或 package 与 task（样例包里的一个任务）")


# ---------------------------------------------------------------------- 负例：把一条轨迹改成“动作机制错了、结果看着对”的样子
def _window_mask(tr: Trace, windows, source_frames=None, frames=None) -> np.ndarray:
    mask = np.zeros(len(tr.qpos), bool)
    if frames is not None:
        mask[int(frames[0]):int(frames[1]) + 1] = True
        return mask
    if source_frames is not None:
        if tr.frames is None:
            raise ValueError("这条轨迹没有原始帧号，用 windows")
        lo, hi = source_frames
        return (tr.frames >= lo) & (tr.frames <= hi)
    names = windows if isinstance(windows, list) else [windows] if windows else []
    if not names:
        mask[:] = True
    for n in names:
        w = next((x for x in tr.windows if x["name"] == n), None)
        if w is None:
            raise ValueError(f"负例要改的窗口不存在：{n}")
        mask[w["first"]:w["last"] + 1] = True
    return mask


def apply_variants(tr: Trace, variants: list[dict]) -> Trace:
    """在一份拷贝上改，原轨迹不动。改过的轨迹是人造的负例（fixture），只用来检验检查器能不能把错的判出来。
      shift_object   {body, local_mm:[x,y,z], windows}       物体在自己的坐标系里平移
      shift_base     {world_mm:[x,y,z], windows}               机器人的浮动基座平移
      freeze_base    {source_frame|frame, windows}             机器人的浮动基座停在那一帧（人不走开）
      freeze_joints  {prefixes:[…], source_frame|frame, windows}  这些关节停在某一帧的值上（例如手不再伸向扶手）
    改哪些帧：windows（阶段窗口的名字）、source_frames（[起, 止] 原始帧号，含两端）或 frames（[起, 止] 轨迹里的帧下标）；都不写就是全程。
    """
    if not variants:
        return tr
    m, q = tr.model, tr.qpos.copy()
    for v in variants:
        mask = _window_mask(tr, v.get("windows"), v.get("source_frames"), v.get("frames"))
        kind = v["type"]
        if kind == "shift_object":
            jid = next((j for j in range(m.njnt) if int(m.jnt_type[j]) == int(mj.mjtJoint.mjJNT_FREE)
                        and mj.mj_id2name(m, mj.mjtObj.mjOBJ_BODY, int(m.jnt_bodyid[j])) == v["body"]), None)
            if jid is None:
                raise ValueError(f"{v['body']} 没有自由关节，挪不了")
            a = int(m.jnt_qposadr[jid])
            off = np.array(v["local_mm"], float) / 1000
            R = np.zeros(9)
            for i in np.nonzero(mask)[0]:
                mj.mju_quat2Mat(R, q[i, a + 3:a + 7] / np.linalg.norm(q[i, a + 3:a + 7]))
                q[i, a:a + 3] += R.reshape(3, 3) @ off
        elif kind == "freeze_base":
            if int(m.jnt_type[0]) != int(mj.mjtJoint.mjJNT_FREE):
                raise ValueError("机器人没有浮动基座")
            k = int(np.searchsorted(tr.frames, v["source_frame"])) if "source_frame" in v and tr.frames is not None else int(v.get("frame", 0))
            q[mask, 0:7] = q[k, 0:7]
        elif kind == "shift_base":
            if int(m.jnt_type[0]) != int(mj.mjtJoint.mjJNT_FREE):
                raise ValueError("机器人没有浮动基座")
            q[mask, 0:3] += np.array(v["world_mm"], float) / 1000
        elif kind == "freeze_joints":
            if "source_frame" in v:
                if tr.frames is None:
                    raise ValueError("这条轨迹没有原始帧号，用 frame")
                k = int(np.searchsorted(tr.frames, v["source_frame"]))
            else:
                k = int(v["frame"])
            cols = [int(m.jnt_qposadr[j]) for j in range(m.njnt)
                    if any((mj.mj_id2name(m, mj.mjtObj.mjOBJ_JOINT, j) or "").startswith(p) for p in v["prefixes"])
                    and int(m.jnt_type[j]) in (int(mj.mjtJoint.mjJNT_HINGE), int(mj.mjtJoint.mjJNT_SLIDE))]
            if not cols:
                raise ValueError(f"没有关节名以 {v['prefixes']} 开头")
            q[np.ix_(mask, cols)] = q[k, cols]
        else:
            raise ValueError(f"不认识的负例改法：{kind}")
    return Trace("counterexample", tr.model, q, tr.t, tr.windows,
                 tr.meta | {"variants": variants, "source_kind": tr.meta.get("source_kind", tr.kind)}, qvel=None, ctrl=None,
                 ref=tr.ref, frames=tr.frames, unknown=tr.unknown)
