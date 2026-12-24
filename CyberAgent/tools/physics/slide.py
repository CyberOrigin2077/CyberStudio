"""Builds the plate study served at /slide: how the sliding friction of the plate was fitted, on the clock of its recording.

    python tools/physics/slide.py                          # replay the fit in MuJoCo from the files of the package
    python tools/physics/slide.py --source <assets>        # also re-read the coasting samples and the glove signals
    python tools/physics/slide.py --film <Full.mp4>        # also cut the film into the two views of the screen

`--source` is a checkout of the CyberPhysics assets. Two of its files are not in the package: the coasting samples
of the fit (sources/tree/plate/rig/slide.npz) and the glove signal of each hand (cases/plate/timeline.csv). Their
values are kept in plate-slide.json, so that a run without `--source` reproduces the simulation part from the
package alone. `--film` is cases/plate/Full.mp4 of the same checkout and needs ffmpeg.

Needs mujoco (4.x) and numpy. Output goes to cyberstudio/web/assets/physics/ and is committed.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path

import mujoco as mj
import numpy as np

OUT = Path(__file__).resolve().parents[2] / "cyberstudio" / "web" / "assets" / "physics"
G = 9.81
GRID = [round(0.10 + 0.01 * k, 2) for k in range(41)]          # 0.10 to 0.50
SETTLE_STEPS, COAST_S, STOPPED_M_S = 250, 0.5, 0.02
# The two views cut from the film: x, y, width, height in the film, and the height both are scaled to.
VIEWS = {"recorded": (36, 112, 470, 376), "rebuilt": (1012, 112, 872, 683)}
VIEW_H = 512


def upstream(source: Path | None, frames: list[int]) -> dict:
    """The coasting samples and the glove signals: from the asset checkout, or as kept in the last output."""
    if source is None:
        return json.loads((OUT / "plate-slide.json").read_text(encoding="utf-8"))["upstream"]
    fit = np.load(source / "sources" / "tree" / "plate" / "rig" / "slide.npz")
    with (source / "cases" / "plate" / "timeline.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if [int(r["source_frame"]) for r in rows] != frames:
        raise SystemExit("timeline.csv is not on the clock of plate.poses.json")
    return {
        "source": ["plate/rig/slide.npz", "plate/timeline.csv", "plate/solve.py"],
        "mu": round(float(fit["mu"]), 4),
        "fit_rows": [int(i) for i in fit["train"]], "held_out_rows": [int(i) for i in fit["validation"]],
        "decel_m_s2": [round(float(v), 4) for v in fit["decel"]],
        "glove_near": [round(float(v), 4) for v in fit["touch"]],
        "touch": {side: [round(float(r[side + "_relative"]), 4) for r in rows] for side in ("left", "right")},
        # the rule of plate/solve.py that picks a coasting sample
        "rule": {"min_speed_mm_per_frame": 3.0, "min_glove_distance_mm": 9.0, "min_tracking_confidence": 0.42, "lifted_frames": [197, 299]},
    }


def cut_film(film: Path) -> None:
    parts = []
    for i, (name, (x, y, w, h)) in enumerate(VIEWS.items()):
        width = round(w * VIEW_H / h / 2) * 2
        parts.append(f"[0:v]crop={w}:{h}:{x}:{y},scale={width}:{VIEW_H}:flags=lanczos[v{i}]")
    graph = ";".join(parts) + ";[v0][v1]hstack"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(film), "-filter_complex", graph, "-an", "-c:v", "libx264", "-crf", "25", "-preset", "slow",
                    "-pix_fmt", "yuv420p", "-g", "15", "-fps_mode", "passthrough", "-movflags", "+faststart", str(OUT / "plate-slide.mp4")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "3.4", "-i", str(OUT / "plate-slide.mp4"), "-frames:v", "1", "-q:v", "4", str(OUT / "plate-slide.jpg")], check=True)


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--source", type=Path)
    args.add_argument("--film", type=Path)
    args = args.parse_args()

    poses = json.loads((OUT / "live" / "data" / "plate.poses.json").read_text(encoding="utf-8"))
    speed, gap = poses["metrics"]["Planar speed (m/s)"], poses["metrics"]["Table gap (mm)"]
    up = upstream(args.source, poses["frame"])
    step_s = poses["t"][1] - poses["t"][0]

    with tempfile.TemporaryDirectory() as tmp:
        zipfile.ZipFile(OUT / "live" / "downloads" / "plate.zip").extractall(tmp)
        model = mj.MjModel.from_xml_path(str(Path(tmp) / "plate" / "scene.xml"))
        motion = np.load(Path(tmp) / "plate" / "trajectory.npz")
        qpos, qvel = motion["scene_qpos"], motion["scene_qvel"]
    data = mj.MjData(model)
    body = mj.mj_name2id(model, mj.mjtObj.mjOBJ_BODY, "plate")
    pads = [g for g in range(model.ngeom) if model.geom_bodyid[g] == body and model.geom_contype[g]]
    table = mj.mj_name2id(model, mj.mjtObj.mjOBJ_GEOM, "support")
    written = float(model.geom_friction[pads[0], 0])

    def rest(row: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The plate lying still where it was tracked, the normal of the table, and the direction it was moving in."""
        mj.mj_resetData(model, data)
        data.qpos[:] = qpos[row]
        for _ in range(SETTLE_STEPS):
            mj.mj_step(model, data)
        normal = data.geom_xmat[table].reshape(3, 3)[:, 2].copy()
        along = qvel[row][:3] - qvel[row][:3].dot(normal) * normal
        return data.qpos.copy(), normal, along / np.linalg.norm(along)

    def coast(start: np.ndarray, normal: np.ndarray, along: np.ndarray, v0: float, mu: float) -> tuple[float, float, float]:
        """The plate, alone on its table, let go at the tracked speed: its mean deceleration until it stops, the
        share of the steps it is off the table, and how high it hops (mm). The plate skips, so the deceleration
        is taken over the whole coast and not over a few steps."""
        model.geom_friction[pads, 0] = mu
        mj.mj_resetData(model, data)
        data.qpos[:] = start
        data.qvel[:3] = along * v0
        height, off, hop, now, steps = float(start[:3].dot(normal)), 0, 0.0, v0, 0
        while steps < int(COAST_S / model.opt.timestep) and now >= STOPPED_M_S:
            mj.mj_step(model, data)
            steps += 1
            now = float(np.linalg.norm(data.qvel[:3] - data.qvel[:3].dot(normal) * normal))
            off += data.ncon == 0
            hop = max(hop, float(data.qpos[:3].dot(normal)) - height)
        return (v0 - now) / (steps * model.opt.timestep), off / steps, hop * 1000

    rows = sorted(up["fit_rows"] + up["held_out_rows"])
    model.geom_friction[pads, 0] = written
    starts = {row: rest(row) for row in rows}
    runs = {mu: {row: coast(*starts[row], speed[row], mu) for row in rows} for mu in GRID}
    sim = {mu: {row: runs[mu][row][0] for row in rows} for mu in GRID}
    fitted = runs[round(up["mu"], 2)]
    model.geom_friction[pads, 0] = written

    decel = up["decel_m_s2"]
    def gaps(mu: float, picked: list[int], simulated: bool) -> list[float]:
        return [abs(decel[row] - (sim[mu][row] if simulated else mu * G)) for row in picked]
    grid = [{"mu": mu,
             "simulated_decel_m_s2": round(float(np.mean(list(sim[mu].values()))), 4),
             "fit_median_gap_m_s2": round(float(np.median(gaps(mu, up["fit_rows"], True))), 4),
             "held_out_median_gap_m_s2": round(float(np.median(gaps(mu, up["held_out_rows"], True))), 4),
             "held_out_mean_gap_m_s2": round(float(np.mean(gaps(mu, up["held_out_rows"], True))), 4),
             "rule_fit_median_gap_m_s2": round(float(np.median(gaps(mu, up["fit_rows"], False))), 4)} for mu in GRID]
    best = lambda key: min(grid, key=lambda cell: cell[key])["mu"]   # noqa: E731
    at = next(cell for cell in grid if cell["mu"] == round(up["mu"], 2))

    params = {r["id"]: r for r in json.loads((OUT / "plate-parameters.json").read_text(encoding="utf-8"))["records"]}
    filed = [params[i] for i in ("run.plate.plate.sliding_friction", "run.plate.plate.mass", "run.plate.table.sliding_friction")]
    radius = params["run.plate.plate.outer_radius"]
    doc = {
        "version": 1, "study": "01", "scene": "plate", "title": "Plate slide",
        "clock": {"first_frame": poses["frame"][0], "frames": len(poses["t"]), "step_s": round(step_s, 6)},
        "media": {"film": "plate-slide.mp4", "poster": "plate-slide.jpg", "height": VIEW_H,
                  "views": {name: [sum(round(w2 * VIEW_H / h2 / 2) * 2 for (_, _, w2, h2) in list(VIEWS.values())[:i]), 0, round(w * VIEW_H / h / 2) * 2, VIEW_H]
                            for i, (name, (_, _, w, h)) in enumerate(VIEWS.items())}},
        "tracks": {"speed_m_s": [round(v, 4) for v in speed], "gap_mm": [round(v, 2) for v in gap]},
        "samples": [{"row": row, "set": "fit" if row in up["fit_rows"] else "held_out", "speed_m_s": round(speed[row], 4), "decel_m_s2": decel[row],
                     "glove_near": up["glove_near"][row], "simulated_decel_m_s2": round(fitted[row][0], 4)} for row in rows],
        "fit": {
            "written_in_scene": written, "gravity_m_s2": G,
            "upstream": {"mu": up["mu"], "samples": len(up["fit_rows"]), "held_out": len(up["held_out_rows"]),
                         "held_out_mean_gap_m_s2": round(float(np.mean(gaps(round(up["mu"], 2), up["held_out_rows"], False))), 4)},
            "simulation": {"best_on_fit": best("fit_median_gap_m_s2"), "best_on_held_out": best("held_out_median_gap_m_s2"),
                           "decel_at_fit_m_s2": at["simulated_decel_m_s2"], "held_out_mean_gap_at_fit_m_s2": at["held_out_mean_gap_m_s2"],
                           # the plate of the scene file does not stay on its table while it slides
                           "off_table_share": round(float(np.mean([r[1] for r in fitted.values()])), 3), "peak_hop_mm": round(max(r[2] for r in fitted.values()), 2),
                           "settle_s": SETTLE_STEPS * model.opt.timestep, "longest_coast_s": COAST_S, "step_s": model.opt.timestep},
            "grid": grid,
        },
        "filed": [{"id": r["id"], "asset": r["asset"], "name": r["name"], "value": r["value"], "unit": r["unit"], "kind": r["kind"], "confidence": r["confidence"]} for r in filed],
        "geometry": {"outer_radius_m": radius["value"], "evidence": radius["evidence"]},
        "evidence": params["run.plate.plate.sliding_friction"]["evidence"],
        "upstream": up,
    }
    (OUT / "plate-slide.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    if args.film:
        cut_film(args.film)
    s = doc["fit"]["simulation"]
    print(f"plate-slide.json: {len(rows)} samples, friction {up['mu']} written {written}, MuJoCo slows at {s['decel_at_fit_m_s2']} m/s^2 and is off the table {s['off_table_share']:.0%} of the steps, "
          f"best on the fit samples {s['best_on_fit']}, on the held-out ones {s['best_on_held_out']}")


if __name__ == "__main__":
    main()
