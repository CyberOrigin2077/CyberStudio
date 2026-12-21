"""运动重定向：用 mink 的微分逆运动学。mink 是逆运动学库，“人手关键点 → 指尖目标”这一层在这里：
目标与 dex-retargeting 的 vector 相同（手腕到指尖的向量，乘同一个比例），另外把关节限位、手指之间不相碰写成约束。"""
from __future__ import annotations

import mink
import numpy as np

from .. import human
from ..hand import Hand
from .retarget import low_pass, run


def finger_geoms(hand: Hand, name: str) -> list[str]:
    """一根手指上参与碰撞的几何体：从指根那节往下，都是。"""
    m, root = hand.model, hand.model.body(hand.info["fingers"][name]["knuckles"][0]).id

    def under(b: int) -> bool:
        return b == root or (b > 0 and under(m.body_parentid[b]))
    return [m.geom(i).name for i in range(m.ngeom) if m.geom_contype[i] and under(m.geom_bodyid[i])]


def solve(hand: Hand, points: np.ndarray, scale: float, cfg: dict):
    m = hand.model
    conf = mink.Configuration(m)
    conf.update(m.jnt_range.mean(axis=1))
    tips = {f: mink.FrameTask(f"tip_{f}", "site", position_cost=1.0, orientation_cost=0.0, lm_damping=1e-3)
            for f in hand.fingers}
    middle, previous = mink.PostureTask(m, cost=cfg["posture_cost"]), mink.PostureTask(m, cost=cfg["smooth_cost"])
    middle.set_target(conf.q.copy())                     # 冗余的自由度往关节行程的中间靠
    limits = [mink.ConfigurationLimit(m)]
    if cfg["avoid_collision"]:
        geoms = [finger_geoms(hand, f) for f in hand.fingers]
        limits.append(mink.CollisionAvoidanceLimit(
            m, [(a, b) for i, a in enumerate(geoms) for b in geoms[i + 1:]],
            minimum_distance_from_collisions=0.001, collision_detection_distance=0.02))
    q, failed = [], 0
    for p in points:
        origin, frame = conf.data.site("wrist").xpos.copy(), conf.data.site("wrist").xmat.reshape(3, 3).copy()
        for f in hand.fingers:
            tips[f].set_target(mink.SE3.from_translation(origin + frame @ (scale * p[human.TIP[f]])))
        previous.set_target(conf.q.copy())               # 离上一帧越远代价越大
        try:
            for _ in range(int(cfg["max_iterations"])):
                v = mink.solve_ik(conf, [*tips.values(), middle, previous], 1.0, "daqp", damping=1e-6, limits=limits)
                conf.integrate_inplace(v, 1.0)
                if np.abs(v).max() < 1e-3:
                    break
        except mink.NoSolutionFound:                     # 这一帧停在上一步的位置，如实计数
            failed += 1
        q.append(conf.q.copy())
    return low_pass(np.array(q), cfg["low_pass_alpha"]), failed


if __name__ == "__main__":
    run("mink-ik", solve)
