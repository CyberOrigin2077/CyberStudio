"""Offline practice bundle. No previous entries, scored starts, or server code."""
from __future__ import annotations

import io
import json
import zipfile
from importlib import metadata
from pathlib import Path

from . import free_grasp as game

PACKAGE = Path(__file__).resolve().parent
ASSETS = "web/assets/physics/live/"
LEVEL = "play/levels/pinch/"

PRACTICE = '''"""Offline practice API. Call checkpoint() for a design change and finish() for your choice."""
import hashlib
import json
import os
from pathlib import Path
import time

import numpy as np
from lab.free_sim import Simulator as OriginalSimulator, Invalid
from lab.attributes.spec import PAD_FRICTION, SEARCH_STARTS_MM

HERE = Path(__file__).resolve().parent
EDITION = json.loads((HERE / "edition.json").read_text())
STARTS = SEARCH_STARTS_MM
GRID = [(mu, xy) for mu in PAD_FRICTION for xy in STARTS[:2]]


class Simulator(OriginalSimulator):
    def trial(self, targets, mu, offset):
        q = self.validate(np.asarray(targets).tolist())
        result, path = super().trial(q, mu, offset)
        trace = dict(result, action=hashlib.sha256(q.astype("<f8").tobytes()).hexdigest(),
                     timestamp=time.time())
        with (HERE / "practice.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(trace, allow_nan=False) + "\\n")
        return result, path


def _record(q, note, note_en):
    doc = dict(EDITION, targets=np.asarray(q, dtype=float).tolist())
    return dict(policy=doc, note=note, note_en=note_en)


def _write(name, data):
    tmp = HERE / ("." + name)
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",",":")))
    os.replace(tmp, HERE / name)


def checkpoint(q, note, note_en):
    """Publish one milestone for replay. Notes are short Chinese and English descriptions."""
    index = 1 + max([int(p.stem[5:]) for p in HERE.glob("step-??.json")] or [0])
    if index <= 98:  # one additional replay slot is reserved for the final selection
        _write("step-%02d.json" % index, _record(q, note, note_en))


def finish(q, note, note_en):
    """Select the current best. Calling again supersedes the earlier selection."""
    doc = _record(q, note, note_en)
    _write("policy.json", doc["policy"])
    _write("selected.json", doc)


if __name__ == "__main__":
    sim = Simulator()
    print(json.dumps(sim.info(), indent=2))
'''

README = """# 水勺自由抓取 · Wuji Hand 2.2

用你的 Coding Agent 打开这个目录，让它设计抓取程序，反复练习，最后生成 policy.json。
在「水勺自由抓取 → 导入策略」中选择这个文件，再点「正式评测」。复测一致即可提交本机榜。

## 直接交给自己的 Agent

> 读取本目录的 README.md 和 practice.py。请写 Python 控制 Wuji 左手拿起水勺，
> 用 practice.Simulator 在不同摩擦和起点练习，观察失败并自行改进。
> 保存每次重要改动，最后用 finish 导出一条通用的 policy.json。保留可重跑的程序和实验结果。

用 python replay_policy.py 可复测选定的动作。加上 milestones/r1-1.json 等路径可复测某一轮。
复测用练习起点，正式成绩由 CyberStudio 评出。

## Practice anywhere

Install the versions in requirements.txt in your Python environment. Run python practice.py for the
joint order, ranges, initial commands and object geometry. The goal is to lift a ladle from a table,
keeping it airborne and stable in your hand for the final second. Use your own Python, numerical
methods, offline learning or any planning algorithm. No fixed phases, grasp types or pose parameters
are required. Submit one open-loop array for all conditions. The judge accepts numeric targets only.

    from practice import Simulator, GRID, STARTS, PAD_FRICTION, checkpoint, finish
    sim = Simulator()
    print(sim.info())
    q = sim.validate(targets.tolist())  # your 200 x 26 numpy array
    for mu, offset in GRID:
        result, poses = sim.trial(q, mu, offset)
        print(result)
    checkpoint(q, "这一轮做了什么", "What changed this round")
    finish(q, "最终抓法", "Final grip")

The first 6 columns are wrist translations in metres relative to the base, then XYZ wrist angles
in radians. The remaining 20 are finger joints in radians. Each row lasts 20 ms. The initial pose,
speed limits, scoring and MuJoCo contact logic are in lab/free_sim.py. Simulator.pose is an optional
IK helper. It is not part of validation. sim.s.m and sim.s.d expose the local practice model and
state. sim.trial returns a metrics dict and a 25 Hz state history. Use practice.Simulator for traces.
Use STARTS in mm and PAD_FRICTION for practice. GRID gives eight common comparison cases. The ranked
test uses five separate starts at each of four frictions, one point per stable hold, ties share rank.
Open-loop means no inputs during that test. Keep Python sources in this directory for reproduction.

During the last second keep the object at least 96 mm above its starting height, continuously touching
the hand and clear of the table. Relative drift must be below 10 mm and final relative speed below
20 mm/s. End rotation within 30 degrees is reported separately. Avoid intersections and unstable motion.

CyberStudio, by CyberOrigin (https://github.com/CyberOrigin2077/CyberStudio).
Practice subset with only the ladle task, official starts removed. Wuji Hand license in lab/play/levels/pinch.
"""


