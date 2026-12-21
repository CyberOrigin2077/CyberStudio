"""CyberTwin finger-v1：参数化单指 MJCF（MCP / PIP / DIP，DIP 通过绳驱耦合跟随 PIP）。

这是 CyberHand URDF 到位前的参考模型：结构固定，物理参数（伺服刚度、阻尼、反射惯量、干摩擦、
耦合比、被动刚度、质量比例、指令时延、力矩上限）版本化并可辨识。12/10 收到 URDF 后，
新增 `cyberhand-*` 模板并沿用同一 ParamSpec / 辨识接口（见 docs/PENDING.md）。
"""
from __future__ import annotations

from functools import lru_cache

import mujoco
import numpy as np

from cyberstudio.schemas import ParamSpec

TEMPLATE_ID = "finger-v1"
ACTUATORS = ["mcp", "pip"]
JOINTS = ["mcp", "pip", "dip"]
COMMAND_LIMITS = {"mcp": (-0.30, 1.55), "pip": (0.0, 1.70)}
JOINT_RANGES = {"mcp": (-0.35, 1.60), "pip": (0.0, 1.75), "dip": (0.0, 1.45)}
GEOMETRY = {"L1": 0.045, "L2": 0.030, "L3": 0.022, "radius": 0.0085, "density": 2000.0}

PARAM_SPECS: list[ParamSpec] = [
    ParamSpec(name="kp_mcp", unit="N·m/rad", nominal=1.0, range=[0.3, 3.0], fit_default=True, group="actuator",
              description="MCP 位置伺服等效刚度（电机-绳索-关节）"),
    ParamSpec(name="kp_pip", unit="N·m/rad", nominal=0.6, range=[0.15, 2.0], fit_default=True, group="actuator",
              description="PIP 位置伺服等效刚度"),
    ParamSpec(name="damping_mcp", unit="N·m·s/rad", nominal=0.02, range=[0.002, 0.12], fit_default=True,
              group="joint", description="MCP 粘滞阻尼"),
    ParamSpec(name="damping_pip", unit="N·m·s/rad", nominal=0.012, range=[0.001, 0.08], fit_default=True,
              group="joint", description="PIP 粘滞阻尼"),
    ParamSpec(name="damping_dip", unit="N·m·s/rad", nominal=0.006, range=[0.0005, 0.05], group="joint",
              description="DIP 粘滞阻尼"),
    ParamSpec(name="armature", unit="kg·m²", nominal=3e-4, range=[5e-5, 3e-3], fit_default=True, group="actuator",
              description="反射到 MCP/PIP 的电机与绳轮惯量（DIP 取一半）"),
    ParamSpec(name="frictionloss", unit="N·m", nominal=0.003, range=[1e-4, 0.03], fit_default=True, group="joint",
              description="关节/绳索干摩擦（MCP、PIP 共用）"),
    ParamSpec(name="coupling", unit="-", nominal=0.75, range=[0.4, 1.0], scale="linear", fit_default=True,
              group="tendon", description="DIP/PIP 绳驱耦合比"),
    ParamSpec(name="stiffness", unit="N·m/rad", nominal=0.0, range=[0.0, 0.2], scale="linear", fit_default=True,
              group="tendon", description="被动回复刚度（绳索弹性/回位弹簧），对 MCP/PIP 生效"),
    ParamSpec(name="mass_scale", unit="-", nominal=1.0, range=[0.6, 1.6], group="body",
              description="连杆质量与惯量缩放（含嵌入件）"),
    ParamSpec(name="delay", unit="s", nominal=0.010, range=[0.0, 0.05], scale="linear", fit_default=True,
              group="actuator", description="指令到执行的时延（1 ms 分辨率）"),
    ParamSpec(name="force_limit", unit="N·m", nominal=0.6, range=[0.1, 2.0], group="actuator",
              description="执行器力矩上限"),
]


def nominal() -> dict[str, float]:
    return {p.name: p.nominal for p in PARAM_SPECS}


