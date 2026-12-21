"""Deploy 环境机制：预热/EMA、执行与观测延迟、历史帧、目标状态机、掉落判定时序、扰动字段。"""
from __future__ import annotations

import numpy as np
import pytest

mujoco = pytest.importorskip("mujoco")

from sim2sim import rot  # noqa: E402
from sim2sim.deploy.env import DeployEnv, run_episode  # noqa: E402
from sim2sim.deploy.model import apply_perturbation, load_model  # noqa: E402
from sim2sim.deploy.policy import NumpyPolicy  # noqa: E402


def _init(env, *, cube_pos=None, cube_quat=None):
    qpos = np.array(env.m.qpos0, dtype=np.float64)
    qpos[0:2] = env.default_q
    if cube_pos is not None:
        qpos[2:5] = cube_pos
    if cube_quat is not None:
        qpos[5:9] = cube_quat
    return {"qpos": qpos, "qvel": np.zeros(env.m.nv), "mocap_pos": [0.0, 0.0, 0.5], "mocap_quat": [1.0, 0, 0, 0]}


def test_warmup_then_ema(toy):
    path, prof = toy
    env = DeployEnv(path, prof)
    env.reset(_init(env), goals=np.array([[1.0, 0, 0, 0]]))
    a = np.ones(2)
    raw = np.clip(env.default_q + 0.5, env.lo, env.hi)
    targets = []
    for _ in range(5):
        env.step(a)
        targets.append(env.target.copy())
    for k in range(3):   # 预热 3 步保持默认姿态
        np.testing.assert_allclose(targets[k], env.default_q)
    np.testing.assert_allclose(targets[3], 0.3 * raw + 0.7 * env.default_q)
    np.testing.assert_allclose(targets[4], 0.3 * raw + 0.7 * targets[3])


def test_action_delay_shifts_ctrl(toy):
    path, prof = toy
    env = DeployEnv(path, prof, act_delay=2)
    env.reset(_init(env), goals=np.array([[1.0, 0, 0, 0]]))
    tg, uc = [], []
    for _ in range(7):
        _, info = env.step(np.full(2, 0.8))
        tg.append(env.target.copy())
        uc.append(info["ctrl"])
    np.testing.assert_allclose(uc[0], env.default_q)
    np.testing.assert_allclose(uc[1], env.default_q)
    for k in range(2, 7):
        np.testing.assert_allclose(uc[k], tg[k - 2])


def test_history_fill_and_newest_frame(toy):
    path, prof = toy
    env = DeployEnv(path, prof)
    o0 = env.reset(_init(env), goals=np.array([[1.0, 0, 0, 0]]))
    assert o0.shape == (45,)
    q_block = o0[0:6]
    np.testing.assert_allclose(q_block[0:2], q_block[2:4])
    np.testing.assert_allclose(q_block[2:4], q_block[4:6])
    a_block = o0[-6:]
    assert np.all(a_block == 0)
    o1, _ = env.step(np.full(2, 0.5))
    o2, _ = env.step(np.full(2, -0.5))
    # 动作历史项是上一步的原始动作（a_{t-1}）：第 2 步观测里最新一帧应为第 1 步动作
    np.testing.assert_allclose(o2[-2:], [0.5, 0.5])
    np.testing.assert_allclose(o2[-4:-2], [0.0, 0.0])


def test_observation_delay_only_affects_sensor_terms(toy):
    path, prof = toy
    e0 = DeployEnv(path, prof)
    e2 = DeployEnv(path, prof, obs_delay=2)
    init = _init(e0)
    goals = np.array([[1.0, 0, 0, 0]])
    e0.reset(init, goals=goals)
    e2.reset(init, goals=goals)
    seq = [np.array([0.9, -0.9]), np.array([0.5, 0.2]), np.array([-0.7, 0.4]), np.array([0.1, 0.1]), np.array([0.3, -0.3])]
    obs0, obs2 = [], []
    for a in seq:
        obs0.append(e0.step(a)[0])
        obs2.append(e2.step(a)[0])
    # 两个环境动力学相同（延迟只在观测侧），第 k 步延迟观测的关节角项 = 第 k-2 步未延迟观测的关节角项
    for k in range(2, len(seq)):
        np.testing.assert_allclose(obs2[k][4:6], obs0[k - 2][4:6], atol=1e-6)
    np.testing.assert_allclose(obs2[-1][-2:], obs0[-1][-2:])  # 动作历史不延迟


def test_command_state_machine_success_and_switch(toy):
    path, prof = toy
    env = DeployEnv(path, prof)
    env.reset(_init(env), goals=np.array([[1.0, 0, 0, 0], [0.0, 1.0, 0, 0]]))
    assert env.ori_error() < 0.05      # 方块初始姿态即第一个目标
    env.goal = env.d.xquat[env.cube].copy()
    seen = []
    for _ in range(8):
        env.step(np.zeros(2))
        env.goal = env.d.xquat[env.cube].copy() if env.reach == 0 else env.goal
        seen.append((env.hold, env.reach, env.in_window, env.window_timer, env.switched))
    assert any(s[1] == 1 for s in seen)                    # 保持 2 步后达成一次
    assert any(s[4] for s in seen)                         # 窗口满 3 步后切换目标
    assert env.goal_ptr == 2 and np.allclose(env.goal, [0.0, 1.0, 0, 0])


def test_drop_uses_previous_cage_counter(toy):
    path, prof = toy
    env = DeployEnv(path, prof)
    env.reset(_init(env, cube_pos=[0.5, 0.0, 0.6]), goals=np.array([[1.0, 0, 0, 0]]))
    reasons, counters = [], []
    for _ in range(6):
        _, info = env.step(np.zeros(2))
        reasons.append(info["reason"])
        counters.append(env.cage)
        if info["done"]:
            break
    assert counters[:3] == [1.0, 2.0, 3.0]
    assert reasons[:3] == [None, None, None]   # 第 3 步计数到 3，但判定读的是上一步的 2
    assert reasons[3] == "drop"


