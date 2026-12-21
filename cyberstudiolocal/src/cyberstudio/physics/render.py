"""MuJoCo 离屏渲染：这台机器能不能用，以及把一帧编成 PNG。画什么由内容定。"""
from __future__ import annotations

import struct
import zlib

import numpy as np


def png_bytes(img: np.ndarray) -> bytes:
    img = np.ascontiguousarray(img, dtype=np.uint8)
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def check() -> str:
    """画一个最小的场景试试：能画返回 ok，不能返回原因。渲染是可选的，缺了只影响回放画面。"""
    try:
        import mujoco

        model = mujoco.MjModel.from_xml_string('<mujoco><worldbody><light pos="0 0 2"/><geom size="0.1"/></worldbody></mujoco>')
        data = mujoco.MjData(model)
        mujoco.mj_forward(model, data)
        renderer = mujoco.Renderer(model, 48, 64)
        renderer.update_scene(data)
        renderer.render()
        renderer.close()
        return "ok"
    except Exception as e:  # noqa: BLE001 —— 取决于本机的 OpenGL
        return f"unavailable: {type(e).__name__}"
