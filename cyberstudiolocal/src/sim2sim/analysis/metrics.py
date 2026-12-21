"""回合指标与汇总。

两套口径分开统计（实验前登记，见 docs/SIM2SIM_LAB.md §指标）：
- 连续目标计数（原任务口径）：一个回合内（最长 60 s）连续达成的目标数，直到掉落或超时。
- 独立回合成功率：每个回合从新初态出发，“首个目标在 first_goal_window_s 秒内达成且此前未掉落”记为成功。
  回合之间初态独立，所以这是独立伯努利样本，可给 Wilson 区间。
"""
from __future__ import annotations

import math

import numpy as np

from .. import rot

CMD = {"hold_counter": 0, "goal_timer": 1, "goal_reach_count": 2, "in_success_window": 3, "window_timer": 4,
       "success_achieved": 5, "goal_switched": 6, "within_threshold": 7}
FIRST_GOAL_WINDOW_S = 20.0


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if n <= 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, c - h), min(1.0, c + h)


def bootstrap_mean(x, *, n_boot: int = 2000, seed: int = 0) -> tuple[float | None, float | None]:
    x = np.asarray(x, dtype=np.float64)
    if len(x) < 2:
        return None, None
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(x), size=(n_boot, len(x)))
    m = x[idx].mean(axis=1)
    return float(np.quantile(m, 0.025)), float(np.quantile(m, 0.975))


def ori_error_deg(arrays: dict, profile: dict) -> np.ndarray:
    a = profile["object"]["qpos_adr"]
    return np.degrees(rot.quat_error_magnitude(arrays["qpos"][:, a + 3:a + 7], arrays["goal"]))


def episode_stats(arrays: dict, meta: dict, profile: dict, *, window_s: float = FIRST_GOAL_WINDOW_S) -> dict:
    dt = float(profile["timing"]["control_dt"])
    cmd = arrays["cmd"]
    steps = int(meta.get("steps", len(cmd) - 1))
    succ = np.flatnonzero(cmd[:, CMD["success_achieved"]] > 0)
    first_t = float(succ[0] * dt) if len(succ) else None
    drop = meta.get("end_reason") == "drop"
    dur = steps * dt
    ori = ori_error_deg(arrays, profile)
    first_ok = first_t is not None and first_t <= window_s
    return {
        "steps": steps, "duration_s": round(dur, 3), "end_reason": meta.get("end_reason"),
        "goals": int(cmd[-1, CMD["goal_reach_count"]]), "drop": bool(drop),
        "drop_time_s": round(dur, 3) if drop else None,
        "first_goal_s": None if first_t is None else round(first_t, 3),
        "first_goal_success": bool(first_ok),
        "goals_per_min": round(int(cmd[-1, CMD["goal_reach_count"]]) / max(dur, 1e-9) * 60.0, 3),
        "ori_err_mean_deg": round(float(np.mean(ori)), 3),
        "success_times_s": [round(float(i * dt), 2) for i in succ],
        "goal_wraps": int(meta.get("goal_wraps") or 0),
    }


def aggregate(stats: list[dict], *, seed: int = 0) -> dict:
    n = len(stats)
    if n == 0:
        return {"n": 0}
    goals = np.array([s["goals"] for s in stats], dtype=np.float64)
    drops = sum(s["drop"] for s in stats)
    fg = sum(s["first_goal_success"] for s in stats)
    first = [s["first_goal_s"] for s in stats if s["first_goal_s"] is not None]
    dur = np.array([s["duration_s"] for s in stats])
    lo, hi = bootstrap_mean(goals, seed=seed)
    dlo, dhi = wilson(drops, n)
    flo, fhi = wilson(fg, n)
    return {
        "n": n,
        "goals_mean": round(float(goals.mean()), 3), "goals_ci95": [lo, hi],
        "goals_median": float(np.median(goals)), "goals_std": round(float(goals.std(ddof=1)) if n > 1 else 0.0, 3),
        "goals_per_min_mean": round(float(np.mean([s["goals_per_min"] for s in stats])), 3),
        "drop_n": int(drops), "drop_rate": round(drops / n, 4), "drop_rate_ci95": [dlo, dhi],
        "first_goal_success_n": int(fg), "first_goal_success_rate": round(fg / n, 4),
        "first_goal_success_ci95": [flo, fhi],
        "first_goal_s_median": None if not first else round(float(np.median(first)), 3),
        "duration_s_mean": round(float(dur.mean()), 3),
        "end_reasons": {r: sum(s["end_reason"] == r for s in stats) for r in sorted({s["end_reason"] for s in stats})},
    }