def test_perturbation_fields(toy):
    path, prof = toy
    m0 = load_model(path)
    m = load_model(path)
    applied = apply_perturbation(m, prof, {"friction": 0.5, "kp": 2.0, "kd": 3.0, "object_mass": 1.5})
    assert applied["friction"]["n"] == 1 and m.geom_friction[0, 0] == pytest.approx(0.35)
    np.testing.assert_allclose(m.actuator_gainprm[:, 0], 2.0 * m0.actuator_gainprm[:, 0])
    np.testing.assert_allclose(m.actuator_biasprm[:, 1], 2.0 * m0.actuator_biasprm[:, 1])
    np.testing.assert_allclose(m.actuator_biasprm[:, 2], 3.0 * m0.actuator_biasprm[:, 2])
    b = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "object/cube")
    assert m.body_mass[b] == pytest.approx(1.5 * m0.body_mass[b])
    with pytest.raises(ValueError):
        apply_perturbation(m, prof, {"gravity": 2.0})


def test_run_episode_with_numpy_policy_and_ctrl_replay(toy):
    path, prof = toy
    rng = np.random.default_rng(0)
    params = {"mean": np.zeros(45, np.float32), "denom": np.ones(45, np.float32),
              "weights": [rng.normal(size=(8, 45)).astype(np.float32) * 0.1, rng.normal(size=(2, 8)).astype(np.float32)],
              "biases": [np.zeros(8, np.float32), np.zeros(2, np.float32)]}
    env = DeployEnv(path, prof)
    init = _init(env)
    r = run_episode(env, NumpyPolicy(params), init=init, goals=np.array([[1.0, 0, 0, 0]]), max_steps=10)
    assert r["arrays"]["qpos"].shape == (11, 9) and r["arrays"]["action"].shape == (10, 2)
    replay = run_episode(env, None, init=init, goals=np.array([[1.0, 0, 0, 0]]), ctrls=r["arrays"]["ctrl"])
    np.testing.assert_allclose(replay["arrays"]["qpos"], r["arrays"]["qpos"], atol=1e-12)


def test_quat_from_matrix_roundtrip():
    rng = np.random.default_rng(3)
    q = rot.random_quat_uniform(rng, 200)
    q2 = rot.quat_from_matrix(rot.matrix_from_quat(q))
    assert np.allclose(np.abs(np.sum(q * q2, axis=1)), 1.0, atol=1e-9)
    r = rot.matrix_from_quat(q)
    assert np.allclose(np.einsum("nij,nkj->nik", r, r), np.eye(3), atol=1e-9)
    v = rng.normal(size=(200, 3))
    assert np.allclose(rot.quat_apply(q, v), np.einsum("nij,nj->ni", r, v), atol=1e-9)
    assert np.allclose(rot.quat_apply_inverse(q, rot.quat_apply(q, v)), v, atol=1e-9)
    ang = rot.quat_error_magnitude(q[:-1], q[1:])
    assert np.allclose(ang, rot.quat_error_magnitude(q[1:], q[:-1]))
    assert np.all((ang >= 0) & (ang <= np.pi + 1e-12))
    np.testing.assert_allclose(rot.rot6d_last_rows(q), r.reshape(-1, 9)[:, 3:])


def test_instability_is_reported_not_silently_reset(toy, tmp_path):
    """MuJoCo 发散时会自动重置状态并只留警告；Deploy 必须把它报成 unstable，而不是继续跑被重置的状态。"""
    path, prof = toy
    xml = path.read_text().replace('integrator="implicitfast"', 'integrator="Euler"')
    xml = xml.replace('<default><joint armature="0.001" damping="0.01"/></default>', "")
    xml = xml.replace('kp="2" kv="0.05"', 'kp="500" kv="0"')
    bad = tmp_path / "unstable.xml"
    bad.write_text(xml)
    env = DeployEnv(bad, prof)
    qpos = np.array(env.m.qpos0)
    qpos[0:2] = [0.8, -0.8]
    env.reset({"qpos": qpos, "qvel": np.zeros(env.m.nv), "mocap_pos": [0, 0, 0.5], "mocap_quat": [1, 0, 0, 0]},
              goals=np.array([[1.0, 0, 0, 0]]))
    env.warmup = 0
    reason = None
    for _ in range(50):
        _, info = env.step(np.array([-1.0, 1.0]))
        if info["done"]:
            reason = info["reason"]
            break
    assert reason == "unstable"


def test_mass_perturbation_matches_recompiled_model(toy, tmp_path):
    """改质量后派生常数必须重算：与“直接按新质量编译”的模型一致（上游 DR 用 RecomputeLevel.set_const）。"""
    path, prof = toy
    m = load_model(path)
    apply_perturbation(m, prof, {"object_mass": 0.4})
    ref_xml = path.read_text().replace('mass="0.05"', 'mass="0.02"')
    ref_path = tmp_path / "ref.xml"
    ref_path.write_text(ref_xml)
    ref = load_model(ref_path)
    b = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "object/cube")
    assert m.body_mass[b] == pytest.approx(ref.body_mass[b])
    np.testing.assert_allclose(m.body_inertia[b], ref.body_inertia[b], rtol=1e-9)
    np.testing.assert_allclose(m.body_invweight0[b], ref.body_invweight0[b], rtol=1e-6)
    np.testing.assert_allclose(m.dof_invweight0, ref.dof_invweight0, rtol=1e-6)
    np.testing.assert_allclose(m.body_subtreemass, ref.body_subtreemass, rtol=1e-9)
