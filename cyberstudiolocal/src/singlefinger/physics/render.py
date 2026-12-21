"""单指的回放画面（Source 域）。渲染不可用时返回 None，由上层登记“画面缺失”。"""
from __future__ import annotations

import numpy as np


def render_frames(params: dict, qpos_seq: np.ndarray, every: int = 4, width: int = 320, height: int = 240):
    """按 qpos 序列渲染侧视帧，返回 (frames uint8[k,h,w,3], frame_index[k]) 或 (None, 错误信息)。"""
    try:
        import mujoco

        from .finger import _compile, mjcf, nominal

        model = _compile(mjcf(nominal() | dict(params)))
        data = mujoco.MjData(model)
        renderer = mujoco.Renderer(model, height, width)
        cam = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, "side")
        idx = np.arange(0, len(qpos_seq), max(1, every))
        frames = np.zeros((len(idx), height, width, 3), dtype=np.uint8)
        for k, i in enumerate(idx):
            data.qpos[:] = qpos_seq[i]
            mujoco.mj_forward(model, data)
            renderer.update_scene(data, camera=cam)
            frames[k] = renderer.render()
        renderer.close()
        return frames, idx
    except Exception as e:  # pragma: no cover - 取决于本机 OpenGL
        return None, f"{type(e).__name__}: {e}"
