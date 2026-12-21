"""在机械先验范围内拟合 Source 参数，使其在相同指令下复现 Hidden 的可观测响应。

- 连续参数：归一化到 [0,1]（log 或线性尺度）后用有界 TRF 最小二乘；
- 时延：1 ms 分辨率的离散量，用网格剖面 + 与连续参数交替优化；
- 可辨识性：由雅可比估计协方差、相关矩阵、条件数；多起点结果相近但参数显著不同时保留多组解；
- 只有声明在白名单中的参数会被修改，其余参数沿用基线 Twin。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

from ..physics import TwinTemplate


@dataclass
class Dataset:
    probe_id: str
    q0: np.ndarray            # (nu,) 初始指令
    cmd: np.ndarray           # (n, nu)
    q_obs: np.ndarray         # (n, nj)
    duration_s: float
    settle_s: float = 0.5
    rate_hz: float = 100.0
    weight: float = 1.0

    @classmethod
    def from_arrays(cls, probe: dict, arr: dict, weight: float = 1.0) -> "Dataset":
        acts = list(probe["q0"].keys())
        q0 = np.array([probe["q0"][a] for a in acts], dtype=float)
        return cls(probe_id=probe["probe_id"], q0=q0, cmd=np.asarray(arr["cmd"]), q_obs=np.asarray(arr["q_obs"]),
                   duration_s=float(probe["duration_s"]), settle_s=float(probe.get("settle_s", 0.5)),
                   rate_hz=float(probe.get("rate_hz", 100.0)), weight=weight)


@dataclass
class FitConfig:
    fit_params: list[str]
    channels: list[int] = field(default_factory=lambda: [0, 1, 2])
    sigma: float = 0.003                    # 归一化尺度（约等于传感器噪声）
    delay_grid_ms: tuple[int, int] = (0, 50)
    max_nfev: int = 80
    multistart: int = 2
    seed: int = 0
    diff_step: float = 2e-3


class Codec:
    """参数 <-> 归一化坐标。"""

    def __init__(self, template: TwinTemplate, names: list[str]):
        self.names = names
        self.specs = [template.spec(n) for n in names]

    def encode(self, params: dict) -> np.ndarray:
        x = []
        for s in self.specs:
            lo, hi = s.range
            v = float(np.clip(params[s.name], lo, hi))
            x.append((np.log(v) - np.log(lo)) / (np.log(hi) - np.log(lo)) if s.scale == "log" else (v - lo) / (hi - lo))
        return np.clip(np.array(x), 0.0, 1.0)

    def decode(self, x: np.ndarray) -> dict:
        out = {}
        for s, xi in zip(self.specs, np.clip(x, 0, 1)):
            lo, hi = s.range
            out[s.name] = float(np.exp(np.log(lo) + xi * (np.log(hi) - np.log(lo)))) if s.scale == "log" \
                else float(lo + xi * (hi - lo))
        return out

    def dtheta_dx(self, x: np.ndarray) -> np.ndarray:
        th = self.decode(x)
        d = []
        for s in self.specs:
            lo, hi = s.range
            d.append(th[s.name] * (np.log(hi) - np.log(lo)) if s.scale == "log" else hi - lo)
        return np.array(d)


def simulate_dataset(template: TwinTemplate, params: dict, ds: Dataset, cancel=None) -> np.ndarray:
    r = template.simulate(params, q0_cmd=ds.q0, duration_s=ds.duration_s, rate_hz=ds.rate_hz,
                          settle_s=ds.settle_s, cmd=ds.cmd, cancel=cancel)
    return r.q_true


def residual_vector(template, params, datasets, channels, sigma, cancel=None) -> np.ndarray:
    parts = []
    for ds in datasets:
        q = simulate_dataset(template, params, ds, cancel)
        r = (q[:, channels] - ds.q_obs[:, channels]) / sigma * np.sqrt(ds.weight)
        parts.append(r.ravel())
    return np.concatenate(parts)


def rmse_report(template, params, datasets, channels=(0, 1, 2)) -> dict:
    per = {}
    allr = []
    for ds in datasets:
        q = simulate_dataset(template, params, ds)
        r = q[:, list(channels)] - ds.q_obs[:, list(channels)]
        per[ds.probe_id] = {"rmse": float(np.sqrt(np.mean(r ** 2))),
                            "per_channel": [float(np.sqrt(np.mean(r[:, j] ** 2))) for j in range(r.shape[1])]}
        allr.append(r)
    R = np.concatenate(allr) if allr else np.zeros((0, len(channels)))
    return {"rmse": float(np.sqrt(np.mean(R ** 2))) if R.size else None,
            "per_channel": [float(np.sqrt(np.mean(R[:, j] ** 2))) for j in range(R.shape[1])] if R.size else [],
            "per_probe": per}


def fit(template: TwinTemplate, base_params: dict, datasets: list[Dataset], cfg: FitConfig,
        progress=None, cancel=None) -> dict:
    """联合最小二乘（时延为连续参数，先用粗网格初始化）。返回拟合参数、不确定度与可辨识性诊断。"""
    base = template.nominal() | dict(base_params)
    names = list(cfg.fit_params)
    codec = Codec(template, names)
    ch = list(cfg.channels)
    nfev = {"n": 0}

    def resid(x):
        nfev["n"] += 1
        return residual_vector(template, base | codec.decode(x), datasets, ch, cfg.sigma, cancel)

    def cost_with(params):
        r = residual_vector(template, params, datasets, ch, cfg.sigma, cancel)
        return float(r @ r)

    x_base = codec.encode(base)
    init_profile = {}
    if "delay" in names:
        # 粗网格初始化时延，避免相位卷绕导致的局部极小
        lo_ms, hi_ms = cfg.delay_grid_ms
        for ms in range(lo_ms, hi_ms + 1, 2):
            init_profile[ms] = cost_with(base | {"delay": ms / 1000.0})
        best_ms = min(init_profile, key=init_profile.get)
        x_base = codec.encode(base | {"delay": best_ms / 1000.0})

    rng = np.random.default_rng(cfg.seed)
    starts = [x_base]
    for _ in range(max(0, cfg.multistart - 1)):
        xr = rng.uniform(0.15, 0.85, size=len(names))
        if "delay" in names:
            xr[names.index("delay")] = x_base[names.index("delay")]
        starts.append(xr)

    results = []
    for si, x0 in enumerate(starts):
        if progress:
            progress(si / len(starts), f"多起点拟合 {si + 1}/{len(starts)}")
        r = least_squares(resid, x0, bounds=(0.0, 1.0), method="trf", x_scale=1.0, diff_step=cfg.diff_step,
                          max_nfev=cfg.max_nfev)
        results.append({"start": si, "x": r.x, "cost": float(2 * r.cost), "res": r, "status": int(r.status),
                        "message": str(r.message)})
    results.sort(key=lambda r: r["cost"])
    best = results[0]
    x = best["x"]
    params_fit = base | codec.decode(x)
    m = sum(ds.q_obs.shape[0] for ds in datasets) * len(ch)
    p = len(names)
    S = best["cost"]
    s2 = S / max(m - p, 1)          # 归一化残差方差（模型结构正确且噪声尺度准确时约为 1）

    ident: dict = {"m": m, "p": p, "residual_scale": float(np.sqrt(s2)),
                   "termination": best["message"]}
    std: dict = {}
    corr = None
    flags: list[dict] = []
    J = best["res"].jac
    if names:
        _, sv, vt = np.linalg.svd(J, full_matrices=False)
        ident["singular_values"] = [float(v) for v in sv]
        ident["condition_number"] = float(sv[0] / max(sv[-1], 1e-300))
        cov_x = s2 * np.linalg.pinv(J.T @ J)
        dth = codec.dtheta_dx(x)
        sd_x = np.sqrt(np.clip(np.diag(cov_x), 0, None))
        for n_, s_, d_ in zip(names, sd_x, dth):
            std[n_] = float(abs(d_) * s_)
        dd = np.where(sd_x > 0, sd_x, 1.0)
        corr = (cov_x / np.outer(dd, dd)).tolist()
        weak = []
        for k in range(len(sv) - 1, -1, -1):
            if sv[k] / max(sv[0], 1e-300) > 1e-2:
                break
            load = vt[k] / np.max(np.abs(vt[k]))
            weak.append({"relative_sv": float(sv[k] / sv[0]),
                         "loadings": {n_: round(float(v), 3) for n_, v in zip(names, load) if abs(v) >= 0.2}})
        if weak:
            flags.append({"type": "weak_direction", "directions": weak,
                          "advice": "沿这些方向联动时响应几乎不变（例如力与惯量整体缩放）：预测可以准确，"
                                    "但绝对值不可单独辨识；需要不同姿态/负载的激励或外部先验"})
        pairs = sorted(((abs(corr[i][j]), i, j) for i in range(p) for j in range(i + 1, p)
                        if abs(corr[i][j]) > 0.95), reverse=True)[:5]
        for c_, i, j in pairs:
            flags.append({"pair": [names[i], names[j]], "type": "coupled", "corr": corr[i][j],
                          "advice": "两参数对现有激励产生相近响应，保留多组解并安排区分性激励"})
    for i, n_ in enumerate(names):
        v = params_fit[n_]
        rel = std.get(n_, 0) / max(abs(v), 1e-12)
        if rel > 0.5:
            flags.append({"param": n_, "type": "weakly_identifiable", "rel_std": rel,
                          "advice": "当前激励对该参数不敏感，可增加针对性激励（频带/幅值/姿态）"})
        if x[i] < 0.01 or x[i] > 0.99:
            flags.append({"param": n_, "type": "at_prior_bound", "value": v,
                          "advice": "贴近机械先验边界：检查先验范围或模型结构是否缺项（未建模效应会把参数推到边界）"})
    if ident["residual_scale"] > 3:
        flags.append({"type": "model_mismatch", "residual_scale": ident["residual_scale"],
                      "advice": "残差显著大于噪声尺度：存在未建模效应或白名单缺参数，结论需保守"})
    alternatives = []
    for r in results[1:]:
        if r["cost"] <= best["cost"] * 1.01:
            alt = base | codec.decode(r["x"])
            differs = [n_ for n_ in names if std.get(n_) and abs(alt[n_] - params_fit[n_]) > 2 * std[n_]]
            if differs:
                alternatives.append({"params": {k: alt[k] for k in names}, "cost": r["cost"], "differs_in": differs})
    delay_profile = {}
    if "delay" in names:
        c_ms = int(round(params_fit["delay"] * 1000))
        for ms in range(max(cfg.delay_grid_ms[0], c_ms - 5), min(cfg.delay_grid_ms[1], c_ms + 5) + 1):
            delay_profile[str(ms)] = cost_with(params_fit | {"delay": ms / 1000.0})
    return {
        "params": params_fit,
        "fitted": {k: params_fit[k] for k in names},
        "std": std,
        "correlation": {"names": names, "matrix": corr},
        "identifiability": ident | {"flags": flags},
        "alternatives": alternatives,
        "starts": [{"start": r["start"], "cost": r["cost"], "status": r["status"]} for r in results],
        "delay_init_profile": {str(k): v for k, v in sorted(init_profile.items())},
        "delay_profile": delay_profile,
        "nfev": nfev["n"],
        "cost": best["cost"],
        "fit_params": names,
        "channels": ch,
    }
