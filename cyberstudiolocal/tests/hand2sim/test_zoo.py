"""登记一只机器人手：从厂家的 MJCF 与一份说明，到能和别的手互换的模型包。"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
import pytest

from cyberstudio import providers
from cyberstudio.agent.tools import call_tool
from hand2sim import provider as P
from hand2sim import zoo
from hand2sim.hand import Hand

from tests.unit.test_install import check_package_data

from .hands import FINGERS, HUMAN_FINGERS, mjcf, note, write_hand


def _hand(tmp_path, folder) -> Hand:
    doc, base = zoo.read(folder)
    data, info, notes = zoo.build(doc, base, "toy")
    assert notes == [] and data == zoo.build(doc, base, "toy")[0], "内容相同，字节就相同"
    bundle = tmp_path / f"{folder.name}.zip"
    bundle.write_bytes(data)
    return Hand(bundle)


def _turn(v, angle):
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def _urdf_tip(urdf, q: dict, link: str) -> np.ndarray:
    """按 URDF 算一个连杆在根坐标系里的位置。"""
    joints = {j.find("child").get("link"): j for j in ET.parse(urdf).getroot().iter("joint")}
    num = lambda e, key: np.array([float(x) for x in e.get(key).split()])  # noqa: E731
    at = np.zeros(3)
    while link in joints:
        j = joints[link]
        if j.get("type") == "revolute":
            at = _turn(num(j.find("axis"), "xyz"), q[j.get("name")]) @ at
        r, p, y = num(j.find("origin"), "rpy")
        at = _turn((0, 0, 1), y) @ _turn((0, 1, 0), p) @ _turn((1, 0, 0), r) @ at + num(j.find("origin"), "xyz")
        link = j.find("parent").get("link")
    return at


@pytest.mark.parametrize("fingers", [FINGERS, HUMAN_FINGERS])
def test_the_same_hand_however_it_is_mounted(tmp_path, fingers):
    """厂家的模型朝哪边摆都行：手腕坐标系按手指算出来，指尖的位置一样；从 MJCF 转出来的 URDF，算出来的指尖和 MuJoCo 一致。"""
    q = np.random.default_rng(0).uniform(-.2, 1.5, (20, 3 * len(fingers)))
    seen = []
    for turn in ("1 0 0 0", "0.5 -0.5 0.5 0.5", "0.2 0.9 -0.1 0.4"):
        hand = _hand(tmp_path, write_hand(tmp_path, fingers, turn=turn))
        assert hand.fingers == list(fingers) and hand.info["hand_length"] == pytest.approx(.2, abs=1e-3)
        tips = hand.fingertips(q)
        for k in (0, 7):
            angles = dict(zip(hand.urdf_joints, q[k]))
            for f, want in zip(hand.fingers, tips[k]):
                assert np.allclose(_urdf_tip(hand.urdf, angles, f"tip_{f}"), want, atol=1e-9), (turn, f)
        seen.append(tips)
    assert np.allclose(seen[0], seen[1], atol=1e-6) and np.allclose(seen[0], seen[2], atol=1e-6)
    straight = hand.fingertips(np.zeros((1, 3 * len(fingers))))[0]
    assert straight[2][2] > .19 and straight[1][1] > .02 > abs(straight[2][1]), "手指朝 +Z，食指在 +Y 一侧"


def test_what_is_wrong_is_said_plainly(tmp_path):
    """写错了、模型用不了：说清楚是哪里、有哪些可选的，照着就能改。"""
    def why(doc=None, **how):
        with pytest.raises(zoo.Unfit) as e:
            zoo.build(*zoo.read(write_hand(tmp_path, doc=doc, **how)), "toy")
        return str(e.value)
    wrong = note()
    wrong["fingers"]["index"]["tip"] = "index_end"
    assert "index_end" in why(wrong) and "index_tip" in why(wrong)
    wrong = note()
    wrong["fingers"]["ring"]["knuckles"][0] = "没有"
    assert "ring_proximal" in why(wrong)
    assert "手腕刚体" in why(note(wrist="palm"))
    assert "pinky" in why(note(fingers=note()["fingers"] | {"pinky": note()["fingers"]["ring"]}))
    assert "缺 license" in why({k: v for k, v in note().items() if k != "license"})
    assert "没有这个 MJCF" in why(note(mjcf="nope.xml"))
    assert "位置驱动器" in why(driven=False)
    assert "滑块" in why(head='<body><joint name="滑块" type="slide" range="0 1"/><geom size=".01"/></body>')
    assert "左手" in why(bend=-1) and "左手" in why(note(hand="left")), "左右写错了"
    assert "right 或 left" in why(note(hand="左"))
    with pytest.raises(zoo.Unfit, match="robot.json"):
        zoo.read(tmp_path / "空的")


def test_a_left_hand_is_the_mirror_image_of_a_right_one(tmp_path):
    """左手写明 hand 就能登记：指尖的位置是右手的左右镜像。相机都对着手心、手指朝上，右手的拇指在画面右边，左手的在左边。"""
    q = np.random.default_rng(0).uniform(-.2, 1.5, (20, 15))
    right = _hand(tmp_path, write_hand(tmp_path, HUMAN_FINGERS))
    left = _hand(tmp_path, write_hand(tmp_path, HUMAN_FINGERS, note(HUMAN_FINGERS, hand="left"), left=True))
    assert (right.side, left.side) == ("right", "left") and left.info["hand_length"] == right.info["hand_length"]
    assert np.allclose(left.fingertips(q), right.fingertips(q) * (-1, 1, 1), atol=1e-9)
    for hand, thumb in ((right, 1), (left, -1)):
        d = mujoco.MjData(hand.model)
        mujoco.mj_forward(hand.model, d)
        cam, turn, origin, frame = d.cam("palm").xpos, d.cam("palm").xmat.reshape(3, 3), d.site("wrist").xpos, d.site("wrist").xmat.reshape(3, 3)
        straight, bent = (origin + hand.fingertips(np.full((1, 15), a))[0] @ frame.T for a in (0, .8))
        seen = (np.array([straight, bent]) - cam) @ turn                   # 相机看到的：x 向右，y 向上，-z 是看的方向
        assert (seen[..., 2] < 0).all() and (seen[1, 1:, 2] > seen[0, 1:, 2]).all(), "手心朝着相机：手指一弯就更近"
        assert (seen[0, :, 1] > ((origin - cam) @ turn)[1]).all() and (seen[0, 0, 0] - seen[0, 2, 0]) * thumb > 0


def test_joints_above_the_wrist_are_held_still(tmp_path):
    """手腕、手臂的关节固定住，不算进手里：指尖怎么动和没有手臂的一样；手掌与指根之间原来不算碰撞的，固定之后也不算。"""
    q = np.random.default_rng(0).uniform(-.2, 1.5, (5, 12))
    knob = '<geom size=".01" pos="0 0 .095" mass=".01"/>'                  # 手掌上的一块，插进中指根里
    assert any("palm" in n for n in zoo.build(*zoo.read(write_hand(tmp_path, head=knob)), "toy")[2]), "手掌本来就固定的，厂家的模型里就算碰撞"
    data, info, notes = zoo.build(*zoo.read(write_hand(tmp_path, head=knob, arm=True)), "toy")
    assert notes == ["手腕以上的关节固定在零位，不参与：wrist_a、wrist_b"]
    (tmp_path / "arm.zip").write_bytes(data)
    armed, plain = Hand(tmp_path / "arm.zip"), _hand(tmp_path, write_hand(tmp_path))
    assert armed.joints == plain.joints and armed.model.nu == armed.model.nq == 12
    assert np.allclose(armed.fingertips(q), plain.fingertips(q), atol=1e-9)
    _, info, notes = zoo.build(*zoo.read(write_hand(tmp_path, doc=note(wrist={"body": "forearm"}), arm=True)), "toy")
    assert "wrist_b 一动，所有手指都跟着动" in notes[1], "手腕写成了前臂：手腕的关节会被拿去凑指尖的位置"


def test_files_the_model_needs_come_along(tmp_path):
    """MJCF 引用的文件一起装进包，相对位置照原样；少了哪个说得出名字。"""
    vendor = tmp_path / "vendor"
    (vendor / "xml").mkdir(parents=True)
    (vendor / "parts").mkdir()
    palm = mjcf().replace("<mujoco>", '<mujoco><compiler meshdir="../parts"/><include file="parts.xml"/>').replace(
        '<geom type="box"', '<geom type="mesh" mesh="m" contype="0" conaffinity="0"/><geom type="box"')
    (vendor / "xml/hand.xml").write_text(palm)
    (vendor / "xml/parts.xml").write_text('<mujoco><asset><mesh name="m" file="m.obj"/></asset></mujoco>')
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "robot.json").write_text(json.dumps(note(mjcf=str(vendor / "xml/hand.xml"))))
    with pytest.raises(zoo.Unfit, match="m.obj"):
        zoo.build(*zoo.read(mine), "toy")
    (vendor / "parts/m.obj").write_text("v 0 0 0\nv .01 0 0\nv 0 .01 0\nv 0 0 .01\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n")
    hand = _hand(tmp_path, mine)
    assert set(hand.info["files"]) == {"model/xml/hand.xml", "model/xml/parts.xml", "model/parts/m.obj"}


def test_hands_that_rub_at_rest_are_pointed_out(tmp_path):
    folder = write_hand(tmp_path, head='<body name="bump" pos="0 0 .11"><geom size=".01" mass=".01"/></body>')
    _, _, notes = zoo.build(*zoo.read(folder), "toy")
    assert "bump 与 middle_proximal" in notes[0] and "middle_proximal_j" in notes[1], "穿进去了，也因此站不直"


def test_register_through_the_tool(env, tmp_path):
    """代理自己把一只手登记进来：得到引用与一张图，能力说明里随即看得到；再登记是新版本；平台的那只顶不掉。"""
    plat, me = env.svc("platform"), env.svc()
    providers.setup(plat, "hand2sim")
    folder = write_hand(tmp_path)
    call = lambda **a: call_tool(me, "asset_register", {"kind": "RobotModel", "path": str(folder), "name": "toy"} | a,  # noqa: E731
                              redact_paths=False)
    got = call()["result"]
    assert got["ref"] == "ref:shared/robot/toy" and got["version"] == 1 and got["summary"]["fingers"] == list(FINGERS)
    assert "picture" not in got or open(got["picture"], "rb").read(4) == b"\x89PNG"
    seen = me.capability("r2s/motion-retargeting")["providers"][0]["inputs"]["robot"]["available"]["refs"]
    assert "shared/robot/toy" in {r["ref"] for r in seen}
    assert call()["result"]["artifact_id"] == got["artifact_id"], "没变就不再登记一份"
    (folder / "robot.json").write_text(json.dumps(note(title="改过的")))
    assert call()["result"]["version"] == 2
    art = me.artifact(got["artifact_id"])
    assert art["provenance"]["principal"].startswith("researcher") and art["sources"] == [], "登记进来的模型没有执行过"
    plat.put_public_asset("shared/robot/shared-one", "RobotModel", P.ASSETS["RobotModel"]["read"](folder, "shared-one"))
    hands = {x["name"]: x for k in me.library() if k["kind"] == "RobotModel" for x in k["items"]}       # 面板的资产库
    assert hands["toy"]["version"] == 2 and hands["toy"]["by"].startswith("researcher") and not hands["toy"]["shared"]
    assert hands["shared-one"]["shared"] and hands["shared-one"]["license"] == "无" and hands["shared-one"]["runs"] == 0
    for bad in ({"name": "shared-one"}, {"name": "../x"}, {"kind": "EvaluationReport"}, {"path": str(tmp_path / "没有")}):
        out = call(**bad)
        assert not out["ok"] and out["error"]["type"] == "invalid", bad
    assert "RobotModel" in call(kind="别的")["error"]["message"], "能登记什么，说得出来"


def test_everything_it_needs_is_packaged():
    check_package_data("hand2sim", ["capabilities", "skills", "robots"])
