"""同输入下两支响应的对齐与比较：分通道/分阶段残差、相位滞后、幅值比。"""
from __future__ import annotations

import numpy as np

CHANNELS = ("mcp", "pip", "dip")


def align(a: dict, b: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """把两条观测放到公共时间轴。时间基相同时直接对齐；否则线性插值到交集并记录说明。"""
    notes = []
    ta, tb = np.asarray(a["t"]), np.asarray(b["t"])
    qa, qb = np.asarray(a["q_obs"]), np.asarray(b["q_obs"])
    if ta.shape == tb.shape and np.allclose(ta, tb):
        return ta, qa, qb, notes
    t0, t1 = max(ta[0], tb[0]), min(ta[-1], tb[-1])
    dt = min(np.median(np.diff(ta)), np.median(np.diff(tb)))
    t = np.arange(t0, t1 + 1e-12, dt)
    qa2 = np.stack([np.interp(t, ta, qa[:, j]) for j in range(qa.shape[1])], 1)
    qb2 = np.stack([np.interp(t, tb, qb[:, j]) for j in range(qb.shape[1])], 1)
    notes.append(f"时间基不同，已插值到公共区间 [{t0:.3f}, {t1:.3f}] s，步长 {dt * 1e3:.1f} ms")
    return t, qa2, qb2, notes


def lag_seconds(x: np.ndarray, y: np.ndarray, dt: float, max_lag_s: float = 0.1) -> float | None:
    """y 相对 x 的滞后（正值表示 y 落后）。

    每个候选滞后在其重叠窗口内单独去均值、归一化（Pearson），再对峰值做抛物线插值。
    逐窗口归一化很关键：用全局均值/方差或直接求和，重叠长度随 |k| 变化会把宽峰系统性地拉向 0
    （平滑参考下 20–30 ms 的真实滞后会被低估约 5–12 ms）。原始信号比一阶差分对编码器噪声更稳健。
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) != len(y) or len(x) < 8 or np.std(x) < 1e-9 or np.std(y) < 1e-9:
        return None
    m = min(int(max_lag_s / dt), len(x) // 4)
    lags = np.arange(-m, m + 1)
    cc = np.empty(len(lags))
    for i, k in enumerate(lags):
        a = x[max(0, -k): len(x) - max(0, k)]
        b = y[max(0, k): len(y) - max(0, -k)]
        a = a - a.mean()
        b = b - b.mean()
        den = np.sqrt(np.dot(a, a) * np.dot(b, b))
        cc[i] = np.dot(a, b) / den if den > 1e-15 else -np.inf
    i = int(np.argmax(cc))
    shift = float(lags[i])
    if 0 < i < len(cc) - 1 and np.isfinite(cc[i - 1]) and np.isfinite(cc[i + 1]):
        den = cc[i - 1] - 2 * cc[i] + cc[i + 1]
        if abs(den) > 1e-15:
            shift += 0.5 * (cc[i - 1] - cc[i + 1]) / den
    return shift * dt


def response_compare(a: dict, b: dict, window_s: float = 0.5, labels=("source", "hidden")) -> dict:
    t, qa, qb, notes = align(a, b)
    dt = float(np.median(np.diff(t)))
    res = qb - qa
    out = {"labels": list(labels), "notes": notes, "n": int(len(t)), "dt": dt, "channels": {}}
    for j, ch in enumerate(CHANNELS[: qa.shape[1]]):
        r = res[:, j]
        sa, sb = np.std(qa[:, j]), np.std(qb[:, j])
        out["channels"][ch] = {
            "rmse": float(np.sqrt(np.mean(r ** 2))), "max_abs": float(np.max(np.abs(r))),
            "bias": float(np.mean(r)), "lag_s": lag_seconds(qa[:, j], qb[:, j], dt),
            "amplitude_ratio": float(sb / sa) if sa > 1e-9 else None,
        }
    edges = np.arange(t[0], t[-1] + window_s, window_s)
    phases = []
    for w0, w1 in zip(edges[:-1], edges[1:]):
        m = (t >= w0) & (t < w1)
        if m.sum() < 2:
            continue
        phases.append({"t0": float(w0), "t1": float(w1),
                       "rmse": {ch: float(np.sqrt(np.mean(res[m, j] ** 2)))
                                for j, ch in enumerate(CHANNELS[: qa.shape[1]])}})
    out["phases"] = phases
    worst = max(phases, key=lambda p: max(p["rmse"].values())) if phases else None
    out["worst_window"] = worst
    out["overall_rmse"] = float(np.sqrt(np.mean(res ** 2)))
    return out


def residual_arrays(a: dict, b: dict) -> dict[str, np.ndarray]:
    t, qa, qb, _ = align(a, b)
    return {"t": t, "q_a": qa, "q_b": qb, "residual": qb - qa}