def sample_hidden(rng: np.random.Generator) -> dict[str, float]:
    """隐藏目标的参数：在名义值附近抽。抽的顺序就是 PARAM_SPECS 的顺序。"""
    nom = nominal()
    out = {}
    for s in PARAM_SPECS:
        lo, hi = s.range
        if s.name in ("stiffness",):
            v = rng.uniform(0.01, 0.06)
        elif s.name == "mass_scale":
            v = rng.uniform(0.95, 1.3)
        elif s.name == "delay":
            v = rng.uniform(0.012, 0.035)
        elif s.name == "coupling":
            v = rng.uniform(0.68, 0.9)
        elif s.name == "force_limit":
            v = nom[s.name]
        else:
            v = nom[s.name] * float(np.exp(rng.uniform(np.log(0.6), np.log(1.7))))
        out[s.name] = float(np.clip(v, lo, hi))
    return out


def _f(x: float) -> str:
    return f"{float(x):.9g}"


def mjcf(params: dict[str, float]) -> str:
    p = nominal() | {k: float(v) for k, v in params.items()}
    g = GEOMETRY
    dens = g["density"] * p["mass_scale"]
    r = g["radius"]
    arm = p["armature"]
    fl = p["frictionloss"]
    k = p["stiffness"]
    fmax = p["force_limit"]
    jr = JOINT_RANGES
    return f"""<mujoco model="cyber-finger-v1">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="0.001" gravity="0 0 -9.81" integrator="implicitfast"/>
  <visual><global offwidth="640" offheight="480"/><quality shadowsize="2048"/>
    <rgba haze="0.09 0.12 0.13 1"/></visual>
  <asset>
    <texture name="sky" type="skybox" builtin="gradient" rgb1="0.11 0.14 0.15" rgb2="0.06 0.08 0.09" width="64" height="64"/>
    <texture name="grid" type="2d" builtin="checker" rgb1="0.13 0.16 0.17" rgb2="0.10 0.13 0.14" width="128" height="128"/>
    <material name="floor" texture="grid" texrepeat="8 8" reflectance="0.05"/>
    <material name="link" rgba="0.78 0.81 0.80 1" specular="0.4" shininess="0.6"/>
    <material name="joint" rgba="0.81 0.98 0.47 1" emission="0.25"/>
    <material name="palm" rgba="0.30 0.34 0.35 1"/>
  </asset>
  <default>
    <joint type="hinge" axis="0 1 0" limited="true"/>
    <geom contype="0" conaffinity="0" density="{_f(dens)}" material="link"/>
  </default>
  <worldbody>
    <light pos="0.05 -0.3 0.4" dir="0 0.6 -0.8" diffuse="0.8 0.8 0.8"/>
    <geom name="floor" type="plane" pos="0 0 -0.12" size="0.4 0.4 0.01" material="floor"/>
    <geom name="palm" type="box" pos="-0.025 0 0" size="0.025 0.022 0.012" material="palm"/>
    <camera name="side" pos="0.045 -0.32 0.005" xyaxes="1 0 0 0 0 1" fovy="35"/>
    <body name="proximal" pos="0 0 0">
      <joint name="mcp" range="{_f(jr['mcp'][0])} {_f(jr['mcp'][1])}" damping="{_f(p['damping_mcp'])}"
             armature="{_f(arm)}" frictionloss="{_f(fl)}" stiffness="{_f(k)}" springref="0"/>
      <geom name="proximal_g" type="capsule" fromto="0 0 0 {_f(g['L1'])} 0 0" size="{_f(r)}"/>
      <geom name="mcp_v" type="sphere" size="{_f(r * 1.12)}" material="joint" density="0"/>
      <body name="middle" pos="{_f(g['L1'])} 0 0">
        <joint name="pip" range="{_f(jr['pip'][0])} {_f(jr['pip'][1])}" damping="{_f(p['damping_pip'])}"
               armature="{_f(arm)}" frictionloss="{_f(fl)}" stiffness="{_f(k)}" springref="0"/>
        <geom name="middle_g" type="capsule" fromto="0 0 0 {_f(g['L2'])} 0 0" size="{_f(r * 0.9)}"/>
        <geom name="pip_v" type="sphere" size="{_f(r * 1.02)}" material="joint" density="0"/>
        <body name="distal" pos="{_f(g['L2'])} 0 0">
          <joint name="dip" range="{_f(jr['dip'][0])} {_f(jr['dip'][1])}" damping="{_f(p['damping_dip'])}"
                 armature="{_f(arm * 0.5)}"/>
          <geom name="distal_g" type="capsule" fromto="0 0 0 {_f(g['L3'])} 0 0" size="{_f(r * 0.8)}"/>
          <geom name="dip_v" type="sphere" size="{_f(r * 0.92)}" material="joint" density="0"/>
          <site name="tip" pos="{_f(g['L3'])} 0 0" size="0.003"/>
        </body>
      </body>
    </body>
  </worldbody>
  <equality>
    <joint name="dip_coupling" joint1="dip" joint2="pip" polycoef="0 {_f(p['coupling'])} 0 0 0" solref="0.004 1"/>
  </equality>
  <actuator>
    <position name="act_mcp" joint="mcp" kp="{_f(p['kp_mcp'])}" forcelimited="true" forcerange="{_f(-fmax)} {_f(fmax)}"/>
    <position name="act_pip" joint="pip" kp="{_f(p['kp_pip'])}" forcelimited="true" forcerange="{_f(-fmax)} {_f(fmax)}"/>
  </actuator>
</mujoco>
"""


