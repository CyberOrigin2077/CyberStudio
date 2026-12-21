"""人手的关键点：21 个，编号用 MediaPipe 的（0 手腕，1–4 拇指，5–8 食指，9–12 中指，13–16 无名指，17–20 小指），单位米。
左手、右手都行：人手与机器人手不是同一侧，就左右镜像过来。"""
from __future__ import annotations

import numpy as np

TRACKS = {"right": "right_hand", "left": "left_hand"}            # HumanEpisode.v1 里关键点那条轨道的名字
NAMES = {"right": "右手", "left": "左手"}
TIP = {"thumb": 4, "index": 8, "middle": 12, "ring": 16, "little": 20}     # 指尖的编号
ROOT = {"index": 5, "middle": 9, "ring": 13, "little": 17}                 # 指根的编号
CHANNELS = [f"{i}.{a}" for i in range(21) for a in "xyz"]


def wrist_frame(points: np.ndarray) -> np.ndarray:
    """21 点换到手腕坐标系：手腕是原点，Z 指向中指根，Y 在掌面里、偏食指一侧，X = Y × Z：右手的 X 朝手心外，左手的朝手背外。
    右手的与 dex-retargeting 示例里的约定相同（它用奇异值分解求掌面，三个点时两种写法相等）。"""
    p = points - points[0]
    z = p[9] / np.linalg.norm(p[9])
    y = p[5] - p[9]
    y = y - (y @ z) * z
    y /= np.linalg.norm(y)
    return p @ np.stack([np.cross(y, z), y, z], axis=1)


def side_of(episode: dict, prefer: str = "right") -> str:
    """这段数据是哪只手的：right 或 left。两只都有，取 prefer 那只。"""
    data = episode.get("data") or {}
    for side in (prefer, *TRACKS):
        if data.get(TRACKS[side]):
            return side
    raise ValueError(f"这段数据里没有手的关键点（轨道 {' 或 '.join(TRACKS.values())}）")


def load(episode: dict, side: str | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """从 HumanEpisode.v1 取出：时间 (n,)、手腕坐标系里的关键点 (n, 21, 3)、这一帧有没有检测到手 (n,)。
    没检测到的帧用前后两帧补上（线性），免得时间错位；它们不参加评测。
    side 写机器人手是哪一侧的（hand.side）：人手是另一侧的就左右镜像过来，如同用这一侧的手做的；不写就不镜像。"""
    own = side_of(episode, side or "right")
    track = episode["data"][TRACKS[own]]
    t = np.asarray(track["t"], float)
    raw = [np.asarray(v, float).reshape(21, 3) if v else None for v in track["values"]]
    valid = np.array([v is not None for v in raw])
    if valid.sum() < 2:
        raise ValueError("检测到手的帧不到两帧")
    seen = np.stack([wrist_frame(v) for v in raw if v is not None]).reshape(valid.sum(), -1)
    full = np.stack([np.interp(t, t[valid], seen[:, j]) for j in range(seen.shape[1])], axis=1)
    points = full.reshape(len(t), 21, 3)
    return t, points if side in (None, own) else points * (-1, 1, 1), valid      # 手腕坐标系里，左右手互为 X 方向的镜像


def length(points: np.ndarray) -> float:
    """手有多长：手腕沿中指到指尖，各段骨头的长度（各帧的中位数）之和。"""
    chain = (0, 9, 10, 11, 12)
    return float(sum(np.median(np.linalg.norm(points[:, b] - points[:, a], axis=-1)) for a, b in zip(chain, chain[1:])))


def bend(chain: np.ndarray) -> np.ndarray:
    """一串点 (…, 点数, 3) 折了多少度：相邻两段的夹角之和。"""
    seg = np.diff(chain, axis=-2)
    seg = seg / np.linalg.norm(seg, axis=-1, keepdims=True)
    return np.degrees(np.arccos(np.clip((seg[..., 1:, :] * seg[..., :-1, :]).sum(-1), -1, 1))).sum(-1)


def curl(points: np.ndarray, fingers: list[str]) -> np.ndarray:
    """这几根手指（不含拇指）各弯了多少度 (n, 几根)：手腕、指根、两个指节、指尖这一串折了多少。"""
    return np.stack([bend(points[:, (0, m, m + 1, m + 2, m + 3)]) for m in (ROOT[f] for f in fingers)], axis=1)


def fingertips(points: np.ndarray, fingers: list[str]) -> np.ndarray:
    """这几根手指的指尖 (n, 几根, 3)。"""
    return points[:, [TIP[f] for f in fingers]]
