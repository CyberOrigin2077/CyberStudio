"""稳定 ID、规范化 JSON 与内容摘要。"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import secrets
from typing import Any

import numpy as np


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """时间可排序的随机 ID，例如 run-20261206-153012-7f3a2c。"""
    now = _dt.datetime.now(_dt.timezone.utc)
    return f"{prefix}-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


def _default(o: Any):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if hasattr(o, "model_dump"):
        return o.model_dump(mode="json")
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    raise TypeError(f"不可序列化类型 {type(o)!r}")


def _sanitize(o: Any):
    """NaN/Inf 不是合法 JSON，统一转为 None，避免摘要因平台差异而变化。"""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_sanitize(v) for v in o]
    if isinstance(o, np.ndarray):
        return _sanitize(o.tolist())
    if isinstance(o, (np.floating,)):
        return _sanitize(float(o))
    if hasattr(o, "model_dump"):
        return _sanitize(o.model_dump(mode="json"))
    return o


def canon_json(obj: Any) -> str:
    return json.dumps(_sanitize(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_default)


def pretty_json(obj: Any) -> str:
    return json.dumps(_sanitize(obj), indent=2, ensure_ascii=False, default=_default, sort_keys=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(obj: Any) -> str:
    return sha256_bytes(canon_json(obj).encode())


def short(h: str, n: int = 12) -> str:
    return h[:n]
