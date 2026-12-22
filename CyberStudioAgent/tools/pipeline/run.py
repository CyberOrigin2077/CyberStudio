"""
The whole chain on one episode of the F501 recording, in one command.

  1 load       the recording bundle: body surface, 2 x 11 tactile channels, CyberScribe labels
  2 annotate   one document for the window: labels as imported, contact events read from the glove
  3 retarget   the human hand onto CyberDex, pressing the pads the glove says are pressing
  4 replay     the reference in CPU MuJoCo with zero residual (no trained policy), contact read per site
  5 measure    simulated contact against glove contact on the same sites and the same clock
  5b fit       fingertip friction and object mass, fitted so that the replay reproduces the recording
  5c twin      the person's hand and the simulated hand in one scene, for the Eval view
  6 deposit    a skill and a chain record into CyberMemory

    python run.py [--hand left --at 92.4] [--ego ego_full.mp4] [--video]

Needs numpy, scipy and mujoco, and a CyberMimic checkout for the CyberDex model. The Studio itself needs none of
these: it reads the JSON this writes.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

import annotate
import deposit
import export_web
import f501
import identify
import retarget
import simenv
import twin

OUT = Path(__file__).resolve().parent / "out"


def clip_of_recording(ego: Path, frames: list, target: Path) -> bool:
    """The head-camera frames of the window, small enough to keep next to the page."""
    ffmpeg = shutil.which("ffmpeg")
    if not (ffmpeg and ego.is_file()):
        return False
    start, count = frames[0] / 30.0, frames[1] - frames[0] + 1          # the video holds one frame per sample at 30 fps
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-ss", f"{start:.4f}", "-i", str(ego), "-frames:v", str(count), "-an",
           "-vf", "scale=640:400", "-c:v", "libx264", "-crf", "27", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
    return subprocess.run(cmd).returncode == 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--hand", default="left", choices=f501.HANDS)
    ap.add_argument("--at", type=float, default=92.4, help="a moment inside the grasp, in F501 seconds")
    ap.add_argument("--ego", type=Path, help="the head-camera video, to cut the window's clip from")
    ap.add_argument("--video", action="store_true", help="render the simulated replay to a video (needs an OpenGL context)")
    ap.add_argument("--no-deposit", action="store_true")
    ap.add_argument("--no-fit", action="store_true", help="skip the fit of friction and mass (about 40 s)")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    clock = time.time()
    log = lambda step, **kw: print(json.dumps({"step": step, **kw}))

    surface = f501.load_surface(); _, _, touch = f501.load_signals(); words = f501.load_words(); scene = f501.load_scene()
    log("load", frames=int(f501.FRAMES), duration_s=round(f501.FRAMES * f501.STEP, 2), sites_per_hand=len(f501.SITES))

    window = annotate.grasp_window(touch, args.hand, args.at)
    doc = annotate.build(words, touch, window)
    problems = annotate.validate(doc)
    if problems:
        raise SystemExit("annotation does not validate: " + "; ".join(problems))
    episode = "%s%05d" % (args.hand[0].upper(), window["grasp_frames"][0])
    (f501.BUNDLE / f"annotation-{episode}.json").write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    log("annotate", episode=episode, window_s=window["window_s"], grasp_s=window["grasp_s"], fingers=window["fingers"])

    plan = annotate.contact_matrix(doc, args.hand)[:, :5]
    rt = retarget.run(surface, doc, scene, plan)
    ref_path = OUT / f"ref_{episode}.npz"
    meta = retarget.write_reference(rt, scene, ref_path)
    log("retarget", steps=len(rt.t), plan_match=rt.report["contact_plan_match"], reference=str(ref_path))

    ref = dict(np.load(ref_path, allow_pickle=True))
    env = simenv.HandObjectEnv(ref, meta, args.hand)
    replay = simenv.rollout(env, record=True)
    hold = simenv.hold_test(env, rt.report["reference_check"]["lift_step"] - 1)
    log("replay", success=replay["success"], lifted=replay["lifted"], contact_agreement=round(replay["contact_agreement"], 3), static_hold=hold["held"])

    compare = export_web.sim_compare(ref_path, touch)
    compare["static_hold"] = hold
    media = {}
    if args.ego and clip_of_recording(args.ego, window["frames"], f501.BUNDLE / f"clip-{episode}.mp4"):
        media["recording"] = f"clip-{episode}.mp4"
    if args.video and simenv.render_video(env, f501.BUNDLE / f"sim-{episode}.mp4"):
        media["simulation"] = f"sim-{episode}.mp4"
    for key, name in (("recording", f"clip-{episode}.mp4"), ("simulation", f"sim-{episode}.mp4")):
        if (f501.BUNDLE / name).is_file():
            media.setdefault(key, name)
    compare["media"] = media
    log("measure", agreement=compare["agreement"], outcome=compare["outcome"], media=media)

    fit = None
    if not args.no_fit:
        fit = identify.fit(env)
        if fit["fitted"]:
            sc = simenv.Scenario(tip_mu=fit["fitted"]["pad_friction"])
            again = export_web.sim_compare(ref_path, touch, sc=sc)
            again["static_hold"] = simenv.hold_test(env, rt.report["reference_check"]["lift_step"] - 1, sc=sc)
            name = f"sim-{episode}-fit.mp4"
            if args.video:
                simenv.render_video(env, f501.BUNDLE / name, sc=sc)
            again["media"] = {**media, **({"simulation": name} if (f501.BUNDLE / name).is_file() else {})}
            fit["replay"] = again
        log("fit", fitted=fit["fitted"], baseline=fit["baseline"], rollouts=fit["rollouts"], seconds=fit["seconds"])
    scenarios = {"model": simenv.Scenario()}
    if fit and fit["fitted"]:
        scenarios["fit"] = simenv.Scenario(tip_mu=fit["fitted"]["pad_friction"])
    log("twin", **twin.write(surface, rt, scene, env, touch, scenarios))
    segments = export_web.write(touch, words, compare=compare, reference=export_web.reference_report(rt, window, scene, meta, replay, hold), fit=fit)

    if not args.no_deposit:
        written = deposit.deposit(rt, window, scene, meta, compare, ref_path, segments, fit)
        log("deposit", **written)
    log("done", seconds=round(time.time() - clock, 1))


if __name__ == "__main__":
    main()
