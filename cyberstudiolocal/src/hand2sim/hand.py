"""机器人手的模型包（RobotModel，一个 zip）：里面是 MJCF、URDF，和一份 robot.json 说明关节怎么对应、指尖和手腕在哪里。
换一只手就是换一个模型包，适配器不用改。模型包由 zoo.py 从厂家的 MJCF 做出来。"""
from __future__ import annotations

import json
import tempfile
import zipfile
from functools import cached_property
from pathlib import Path

import mujoco
import numpy as np

from . import human, tendon

FINGERS = tuple(human.TIP)            # 全部可能的手指，按这个次序；一只手有哪几根由模型包说


def hold(s: mujoco.MjSpec, wrist: str) -> list[str]:
    """手腕固定：wrist 这个刚体和它以上的关节（手腕、手臂、freejoint）去掉，停在模型的零位，带动它们的驱动器也去掉。返回去掉了哪些。"""
    gone, todo = [], [s.worldbody]
    while todo:
        b = todo.pop()
        gone += b.joints
        todo += [] if b.name == wrist else b.bodies
    if not gone:
        return []
    names = {j.name for j in gone} - {""}
    for i, b in enumerate(s.bodies):
        b.name = b.name or f"body{i}"
    # 手掌与各指根节是父子，MuJoCo 本来不算它们之间的碰撞；手掌一固定就成了世界的一部分，又算起来了，指根会和手掌互相顶。照原样不算
    m = s.compile()
    weld, palm = m.body_weldid, m.body_weldid[m.body(wrist).id]
    for b in range(m.nbody):
        if palm and weld[b] not in (0, palm) and weld[m.body_parentid[weld[b]]] == palm:
            for a in np.flatnonzero(weld == palm):
                s.add_exclude(bodyname1=m.body(a).name, bodyname2=m.body(b).name)
    of_joint = (mujoco.mjtTrn.mjTRN_JOINT, mujoco.mjtTrn.mjTRN_JOINTINPARENT)
    drives = [a for a in s.actuators if a.trntype in of_joint and a.target in names]
    ties = [e for e in s.equalities if e.type == mujoco.mjtEq.mjEQ_JOINT and (e.name1 in names or e.name2 in names)]
    for x in [*drives, *ties, *s.sensors, *gone]:
        s.delete(x)
    return sorted(names)


