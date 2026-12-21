"""绳驱：一个关节一圈绳，两股对拉，电机不在手指上。把模型里这些关节的位置驱动器换成绳；只用 MuJoCo 自带的东西。

+ 股把关节往正方向拉，- 股往反方向拉。绳只能拉不能推，每股的拉力是

    预紧 + 刚度 × 拉长了多少 + 阻尼 × 拉长得多快，夹在 0 与最大拉力之间

两股都绷着，关节的刚度是 2 × 刚度 × 半径²；有一股松了，就只剩一半。电机按关节的目标角度收放绳，不看关节真的转到了哪里（开环）。
绳路上的摩擦当成大小固定的干摩擦，预紧 × (1/效率 − 效率)：两股都绷着的时候，一股多受的正好是另一股少受的；松了一股就不准了。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import mujoco

# 每个关节都要有的参数：意思、取值范围
PARAMS = {"pulley": ("关节滑轮的半径，米", 1e-4, .1), "stiffness": ("一股绳的刚度，牛/米", 1.0, 1e8), "damping": ("一股绳的阻尼，牛·秒/米", 0.0, 1e6),
          "pretension": ("预紧，牛", 0.0, 1e4), "max_tension": ("一股绳最大的拉力，牛", 1e-3, 1e5),
          "efficiency": ("绳路传力的效率，0 到 1：电机那头拉 10 牛，关节这头剩几牛就是零点几", .05, 1.0)}


def read(doc: dict | str, base: Path, joints: list[str], held: list[str]) -> dict:
    """绳的说明（一份 JSON，或者它的路径）→ 每个关节的参数都填好的说明。joints 是手的关节；held 是固定住的，写了也不管。"""
    if isinstance(doc, str):
        path = base / doc
        if not path.is_file():
            raise ValueError(f"没有这份绳的说明：{path}")
        try:
            doc = json.loads(path.read_text())
        except ValueError as e:
            raise ValueError(f"{path} 不是合法的 JSON：{e}") from e
    if not isinstance(doc, dict) or not doc.get("source") or not isinstance(doc.get("joints"), dict) or set(doc) - {"source", "all", "joints"}:
        raise ValueError('绳的说明写成 {"source": "参数从哪来", "all": {每个关节都一样的参数}, "joints": {"<关节>": {这个关节自己的参数}}}')
    if lost := [j for j in doc["joints"] if j not in joints and j not in held]:
        raise ValueError(f"绳的说明里写了 {'、'.join(lost)}，手上没有这个关节。有这些：{'、'.join(joints)}")
    out = {}
    for j, own in doc["joints"].items():
        if j in held:
            continue
        x = {**(doc.get("all") or {}), **own}
        if lack := [f"{k}（{what}）" for k, (what, _, _) in PARAMS.items() if k not in x]:
            raise ValueError(f"绳的说明里，{j} 缺 {'、'.join(lack)}")
        if odd := set(x) - set(PARAMS) - {"passes"}:
            raise ValueError(f"绳的说明里，{j} 有不认识的项：{'、'.join(sorted(odd))}")
        for k, (what, low, high) in PARAMS.items():
            if not isinstance(x[k], (int, float)) or not math.isfinite(x[k]) or not low <= x[k] <= high:
                raise ValueError(f"绳的说明里，{j} 的 {k}（{what}）是 {x[k]}，应当在 {low:g} 到 {high:g} 之间")
        passes = {k: float(v) for k, v in (x.get("passes") or {}).items() if k not in held}
        if lost := [k for k in passes if k not in joints or k == j]:
            raise ValueError(f"绳的说明里，{j} 的 passes 写沿路经过的别的关节，不认识 {'、'.join(lost)}")
        out[j] = {k: float(x[k]) for k in PARAMS} | ({"passes": passes} if passes else {})
    return {"source": doc["source"], "joints": out}


def rig(s: mujoco.MjSpec, cables: dict) -> None:
    """给模型装上绳。cables：关节 → 参数（read 给的 joints）。"""
    for a in [a for a in s.actuators if a.trntype == mujoco.mjtTrn.mjTRN_JOINT and a.target in cables]:
        s.delete(a)
    for joint, x in cables.items():
        for way, name in ((-1, f"{joint}+"), (1, f"{joint}-")):                  # 关节往正方向转，+ 股变短，- 股变长
            t = s.add_tendon(name=name)
            for j, arm in {joint: x["pulley"], **x.get("passes", {})}.items():
                t.wrap_joint(j, way * arm)
            if way < 0 and x["efficiency"] < 1:
                t.frictionloss = x["pretension"] * (1 / x["efficiency"] - x["efficiency"])
                # 约束收到最紧：MuJoCo 默认的摩擦偏软，停住之后会慢慢爬到位，迟滞就没有了
                t.solref_friction, t.solimp_friction = [2 * s.option.timestep, 1], [.9999, .9999, .001, .5, 2]
            s.add_actuator(name=name, trntype=mujoco.mjtTrn.mjTRN_TENDON, target=name, forcelimited=True, forcerange=[-x["max_tension"], 0],
                           gaintype=mujoco.mjtGain.mjGAIN_FIXED, gainprm=[x["stiffness"]] + [0] * 9, biastype=mujoco.mjtBias.mjBIAS_AFFINE,
                           biasprm=[-x["pretension"], -x["stiffness"], -x["damping"]] + [0] * 7)
