"""统一产物包协议 Sim2SimBundle.v1：任何机器（本机 CPU / Linux GPU 工作站）跑出的实验都写成同一种目录，
再由 ``cyber sim2sim import`` 导入 CyberAgent（内容寻址、血缘、资源账本）。

目录结构::

    <run_dir>/
      manifest.json          实验、版本血缘、配置、各组（arm）与回合索引、资源消耗、证据类型
      profile.json           环境画像（Source 导出）
      episodes/<arm>/ep_00000.npz   逐步数组（状态 T+1 行，动作 T 行）
      summary.json           确定性分析结果（analysis.* 计算，可重算）

纯 numpy + 标准库；两个虚拟环境都能导入。
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import platform
import socket
import time
from pathlib import Path

import numpy as np

SCHEMA = "Sim2SimBundle.v1"
_PKG = Path(__file__).resolve().parent


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


PRESENTATION = {"integrate.py", "render.py", "labdata.py", "report.py", "case_s2s.py",   # 只做展示、导入与报告，
                "provider.py"}                                                            # 以及能力登记，不影响实验结果


def code_digest() -> str:
    """sim2sim 包里实验相关 .py 的摘要（路径 + 内容），写入每个产物包，作为“实验代码版本”。

    与 cyberstudio 的规则一致，只做展示与导入的模块（PRESENTATION）不计入，改面板不会让实验结果的版本号变化。"""
    h = hashlib.sha256()
    for p in sorted(_PKG.rglob("*.py")):
        if "__pycache__" in p.parts or p.name in PRESENTATION:
            continue
        h.update(str(p.relative_to(_PKG)).encode())
        h.update(b"\0")
        h.update(p.read_bytes())
    return h.hexdigest()


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_ISSUED: set[str] = set()


def new_run_id(experiment: str, root: str | Path | None = None) -> str:
    """时间戳（秒）+ 进程号；同一进程同一秒内再要 id、或目标目录里已有同名产物包时加序号，避免覆盖。"""
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = f"s2s-{experiment.lower()}-{stamp}-{os.getpid() % 10000:04d}"
    rid, k = base, 1
    while rid in _ISSUED or (root is not None and (Path(root) / rid).exists()):
        k += 1
        rid = f"{base}-{k}"
    _ISSUED.add(rid)
    return rid


class BundleWriter:
    def __init__(self, root: str | Path, *, experiment: str, title: str, question: str, config: dict,
                 lineage: dict, run_id: str | None = None):
        self.run_id = run_id or new_run_id(experiment, root)
        self.dir = Path(root) / self.run_id
        if run_id and (self.dir / "manifest.json").exists():
            raise FileExistsError(f"产物包 {run_id} 已存在，不覆盖")
        (self.dir / "episodes").mkdir(parents=True, exist_ok=True)
        self.t0 = time.time()
        self.cpu0 = time.process_time()
        self.manifest = {
            "schema_version": SCHEMA, "run_id": self.run_id, "experiment": experiment, "title": title,
            "question": question, "created_at": now_iso(), "finished_at": None, "status": "running",
            "evidence_kind": "sim", "subject": {"robot": "Wuji Hand 2（公开参考手，非 CyberHand）",
                                               "task": "hand2-reorient（方块翻转）"},
            "host": {"hostname_hash": sha256_bytes(socket.gethostname().encode())[:12],
                     "platform": platform.platform(), "python": platform.python_version()},
            "config": config, "lineage": {**lineage, "sim2sim_code": code_digest()},
            "arms": [], "episodes": [], "resources": {}, "notes": [],
        }
        self._flush()

    def add_arm(self, arm_id: str, **info) -> None:
        self.manifest["arms"].append({"arm": arm_id, **info})
        (self.dir / "episodes" / arm_id).mkdir(parents=True, exist_ok=True)
        self._flush()

    def add_episode(self, arm_id: str, index: int, arrays: dict, meta: dict) -> str:
        rel = f"episodes/{arm_id}/ep_{index:05d}.npz"
        np.savez_compressed(self.dir / rel, **arrays)
        row = {"arm": arm_id, "episode": index, "file": rel, **{k: v for k, v in meta.items()
                                                                if isinstance(v, (int, float, str, bool, list)) or v is None}}
        self.manifest["episodes"].append(row)
        return rel

    def put_json(self, name: str, obj) -> str:
        (self.dir / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=_json_default))
        return name

    def note(self, text: str) -> None:
        self.manifest["notes"].append(text)

    def finish(self, *, status: str = "succeeded", resources: dict | None = None) -> Path:
        self.manifest["finished_at"] = now_iso()
        self.manifest["status"] = status
        res = {"wall_s": round(time.time() - self.t0, 2), "cpu_s": round(time.process_time() - self.cpu0, 2)}
        res.update(resources or {})
        self.manifest["resources"] = res
        files = {}
        for p in sorted(self.dir.rglob("*")):
            if p.is_file() and p.name != "manifest.json":
                files[str(p.relative_to(self.dir))] = {"sha256": sha256_file(p), "bytes": p.stat().st_size}
        self.manifest["files"] = files
        self._flush()
        return self.dir

    def _flush(self) -> None:
        (self.dir / "manifest.json").write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2,
                                                           default=_json_default))


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o))


class Bundle:
    """只读访问一个产物包。"""

    def __init__(self, path: str | Path):
        self.dir = Path(path)
        self.manifest = json.loads((self.dir / "manifest.json").read_text())
        if self.manifest.get("schema_version") != SCHEMA:
            raise ValueError(f"不是 {SCHEMA} 产物包：{path}")

    @property
    def run_id(self) -> str:
        return self.manifest["run_id"]

    def profile(self) -> dict | None:
        p = self.dir / "profile.json"
        return json.loads(p.read_text()) if p.exists() else None

    def json(self, name: str):
        p = self.dir / name
        return json.loads(p.read_text()) if p.exists() else None

    def episodes(self, arm: str | None = None) -> list[dict]:
        return [e for e in self.manifest["episodes"] if arm is None or e["arm"] == arm]

    def arrays(self, row: dict) -> dict:
        with np.load(self.dir / row["file"]) as z:
            return {k: z[k] for k in z.files}

    def verify(self) -> list[str]:
        """按 manifest 记录的摘要逐文件核对，返回问题列表（空表示完整）。"""
        problems = []
        for rel, info in (self.manifest.get("files") or {}).items():
            p = self.dir / rel
            if not p.exists():
                problems.append(f"缺文件 {rel}")
            elif sha256_file(p) != info["sha256"]:
                problems.append(f"摘要不符 {rel}")
        return problems