class Hand:
    def __init__(self, bundle: Path):
        self._tmp = tempfile.TemporaryDirectory(prefix="hand2sim-")
        self.dir = Path(self._tmp.name)
        with zipfile.ZipFile(bundle) as z:
            z.extractall(self.dir)
        self.info = json.loads((self.dir / "robot.json").read_text())
        self.joints = [j["mjcf"] for j in self.info["joints"]]             # 参考轨迹里关节的名字与次序
        self.urdf_joints = [j["urdf"] for j in self.info["joints"]]
        self.urdf = self.dir / self.info["urdf"]
        self.side = self.info.get("hand", "right")                        # 左手还是右手；早先的模型包没写，都是右手
        self.cables = self.info.get("tendons")                            # 绳驱的手才有：参数从哪来、每个关节的绳
        self.fingers = [f for f in FINGERS if f in self.info["fingers"]]
        # 拇指的构造与人手差得多，不比它弯了多少；模型包没写指节在哪里的，也没法比
        self.curled = [f for f in self.fingers if f != "thumb" and self.info["fingers"][f].get("knuckles")]

    def spec(self) -> mujoco.MjSpec:
        """MJCF，手腕以上固定住，加上指尖与手腕的标记点、正对手心的相机。碰撞体没有名字的，起一个：mink 的防碰撞要按名字点。"""
        s = mujoco.MjSpec.from_file(str(self.dir / self.info["mjcf"]))
        hold(s, self.info["wrist"]["body"])
        for name in self.fingers:
            f = self.info["fingers"][name]
            s.body(f["body"]).add_site(name=f"tip_{name}", pos=f["offset"], group=5)       # 第 5 组默认不画
        w, length = self.info["wrist"], self.info["hand_length"]
        quat = np.array(w.get("quat") or (1.0, 0, 0, 0), float)
        s.body(w["body"]).add_site(name="wrist", pos=w["offset"], quat=quat, group=5)
        at, turn, out = np.empty(3), np.empty(4), 1 if self.side == "right" else -1         # 手心朝 X 的哪一边
        mujoco.mju_rotVecQuat(at, np.array([out * 2.3 * length, 0, .45 * length]), quat)   # 手心外面，对着手的中间
        mujoco.mju_mulQuat(turn, quat, np.array([.5, .5, out * .5, out * .5]))              # 朝手心看，手指朝上
        s.body(w["body"]).add_camera(name="palm", pos=at + w["offset"], quat=turn, fovy=40)
        for i, g in enumerate(s.geoms):
            g.name = g.name or f"geom{i}"
        return s

    @cached_property
    def model(self) -> mujoco.MjModel:
        m = self.spec().compile()
        names = [m.joint(i).name for i in range(m.njnt)]
        if names != self.joints:
            raise ValueError(f"模型的关节 {names} 与 robot.json 写的 {self.joints} 不一致")
        return m

    @cached_property
    def plant(self) -> mujoco.MjModel:
        """拿去仿真的模型：写了绳的关节由绳带动，没写的照厂家的位置驱动器。关节与 model 的一样。"""
        if not self.cables:
            return self.model
        s = self.spec()
        tendon.rig(s, self.cables["joints"])
        return s.compile()

    @cached_property
    def strands(self) -> list[int]:
        """仿真的模型里，哪些驱动器是一股绳。"""
        return [self.plant.actuator(f"{j}{way}").id for j in (self.cables or {}).get("joints", {}) for way in "+-"]

    @cached_property
    def controls(self) -> np.ndarray:
        """仿真的控制量 = controls @ 各关节的目标角度。位置驱动器的控制量就是关节角，绳的是绳该有多长。"""
        m = self.plant
        out = np.zeros((m.nu, m.nq))
        for i, x in enumerate(m.actuator_trnid[:, 0]):
            if m.actuator_trntype[i] == mujoco.mjtTrn.mjTRN_JOINT:
                out[i, x] = 1
            elif i in self.strands:
                part = slice(m.tendon_adr[x], m.tendon_adr[x] + m.tendon_num[x])
                out[i, m.wrap_objid[part]] = m.wrap_prm[part]
        return out

    def fingertips(self, q: np.ndarray) -> np.ndarray:
        """关节角 (n, 关节数) → 指尖在手腕坐标系里的位置 (n, 手指数, 3)。"""
        m, d = self.model, mujoco.MjData(self.model)
        out = np.empty((len(q), len(self.fingers), 3))
        for k, row in enumerate(q):
            d.qpos[:] = row
            mujoco.mj_kinematics(m, d)
            origin, frame = d.site("wrist").xpos, d.site("wrist").xmat.reshape(3, 3)
            out[k] = [(d.site(f"tip_{name}").xpos - origin) @ frame for name in self.fingers]
        return out

    def curl(self, q: np.ndarray, fingers: list[str]) -> np.ndarray:
        """这几根手指（取自 self.curled）各弯了多少度 (n, 几根)，算法与人手的相同。"""
        chains = [self.info["fingers"][f]["knuckles"] for f in fingers]
        m, d = self.model, mujoco.MjData(self.model)
        out = np.empty((len(q), len(fingers)))
        for k, row in enumerate(q):
            d.qpos[:] = row
            mujoco.mj_kinematics(m, d)
            out[k] = [human.bend(np.array([d.site("wrist").xpos, *(d.body(b).xpos for b in c), d.site(f"tip_{f}").xpos]))
                      for f, c in zip(fingers, chains)]
        return out


def reference(hand: Hand, *, reference_id: str, episode_id: str, t: np.ndarray, q: np.ndarray, producer: str,
              labels: dict) -> dict:
    """重定向的结果写成 RobotReference.v1。"""
    dt = float((t[-1] - t[0]) / (len(t) - 1))
    return {"schema_version": "RobotReference.v1", "reference_id": reference_id, "robot_version": hand.info["robot"],
            "episode_id": episode_id, "dt": dt, "n": len(q), "producer": producer, "quality_labels": labels,
            "channels": [{"name": f"joint_pos:{j}", "kind": "joint_pos", "units": "rad"} for j in hand.joints],
            "values": np.round(q, 6).tolist()}


def joint_values(hand: Hand, ref: dict) -> tuple[np.ndarray, np.ndarray]:
    """RobotReference.v1 → 时间 (n,) 与关节角 (n, 关节数)，按模型的关节次序。"""
    if ref["robot_version"] != hand.info["robot"]:
        raise ValueError(f"参考是给 {ref['robot_version']} 的，模型是 {hand.info['robot']}")
    col = {c["name"]: i for i, c in enumerate(ref["channels"])}
    missing = [j for j in hand.joints if f"joint_pos:{j}" not in col]
    if missing:
        raise ValueError(f"参考里缺关节 {missing}")
    v = np.asarray(ref["values"], float)[:, [col[f"joint_pos:{j}"] for j in hand.joints]]
    return np.arange(len(v)) * float(ref["dt"]), v
