"""Prepare the optional CyberHand-Bench v0.3-rc viewer from a local snapshot.

No downloads and no simulation. See CyberAgent/docs/handbench.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

# The signal columns below are specific to this release. Verify the index first.
INDEX_SHA = "ae34209d4a5d30d232149ae7da2660d494c60796b2711e75e09a860171f68062"
PREVIEWS_SHA = "605108d33d293c2af93167ea4c8c2b42e7184090304fb3248aeb4a130401584d"


def checked(path, expected):
    with path.open("rb") as f:
        digest = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(f"Unexpected file for CyberHand-Bench v0.3-rc: {path}")
    return path


def write_json(path, data):
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False), encoding="utf-8")


def signals(path, row):
    import numpy as np
    import pyarrow.parquet as pq

    table = pq.ParquetFile(path).read(columns=[
        "qpos", "previous_normal_N", "previous_contact_valid", "time_s", "task_state",
    ])
    times = np.asarray(table["time_s"].to_pylist())
    task = row["task_id"]
    if task == "A4":
        curves = np.asarray(table["task_state"].to_pylist()).T
    else:
        q = np.asarray(table["qpos"].to_pylist())
        force = np.asarray(table["previous_normal_N"].to_pylist(), dtype=float)
        force[~np.asarray(table["previous_contact_valid"].to_pylist())] = np.nan
        if task in ("A1", "A5"):
            # Left shell and trigger forces, then trigger travel in mm.
            curves = (force[:, 0], force[:, 1], q[:, 88 if task == "A1" else 179] * 1000)
        elif task == "A2":
            curves = (force[:, 0], force[:, 1], np.linalg.norm(q[:, 81:83] - q[0, 81:83], axis=1) * 1000)
        elif task == "A3":
            index = row["objects"].index("box2")
            right = index + len(row["objects"])
            distance = np.linalg.norm(q[:, 165:168] - q[:, 130:133], axis=1) * 1000
            curves = (force[:, index], force[:, right], distance)
        else:
            raise ValueError(f"Unknown task: {task}")
    return [times.round(3).tolist()] + [
        [round(float(x), 4) if np.isfinite(x) else None for x in col] for col in curves
    ]


def prepare(root):
    import pyarrow.parquet as pq

    index = checked(root / "metadata/index.parquet", INDEX_SHA)
    previews = json.loads(checked(root / "metadata/previews.json", PREVIEWS_SHA).read_text(encoding="utf-8"))["items"]
    rows = pq.ParquetFile(index).read().to_pylist()
    out = root / "web/assets/hand-bench"
    with TemporaryDirectory(prefix="hand-bench-") as folder:
        stage = Path(folder)
        catalog = []
        for r in rows:
            name = r["episode_id"]
            path = checked(root / r["data_file"], r["file_sha256"])
            write_json(stage / (name + ".json"), signals(path, r))
            catalog.append(dict(
                id=name, t=r["task_id"], instruction=r["instruction_zh"], duration=r["seconds"],
                file=r["data_file"], cmds=r["num_commands"], rate=round(1 / r["dt_s"]),
                method=r["method"], layout=json.loads(r["condition_json"]), result=json.loads(r["outcome_json"]),
                sha=r["command_sha256"], mujoco=r["mujoco"],
            ))
        for preview in previews:
            key = preview["task_id"]
            if not (root / "schema" / (key + ".json")).is_file():
                raise ValueError(f"Missing schema for {key}")
            video = checked(root / preview["filename"], preview["sha256"])
            subprocess.run([
                "ffmpeg", "-nostdin", "-loglevel", "error", "-ss", str(preview["cover_time_s"]),
                "-i", str(video), "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "3",
                str(stage / (key + ".jpg")),
            ], check=True)
        write_json(stage / "tasks.json", dict(rows=catalog, previews=previews))
        # Publish the catalogue last. A failed extraction never replaces a working set.
        out.mkdir(parents=True, exist_ok=True)
        for src in sorted(stage.iterdir()):
            shutil.copyfile(src, out / src.name)
    print(f"Prepared {len(catalog)} trajectories and {len(previews)} covers in {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, help="Local snapshot (defaults to CYBERSTUDIO_BENCH_DIR or ../bench)")
    args = parser.parse_args()
    folder = args.directory or os.environ.get("CYBERSTUDIO_BENCH_DIR") or Path(__file__).resolve().parents[3] / "bench"
    root = Path(folder).expanduser().resolve()
    if not (root / "metadata/index.parquet").is_file():
        parser.error(f"No metadata/index.parquet in {root}. Select a complete local v0.3-rc snapshot.")
    if not shutil.which("ffmpeg"):
        parser.error("Install FFmpeg to generate the five video covers.")
    try:
        prepare(root)
    except (ImportError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
