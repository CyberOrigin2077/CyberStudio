"""两个重定向适配器共用的前后处理：同样的输入、同样的输出格式、同样的自检，差别只在中间的求解。哪只手都一样：手指有几根、多大，
看模型包。"""
from __future__ import annotations

import time

import numpy as np

from .. import human
from ..hand import Hand, reference
from ..job import Job


def reach(hand: Hand, samples: int = 4000) -> np.ndarray:
    """每根手指的指尖离手腕最远能有多远（在关节限位里均匀取样，固定种子）。"""
    lo, hi = hand.model.jnt_range.T
    q = np.random.default_rng(0).uniform(lo, hi, (samples, len(lo)))
    q[0] = np.clip(0.0, lo, hi)                          # 手指伸直
    return np.linalg.norm(hand.fingertips(q), axis=-1).max(axis=0)


def low_pass(q: np.ndarray, alpha: float) -> np.ndarray:
    """与 dex-retargeting 的滤波相同：y += alpha × (x − y)。1 表示不滤波。"""
    out = q.copy()
    for i in range(1, len(out)):
        out[i] = out[i - 1] + alpha * (q[i] - out[i - 1])
    return out


def run(producer: str, solve) -> None:
    """solve(hand, points, scale, config) → (关节角 (n, 关节数)，求解失败的帧数)。points 是手腕坐标系里的 21 点，人手与机器人手不是同一侧的
    已经镜像过来；scale 是人手的手腕到指尖向量乘多少倍作为机器人指尖的目标：两只手的长度之比，再乘参数 scaling。"""
    job = Job()
    hand, cfg = Hand(job.path("robot")), job.config
    episode = job.json("episode")
    t, points, valid = human.load(episode, hand.side)
    scale = cfg["scaling"] * hand.info["hand_length"] / human.length(points[valid])
    started = time.time()
    q, failed = solve(hand, points, scale, cfg)
    ms = (time.time() - started) / len(t) * 1e3
    lo, hi = hand.model.jnt_range.T
    clipped = np.clip(q, lo, hi)
    target = scale * human.fingertips(points, hand.fingers)
    gap = np.linalg.norm(hand.fingertips(clipped) - target, axis=-1) * 1e3
    beyond = np.linalg.norm(target, axis=-1) > reach(hand)
    labels = {"scaling": cfg["scaling"], "scale": round(scale, 4), "fingers": hand.fingers, "low_pass_alpha": cfg["low_pass_alpha"], "failed_frames": failed,
              "filled_frames": int((~valid).sum()), "clipped_frames": int((np.abs(q - clipped) > 1e-6).any(axis=1).sum()),
              "mirrored": human.side_of(episode, hand.side) != hand.side}
    doc = reference(hand, reference_id=f"{producer}-{episode['episode_id']}", episode_id=episode["episode_id"], t=t,
                    q=clipped, producer=producer, labels=labels)
    job.put("reference", "RobotReference", "reference.json", doc, summary={"robot": hand.info["robot"], "frames": len(t), **labels})
    job.metric("retarget.scale", scale)
    job.metric("retarget.target_gap_mm", float(gap[valid].mean()), "mm")
    job.metric("retarget.out_of_reach_rate", float(beyond[valid].mean()))
    job.metric("retarget.failed_frames", failed)
    job.metric("cost.retarget_ms_per_frame", ms, "ms")
    job.log(f"{len(t)} 帧；指尖离目标平均 {gap[valid].mean():.1f} 毫米，{beyond[valid].mean():.0%} 的目标超出这只手够得到的距离")
    job.finish()
