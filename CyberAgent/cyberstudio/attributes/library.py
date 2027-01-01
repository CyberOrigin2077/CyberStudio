"""The Objects gallery and the grasp evaluator share one identity per asset.

Only an independent rigid body is eligible. No scene scripts or viewer code
are imported. Render meshes are attached only to a separate display model.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

from ..paths import WEB_ROOT

LIVE = WEB_ROOT / "assets/physics/live"
GROUPS = ("library", "entries", "kitchen")
IDENTIFIER = re.compile(r"[a-zA-Z0-9_-]{1,64}")
PROTOCOL = "wuji-2.2-left-pick-v1"
REASONS = {
    "soft": ("软体物体需要单独的形变测试。", "This object needs a deformable-body test."),
    "multi": ("多个部件需要关节或装配约束。", "This assembly needs joint or attachment constraints."),
    "scene": ("只有整段场景，尚未拆出独立刚体。", "Only a scene archive is available. A single body is required."),
    "missing": ("缺少可用的独立模型包。", "The standalone model package is missing."),
    "invalid": ("模型的碰撞、惯量或坐标信息不完整。", "Collision, inertia or coordinate data could not be verified."),
    "rest": ("物体无法在桌面稳定放置。", "The object did not settle on the table."),
    "grasp": ("现有手型和开合范围内没有可行的抓法。", "No feasible grasp fits the current hand and opening."),
    "physics": ("需要本机的 MuJoCo 和 NumPy。", "Install local MuJoCo and NumPy."),
}


def entries(root=LIVE):
    original = json.loads((root / "registry.json").read_text())
    groups = {}
    # Newly delivered manifests need no per-object code in the UI, runner or MCP.
    seen = {(r["source"],r["id"]) for r in original}
    for source in GROUPS:
        folder = root/source
        try:
            items = json.loads((folder/"manifest.json").read_text())["objects"]
        except (OSError, ValueError, KeyError):
            continue
        for item in items:
            name = item.get("id")
            if not isinstance(name,str) or not IDENTIFIER.fullmatch(name):
                continue
            key = source, name
            groups[key] = item
            if key not in seen:
                seen.add(key)
                label = item.get("name") or item.get("label") or name
                original.append(dict(id=name,source=source,slug=source+"-"+name.replace("_","-"),
                                     name=label,name_zh=item.get("name_zh",label)))
    table = {}
    for row in original:
        source, name, slug = row["source"], row["id"], row["slug"]
        meta = groups.get((source,name))
        if not meta or not IDENTIFIER.fullmatch(slug) or slug in table:
            continue
        archive = root/source/"objects"/(name+".zip")
        error = ""
        if name in ("eggplant","bread") or meta.get("deformable"):
            error = "soft"
        elif len(meta.get("body_ids",[]))>1:
            error = "multi"
        elif not archive.is_file() or not zipfile.is_zipfile(archive):
            error = "missing"
        elif source == "library":
            with zipfile.ZipFile(archive) as z:
                if not any(f.count("/")==1 and f.endswith(".xml") for f in z.namelist()):
                    error = "scene"
        fallback = meta.get("shell_mass_kg") or meta.get("mass_kg")
        mass = meta.get("mass_kg") if source=="kitchen" else fallback
        table[slug] = dict(slug=slug, name=row["name"],name_zh=row.get("name_zh",row["name"]),
                           category=source,asset_id=name,model=slug, scenes=meta.get("scenes",[]),
                           thumb=f"/assets/physics/live/{source}/thumbs/{name}.webp",
                           mass_g=round(mass*1000,3) if isinstance(mass,(int,float)) else None,
                           archive=archive, issue=error)
    return table


ITEMS=entries()


def public(item, issue=None):
    kind = item["issue"] if issue is None else issue
    zh, en = REASONS.get(kind, ("",""))
    return dict({k:v for k,v in item.items() if k not in ("archive","issue")},
                available=not kind, reason=zh, reason_en=en, reason_code=kind)


def key(slug):
    return "PETBottle" if slug=="pet-bottle" else "".join(s[:1].upper()+s[1:] for s in slug.replace('_','-').split('-'))


def _numbers(el,k,n,default=""):
    seq = list(map(float,el.get(k,default).split()))
    if len(seq)!=n or not all(math.isfinite(x) for x in seq):
        raise ValueError("Invalid "+k)
    return seq


def read_member(z, name, limit=24_000_000):
    info=z.getinfo(name)
    if info.file_size>limit or ".." in name.split("/") or name.startswith("/"):
        raise ValueError("Invalid archive member")
    return z.read(info)


@lru_cache(maxsize=64)
def package(slug):
    import numpy as np
    from . import scene as ss
    item=ITEMS[slug]
    if item["issue"]:
        raise ValueError("Object requires a standalone rigid body")
    with zipfile.ZipFile(item["archive"]) as z:
        xml, = [n for n in z.namelist() if n.endswith(".xml") and n.count("/")==1]
        root=ET.fromstring(read_member(z,xml,8_000_000))
    body,=root.findall("worldbody/body")
    if body.find("body") is not None or body.find("freejoint") is None:
        raise ValueError("Expected a single free body")
    compiler=root.find("compiler")
    if compiler is not None and compiler.get("angle","degree")=="degree":
        for g in body.iter("geom"):
            if "euler" in g.attrib:
                g.set("euler"," ".join(str(math.radians(a)) for a in _numbers(g,"euler",3)))
    geom = [g for g in body.findall("geom") if g.get("contype","1")!="0" and g.get("conaffinity","1")!="0"]
    if not geom or any(g.get("type") not in ("box","sphere","cylinder","capsule","mesh") for g in geom):
        raise ValueError("Unsupported collision shape")
    phys=body.find("inertial")
    if phys is None:
        raise ValueError("Missing inertial frame")
    mass,=_numbers(phys,"mass",1)
    inertia=_numbers(phys,"diaginertia",3)
    if mass<=0 or min(inertia)<=0:
        raise ValueError("Invalid inertia or mass")
    used={g.get("mesh") for g in geom if g.get("mesh")}
    models=[m for m in root.findall("asset/mesh") if m.get("name") in used]
    if len(models)!=len(used) or any("file" in m.attrib for m in models):
        raise ValueError("Missing embedded collision mesh")
    floor=root.find("worldbody/geom")
    if floor is None:
        raise ValueError("Missing support")
    q=ss.mat_quat(ss._Y_UP_TO_Z_UP@ss.quat_mat(np.asarray(_numbers(body,"quat",4,"1 0 0 0"))))
    obj=dict(id=slug,scene=item["category"],body=body.get("name"),mass=mass,com=_numbers(phys,"pos",3),
             quat=_numbers(phys,"quat",4,"1 0 0 0"),inertia=inertia,
             friction=geom[0].get("friction"),floor=floor.get("friction","0.4 0.001 0.0001"),
             geom="".join(ET.tostring(g,encoding="unicode") for g in geom),
             meshes=[ET.tostring(m,encoding="unicode") for m in models],scene_quat=q,library=True)
    for g in geom:
        if _numbers(g,"friction",3)[0]<0:
            raise ValueError("Missing contact friction")
    return obj, root, xml.split("/",1)[0]+"/"


@lru_cache(maxsize=45)
def digest(slug):
    h=hashlib.sha256()
    with ITEMS[slug]["archive"].open("rb") as f:
        for data in iter(lambda:f.read(1024*1024),b""):
            h.update(data)
    return h.hexdigest()


def render_xml(slug, xml):
    """Attach only the noncontact geometry in the original rigid body frame."""
    from copy import deepcopy
    _,source,prefix = package(slug)
    root=ET.fromstring(xml)
    obj=root.find("worldbody/body[@name='object']")
    assets=root.find("asset")
    for g in obj.findall("geom"):
        g.set("rgba","0 0 0 0")
    visible=[g for g in source.findall("worldbody/body/geom") if g.get("contype")=="0" and g.get("conaffinity")=="0"]
    if not visible:
        raise ValueError("No visual meshes in archive")
    vfs={}
    with zipfile.ZipFile(ITEMS[slug]["archive"]) as z:
        for node in source.findall('asset/*'):
            if node.tag=="material" and node.get('name') in {g.get('material') for g in visible}:
                assets.append(deepcopy(node))
            if node.tag=="mesh" and node.get('name') in {g.get('mesh') for g in visible}:
                name=node.get("file")
                if name:
                    vfs[name]=read_member(z,prefix+name)
                assets.append(deepcopy(node))
    obj.extend(deepcopy(visible))
    return root,vfs
