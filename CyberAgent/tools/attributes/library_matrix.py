"""Build a read-only matrix for the Objects gallery. No submissions or account writes.

From CyberAgent: python tools/attributes/library_matrix.py --out <scratch> [--jobs N]
Publish only after checking the report. Copy library-grasps.json and the referenced
matrix-*.bin files to cyberstudio/web/assets/attributes. Each binary is one gzip
stream of little-endian float32 qpos, ordered by cell, condition, frame, coordinate.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import datetime as dt
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import time

for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[variable] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np
import mujoco as mj
from cyberstudio.attributes import catalog, grasp, library, matrix, picking, spec
from cyberstudio.play.level import load_level

SCHEMA = "cyberstudio.library-grasps/v1"
FRAME_COUNT = 1 + sum(n for _, n in spec.PHASES) // 2


def encoded(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def publish(path, data):
    work = path.with_suffix(path.suffix + ".tmp")
    work.write_bytes(data)
    work.replace(path)


def excursions(qpos):
    """Indices to review in the player. The flag has no role in scoring."""
    xyz = qpos[:, :, 26:29]
    moved = np.linalg.norm(xyz - xyz[:, :1], axis=-1)
    return np.flatnonzero(moved.max(axis=1) > 1.0).tolist()


def run_cell(slug, attr):
    # The picker orders pairs by feasibility, with the usual default first.
    # The scored rollout is never used to choose the setting.
    depth, squeeze = attr["pairs"][0]
    scene, grip = picking.plan_for(slug, attr, (depth, squeeze))
    if grip["status"] != "ok":
        raise ValueError((slug, attr["id"], grip))
    if scene.m.nq != 33 or scene.oq != 26 or not np.array_equal(scene.qadr, np.arange(26)):
        raise ValueError("Playback expects the Wuji left-hand layout")
    trials, motion = [], []
    for friction in spec.PAD_FRICTION:
        for start in spec.SCORE_STARTS_MM:
            delta = tuple(mm / 1000 for mm in start)
            scene.place_object(delta)
            scene.d.qpos[scene.qadr[6:]] = grip["q_open"]
            first = scene.d.qpos.copy()
            poses = []
            metrics = grasp.rollout(scene, grip, friction, delta, every=1, poses=poses)
            # The first sample is t=0. The remaining frames are post-step.
            motion.append([first, *poses[1::2]])
            trials.append(dict(pad_friction=friction, start_mm=list(start), **metrics))
    base = np.r_[scene.m.body_pos[scene.base], scene.m.body_quat[scene.base]]
    q = np.asarray(motion, dtype="<f4")
    if q.shape != (len(trials), FRAME_COUNT, scene.m.nq) or not np.isfinite(q).all():
        raise ValueError("Incomplete or non-finite replay")
    cell = dict(attribute=attr["id"], depth_mm=depth, squeeze_mm=squeeze, base=base.tolist(),
                axis=grip["axis"].tolist(), score=matrix._summary(trials), trials=trials, over_1m=excursions(q))
    return cell, q.tobytes()


def row(item, out):
    slug = item["slug"]
    started = time.monotonic()
    options, reason = picking.options(slug)
    if not options:
        return dict(slug=slug, excluded=reason)
    obj = library.ITEMS[slug]
    result = {k: obj[k] for k in ("slug", "category", "asset_id", "thumb", "name", "name_zh")}
    result.update(version=item["version"], cells=[], unavailable={})
    valid = {a["id"]: a for a in options}
    data = bytearray()
    for attr in spec.ATTRIBUTES:
        name = attr["id"]
        if name not in valid:
            _, plan = picking.plan_for(slug, attr, (25, 12))
            result["unavailable"][name] = plan.get("kind", "other")
            continue
        cell, binary = run_cell(slug, valid[name])
        cell["offset"] = len(data)
        result["cells"].append(cell)
        data.extend(binary)
    payload = gzip.compress(data, compresslevel=4, mtime=0)
    digest = hashlib.sha256(payload).hexdigest()
    result.update(motion=f"matrix-{slug}.bin", sha256=digest, uncompressed_bytes=len(data))
    publish(out/result["motion"], payload)
    publish(out/(slug + ".json"), encoded(result))
    print(f"{slug}: {len(valid)} cells in {time.monotonic()-started:.1f}s", flush=True)
    return result


def build(items, out, jobs):
    if jobs < 1:
        raise ValueError("Select a positive number of CPU workers")
    out.mkdir(exist_ok=True, parents=True)
    start = dt.datetime.now(dt.timezone.utc)
    rows = {}
    if jobs == 1:
        for slug, item in items.items():
            rows[slug] = row(item, out)
    else:
        with ProcessPoolExecutor(max_workers=min(jobs, len(items))) as pool:
            futures = {pool.submit(row, item, out): slug for slug, item in items.items()}
            for task in as_completed(futures):
                rows[futures[task]] = task.result()
    objects = [rows[k] for k in items if "cells" in rows[k]]
    if not objects:
        raise ValueError("No feasible objects")
    cells = [c for o in objects for c in o["cells"]]
    trials = [t for c in cells for t in c["trials"]]
    spec_doc = dict(schema=SCHEMA, evidence="sim", protocol=library.PROTOCOL,
                    hand="Wuji Hand 2.2", engine=dict(mujoco=mj.__version__, numpy=np.__version__,
                    platform=platform.system(), arch=platform.machine()),
                    started=start.isoformat(), completed=dt.datetime.now(dt.timezone.utc).isoformat(),
                    evaluator=catalog.fingerprint(), model=load_level().doc["model"]["sha256"],
                    setting="first_feasible", attributes=spec.ATTRIBUTES,
                    pad_friction=list(spec.PAD_FRICTION), starts_mm=list(spec.SCORE_STARTS_MM),
                    hold_s=dict(spec.PHASES)["hold"]*spec.STEP_S, lift_mm=spec.LIFT*1000,
                    min_rise_mm=round(spec.LIFT*spec.RISE_SHARE*1000, 6), max_turn_deg=spec.TURN,
                    drift_mm=spec.DRIFT*1000, speed_mm_s=spec.SPEED*1000,
                    frames=FRAME_COUNT, dt=2*spec.STEP_S, nq=33, objects=objects,
                    totals=dict(objects=len(objects), cells=len(cells), trials=len(trials),
                                held=sum(t["held"] for t in trials), clean=sum(t["clean"] for t in trials)))
    publish(out/"library-grasps.json", encoded(spec_doc))
    print(spec_doc["totals"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--manifest", type=Path, help="Original object versions for an XML-only worker")
    args = parser.parse_args()
    if args.manifest:
        inputs = json.loads(args.manifest.read_text(encoding="utf-8"))
    else:
        from cyberstudio import object_trial
        inputs = {slug: dict(slug=slug, version=object_trial._version(slug))
                  for slug, item in library.ITEMS.items() if not item["issue"]}
    build(inputs, args.out, args.jobs)
