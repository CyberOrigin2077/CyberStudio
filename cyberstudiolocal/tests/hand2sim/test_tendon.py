"""绳驱：一圈对拉的绳，力学上和解析公式对得上；写进机器人手的模型包，参数写错了说得出来。"""
from __future__ import annotations

import json

import mujoco
import numpy as np
import pytest

from hand2sim import zoo
from hand2sim.adapters.tracking_eval import simulate
from hand2sim.hand import Hand

from .hands import FINGERS, PARTS, note, write_hand

JOINTS = [f"{f}_{k}_j" for f in FINGERS for k in PARTS]
NEAR, FAR = "index_proximal_j", "index_distal_j"
CABLE = {"pulley": .006, "stiffness": 3e4, "damping": 30, "pretension": 20, "max_tension": 133, "efficiency": 1.0}


def _hand(tmp_path, own=None, **all_joints) -> Hand:
    tendons = {"source": "测试", "all": CABLE | all_joints, "joints": {j: (own or {}).get(j, {}) for j in JOINTS}}
    data, info, notes = zoo.build(*zoo.read(write_hand(tmp_path, doc=note(tendons=tendons))), "toy")
    assert notes == []
    (tmp_path / "toy.zip").write_bytes(data)
    return Hand(tmp_path / "toy.zip")


def _settle(hand, goal: dict, push: dict | None = None, seconds=2.0, d=None):
    """电机匀速收放绳到 goal，关节上另加 push 的力矩，等它停稳。"""
    m = hand.plant
    m.opt.gravity[:] = 0
    d = d or mujoco.MjData(m)
    target = np.zeros(m.nq)
    for j, v in goal.items():
        target[m.joint(j).id] = v
    for j, v in (push or {}).items():
        d.qfrc_applied[m.joint(j).id] = v
    start, end, n = d.ctrl.copy(), hand.controls @ target, round(seconds / m.opt.timestep)
    for k in range(n):
        d.ctrl[:] = start + (end - start) * min(2 * k / n, 1)
        mujoco.mj_step(m, d)
    return d


def test_a_loop_of_cable_pulls_the_way_it_should(tmp_path):
    """电机收放绳，关节就转到那里。推它：两股都绷着，刚度是 2kr²；一股松了只剩一半；拉到顶就撑不住了。绳从来不推。"""
    hand, k, r = _hand(tmp_path), CABLE["stiffness"], CABLE["pulley"]
    i = hand.model.joint(NEAR).id
    strands = [hand.plant.actuator(f"{NEAR}{way}").id for way in "+-"]
    d = _settle(hand, {NEAR: .7})
    assert d.qpos[i] == pytest.approx(.7, abs=1e-4) and np.allclose(-d.actuator_force, CABLE["pretension"], atol=.01)
    for torque in (.05, .2):
        assert .7 - _settle(hand, {NEAR: .7}, {NEAR: -torque}).qpos[i] == pytest.approx(torque / (2 * k * r * r), rel=.01)
    d = _settle(hand, {NEAR: .7}, {NEAR: -.4})
    assert .7 - d.qpos[i] == pytest.approx((.4 / r - CABLE["pretension"]) / (k * r), rel=.01)
    assert -d.actuator_force[strands[0]] == pytest.approx(.4 / r, rel=.01) and d.actuator_force[strands[1]] == pytest.approx(0, abs=1e-9)
    d = _settle(hand, {NEAR: .7}, {NEAR: -133 * r * 1.1})
    assert d.qpos[i] < 0 and -d.actuator_force[strands[0]] == pytest.approx(133), "拉到顶了，一路被推到限位"


def test_friction_leaves_it_short_of_where_it_was_sent(tmp_path):
    """绳路有摩擦：从哪边过去就停在哪边，差的角度照摩擦算（停的时候还带着一点惯性，略小一些）；停住了不会慢慢爬到位。没有摩擦就没有这回事。"""
    short = 20 * (1 / .8 - .8) / (2 * 3e4 * .006)
    for efficiency, want in ((.8, short), (1.0, 0.0)):
        hand = _hand(tmp_path, efficiency=efficiency)
        i = hand.model.joint(NEAR).id
        d = _settle(hand, {NEAR: .5})
        up, d = d.qpos[i], _settle(hand, {NEAR: .5}, seconds=2, d=d)
        assert .5 - up == pytest.approx(want, rel=.2, abs=1e-3) and d.qpos[i] == pytest.approx(up, abs=want * .1 + 1e-5)
        _settle(hand, {NEAR: 1.0}, d=d)
        assert _settle(hand, {NEAR: .5}, d=d).qpos[i] - .5 == pytest.approx(want, rel=.2, abs=1e-3)


