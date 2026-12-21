"""用户能登记的三类资产：策略回放、Studio 样例包、样例包里的一个任务。都打成内容确定的 zip（文件按名字排序、时间戳固定），
同样的内容重复登记得到同一个产物。原始材料只读，不改。

- ManipulationReplay：一个回放目录（states.npz、ref_*.npz、scene/、meta.json、agent.yaml、env.yaml、timeline.csv…）。
  场景里引用了别的机器上的绝对路径的网格（例如 /home/…/meshes/box2_0.obj）时，可以给一个导入说明（JSON 文件）：
  {"replay_dir": "<回放目录>", "mesh_dirs": ["<找网格的目录>", …]}，按文件名在这些目录里找到同名网格，复制进包里并改成相对路径。
  只核对了文件名，内容与原机上的是否一致核对不了：这一条写进来历与提醒里。
- ScenePackage：一个 Studio 样例包（manifest.json、assets/scene.xml、reference/…）。不带 3DGS 背景与预览视频（大，检查用不上）。
- TaskDefinition：样例包里的 tasks/<任务>/task.json；连同它所在样例包的 manifest 摘要一起存，检查时要和同一个样例包一起用。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

EPOCH = (2026, 1, 1, 0, 0, 0)
SKIP = ("background/", "previews/", ".DS_Store", "__pycache__")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, files[name])
    return buf.getvalue()


def _collect(root: Path, skip=SKIP) -> dict[str, bytes]:
    out = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root).as_posix()
        if f.is_file() and not any(s in rel for s in skip):
            out[rel] = f.read_bytes()
    return out


def read_replay(path: Path, name: str) -> dict:
    spec, mesh_dirs = {}, []
    if path.is_file() and path.suffix == ".json":
        spec = json.loads(path.read_text())
        root = Path(spec["replay_dir"]).expanduser()
        mesh_dirs = [Path(x).expanduser() for x in spec.get("mesh_dirs", [])]
    else:
        root = path
    need = ("states.npz", "scene/scene.xml", "meta.json")
    if not root.is_dir() or any(not (root / x).exists() for x in need) or not list(root.glob("ref_*.npz")):
        raise ValueError(f"{root} 不像一个策略回放目录：要有 {'、'.join(need)} 和 ref_*.npz")
    files = _collect(root, skip=(".DS_Store", "__pycache__"))
    xml = files["scene/scene.xml"].decode()
    fixed, notes, missing = {}, [], []
    for absolute in sorted(set(re.findall(r'file="(/[^"]+)"', xml))):
        if Path(absolute).exists():
            data = Path(absolute).read_bytes()
        else:
            hit = next((d / Path(absolute).name for d in mesh_dirs if (d / Path(absolute).name).is_file()), None)
            if hit is None:
                missing.append(absolute)
                continue
            data = hit.read_bytes()
            fixed[absolute] = {"from": str(hit), "sha256": _sha(data)}
        rel = f"objects/{Path(absolute).name}"
        files[f"scene/assets/{rel}"] = data
        xml = xml.replace(f'file="{absolute}"', f'file="{rel}"')
    if missing:
        raise ValueError(f"场景引用了本机没有的网格：{'、'.join(Path(x).name for x in missing[:6])}。写一份导入说明 JSON："
                         '{"replay_dir": "<回放目录>", "mesh_dirs": ["<有这些网格的目录>"]}，登记那份 JSON')
    files["scene/scene.xml"] = xml.encode()
    if fixed:
        notes.append(f"补齐了 {len(fixed)} 个网格：按文件名在 {'、'.join(str(d) for d in mesh_dirs)} 里找到；内容与原机上的是否一致核对不了，只核对了文件名")
    meta = json.loads(files["meta.json"])
    notes.append("这是在平台外训练的检查点重新推理的一条回放（导入的外部结果）：平台复算误差与接触，不重新执行策略")
    return {"payload": _zip(files), "media_type": "application/zip", "evidence_kind": "sim", "notes": notes, "picture": None,
            "summary": {"title": f"{meta.get('task')} · {meta.get('iteration')} 轮", "task": meta.get("task"), "run": meta.get("run"),
                        "iteration": meta.get("iteration"), "frames": meta.get("frames"), "done": meta.get("done"),
                        "success": meta.get("success"), "peak_mm": meta.get("peak_mm")},
            "provenance": {"source": "external-replay", "dir": str(root), "computed_elsewhere": True,
                           "meshes_resolved": fixed, "files": {k: _sha(v) for k, v in sorted(files.items()) if not k.startswith("scene/assets/")}}}


def _package_root(path: Path) -> Path:
    for p in [path, *path.parents][:4]:
        if (p / "manifest.json").is_file() and (p / "assets").is_dir():
            return p
    raise ValueError(f"{path} 不在一个 Studio 样例包里（找不到 manifest.json 与 assets/）")


def read_package(path: Path, name: str) -> dict:
    root = _package_root(path)
    man = json.loads((root / "manifest.json").read_text())
    files = _collect(root)
    return {"payload": _zip(files), "media_type": "application/zip", "evidence_kind": "human", "picture": None,
            "notes": ["示范与物体轨迹是真人数据派生的（human）；机器人种子是运动学候选，没有在物理里执行过",
                      "不含 3DGS 背景与预览视频；预览里的物理样例来自既有分段实验，不能当成这个场景下策略的成功证明"],
            "summary": {"title": f"{man.get('scene_id')} · {man.get('robot')}", "scene_id": man.get("scene_id"), "robot": man.get("robot"),
                        "tasks": [t["id"] for t in man.get("tasks", [])], "files": len(files)},
            "provenance": {"source": "studio-package", "dir": str(root), "format_version": man.get("format_version"),
                           "files": {k: _sha(v) for k, v in sorted(files.items()) if k.startswith(("reference/", "tasks/", "manifest"))}}}


def read_task(path: Path, name: str) -> dict:
    f = path if path.is_file() else path / "task.json"
    task = json.loads(f.read_text())
    root = _package_root(f.parent)
    man = json.loads((root / "manifest.json").read_text())
    doc = {"schema_version": "TaskDefinition.v1", "task": task, "package": {"scene_id": man.get("scene_id"), "robot": man.get("robot"),
                                                                            "manifest_sha256": _sha((root / "manifest.json").read_bytes())}}
    return {"payload": json.dumps(doc, ensure_ascii=False, indent=1).encode(), "media_type": "application/json", "evidence_kind": "human",
            "picture": None, "notes": [f"已确认的回答：{task['confirmed_answer']}"] if task.get("confirmed_answer") else [],
            "summary": {"title": task.get("title"), "task": task.get("id"), "pass_events": task.get("pass_events"),
                        "forbidden": task.get("forbidden"), "confirmed_answer": task.get("confirmed_answer"),
                        "question_example": task.get("question_example")},
            "provenance": {"source": "studio-task", "file": str(f), "sha256": _sha(f.read_bytes())}}
