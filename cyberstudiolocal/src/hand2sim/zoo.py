"""登记一只机器人手：厂家给的 MJCF，加一份简短的说明 robot.json，做成模型包（RobotModel），并检查能不能用。

说明里只写算不出来的几件事：MJCF 在哪、手腕是哪个刚体、每根手指的指尖与指节是哪几个。手腕坐标系的朝向、手有多长、重定向要的 URDF，
由这里算出来。写法见技能 add-robot-hand。只用平台自己的解释器就能跑（MuJoCo、NumPy）。"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

import mujoco
import numpy as np

from . import tendon
from .hand import FINGERS, Hand, hold
from .human import NAMES

KEYS = {"title", "hand", "mjcf", "wrist", "fingers", "tendons", "source", "license"}
MAX_BYTES = 200e6


class Unfit(ValueError):
    """这份说明或者模型用不了；message 说清楚缺什么、该怎么改。"""


def _need(ok, message: str) -> None:
    if not ok:
        raise Unfit(message)


def _named(what: str, name, known: list[str]) -> str:
    _need(name in known, f"模型里没有叫 {name!r} 的{what}。有这些：{'、'.join(known)}")
    return name


# ------------------------------------------------------------------ 收文件
def _files(mjcf: Path) -> dict[str, Path]:
    """MJCF 和它用到的文件：包里的路径 → 本机上的路径。相对位置照原样，所以 MJCF 一个字不用改。"""
    xmls, roots = [mjcf], []
    for x in xmls:                                       # <include> 的也算，路径和网格一样都相对主文件
        _need(x.is_file(), f"MJCF 用到了 {x}，没有这个文件")
        try:
            roots.append(ET.parse(x).getroot())
        except ET.ParseError as e:
            raise Unfit(f"{x} 不是合法的 XML：{e}") from e
        xmls += [f for i in roots[-1].iter("include") if (f := (mjcf.parent / i.get("file")).resolve()) not in xmls]
    dirs = {k: v for r in roots for c in r.iter("compiler") for k, v in c.attrib.items()}
    used = {(mjcf.parent / (dirs.get(where) or dirs.get("assetdir") or "") / e.get("file")).resolve()
            for tag, where in (("mesh", "meshdir"), ("texture", "texturedir"), ("hfield", "meshdir"), ("skin", "meshdir"))
            for r in roots for e in r.iter(tag) if e.get("file")}
    every = [*xmls, *sorted(used)]
    for f in every:
        _need(f.is_file(), f"MJCF 用到了 {f}，没有这个文件")
    top = Path(*_common([f.parent for f in every]))
    _need(sum(f.stat().st_size for f in every) < MAX_BYTES, f"模型文件一共超过 {MAX_BYTES / 1e6:.0f} MB")
    return {f"model/{f.relative_to(top)}": f for f in every}


def _common(paths: list[Path]) -> list[str]:
    out = []
    for level in zip(*(p.parts for p in paths)):
        if len(set(level)) > 1:
            break
        out.append(level[0])
    return out


# ------------------------------------------------------------------ 从模型里算
def _pose(m: mujoco.MjModel, d: mujoco.MjData, q: np.ndarray) -> None:
    d.qpos[:] = q
    mujoco.mj_kinematics(m, d)
    mujoco.mj_comPos(m, d)


def _joints(m: mujoco.MjModel) -> list[str]:
    """关节的名字（手腕以上的已经固定住了，不在里面）。每个都要是有限位的转动关节，由一个位置驱动器带动。"""
    names = [m.joint(i).name for i in range(m.njnt)]
    bad = [n for i, n in enumerate(names) if m.jnt_type[i] != mujoco.mjtJoint.mjJNT_HINGE or not m.jnt_limited[i]]
    _need(not bad, f"手腕以下只支持有限位的转动关节。不符合的：{'、'.join(n or '（没有名字）' for n in bad)}")
    _need(all(names), "每个关节都要有名字")
    driven = [int(m.actuator_trnid[i, 0]) for i in range(m.nu) if m.actuator_trntype[i] == mujoco.mjtTrn.mjTRN_JOINT
              and m.actuator_gainprm[i, 0] > 0 and np.isclose(m.actuator_gainprm[i, 0], -m.actuator_biasprm[i, 1])]
    bad = [n for i, n in enumerate(names) if driven.count(i) != 1]
    _need(not bad, f"每个关节要正好有一个位置驱动器（MJCF 的 <position joint=… kp=…>），增益用厂家给的或辨识过的。不符合的：{'、'.join(bad)}")
    return names


def _under(m: mujoco.MjModel, body: int, top: int) -> bool:
    """body 是不是 top，或者在它下面。"""
    while body and body != top:
        body = m.body_parentid[body]
    return body == top


def _wrist_quat(m, d, wrist: int, offset: np.ndarray, roots: dict[str, int]) -> np.ndarray:
    """手腕坐标系在手腕刚体里的朝向，约定与人手的相同（human.wrist_frame）：Z 指向中指根，Y 在掌面里、偏食指一侧，X = Y × Z。"""
    own = d.xmat[wrist].reshape(3, 3)
    origin = d.xpos[wrist] + own @ offset
    z = d.xpos[roots["middle"]] - origin
    z /= np.linalg.norm(z)
    y = d.xpos[roots["index"]] - d.xpos[roots["middle"]]
    y = y - (y @ z) * z
    y /= np.linalg.norm(y)
    quat = np.empty(4)
    mujoco.mju_mat2Quat(quat, (own.T @ np.stack([np.cross(y, z), y, z], axis=1)).ravel())
    return quat


def to_urdf(m: mujoco.MjModel, info: dict) -> str:
    """同一只手的 URDF，只有运动学：dex-retargeting 要它。根是 wrist（info 里的手腕坐标系），关节与刚体的名字照 MJCF，
    每根手指的指尖是 tip_<手指>。"""
    root = ET.Element("robot", name=info["robot"])

    def text(v):
        return " ".join(f"{x:.17g}" for x in v)

    def link(name, parent, pos, quat, joint=None):
        ET.SubElement(root, "link", name=name)
        j = ET.SubElement(root, "joint", name=m.joint(joint).name if joint is not None else f"fixed_{name}",
                          type="fixed" if joint is None else "revolute")
        ET.SubElement(j, "origin", xyz=text(pos), rpy=text(_rpy(quat)))
        ET.SubElement(j, "parent", link=parent)
        ET.SubElement(j, "child", link=name)
        if joint is not None:
            ET.SubElement(j, "axis", xyz=text(m.jnt_axis[joint]))
            lo, hi = m.jnt_range[joint]
            ET.SubElement(j, "limit", lower=text([lo]), upper=text([hi]), effort="100", velocity="100")

    one, name = np.array([1.0, 0, 0, 0]), lambda b: m.body(b).name or f"body{b}"
    w = info["wrist"]
    wrist, back, turn = m.body(w["body"]).id, np.empty(3), np.empty(4)
    mujoco.mju_negPose(back, turn, np.array(w["offset"], float), np.array(w["quat"], float))     # 手腕坐标系里看手腕刚体
    ET.SubElement(root, "link", name="wrist")
    # 手腕刚体若不是根，把它到根这一段倒过来接：URDF 只关心手腕之后的手指，它之前的部分不影响
    link(name(wrist), "wrist", back, turn)
    inside = {wrist}
    for b in range(1, m.nbody):                                          # 父在子前面
        if b in inside or m.body_parentid[b] not in inside:
            continue
        inside.add(b)
        parent, pos, quat, at = name(m.body_parentid[b]), m.body_pos[b].copy(), m.body_quat[b], np.zeros(3)
        rot = np.empty(9)
        mujoco.mju_quat2Mat(rot, quat)
        for j in range(m.body_jntadr[b], m.body_jntadr[b] + m.body_jntnum[b]):
            step = m.jnt_pos[j] - at                                     # 关节轴不一定过刚体的原点
            pos, at = pos + rot.reshape(3, 3) @ step, m.jnt_pos[j].copy()
            link(f"{name(b)}__{m.joint(j).name}", parent, pos, quat, j)
            parent, pos, quat, rot = f"{name(b)}__{m.joint(j).name}", np.zeros(3), one, np.eye(3).ravel()
        link(name(b), parent, pos + rot.reshape(3, 3) @ -at, quat)
    for f, x in info["fingers"].items():
        _need(m.body(x["body"]).id in inside, f"{f} 的指尖 {x['body']} 不在手腕 {w['body']} 下面")
        link(x["urdf_link"], x["body"], np.array(x["offset"], float), one)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def _rpy(quat) -> tuple[float, float, float]:
    r = np.empty(9)
    mujoco.mju_quat2Mat(r, np.asarray(quat, float))
    r = r.reshape(3, 3)
    pitch = np.arcsin(np.clip(-r[2, 0], -1, 1))
    if abs(r[2, 0]) > 1 - 1e-12:                                         # 万向节锁死：把滚转全算进偏航
        return 0.0, float(pitch), float(np.arctan2(-r[0, 1], r[1, 1]))
    return float(np.arctan2(r[2, 1], r[2, 2])), float(pitch), float(np.arctan2(r[1, 0], r[0, 0]))


# ------------------------------------------------------------------ 做模型包
def read(path: Path) -> tuple[dict, Path]:
    """说明 robot.json（给文件夹就找里面的）。"""
    path = path / "robot.json" if path.is_dir() else path
    _need(path.is_file() and path.suffix == ".json", f"{path} 不是说明文件。机器人手要准备一份 robot.json，写法见技能 add-robot-hand")
    try:
        doc = json.loads(path.read_text())
    except ValueError as e:
        raise Unfit(f"{path} 不是合法的 JSON：{e}") from e
    _need(isinstance(doc, dict), f"{path} 里要是一个 JSON 对象")
    lack = [k for k in ("mjcf", "wrist", "fingers", "source", "license") if not doc.get(k)]
    _need(not lack, f"robot.json 缺 {'、'.join(lack)}（写法见技能 add-robot-hand；不知道许可就写“不清楚”）")
    _need(not set(doc) - KEYS, f"robot.json 里有不认识的项：{'、'.join(sorted(set(doc) - KEYS))}")
    _need(doc.get("hand", "right") in NAMES, f'"hand" 写 {" 或 ".join(NAMES)}（左手写 left；不写就是右手）')
    return doc, path.parent


def build(doc: dict, base: Path, name: str) -> tuple[bytes, dict, list[str]]:
    """说明 → 模型包、规整过的 robot.json、要提醒的事。内容相同，字节就相同。base 是 mjcf 相对的目录，name 是这只手的名字。"""
    mjcf = (base / doc["mjcf"]).resolve()
    _need(mjcf.is_file(), f"没有这个 MJCF 文件：{mjcf}")
    files = _files(mjcf)
    try:
        spec = mujoco.MjSpec.from_file(str(mjcf))
        m = spec.compile()
    except Exception as e:  # noqa: BLE001
        raise Unfit(f"MuJoCo 读不了这个 MJCF：{e}") from e
    bodies, sites = [m.body(i).name for i in range(1, m.nbody)], [m.site(i).name for i in range(m.nsite)]
    wrist = doc["wrist"]
    _need(isinstance(wrist, dict) and not set(wrist) - {"body", "offset", "quat"}, '"wrist" 写成 {"body": "<手腕刚体的名字>"}')
    _named("刚体", wrist.get("body"), bodies)
    try:
        held = hold(spec, wrist["body"])
        m = spec.compile()
    except Exception as e:  # noqa: BLE001
        raise Unfit(f"手腕以上的关节要固定住，这个模型固定不了：{e}") from e
    d = mujoco.MjData(m)
    joints = _joints(m)
    lo, hi = m.jnt_range.T
    _pose(m, d, np.clip(0.0, lo, hi))

    _need(not (extra := set(doc["fingers"]) - set(FINGERS)), f"手指只能叫 {'、'.join(FINGERS)}，不认识 {'、'.join(sorted(extra))}")
    _need({"thumb", "index", "middle"} <= set(doc["fingers"]), "至少要有 thumb、index、middle 三根手指")
    fingers = {}
    for f in (f for f in FINGERS if f in doc["fingers"]):
        x = doc["fingers"][f]
        _need(isinstance(x, dict) and set(x) == {"tip", "knuckles"}, f'{f} 写成 {{"tip": "<指尖的 site>", "knuckles": ["<指根>", "<中节>", "<末节>"]}}')
        _need(isinstance(x["knuckles"], list) and len(x["knuckles"]) == 3, f"{f} 的 knuckles 是从指根到末节的三个刚体，弯曲的三个关节各在其中一个上")
        for b in x["knuckles"]:
            _named("刚体", b, bodies)
        if isinstance(x["tip"], dict):
            body, offset = _named("刚体", x["tip"].get("body"), bodies), x["tip"].get("offset")
            _need(isinstance(offset, list) and len(offset) == 3, f'{f} 的 tip 写成 site 的名字，或者 {{"body": …, "offset": [x, y, z]}}')
        else:
            s = m.site(_named("site", x["tip"], sites))
            body, offset = m.body(int(s.bodyid[0])).name, s.pos.tolist()
        fingers[f] = {"body": body, "offset": offset, "urdf_link": f"tip_{f}", "knuckles": x["knuckles"]}

    b, offset = m.body(wrist["body"]).id, np.array(wrist.get("offset") or (0.0, 0, 0), float)
    roots = {f: m.body(x["knuckles"][0]).id for f, x in fingers.items()}
    quat = np.array(wrist["quat"], float) if wrist.get("quat") else _wrist_quat(m, d, b, offset, roots)
    chain = [d.xpos[b] + d.xmat[b].reshape(3, 3) @ offset, *(d.xpos[m.body(k).id] for k in fingers["middle"]["knuckles"]),
             d.xpos[m.body(fingers["middle"]["body"]).id] + d.xmat[m.body(fingers["middle"]["body"]).id].reshape(3, 3) @ fingers["middle"]["offset"]]
    info = {"schema_version": "RobotModel.v1", "robot": name, "title": doc.get("title") or name,
            "mjcf": next(k for k, v in files.items() if v == mjcf), "urdf": "robot.urdf",
            "joints": [{"mjcf": j, "urdf": j} for j in joints], "fingers": fingers,
            "wrist": {"body": wrist["body"], "offset": offset.tolist(), "quat": [round(float(v), 12) for v in quat], "urdf_link": "wrist"},
            "hand_length": round(float(np.linalg.norm(np.diff(chain, axis=0), axis=1).sum()), 4),
            "source": doc["source"], "license": doc["license"],
            "files": {k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in sorted(files.items())}}
    if doc.get("hand") == "left":                                        # 右手不写：早先登记的都是右手，内容没变就还是那一版
        info["hand"] = "left"
    if doc.get("tendons"):
        info["tendons"] = tendon.read(doc["tendons"], base, joints, held)
    content = {k: v.read_bytes() for k, v in files.items()} | {
        "robot.urdf": to_urdf(m, info).encode(), "robot.json": json.dumps(info, ensure_ascii=False, indent=1).encode()}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k in sorted(content):
            entry = zipfile.ZipInfo(k, (2020, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(entry, content[k])
    notes = [f"手腕以上的关节固定在零位，不参与：{'、'.join(held)}"] if held else []
    tips = [m.body(x["body"]).id for x in fingers.values()]
    every = [m.joint(j).name for j in range(m.njnt) if all(_under(m, t, m.jnt_bodyid[j]) for t in tips)]
    if every:
        notes.append(f"{'、'.join(every)} 一动，所有手指都跟着动，像是手腕的关节，会被重定向当成手指用：wrist 的 body 写它带动的那个刚体，它就固定住了")
    return buf.getvalue(), info, notes + check(buf.getvalue())


def check(bundle: bytes) -> list[str]:
    """做好的模型包试一试。用不了就抛 Unfit；能用但要留意的，一条一条说。"""
    with tempfile.NamedTemporaryFile(suffix=".zip") as f:
        f.write(bundle)
        f.flush()
        hand = Hand(Path(f.name))
    m, notes = hand.model, []
    lo, hi = m.jnt_range.T
    q = np.random.default_rng(0).uniform(lo, hi, (400, len(lo)))
    bend = hand.fingertips(q)[:, [i for i, n in enumerate(hand.fingers) if n != "thumb"], 0]
    straight = hand.fingertips(np.clip(0.0, lo, hi)[None])[0, [i for i, n in enumerate(hand.fingers) if n != "thumb"], 0]
    _need((bend - straight).mean() * (1 if hand.side == "right" else -1) > 0,
          f"照{NAMES[hand.side]}看，手指是弯向手背的：左右手写错了（左手要在 robot.json 里写 \"hand\": \"left\"），或者 wrist 的朝向、"
          "各根手指的名字写反了")
    m = hand.plant
    d = mujoco.MjData(m)
    rest = np.clip(0.0, lo, hi)
    d.qpos[:], d.ctrl[:] = rest, hand.controls @ rest
    mujoco.mj_forward(m, d)
    touching = {(m.body(m.geom_bodyid[c.geom1]).name, m.body(m.geom_bodyid[c.geom2]).name, round(-c.dist * 1e3, 1))
                for c in d.contact[:d.ncon] if c.dist < -1e-3}
    if touching:
        notes.append("手指伸直时就有部件互相穿进去，评测里的自碰撞会一直不为零："
                     + "、".join(f"{a} 与 {b}（{x} 毫米）" for a, b, x in sorted(touching)[:6]))
    mujoco.mj_step(m, d, round(2 / m.opt.timestep))
    _need(np.isfinite(d.qpos).all(), "在仿真里站不住：两秒之内就发散了，看看驱动器的增益、阻尼与质量")
    sag = np.degrees(np.abs(d.qpos - rest))
    if sag.max() > 10:
        notes.append(f"让它保持伸直，{m.joint(int(sag.argmax())).name} 却偏了 {sag.max():.0f} 度：驱动器撑不住，或者撞上了别的部件")
    return notes


def picture(bundle: bytes, size: int = 480) -> bytes | None:
    """给人看的一张图：手心朝镜头、手指朝上才对，右手的拇指在右边、左手的在左边；小球是说明里写的指尖。画不了（没有显示环境）就没有。"""
    from .view import Stage
    with tempfile.NamedTemporaryFile(suffix=".zip") as f:
        f.write(bundle)
        f.flush()
        hand = Hand(Path(f.name))
    rest = np.clip(0.0, *hand.model.jnt_range.T)
    try:
        rgb = Stage(hand, size).frame(rest, dict(zip(hand.fingers, hand.fingertips(rest[None])[0])))
    except Exception:  # noqa: BLE001
        return None
    raw = b"".join(b"\0" + row.tobytes() for row in rgb)
    part = lambda t, x: struct.pack(">I", len(x)) + t + x + struct.pack(">I", zlib.crc32(t + x))  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress(raw, 6)) + part(b"IEND", b""))
