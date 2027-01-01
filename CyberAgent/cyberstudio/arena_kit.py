"""Self-contained, scored-start-free practice kit for any eligible library object."""
from __future__ import annotations

import io
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from . import free_kit, grasp_arena as arena
from .attributes import library
from .free_grasp import binary, save

README = """# CyberPhysics · 抓取挑战

让 Wuji Hand 2.2 左手从桌上拿起物体，持稳 1 秒。把此目录交给自己的 Coding Agent，
或在已有 Python 环境按 requirements.txt 安装依赖。运行 python practice.py 查看样例的实际表现。
请把解法写在 policy.py 中。回到网页，打开「代码」，导入这一个 .py 文件进行评分。

## 交给我的 Agent

读取 practice.py 和 policy.py，针对本次选中的物体，编写并试验一个更可靠、更短的 plan(obs)。
请自己决定抓法。试试不同摩擦、位置和质量，用实际结果检查改动。可以在 experiments 脚本
中自由开发，参赛时只提交 policy.py。练习情况记录在本地。不要修改评测规则。

## Submission

The entire UTF-8 file counts, including comments, data and whitespace. Maximum 32 KiB.
Define plan(obs) in one Python file. Use arithmetic, ordinary Python loops and functions, math
and basic NumPy array operations. See allowed.json for the math surface of the official runner.
No files, network, custom packages, object identifiers, trial labels or test-time simulator access.
The fixed runner and NumPy are not counted. Training may use other methods.

One nominal observation per object, including size_mm (width, length, height), local bounds_mm,
mass_g, cross sections in surface, initial controls q0, joint limits minimum and maximum, nominal
origin_world and wrist_base_world in metres. Return a finite 200 by 26 array or list. The same
4 s sequence runs for all conditions on that object. Every 20 ms output 3 wrist translations in
metres, 3 XYZ rotations and 20 finger angles in radians. Do not exceed 1.1 m/s translation,
8.5 rad/s rotation and 13 rad/s for each finger. The hand and object use MuJoCo dynamics.

The last second requires continuous hand contact, clearance from the table, rise of at least 96 mm,
relative slip under 10 mm and final relative velocity below 20 mm/s. Final turns of at most 30 degrees
are reported separately. Standard score is holds in 20 trials. The separate mass test has 20 more.
The coverage test runs this same program on all objects, four trials per object, at least three
holds to clear an object. Practice calls and editing do not change a ranked result.

For a new attempt, copy policy.py, edit and run practice.py. Use Simulator(slug) for another model.
Only execute scripts you trust. The local practice loop is for development, the website recomputes scores.
CyberStudio, by CyberOrigin. https://github.com/CyberOrigin2077/CyberStudio
Subset of the library with collision models only. See LICENSE, LICENSE-DATA, NOTICE and LICENSE.Wuji.
"""

PRACTICE = '''"""Practice a local policy. These are development conditions only."""
import hashlib
import json
import os
from pathlib import Path
import time
import numpy as np

from lab.arena_sim import ArenaSim, objects
from lab.attributes.spec import SEARCH_STARTS_MM, PAD_FRICTION

DIR = Path(__file__).resolve().parent
OBJECT = json.loads((DIR / "task.json").read_bytes())["object"]
GRID = [(mu,pos) for mu in PAD_FRICTION for pos in SEARCH_STARTS_MM[:2]]


class Simulator(ArenaSim):
    def __init__(self, slug=OBJECT):
        super().__init__(slug)
        self.slug = slug

    def trial(self, q, mu, offset, mass=1.):
        q = self.validate(np.asarray(q).tolist())
        row, motion = super().trial(q, mu, offset, mass)
        record = dict(row, object=self.slug, mass=mass,
                      action=hashlib.sha256(q.astype("<f8").tobytes()).hexdigest(), timestamp=time.time())
        with (DIR / "practice.jsonl").open("a") as stream:
            stream.write(json.dumps(record, allow_nan=False)+"\\n")
        return row, motion


def checkpoint(note, note_en):
    """Publish an important design change, reading your current policy.py."""
    source = (DIR / "policy.py").read_text()
    i = 1 + max([int(f.stem[-2:]) for f in DIR.glob("step-??.json")] or [0])
    if i > 30:
        return
    tmp = DIR / ".step"
    tmp.write_text(json.dumps(dict(source=source, note=note, note_en=note_en), ensure_ascii=False))
    os.replace(tmp, DIR / ("step-%02d.json" % i))


def test(plan, slug=OBJECT):
    sim = Simulator(slug)
    q = sim.validate(np.asarray(plan(sim.observe())).tolist())
    results = []
    for mu,xy in GRID:
        row, _ = sim.trial(q,mu,xy)
        results.append(row["held"])
        print(mu,xy,row["stage"],row["min_hold_mm"],"mm",row["turn_deg"],"deg")
    print("Held",sum(results),"/",len(results), "Program bytes", (DIR/"policy.py").stat().st_size)
    return results


if __name__=="__main__":
    from policy import plan
    test(plan)
'''


def collision_zip(slug):
    """The judge loads the embedded MJCF only. Omit unrelated art, video, and project files."""
    out=io.BytesIO()
    with ZipFile(library.ITEMS[slug]["archive"]) as z, ZipFile(out,"w",ZIP_DEFLATED) as dst:
        name,=[n for n in z.namelist() if n.count("/")==1 and n.endswith(".xml")]
        dst.writestr("model/model.xml",library.read_member(z,name,8_000_000))
    return out.getvalue()


def files(slug,parent=None,all_objects=True,starter=True):
    from .arena_runner import _NUMERIC, _METHODS, _BUILTINS
    arena.check_slug(slug)
    data=free_kit.files()
    for key in ("edition.json","replay_policy.py","lab/"+free_kit.ASSETS+"entries/objects/ladle.zip"):
        data.pop(key,None)
    data["README.md"]=README.encode()
    data["practice.py"]=PRACTICE.encode()
    data["task.json"]=binary(dict(object=slug,hand="wuji22-left",mode="sim"))
    data["allowed.json"]=binary(dict(numpy=sorted(_NUMERIC),attributes=sorted(_METHODS),builtins=sorted(_BUILTINS)))
    data["lab/arena_sim.py"]=(arena.PACKAGE/"arena_sim.py").read_bytes()
    if parent is not None:
        data["policy.py"]=parent["source"].encode()
    elif starter:
        data["policy.py"]=(arena.PACKAGE/"arena_baseline.py").read_bytes()
    roster=list(arena.roster()) if all_objects else [slug]
    data["lab/web/assets/attributes/library-grasps.json"]=binary(dict(objects=[dict(slug=s) for s in roster]))
    registry=[]
    groups={}
    for s in roster:
        item=arena.roster()[s]
        cat=item["category"]
        name=item["asset_id"]
        registry.append(dict(source=cat,id=name,slug=s,name=item["name"],name_zh=item["name_zh"]))
        groups.setdefault(cat,[]).append(dict(id=name,mass_kg=item["mass_g"]/1000))
        data["lab/"+free_kit.ASSETS+cat+"/objects/"+name+".zip"]=collision_zip(s)
    data["lab/"+free_kit.ASSETS+"registry.json"]=binary(registry)
    for cat,rows in groups.items():
        data["lab/"+free_kit.ASSETS+cat+"/manifest.json"]=binary(dict(objects=rows))
    return data


def kit(slug):
    path=arena.root()/"kits"/(arena.check_slug(slug)+"-practice.zip")
    save(path,free_kit.archive(files(slug)))
    return path
