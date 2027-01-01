"""Portable spectator replay. The submitted program is a download, never executable content."""
from __future__ import annotations

import base64
import hashlib
import json
import math
from pathlib import Path
import re

from . import grasp_arena as arena
from .arena_share_template import TEMPLATE
from .paths import WEB_ROOT

ASSETS = WEB_ROOT / "assets"
PACKAGE = Path(__file__).resolve().parent
CLIP = 101 * 33 * 4


def _b64(content):
    return base64.b64encode(content).decode("ascii")


def _json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _rig():
    # Only send the Wuji meshes. The source buffer also has unrelated demonstrations.
    twin = ASSETS / "scribe/scribe-twin"
    robot = json.loads(twin.with_suffix(".json").read_bytes())["robot"]
    raw = twin.with_suffix(".bin").read_bytes()
    parts = bytearray()
    for mesh in robot["meshes"]:
        for key in ("positions", "indices", "normals"):
            d = mesh[key]
            size = math.prod(d["shape"]) * {"<u2": 2, "i1": 1}[d["type"]]
            start = d["offset"]
            if len(parts) % 2:
                parts.append(0)
            d["offset"] = len(parts)
            parts.extend(raw[start:start+size])
    return {key: robot[key] for key in ("model", "model_sha256", "bodies", "meshes")}, bytes(parts)


def _resources(item):
    category, slug = item["category"], item["asset_id"]
    if category not in ("library", "entries", "kitchen") or not re.fullmatch("[A-Za-z0-9_-]+",slug):
        raise ValueError("Invalid library model")
    prefix = f"physics/live/{category}/"
    model = prefix + "models/" + slug + ".glb"
    manifest = prefix + "manifest.json"
    row = next(obj for obj in json.loads((ASSETS / manifest).read_bytes())["objects"] if obj["id"] == slug)
    transform = dict(id=slug, source_local_to_glb=row["source_local_to_glb"])
    robot, meshes = _rig()
    return {
        "attributes/matrix-view-hand.json": _b64((ASSETS/"attributes/matrix-view-hand.json").read_bytes()),
        "scribe/scribe-twin.json": _b64(_json({"robot": robot})),
        "scribe/scribe-twin.bin": _b64(meshes),
        manifest: _b64(_json({"objects": [transform]})),
        model: _b64((ASSETS/model).read_bytes()),
    }


def _modules():
    replay = (ASSETS/"grasp-replay.js").read_text()
    # Relative URLs and fetches cannot resolve from a file:// or blob: module.
    replay = replay.replace("const asset = path => new URL(path, import.meta.url).href", "const asset = () => ''")
    replay = replay.replace("const response = await fetch(asset(path), { signal })",
                            "const response = new Response(globalThis.clipAsset(path))")
    paths = ("salon/three.js", "salon/utils/BufferGeometryUtils.js", "salon/GLTFLoader.js",
             "salon/RoomEnvironment.js", "grasp-software.js")
    return {**{name: _b64((ASSETS/name).read_bytes()) for name in paths},
            "grasp-replay.js": _b64(replay.encode())}


def _licenses():
    root = PACKAGE.parents[1]
    files = [ASSETS/"salon/THREE-LICENSE.txt", PACKAGE/"play/levels/pinch/LICENSE.Wuji",
             root/"NOTICE",root/"LICENSE",root/"LICENSE-DATA"]
    return "\n\n".join(p.name + "\n" + p.read_text() for p in files if p.is_file())


def build(row, trial=1, robust=False, lang="zh", target=None) -> bytes:
    """Make an offline single-file replay of one one-based trial from a saved submission."""
    multi = target is not None
    arena.require(type(trial) is int and type(robust) is bool and lang in ("zh", "en")
                  and not (multi and robust) and 1 <= trial <= (len(arena.TRANSFER) if multi else 20),
                  "请先选择一次有回放的试抓。", "Select a recorded trial first.")
    slug = arena.check_slug(target if multi else row["object"])
    item = arena.roster()[slug]
    result = arena.coverage_result(row,slug) if multi else row
    trials = result.get("robust_trials" if robust else "trials")
    arena.require(result.get("object")==slug and isinstance(trials,list) and trial<=len(trials)
                  and (not multi or len(trials)==len(arena.TRANSFER)),
                  "请先选择一次有回放的试抓。", "Select a recorded trial first.")
    path = arena.coverage_motion(row,slug) if multi else arena.motion(slug,row["id"],robust)
    frames = path.read_bytes()[(trial-1)*CLIP:trial*CLIP]
    arena.require(len(frames)==CLIP)
    record = trials[trial-1]
    entry = {name: row.get(name) for name in ("name","source","kind")}
    entry.update(base=result["base"], axis=result["axis"])
    if multi:
        entry["transfer"] = dict(held=sum(bool(t["held"]) for t in trials), trials=len(trials))
    else:
        entry.update(score=row.get("score"), robust=row.get("robust"))
    entry.update(coverage={k: row["coverage"][k] for k in ("objects","cleared")} if row.get("coverage") else None,
                 obj={k:item[k] for k in ("slug","category","asset_id","name","name_zh")},
                 test=record, number=trial, stress=robust, clip=_b64(frames), notices=_licenses())
    html = TEMPLATE
    script = html.split("<script>")[1].split("</script>")[0].encode()
    # Only trusted local engine modules enter blob: script URLs. Submitted text
    # is encoded separately and only displayed via textContent or saved as .py.
    return (html.replace("@SCRIPT_HASH@",_b64(hashlib.sha256(script).digest()))
            .replace("@LANG@",lang).replace("@RECORD@",_b64(_json(entry)))
            .replace("@MODULES@",_json(_modules()).decode())
            .replace("@ASSETS@",_json(_resources(item)).decode())).encode()
