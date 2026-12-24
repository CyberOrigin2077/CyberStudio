#!/usr/bin/env python3
"""Makes what ships under cyberstudio/web/assets/attributes/: the matrix of hand attributes and its pictures.

    python tools/attributes/build.py              # the matrix, then a picture of every cell and a few clips
    python tools/attributes/build.py --jobs 4     # on four processes instead of one per core
    python tools/attributes/build.py --media      # the pictures again, for the matrix that is already there

Every attribute is tried on every object in CPU MuJoCo: a few minutes on a recent laptop with one process per
core. The pictures need an OpenGL context that opens without a window, and ffmpeg. Output is committed.

Needs numpy and mujoco. Nothing here is tuned per object; what is tried and how it is scored is in
cyberstudio/attributes/spec.py.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import mujoco as mj   # noqa: E402
import numpy as np   # noqa: E402

from cyberstudio.attributes import catalog, matrix   # noqa: E402
from cyberstudio.attributes.grasp import FRAME, plan, rollout   # noqa: E402
from cyberstudio.play.clip import _write_ffmpeg, _write_png   # noqa: E402

OUT = catalog.ASSETS
# The rollout a picture shows: one pad friction and one start of the scored ones.
PAD, START_MM = 0.7, (3, 3)
CLIPS, CLIP_HELD = 8, 10      # clips of the best cell of at most this many objects, each holding at least this often


def jpeg(path: Path, image: np.ndarray, quality: int = 4) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "frame.png"
        _write_png(png, np.ascontiguousarray(image))
        subprocess.run([shutil.which("ffmpeg"), "-y", "-loglevel", "error", "-i", str(png), "-q:v", str(quality), str(path)], check=True)


def camera(scene) -> mj.MjvCamera:
    cam = mj.MjvCamera()
    cam.lookat[:] = (scene.rest[0], scene.rest[1], 0.10)
    cam.distance, cam.azimuth, cam.elevation = 0.72, 135, -16
    return cam


def at_rest(scene) -> np.ndarray:
    """The object alone on the table, as it came to rest."""
    scene.park_hand()
    scene.place_object()
    mj.mj_forward(scene.m, scene.d)
    pts = scene.object_points()
    cam = mj.MjvCamera()
    cam.lookat[:] = (pts.max(0) + pts.min(0)) / 2
    cam.distance, cam.azimuth, cam.elevation = max(0.3, 2.0 * float(np.ptp(pts, axis=0).max())), 135, -28
    renderer = mj.Renderer(scene.m, 240, 320)
    try:
        renderer.update_scene(scene.d, cam)
        return renderer.render().copy()
    finally:
        renderer.close()


def grasp_of(scene, geo, cell, attr):
    """The grasp of a shipped cell, planned again from its setting."""
    hand, fams = matrix.hand()
    s = cell["setting"]
    return plan(scene, hand, fams, attr, geo, depth=s["depth_mm"] / 1000.0, squeeze=s["squeeze_mm"] / 1000.0)


def media(doc: dict) -> None:
    for old in OUT.glob("*"):
        if old.suffix in (".jpg", ".mp4"):
            old.unlink()
    attrs = {a["id"]: a for a in doc["attributes"]}
    best = []
    for row in doc["objects"]:
        scene, geo = matrix.scene_of(row["id"])
        jpeg(OUT / f"obj-{row['id']}.jpg", at_rest(scene))
        top = None
        for aid, cell in row["cells"].items():
            if cell["status"] != "run":
                continue
            pl = grasp_of(scene, geo, cell, attrs[aid])
            frames = []
            got = rollout(scene, pl, PAD, (START_MM[0] / 1000.0, START_MM[1] / 1000.0), frames, camera(scene))
            jpeg(OUT / f"cell-{row['id']}-{aid}.jpg", frames[-1], 5)
            cell["shown"] = {k: got[k] for k in ("stage", "held", "grip_n", "turn_deg")}
            if top is None or cell["improved"]["held"] > top[1]["improved"]["held"]:
                top = (aid, cell, pl)
        if top and top[1]["improved"]["held"] >= CLIP_HELD:
            best.append((top[1]["improved"]["held"], row, *top))
        print(f"  {row['id']}: pictures of {sum(c['status'] == 'run' for c in row['cells'].values())} cells", flush=True)
    doc["shown"] = {"pad_friction": PAD, "start_mm": list(START_MM)}
    doc["clips"] = []
    for held, row, aid, cell, pl in sorted(best, key=lambda b: -b[0])[:CLIPS]:
        scene, _ = matrix.scene_of(row["id"])
        pick = None
        for start in doc["score_starts_mm"]:        # the first scored start that holds; a clip of a loss says so
            frames = []
            got = rollout(scene, pl, PAD, (start[0] / 1000.0, start[1] / 1000.0), frames, camera(scene), every=2)
            if pick is None or got["held"]:
                pick = (frames, got, start)
            if got["held"]:
                break
        frames, got, start = pick
        name = f"clip-{row['id']}-{aid}.mp4"
        _write_ffmpeg(OUT / name, iter(frames), FRAME, 25, "mp4")
        doc["clips"].append({"object": row["id"], "attribute": aid, "file": name, "held": held, "of": cell["improved"]["trials"], "pad_friction": PAD,
                             "start_mm": list(start), "stage": got["stage"], "grip_n": got["grip_n"]})
        print(f"  {name}: {got['stage']}, {len(frames)} frames", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Make the matrix of hand attributes and its pictures.")
    parser.add_argument("--jobs", type=int, default=0, help="Processes for the matrix (default: one per core, less one)")
    parser.add_argument("--media", action="store_true", help="Only the pictures, for the matrix that is already there")
    parser.add_argument("--no-media", action="store_true", help="Only the matrix; keep the pictures that are there")
    args = parser.parse_args()
    if not args.no_media and not shutil.which("ffmpeg"):
        raise SystemExit("The pictures need ffmpeg. Install it, or pass --no-media.")
    OUT.mkdir(parents=True, exist_ok=True)
    if args.media:
        doc = catalog.load()
        if doc.get("code_sha256") != catalog.fingerprint():
            raise SystemExit("The code changed since the matrix was made. Run without --media to make both again.")
    else:
        print("Every attribute on every object ...", flush=True)
        doc = matrix.run(args.jobs)
        doc["code_sha256"] = catalog.fingerprint()
        if args.no_media and catalog.DOC.is_file():      # the pictures that are there still show these cells if nothing changed
            old = catalog.load()
            doc["shown"], doc["clips"] = old.get("shown"), old.get("clips", [])
            for row, was in zip(doc["objects"], old["objects"]):
                for aid, cell in row["cells"].items():
                    if "shown" in was["cells"].get(aid, {}):
                        cell["shown"] = was["cells"][aid]["shown"]
    if not args.no_media:
        print("Pictures ...", flush=True)
        media(doc)
    catalog.DOC.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    t = catalog.totals(doc)
    print(f"{t['cells']} cells, {t['ran']} tried, {t['na']} not applicable. Held {t['held']['baseline']} of {t['trials']} with the default settings, "
          f"{t['held']['improved']} after the search. {doc['seconds']} s for the matrix. Wrote {catalog.DOC}")


if __name__ == "__main__":
    main()
