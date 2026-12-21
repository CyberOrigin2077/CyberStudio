"""Source / Deploy 同步回放视频：用同一个编译模型（MJB）把两边**记录下来的真实状态**逐帧还原并并排渲染。

渲染只做运动学还原（写 qpos / mocap 后 mj_forward），不重新仿真；左右两半分别是两个后端各自跑出的轨迹。
目标姿态以半透明方块叠在实物方块位置上，二者重合即姿态误差小。需要 mujoco（离屏渲染）与系统 ffmpeg。

用法（上游虚拟环境或任何装了 mujoco 3.11 + Pillow 的环境）：
  python -m sim2sim.render --source <S04 Source 产物包> --deploy <S04 Deploy 产物包> --episode 3 --out x.mp4
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import mujoco
import numpy as np

from . import rot
from .bundle import Bundle

FONT_CANDIDATES = ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Light.ttc",
                   "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                   "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")


def _font(size: int):
    from PIL import ImageFont
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            try:
                return ImageFont.truetype(f, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


class PairRenderer:
    def __init__(self, model_path: str | Path, profile: dict, *, width: int = 400, height: int = 330):
        self.m = mujoco.MjModel.from_binary_path(str(model_path))
        self.d = mujoco.MjData(self.m)
        self.p = profile
        self.r = mujoco.Renderer(self.m, height, width)
        self.w, self.h = width, height
        self.mocap = int(profile["robot"]["mocap_id"])
        self.cube = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_BODY, profile["object"]["body"])
        g = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, profile["object"]["body"])
        self.half = np.array(self.m.geom_size[g]) if g >= 0 else np.array([0.025, 0.025, 0.025])
        self.oa = profile["object"]["qpos_adr"]
        self.hand = np.array([mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_BODY, b)
                              for b in profile["task_logic"]["cage"]["bodies"]])
        self.cam = mujoco.MjvCamera()
        self.cam.type = mujoco.mjtCamera.mjCAMERA_FREE
        self.cam.distance, self.cam.azimuth, self.cam.elevation = 0.30, 150.0, -38.0
        self.font, self.font_small = _font(17), _font(14)

    def frame(self, qpos, mocap_pos, mocap_quat, goal, label: str, status: str, alert: bool = False) -> np.ndarray:
        from PIL import Image, ImageDraw
        self.d.qpos[:] = qpos
        mocap_pos = np.asarray(mocap_pos, dtype=np.float64).reshape(3)
        self.d.mocap_pos[self.mocap] = mocap_pos
        self.d.mocap_quat[self.mocap] = np.asarray(mocap_quat, dtype=np.float64).reshape(4)
        mujoco.mj_forward(self.m, self.d)
        self.cam.lookat[:] = self.d.xpos[self.hand].mean(axis=0) + np.array([0.0, 0.0, 0.015])
        self.r.update_scene(self.d, camera=self.cam)
        scn = self.r.scene
        if scn.ngeom < scn.maxgeom:
            mat = rot.matrix_from_quat(np.asarray(goal)).reshape(9)
            mujoco.mjv_initGeom(scn.geoms[scn.ngeom], mujoco.mjtGeom.mjGEOM_BOX, self.half * 1.04,
                                self.d.xpos[self.cube], mat, np.array([0.25, 0.55, 1.0, 0.35], dtype=np.float32))
            scn.ngeom += 1
        img = Image.fromarray(self.r.render())
        dr = ImageDraw.Draw(img)
        dr.rectangle([0, 0, self.w, 26], fill=(20, 24, 30))
        dr.text((8, 4), label, fill=(235, 238, 242), font=self.font)
        dr.rectangle([0, self.h - 24, self.w, self.h], fill=(150, 30, 30) if alert else (20, 24, 30))
        dr.text((8, self.h - 21), status, fill=(255, 255, 255), font=self.font_small)
        return np.asarray(img)


def _status(arr: dict, k: int, dt: float, ended: bool, reason: str | None, oa: int) -> tuple[str, bool]:
    err = float(np.degrees(rot.quat_error_magnitude(arr["qpos"][k, oa + 3:oa + 7], arr["goal"][k])))
    goals = int(arr["cmd"][k, 2])
    if ended:
        word = {"drop": "已掉落", "timeout": "60 s 到时", "unstable": "数值发散"}.get(reason or "", "结束")
        return f"{word}：t {k * dt:.1f} s，共达成 {goals} 个目标", reason == "drop"
    return f"t {k * dt:5.1f} s   已达成 {goals:2d} 个目标   姿态误差 {err:5.1f}°", False


def render_pair(model_path, profile, left: tuple, right: tuple, out: str | Path, *, stride: int = 2, fps: int = 25,
                labels=("Source：MuJoCo Warp（CUDA）", "Deploy：CPU MuJoCo（ONNX）")) -> dict:
    """left/right = (arrays, meta)。输出 H.264 MP4（浏览器可直接播放）。"""
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("需要系统 ffmpeg")
    pr = PairRenderer(model_path, profile)
    dt = float(profile["timing"]["control_dt"])
    T = max(len(left[0]["qpos"]), len(right[0]["qpos"]))
    W, H = pr.w * 2 + 4, pr.h
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen([ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "27",
                             "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    n = 0
    for t in list(range(0, T, stride)) + [T - 1] * fps:
        halves = []
        for (arr, meta), label in zip((left, right), labels):
            last = len(arr["qpos"]) - 1
            k = min(t, last)
            st, alert = _status(arr, k, dt, t >= last, meta.get("end_reason"), pr.oa)
            halves.append(pr.frame(arr["qpos"][k], meta["mocap_pos"], meta["mocap_quat"], arr["goal"][k], label, st, alert))
        frame = np.concatenate([halves[0], np.full((H, 4, 3), 245, np.uint8), halves[1]], axis=1)
        proc.stdin.write(frame.tobytes())
        n += 1
    proc.stdin.close()
    proc.wait()
    return {"file": str(out), "frames": n, "fps": fps, "seconds": round(n / fps, 2), "bytes": out.stat().st_size}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--deploy", required=True)
    ap.add_argument("--episode", type=int, action="append", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args(argv)
    src, dep = Bundle(a.source), Bundle(a.deploy)
    prof = src.profile()
    dep_arm = dep.manifest["arms"][0]["arm"]
    out = []
    for ep in a.episode:
        rs = next(r for r in src.episodes("source") if r["episode"] == ep)
        rd = next(r for r in dep.episodes(dep_arm) if r["episode"] == ep)
        info = render_pair(src.dir / "model.mjb", prof, (src.arrays(rs), rs),
                           (dep.arrays(rd), {**rd, "mocap_pos": rs["mocap_pos"], "mocap_quat": rs["mocap_quat"]}),
                           Path(a.out_dir) / f"pair_ep{ep:03d}.mp4")
        info.update(episode=ep, source_run=src.run_id, deploy_run=dep.run_id)
        out.append(info)
        print(json.dumps(info, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
