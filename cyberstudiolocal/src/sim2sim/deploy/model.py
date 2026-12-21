"""载入 Source 导出的编译模型，按名字解析索引，施加受控物理差异（单因素扫描 / Hidden Target）。

扰动的选择范围与上游训练时域随机化保持同一语义（见 docs/SIM2SIM_LAB.md §扰动定义）：
- friction：机器人掌心与手指碰撞体（名字匹配 palm_* / finger*_col）的滑动摩擦系数（geom_friction[:,0]）× s
- object_mass：方块质量与转动惯量同乘 s
- kp：位置执行器 gainprm[0] 与 biasprm[1] 同乘 s；kd：biasprm[2] × s
"""
from __future__ import annotations

import re
from pathlib import Path

import mujoco
import numpy as np

FRICTION_GEOMS = (r".*palm_.*", r".*finger.*_col")
PERTURB_KEYS = ("friction", "object_mass", "kp", "kd")


def load_model(path: str | Path) -> mujoco.MjModel:
    path = Path(path)
    if path.suffix == ".mjb":
        return mujoco.MjModel.from_binary_path(str(path))
    return mujoco.MjModel.from_xml_path(str(path))


def name2id(m: mujoco.MjModel, objtype, name: str) -> int:
    i = mujoco.mj_name2id(m, objtype, name)
    if i < 0:
        raise KeyError(f"模型里找不到 {objtype.name} {name!r}")
    return int(i)


def robot_friction_geoms(m: mujoco.MjModel, robot_prefix: str = "robot/", patterns=FRICTION_GEOMS) -> list[int]:
    out = []
    for g in range(m.ngeom):
        name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or ""
        if not name.startswith(robot_prefix):
            continue
        local = name[len(robot_prefix):]
        if any(re.fullmatch(p, local) for p in patterns):
            out.append(g)
    return out


def apply_perturbation(m: mujoco.MjModel, profile: dict, perturb: dict | None) -> dict:
    """原地修改模型参数，返回实际改动的记录（字段、索引数、倍数）。perturb 例：{"friction": 0.7, "kp": 1.2}。"""
    applied = {}
    if not perturb:
        return applied
    unknown = set(perturb) - set(PERTURB_KEYS)
    if unknown:
        raise ValueError(f"不认识的扰动项：{sorted(unknown)}")
    ctrl = np.asarray(profile["robot"]["ctrl_ids"], dtype=int)
    if "friction" in perturb:
        s = float(perturb["friction"])
        geoms = robot_friction_geoms(m)
        m.geom_friction[geoms, 0] *= s
        applied["friction"] = {"field": "geom_friction[:,0]", "n": len(geoms), "scale": s}
    if "object_mass" in perturb:
        s = float(perturb["object_mass"])
        b = name2id(m, mujoco.mjtObj.mjOBJ_BODY, profile["object"]["body"])
        m.body_mass[b] *= s
        m.body_inertia[b] *= s
        # 质量与惯量的派生常数（子树质量、body/dof_invweight0 等）参与约束求解的正则化：必须重算，
        # 与上游 randomize_body_mass_and_inertia 的 RecomputeLevel.set_const 一致，否则会制造假的质量敏感性
        mujoco.mj_setConst(m, mujoco.MjData(m))
        applied["object_mass"] = {"field": "body_mass,body_inertia", "body": profile["object"]["body"], "scale": s,
                                  "recompute": "mj_setConst"}
    if "kp" in perturb:
        s = float(perturb["kp"])
        m.actuator_gainprm[ctrl, 0] *= s
        m.actuator_biasprm[ctrl, 1] *= s
        applied["kp"] = {"field": "actuator_gainprm[:,0],actuator_biasprm[:,1]", "n": len(ctrl), "scale": s}
    if "kd" in perturb:
        s = float(perturb["kd"])
        m.actuator_biasprm[ctrl, 2] *= s
        applied["kd"] = {"field": "actuator_biasprm[:,2]", "n": len(ctrl), "scale": s}
    return applied
