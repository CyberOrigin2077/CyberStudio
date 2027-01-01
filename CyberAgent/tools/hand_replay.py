#!/usr/bin/env python3
"""Render an evaluator's trusted pose trace. No policy or dataset code runs here.

Use MuJoCo 3.16.0 for A1 and 3.17.0 for A2–A5. Optionally set
CYBERSTUDIO_REPLAY_PYTHON316 and CYBERSTUDIO_REPLAY_PYTHON317 to trusted Python
executables for those releases. Each subprocess needs NumPy and an OpenGL
context. ffmpeg with libx264 must be on PATH.

This is kinematic playback of sampled state. The task's original collision
geometry is colour-coded for visibility. Lighting, colours and camera choices
affect only these images. Heat and liquid observers are not stored in qpos.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


WIDTH, HEIGHT, FPS = 960, 540, 10
VERSIONS = {f"A{k}": ("3.16.0" if k == 1 else "3.17.0") for k in range(1, 6)}
PALETTE = {
    "front": (.78, .80, .90), "back": (.78, .80, .90), "sofa": (.32, .46, .50),
    "box0": (.80, .38, .18), "box1": (.19, .41, .32), "box2": (.82, .19, .18),
    "lid": (.99, .34, .22), "igniter": (1., .66, .08), "ig_trigger": (.93, .21, .1),
    "glue": (.95, .68, .13), "bottle": (.12, .50, .23), "cake": (.65, .26, .18),
    "glassA": (.50, .85, .95), "glassB": (.50, .85, .95),
    "wax1": (1., .94, .79), "wax2": (1., .94, .79), "wax3": (1., .94, .79),
}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def verify(path, digest):
    check(not path.is_symlink() and path.is_file(), "Missing evaluator asset")
    with path.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == digest, "Mismatched evaluator asset")


def visual_model(mj, model):
    # Model geoms are opaque only for the robot. The set pieces use hidden
    # collision groups which are required to interpret the measured motion.
    vis = model.vis
    vis.global_.offwidth, vis.global_.offheight, vis.global_.fovy = WIDTH, HEIGHT, 35
    vis.quality.offsamples, vis.quality.shadowsize = 4, 1536
    vis.headlight.ambient[:] = (.34, .36, .38)
    vis.headlight.diffuse[:] = (.26, .28, .30)
    vis.headlight.specular[:] = (.14, .13, .13)
    vis.map.znear = .01
    vis.map.fogstart, vis.map.fogend = 2.5 / model.stat.extent, 8 / model.stat.extent
    vis.rgba.fog[:] = (.075, .135, .173, 1)
    vis.map.shadowclip = 4 / model.stat.extent
    room = model.body("world_link").id
    for j in range(model.ngeom):
        body = model.geom_bodyid[j]
        if body == 0 and model.geom_type[j] == mj.mjtGeom.mjGEOM_PLANE:
            model.geom_rgba[j] = (.31, .39, .425, 1)
            model.geom_size[j, :2] = 0
        if body == 0 and model.geom(j).name.startswith("fit_"):
            # Fixed armrests, back and base supporting the seat in A3–A5.
            model.geom_group[j] = 1
            model.geom_rgba[j] = (.28, .42, .46, 1)
        if body <= room:
            continue
        if model.geom(j).name in ("cake_candle", "cake_wick"):
            continue
        name = model.body(body).name.removeprefix("room_").removeprefix("obj_")
        model.geom_group[j] = 1
        if name == "table":
            # The cylindrical table and its auxiliary hulls would z-fight.
            cylinder = model.geom_type[j] == mj.mjtGeom.mjGEOM_CYLINDER
            model.geom_rgba[j] = (.65, .62, .51, float(cylinder))
        elif name == "chair0":
            model.geom_rgba[j] = (.88, .60, .35, 1) if model.geom_pos[j, 2] > .075 else (.59, .31, .19, 1)
        else:
            alpha = .52 if name.startswith("glass") else 1.
            model.geom_rgba[j] = (*PALETTE.get(name, (.68, .46, .28)), alpha)


def illuminate(mj, scene):
    scene.flags[mj.mjtRndFlag.mjRND_SHADOW] = 1
    scene.flags[mj.mjtRndFlag.mjRND_FOG] = 1
    lights = [((.6, -1.8, 3.6), (.55, .52, .485)), ((-2., 2., 1.), (.24, .32, .4))]
    for i, (position, diffuse) in enumerate(lights):
        light = scene.lights[scene.nlight]
        light.type = mj.mjtLightType.mjLIGHT_DIRECTIONAL
        light.pos[:] = position
        light.dir[:] = [-x / math.hypot(*position) for x in position]
        light.diffuse[:], light.specular[:] = diffuse, (.16, .15, .13)
        light.castshadow, light.headlight, light.texid = int(i == 0), 0, -1
        scene.nlight += 1


def camera(mj, model, data, task):
    cam = mj.MjvCamera()
    mj.mjv_defaultFreeCamera(model, cam)
    if task == "A2":
        # Keep a stable side view as the robot bends, retaining both hands.
        chair, base = data.body("obj_chair0").xpos, data.body("base_link").xpos
        dx, dy = chair[:2] - base[:2]
        cam.azimuth = math.degrees(math.atan2(dy, dx)) + 87
        cam.lookat[:2] = .71 * chair[:2] + .29 * base[:2]
        cam.lookat[2], cam.distance, cam.elevation = .89, 3.45, -19
    else:
        point, cam.distance, cam.azimuth, cam.elevation = {
            "A1": ((-.72, -2.18, .99), 3.85, 216, -24),
            "A3": ((.26, -.39, .9), 3.25, 37, -32),
            "A4": ((.08, -.24, .97), 2.55, 24, -25),
            "A5": ((.08, -.24, .97), 2.55, 24, -25),
        }[task]
        cam.lookat[:] = point
    return cam


def render(args, trace, root, mj, np):
    task, episode, frames = trace["task"], trace["episode"], trace["frames"]
    catalog = json.loads((root / "cases/catalog.json").read_text())
    group = next(g for g in catalog if g["task_id"] == task)
    case = next((c for c in group["cases"] if c["episode_id"] == episode), None)
    check(case is not None and group["mujoco"] == mj.__version__, "Incompatible model or episode")
    model_file, reset = root / "models" / (task + ".mjb"), root / "cases" / task / (episode + ".npz")
    verify(model_file, group["model_sha256"])
    verify(reset, case["reset_sha256"])
    model = mj.MjModel.from_binary_path(str(model_file))
    data = mj.MjData(model)
    check(isinstance(frames, list) and 1 <= len(frames) <= case["steps"] + 1, "Invalid frame count")
    poses = np.asarray([f["qpos"] for f in frames], dtype=np.float64)
    times = [float(f["t"]) for f in frames]
    check(poses.shape == (len(times), model.nq) and np.isfinite(poses).all(), "Invalid qpos")
    check(all(math.isfinite(t) and 0 <= t <= case["steps"] * group["dt_s"] + .001 for t in times)
          and all(a < b for a, b in zip(times, times[1:])), "Invalid timestamps")
    with np.load(reset, allow_pickle=False) as z:
        # These transforms lie outside qpos in the two original task resets.
        if task == "A1":
            for name in ("c1", "c2", "c3", "wax1", "wax2", "wax3"):
                model.body_pos[model.body(name).id, :2] += z["shift_mm"] * .001
        elif task == "A2":
            data.mocap_pos[0] = z["table"][:3, 3]
            mj.mju_mat2Quat(data.mocap_quat[0], z["table"][:3, :3].copy().reshape(-1))
        data.qpos[:] = z["qpos"]
    mj.mj_forward(model, data)
    cam = camera(mj, model, data, task)
    visual_model(mj, model)
    # Retain real timestamps across irregular policy chunks. Show each sampled
    # pose until the next one, without inventing intermediate contacts.
    count = max(1, round((times[-1] - times[0]) * FPS) + 1)
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix=".render-") as folder:
        movie = Path(folder) / "result.mp4"
        ffmpeg = [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "rawvideo",
            "-pix_fmt", "rgb24", "-s:v", f"{WIDTH}x{HEIGHT}", "-framerate", str(FPS),
            "-i", "pipe:0", "-an", "-c:v", "libx264", "-threads", "2",
            "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(movie),
        ]
        with mj.Renderer(model, width=WIDTH, height=HEIGHT, max_geom=model.ngeom + 500) as renderer:
            with subprocess.Popen(ffmpeg, stdin=subprocess.PIPE) as encoder:
                for i in range(count):
                    t = times[0] + i / FPS
                    index = len(times) - 1 if i == count - 1 else bisect.bisect_right(times, t + 1e-6) - 1
                    data.qpos[:] = poses[index]
                    mj.mj_forward(model, data)
                    if task == "A1":
                        # Follow the walk to the second table smoothly.
                        target = .66 * data.body("base_link").xpos[:2] + .34 * data.body("l_wrist_roll_link").xpos[:2]
                        cam.lookat[:2] += .20 * (target - cam.lookat[:2])
                    renderer.update_scene(data, camera=cam)
                    illuminate(mj, renderer.scene)
                    encoder.stdin.write(renderer.render().tobytes())
                encoder.stdin.close()
                check(encoder.wait() == 0, "ffmpeg failed")
        os.replace(movie, args.output)
    print(f"{task} {episode} · {count} frames, {WIDTH}×{HEIGHT} at {FPS} fps")


def main():
    ap = argparse.ArgumentParser(description="Render one measured CyberHand-Bench pose trace.")
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--home", type=Path, required=True)
    args = ap.parse_args()
    check(args.input.stat().st_size <= 32 * 1024**2, "Pose file too large")
    check(args.output.suffix == ".mp4" and not args.output.exists(), "Use a new .mp4 path")
    trace = json.loads(args.input.read_text(encoding="utf8"))
    version = VERSIONS[trace["task"]]
    key = "CYBERSTUDIO_REPLAY_PYTHON" + version[:4].replace(".", "")
    python = os.environ.pop(key, None)
    if python:
        os.execv(python, [python, "-IB", str(Path(__file__).resolve()), *sys.argv[1:]])
    import mujoco as mj
    import numpy as np
    check(mj.__version__ == version, f"MuJoCo {version} is required. Configure {key}.")
    config = json.loads((args.home / "handbench/operator.json").read_text())
    render(args, trace, Path(config["evaluation"]), mj, np)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, ImportError, KeyError, TypeError, StopIteration) as exc:
        sys.exit("Replay unavailable: " + str(exc))
