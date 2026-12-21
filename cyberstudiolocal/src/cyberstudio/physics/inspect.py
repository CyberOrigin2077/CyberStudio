"""URDF / MJCF 到件检查（S01）：先验证几何与运动学，再列出接入物理模型前必须补齐的项目。

    cyber twin inspect path/to/cyberhand.urdf --png preview.png

只读分析，不修改模型。检查项对应 PENDING P-1/P-2：关节限位、质量/惯量合理性、执行器、绳驱、碰撞几何、传感器。
"""
from __future__ import annotations

from pathlib import Path

import mujoco
import numpy as np

JTYPE = {0: "free", 1: "ball", 2: "slide", 3: "hinge"}
TRN = {0: "joint", 1: "jointinparent", 2: "slidercrank", 3: "tendon", 4: "site", 5: "body"}


def inspect_model(path: str | Path, png: str | Path | None = None) -> dict:
    path = Path(path)
    try:
        m = mujoco.MjModel.from_xml_path(str(path))
    except Exception as e:  # noqa: BLE001
        return {"path": str(path), "ok": False, "checks": [{"level": "error", "item": "load",
                                                            "message": f"MuJoCo 无法加载：{e}"}]}
    name = lambda t, i: mujoco.mj_id2name(m, t, i) or f"#{i}"  # noqa: E731
    joints = []
    for j in range(m.njnt):
        joints.append({"name": name(mujoco.mjtObj.mjOBJ_JOINT, j), "type": JTYPE.get(int(m.jnt_type[j]), "?"),
                       "limited": bool(m.jnt_limited[j]), "range": [float(x) for x in m.jnt_range[j]],
                       "damping": float(m.dof_damping[m.jnt_dofadr[j]]), "armature": float(m.dof_armature[m.jnt_dofadr[j]]),
                       "frictionloss": float(m.dof_frictionloss[m.jnt_dofadr[j]]), "stiffness": float(m.jnt_stiffness[j]),
                       "body": name(mujoco.mjtObj.mjOBJ_BODY, int(m.jnt_bodyid[j]))})
    bodies = [{"name": name(mujoco.mjtObj.mjOBJ_BODY, b), "mass": float(m.body_mass[b]),
               "inertia": [float(x) for x in m.body_inertia[b]], "parent": name(mujoco.mjtObj.mjOBJ_BODY, int(m.body_parentid[b]))}
              for b in range(1, m.nbody)]
    acts = [{"name": name(mujoco.mjtObj.mjOBJ_ACTUATOR, a), "transmission": TRN.get(int(m.actuator_trntype[a]), "?"),
             "gain": float(m.actuator_gainprm[a][0]), "ctrlrange": [float(x) for x in m.actuator_ctrlrange[a]],
             "forcerange": [float(x) for x in m.actuator_forcerange[a]]} for a in range(m.nu)]
    checks = []
    for j in joints:
        if j["type"] in ("hinge", "slide") and not j["limited"]:
            checks.append({"level": "warn", "item": f"joint.{j['name']}", "message": "关节无限位：请机械团队提供行程"})
        if j["damping"] == 0 and j["frictionloss"] == 0:
            checks.append({"level": "info", "item": f"joint.{j['name']}", "message": "无阻尼/摩擦：需由辨识或实测补充"})
    for b in bodies:
        if b["mass"] < 1e-5:
            checks.append({"level": "warn", "item": f"body.{b['name']}", "message": f"质量过小 ({b['mass']:.2e} kg)"})
        if min(b["inertia"]) < 1e-12 and b["mass"] > 0:
            checks.append({"level": "warn", "item": f"body.{b['name']}", "message": "惯量接近零：检查 URDF inertial"})
    if m.nu == 0:
        checks.append({"level": "warn", "item": "actuators", "message": "模型不含执行器：需补电机/绳驱执行模型（P-2）"})
    if m.ntendon == 0:
        checks.append({"level": "info", "item": "tendons", "message": "未定义绳驱：显式绳驱（路径、传动比、张力边界）待 P-2"})
    ncol = int(np.sum((m.geom_contype != 0) | (m.geom_conaffinity != 0)))
    if ncol == 0:
        checks.append({"level": "info", "item": "collision", "message": "无碰撞几何：接触任务（T1–T3）前需补"})
    if m.nsensor == 0:
        checks.append({"level": "info", "item": "sensors", "message": "无传感器定义：编码器/触觉通道布局待确认"})
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    rep = {"path": str(path), "ok": not any(c["level"] == "error" for c in checks),
           "counts": {"nbody": int(m.nbody - 1), "njnt": int(m.njnt), "nq": int(m.nq), "nv": int(m.nv), "nu": int(m.nu),
                      "ntendon": int(m.ntendon), "ngeom": int(m.ngeom), "nsensor": int(m.nsensor), "neq": int(m.neq),
                      "collision_geoms": ncol},
           "total_mass": float(m.body_mass.sum()), "timestep": float(m.opt.timestep),
           "joints": joints, "bodies": bodies, "actuators": acts, "checks": checks}
    if png:
        try:
            from .render import png_bytes
            r = mujoco.Renderer(m, 360, 480)
            cam = mujoco.MjvCamera()
            mujoco.mjv_defaultFreeCamera(m, cam)
            r.update_scene(d, camera=cam)
            Path(png).write_bytes(png_bytes(r.render()))
            r.close()
            rep["preview_png"] = str(png)
        except Exception as e:  # noqa: BLE001
            rep["preview_png"] = f"unavailable: {e}"
    return rep
