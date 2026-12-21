"""真机到位之前：硬件协议的替身，与真机的状态。"""
from __future__ import annotations

import numpy as np


def mock_rehearsal(controller_pkg: dict, *, steps: int = 200, faults: dict | None = None, seed: int = 0) -> dict:
    """协议演练：握手、能力发现、时间戳、单位/限幅、超时、中止、日志回收。只产生接口证据。"""
    faults = faults or {}
    rng = np.random.default_rng(seed)
    log = [{"t": 0.0, "dir": "→", "msg": "HELLO", "payload": {"controller": controller_pkg.get("controller_id")}},
           {"t": 0.001, "dir": "←", "msg": "CAPS", "payload": {"actuators": ["mcp", "pip"], "rate_hz": 100,
                                                               "units": "rad", "limits": {"mcp": [-0.3, 1.55],
                                                                                          "pip": [0.0, 1.7]}}}]
    checks = []
    rate_ok = abs(float(controller_pkg.get("rate_hz", 0)) - 100.0) < 1e-9
    checks.append({"check": "rate_hz", "ok": rate_ok, "got": controller_pkg.get("rate_hz")})
    units_ok = controller_pkg.get("action", {}).get("units") == "rad"
    checks.append({"check": "units", "ok": units_ok, "got": controller_pkg.get("action", {}).get("units")})
    status = "completed"
    last_ts = float("-inf")   # 首帧之前没有时间戳：不能用 0，否则首帧的正常抖动会被误判为回退
    for k in range(steps):
        ts = 0.01 * k + abs(float(rng.normal(0, 0.0003)))  # 时钟抖动只会推迟到达，不会早于名义时刻
        if faults.get("timestamp_disorder_at") == k:
            ts = last_ts - 0.005
        if ts < last_ts:
            checks.append({"check": "timestamp_monotonic", "ok": False, "at_step": k})
        last_ts = max(ts, last_ts)
        if faults.get("timeout_at") == k:
            log.append({"t": ts, "dir": "!", "msg": "TIMEOUT", "payload": {"step": k}})
            status = "aborted_timeout"
            break
        if faults.get("abort_at") == k:
            log.append({"t": ts, "dir": "→", "msg": "ABORT", "payload": {"step": k}})
            status = "aborted_by_operator"
            break
        if k % 50 == 0:
            log.append({"t": ts, "dir": "←", "msg": "ACK", "payload": {"step": k}})
    log.append({"t": (last_ts if last_ts > float("-inf") else 0.0) + 0.01, "dir": "←", "msg": "LOG_FLUSH",
                "payload": {"entries": len(log)}})
    ok = all(c["ok"] for c in checks) and status == "completed"
    return {"evidence_kind": "mock", "status": status, "interface_ok": ok, "checks": checks, "log": log,
            "note": "Mock 结果只证明协议链路；不得计入技能成功率"}


def real_status() -> dict:
    return {"target_id": "real/cyberhand", "status": "unavailable",
            "reason": "真机预计 2027 年 1 月到位；需现场负责人完成标定、限位、急停与日志协议后授权接入"}