REPLAY = '''"""Replay a frozen trajectory on the practice grid without running any competitor code."""
import json
import sys
from pathlib import Path

from lab.free_sim import Simulator
from lab.attributes.spec import SEARCH_STARTS_MM, PAD_FRICTION

def main():
    root = Path(__file__).resolve().parent
    data = json.loads((Path(sys.argv[1]) if len(sys.argv)>1 else root/"policy.json").read_bytes())
    policy = data.get("policy",data)
    spec = json.loads((root/"edition.json").read_bytes())
    if {k: v for k,v in policy.items() if k!="targets"} != spec:
        raise ValueError("Use policy.json from this edition")
    sim = Simulator()
    q = sim.validate(policy["targets"])
    scores = []
    for friction in PAD_FRICTION:
        for start in SEARCH_STARTS_MM[:2]:
            result, _ = sim.trial(q,friction,start)
            print(f"{friction:.1f} {start}  {result['stage']}  {result['min_hold_mm']} mm  {result['turn_deg']} deg")
            scores.append(result["held"])
    print(f"Practice holds {sum(scores)}/{len(scores)}")

if __name__=="__main__":
    main()
'''


def requirements():
    versions = game.deps()
    try:
        versions["scipy"] = metadata.version("scipy")
    except metadata.PackageNotFoundError:
        pass
    return "".join(f"{k}=={versions[k]}\n" for k in ("numpy","mujoco","scipy") if k in versions).encode()


def files():
    data = {"lab/__init__.py": b"", "lab/attributes/__init__.py": b"", "lab/play/__init__.py": b"",
            "practice.py": PRACTICE.encode(), "replay_policy.py": REPLAY.encode(), "README.md": README.encode(),
            "edition.json": game.binary(dict(schema=game.SCHEMA,version=game.version(),hand="wuji22-left",object="ladle")),
            "requirements.txt": requirements()}
    for name in ("free_sim.py", "paths.py", "attributes/grasp.py", "attributes/shapes.py", "attributes/scene.py",
                 "attributes/catalog.py", "attributes/library.py", "play/level.py", LEVEL+"model.xml", LEVEL+"LICENSE.Wuji",
                 ASSETS+"data/key.mj.json", ASSETS+"data/key.poses.json", ASSETS+"entries/objects/ladle.zip"):
        data["lab/"+name] = (PACKAGE/name).read_bytes()
    spec = (PACKAGE/"attributes/spec.py").read_text()
    data["lab/attributes/spec.py"] = "".join(line for line in spec.splitlines(True)
        if not line.startswith("SCORE_STARTS_MM")).encode()
    data["lab/"+LEVEL+"level.json"] = game.binary({"schema":"cyberstudio.level/v1","id":"pinch","model":{"file":"model.xml"}})
    for suffix in ("registry.json","entries/manifest.json"):
        key = ASSETS+suffix
        obj = json.loads((PACKAGE/key).read_bytes())
        if isinstance(obj,list):
            obj = [row for row in obj if row["slug"]=="ladle"]
        else:
            obj = {"objects":[row for row in obj["objects"] if row["id"]=="ladle"]}
        data["lab/"+key] = game.binary(obj)
    for file in ("LICENSE","LICENSE-DATA","NOTICE"):
        path = PACKAGE.parents[1]/file
        if path.is_file():
            data[file] = path.read_bytes()
    return data


def archive(data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for name, content in data.items():
            z.writestr(name,content)
    return buf.getvalue()