def paired_goals_drop(goals_a, goals_b, drop_a, drop_b, *, seed: int = 0) -> dict:
    """只有目标数与掉落时的逐回合配对（b − a），用于与冻结基线的参考指纹比较。"""
    ga = np.asarray(goals_a, dtype=np.float64)
    gb = np.asarray(goals_b, dtype=np.float64)
    n = int(min(len(ga), len(gb)))
    if n == 0:
        return {"n": 0}
    d = gb[:n] - ga[:n]
    lo, hi = bootstrap_mean(d, seed=seed)
    da, db = np.asarray(drop_a[:n], dtype=bool), np.asarray(drop_b[:n], dtype=bool)
    return {"n": n, "goals_mean_a": round(float(ga[:n].mean()), 3), "goals_mean_b": round(float(gb[:n].mean()), 3),
            "goals_diff_mean": round(float(d.mean()), 3), "goals_diff_ci95": [lo, hi],
            "b_more": int((d > 0).sum()), "a_more": int((d < 0).sum()), "ties": int((d == 0).sum()),
            "drop_rate_a": round(float(da.mean()), 4), "drop_rate_b": round(float(db.mean()), 4),
            "drop_only_a": int((da & ~db).sum()), "drop_only_b": int((~da & db).sum()), "drop_both": int((da & db).sum())}


def paired(a: list[dict], b: list[dict], *, seed: int = 0) -> dict:
    """同初态、同目标序列的逐回合配对比较（b - a）。"""
    n = min(len(a), len(b))
    if n == 0:
        return {"n": 0}
    ga = np.array([s["goals"] for s in a[:n]], dtype=np.float64)
    gb = np.array([s["goals"] for s in b[:n]], dtype=np.float64)
    d = gb - ga
    lo, hi = bootstrap_mean(d, seed=seed)
    da = np.array([s["drop"] for s in a[:n]])
    db = np.array([s["drop"] for s in b[:n]])
    fa = np.array([s["first_goal_success"] for s in a[:n]])
    fb = np.array([s["first_goal_success"] for s in b[:n]])
    return {"n": n, "goals_diff_mean": round(float(d.mean()), 3), "goals_diff_ci95": [lo, hi],
            "b_more": int((d > 0).sum()), "a_more": int((d < 0).sum()), "ties": int((d == 0).sum()),
            "drop_only_a": int((da & ~db).sum()), "drop_only_b": int((~da & db).sum()), "drop_both": int((da & db).sum()),
            "first_only_a": int((fa & ~fb).sum()), "first_only_b": int((~fa & fb).sum())}


def relative_sensitivity(src_nom, src_lvl, dep_nom, dep_lvl, *, n_boot: int = 2000, seed: int = 0) -> dict:
    """两个平台在同一批回合（同初态、同目标）上的相对敏感度：rel = 该档位目标数均值 / 名义目标数均值。

    四组数组按回合对齐；按回合联合自助抽样，给出 Source、Deploy 各自的 rel 与差值（Deploy − Source）的 95% 区间。"""
    arrs = [np.asarray(x, dtype=np.float64) for x in (src_nom, src_lvl, dep_nom, dep_lvl)]
    n = int(min(len(x) for x in arrs))
    if n == 0:
        return {"n": 0}
    sn, sl, dn, dl = (x[:n] for x in arrs)

    def rel(nom, lvl):
        m = nom.mean(axis=-1)
        return np.where(m > 0, lvl.mean(axis=-1) / np.where(m > 0, m, 1.0), np.nan)

    rs, rd = float(rel(sn, sl)), float(rel(dn, dl))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    bs, bd = rel(sn[idx], sl[idx]), rel(dn[idx], dl[idx])
    diff = bd - bs
    ok = np.isfinite(diff)

    def ci(x):
        x = x[np.isfinite(x)]
        return [float(np.quantile(x, 0.025)), float(np.quantile(x, 0.975))] if len(x) > 1 else [None, None]

    def r4(x):                                   # 名义均值为 0 时比值无定义：记 None（JSON 不能有 NaN）
        return round(float(x), 4) if np.isfinite(x) else None

    return {"n": n, "source_rel": r4(rs), "deploy_rel": r4(rd), "source_rel_ci95": ci(bs),
            "deploy_rel_ci95": ci(bd), "diff": r4(rd - rs), "diff_ci95": ci(diff),
            "boot_valid": int(ok.sum())}
