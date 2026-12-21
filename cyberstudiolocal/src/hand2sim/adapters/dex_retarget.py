"""运动重定向：dex-retargeting（逐帧非线性优化）。手模型、有几根手指、放大多少，都来自输入的模型包。"""
from __future__ import annotations

import logging

import numpy as np

from .. import human
from ..hand import Hand
from .retarget import run


def solve(hand: Hand, points: np.ndarray, scale: float, cfg: dict):
    logging.getLogger("dex_retargeting.yourdfpy").setLevel(logging.ERROR)       # 模型包里的 URDF 不带网格，求解也用不到
    from dex_retargeting.retargeting_config import RetargetingConfig
    tips, wrist = [hand.info["fingers"][f]["urdf_link"] for f in hand.fingers], hand.info["wrist"]["urdf_link"]
    spec = {"type": cfg["optimizer"], "urdf_path": str(hand.urdf), "scaling_factor": scale,
            "low_pass_alpha": cfg["low_pass_alpha"]}
    if cfg["optimizer"] == "vector":
        spec |= {"target_origin_link_names": [wrist] * len(tips), "target_task_link_names": tips,
                 "target_link_human_indices": [[0] * len(tips), [human.TIP[f] for f in hand.fingers]]}
    else:
        spec |= {"wrist_link_name": wrist, "finger_tip_link_names": tips}
    solver = RetargetingConfig.from_dict(spec).build()
    start, end = solver.optimizer.target_link_human_indices
    q = np.array([solver.retarget(p[end] - p[start]) for p in points])
    names = solver.optimizer.robot.dof_joint_names
    return q[:, [names.index(j) for j in hand.urdf_joints]], 0


if __name__ == "__main__":
    run("dex-retargeting", solve)
