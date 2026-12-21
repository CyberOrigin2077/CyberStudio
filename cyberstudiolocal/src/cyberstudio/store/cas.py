"""内容寻址资产存储：临时文件 → fsync → 校验摘要 → 原子重命名。

NPZ 使用固定时间戳写出，保证相同数组得到相同字节与摘要（缓存键依赖内容摘要）。
"""
from __future__ import annotations

import hashlib
import io
import os
import secrets
import zipfile
from pathlib import Path

import numpy as np


def npz_bytes(arrays: dict[str, np.ndarray]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(arrays):
            arr = np.ascontiguousarray(np.asarray(arrays[name]))
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            inner = io.BytesIO()
            np.lib.format.write_array(inner, arr, allow_pickle=False)
            zf.writestr(info, inner.getvalue())
    return buf.getvalue()


def npz_load(data: bytes) -> dict[str, np.ndarray]:
    with np.load(io.BytesIO(data), allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


class CAS:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.tmp = self.root.parent / "tmp"
        self.root.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)

    def path_for(self, sha: str) -> Path:
        return self.root / sha[:2] / sha

    @staticmethod
    def uri_for(sha: str) -> str:
        return f"cas://sha256/{sha}"

    def put(self, data: bytes) -> tuple[str, int, str]:
        sha = hashlib.sha256(data).hexdigest()
        final = self.path_for(sha)
        if final.exists() and final.stat().st_size == len(data):
            return sha, len(data), self.uri_for(sha)
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.tmp / f"{sha[:16]}.{secrets.token_hex(4)}.part"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # 写后复核：防止磁盘或并发写入导致的内容不一致
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha:
            tmp.unlink(missing_ok=True)
            raise IOError(f"写入校验失败 {sha}")
        os.replace(tmp, final)
        return sha, len(data), self.uri_for(sha)

    def get(self, sha: str) -> bytes:
        return self.path_for(sha).read_bytes()

    def verify(self, sha: str, size: int | None = None) -> tuple[bool, str]:
        p = self.path_for(sha)
        if not p.exists():
            return False, "文件缺失"
        data = p.read_bytes()
        if size is not None and len(data) != size:
            return False, f"大小不符 {len(data)} != {size}"
        if hashlib.sha256(data).hexdigest() != sha:
            return False, "摘要不符"
        return True, "ok"