@lru_cache(maxsize=256)
def _compile(xml: str) -> mujoco.MjModel:
    return mujoco.MjModel.from_xml_string(xml)


class FingerPlant:
    joints = JOINTS
    actuators = ACTUATORS

    def __init__(self, params: dict[str, float]):
        self.params = nominal() | dict(params)
        self.model = _compile(mjcf(self.params))
        self.data = mujoco.MjData(self.model)
        self.dt = float(self.model.opt.timestep)
        m = self.model
        self._qadr = np.array([m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j)] for j in JOINTS])
        self._dadr = np.array([m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j)] for j in JOINTS])
        self._tip = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, "tip")

    def reset(self, q_init: np.ndarray) -> None:
        mujoco.mj_resetData(self.model, self.data)
        q = np.asarray(q_init, dtype=float)
        if q.shape[0] == 2:
            q = np.array([q[0], q[1], self.params["coupling"] * q[1]])
        self.data.qpos[self._qadr] = q
        mujoco.mj_forward(self.model, self.data)

    def step(self, u: np.ndarray, n: int = 1) -> None:
        self.data.ctrl[:] = u
        mujoco.mj_step(self.model, self.data, nstep=n)

    def q(self) -> np.ndarray:
        return self.data.qpos[self._qadr].copy()

    def qd(self) -> np.ndarray:
        return self.data.qvel[self._dadr].copy()

    def act_force(self) -> np.ndarray:
        return self.data.actuator_force.copy()

    def tip(self) -> np.ndarray:
        return self.data.site_xpos[self._tip].copy()

    def qpos_full(self) -> np.ndarray:
        return self.data.qpos.copy()


def joint_init(q0_cmd: np.ndarray, params: dict[str, float]) -> np.ndarray:
    p = nominal() | dict(params)
    return np.array([q0_cmd[0], q0_cmd[1], p["coupling"] * q0_cmd[1]])


def model_summary(params: dict[str, float]) -> dict:
    m = _compile(mjcf(nominal() | dict(params)))
    return {"nq": int(m.nq), "nv": int(m.nv), "nu": int(m.nu), "nbody": int(m.nbody),
            "body_mass": [float(x) for x in m.body_mass[1:]], "timestep": float(m.opt.timestep),
            "total_mass": float(m.body_mass.sum())}