def test_a_cable_that_passes_another_joint_ties_the_two_together(tmp_path):
    """远端的绳绕过近端的关节：电机照算，两个关节都到位；近端被推动，远端跟着转，转多少看两处力臂之比。"""
    hand = _hand(tmp_path, {FAR: {"passes": {NEAR: .003}}})
    near, far = hand.model.joint(NEAR).id, hand.model.joint(FAR).id
    d = _settle(hand, {NEAR: .8, FAR: .6})
    assert d.qpos[[near, far]] == pytest.approx([.8, .6], abs=1e-3)
    d = _settle(hand, {NEAR: .8, FAR: .6}, {NEAR: -.1})
    assert d.qpos[near] < .77 and d.qpos[far] - .6 == pytest.approx((.8 - d.qpos[near]) * .003 / .006, rel=.02)


def test_without_friction_or_slack_it_is_the_servo_it_replaces(tmp_path):
    """没有摩擦、不松、拉不满：绳驱就等于刚度 2kr² 的位置驱动器，走同一段轨迹，逐步一样。"""
    servo = Hand(_bundle(tmp_path, write_hand(tmp_path)))                                   # 玩具手的 kp = 2
    cable = _hand(tmp_path, stiffness=2 / (2 * .006 ** 2), damping=0, pretension=500, max_tension=5000)
    assert cable.model.nu == servo.model.nu == 12 and cable.plant.nu == 24 and cable.plant.nq == cable.model.nq, "算指尖的模型不变，仿真的换成绳"
    assert servo.plant is servo.model and np.array_equal(servo.controls, np.eye(12))
    target = .5 + .4 * np.sin(np.linspace(0, 6, 100))[:, None] * np.linspace(.5, 1, 12)
    (a, _, none), (b, _, pull) = simulate(servo, target), simulate(cable, target)
    assert np.allclose(a, b, atol=1e-6) and none.shape == (100, 0) and pull.shape == (100, 24) and (pull > 0).all()


def test_tendons_that_came_with_the_model_are_not_ours(tmp_path):
    """厂家的模型自己带着腱与驱动器：不当成我们的绳，不去动它，也不算它的拉力。"""
    folder = write_hand(tmp_path)
    xml = (folder / "hand.xml").read_text().replace("</worldbody>", '</worldbody><tendon><fixed name="自带"><joint joint="index_proximal_j" coef="1"/></fixed></tendon>')
    (folder / "hand.xml").write_text(xml.replace("</actuator>", '<motor name="自带" tendon="自带"/></actuator>'))
    hand = Hand(_bundle(tmp_path, folder))
    assert hand.strands == [] and hand.plant.nu == 13 and not hand.controls[12].any()
    assert simulate(hand, np.zeros((5, 12)))[2].shape == (5, 0)


def _bundle(tmp_path, folder):
    (tmp_path / "plain.zip").write_bytes(zoo.build(*zoo.read(folder), "toy")[0])
    return tmp_path / "plain.zip"


def test_what_is_wrong_with_the_cables_is_said_plainly(tmp_path):
    good = {"source": "测试", "all": CABLE, "joints": {NEAR: {}}}

    def build(tendons, **how):
        folder = write_hand(tmp_path, doc=note(tendons=tendons), **how)
        return zoo.build(*zoo.read(folder), "toy")[1]["tendons"]

    def why(tendons, **how):
        with pytest.raises(ValueError) as e:
            build(tendons, **how)
        return str(e.value)
    assert build(good) == {"source": "测试", "joints": {NEAR: {k: float(v) for k, v in CABLE.items()}}}
    assert list(build(good | {"joints": {NEAR: {}, "wrist_a": {}, FAR: {"passes": {"wrist_b": .01}}}}, arm=True)["joints"]) == [NEAR, FAR], "固定住的手腕不用绳"
    assert "source" in why(good | {"source": ""}) and "关节" in why({"source": "x", "all": CABLE})
    assert "J99" in why(good | {"joints": {"J99": {}}}) and NEAR in why(good | {"joints": {"J99": {}}})
    assert "缺 efficiency" in why(good | {"all": {k: v for k, v in CABLE.items() if k != "efficiency"}})
    assert "efficiency" in why(good | {"joints": {NEAR: {"efficiency": 80}}}) and "pulley" in why(good | {"joints": {NEAR: {"pulley": 6}}}), "单位写错了"
    assert "spool" in why(good | {"joints": {NEAR: {"spool": 1}}}) and "passes" in why(good | {"joints": {NEAR: {"passes": {"没有": .1}}}})
    assert "没有这份绳的说明" in why("tendons.json")
    folder = write_hand(tmp_path, doc=note(tendons="tendons.json"))
    (folder / "tendons.json").write_text(json.dumps(good))
    assert zoo.build(*zoo.read(folder), "toy")[1]["tendons"]["source"] == "测试", "另写一份文件也行，相对 robot.json"
