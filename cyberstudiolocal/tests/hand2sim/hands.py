"""测试用的机器人手：一份 MJCF 与说明，够走完登记、重定向、评测的全程。"""
from __future__ import annotations

import json
from pathlib import Path

FINGERS = ("thumb", "index", "middle", "ring")
HUMAN_FINGERS = (*FINGERS, "little")
SIDE = {"thumb": .05, "index": .03, "middle": 0, "ring": -.03, "little": -.055}
PARTS = ("proximal", "middle", "distal")


def mjcf(fingers=FINGERS, *, turn="1 0 0 0", bend=1, left=False, arm=False, head="", driven=True) -> str:
    """手心朝 +x、手指朝 +z、食指在 +y 一侧，再整个按 turn 转。每根手指三个关节，正向弯向手心（bend=-1 弯向手背，就不像右手了）。
    关节轴不过刚体的原点，好试出 URDF 转得对不对。left：左手，就是右手照 x = 0 的镜像。arm：下面接一段会动的手臂，手腕两个关节。"""
    body, x = "", -1 if left else 1
    for f in fingers:
        inner = f'<site name="{f}_tip" pos="0 0 .03"/>'
        for k in reversed(PARTS):
            at = f"0 {SIDE[f]} {.03 if f == 'thumb' else .09}" if k == "proximal" else "0 0 .04"
            inner = (f'<body name="{f}_{k}" pos="{at}" euler="0 0 {.09 * x if k == "middle" else 0}">'
                     f'<joint name="{f}_{k}_j" axis="0 {bend * x} 0" pos="{.001 * x} 0 .002" range="-.2 1.5" damping=".05" armature=".001"/>'
                     f'<geom type="capsule" fromto="0 0 .005 0 0 .03" size=".006" mass=".01"/>{inner}</body>')
        body += inner
    acts = "".join(f'<position joint="{f}_{k}_j" kp="2" ctrlrange="-.2 1.5"/>' for f in fingers for k in PARTS) if driven else ""
    wrist, before, after, sensor = "", "", "", ""
    if arm:
        wrist = '<joint name="wrist_b" axis="0 1 0" range="-1 1"/>'
        before = '<body name="arm"><freejoint/><geom size=".02" mass=".1"/><body name="forearm" pos="0 0 .1"><joint name="wrist_a" axis="1 0 0" range="-1 1"/><geom size=".02" mass=".1"/>'
        after = "</body></body>"
        acts += "".join(f'<position joint="wrist_{k}" kp="2" ctrlrange="-1 1"/>' for k in "ab")
        sensor = '<sensor><jointpos joint="wrist_a"/></sensor>'
    return (f'<mujoco><compiler angle="radian"/><worldbody>{before}<body name="palm" quat="{turn}">{wrist}{head}<geom type="box" size=".01 .04 .04" pos="0 0 .04" mass=".2"/>'
            f'{body}</body>{after}</worldbody><actuator>{acts}</actuator>{sensor}</mujoco>')


def note(fingers=FINGERS, **more) -> dict:
    return {"title": "玩具手", "mjcf": "hand.xml", "wrist": {"body": "palm"}, "source": "测试", "license": "无",
            "fingers": {f: {"tip": f"{f}_tip", "knuckles": [f"{f}_{k}" for k in PARTS]} for f in fingers}} | more


def write_hand(where: Path, fingers=FINGERS, doc: dict | None = None, **how) -> Path:
    """写出 MJCF 与说明，返回所在的文件夹。"""
    where = where / f"hand{len(list(where.iterdir()))}"
    where.mkdir()
    (where / "hand.xml").write_text(mjcf(fingers, **how))
    (where / "robot.json").write_text(json.dumps(doc or note(fingers), ensure_ascii=False))
    return where
